"""Pending confirmation queue (8.7 两个入口 + 防堆积).

Same ``(space_id, user_id, kind, dedupe_key)`` never creates a second row, which
is what the "防重复推送" rule requires. ``resolve`` is idempotent-safe: a second
resolution attempt on a non-pending row raises ``Conflict``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import Conflict, NotFound, ValidationFailed
from app.modules.platform.contracts import (
    CONFIRMATION_KINDS,
    PendingConfirmationService,
)
from app.modules.platform.models import PendingConfirmation

logger = logging.getLogger(__name__)


class SqlPendingConfirmationService(PendingConfirmationService):
    """SQL implementation of the confirmation queue."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(
        self,
        ctx: RequestContext,
        *,
        kind: str,
        payload: dict[str, Any],
        dedupe_key: str,
    ) -> UUID:
        if ctx.space_id is None:
            raise ValidationFailed("space_required", "待确认项必须属于一个 space")
        if kind not in CONFIRMATION_KINDS:
            raise ValidationFailed(
                "invalid_confirmation_kind",
                f"kind 必须是 {', '.join(CONFIRMATION_KINDS)} 之一",
            )
        if not dedupe_key:
            raise ValidationFailed("invalid_dedupe_key", "dedupe_key 不能为空")
        async with self._db.session() as session:
            existing = await session.scalar(
                select(PendingConfirmation).where(
                    PendingConfirmation.space_id == ctx.space_id,
                    PendingConfirmation.user_id == ctx.user_id,
                    PendingConfirmation.kind == kind,
                    PendingConfirmation.dedupe_key == dedupe_key,
                )
            )
            if existing is not None:
                return existing.id
            row = PendingConfirmation(
                kind=kind,
                space_id=ctx.space_id,
                user_id=ctx.user_id,
                payload=payload or {},
                dedupe_key=dedupe_key,
                status="pending",
            )
            session.add(row)
            await session.flush()
            return row.id

    async def resolve(
        self,
        ctx: RequestContext,
        confirmation_id: UUID,
        *,
        accepted: bool,
        note: str | None = None,
    ) -> None:
        async with self._db.session() as session:
            row = await session.scalar(
                select(PendingConfirmation).where(
                    PendingConfirmation.id == confirmation_id
                )
            )
            if row is None:
                raise NotFound("confirmation_not_found", "待确认项不存在")
            if ctx.space_id is not None and row.space_id != ctx.space_id:
                # Cross-space ids are reported as missing, never as forbidden.
                raise NotFound("confirmation_not_found", "待确认项不存在")
            if row.status != "pending":
                raise Conflict(
                    "confirmation_already_resolved",
                    f"待确认项状态为 {row.status}，不能重复处理",
                )
            row.status = "accepted" if accepted else "rejected"
            row.resolved_by = ctx.user_id
            row.resolved_at = datetime.now(UTC)
            row.resolution_note = note

    async def list(
        self,
        ctx: RequestContext,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        statement = select(PendingConfirmation).where(
            PendingConfirmation.space_id == ctx.space_id
        )
        if status:
            statement = statement.where(PendingConfirmation.status == status)
        statement = (
            statement.order_by(PendingConfirmation.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        async with self._db.session() as session:
            rows = (await session.scalars(statement)).all()
        return [self._row(item) for item in rows]

    async def get(self, ctx: RequestContext, confirmation_id: UUID) -> dict[str, Any]:
        async with self._db.session() as session:
            row = await session.scalar(
                select(PendingConfirmation).where(
                    PendingConfirmation.id == confirmation_id
                )
            )
        if row is None:
            raise NotFound("confirmation_not_found", "待确认项不存在")
        if ctx.space_id is not None and row.space_id != ctx.space_id:
            raise NotFound("confirmation_not_found", "待确认项不存在")
        return self._row(row)

    async def find_accepted(
        self,
        ctx: RequestContext,
        confirmation_id: UUID,
    ) -> dict[str, Any] | None:
        """Return the row only when it is **accepted** in the caller's space.

        This is the single approval gate the executor consults before it lets a
        paused call resume (project book 7.8 / 14.1 pause → accept → resume):
        ``pending`` / ``rejected`` / ``expired`` tickets and tickets from another
        space all answer ``None``, so a forged ``approval_ticket_id`` cannot
        unlock a write.
        """

        async with self._db.session() as session:
            row = await session.scalar(
                select(PendingConfirmation).where(
                    PendingConfirmation.id == confirmation_id
                )
            )
        if row is None or row.status != "accepted":
            return None
        if ctx.space_id is not None and row.space_id != ctx.space_id:
            return None
        return self._row(row)

    @staticmethod
    def _row(row: PendingConfirmation) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "kind": row.kind,
            "space_id": str(row.space_id),
            "user_id": str(row.user_id) if row.user_id else None,
            "payload": row.payload,
            "dedupe_key": row.dedupe_key,
            "status": row.status,
            "resolved_by": str(row.resolved_by) if row.resolved_by else None,
            "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
            "resolution_note": row.resolution_note,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }


__all__ = ["SqlPendingConfirmationService"]