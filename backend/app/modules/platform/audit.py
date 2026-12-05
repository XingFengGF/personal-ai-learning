"""Append-only governance audit trail (7.8 审计三件套)."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.modules.platform.contracts import AuditService
from app.modules.platform.models import AuditLog

logger = logging.getLogger(__name__)


class SqlAuditService(AuditService):
    """Write one ``audit_logs`` row per governance action.

    A failure is logged and swallowed on purpose: an audit outage must never turn
    a successfully gated tool call into a 500. The executor additionally writes
    the audit triple onto ``agent_tasks`` for the decisions that matter most.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    async def log(
        self,
        ctx: RequestContext,
        *,
        action: str,
        target_type: str,
        target_id: str | None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        await self.record(
            space_id=ctx.space_id,
            user_id=ctx.user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
            request_id=ctx.request_id,
        )

    async def record(
        self,
        *,
        space_id: UUID | None,
        user_id: UUID | None,
        action: str,
        target_type: str,
        target_id: str | None = None,
        detail: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> None:
        try:
            async with self._db.session() as session:
                session.add(
                    AuditLog(
                        space_id=space_id,
                        user_id=user_id,
                        action=action,
                        target_type=target_type,
                        target_id=target_id,
                        detail=detail or {},
                        request_id=request_id,
                    )
                )
        except Exception:  # noqa: BLE001 - audit must not break the gate
            logger.exception("审计日志写入失败: action=%s", action)


__all__ = ["SqlAuditService"]