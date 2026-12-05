"""AI 接入配置：模型发现（``GET /v1/models``）与 space LLM 配置读写。

约束（与仓库其它模块测试一致）：

* **不联网**：网关一律走 ``httpx.MockTransport``，启动探活也只打内存 transport；
* **不落真实 Key**：``SECRET`` 只用于断言「不回传前端 / 不进响应」；
* 每个用例自建应用（同一 ``tmp_path`` 下独立的 SQLite 文件），互不影响。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.llm_gateway import (
    MODEL_REASON_BAD_PAYLOAD,
    MODEL_REASON_NOT_CONFIGURED,
    MODEL_REASON_TIMEOUT,
    MODEL_REASON_UNAUTHORIZED,
    MODEL_REASON_UNREACHABLE,
    GatewayConfig,
    LLMGatewayAdapter,
)
from app.kernel.config.settings import Settings
from app.main import create_app
from app.modules.tutor import module as tutor_module

SECRET = "sk-test-secret-value-never-expose"
MODEL_IDS = ["tutor_main", "tutor_lite", "embed"]
MODELS_BODY: list[dict[str, Any]] = [
    {"id": "tutor_main", "owned_by": "gateway"},
    {"id": "tutor_lite", "owned_by": "gateway"},
    {"id": "embed", "owned_by": "gateway"},
]


class FakeGateway:
    """可切换行为的假网关，记录调用与鉴权头（断言 Key 只走 header）。"""

    def __init__(self, mode: str = "ok") -> None:
        self.mode = mode
        self.calls = 0
        self.auth_headers: list[str | None] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        self.auth_headers.append(request.headers.get("authorization"))
        if self.mode == "unauthorized":
            return httpx.Response(401, json={"error": {"message": "invalid key"}})
        if self.mode == "timeout":
            raise httpx.TimeoutException("gateway timeout", request=request)
        if self.mode == "unreachable":
            raise httpx.ConnectError("connection refused", request=request)
        if self.mode == "bad_json":
            return httpx.Response(200, text="<html>not json</html>")
        return httpx.Response(200, json={"object": "list", "data": MODELS_BODY})


def adapter_for(
    fake: FakeGateway,
    *,
    ttl: float = 60.0,
    base_url: str = "http://gateway.test",
    clock: Callable[[], float] | None = None,
) -> LLMGatewayAdapter:
    return LLMGatewayAdapter(
        GatewayConfig(base_url=base_url, api_key=SECRET, models_ttl_s=ttl),
        transport=httpx.MockTransport(fake.handler),
        clock=clock,
    )


def api_headers(space_id: UUID | None = None, role: str = "owner") -> dict[str, str]:
    return {
        "X-Space-Id": str(space_id or uuid4()),
        "X-User-Id": str(uuid4()),
        "X-Role": role,
    }


@pytest.fixture
def ai_client(tmp_path, monkeypatch):
    """按用例构建 TestClient；``fake`` 非空时用 MockTransport 替换网关工厂。"""

    created: list[tuple[TestClient, FastAPI]] = []

    def _build(
        *,
        fake: FakeGateway | None = None,
        base_url: str = "http://gateway.test",
        api_key: str = SECRET,
        default_model: str = "tutor_main",
        ttl: int = 60,
    ) -> TestClient:
        index = len(created)
        settings = Settings(
            env="test",
            database_url=f"sqlite+aiosqlite:///{tmp_path / f'ai-{index}.db'}",
            jwt_secret="test-only-secret-that-is-at-least-32-bytes",
            jwt_algorithm="HS256",
            dev_auth_enabled=True,
            cors_origins=[],
            gateway_base_url=base_url,
            gateway_api_key=api_key,
            gateway_default_model=default_model,
            gateway_models_ttl_s=ttl,
        )
        application = create_app(settings=settings)
        asyncio.run(application.state.db.create_all())
        if fake is not None:
            monkeypatch.setattr(
                tutor_module,
                "build_gateway",
                lambda settings, _fake=fake: LLMGatewayAdapter(
                    GatewayConfig(
                        base_url=settings.gateway_base_url,
                        api_key=settings.gateway_api_key,
                        models_ttl_s=float(settings.gateway_models_ttl_s),
                    ),
                    transport=httpx.MockTransport(_fake.handler),
                ),
            )
        client = TestClient(application)
        client.__enter__()
        created.append((client, application))
        return client

    yield _build

    for client, application in created:
        try:
            client.__exit__(None, None, None)
        finally:
            asyncio.run(application.state.db.dispose())


# =================================================== 适配器：模型发现 + 缓存
class TestGatewayModelDiscovery:
    async def test_list_models_success_parses_entries(self) -> None:
        fake = FakeGateway()
        adapter = adapter_for(fake)

        catalog = await adapter.list_models()

        assert catalog.available is True
        assert catalog.ids == tuple(MODEL_IDS)
        assert catalog.models[0].owned_by == "gateway"
        assert catalog.reason is None
        assert catalog.cached is False
        # Key 只出现在请求头，不会出现在结果里。
        assert fake.auth_headers == [f"Bearer {SECRET}"]
        assert SECRET not in str(catalog.as_dict())
        await adapter.aclose()

    async def test_list_models_401_is_structured_not_raised(self) -> None:
        adapter = adapter_for(FakeGateway(mode="unauthorized"))

        catalog = await adapter.list_models()

        assert catalog.available is False
        assert catalog.reason == MODEL_REASON_UNAUTHORIZED
        assert catalog.status_code == 401
        assert catalog.hint
        await adapter.aclose()

    async def test_list_models_timeout_is_structured(self) -> None:
        adapter = adapter_for(FakeGateway(mode="timeout"))

        catalog = await adapter.list_models()

        assert catalog.available is False
        assert catalog.reason == MODEL_REASON_TIMEOUT
        await adapter.aclose()

    async def test_list_models_transport_error_is_unreachable(self) -> None:
        adapter = adapter_for(FakeGateway(mode="unreachable"))

        catalog = await adapter.list_models()

        assert catalog.available is False
        assert catalog.reason == MODEL_REASON_UNREACHABLE
        await adapter.aclose()

    async def test_list_models_bad_payload(self) -> None:
        adapter = adapter_for(FakeGateway(mode="bad_json"))

        catalog = await adapter.list_models()

        assert catalog.available is False
        assert catalog.reason == MODEL_REASON_BAD_PAYLOAD
        await adapter.aclose()

    async def test_list_models_unconfigured_makes_no_request(self) -> None:
        fake = FakeGateway()
        adapter = LLMGatewayAdapter(
            GatewayConfig(base_url="", api_key=SECRET),
            transport=httpx.MockTransport(fake.handler),
        )

        catalog = await adapter.list_models()

        assert catalog.available is False
        assert catalog.reason == MODEL_REASON_NOT_CONFIGURED
        assert fake.calls == 0
        await adapter.aclose()

    async def test_list_models_cache_hit_within_ttl(self) -> None:
        now = [100.0]
        fake = FakeGateway()
        adapter = adapter_for(fake, ttl=60.0, clock=lambda: now[0])

        first = await adapter.list_models()
        second = await adapter.list_models()

        assert fake.calls == 1
        assert first.cached is False
        assert second.cached is True
        await adapter.aclose()

    async def test_list_models_force_bypasses_cache(self) -> None:
        fake = FakeGateway()
        adapter = adapter_for(fake, ttl=60.0)

        await adapter.list_models()
        forced = await adapter.list_models(force=True)

        assert fake.calls == 2
        assert forced.cached is False
        await adapter.aclose()

    async def test_list_models_cache_expires_after_ttl(self) -> None:
        now = [100.0]
        fake = FakeGateway()
        adapter = adapter_for(fake, ttl=60.0, clock=lambda: now[0])

        await adapter.list_models()
        cached = await adapter.list_models()
        now[0] += 60.5
        refreshed = await adapter.list_models()

        assert cached.cached is True
        assert refreshed.cached is False
        assert fake.calls == 2
        await adapter.aclose()


# ============================================================ HTTP：模型发现
class TestModelsEndpoint:
    def test_lists_models_and_passes_default_model(self, ai_client) -> None:
        fake = FakeGateway()
        client = ai_client(fake=fake)

        response = client.get("/api/v1/tutor/llm/models", headers=api_headers())

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["available"] is True
        assert [model["id"] for model in body["models"]] == MODEL_IDS
        assert body["default_model"] == "tutor_main"
        assert body["base_url_configured"] is True
        assert body["api_key_configured"] is True
        assert body["cached"] is False
        assert body["reason"] is None
        assert SECRET not in response.text

    def test_reports_cached_then_force_refetches(self, ai_client) -> None:
        fake = FakeGateway()
        client = ai_client(fake=fake)
        headers = api_headers()

        first = client.get("/api/v1/tutor/llm/models", headers=headers).json()
        second = client.get("/api/v1/tutor/llm/models", headers=headers).json()
        calls_before = fake.calls
        forced = client.get(
            "/api/v1/tutor/llm/models",
            params={"force": "true"},
            headers=headers,
        ).json()

        assert first["cached"] is False
        assert second["cached"] is True
        assert forced["cached"] is False
        assert fake.calls == calls_before + 1

    def test_unconfigured_gateway_returns_unavailable(self, ai_client) -> None:
        client = ai_client(fake=None, base_url="", api_key="", default_model="")

        response = client.get("/api/v1/tutor/llm/models", headers=api_headers())

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["available"] is False
        assert body["reason"] == MODEL_REASON_NOT_CONFIGURED
        assert body["base_url_configured"] is False
        assert body["api_key_configured"] is False
        assert body["default_model"] == ""
        assert body["models"] == []

    def test_unauthorized_gateway_reports_reason(self, ai_client) -> None:
        client = ai_client(fake=FakeGateway(mode="unauthorized"))

        response = client.get("/api/v1/tutor/llm/models", headers=api_headers())

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["available"] is False
        assert body["reason"] == MODEL_REASON_UNAUTHORIZED
        assert SECRET not in response.text


# ======================================================= HTTP：配置读取与鉴权
class TestConfigEndpoint:
    def test_owner_reads_overview_without_api_key(self, ai_client) -> None:
        client = ai_client(fake=FakeGateway())
        headers = api_headers()

        response = client.get("/api/v1/tutor/llm/config", headers=headers)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["space_id"] == headers["X-Space-Id"]
        # 未落库时返回 config registry 的默认预设（有效值），并标记 present=False。
        assert isinstance(body["model_alias"], str)
        assert body["config_present"] is False
        assert body["base_url"] == "http://gateway.test"
        assert body["has_api_key"] is True
        assert body["default_model"] == "tutor_main"
        assert body["models_available"] is True
        assert [model["id"] for model in body["available_models"]] == MODEL_IDS
        assert SECRET not in response.text

    def test_member_can_still_list_models(self, ai_client) -> None:
        client = ai_client(fake=FakeGateway())

        response = client.get(
            "/api/v1/tutor/llm/models",
            headers=api_headers(role="member"),
        )

        assert response.status_code == 200, response.text
        assert response.json()["available"] is True
        assert SECRET not in response.text

    def test_member_cannot_read_overview(self, ai_client) -> None:
        client = ai_client(fake=FakeGateway())

        response = client.get(
            "/api/v1/tutor/llm/config",
            headers=api_headers(role="member"),
        )

        assert response.status_code == 403
        assert response.json()["error"]["code"] == "admin_required"
        assert SECRET not in response.text

    def test_member_cannot_save_config(self, ai_client) -> None:
        fake = FakeGateway()
        client = ai_client(fake=fake)
        calls_before = fake.calls

        response = client.put(
            "/api/v1/tutor/llm/config",
            json={"model_alias": "tutor_main"},
            headers=api_headers(role="member"),
        )

        assert response.status_code == 403
        assert response.json()["error"]["code"] == "admin_required"
        # 权限检查在网关调用之前，避免非管理员探测网关状态。
        assert fake.calls == calls_before


# ======================================================= HTTP：配置保存与校验
class TestConfigSave:
    def test_valid_model_is_saved_and_reflected(self, ai_client) -> None:
        client = ai_client(fake=FakeGateway())
        headers = api_headers()

        response = client.put(
            "/api/v1/tutor/llm/config",
            json={
                "model_alias": "tutor_main",
                "fallback_alias": "tutor_lite",
                "max_tokens": 900,
                "temperature": 0.2,
                "enabled": True,
            },
            headers=headers,
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["model_alias"] == "tutor_main"
        assert body["warning"] is None
        assert SECRET not in response.text

        overview = client.get("/api/v1/tutor/llm/config", headers=headers).json()
        assert overview["model_alias"] == "tutor_main"
        assert overview["fallback_alias"] == "tutor_lite"
        assert overview["max_tokens"] == 900
        assert overview["temperature"] == pytest.approx(0.2)
        assert overview["enabled"] is True
        assert overview["config_present"] is True

    def test_unknown_model_is_rejected_with_available_list(self, ai_client) -> None:
        client = ai_client(fake=FakeGateway())

        response = client.put(
            "/api/v1/tutor/llm/config",
            json={"model_alias": "gpt-not-in-gateway"},
            headers=api_headers(),
        )

        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "unknown_model"
        assert error["details"]["model_alias"] == "gpt-not-in-gateway"
        assert MODEL_IDS[0] in error["details"]["available_models"]

    def test_unreachable_gateway_saves_with_warning(self, ai_client) -> None:
        client = ai_client(fake=FakeGateway(mode="unreachable"))
        headers = api_headers()

        response = client.put(
            "/api/v1/tutor/llm/config",
            json={"model_alias": "tutor_main", "max_tokens": 512},
            headers=headers,
        )

        assert response.status_code == 200, response.text
        assert response.json()["warning"] == "gateway_unreachable_validation_skipped"

        overview = client.get("/api/v1/tutor/llm/config", headers=headers).json()
        assert overview["model_alias"] == "tutor_main"
        assert overview["max_tokens"] == 512
        assert overview["config_present"] is True

    def test_unconfigured_gateway_saves_with_warning(self, ai_client) -> None:
        client = ai_client(fake=None, base_url="", api_key="", default_model="")

        response = client.put(
            "/api/v1/tutor/llm/config",
            json={"model_alias": "tutor_main"},
            headers=api_headers(),
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["warning"] == "gateway_unreachable_validation_skipped"
        assert body["base_url"] == ""
        assert body["has_api_key"] is False