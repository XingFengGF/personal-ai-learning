"""OpenAI-compatible LLM gateway adapter (the only vendor-protocol boundary).

Project book 7.1: the deployment already runs its own gateway in front of the
cloud vendors. This module speaks that gateway's wire protocol and nothing else:

* ``POST /v1/chat/completions`` — chat, ``model`` carries the *alias*;
* ``POST /v1/embeddings``      — cloud embeddings;
* ``GET  /v1/models``          — liveness / alias validation.

Design rules encoded here (``docs/CONTRACTS.md`` §1.3, §1.7):

* **No retry storm.** Transport errors, timeouts and 5xx become
  :class:`GatewayError` with ``retryable=True``; the caller decides whether to
  retry once, switch provider or fail friendly. This adapter never sleeps and
  never loops.
* **No vendor branching.** Requests carry the alias only. The actually used
  ``model`` / ``provider`` is read back from the response body or response
  headers (header names are a configurable tuple), and left as ``None`` when the
  gateway does not report it — the business layer then aggregates by alias.
* **Probe failures are warnings, never startup failures.** :meth:`probe` returns
  a :class:`GatewayHealth` value object and never raises.

Only this package may import a vendor SDK / speak the raw model HTTP protocol.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

import httpx

from app.kernel.contracts.llm import LLMResponse

logger = logging.getLogger(__name__)

CHAT_PATH = "/v1/chat/completions"
EMBEDDINGS_PATH = "/v1/embeddings"
MODELS_PATH = "/v1/models"

# Providers/gateways differ in which header they echo. Ordered by preference;
# the adapter reads the first non-empty one. Bodies win over headers.
PROVIDER_HEADERS: tuple[str, ...] = (
    "x-provider",
    "x-llm-provider",
    "x-gateway-provider",
    "x-model-provider",
)
MODEL_HEADERS: tuple[str, ...] = (
    "x-model",
    "x-llm-model",
    "x-gateway-model",
)

# Statuses that mean "try another provider later", never "your request is bad".
RETRYABLE_STATUSES: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})

# Stable ``reason`` codes for model discovery. They are part of the HTTP contract
# (``GET /api/v1/tutor/llm/models``) and of the settings page copy, so the strings
# stay frozen; only ``hint`` is free-form.
MODEL_REASON_NOT_CONFIGURED = "gateway_not_configured"
MODEL_REASON_UNREACHABLE = "gateway_unreachable"
MODEL_REASON_TIMEOUT = "gateway_timeout"
MODEL_REASON_UNAUTHORIZED = "gateway_unauthorized"
MODEL_REASON_HTTP_ERROR = "gateway_http_error"
MODEL_REASON_BAD_PAYLOAD = "gateway_bad_payload"

MODEL_REASON_HINTS: dict[str, str] = {
    MODEL_REASON_NOT_CONFIGURED: (
        "尚未配置网关地址：在 .env 里设置 APP_GATEWAY_BASE_URL（例如 "
        "http://127.0.0.1:8001）后重启后端。"
    ),
    MODEL_REASON_UNREACHABLE: (
        "网关不可达：确认 APP_GATEWAY_BASE_URL 指向的网关已启动、网络与端口可达。"
    ),
    MODEL_REASON_TIMEOUT: (
        "网关响应超时：确认网关负载正常；稍后点「重新读取」重试即可。"
    ),
    MODEL_REASON_UNAUTHORIZED: (
        "网关拒绝鉴权：检查服务端 APP_GATEWAY_API_KEY 是否正确（Key 只放环境变量，"
        "不落库、不回传前端）。"
    ),
    MODEL_REASON_HTTP_ERROR: (
        "网关返回错误状态：查看后端日志中该请求的状态码（不会记录 Key）。"
    ),
    MODEL_REASON_BAD_PAYLOAD: (
        "网关 /v1/models 返回的不是合法 JSON（OpenAI 兼容格式应为 {\"data\": [...]}）。"
    ),
}


class GatewayError(Exception):
    """A gateway call failed.

    ``status`` is the HTTP status when a response existed, ``None`` for transport
    failures. ``retryable`` tells the caller whether a retry / provider switch
    can plausibly help; circuit breakers must only count retryable failures.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,
        code: str = "gateway_error",
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message
        self.status = status
        self.retryable = retryable
        self.code = code
        self.details = details or {}
        super().__init__(message)

    def __str__(self) -> str:  # pragma: no cover - trivial formatting
        return f"[gateway] {self.message} (status={self.status}, retryable={self.retryable})"


@dataclass(frozen=True, slots=True)
class GatewayConfig:
    """Endpoint + credentials for the self-hosted gateway."""

    base_url: str
    api_key: str | None = None
    timeout: float = 60.0
    # ``GET /v1/models`` is a cheap probe: short timeout, short process-local TTL.
    models_ttl_s: float = 60.0
    models_timeout_s: float = 10.0
    provider_headers: tuple[str, ...] = field(default=PROVIDER_HEADERS)
    model_headers: tuple[str, ...] = field(default=MODEL_HEADERS)

    @property
    def configured(self) -> bool:
        """True when a base URL is present (an API key is often optional on LAN)."""

        return bool((self.base_url or "").strip())

    def url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}{path}"


@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    """Normalized ``/v1/embeddings`` response."""

    vectors: list[list[float]]
    model: str
    provider: str | None
    input_tokens: int
    latency_ms: int


@dataclass(frozen=True, slots=True)
class GatewayHealth:
    """Result of one ``GET /v1/models`` probe; ``reachable=False`` is not fatal."""

    reachable: bool
    status_code: int | None = None
    models: tuple[str, ...] = ()
    error: str | None = None
    latency_ms: int | None = None

    @property
    def model_count(self) -> int:
        return len(self.models)


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """One entry of ``GET /v1/models`` (only ``id`` is guaranteed)."""

    id: str
    owned_by: str | None = None
    raw: dict[str, Any] | None = None

    def as_dict(self, *, include_raw: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.id}
        if self.owned_by:
            payload["owned_by"] = self.owned_by
        if include_raw and isinstance(self.raw, dict):
            payload["raw"] = self.raw
        return payload


@dataclass(frozen=True, slots=True)
class ModelCatalog:
    """Normalized model discovery result; ``available=False`` is never an exception.

    ``reason`` uses the stable ``MODEL_REASON_*`` codes so the API can surface a
    machine-readable cause while ``hint`` carries operator-facing guidance.
    """

    available: bool
    models: tuple[ModelInfo, ...] = ()
    reason: str | None = None
    hint: str | None = None
    cached: bool = False
    latency_ms: int | None = None
    status_code: int | None = None
    checked_at: datetime | None = None

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(model.id for model in self.models)

    def has(self, model_id: str) -> bool:
        return any(model.id == model_id for model in self.models)

    def as_dict(self, *, include_raw: bool = False) -> dict[str, Any]:
        return {
            "available": self.available,
            "models": [model.as_dict(include_raw=include_raw) for model in self.models],
            "reason": self.reason,
            "hint": self.hint,
            "cached": self.cached,
            "latency_ms": self.latency_ms,
            "status_code": self.status_code,
            "checked_at": self.checked_at.isoformat() if self.checked_at else None,
        }


class LLMGatewayAdapter:
    """Thin async client for an OpenAI-compatible gateway.

    ``transport`` / ``client`` are injectable so tests use
    ``httpx.MockTransport`` and never touch the network.
    """

    def __init__(
        self,
        config: GatewayConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.config = config
        # Injectable so the model-cache TTL tests are deterministic (no sleep).
        self._clock: Callable[[], float] = clock or time.monotonic
        self._models_cache: ModelCatalog | None = None
        self._models_cache_at: float | None = None
        self._owns_client = client is None
        if client is not None:
            self._client = client
        else:
            self._client = httpx.AsyncClient(
                base_url=config.base_url.rstrip("/"),
                timeout=httpx.Timeout(config.timeout),
                transport=transport,
            )

    # ------------------------------------------------------------------ infra
    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _headers(self, *, request_id: str | None = None) -> dict[str, str]:
        headers: dict[str, str] = {"accept": "application/json"}
        if self.config.api_key:
            headers["authorization"] = f"Bearer {self.config.api_key}"
        if request_id:
            # Same-request idempotent retries must reuse the id (CONTRACTS §1.6).
            headers["x-request-id"] = request_id
        return headers

    async def _post(self, path: str, payload: dict[str, Any], *, request_id: str | None) -> tuple[dict[str, Any], float]:
        started = time.monotonic()
        try:
            response = await self._client.post(
                path,
                json=payload,
                headers=self._headers(request_id=request_id),
            )
        except httpx.TimeoutException as exc:
            raise GatewayError(
                "网关请求超时",
                retryable=True,
                code="gateway_timeout",
                details={"path": path},
            ) from exc
        except httpx.HTTPError as exc:
            raise GatewayError(
                f"网关不可达：{type(exc).__name__}",
                retryable=True,
                code="gateway_unreachable",
                details={"path": path},
            ) from exc
        latency_ms = int((time.monotonic() - started) * 1000)

        if response.status_code >= 400:
            retryable = response.status_code in RETRYABLE_STATUSES or response.status_code >= 500
            raise GatewayError(
                f"网关返回 {response.status_code}",
                status=response.status_code,
                retryable=retryable,
                code="gateway_http_error",
                details={"path": path, "body": response.text[:500]},
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise GatewayError(
                "网关响应不是合法 JSON",
                status=response.status_code,
                retryable=False,
                code="gateway_bad_json",
                details={"path": path},
            ) from exc
        if not isinstance(body, dict):
            raise GatewayError(
                "网关响应不是 JSON object",
                status=response.status_code,
                retryable=False,
                code="gateway_bad_payload",
            )
        body.setdefault("_headers", dict(response.headers))
        return body, latency_ms

    def _resolve_model(self, body: dict[str, Any], alias: str) -> str:
        reported = body.get("model")
        if isinstance(reported, str) and reported.strip():
            return reported.strip()
        headers = body.get("_headers", {})
        for name in self.config.model_headers:
            value = headers.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()
        # No provenance reported: aggregate by the alias we asked for.
        return alias

    def _resolve_provider(self, body: dict[str, Any]) -> str | None:
        for key in ("provider", "provider_name"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        model_info = body.get("model_info")
        if isinstance(model_info, dict):
            for key in ("provider", "provider_name"):
                value = model_info.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            owner = model_info.get("owned_by")
            if isinstance(owner, str) and owner.strip():
                return owner.strip()
        headers = body.get("_headers", {})
        for name in self.config.provider_headers:
            value = headers.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    # ------------------------------------------------------------------- chat
    async def chat(
        self,
        *,
        model: str,
        messages: Iterable[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_schema: dict[str, Any] | None = None,
        request_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
        }
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_output",
                    "schema": json_schema,
                    "strict": True,
                },
            }
        if extra:
            payload.update(extra)

        body, latency_ms = await self._post(CHAT_PATH, payload, request_id=request_id)
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise GatewayError(
                "网关响应缺少 choices",
                status=200,
                retryable=False,
                code="gateway_bad_payload",
            )
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = _as_text(message.get("content"))
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        input_tokens = _as_int(usage.get("prompt_tokens", usage.get("input_tokens")), 0)
        output_tokens = _as_int(
            usage.get("completion_tokens", usage.get("output_tokens")), 0
        )
        finish_reason = first.get("finish_reason")
        if not isinstance(finish_reason, str) or not finish_reason:
            finish_reason = "stop"
        return LLMResponse(
            content=content,
            model=self._resolve_model(body, model),
            provider=self._resolve_provider(body),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
        )

    # ------------------------------------------------------------------- embed
    async def embed(
        self,
        *,
        model: str,
        texts: list[str],
        purpose: str,
        request_id: str | None = None,
    ) -> EmbeddingResult:
        payload: dict[str, Any] = {"model": model, "input": list(texts)}
        # ``purpose`` travels as an OpenAI-compatible scalar field so the gateway
        # can meter ``document`` and ``query`` separately (project book 1364).
        payload["purpose"] = purpose

        body, latency_ms = await self._post(EMBEDDINGS_PATH, payload, request_id=request_id)
        data = body.get("data")
        if not isinstance(data, list) or len(data) != len(texts):
            raise GatewayError(
                "网关 embedding 响应条数不匹配",
                status=200,
                retryable=False,
                code="gateway_bad_payload",
                details={"expected": len(texts), "actual": len(data) if isinstance(data, list) else None},
            )
        ordered: list[tuple[int, list[float]]] = []
        for position, item in enumerate(data):
            if not isinstance(item, dict):
                raise GatewayError("embedding 条目格式错误", status=200, code="gateway_bad_payload")
            index = _as_int(item.get("index"), position)
            vector = item.get("embedding")
            if not isinstance(vector, list):
                raise GatewayError("embedding 向量缺失", status=200, code="gateway_bad_payload")
            ordered.append((index, [float(value) for value in vector]))
        ordered.sort(key=lambda pair: pair[0])
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        input_tokens = _as_int(usage.get("prompt_tokens", usage.get("total_tokens")), 0)
        return EmbeddingResult(
            vectors=[vector for _, vector in ordered],
            model=self._resolve_model(body, model),
            provider=self._resolve_provider(body),
            input_tokens=input_tokens,
            latency_ms=latency_ms,
        )

    # ------------------------------------------------------------------- probe
    async def probe(self, *, timeout: float = 5.0) -> GatewayHealth:
        """``GET /v1/models``; never raises (a dead gateway only degrades)."""

        started = time.monotonic()
        try:
            response = await self._client.get(
                MODELS_PATH,
                headers=self._headers(),
                timeout=timeout,
            )
        except httpx.HTTPError as exc:
            return GatewayHealth(
                reachable=False,
                error=f"{type(exc).__name__}: {exc}",
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        latency_ms = int((time.monotonic() - started) * 1000)
        if response.status_code >= 400:
            return GatewayHealth(
                reachable=False,
                status_code=response.status_code,
                error=response.text[:300],
                latency_ms=latency_ms,
            )
        try:
            body = response.json()
        except ValueError:
            return GatewayHealth(
                reachable=False,
                status_code=response.status_code,
                error="探活响应不是合法 JSON",
                latency_ms=latency_ms,
            )
        models = _extract_model_ids(body)
        return GatewayHealth(
            reachable=True,
            status_code=response.status_code,
            models=tuple(models),
            latency_ms=latency_ms,
        )


# ------------------------------------------------------------------ models
    async def list_models(
        self,
        *,
        force: bool = False,
        ttl_s: float | None = None,
    ) -> ModelCatalog:
        """``GET /v1/models`` with a short process-local cache.

        Never raises: transport errors, 401/403, timeouts and malformed bodies all
        come back as ``ModelCatalog(available=False, reason=..., hint=...)``. The
        API key travels only in the request header — it is never logged here.
        ``force=True`` bypasses the cache (settings page "重新读取").
        """

        ttl = self.config.models_ttl_s if ttl_s is None else float(ttl_s)
        now = self._clock()
        if (
            not force
            and ttl > 0
            and self._models_cache is not None
            and self._models_cache_at is not None
            and (now - self._models_cache_at) < ttl
        ):
            return replace(self._models_cache, cached=True)

        catalog = await self._fetch_models()
        if ttl > 0:
            self._models_cache = catalog
            self._models_cache_at = now
        return catalog

    def invalidate_models_cache(self) -> None:
        """Drop the cached catalog (useful after a ``force=true`` refresh)."""

        self._models_cache = None
        self._models_cache_at = None

    async def _fetch_models(self) -> ModelCatalog:
        started = time.monotonic()
        checked_at = datetime.now(timezone.utc)
        if not self.config.configured:
            return ModelCatalog(
                available=False,
                reason=MODEL_REASON_NOT_CONFIGURED,
                hint=MODEL_REASON_HINTS[MODEL_REASON_NOT_CONFIGURED],
                checked_at=checked_at,
            )
        try:
            response = await self._client.get(
                MODELS_PATH,
                headers=self._headers(),
                timeout=self.config.models_timeout_s,
            )
        except httpx.TimeoutException:
            logger.warning("读取模型列表超时（不记录 Key）")
            return self._unavailable(MODEL_REASON_TIMEOUT, started, checked_at)
        except httpx.HTTPError as exc:
            logger.warning("读取模型列表失败：%s（不记录 Key）", type(exc).__name__)
            return self._unavailable(MODEL_REASON_UNREACHABLE, started, checked_at)
        except Exception as exc:  # noqa: BLE001 - discovery must never 500 a page
            logger.warning("读取模型列表异常：%s（不记录 Key）", type(exc).__name__)
            return self._unavailable(MODEL_REASON_UNREACHABLE, started, checked_at)

        latency_ms = int((time.monotonic() - started) * 1000)
        if response.status_code in (401, 403):
            return ModelCatalog(
                available=False,
                reason=MODEL_REASON_UNAUTHORIZED,
                hint=MODEL_REASON_HINTS[MODEL_REASON_UNAUTHORIZED],
                latency_ms=latency_ms,
                status_code=response.status_code,
                checked_at=checked_at,
            )
        if response.status_code >= 400:
            logger.warning("读取模型列表返回 HTTP %s", response.status_code)
            return ModelCatalog(
                available=False,
                reason=MODEL_REASON_HTTP_ERROR,
                hint=(
                    f"{MODEL_REASON_HINTS[MODEL_REASON_HTTP_ERROR]}"
                    f"（HTTP {response.status_code}）"
                ),
                latency_ms=latency_ms,
                status_code=response.status_code,
                checked_at=checked_at,
            )
        try:
            body = response.json()
        except ValueError:
            return ModelCatalog(
                available=False,
                reason=MODEL_REASON_BAD_PAYLOAD,
                hint=MODEL_REASON_HINTS[MODEL_REASON_BAD_PAYLOAD],
                latency_ms=latency_ms,
                status_code=response.status_code,
                checked_at=checked_at,
            )
        models = tuple(_extract_model_entries(body))
        return ModelCatalog(
            available=True,
            models=models,
            hint=(
                None
                if models
                else "网关可用，但 /v1/models 没有返回任何模型别名：确认网关已配置别名。"
            ),
            latency_ms=latency_ms,
            status_code=response.status_code,
            checked_at=checked_at,
        )

    def _unavailable(
        self,
        reason: str,
        started: float,
        checked_at: datetime,
    ) -> ModelCatalog:
        return ModelCatalog(
            available=False,
            reason=reason,
            hint=MODEL_REASON_HINTS.get(reason),
            latency_ms=int((time.monotonic() - started) * 1000),
            checked_at=checked_at,
        )


def _extract_model_entries(body: Any) -> list[ModelInfo]:
    """Parse ``{"data": [{id, owned_by, ...}]}`` (and bare lists) defensively."""

    if isinstance(body, dict):
        items = body.get("data")
    else:
        items = body
    if not isinstance(items, list):
        return []
    entries: list[ModelInfo] = []
    for item in items:
        if isinstance(item, dict):
            value = item.get("id") or item.get("name") or item.get("model")
            if not (isinstance(value, str) and value.strip()):
                continue
            owner = item.get("owned_by") or item.get("owner")
            entries.append(
                ModelInfo(
                    id=value.strip(),
                    owned_by=owner.strip() if isinstance(owner, str) and owner.strip() else None,
                    raw=dict(item),
                )
            )
        elif isinstance(item, str) and item.strip():
            entries.append(ModelInfo(id=item.strip()))
    return entries


def _extract_model_ids(body: Any) -> list[str]:
    """Alive-probe helper: only the ids, in gateway order."""

    return [model.id for model in _extract_model_entries(body)]


def _as_text(content: Any) -> str:
    """Flatten an OpenAI chat content payload (string or multimodal parts)."""

    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    chunks.append(text)
        return "".join(chunks)
    if content is None:
        return ""
    return str(content)


def _as_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


__all__ = [
    "CHAT_PATH",
    "EMBEDDINGS_PATH",
    "MODEL_REASON_BAD_PAYLOAD",
    "MODEL_REASON_HTTP_ERROR",
    "MODEL_REASON_NOT_CONFIGURED",
    "MODEL_REASON_TIMEOUT",
    "MODEL_REASON_UNAUTHORIZED",
    "MODEL_REASON_UNREACHABLE",
    "MODELS_PATH",
    "EmbeddingResult",
    "GatewayConfig",
    "GatewayError",
    "GatewayHealth",
    "LLMGatewayAdapter",
    "ModelCatalog",
    "ModelInfo",
]