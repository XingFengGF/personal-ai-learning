"""Vendor-agnostic normalization for the cloud parse adapter.

Three pure helpers live here so the HTTP code stays about HTTP:

* :func:`normalize_status` / :func:`to_poll_status` — map a provider's status
  word onto the six-state vocabulary, then down to the four-state
  :data:`app.adapters.parse.base.ParsePollStatus` the kernel contract speaks.
* :func:`extract_path` — read a value out of a provider body with the small
  JSONPath subset used by ``response_map``.
* :func:`render_template` — fill ``submit_body_template`` placeholders without
  ``str.format`` (vendor templates legitimately contain ``{`` ``}`` characters).
* :func:`redact_secrets` / :func:`safe_snippet` — make provider text safe to log.

Status vocabulary (internal, richer than the kernel's four states)::

    queued | submitted | polling   -> ParsePollStatus "pending"   (keep polling)
    succeeded                      -> "succeeded"
    failed                         -> "failed"
    cancelled                      -> "cancelled"

The kernel contract is intentionally *not* widened: ``app.modules.ingestion``
only understands pending/succeeded/failed/cancelled, so the adapter keeps the
richer normalized value in ``ParsePollResult.payload["normalized_status"]`` for
observability and reports the four-state value to the protocol.

Unknown provider statuses are **not** errors: they normalize to ``polling`` and
are counted per external task (see ``HttpJsonParseProvider.poll``). More than
``max_polls`` unknown answers in a row marks the task failed, so a silently
renamed vendor status cannot poll forever.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

from app.adapters.parse.base import ParsePollStatus

NormalizedStatus = Literal[
    "queued",
    "submitted",
    "polling",
    "succeeded",
    "failed",
    "cancelled",
]

INTERMEDIATE_STATUSES: frozenset[str] = frozenset({"queued", "submitted", "polling"})
TERMINAL_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})

#: Built-in synonym table. Configuration ``status_map`` is merged on top, so a
#: vendor that renames a status is a config change, never a code change.
DEFAULT_STATUS_MAP: dict[str, NormalizedStatus] = {
    "queued": "queued",
    "pending": "queued",
    "created": "queued",
    "accepted": "submitted",
    "submitted": "submitted",
    "in_progress": "polling",
    "processing": "polling",
    "running": "polling",
    "parsing": "polling",
    "polling": "polling",
    "waiting": "polling",
    "success": "succeeded",
    "succeeded": "succeeded",
    "done": "succeeded",
    "finished": "succeeded",
    "completed": "succeeded",
    "complete": "succeeded",
    "ok": "succeeded",
    "failed": "failed",
    "failure": "failed",
    "error": "failed",
    "exception": "failed",
    "timeout": "failed",
    "expired": "failed",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "aborted": "cancelled",
    "revoked": "cancelled",
}

REDACTED = "***"

_TOKEN_IN_TEXT_RE = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
_WHOLE_TOKEN_RE = re.compile(r"^\{([a-z_][a-z0-9_]*)\}$")
_PATH_TOKEN_RE = re.compile(r"([^.\[\]]+)|\[(-?\d+)\]")


# ------------------------------------------------------------------- statuses
def normalize_status(
    raw: Any,
    status_map: Mapping[str, str] | None = None,
) -> tuple[NormalizedStatus | None, str]:
    """Return ``(normalized, raw_key)``; ``normalized`` is ``None`` when unknown.

    Mapping is case/space insensitive. A configured value that is not one of the
    six states is treated as unknown (logged as a config smell by the caller)
    instead of trusting arbitrary vendor text.
    """

    raw_key = "" if raw is None else str(raw).strip().lower()
    table: dict[str, str] = dict(DEFAULT_STATUS_MAP)
    if status_map:
        for key, value in status_map.items():
            if isinstance(key, str) and isinstance(value, str):
                table[key.strip().lower()] = value.strip().lower()
    mapped = table.get(raw_key)
    if mapped is None or mapped not in TERMINAL_STATUSES | INTERMEDIATE_STATUSES:
        return None, raw_key
    return mapped, raw_key  # type: ignore[return-value]


def to_poll_status(normalized: NormalizedStatus) -> ParsePollStatus:
    """Collapse the six-state vocabulary onto the kernel's four-state protocol."""

    if normalized in INTERMEDIATE_STATUSES:
        return "pending"
    if normalized == "succeeded":
        return "succeeded"
    if normalized == "cancelled":
        return "cancelled"
    return "failed"


# ---------------------------------------------------------------------- paths
def extract_path(payload: Any, path: str | None) -> Any:
    """Read ``path`` out of ``payload``; return ``None`` when absent.

    Supported subset: ``$`` root, ``$.a.b``, ``a.b``, ``a[0].b``, ``a[-1]``.
    Anything else (filters, wildcards, recursive descent) resolves to ``None``
    so a bad ``response_map`` degrades to "field missing", never to a crash.
    """

    if payload is None or not isinstance(path, str):
        return None
    expression = path.strip()
    if not expression:
        return None
    if expression.startswith("$"):
        expression = expression[1:]
    if expression in ("", "."):
        return payload
    tokens: list[str | int] = []
    for name, index in _PATH_TOKEN_RE.findall(expression):
        if index != "":
            try:
                tokens.append(int(index))
            except ValueError:  # pragma: no cover - regex guarantees digits
                return None
        elif name:
            tokens.append(name)
    if not tokens:
        return None

    current: Any = payload
    for token in tokens:
        if isinstance(token, int):
            if not isinstance(current, (list, tuple)):
                return None
            if not -len(current) <= token < len(current):
                return None
            current = current[token]
            continue
        if isinstance(current, Mapping):
            if token not in current:
                return None
            current = current[token]
            continue
        return None
    return current


# ------------------------------------------------------------------ templates
def template_tokens(template: Any) -> set[str]:
    """Collect every ``{token}`` referenced by a nested template."""

    tokens: set[str] = set()
    if isinstance(template, Mapping):
        for value in template.values():
            tokens |= template_tokens(value)
    elif isinstance(template, (list, tuple)):
        for value in template:
            tokens |= template_tokens(value)
    elif isinstance(template, str):
        tokens |= set(_TOKEN_IN_TEXT_RE.findall(template))
    return tokens


def render_template(template: Any, values: Mapping[str, Any]) -> Any:
    """Recursively substitute ``{token}`` placeholders in string values.

    * A string that is *exactly* one token keeps the value's type (so
      ``{"pages": "{page_count}"}`` sends a JSON number, not ``"12"``).
    * Unknown placeholders are left verbatim — a vendor body may legitimately
      contain braces, and silently deleting them would corrupt the request.
    * ``None`` renders as an empty string; the adapter rejects templates that
      require a missing source field *before* sending (see ``http_json``).
    """

    if isinstance(template, Mapping):
        return {key: render_template(value, values) for key, value in template.items()}
    if isinstance(template, list):
        return [render_template(value, values) for value in template]
    if not isinstance(template, str):
        return template
    whole = _WHOLE_TOKEN_RE.match(template)
    if whole is not None:
        key = whole.group(1)
        if key in values:
            value = values[key]
            return "" if value is None else value
    rendered = template
    for key, value in values.items():
        token = "{" + key + "}"
        if token in rendered:
            rendered = rendered.replace(token, "" if value is None else str(value))
    return rendered


# ------------------------------------------------------------------- redaction
def redact_secrets(text: Any, secrets: tuple[str, ...] | list[str] = ()) -> str:
    """Replace every configured secret appearing in ``text`` with ``***``."""

    rendered = "" if text is None else str(text)
    for secret in secrets:
        if not secret:
            continue
        rendered = rendered.replace(str(secret), REDACTED)
    return rendered


def safe_snippet(value: Any, limit: int = 200) -> str:
    """Collapse whitespace and truncate provider text before it reaches a log."""

    if value is None:
        return ""
    rendered = " ".join(str(value).split())
    if len(rendered) > limit:
        rendered = rendered[: limit - 1] + "…"
    return rendered


def error_text(value: Any) -> str | None:
    """Extract a readable provider error message from a scalar or dict."""

    if value is None:
        return None
    if isinstance(value, Mapping):
        for key in ("message", "msg", "detail", "error", "code", "reason"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        return None
    text = safe_snippet(value)
    return text or None