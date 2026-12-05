"""Three-layer routing decision, driven entirely by ``config_registry``.

The decision table is ``spaces.settings.parse_routing`` (defaults live in
``defaults.json``): keys are routing profiles, values name logical channels.
Selection order is:

1. explicit ``profile`` from the request, when it names a configured entry;
2. the stage's configured ``parse_profile`` (``stage_profiles[stage_tag]``);
3. the configured ``stage_tag`` itself, when it names a configured entry;
4. a declared default (``"default": "<key>"`` or ``<entry>.default == true``);
5. the first declared entry (JSON order) — deterministic, no code branch.

Page-level classification (``text / scan / photo / mixed``) adds one more
dimension: ``parse_routing.page_type_overrides`` maps a page type to a partial
route entry (``primary`` / ``fallback`` / thresholds). It is applied only when no
explicit profile matched (the route came from a declared default or the first
entry), so an explicit ``profile`` request always wins while default routing can
send ``scan``/``photo`` to a vision channel and ``text`` to the text channel —
again configuration only, never a ``if page_type == "scan"`` branch on a
provider name.

None of these comparisons reference a stage/provider literal; adding a new
routing profile or moving a channel to another vendor is a configuration change.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from app.modules.ingestion.state import IngestionError

#: Routing-entry keys a ``page_type_overrides`` block may refine.
_OVERRIDE_FIELDS: tuple[str, ...] = (
    "primary",
    "fallback",
    "min_confidence",
    "max_pages",
    "allow_handwriting",
    "latex_heavy",
)
#: Non-route keys living in the same ``parse_routing`` object.
_RESERVED_KEYS: frozenset[str] = frozenset({"page_type_overrides"})
#: Reasons that mean "no explicit profile matched": page-type overrides may
#: refine the chosen default entry. An explicit requested profile / stage /
#: parse_profile always wins (principle of least surprise for callers).
_DEFAULT_REASONS: frozenset[str] = frozenset(
    {"declared_default", "declared_default_flag", "first_declared_route"}
)


@dataclass(frozen=True, slots=True)
class RouteDecision:
    config_key: str
    stage: str | None
    requested_profile: str | None
    parse_profile: str | None
    mime: str
    page_count: int
    primary: str
    fallback: str | None
    selected: str
    min_confidence: float | None
    max_pages: int | None
    allow_handwriting: bool
    latex_heavy: bool
    page_limit_exceeded: bool
    reason: str
    page_type: str | None = None
    page_type_override: bool = False
    confidence: float | None = None
    config_version: int | None = None

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)


def select_route(
    routing_section: dict[str, Any],
    *,
    requested_profile: str | None = None,
    parse_profile: str | None = None,
    stage: str | None = None,
    mime: str = "",
    page_count: int = 0,
    page_type: str | None = None,
    config_version: int | None = None,
) -> RouteDecision:
    """Return the configured route for one source; never invents a channel."""

    if not isinstance(routing_section, dict):
        raise IngestionError(
            "parse_routing_missing",
            "parse_routing 配置缺失或不是 object",
            status_code=500,
        )

    entries: dict[str, dict[str, Any]] = {
        str(key): value
        for key, value in routing_section.items()
        if key not in _RESERVED_KEYS
        and isinstance(value, dict)
        and isinstance(value.get("primary"), str)
        and value["primary"]
    }
    if not entries:
        raise IngestionError(
            "parse_routing_invalid",
            "parse_routing 未定义任何含 primary 的路由",
            status_code=500,
        )

    key: str | None = None
    reason = ""
    for candidate, source in (
        (requested_profile, "requested_profile"),
        (parse_profile, "parse_profile"),
        (stage, "stage_tag"),
    ):
        if candidate and candidate in entries:
            key = candidate
            reason = source
            break

    if key is None:
        declared = routing_section.get("default")
        if isinstance(declared, str) and declared in entries:
            key = declared
            reason = "declared_default"

    if key is None:
        for entry_key, entry in entries.items():
            if entry.get("default") is True:
                key = entry_key
                reason = "declared_default_flag"
                break

    if key is None:
        key = next(iter(entries))
        reason = "first_declared_route"

    entry = dict(entries[key])
    override_applied = False
    if reason in _DEFAULT_REASONS:
        override = _page_type_override(routing_section, page_type)
        if override is not None and _merge_override(entry, override):
            override_applied = True
            reason = f"{reason}:page_type={page_type}"

    primary = str(entry["primary"])
    fallback_value = entry.get("fallback")
    fallback = str(fallback_value) if isinstance(fallback_value, str) and fallback_value else None
    selected = primary
    page_limit_exceeded = False
    max_pages = _as_int(entry.get("max_pages"))
    if max_pages is not None and page_count > max_pages:
        page_limit_exceeded = True
        reason = f"{reason}:page_limit_exceeded"
        if fallback:
            selected = fallback

    return RouteDecision(
        config_key=key,
        stage=stage,
        requested_profile=requested_profile,
        parse_profile=parse_profile,
        mime=mime,
        page_count=page_count,
        primary=primary,
        fallback=fallback,
        selected=selected,
        min_confidence=_as_float(entry.get("min_confidence")),
        max_pages=max_pages,
        allow_handwriting=bool(entry.get("allow_handwriting", False)),
        latex_heavy=bool(entry.get("latex_heavy", False)),
        page_limit_exceeded=page_limit_exceeded,
        reason=reason,
        page_type=page_type,
        page_type_override=override_applied,
        confidence=None,
        config_version=config_version,
    )


def _merge_override(entry: dict[str, Any], override: dict[str, Any]) -> bool:
    """Merge a validated page-type override into one route entry.

    Returns ``True`` when at least one field was applied. Types are validated so
    a hand-edited config cannot put an ``int`` where a channel name belongs.
    """

    applied = False
    for field_name in _OVERRIDE_FIELDS:
        if field_name not in override:
            continue
        candidate = override[field_name]
        if field_name in ("primary", "fallback"):
            if isinstance(candidate, str) and candidate:
                entry[field_name] = candidate
                applied = True
        elif field_name in ("min_confidence", "max_pages"):
            if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
                entry[field_name] = candidate
                applied = True
        elif isinstance(candidate, bool):
            entry[field_name] = candidate
            applied = True
    return applied


def _page_type_override(
    routing_section: dict[str, Any],
    page_type: str | None,
) -> dict[str, Any] | None:
    """Return the configured override block for ``page_type``, if any.

    Invalid overrides are ignored on purpose: a bad hot-update must never make
    routing raise, and the base profile stays a usable decision.
    """

    if not isinstance(page_type, str) or not page_type:
        return None
    overrides = routing_section.get("page_type_overrides")
    if not isinstance(overrides, dict):
        return None
    candidate = overrides.get(page_type)
    return candidate if isinstance(candidate, dict) else None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None