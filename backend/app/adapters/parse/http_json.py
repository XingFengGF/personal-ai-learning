"""Configurable JSON-over-HTTP adapter for cloud document parsing channels.

Every logical channel from ``parse_routing`` (``edu_mark_agent``,
``cn_doc_parse``, ``general_vl``, ``academic_latex``) maps to this one adapter.
The vendor is *configuration*: endpoint, auth, request body and response paths
all come from ``config_registry.parse_providers.<channel>`` — see
:mod:`app.adapters.parse.config`. Adding a provider means editing JSON plus an
environment variable, not writing Python (project book 7.2, "换供应商 = 改配置").

Safety interlocks, in execution order::

    enabled=false        -> registry never builds the provider (no request path)
    base_url missing     -> ProviderDisabled at construction
    live=false           -> ProviderDisabled("not_live") on submit/poll
    api_key_env unset    -> ProviderAuthError, readable, key value never logged
    PII gate is upstream -> the pipeline scrubs, then passes ``source.text``

This adapter receives only already-gated sources: the pipeline runs
``PiiGate.scrub`` on text before ``submit``. A **text** source must carry
``source.text``; a **binary** source (PDF / PNG / JPEG) carries a
``source.uri`` (object-storage key / signed URL) and is submitted through the
configured ``submit_body_template`` (e.g. ``{"file_url": "{file_url}"}``). A
source with neither is refused with ``binary_source_unsupported`` before any
request, which is what keeps the "no URL, no upload" interlock structural.

Design rules encoded here (mirroring ``app/adapters/llm_gateway.py``):

* **No retry storm.** Timeouts, transport errors, 5xx and 429 become errors with
  ``retryable=True``; 4xx and protocol errors become ``retryable=False``. This
  adapter never sleeps and never loops.
* **No client at import time.** ``httpx`` is imported lazily and the client is
  created on first request, so a disabled channel does not even import it.
* **Injectable client/transport.** Tests pass ``httpx.MockTransport`` (or a
  pre-built ``httpx.Client`` / ``httpx.AsyncClient``) and never touch the
  network. The protocol is synchronous (the pipeline calls ``submit``/``poll``
  through ``asyncio.to_thread``), so a sync ``httpx.Client`` is the default; an
  injected ``AsyncClient`` is driven with ``asyncio.run`` for parity and is
  rejected with a clear error if called from a running event loop.
* **Nothing sensitive in logs.** No key, no URL (query auth embeds the key), no
  source body, no raw provider body. Provider error text is redacted and cut to
  a snippet before it is stored on an exception.

Status normalization: provider words become ``queued/submitted/polling/
succeeded/failed/cancelled`` (``mapping.normalize_status``), then collapse to
the kernel's four-state protocol. Unknown words count as ``polling`` and are
counted per external task; more than ``max_polls`` unknown answers → ``failed``.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Mapping
from typing import Any

from app.adapters.parse.base import (
    ParsePollResult,
    ParseProvider,
    ParseSource,
    ProviderDisabled,
)
from app.adapters.parse.config import (
    SUBMIT_TEMPLATE_TOKENS,
    CloudParseError,
    ProviderConfigError,
    ProviderHTTPError,
    ProviderHttpConfig,
    ProviderProtocolError,
    ProviderTimeout,
    ProviderTransportError,
)
from app.adapters.parse.mapping import (
    REDACTED,
    TERMINAL_STATUSES,
    error_text,
    extract_path,
    normalize_status,
    redact_secrets,
    render_template,
    safe_snippet,
    template_tokens,
    to_poll_status,
)

logger = logging.getLogger(__name__)

#: Statuses that mean "come back later" rather than "your request is wrong".
#: 429 is the deliberate exception to "4xx is not retried": rate limiting is
#: transient, and the pipeline's backoff is the right response.
RETRYABLE_STATUSES: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})

#: Guard rails so one malicious/looping vendor body cannot fan out.
_MAX_NODES = 5_000
#: Upper bound on per-task poll counters kept in memory. Terminal tasks are
#: forgotten immediately; this only trims abandoned task ids.
_MAX_TRACKED_TASKS = 4_096


# --------------------------------------------------------------- log redaction
class _SecretRedactingFilter(logging.Filter):
    """Strip registered secrets from log records of HTTP libraries.

    ``httpx`` emits ``HTTP Request: GET <url>`` at INFO, and query-string auth
    puts the API key in exactly that URL. Rather than trusting every deployment
    to silence that logger (and ``httpcore``'s DEBUG traces, which can echo
    headers), the adapter registers its key here: the record is rewritten with
    ``***`` before any handler formats it. With no registered secret the filter
    is a no-op, so unrelated httpx users are unaffected.
    """

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._secrets: set[str] = set()

    def register(self, secrets: tuple[str, ...]) -> None:
        fresh = {secret for secret in secrets if secret}
        if not fresh:
            return
        with self._lock:
            self._secrets |= fresh

    def filter(self, record: logging.LogRecord) -> bool:
        with self._lock:
            secrets = tuple(self._secrets)
        if not secrets:
            return True
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - never break logging over a weird record
            return True
        redacted = message
        for secret in secrets:
            if secret in redacted:
                redacted = redacted.replace(secret, REDACTED)
        if redacted != message:
            record.msg = redacted
            record.args = None
        return True


_SECRET_FILTER = _SecretRedactingFilter()
_SECRET_FILTER_TARGETS: tuple[str, ...] = (
    "httpx",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "httpcore.socks",
)
_SECRET_FILTER_LOCK = threading.Lock()
_SECRET_FILTER_INSTALLED: set[str] = set()


def _register_log_redaction(secrets: tuple[str, ...]) -> None:
    """Install the redaction filter once per logger name (idempotent)."""

    if not any(secrets):
        return
    _SECRET_FILTER.register(secrets)
    with _SECRET_FILTER_LOCK:
        for name in _SECRET_FILTER_TARGETS:
            if name in _SECRET_FILTER_INSTALLED:
                continue
            logging.getLogger(name).addFilter(_SECRET_FILTER)
            _SECRET_FILTER_INSTALLED.add(name)


class HttpJsonParseProvider(ParseProvider):
    """JSON-over-HTTP adapter with an explicit ``live`` safety interlock."""

    external = True

    def __init__(
        self,
        channel: str,
        channel_conf: Mapping[str, Any],
        *,
        client: Any | None = None,
        transport: Any | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        """Build a provider from one channel's configuration.

        Raises :class:`ProviderDisabled` when the channel is disabled or has no
        usable ``base_url`` — before any HTTP machinery exists.

        ``client``/``transport`` exist for tests (``httpx.MockTransport``) and
        are never required in production. ``environ`` is an injectable environment
        mapping so tests never mutate the process environment.
        """

        self.channel = channel
        self.conf: dict[str, Any] = dict(channel_conf) if channel_conf else {}
        self.config = ProviderHttpConfig.from_conf(channel, self.conf)
        # Backwards-compatible attributes from the placeholder implementation.
        self.base_url = self.config.base_url
        self.live = self.config.live

        self._client = client
        self._owns_client = False
        self._transport = transport
        self._environ: Mapping[str, str] | None = environ
        self._client_lock = threading.Lock()
        self._state_lock = threading.Lock()
        #: external_task_id -> number of polls already issued.
        self._polls: dict[str, int] = {}
        #: external_task_id -> number of consecutive unrecognized statuses.
        self._unknown: dict[str, int] = {}

    # -------------------------------------------------------------- attributes
    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def __repr__(self) -> str:  # pragma: no cover - debugging aid, never logged
        return (
            f"<HttpJsonParseProvider channel={self.channel!r} "
            f"live={self.config.live} base_url={self.config.base_url!r}>"
        )

    # ------------------------------------------------------------------ budget
    def estimate_credits(self, source: ParseSource, channel_conf: dict[str, Any]) -> float:
        per_page = _as_float(channel_conf.get("estimated_credits_per_page"), 0.0)
        base = _as_float(channel_conf.get("estimated_credits"), 0.0)
        return round(base + per_page * max(source.page_count, 1), 6)

    # ------------------------------------------------------------------ submit
    def submit(self, source: ParseSource, channel_conf: dict[str, Any]) -> str:
        """Submit one already-scrubbed source and return the external task id."""

        config = self._resolve_config(channel_conf)
        self._require_live(config)
        # 二进制来源必须带上对象存储 URI（签名 URL / file_url）；两者都没有时
        # 宁可拒绝也不发一个没有载荷的请求。
        if source.text is None and not source.uri:
            raise ProviderDisabled(
                self.channel,
                "binary_source_unsupported",
                details={
                    "hint": (
                        "云解析通道需要 source.text（已脱敏文本）或 source.uri"
                        "（对象存储 key / 签名 URL）；二进制直传尚未拿到可外发 URL"
                    )
                },
            )

        body = self._build_submit_body(config, source)
        headers, params = self._authorized_request(config)
        response = self._send(
            config,
            config.submit_method,
            config.endpoint(config.submit_path),
            headers=headers,
            params=params,
            json_body=body,
            action="submit",
        )
        self._raise_for_status(response, action="submit")
        payload = self._json_object(response, action="submit")

        raw_external_id = extract_path(payload, config.response_map.external_id)
        external_id = "" if raw_external_id is None else str(raw_external_id).strip()
        if not external_id:
            raise ProviderProtocolError(
                self.channel,
                "submit_without_external_id",
                "提交响应缺少外部任务号：请核对 response_map.external_id",
            )
        with self._state_lock:
            self._polls.setdefault(external_id, 0)
            self._unknown.setdefault(external_id, 0)
        logger.info(
            "云解析提交成功: channel=%s external_id=%s http_status=%s",
            self.channel,
            external_id,
            response.status_code,
        )
        return external_id

    # -------------------------------------------------------------------- poll
    def poll(self, external_task_id: str) -> ParsePollResult:
        """Return the current state of one external task (never raises on 2xx)."""

        config = self.config
        self._require_live(config)
        key = str(external_task_id)
        headers, params = self._authorized_request(config)
        response = self._send(
            config,
            config.poll_method,
            config.poll_endpoint(key),
            headers=headers,
            params=params,
            json_body=None,
            action="poll",
        )
        self._raise_for_status(response, action="poll")
        payload = self._json_object(response, action="poll")

        response_map = config.response_map
        raw_status = extract_path(payload, response_map.status)
        normalized, raw_key = normalize_status(raw_status, config.status_map)
        unknown = normalized is None
        effective = "polling" if normalized is None else normalized

        confidence = _as_optional_float(extract_path(payload, response_map.confidence))
        cost = _as_optional_float(extract_path(payload, response_map.cost_credits))
        error = self._redact(error_text(extract_path(payload, response_map.error)))
        retry_after = _retry_after_seconds(response)

        polls, unknown_count = self._record_poll(key, unknown=unknown)
        logger.info(
            "云解析轮询: channel=%s external_id=%s normalized=%s polls=%d unknown=%d",
            self.channel,
            key,
            effective,
            polls,
            unknown_count,
        )

        common: dict[str, Any] = {
            "external_task_id": key,
            "provider_status": raw_key,
            "normalized_status": effective,
        }

        if effective in TERMINAL_STATUSES:
            self._forget(key)
            if effective == "succeeded":
                nodes, page_count = self._build_nodes(config, payload)
                return ParsePollResult(
                    status="succeeded",
                    payload={**common, "nodes": nodes, "page_count": page_count},
                    confidence=confidence,
                    cost_credits=cost,
                    error=error,
                )
            if effective == "cancelled":
                return ParsePollResult(
                    status="cancelled",
                    payload=common,
                    confidence=confidence,
                    cost_credits=cost,
                    error=error or "外部解析任务被取消",
                )
            return ParsePollResult(
                status="failed",
                payload=common,
                confidence=confidence,
                cost_credits=cost,
                error=error or f"外部解析失败（供应商状态 {raw_key!r}）",
            )

        max_polls = config.max_polls
        if unknown and max_polls > 0 and unknown_count > max_polls:
            self._forget(key)
            return ParsePollResult(
                status="failed",
                payload={**common, "unknown_status": raw_key},
                confidence=confidence,
                cost_credits=cost,
                error=(
                    "unknown_status_budget_exceeded: 连续 "
                    f"{unknown_count} 次未识别的供应商状态 {raw_key!r}；"
                    "请在 status_map 中登记"
                ),
            )
        if max_polls > 0 and polls > max_polls:
            self._forget(key)
            return ParsePollResult(
                status="failed",
                payload=common,
                confidence=confidence,
                cost_credits=cost,
                error=f"max_polls_exceeded: 已轮询 {polls} 次仍未到终态（上限 {max_polls}）",
            )

        return ParsePollResult(
            status=to_poll_status(effective),  # type: ignore[arg-type]
            payload=common,
            confidence=confidence,
            cost_credits=cost,
            error=error,
            retry_after_seconds=retry_after,
        )

    # ----------------------------------------------------------------- helpers
    def _require_live(self, config: ProviderHttpConfig) -> None:
        if not config.live:
            raise ProviderDisabled(
                self.channel,
                "not_live",
                details={
                    "hint": (
                        "该通道默认不联网；确认真实供应商条款后把 "
                        "parse_providers.<channel>.live 置 true"
                    )
                },
            )

    def _resolve_config(self, channel_conf: Mapping[str, Any] | None) -> ProviderHttpConfig:
        """Honour a live/disable flip from the freshest configuration.

        ``submit`` receives the channel dict the pipeline just read, so a
        ``live: false`` hot-update (kill switch) takes effect on the next call
        instead of waiting for the process to restart. ``poll`` has no conf
        argument in the protocol and reuses the construction-time config; the
        registry still refuses to hand out a disabled channel before any poll.
        """

        if not isinstance(channel_conf, Mapping) or not channel_conf:
            return self.config
        fresh = {key: value for key, value in channel_conf.items() if value is not None}
        if fresh == self.conf:
            return self.config
        merged = {**self.conf, **fresh}
        return ProviderHttpConfig.from_conf(self.channel, merged)

    def _authorized_request(
        self, config: ProviderHttpConfig
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Build headers/query params, resolving the key from the environment."""

        headers: dict[str, str] = {"accept": "application/json", **dict(config.headers)}
        params: dict[str, str] = {}
        if config.auth_scheme == "none":
            return headers, params
        key = config.api_key(self._environ)
        # Any scheme can surface the key in a third-party log line (query in the
        # URL, bearer/header in httpcore DEBUG traces); redact it globally.
        _register_log_redaction((key,))
        if config.auth_scheme == "bearer":
            headers[config.auth_header_name] = f"Bearer {key}"
        elif config.auth_scheme == "header":
            headers[config.auth_header_name] = key
        elif config.auth_scheme == "query":
            params[config.auth_query_param] = key
        return headers, params

    def _build_submit_body(
        self, config: ProviderHttpConfig, source: ParseSource
    ) -> Mapping[str, Any]:
        values: dict[str, Any] = {
            "content": source.text,
            "mime": source.mime,
            "file_url": source.uri,
            "source_id": source.source_id,
            "source_type": source.source_type,
            "name": source.name,
            "sha256": source.sha256,
            "size_bytes": int(source.size_bytes or 0),
            "page_count": int(source.page_count or 0),
            "channel": self.channel,
            "page_type": (source.metadata or {}).get("page_type"),
        }
        referenced = {
            token
            for token in template_tokens(config.submit_body_template)
            if token in SUBMIT_TEMPLATE_TOKENS
        }
        missing = sorted(
            token for token in referenced if values.get(token) is None or values.get(token) == ""
        )
        if missing:
            raise ProviderConfigError(
                self.channel,
                "template_missing_value",
                f"submit_body_template 引用了 {missing} 但本次来源没有对应值；不会发送请求",
            )
        rendered = render_template(config.submit_body_template, values)
        if not isinstance(rendered, Mapping):  # pragma: no cover - from_conf guards
            raise ProviderConfigError(
                self.channel,
                "invalid_submit_body_template",
                "submit_body_template 必须是 JSON object",
            )
        return rendered

    def _record_poll(self, key: str, *, unknown: bool) -> tuple[int, int]:
        with self._state_lock:
            if len(self._polls) > _MAX_TRACKED_TASKS:
                # Abandoned tasks would otherwise accumulate one dict entry each.
                oldest = next(iter(self._polls))
                self._polls.pop(oldest, None)
                self._unknown.pop(oldest, None)
            polls = self._polls.get(key, 0) + 1
            self._polls[key] = polls
            unknown_count = self._unknown.get(key, 0)
            if unknown:
                unknown_count += 1
                self._unknown[key] = unknown_count
            return polls, unknown_count

    def _forget(self, key: str) -> None:
        with self._state_lock:
            self._polls.pop(key, None)
            self._unknown.pop(key, None)

    def _build_nodes(
        self, config: ProviderHttpConfig, payload: Mapping[str, Any]
    ) -> tuple[list[dict[str, Any]], int | None]:
        """Normalize ``response_map.content``/``nodes`` into pipeline nodes."""

        response_map = config.response_map
        raw_nodes = extract_path(payload, response_map.nodes) if response_map.nodes else None
        content = extract_path(payload, response_map.content)
        if isinstance(raw_nodes, list):
            items: list[Any] = raw_nodes
        elif isinstance(content, list):
            items = content
        elif isinstance(content, str) and content.strip():
            items = [{"node_type": "text", "content": content, "page_no": 1}]
        else:
            items = []

        nodes: list[dict[str, Any]] = []
        for item in items[:_MAX_NODES]:
            if isinstance(item, str):
                text = item.strip()
                if text:
                    nodes.append({"node_type": "text", "content": text, "page_no": 1})
                continue
            if not isinstance(item, Mapping):
                continue
            text = item.get("content")
            if not isinstance(text, str) or not text.strip():
                continue
            page = item.get("page_no", item.get("source_page", 1))
            nodes.append(
                {
                    "node_id": item.get("node_id"),
                    "node_type": str(item.get("node_type") or "text")[:32],
                    "content": text,
                    "page_no": _as_page(page),
                    "source_page": _as_page(page),
                    "source_bbox": item.get("source_bbox"),
                    "metadata": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
                }
            )
        page_count = None
        if response_map.page_count:
            page_count = _as_optional_int(extract_path(payload, response_map.page_count))
        if page_count is None and nodes:
            page_count = max(node["page_no"] for node in nodes)
        return nodes, page_count

    # -------------------------------------------------------------- transport
    def _send(
        self,
        config: ProviderHttpConfig,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        params: Mapping[str, str],
        json_body: Mapping[str, Any] | None,
        action: str,
    ) -> Any:
        try:
            client = self._get_client(config)
        except CloudParseError:
            raise
        except Exception as exc:  # noqa: BLE001 - missing httpx, bad base_url, ...
            raise ProviderConfigError(
                self.channel,
                "http_client_unavailable",
                f"无法创建 HTTP 客户端（{type(exc).__name__}）；请确认已安装 httpx",
            ) from None

        kwargs: dict[str, Any] = {"headers": dict(headers), "params": dict(params)}
        if json_body is not None:
            kwargs["json"] = dict(json_body)

        try:
            if _is_async_client(client):
                response = self._run_async(
                    lambda: client.request(method, url, **kwargs), action=action
                )
            else:
                response = client.request(method, url, **kwargs)
        except CloudParseError:
            raise
        except Exception as exc:  # noqa: BLE001 - classify, never leak the URL
            raise self._transport_error(config, exc, action=action) from None
        return response

    def _run_async(self, factory: Any, *, action: str) -> Any:
        """Drive an injected ``AsyncClient`` from the worker thread.

        The parse protocol is synchronous, so an async client can only be driven
        when no event loop is running in this thread (the pipeline calls us via
        ``asyncio.to_thread``, which satisfies that). Otherwise we fail loudly
        instead of producing an opaque ``RuntimeError``.
        """

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(factory())
        raise CloudParseError(
            self.channel,
            "async_client_in_event_loop",
            f"{action} 不能在运行中的事件循环里驱动注入的 AsyncClient；"
            "请改用同步 httpx.Client（pipeline 以 asyncio.to_thread 调用）",
            retryable=False,
        )

    def _transport_error(
        self, config: ProviderHttpConfig, exc: BaseException, *, action: str
    ) -> CloudParseError:
        try:
            import httpx
        except ImportError:  # pragma: no cover - httpx is a dev/test dependency
            httpx = None  # type: ignore[assignment]
        if httpx is not None and isinstance(exc, httpx.TimeoutException):
            return ProviderTimeout(
                self.channel,
                "provider_timeout",
                f"{action} 超时（timeout_s={config.timeout_s:g}）",
            )
        # Never interpolate ``str(exc)``: httpx messages can contain the request
        # URL, and query-scheme auth puts the API key in that URL.
        return ProviderTransportError(
            self.channel,
            "provider_unreachable",
            f"{action} 网络错误（{type(exc).__name__}）",
        )

    def _raise_for_status(self, response: Any, *, action: str) -> None:
        status = int(getattr(response, "status_code", 0) or 0)
        if status < 400:
            return
        retryable = status in RETRYABLE_STATUSES or status >= 500
        if status in (401, 403):
            code = "provider_unauthorized"
            message = f"{action} 鉴权失败（HTTP {status}）：请核对 api_key_env 与 auth_scheme"
        elif status == 404:
            code = "provider_not_found"
            message = f"{action} 资源不存在（HTTP {status}）：请核对路径与外部任务号"
        elif status == 429:
            code = "provider_rate_limited"
            message = f"{action} 被限流（HTTP {status}），稍后重试"
        elif status >= 500:
            code = "provider_server_error"
            message = f"{action} 供应商服务端错误（HTTP {status}），可重试"
        else:
            code = "provider_client_error"
            message = f"{action} 请求被拒（HTTP {status}）；响应正文不记录以免泄漏原文"
        logger.warning(
            "云解析 %s 失败: channel=%s http_status=%s code=%s retryable=%s",
            action,
            self.channel,
            status,
            code,
            retryable,
        )
        raise ProviderHTTPError(
            self.channel,
            code,
            message,
            status=status,
            retryable=retryable,
        )

    def _json_object(self, response: Any, *, action: str) -> dict[str, Any]:
        try:
            payload = response.json()
        except (ValueError, UnicodeDecodeError):
            raise ProviderProtocolError(
                self.channel,
                "provider_bad_json",
                f"{action} 响应不是合法 JSON（HTTP {getattr(response, 'status_code', '?')}）",
            ) from None
        if not isinstance(payload, dict):
            raise ProviderProtocolError(
                self.channel,
                "provider_bad_payload",
                f"{action} 响应不是 JSON object",
            )
        return payload

    def _redact(self, text: str | None) -> str | None:
        if not text:
            return text
        return redact_secrets(safe_snippet(text), self.config.secrets_in(self._environ)) or None

    # ------------------------------------------------------------------ client
    def _get_client(self, config: ProviderHttpConfig) -> Any:
        if self._client is not None:
            return self._client
        with self._client_lock:
            if self._client is not None:  # pragma: no cover - double-checked lock
                return self._client
            import httpx  # lazy: a disabled/dry-run channel never imports it

            self._client = httpx.Client(
                base_url=config.base_url,
                timeout=httpx.Timeout(config.timeout_s),
                transport=self._transport,
                headers={"accept": "application/json"},
                follow_redirects=False,
            )
            self._owns_client = True
        return self._client

    def close(self) -> None:
        """Close the client we created; never close an injected one."""

        with self._client_lock:
            client, self._client = self._client, None
            owned, self._owns_client = self._owns_client, False
        if client is None or not owned:
            return
        try:
            client.close()
        except Exception:  # noqa: BLE001 - shutdown must not raise
            logger.debug("关闭云解析 HTTP 客户端失败", exc_info=True)


# ------------------------------------------------------------------ utilities
def _is_async_client(client: Any) -> bool:
    """Duck-typed check that avoids importing httpx just to isinstance()."""

    return hasattr(client, "aclose") and not hasattr(client, "close")


def _retry_after_seconds(response: Any) -> float | None:
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        return max(0.0, float(str(raw).strip()))
    except (TypeError, ValueError):
        return None


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_page(value: Any) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1