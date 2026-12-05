"""Configuration schema and typed errors for the HTTP JSON parse adapter.

The adapter is a *transport*, never a vendor client: endpoint, auth header,
request body shape, response paths and status words all come from
``config_registry.parse_providers.<channel>`` (project book 7.2). This module
turns that dict into a validated, immutable object so the request code cannot
read arbitrary configuration keys by accident.

Two rules are structural here, not documentation promises:

* **An API key never lives in configuration.** ``api_key_env`` only names an
  environment variable; the value is read at call time and is never stored on
  the config object. A config dump (log line, support ticket, UI page) therefore
  cannot leak a key.
* **A channel without ``base_url`` cannot be built.** :class:`ProviderDisabled`
  is raised during construction, which the registry turns into "channel
  skipped" (``app/adapters/parse/registry.py``). No request path exists for an
  unconfigured channel.

Error model (mirrors ``app/adapters/llm_gateway.py`` so callers see one shape):

* ``retryable=False`` — the same request will fail again (4xx, malformed body,
  missing task id, missing key). Never retried automatically.
* ``retryable=True``  — a later attempt may succeed (timeout, transport error,
  5xx, 429). The pipeline decides, this adapter never sleeps or loops.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# --------------------------------------------------------------------- defaults
#: Network timeout when the configuration does not set ``timeout_s``.
DEFAULT_TIMEOUT_S = 30.0
MIN_TIMEOUT_S = 0.1
MAX_TIMEOUT_S = 600.0
#: Upper bound on non-terminal polls before the adapter declares failure. The
#: pipeline has its own (independent) ``parse_polling.max_attempts`` guard.
DEFAULT_MAX_POLLS = 20
MAX_MAX_POLLS = 10_000
DEFAULT_SUBMIT_PATH = "/tasks"
DEFAULT_POLL_PATH = "/tasks/{external_task_id}"
DEFAULT_SUBMIT_METHOD = "POST"
DEFAULT_POLL_METHOD = "GET"
DEFAULT_AUTH_HEADER_NAME = "Authorization"
DEFAULT_AUTH_QUERY_PARAM = "api_key"
#: ``none`` is allowed on purpose: some internal gateways authenticate elsewhere.
AUTH_SCHEMES: tuple[str, ...] = ("bearer", "header", "query", "none")
#: Placeholders understood inside ``submit_body_template`` string values.
SUBMIT_TEMPLATE_TOKENS: tuple[str, ...] = (
    "content",
    "mime",
    "file_url",
    "source_id",
    "source_type",
    "name",
    "sha256",
    "size_bytes",
    "page_count",
    "channel",
    "page_type",
)

DEFAULT_RESPONSE_MAP: dict[str, str] = {
    "external_id": "$.task_id",
    "status": "$.status",
    "content": "$.content",
    "confidence": "$.confidence",
    "cost_credits": "$.cost_credits",
    "error": "$.error",
    "nodes": "$.nodes",
    "page_count": "$.page_count",
}

DEFAULT_SUBMIT_BODY_TEMPLATE: dict[str, Any] = {
    "content": "{content}",
    "mime": "{mime}",
}


# ----------------------------------------------------------------------- errors
class CloudParseError(RuntimeError):
    """Base class for every adapter-level failure (never a ``ProviderDisabled``).

    ``code`` is a stable machine-readable token, ``retryable`` says whether a
    later attempt can plausibly help. The message never contains the API key,
    the request URL (query auth would embed the key) or the source body.
    """

    code: str = "cloud_parse_error"
    retryable: bool = False

    def __init__(
        self,
        channel: str,
        code: str,
        message: str,
        *,
        retryable: bool | None = None,
        status: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.channel = channel
        self.code = code
        self.message = message
        if retryable is not None:
            self.retryable = bool(retryable)
        self.status = status
        self.details = dict(details or {})
        super().__init__(f"云解析通道 {channel!r}: {message}")


class ProviderConfigError(CloudParseError):
    """Configuration is unusable; retrying the identical call cannot help."""

    code = "provider_config_error"
    retryable = False


class ProviderAuthError(ProviderConfigError):
    """The API key is absent or the provider rejected it (401/403)."""

    code = "provider_auth_error"


class ProviderProtocolError(CloudParseError):
    """The provider answered 2xx but the body does not match ``response_map``."""

    code = "provider_protocol_error"
    retryable = False


class ProviderHTTPError(CloudParseError):
    """A non-2xx HTTP status. ``status`` keeps the code for budget/audit logs."""

    code = "provider_http_error"


class ProviderTimeout(CloudParseError):
    """The request exceeded ``timeout_s``."""

    code = "provider_timeout"
    retryable = True


class ProviderTransportError(CloudParseError):
    """DNS / connect / TLS / connection reset — no HTTP response at all."""

    code = "provider_unreachable"
    retryable = True


# --------------------------------------------------------------- response paths
@dataclass(frozen=True, slots=True)
class ResponseMap:
    """Where each value lives in a provider JSON body.

    Values are a deliberately small JSONPath subset: ``$.data.items[0].markdown``
    or the equivalent dot path ``data.items[0].markdown``. Missing paths resolve
    to ``None`` instead of raising, so one missing optional field cannot turn a
    successful parse into an error.
    """

    external_id: str
    status: str
    content: str
    confidence: str
    cost_credits: str
    error: str
    nodes: str | None = None
    page_count: str | None = None
    extra: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_conf(cls, raw: Any) -> ResponseMap:
        if not isinstance(raw, Mapping):
            raw = {}
        values: dict[str, str] = {}
        extra: dict[str, str] = {}
        for key, default in DEFAULT_RESPONSE_MAP.items():
            candidate = raw.get(key, default)
            if isinstance(candidate, str) and candidate.strip():
                values[key] = candidate.strip()
            else:
                values[key] = default
        for key, candidate in raw.items():
            if key in DEFAULT_RESPONSE_MAP:
                continue
            if isinstance(candidate, str) and candidate.strip():
                extra[str(key)] = candidate.strip()
        return cls(
            external_id=values["external_id"],
            status=values["status"],
            content=values["content"],
            confidence=values["confidence"],
            cost_credits=values["cost_credits"],
            error=values["error"],
            nodes=values.get("nodes"),
            page_count=values.get("page_count"),
            extra=extra,
        )


# --------------------------------------------------------------------- config
@dataclass(frozen=True, slots=True)
class ProviderHttpConfig:
    """One channel's validated HTTP settings.

    Built by :meth:`from_conf`; every attribute has a defined default so a
    template entry with empty optional fields still parses.
    """

    channel: str
    enabled: bool
    live: bool
    base_url: str
    api_key_env: str
    auth_scheme: str
    auth_header_name: str
    auth_query_param: str
    submit_path: str
    poll_path: str
    submit_method: str
    poll_method: str
    timeout_s: float
    max_polls: int
    submit_body_template: Mapping[str, Any]
    response_map: ResponseMap
    status_map: Mapping[str, str]
    headers: Mapping[str, str]

    # ------------------------------------------------------------- construction
    @classmethod
    def from_conf(cls, channel: str, conf: Mapping[str, Any]) -> ProviderHttpConfig:
        """Validate one ``parse_providers.<channel>`` dict.

        Raises :class:`ProviderDisabled` (from
        ``app.adapters.parse.base``) for the cases that must never reach the
        network: ``enabled=false``, no ``base_url``, an unusable ``base_url`` or
        an unknown ``auth_scheme``.
        """

        # Imported lazily-ish (module import cost only) to keep the parse package
        # free of circular imports: base.py does not import this module.
        from app.adapters.parse.base import ProviderDisabled

        conf = conf if isinstance(conf, Mapping) else {}
        if not bool(conf.get("enabled", False)):
            raise ProviderDisabled(channel, "disabled")

        # ``endpoint`` stays supported for backwards compatibility with the
        # placeholder adapter's field name.
        base_url = str(conf.get("base_url") or conf.get("endpoint") or "").strip()
        if not base_url:
            raise ProviderDisabled(
                channel,
                "missing_endpoint",
                details={"hint": "在 parse_providers.<channel> 中配置 base_url"},
            )
        base_url = base_url.rstrip("/")
        if not base_url.lower().startswith(("http://", "https://")):
            raise ProviderDisabled(
                channel,
                "invalid_base_url",
                details={"hint": "base_url 必须以 http:// 或 https:// 开头"},
            )

        auth_scheme = str(conf.get("auth_scheme") or "bearer").strip().lower()
        if auth_scheme not in AUTH_SCHEMES:
            raise ProviderDisabled(
                channel,
                "invalid_auth_scheme",
                details={"auth_scheme": auth_scheme, "allowed": list(AUTH_SCHEMES)},
            )

        header_name = str(
            conf.get("auth_header_name") or DEFAULT_AUTH_HEADER_NAME
        ).strip() or DEFAULT_AUTH_HEADER_NAME
        query_param = str(
            conf.get("auth_query_param") or DEFAULT_AUTH_QUERY_PARAM
        ).strip() or DEFAULT_AUTH_QUERY_PARAM

        submit_path = str(conf.get("submit_path") or DEFAULT_SUBMIT_PATH).strip()
        poll_path = str(conf.get("poll_path") or DEFAULT_POLL_PATH).strip()
        submit_method = str(
            conf.get("submit_method") or DEFAULT_SUBMIT_METHOD
        ).strip().upper()
        poll_method = str(conf.get("poll_method") or DEFAULT_POLL_METHOD).strip().upper()
        if "{external_task_id}" not in poll_path:
            raise ProviderDisabled(
                channel,
                "invalid_poll_path",
                details={"hint": "poll_path 必须包含 {external_task_id} 占位符"},
            )

        timeout_s = _as_float(conf.get("timeout_s"), DEFAULT_TIMEOUT_S)
        timeout_s = min(max(timeout_s, MIN_TIMEOUT_S), MAX_TIMEOUT_S)
        max_polls = _as_int(conf.get("max_polls"), DEFAULT_MAX_POLLS)
        # ``<= 0`` means "no adapter-side cap"; the pipeline still bounds attempts.
        max_polls = 0 if max_polls <= 0 else min(max_polls, MAX_MAX_POLLS)

        template = conf.get("submit_body_template")
        if not isinstance(template, Mapping) or not template:
            template = dict(DEFAULT_SUBMIT_BODY_TEMPLATE)

        status_map: dict[str, str] = {}
        raw_status_map = conf.get("status_map")
        if isinstance(raw_status_map, Mapping):
            for key, value in raw_status_map.items():
                if isinstance(key, str) and isinstance(value, str):
                    status_map[key.strip().lower()] = value.strip().lower()

        headers: dict[str, str] = {}
        for field_name in ("headers", "extra_headers"):
            raw_headers = conf.get(field_name)
            if not isinstance(raw_headers, Mapping):
                continue
            for key, value in raw_headers.items():
                if isinstance(key, str) and isinstance(value, str):
                    headers[key] = value

        return cls(
            channel=channel,
            enabled=True,
            live=bool(conf.get("live", False)),
            base_url=base_url,
            api_key_env=str(conf.get("api_key_env") or "").strip(),
            auth_scheme=auth_scheme,
            auth_header_name=header_name,
            auth_query_param=query_param,
            submit_path=submit_path,
            poll_path=poll_path,
            submit_method=submit_method,
            poll_method=poll_method,
            timeout_s=timeout_s,
            max_polls=max_polls,
            submit_body_template=dict(template),
            response_map=ResponseMap.from_conf(conf.get("response_map")),
            status_map=status_map,
            headers=headers,
        )

    # ------------------------------------------------------------------- auth
    def api_key(self, environ: Mapping[str, str] | None = None) -> str:
        """Read the key from the environment named by ``api_key_env``.

        Never logs and never stores the value. A missing key raises a readable
        :class:`ProviderAuthError` that names the *variable*, not the secret.
        """

        if self.auth_scheme == "none":
            return ""
        if not self.api_key_env:
            raise ProviderAuthError(
                self.channel,
                "api_key_env_missing",
                "未配置 api_key_env；密钥只从环境变量读取（配置文件里不放 Key）",
            )
        source = os.environ if environ is None else environ
        value = source.get(self.api_key_env, "")
        value = "" if value is None else str(value).strip()
        if not value:
            raise ProviderAuthError(
                self.channel,
                "api_key_missing",
                f"环境变量 {self.api_key_env} 未设置或为空；不会发送请求",
            )
        return value

    # ------------------------------------------------------------------- urls
    def endpoint(self, path: str) -> str:
        """Absolute URL for one configured path (absolute paths win as-is)."""

        path = str(path or "").strip()
        if path.lower().startswith(("http://", "https://")):
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def poll_endpoint(self, external_task_id: str) -> str:
        """Render ``poll_path`` with the task id quoted as one path segment."""

        from urllib.parse import quote

        path = self.poll_path.replace(
            "{external_task_id}", quote(str(external_task_id), safe="")
        )
        return self.endpoint(path)

    # ------------------------------------------------------------------ redact
    def secrets_in(self, environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
        """Return the configured secret value(s) for log redaction only."""

        if not self.api_key_env:
            return ()
        source = os.environ if environ is None else environ
        value = source.get(self.api_key_env, "")
        value = "" if value is None else str(value)
        return (value,) if value else ()


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default