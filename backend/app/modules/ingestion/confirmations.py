"""Parse failure → ``pending_confirmations`` (P0-12 / K-24, project book 7.2 L3).

The parse state machine has three *final* failure shapes that must never be a
dead end:

* ``sla_exceeded`` — any state older than the configured SLA;
* ``max_attempts_exceeded`` — retries or polls exhausted;
* ``provider_disabled`` — every configured channel is disabled / not live.

Each of them calls :meth:`PendingConfirmationService.create` with
``kind="parse_failure"`` and ``dedupe_key=<task_id>``, so re-processing the same
task (worker restart, retry loop) can never enqueue a second row. The payload is
exactly ``{document_id, task_id, error_code, page_type}`` — enough for the UI to
link the failing document and explain *why*.

Two degradations, both explicit and logged once per pipeline instance:

* no ``PendingConfirmationService`` registered (isolated unit run, worker without
  platform) → warning, task stays ``failed`` and remains queryable;
* the registered implementation's kind whitelist does not know
  ``parse_failure`` (a narrowed deployment, or an older
  ``platform.CONFIRMATION_KINDS`` that still lists only
  ``question_fix/plan_change/other``) → retry once with ``kind="other"`` and
  ``payload.confirmation_kind="parse_failure"`` so the queue still works and the
  item is still discoverable by ``GET /ingestion/pending``. The kind is now
  registered in ``platform.CONFIRMATION_KINDS``, so the shim is a defensive
  fallback and the happy path writes ``kind="parse_failure"`` directly.

This module talks to the platform module **only** through
``app.modules.platform.contracts`` (the architecture boundary gate enforces it)
and never imports the SQL implementation.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from app.kernel.contracts.context import RequestContext
from app.kernel.errors import AppError

logger = logging.getLogger(__name__)

#: The confirmation kind this module owns (project book 8.7 / 7.2 L3).
PARSE_FAILURE_KIND = "parse_failure"
#: Kind used only when the platform whitelist has not been extended yet.
LEGACY_CONFIRMATION_KIND = "other"
#: Marker kept in the payload of a legacy-kind row so it stays discoverable.
CONFIRMATION_KIND_MARKER = "confirmation_kind"
#: Terminal error codes that must create a user-facing confirmation.
PARSE_FAILURE_TRIGGER_CODES: frozenset[str] = frozenset(
    {"sla_exceeded", "max_attempts_exceeded", "provider_disabled"}
)


def _page_type_of(snapshot: Any) -> str | None:
    payload = getattr(snapshot, "payload", None)
    if isinstance(payload, dict):
        value = payload.get("page_type")
        if isinstance(value, str) and value:
            return value
    return None


def is_parse_failure_row(row: dict[str, Any]) -> bool:
    """True for a row created by this module (native or legacy-kind shim)."""

    if not isinstance(row, dict):
        return False
    if row.get("kind") == PARSE_FAILURE_KIND:
        return True
    payload = row.get("payload")
    return isinstance(payload, dict) and payload.get(CONFIRMATION_KIND_MARKER) == PARSE_FAILURE_KIND


class ParseFailureQueue:
    """Best-effort, idempotent bridge from a failed task to the L3 queue."""

    def __init__(self, resolver: Any | None = None) -> None:
        self._resolver = resolver
        self._warned_unregistered = False
        self._warned_legacy = False

    # ---------------------------------------------------------------- lookup
    def resolve_service(self) -> Any | None:
        if self._resolver is None:
            return None
        try:
            return self._resolver()
        except Exception:  # noqa: BLE001 - a broken resolver must not fail parsing
            logger.warning("解析失败待确认服务解析异常，按未注册降级", exc_info=True)
            return None

    # ------------------------------------------------------------------ api
    async def record(self, ctx: RequestContext, snapshot: Any) -> UUID | str | None:
        """Create (or reuse) the confirmation for one failed task."""

        if getattr(snapshot, "status", None) != "failed":
            return None
        payload_state = getattr(snapshot, "payload", None)
        payload_state = payload_state if isinstance(payload_state, dict) else {}
        error_code = str(payload_state.get("error_code") or "")
        if error_code not in PARSE_FAILURE_TRIGGER_CODES:
            return None

        service = self.resolve_service()
        if service is None or not hasattr(service, "create"):
            if not self._warned_unregistered:
                self._warned_unregistered = True
                logger.warning(
                    "PendingConfirmationService 未注册：解析失败任务 %s（%s）已置 failed，"
                    "但不会进入待确认队列；生产启动必须由 platform 模块注册该契约",
                    getattr(snapshot, "id", "?"),
                    error_code,
                )
            return None

        body = {
            "document_id": str(getattr(snapshot, "document_id", "")),
            "task_id": str(getattr(snapshot, "id", "")),
            "error_code": error_code,
            "page_type": _page_type_of(snapshot),
        }
        dedupe_key = str(getattr(snapshot, "id", ""))
        if not dedupe_key:
            logger.warning("解析失败任务缺少 id，跳过待确认写入")
            return None

        try:
            return await service.create(
                ctx,
                kind=PARSE_FAILURE_KIND,
                payload=body,
                dedupe_key=dedupe_key,
            )
        except AppError as exc:
            if getattr(exc, "code", "") != "invalid_confirmation_kind":
                logger.warning(
                    "解析失败待确认写入被拒绝：task=%s code=%s message=%s",
                    dedupe_key,
                    getattr(exc, "code", type(exc).__name__),
                    getattr(exc, "message", str(exc)),
                )
                return None
            # platform 的 kind 白名单尚未包含 parse_failure：降级为 other 但保留标记。
            if not self._warned_legacy:
                self._warned_legacy = True
                logger.warning(
                    "platform 的 CONFIRMATION_KINDS 尚无 %r：本次以降级 kind=%r + "
                    "payload.%s 写入待确认；修复需 platform 契约登记该 kind",
                    PARSE_FAILURE_KIND,
                    LEGACY_CONFIRMATION_KIND,
                    CONFIRMATION_KIND_MARKER,
                )
            legacy_body = {**body, CONFIRMATION_KIND_MARKER: PARSE_FAILURE_KIND}
            try:
                return await service.create(
                    ctx,
                    kind=LEGACY_CONFIRMATION_KIND,
                    payload=legacy_body,
                    dedupe_key=dedupe_key,
                )
            except Exception:  # noqa: BLE001 - degrade, never break the task state
                logger.warning(
                    "解析失败待确认降级写入失败：task=%s", dedupe_key, exc_info=True
                )
                return None
        except Exception:  # noqa: BLE001 - queue outage must not corrupt task state
            logger.warning(
                "解析失败待确认写入异常（任务保持 failed）：task=%s", dedupe_key, exc_info=True
            )
            return None


__all__ = [
    "CONFIRMATION_KIND_MARKER",
    "LEGACY_CONFIRMATION_KIND",
    "PARSE_FAILURE_KIND",
    "PARSE_FAILURE_TRIGGER_CODES",
    "ParseFailureQueue",
    "is_parse_failure_row",
]