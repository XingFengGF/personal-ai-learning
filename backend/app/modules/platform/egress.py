"""``ConfigEgressPolicy`` — the only executor of the ``external_egress`` whitelist.

Fix for audit ``docs/audits/deadcode.md`` §3.2 P1-2 / ``docs/audits/backend-core.md``
§7-P1-4: ``external_egress.allow_list`` / ``deny_by_default`` /
``retention_external_days`` / ``audit_every_call`` used to have **zero** code
references while the docs marked the requirement as done. This module is the
missing consumer; ``ingestion`` (external ``provider.submit``) and ``tutor``
(``chat`` / ``embed``) call it through :class:`~app.modules.platform.contracts.EgressPolicy`.

Semantics (deliberately fail-closed, project book 12.4):

1. no ``space_id`` on the request context → deny;
2. section missing / not a JSON object → deny;
3. ``deny_by_default`` explicitly ``false`` → allow (operator opened the gate);
4. ``channel`` not present in ``allow_list`` → deny;
5. that channel's ``purpose`` list is non-empty and does not contain the
   requested purpose → deny; an empty/absent list means "any purpose on this
   channel". This keeps the allow-list data-driven instead of hard-coding the
   ``TaskType`` enum in the gate while still refusing unknown channels.

Denials raise ``Forbidden(code="egress_not_allowed", details={channel, purpose})``
so the caller/HTTP layer sees one stable error code.
"""

from __future__ import annotations

import logging
from typing import Any, NoReturn
from uuid import UUID

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import Forbidden
from app.modules.platform.contracts import EgressPolicy

logger = logging.getLogger(__name__)

SECTION = "external_egress"
DENIED_CODE = "egress_not_allowed"

#: Channel names that must exist in ``external_egress.allow_list`` to pass.
EGRESS_CHANNELS: tuple[str, ...] = (
    "llm_text",
    "llm_vision",
    "doc_parse",
    "embedding",
)


class ConfigEgressPolicy(EgressPolicy):
    """Whitelist gate reading ``config.get(space_id, "external_egress")``."""

    def __init__(self, config: Any) -> None:
        self._config = config

    # ----------------------------------------------------------------- config
    def section(self, space_id: UUID | str | None) -> dict[str, Any]:
        """Return the effective section (never raises; ``{}`` on failure)."""

        if self._config is None:
            return {}
        try:
            value = self._config.get(space_id, SECTION, None)
        except Exception:  # noqa: BLE001 - a broken config reader must not bypass the gate
            logger.warning("读取 external_egress 失败，按拒绝处理", exc_info=True)
            return {}
        return value if isinstance(value, dict) else {}

    # ------------------------------------------------------------------- gate
    def assert_allowed(
        self,
        ctx: RequestContext,
        *,
        channel: str,
        purpose: str,
    ) -> None:
        channel = str(channel or "").strip()
        purpose = str(purpose or "").strip()
        if not channel:
            self._deny(
                ctx,
                channel=channel,
                purpose=purpose,
                reason="channel_missing",
            )

        space_id = getattr(ctx, "space_id", None)
        if space_id is None:
            self._deny(
                ctx,
                channel=channel,
                purpose=purpose,
                reason="space_required",
            )

        section = self.section(space_id)
        if not section:
            self._deny(
                ctx,
                channel=channel,
                purpose=purpose,
                reason="config_missing",
            )

        # ``deny_by_default`` defaults to True: a section that does not opt out
        # keeps the whitelist mandatory.
        if section.get("deny_by_default", True) is False:
            self._allow(section, space_id, channel=channel, purpose=purpose, via="deny_by_default=false")
            return

        entry = self._entry(section, channel)
        if entry is None:
            self._deny(
                ctx,
                channel=channel,
                purpose=purpose,
                reason="channel_not_allowed",
            )

        allowed_purposes = self._purposes(entry)
        if allowed_purposes and purpose not in allowed_purposes:
            self._deny(
                ctx,
                channel=channel,
                purpose=purpose,
                reason="purpose_not_allowed",
                allowed=allowed_purposes,
            )

        self._allow(section, space_id, channel=channel, purpose=purpose, via="allow_list")

    # -------------------------------------------------------------- internals
    @staticmethod
    def _entry(section: dict[str, Any], channel: str) -> dict[str, Any] | None:
        allow_list = section.get("allow_list")
        if not isinstance(allow_list, (list, tuple)):
            return None
        for item in allow_list:
            if not isinstance(item, dict):
                continue
            if str(item.get("channel") or "").strip() == channel:
                return item
        return None

    @staticmethod
    def _purposes(entry: dict[str, Any]) -> list[str]:
        raw = entry.get("purpose", entry.get("purposes"))
        if raw is None:
            return []
        if isinstance(raw, str):
            return [raw.strip()] if raw.strip() else []
        if isinstance(raw, (list, tuple, set)):
            return [str(item).strip() for item in raw if str(item).strip()]
        return []

    def _deny(
        self,
        ctx: RequestContext,
        *,
        channel: str,
        purpose: str,
        reason: str,
        allowed: list[str] | None = None,
    ) -> NoReturn:
        details: dict[str, Any] = {
            "channel": channel,
            "purpose": purpose,
            "reason": reason,
            "space_id": str(getattr(ctx, "space_id", None)),
        }
        if allowed is not None:
            details["allowed_purposes"] = allowed
        logger.warning(
            "外发被白名单拒绝：channel=%s purpose=%s space_id=%s reason=%s",
            channel,
            purpose,
            details["space_id"],
            reason,
        )
        raise Forbidden(
            DENIED_CODE,
            f"外部调用未列入 external_egress 白名单：channel={channel!r} purpose={purpose!r}",
            details=details,
        )

    def _allow(
        self,
        section: dict[str, Any],
        space_id: Any,
        *,
        channel: str,
        purpose: str,
        via: str,
    ) -> None:
        # ``audit_every_call`` / ``retention_external_days`` are part of the same
        # config contract; V1 records them on the egress log line (no external
        # payload retention exists yet, hence the field is echoed, not enforced).
        if not section.get("audit_every_call", True):
            return
        logger.info(
            "外发放行：channel=%s purpose=%s space_id=%s via=%s retention_external_days=%s",
            channel,
            purpose,
            space_id,
            via,
            section.get("retention_external_days", 0),
        )


__all__ = ["ConfigEgressPolicy", "DENIED_CODE", "EGRESS_CHANNELS", "SECTION"]