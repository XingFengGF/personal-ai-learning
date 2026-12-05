"""P1 security fixes: prod dev-header ban, ``external_egress`` gate, admin bootstrap.

Covers three audit items (``docs/audits/backend-core.md`` §5.4 / §7-P1-4 与
``docs/audits/deadcode.md`` §3.2 / §8.2-P1-2):

1. ``X-User-Id`` / ``X-Space-Id`` / ``X-Role`` are ignored in ``env == "prod"``
   even when ``dev_auth_enabled`` is (mis)configured to true.
2. ``external_egress`` is really enforced at both egress points — ``tutor``'s
   ``chat``/``embed`` and ``ingestion``'s external ``provider.submit`` — and the
   gate is fail-closed when config/space is missing.
3. ``scripts.create_admin`` bootstraps the first platform admin idempotently.
4. ``parse_polling`` / ``chunking`` / ``retrieval`` now live in ``defaults.json``.

Every test is offline: fake gateway/provider/scrubber, temporary SQLite.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.adapters.parse import ParsePollResult, ParseProviderRegistry, ParseSource
from app.kernel.config.registry import ConfigRegistry
from app.kernel.config.settings import Settings
from app.kernel.contracts.auth import TokenClaims, TokenDecoder
from app.kernel.contracts.context import RequestContext, get_optional_context
from app.kernel.contracts.document import SourceRef
from app.kernel.contracts.llm import (
    CostClass,
    EmbedPurpose,
    LLMResponse,
    Message,
    TaskType,
)
from app.kernel.errors import Conflict, Forbidden, Unauthorized, ValidationFailed
from app.kernel.http.middleware import RequestContextMiddleware
from app.modules.identity.models import User
from app.modules.identity.security import PasswordHasher
from app.modules.ingestion.options import (
    DEFAULT_CHUNKING,
    DEFAULT_POLLING,
    DEFAULT_RETRIEVAL,
    chunking_policy,
    polling_policy,
    retrieval_policy,
)
from app.modules.ingestion.pipeline import DocumentPipeline
from app.modules.platform.contracts import (
    EgressPolicy,
    bind_egress_policy,
    resolve_egress_policy,
)
from app.modules.platform.egress import ConfigEgressPolicy
from app.modules.tutor.llm_client import SqlLLMClient
from scripts.create_admin import AdminResult, ensure_platform_admin, render

JWT_SECRET = "test-only-secret-that-is-at-least-32-bytes"
STRONG_PASSWORD = "Str0ng-Pass-2026"


def make_ctx(space_id: UUID | None = None, *, role: str = "owner") -> RequestContext:
    return RequestContext(
        user_id=uuid4(),
        space_id=space_id if space_id is not None else uuid4(),
        role=role,
        request_id="test-request",
        trace_id="test-trace",
    )


# ===========================================================================
# 1. 开发身份头：生产必须忽略
# ===========================================================================
class _FakeDecoder(TokenDecoder):
    """Deterministic Bearer decoder (no DB, no crypto)."""

    def __init__(self) -> None:
        self.user_id = uuid4()
        self.space_id = uuid4()

    def decode(self, token: str) -> TokenClaims:
        if token != "good-token":
            raise Unauthorized("invalid_token", "令牌无效")
        return TokenClaims(
            user_id=self.user_id,
            space_id=self.space_id,
            role="owner",
            payload={"type": "access"},
        )


async def _whoami(request) -> JSONResponse:
    ctx = get_optional_context()
    return JSONResponse(
        {
            "user_id": None if ctx is None or ctx.user_id is None else str(ctx.user_id),
            "space_id": None if ctx is None or ctx.space_id is None else str(ctx.space_id),
            "role": None if ctx is None else ctx.role,
        }
    )


def _mini_app(settings: Settings) -> TestClient:
    app = Starlette(routes=[Route("/api/v1/ping", _whoami)])
    app.add_middleware(
        RequestContextMiddleware,
        settings=settings,
        token_decoder=_FakeDecoder(),
    )
    return TestClient(app)


def _prod_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "env": "prod",
        "jwt_secret": JWT_SECRET,
        "cors_origins": [],
    }
    values.update(overrides)
    return Settings(**values)


def _dev_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "env": "dev",
        "jwt_secret": JWT_SECRET,
        "cors_origins": [],
    }
    values.update(overrides)
    return Settings(**values)


class TestProdDevHeaderBan:
    def test_prod_ignores_dev_headers_and_returns_401(self) -> None:
        client = _mini_app(_prod_settings(dev_auth_enabled=True))
        response = client.get(
            "/api/v1/ping",
            headers={
                "X-User-Id": str(uuid4()),
                "X-Space-Id": str(uuid4()),
                "X-Role": "admin",
            },
        )
        assert response.status_code == 401
        body = response.json()["error"]
        assert body["code"] == "dev_auth_forbidden"
        # 只回显头名，绝不回显值
        assert body["details"]["headers"] == ["X-User-Id", "X-Space-Id", "X-Role"]

    def test_prod_ignores_single_role_header_alone(self) -> None:
        client = _mini_app(_prod_settings(dev_auth_enabled=True))
        response = client.get("/api/v1/ping", headers={"X-Role": "admin"})
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "dev_auth_forbidden"

    def test_prod_still_accepts_bearer(self) -> None:
        settings = _prod_settings(dev_auth_enabled=True)
        client = _mini_app(settings)
        response = client.get(
            "/api/v1/ping", headers={"Authorization": "Bearer good-token"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["role"] == "owner"
        # space_id 来自令牌而不是 X-Space-Id
        assert response.json()["space_id"] is not None

    def test_dev_accepts_dev_headers(self) -> None:
        client = _mini_app(_dev_settings(dev_auth_enabled=True))
        space_id = uuid4()
        user_id = uuid4()
        response = client.get(
            "/api/v1/ping",
            headers={
                "X-User-Id": str(user_id),
                "X-Space-Id": str(space_id),
                "X-Role": "admin",
            },
        )
        assert response.status_code == 200, response.text
        assert response.json() == {
            "user_id": str(user_id),
            "space_id": str(space_id),
            "role": "admin",
        }

    def test_dev_headers_ignored_when_dev_auth_disabled(self) -> None:
        client = _mini_app(_dev_settings(dev_auth_enabled=False))
        response = client.get(
            "/api/v1/ping",
            headers={"X-User-Id": str(uuid4()), "X-Space-Id": str(uuid4())},
        )
        # 未认证 + 需要 space → space_required；绝不会采信开发头
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "space_required"

    def test_settings_force_dev_auth_off_in_prod(self) -> None:
        forced = _prod_settings(dev_auth_enabled=True)
        assert forced.dev_auth_enabled is False
        assert _prod_settings(dev_auth_enabled=False).dev_auth_enabled is False
        # 非生产不受影响
        assert _dev_settings(dev_auth_enabled=True).dev_auth_enabled is True


# ===========================================================================
# 2. external_egress 白名单
# ===========================================================================
class _EmptyConfig:
    """Config adapter with no ``external_egress`` section (fail-closed case)."""

    def get(self, space_id: Any, section: str, default: Any = None) -> Any:
        return {}

    def snapshot(self, space_id: Any = None) -> dict[str, Any]:
        return {}


@pytest.fixture
def config() -> ConfigRegistry:
    return ConfigRegistry()


@pytest.fixture
def gated_config(config: ConfigRegistry) -> ConfigRegistry:
    """Config registry with the production egress binding (deny list active)."""

    bind_egress_policy(config, ConfigEgressPolicy(config))
    return config


class TestEgressPolicy:
    def test_default_allow_list_permits_real_egress_values(
        self, gated_config: ConfigRegistry
    ) -> None:
        policy = resolve_egress_policy(gated_config)
        assert isinstance(policy, EgressPolicy)
        ctx = make_ctx()
        # 默认配置必须覆盖生产实际用途，否则会把现有功能全部拦死。
        for channel, purpose in (
            ("llm_text", TaskType.TUTOR_MAIN.value),
            ("llm_text", TaskType.TUTOR_ECONOMY.value),
            ("llm_text", TaskType.TUTOR_QUALITY.value),
            ("llm_text", TaskType.CLASSIFY.value),
            ("doc_parse", "textbook"),
            ("doc_parse", "academic_latex"),
            ("doc_parse", "import"),
            ("embedding", TaskType.EMBED.value),
        ):
            policy.assert_allowed(ctx, channel=channel, purpose=purpose)

    def test_unknown_channel_is_denied(self, gated_config: ConfigRegistry) -> None:
        policy = resolve_egress_policy(gated_config)
        with pytest.raises(Forbidden) as excinfo:
            policy.assert_allowed(
                make_ctx(), channel="smoke_signal", purpose="anything"
            )
        assert excinfo.value.code == "egress_not_allowed"
        assert excinfo.value.details["channel"] == "smoke_signal"
        assert excinfo.value.details["purpose"] == "anything"
        assert excinfo.value.details["reason"] == "channel_not_allowed"

    def test_unknown_purpose_is_denied(self, gated_config: ConfigRegistry) -> None:
        policy = resolve_egress_policy(gated_config)
        with pytest.raises(Forbidden) as excinfo:
            policy.assert_allowed(
                make_ctx(), channel="llm_text", purpose="exfiltrate_everything"
            )
        assert excinfo.value.details["reason"] == "purpose_not_allowed"
        assert "tutor_main" in excinfo.value.details["allowed_purposes"]

    def test_empty_purpose_list_allows_any_purpose(
        self, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gated_config.set_override(
            space_id,
            "external_egress",
            {
                "deny_by_default": True,
                "allow_list": [{"channel": "llm_text", "purpose": []}],
            },
        )
        policy = resolve_egress_policy(gated_config)
        policy.assert_allowed(
            make_ctx(space_id), channel="llm_text", purpose="whatever"
        )

    def test_space_override_can_deny_everything(
        self, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gated_config.set_override(
            space_id,
            "external_egress",
            {"deny_by_default": True, "allow_list": []},
        )
        policy = resolve_egress_policy(gated_config)
        with pytest.raises(Forbidden):
            policy.assert_allowed(
                make_ctx(space_id), channel="llm_text", purpose="tutor_main"
            )

    def test_deny_by_default_false_lets_operator_open_the_gate(
        self, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gated_config.set_override(
            space_id, "external_egress", {"deny_by_default": False}
        )
        policy = resolve_egress_policy(gated_config)
        policy.assert_allowed(
            make_ctx(space_id), channel="llm_text", purpose="tutor_main"
        )

    def test_missing_space_denies(self, gated_config: ConfigRegistry) -> None:
        policy = resolve_egress_policy(gated_config)
        ctx = RequestContext(
            user_id=uuid4(),
            space_id=None,
            role="anonymous",
            request_id="r",
            trace_id="t",
        )
        with pytest.raises(Forbidden) as excinfo:
            policy.assert_allowed(ctx, channel="llm_text", purpose="tutor_main")
        assert excinfo.value.details["reason"] == "space_required"

    def test_missing_config_denies_fail_closed(self) -> None:
        policy = ConfigEgressPolicy(_EmptyConfig())
        with pytest.raises(Forbidden) as excinfo:
            policy.assert_allowed(make_ctx(), channel="llm_text", purpose="tutor_main")
        assert excinfo.value.details["reason"] == "config_missing"

    def test_broken_config_reader_denies_fail_closed(self) -> None:
        class _BrokenConfig:
            def get(self, *args: Any, **kwargs: Any) -> Any:
                raise RuntimeError("config unavailable")

        policy = ConfigEgressPolicy(_BrokenConfig())
        with pytest.raises(Forbidden) as excinfo:
            policy.assert_allowed(make_ctx(), channel="doc_parse", purpose="textbook")
        assert excinfo.value.details["reason"] == "config_missing"

    def test_unregistered_policy_resolves_to_none(self, config: ConfigRegistry) -> None:
        assert resolve_egress_policy(config) is None
        assert resolve_egress_policy(None) is None

    def test_bind_and_resolve_roundtrip(self, config: ConfigRegistry) -> None:
        policy = ConfigEgressPolicy(config)
        bind_egress_policy(config, policy)
        assert resolve_egress_policy(config) is policy


# ===========================================================================
# 3. ingestion：外部 submit 前被拦
# ===========================================================================
@dataclass
class RecordingProvider:
    """External parse channel that counts submit calls."""

    channel: str = "fake_external"
    external: bool = True
    submit_calls: int = 0
    poll_calls: int = 0
    submitted: list[ParseSource] = field(default_factory=list)

    def estimate_credits(self, source: ParseSource, channel_conf: dict) -> float:
        return 0.0

    def submit(self, source: ParseSource, channel_conf: dict) -> str:
        self.submit_calls += 1
        self.submitted.append(source)
        return f"{self.channel}-task-1"

    def poll(self, external_task_id: str) -> ParsePollResult:
        self.poll_calls += 1
        return ParsePollResult(
            status="succeeded",
            payload={
                "nodes": [{"node_type": "text", "content": "解析内容", "page_no": 1}]
            },
            confidence=0.9,
        )


class _NoopScrubber:
    def __init__(self) -> None:
        self.calls = 0

    def scrub(self, ctx: RequestContext, text: str) -> Any:
        self.calls += 1
        return SimpleNamespace(text=text, pii_found=False, mapping_count=0)

    def restore(self, ctx: RequestContext, text: str) -> str:
        return text


def _make_pipeline(
    db: Any,
    config: ConfigRegistry,
    provider: RecordingProvider,
    *,
    scrubber: Any | None = None,
) -> DocumentPipeline:
    registry = ParseProviderRegistry(config)
    return DocumentPipeline(
        db,
        config,
        provider_registry=registry,
        provider_overrides={provider.channel: provider},
        scrubber=scrubber if scrubber is not None else _NoopScrubber(),
    )


async def _run_parse(
    pipeline: DocumentPipeline,
    config: ConfigRegistry,
    space_id: UUID,
    text: str,
    *,
    channel: str = "fake_external",
) -> Any:
    ctx = make_ctx(space_id)
    config.set_override(
        space_id,
        "parse_routing",
        {"test_profile": {"primary": channel}},
    )
    record = await pipeline.create_document(
        ctx,
        name="doc.md",
        mime="text/markdown",
        content=text.encode("utf-8"),
        storage_uri=None,
        metadata={},
    )
    source = SourceRef(
        source_type="document", source_id=str(record.id), sha256=record.sha256
    )
    snapshot = await pipeline.enqueue(ctx, source, profile="test_profile")
    return await pipeline.process_task(snapshot.id)


class TestIngestionEgress:
    async def test_external_submit_is_blocked_when_not_whitelisted(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gated_config.set_override(
            space_id,
            "external_egress",
            {"deny_by_default": True, "allow_list": []},
        )
        provider = RecordingProvider()
        pipeline = _make_pipeline(db, gated_config, provider)

        snapshot = await _run_parse(pipeline, gated_config, space_id, "外发被拦")

        assert snapshot.status == "failed"
        assert snapshot.payload["error_code"] == "egress_not_allowed"
        assert provider.submit_calls == 0
        assert provider.poll_calls == 0
        denied = snapshot.payload["egress_denied"]
        assert denied["channel"] == "doc_parse"
        assert denied["purpose"] == "textbook"

    async def test_external_submit_passes_when_whitelisted(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        provider = RecordingProvider()
        pipeline = _make_pipeline(db, gated_config, provider)

        snapshot = await _run_parse(pipeline, gated_config, space_id, "外发放行")

        assert snapshot.status == "succeeded"
        assert provider.submit_calls == 1

    async def test_local_provider_is_not_gated(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        """文本直通留在本机，白名单关闭也不该影响它。"""

        space_id = uuid4()
        gated_config.set_override(
            space_id, "external_egress", {"deny_by_default": True, "allow_list": []}
        )
        provider = RecordingProvider(channel="fake_local", external=False)
        pipeline = _make_pipeline(db, gated_config, provider)

        snapshot = await _run_parse(
            pipeline, gated_config, space_id, "本地解析", channel="fake_local"
        )

        assert snapshot.status == "succeeded"
        assert provider.submit_calls == 1

    async def test_unregistered_policy_degrades_to_allow(
        self, db, config: ConfigRegistry
    ) -> None:
        """独立单测（没有 platform 绑定）必须降级放行，否则老测试全红。"""

        space_id = uuid4()
        config.set_override(
            space_id, "external_egress", {"deny_by_default": True, "allow_list": []}
        )
        assert resolve_egress_policy(config) is None
        provider = RecordingProvider()
        pipeline = _make_pipeline(db, config, provider)

        snapshot = await _run_parse(pipeline, config, space_id, "未注册降级")

        assert snapshot.status == "succeeded"
        assert provider.submit_calls == 1


# ===========================================================================
# 4. tutor：chat / embed 前被拦
# ===========================================================================
@dataclass
class FakeGateway:
    response: LLMResponse = field(
        default_factory=lambda: LLMResponse(
            content="ok",
            model="model-x",
            provider=None,
            input_tokens=10,
            output_tokens=5,
            latency_ms=5,
            finish_reason="stop",
        )
    )
    calls: list[dict[str, Any]] = field(default_factory=list)
    embed_calls: list[dict[str, Any]] = field(default_factory=list)

    async def chat(self, **kwargs: Any) -> LLMResponse:
        self.calls.append(dict(kwargs))
        return self.response

    async def embed(
        self,
        *,
        model: str,
        texts: list[str],
        purpose: str,
        request_id: str | None = None,
    ) -> Any:
        self.embed_calls.append({"model": model, "purpose": purpose})
        return SimpleNamespace(
            vectors=[[0.1, 0.2] for _ in texts],
            model=model,
            provider="embed-vendor",
            input_tokens=len(texts) * 3,
            latency_ms=4,
        )

    async def probe(self) -> Any:
        return SimpleNamespace(reachable=True, models=("model-x",))


def _make_client(db: Any, config: ConfigRegistry, gateway: FakeGateway) -> SqlLLMClient:
    return SqlLLMClient(
        "http://gateway.test",
        db=db,
        config=config,
        gateway=gateway,
        scrubber=_NoopScrubber(),
        probe_on_startup=False,
        cache_size=16,
    )


class TestTutorEgress:
    async def test_chat_is_blocked_before_gateway(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gated_config.set_override(
            space_id, "external_egress", {"deny_by_default": True, "allow_list": []}
        )
        gateway = FakeGateway()
        client = _make_client(db, gated_config, gateway)

        with pytest.raises(Forbidden) as excinfo:
            await client.chat(
                make_ctx(space_id),
                [Message(role="user", content="解释一下导数")],
                task_type=TaskType.TUTOR_MAIN,
            )

        assert excinfo.value.code == "egress_not_allowed"
        assert excinfo.value.details["channel"] == "llm_text"
        assert excinfo.value.details["purpose"] == TaskType.TUTOR_MAIN.value
        assert gateway.calls == []

    async def test_chat_passes_for_whitelisted_task_type(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gateway = FakeGateway()
        client = _make_client(db, gated_config, gateway)

        response = await client.chat(
            make_ctx(space_id),
            [Message(role="user", content="解释一下导数")],
            task_type=TaskType.TUTOR_ECONOMY,
        )
        assert response.content == "ok"
        assert len(gateway.calls) == 1

    async def test_vision_cost_class_uses_llm_vision_channel(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        # 只放行 vision 通道；text 通道被关闭。
        gated_config.set_override(
            space_id,
            "external_egress",
            {
                "deny_by_default": True,
                "allow_list": [
                    {"channel": "llm_vision", "purpose": [TaskType.TUTOR_MAIN.value]}
                ],
            },
        )
        gateway = FakeGateway()
        client = _make_client(db, gated_config, gateway)

        response = await client.chat(
            make_ctx(space_id),
            [Message(role="user", content="看图")],
            task_type=TaskType.TUTOR_MAIN,
            cost_class=CostClass.VISION,
        )
        assert response.content == "ok"

        with pytest.raises(Forbidden) as excinfo:
            await client.chat(
                make_ctx(space_id),
                [Message(role="user", content="纯文本")],
                task_type=TaskType.TUTOR_MAIN,
                cost_class=CostClass.TEXT,
            )
        assert excinfo.value.details["channel"] == "llm_text"

    async def test_embed_is_blocked_before_gateway(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gated_config.set_override(
            space_id, "external_egress", {"deny_by_default": True, "allow_list": []}
        )
        gateway = FakeGateway()
        client = _make_client(db, gated_config, gateway)

        with pytest.raises(Forbidden) as excinfo:
            await client.embed(
                make_ctx(space_id), ["文本"], purpose=EmbedPurpose.DOCUMENT
            )

        assert excinfo.value.code == "egress_not_allowed"
        assert excinfo.value.details["channel"] == "embedding"
        assert excinfo.value.details["purpose"] == TaskType.EMBED.value
        assert gateway.embed_calls == []

    async def test_embed_passes_with_default_allow_list(
        self, db, gated_config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        gateway = FakeGateway()
        client = _make_client(db, gated_config, gateway)

        vectors = await client.embed(
            make_ctx(space_id), ["文本"], purpose=EmbedPurpose.DOCUMENT
        )

        assert len(vectors) == 1
        assert len(gateway.embed_calls) == 1

    async def test_unregistered_policy_degrades_to_allow(
        self, db, config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        config.set_override(
            space_id, "external_egress", {"deny_by_default": True, "allow_list": []}
        )
        gateway = FakeGateway()
        client = _make_client(db, config, gateway)

        response = await client.chat(
            make_ctx(space_id),
            [Message(role="user", content="降级")],
            task_type=TaskType.TUTOR_MAIN,
        )
        assert response.content == "ok"
        assert len(gateway.calls) == 1

    def test_egress_channel_mapping(self) -> None:
        assert SqlLLMClient._egress_channel(CostClass.TEXT) == "llm_text"  # noqa: SLF001
        assert SqlLLMClient._egress_channel(CostClass.PARSE) == "llm_text"  # noqa: SLF001
        assert SqlLLMClient._egress_channel(CostClass.VISION) == "llm_vision"  # noqa: SLF001
        assert SqlLLMClient._egress_channel(CostClass.EMBEDDING) == "embedding"  # noqa: SLF001


# ===========================================================================
# 5. 生产装配：platform.startup 真的注册/绑定白名单
# ===========================================================================
class TestStartupWiring:
    def test_platform_startup_registers_and_binds_policy(self, client, app) -> None:
        services = app.state.services
        assert services.has(EgressPolicy) is True
        bound = resolve_egress_policy(app.state.config)
        assert isinstance(bound, EgressPolicy)
        # 同一个对象既在服务注册表里也绑在配置注册表上
        assert services.get(EgressPolicy, requester="test") is bound

    def test_default_config_gates_real_egress_values(self, client, app) -> None:
        policy = resolve_egress_policy(app.state.config)
        ctx = make_ctx()
        policy.assert_allowed(ctx, channel="llm_text", purpose="tutor_main")
        policy.assert_allowed(ctx, channel="doc_parse", purpose="textbook")


# ===========================================================================
# 6. defaults.json 补齐的三段
# ===========================================================================
class TestDefaultsSections:
    def test_missing_sections_are_now_readable(self) -> None:
        registry = ConfigRegistry()
        space_id = uuid4()
        assert registry.get(space_id, "parse_polling") == DEFAULT_POLLING
        assert registry.get(space_id, "chunking") == DEFAULT_CHUNKING
        assert registry.get(space_id, "retrieval") == DEFAULT_RETRIEVAL

    def test_polling_override_reaches_policy_reader(
        self, config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        config.set_override(space_id, "parse_polling", {"max_attempts": 2})
        assert config.get(space_id, "parse_polling")["max_attempts"] == 2
        policy = polling_policy(config, space_id)
        assert policy["max_attempts"] == 2
        # 未覆盖的键仍是代码默认值
        assert policy["worker_batch_size"] == DEFAULT_POLLING["worker_batch_size"]

    def test_chunking_and_retrieval_overrides_reach_policy_reader(
        self, config: ConfigRegistry
    ) -> None:
        space_id = uuid4()
        config.set_override(space_id, "chunking", {"max_chars": 1234})
        config.set_override(space_id, "retrieval", {"rrf_k": 42})
        assert chunking_policy(config, space_id)["max_chars"] == 1234
        assert retrieval_policy(config, space_id)["rrf_k"] == 42
        assert (
            retrieval_policy(config, space_id)["route_weights"]
            == DEFAULT_RETRIEVAL["route_weights"]
        )


# ===========================================================================
# 7. create_admin 引导
# ===========================================================================
def _fast_hasher() -> PasswordHasher:
    return PasswordHasher(rounds=4)


async def _load_user(db, email: str) -> User | None:
    async with db.session() as session:
        return await session.scalar(select(User).where(User.email == email))


async def _insert_user(
    db, *, email: str, password: str, is_active: bool = False
) -> UUID:
    hasher = _fast_hasher()
    async with db.session() as session:
        user = User(
            email=email,
            password_hash=hasher.hash(password),
            display_name="existing",
            is_active=is_active,
            platform_role="student",
        )
        session.add(user)
        await session.flush()
        return user.id


class TestCreateAdmin:
    async def test_creates_active_platform_admin(self, db) -> None:
        result = await ensure_platform_admin(
            db,
            email="Admin@Example.com",
            password=STRONG_PASSWORD,
            hasher=_fast_hasher(),
        )
        assert isinstance(result, AdminResult)
        assert result.created is True
        assert result.promoted is False
        assert result.activated is True
        assert result.platform_role == "admin"
        assert result.is_active is True

        user = await _load_user(db, "admin@example.com")
        assert user is not None
        assert user.platform_role == "admin"
        assert user.is_active is True
        assert _fast_hasher().verify(STRONG_PASSWORD, user.password_hash)

    async def test_is_idempotent(self, db) -> None:
        first = await ensure_platform_admin(
            db,
            email="admin@example.com",
            password=STRONG_PASSWORD,
            hasher=_fast_hasher(),
        )
        second = await ensure_platform_admin(
            db,
            email="admin@example.com",
            password=STRONG_PASSWORD,
            hasher=_fast_hasher(),
        )
        assert first.user_id == second.user_id
        assert second.created is False
        assert second.password_updated is False
        assert second.platform_role == "admin"

        user = await _load_user(db, "admin@example.com")
        assert _fast_hasher().verify(STRONG_PASSWORD, user.password_hash)

    async def test_promotes_and_activates_existing_user(self, db) -> None:
        user_id = await _insert_user(
            db, email="teacher@example.com", password="Old-Password-1", is_active=False
        )
        result = await ensure_platform_admin(
            db,
            email="teacher@example.com",
            password=STRONG_PASSWORD,
            hasher=_fast_hasher(),
        )
        assert result.user_id == user_id
        assert result.created is False
        assert result.promoted is True
        assert result.activated is True
        assert result.password_updated is False  # 默认不改密码

        user = await _load_user(db, "teacher@example.com")
        assert user.platform_role == "admin"
        assert user.is_active is True
        assert _fast_hasher().verify("Old-Password-1", user.password_hash)
        assert not _fast_hasher().verify(STRONG_PASSWORD, user.password_hash)

    async def test_update_password_flag_rotates_hash(self, db) -> None:
        await _insert_user(db, email="teacher@example.com", password="Old-Password-1")
        result = await ensure_platform_admin(
            db,
            email="teacher@example.com",
            password=STRONG_PASSWORD,
            update_password=True,
            hasher=_fast_hasher(),
        )
        assert result.password_updated is True
        user = await _load_user(db, "teacher@example.com")
        assert _fast_hasher().verify(STRONG_PASSWORD, user.password_hash)

    async def test_second_admin_is_refused(self, db) -> None:
        await ensure_platform_admin(
            db,
            email="admin@example.com",
            password=STRONG_PASSWORD,
            hasher=_fast_hasher(),
        )
        await _insert_user(db, email="other@example.com", password="Other-Password-1")
        with pytest.raises(Conflict) as excinfo:
            await ensure_platform_admin(
                db,
                email="other@example.com",
                password=STRONG_PASSWORD,
                hasher=_fast_hasher(),
            )
        assert excinfo.value.code == "platform_admin_exists"

    async def test_result_never_contains_the_password(self, db) -> None:
        result = await ensure_platform_admin(
            db,
            email="admin@example.com",
            password=STRONG_PASSWORD,
            hasher=_fast_hasher(),
        )
        dump = json.dumps(result.to_dict(), ensure_ascii=False) + render(result)
        assert STRONG_PASSWORD not in dump
        assert "password_hash" not in dump
        assert "$2b$" not in dump

    async def test_weak_password_is_rejected_before_touching_the_db(self, db) -> None:
        with pytest.raises(ValidationFailed):
            await ensure_platform_admin(
                db,
                email="admin@example.com",
                password="short",
                hasher=_fast_hasher(),
            )
        assert await _load_user(db, "admin@example.com") is None