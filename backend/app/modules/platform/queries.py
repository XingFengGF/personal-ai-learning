"""Read-only query helpers for the platform admin endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.kernel.db.database import Database
from app.modules.platform.models import AgentTask, AuditLog

MAX_PAGE = 200


def clamp(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(int(limit), MAX_PAGE)), max(0, int(offset))


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


async def list_audit_logs(
    db: Database,
    *,
    space_id: UUID | None,
    action: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    limit, offset = clamp(limit, offset)
    statement = select(AuditLog)
    if space_id is not None:
        statement = statement.where(AuditLog.space_id == space_id)
    if action:
        statement = statement.where(AuditLog.action == action)
    statement = statement.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    async with db.session() as session:
        rows = (await session.scalars(statement)).all()
    return [
        {
            "id": str(row.id),
            "space_id": str(row.space_id) if row.space_id else None,
            "user_id": str(row.user_id) if row.user_id else None,
            "action": row.action,
            "target_type": row.target_type,
            "target_id": row.target_id,
            "detail": row.detail,
            "request_id": row.request_id,
            "created_at": iso(row.created_at),
        }
        for row in rows
    ]


async def list_agent_tasks(
    db: Database,
    *,
    space_id: UUID | None,
    tool_name: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    limit, offset = clamp(limit, offset)
    statement = select(AgentTask)
    if space_id is not None:
        statement = statement.where(AgentTask.space_id == space_id)
    if tool_name:
        statement = statement.where(AgentTask.tool_name == tool_name)
    if status:
        statement = statement.where(AgentTask.status == status)
    statement = (
        statement.order_by(AgentTask.created_at.desc()).limit(limit).offset(offset)
    )
    async with db.session() as session:
        rows = (await session.scalars(statement)).all()
    return [
        {
            "id": str(row.id),
            "space_id": str(row.space_id),
            "user_id": str(row.user_id) if row.user_id else None,
            "agent_name": row.agent_name,
            "workflow_id": str(row.workflow_id) if row.workflow_id else None,
            "node_id": row.node_id,
            "status": row.status,
            "intent": row.intent,
            "tool_name": row.tool_name,
            "idempotency_key": row.idempotency_key,
            "input_redacted": row.input_redacted,
            "output_redacted": row.output_redacted,
            "prompt_redacted": row.prompt_redacted,
            "response_redacted": row.response_redacted,
            "result": row.result,
            "state_snapshot_before": row.state_snapshot_before,
            "state_snapshot_after": row.state_snapshot_after,
            "approval_user_id": str(row.approval_user_id) if row.approval_user_id else None,
            "approval_ticket_id": (
                str(row.approval_ticket_id) if row.approval_ticket_id else None
            ),
            "rollback_reason": row.rollback_reason,
            "config_version_snapshot": row.config_version_snapshot,
            "cost_credits": float(row.cost_credits) if row.cost_credits is not None else None,
            "created_at": iso(row.created_at),
            "finished_at": iso(row.finished_at),
        }
        for row in rows
    ]


__all__ = ["clamp", "iso", "list_agent_tasks", "list_audit_logs"]