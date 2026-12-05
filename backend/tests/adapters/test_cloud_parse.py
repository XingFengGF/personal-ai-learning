"""Hermetic tests for the configurable cloud-parse HTTP adapter.

Every test injects ``httpx.MockTransport``: no socket is opened, no server is
started, the process environment is never mutated (an ``environ`` mapping is
injected instead). That is the whole point of the adapter's injectable client —
the "new provider = configuration" story is verified without a single packet.

Coverage map (project book 7.2 + task acceptance):

* three interlocks send nothing: ``enabled=false`` / ``live=false`` /
  missing ``base_url``;
* submit method, URL, auth header, body-template rendering;
* poll status mapping (success / failed / unknown / 4xx / 5xx / timeout) and
  ``max_polls`` convergence to ``failed``;
* ``response_map`` custom JSONPath, cost/confidence/外部任务号 passthrough;
* the API key comes only from the environment and never appears in errors or
  logs (``capsys`` + ``caplog``).
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from app.adapters.parse.base import ParseSource, ProviderDisabled
from app.adapters.parse.config import (
    CloudParseError,
    ProviderAuthError,
    ProviderConfigError,
    ProviderHTTPError,
    ProviderHttpConfig,
    ProviderProtocolError,
    ResponseMap,
    ProviderTimeout,
)
from app.adapters.parse.http_json import HttpJsonParseProvider
from app.adapters.parse.mapping import (
    extract_path,
    normalize_status,
    render_template,
    safe_snippet,
    to_poll_status,
)
from app.adapters.parse.registry import ParseProviderRegistry

CHANNEL = "edu_mark_agent"
KEY_ENV = "TEST_CLOUD_PARSE_API_KEY"
SECRET = "sk-live-test-secret-value-9f3c"
BASE = "https://parse.example.invalid/v1"
BODY_TEXT = "# 已脱敏正文\n\n第二段，含 [PII_1] 占位符"

RESPONSE_MAP = {
    "external_id": "$.data.task_id",
    "status": "$.data.status",
    "content": "$.data.result.markdown",
    "confidence": "$.data.result.confidence",
    "cost_credits": "$.data.usage.credits",
    "error": "$.error.message",
}


# --------------------------------------------------------------------- helpers
def _conf(**overrides: object) -> dict[str, object]:
    conf: dict[str, object] = {
        "adapter": "adapters.parse.edu",
        "enabled": True,
        "live": True,
        "base_url": BASE,
        "api_key_env": KEY_ENV,
        "auth_scheme": "bearer",
        "auth_header_name": "Authorization",
        "submit_path": "/jobs",
        "poll_path": "/jobs/{external_task_id}",
        "timeout_s": 5,
        "max_polls": 20,
        "submit_body_template": {"text": "{content}", "mime": "{mime}"},
        "response_map": dict(RESPONSE_MAP),
        "status_map": {},
    }
    conf.update(overrides)
    return conf


def _source(**overrides: object) -> ParseSource:
    values: dict[str, object] = {
        "source_type": "document",
        "source_id": "doc-1",
        "name": "paper.md",
        "mime": "text/markdown",
        "size_bytes": 42,
        "sha256": "a" * 64,
        "uri": "https://files.invalid/doc-1.md",
        "text": BODY_TEXT,
        "page_count": 3,
    }
    values.update(overrides)
    return ParseSource(**values)  # type: ignore[arg-type]


def _recorder(
    *,
    submit_payload: object = None,
    poll_payload: object = None,
) -> tuple[list[httpx.Request], object]:
    """Return (calls, handler); the handler records and answers deterministically."""

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "POST":
            payload = {"data": {"task_id": "ext-1"}} if submit_payload is None else submit_payload
        else:
            payload = _succeeded_payload() if poll_payload is None else poll_payload
        return httpx.Response(200, json=payload)

    return calls, handler


def _succeeded_payload() -> dict[str, object]:
    return {
        "data": {
            "task_id": "ext-1",
            "status": "done",
            "result": {"markdown": "## 解析结果", "confidence": 0.91},
            "usage": {"credits": 1.25},
        }
    }


def _provider(
    handler: object,
    *,
    conf: dict[str, object] | None = None,
    env: dict[str, str] | None = None,
    **kwargs: object,
) -> HttpJsonParseProvider:
    transport = httpx.MockTransport(handler) if handler is not None else None
    return HttpJsonParseProvider(
        CHANNEL,
        conf if conf is not None else _conf(),
        transport=transport,
        environ={KEY_ENV: SECRET} if env is None else env,
        **kwargs,
    )


# ------------------------------------------------------------- safety interlocks
def test_disabled_channel_is_never_constructed() -> None:
    with pytest.raises(ProviderDisabled) as excinfo:
        HttpJsonParseProvider(
            CHANNEL,
            _conf(enabled=False),
            transport=httpx.MockTransport(lambda request: pytest.fail("网络层不应被触达")),
            environ={KEY_ENV: SECRET},
        )
    assert excinfo.value.reason == "disabled"


def test_live_false_never_sends_submit_or_poll() -> None:
    calls, handler = _recorder()
    provider = _provider(handler, conf=_conf(live=False))

    with pytest.raises(ProviderDisabled) as submit_error:
        provider.submit(_source(), dict(provider.conf))
    with pytest.raises(ProviderDisabled) as poll_error:
        provider.poll("ext-1")

    assert submit_error.value.reason == "not_live"
    assert poll_error.value.reason == "not_live"
    assert calls == []


def test_missing_base_url_never_sends() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        calls.append(request)
        return httpx.Response(200, json={})

    with pytest.raises(ProviderDisabled) as excinfo:
        HttpJsonParseProvider(CHANNEL, _conf(base_url=""), transport=httpx.MockTransport(handler))
    assert excinfo.value.reason == "missing_endpoint"
    assert calls == []


def test_invalid_base_url_and_poll_path_are_rejected() -> None:
    with pytest.raises(ProviderDisabled) as base_error:
        HttpJsonParseProvider(CHANNEL, _conf(base_url="parse.example.invalid"))
    assert base_error.value.reason == "invalid_base_url"

    with pytest.raises(ProviderDisabled) as path_error:
        HttpJsonParseProvider(CHANNEL, _conf(poll_path="/jobs"))
    assert path_error.value.reason == "invalid_poll_path"


def test_lazy_client_is_not_created_at_construction() -> None:
    provider = _provider(None, conf=_conf())
    assert provider._client is None  # noqa: SLF001 - the invariant under test
    provider.close()


def test_registry_refuses_disabled_channel_before_building_provider() -> None:
    section = {
        "edu_mark_agent": {"adapter": "adapters.parse.edu", "enabled": False, "live": True},
    }

    class _Config:
        def get(self, space_id, section_name, default=None):  # noqa: ANN001
            return dict(section) if section_name == "parse_providers" else (default or {})

    calls: list[str] = []

    def factory(channel: str, conf: dict) -> HttpJsonParseProvider:  # pragma: no cover
        calls.append(channel)
        raise AssertionError("enabled=false 的通道不应到达适配器工厂")

    registry = ParseProviderRegistry(_Config(), http_provider_factory=factory)
    with pytest.raises(ProviderDisabled):
        registry.resolve(None, "edu_mark_agent")
    assert calls == []
    assert registry.is_available(None, "edu_mark_agent") is False


# ------------------------------------------------------------------- submit shape
def test_submit_uses_configured_method_url_auth_and_body_template() -> None:
    calls, handler = _recorder()
    provider = _provider(handler)
    external_id = provider.submit(_source(), dict(provider.conf))

    assert external_id == "ext-1"
    assert len(calls) == 1
    request = calls[0]
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}/jobs"
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    assert request.headers["accept"] == "application/json"
    body = json.loads(request.content)
    assert body == {"text": BODY_TEXT, "mime": "text/markdown"}
    assert SECRET not in request.content.decode("utf-8")
    assert SECRET not in str(request.url)


def test_submit_body_template_supports_file_url_and_typed_page_count() -> None:
    calls, handler = _recorder()
    conf = _conf(
        submit_body_template={
            "url": "{file_url}",
            "pages": "{page_count}",
            "channel": "{channel}",
            "note": "pages={page_count}",
        }
    )
    provider = _provider(handler, conf=conf)
    provider.submit(_source(), dict(provider.conf))

    body = json.loads(calls[0].content)
    assert body["url"] == "https://files.invalid/doc-1.md"
    assert body["pages"] == 3  # exact-token keeps the int type
    assert body["channel"] == CHANNEL
    assert body["note"] == "pages=3"  # embedded token renders as text


def test_submit_template_needing_a_missing_value_sends_nothing() -> None:
    calls, handler = _recorder()
    conf = _conf(submit_body_template={"url": "{file_url}", "text": "{content}"})
    provider = _provider(handler, conf=conf)

    with pytest.raises(ProviderConfigError) as excinfo:
        provider.submit(_source(uri=None), dict(provider.conf))
    assert "file_url" in str(excinfo.value)
    assert excinfo.value.retryable is False
    assert calls == []


def test_submit_auth_scheme_header_uses_raw_key_in_configured_header() -> None:
    calls, handler = _recorder()
    conf = _conf(auth_scheme="header", auth_header_name="X-API-Key")
    provider = _provider(handler, conf=conf)
    provider.submit(_source(), dict(provider.conf))

    request = calls[0]
    assert request.headers["x-api-key"] == SECRET
    assert "authorization" not in request.headers


def test_submit_auth_scheme_query_puts_key_in_query_only(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    calls, handler = _recorder()
    conf = _conf(auth_scheme="query", auth_query_param="access_token")
    provider = _provider(handler, conf=conf)
    provider.submit(_source(), dict(provider.conf))

    request = calls[0]
    assert request.url.params["access_token"] == SECRET
    assert "authorization" not in request.headers
    # httpx logs the full request line at INFO; the adapter's redaction filter
    # must have rewritten it before any handler saw it.
    assert SECRET not in caplog.text
    assert "***" in caplog.text


def test_api_key_is_read_from_environment_not_from_config() -> None:
    provider = _provider(_recorder()[1])
    # The configuration object keeps the variable *name* only.
    assert provider.config.api_key_env == KEY_ENV
    assert SECRET not in repr(provider.config)
    assert SECRET not in str(provider.config.__dict__ if hasattr(provider.config, "__dict__") else "")
    assert provider.config.api_key({KEY_ENV: SECRET}) == SECRET


def test_missing_api_key_is_readable_and_leaks_no_config_value() -> None:
    calls, handler = _recorder()
    provider = _provider(handler, env={})

    with pytest.raises(ProviderAuthError) as excinfo:
        provider.submit(_source(), dict(provider.conf))
    message = str(excinfo.value)
    assert KEY_ENV in message  # names the variable, never the value
    assert SECRET not in message
    assert excinfo.value.retryable is False
    assert calls == []


def test_submit_external_id_uses_custom_response_map_path() -> None:
    calls, handler = _recorder(submit_payload={"payload": {"jobs": [{"id": "task-42"}]}})
    conf = _conf(
        response_map={**RESPONSE_MAP, "external_id": "$.payload.jobs[0].id"},
    )
    provider = _provider(handler, conf=conf)
    assert provider.submit(_source(), dict(provider.conf)) == "task-42"


def test_submit_without_external_id_is_a_non_retryable_protocol_error() -> None:
    calls, handler = _recorder(submit_payload={"ok": True})
    provider = _provider(handler)

    with pytest.raises(ProviderProtocolError) as excinfo:
        provider.submit(_source(), dict(provider.conf))
    assert excinfo.value.retryable is False
    assert "response_map.external_id" in str(excinfo.value)


def test_binary_source_is_rejected_without_any_request() -> None:
    calls, handler = _recorder()
    provider = _provider(handler)

    with pytest.raises(ProviderDisabled) as excinfo:
        provider.submit(_source(text=None, uri=None), dict(provider.conf))
    assert excinfo.value.reason == "binary_source_unsupported"
    assert calls == []


# ------------------------------------------------------------------- poll mapping
def test_poll_success_returns_protocol_status_and_payload() -> None:
    calls, handler = _recorder()
    provider = _provider(handler)

    result = provider.poll("ext-1")

    assert result.status == "succeeded"
    assert result.confidence == 0.91
    assert result.cost_credits == 1.25
    assert result.retry_after_seconds is None
    assert result.payload["normalized_status"] == "succeeded"
    assert result.payload["external_task_id"] == "ext-1"
    assert result.payload["provider_status"] == "done"
    # No page_count in the body: derived from the returned nodes (page 1).
    assert result.payload["page_count"] == 1
    assert [node["content"] for node in result.payload["nodes"]] == ["## 解析结果"]
    assert str(calls[0].url) == f"{BASE}/jobs/ext-1"
    assert calls[0].method == "GET"


def test_poll_failed_status_carries_redacted_provider_error() -> None:
    payload = {"data": {"status": "error"}, "error": {"message": "page 3 unreadable"}}
    calls, handler = _recorder(poll_payload=payload)
    provider = _provider(handler)

    result = provider.poll("ext-1")
    assert result.status == "failed"
    assert result.error is not None and "page 3 unreadable" in result.error
    assert result.payload["normalized_status"] == "failed"


def test_poll_cancelled_status_is_terminal() -> None:
    calls, handler = _recorder(poll_payload={"data": {"status": "canceled"}})
    provider = _provider(handler)
    assert provider.poll("ext-1").status == "cancelled"


@pytest.mark.parametrize(
    ("vendor_status", "protocol_status"),
    [
        ("queued", "pending"),
        ("submitted", "pending"),
        ("polling", "pending"),
        ("running", "pending"),
        ("in_progress", "pending"),
        ("succeeded", "succeeded"),
        ("done", "succeeded"),
        ("failed", "failed"),
        ("error", "failed"),
        ("cancelled", "cancelled"),
        ("没见过的状态", "pending"),
    ],
)
def test_poll_status_map_collapses_to_four_protocol_states(
    vendor_status: str, protocol_status: str
) -> None:
    calls, handler = _recorder(poll_payload={"data": {"status": vendor_status}})
    provider = _provider(handler)

    result = provider.poll("ext-1")
    assert result.status == protocol_status
    assert result.status in {"pending", "succeeded", "failed", "cancelled"}
    if protocol_status == "pending":
        assert result.payload["normalized_status"] in {"queued", "submitted", "polling"}


def test_configured_status_map_overrides_builtin_vocabulary() -> None:
    calls, handler = _recorder(poll_payload={"data": {"status": "FINISHED_PARSING"}})
    conf = _conf(status_map={"finished_parsing": "succeeded"})
    provider = _provider(handler, conf=conf)

    result = provider.poll("ext-1")
    assert result.status == "succeeded"
    assert result.payload["provider_status"] == "finished_parsing"


def test_poll_unknown_status_counts_then_converges_to_failed() -> None:
    calls, handler = _recorder(poll_payload={"data": {"status": "quantum_flux"}})
    provider = _provider(handler, conf=_conf(max_polls=2))

    first = provider.poll("ext-1")
    second = provider.poll("ext-1")
    third = provider.poll("ext-1")

    assert first.status == "pending" and first.payload["normalized_status"] == "polling"
    assert second.status == "pending"
    assert third.status == "failed"
    assert third.error is not None and "unknown_status_budget_exceeded" in third.error
    assert third.payload["unknown_status"] == "quantum_flux"
    assert len(calls) == 3


def test_max_polls_converges_known_pending_to_failed() -> None:
    calls, handler = _recorder(poll_payload={"data": {"status": "running"}})
    provider = _provider(handler, conf=_conf(max_polls=2))

    assert provider.poll("ext-1").status == "pending"
    assert provider.poll("ext-1").status == "pending"
    exhausted = provider.poll("ext-1")

    assert exhausted.status == "failed"
    assert exhausted.error is not None and "max_polls_exceeded" in exhausted.error
    assert len(calls) == 3


def test_poll_4xx_is_not_retryable() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(400, json={"error": "bad request"})

    provider = _provider(handler)
    with pytest.raises(ProviderHTTPError) as excinfo:
        provider.poll("ext-1")

    assert excinfo.value.status == 400
    assert excinfo.value.retryable is False
    assert "bad request" not in str(excinfo.value)  # provider body is not echoed
    assert len(calls) == 1  # the adapter never retries internally


def test_poll_401_is_non_retryable_auth_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid key"})

    provider = _provider(handler)
    with pytest.raises(ProviderHTTPError) as excinfo:
        provider.poll("ext-1")
    assert excinfo.value.code == "provider_unauthorized"
    assert excinfo.value.retryable is False


def test_poll_5xx_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream down")

    provider = _provider(handler)
    with pytest.raises(ProviderHTTPError) as excinfo:
        provider.poll("ext-1")
    assert excinfo.value.status == 503
    assert excinfo.value.retryable is True
    assert "upstream down" not in str(excinfo.value)


def test_poll_timeout_is_retryable_and_hides_url_and_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(f"timeout for {request.url}")

    provider = _provider(handler)
    with pytest.raises(ProviderTimeout) as excinfo:
        provider.poll("ext-1")

    message = str(excinfo.value)
    assert excinfo.value.retryable is True
    assert SECRET not in message
    assert "http" not in message.lower()
    assert excinfo.value.__cause__ is None  # never chain the raw httpx error


def test_poll_retry_after_header_is_exposed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": {"status": "running"}},
            headers={"Retry-After": "7"},
        )

    provider = _provider(handler)
    result = provider.poll("ext-1")
    assert result.status == "pending"
    assert result.retry_after_seconds == 7.0


def test_cost_credits_pass_through_even_on_intermediate_polls() -> None:
    payload = {"data": {"status": "running", "usage": {"credits": 0.4}}}
    calls, handler = _recorder(poll_payload=payload)
    provider = _provider(handler)

    result = provider.poll("ext-1")
    assert result.status == "pending"
    assert result.cost_credits == 0.4


# ------------------------------------------------------------------ observability
def test_logs_and_errors_never_contain_key_or_source_text(capsys, caplog) -> None:
    caplog.set_level(logging.DEBUG)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"data": {"task_id": "ext-77"}})
        return httpx.Response(500, text="server exploded, echoing nothing")

    provider = _provider(handler)
    provider.submit(_source(), dict(provider.conf))
    with pytest.raises(CloudParseError) as excinfo:
        provider.poll("ext-77")

    captured = capsys.readouterr()
    haystack = "\n".join([caplog.text, captured.out, captured.err, str(excinfo.value)])
    assert SECRET not in haystack
    assert "已脱敏正文" not in haystack
    assert "second" not in haystack.lower()
    # The failure itself is observable without leaking anything.
    assert "provider_server_error" in haystack or "HTTP 500" in haystack


def test_async_client_injection_is_supported() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"data": {"task_id": "ext-async"}})

    async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        provider = HttpJsonParseProvider(
            CHANNEL,
            _conf(),
            client=async_client,
            environ={KEY_ENV: SECRET},
        )
        assert provider.submit(_source(), dict(provider.conf)) == "ext-async"
        assert len(calls) == 1
    finally:
        asyncio.run(async_client.aclose())


# ------------------------------------------------------------------ pure mapping
def test_extract_path_subset_and_missing_values() -> None:
    payload = {"data": {"items": [{"markdown": "第一段"}], "usage": {"credits": 2}}}
    assert extract_path(payload, "$.data.items[0].markdown") == "第一段"
    assert extract_path(payload, "data.usage.credits") == 2
    assert extract_path(payload, "$.data.missing.deep") is None
    assert extract_path(payload, "$.data.items[5]") is None
    assert extract_path(payload, "") is None
    assert extract_path(payload, "$$.data") is None


def test_normalize_status_and_contract_mapping() -> None:
    assert normalize_status(" DONE ") == ("succeeded", "done")
    assert normalize_status("nope") == (None, "nope")
    assert normalize_status("finished", {"finished": "succeeded"})[0] == "succeeded"
    assert to_poll_status("queued") == "pending"
    assert to_poll_status("submitted") == "pending"
    assert to_poll_status("polling") == "pending"
    assert to_poll_status("succeeded") == "succeeded"
    assert to_poll_status("failed") == "failed"
    assert to_poll_status("cancelled") == "cancelled"


def test_render_template_keeps_unknown_braces_and_types() -> None:
    rendered = render_template(
        {"a": "{content}", "b": "{n}", "c": "x-{n}", "d": "{unknown}", "e": [1, "{n}"]},
        {"content": "正文", "n": 7},
    )
    assert rendered == {"a": "正文", "b": 7, "c": "x-7", "d": "{unknown}", "e": [1, 7]}


def test_response_map_falls_back_to_defaults_for_missing_keys() -> None:
    response_map = ResponseMap.from_conf({"external_id": "$.id"})
    assert response_map.external_id == "$.id"
    assert response_map.status == "$.status"
    assert ResponseMap.from_conf({"nodes": "$.blocks"}).nodes == "$.blocks"


def test_config_ignores_non_string_overrides() -> None:
    config = ProviderHttpConfig.from_conf(
        CHANNEL,
        _conf(
            timeout_s="not-a-number",
            max_polls="2",
            status_map={"bad": 1},
            response_map={"external_id": 42},
        ),
    )
    from app.adapters.parse.config import DEFAULT_TIMEOUT_S

    assert config.timeout_s == DEFAULT_TIMEOUT_S
    assert config.max_polls == 2
    assert config.status_map == {}
    assert config.response_map.external_id == "$.task_id"


def test_safe_snippet_truncates_and_flattens() -> None:
    assert safe_snippet("  a \n b  ") == "a b"
    assert len(safe_snippet("x" * 1000)) == 200