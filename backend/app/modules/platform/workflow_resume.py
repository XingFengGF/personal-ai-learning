"""Durable state of one workflow run, reconstructed from ``agent_tasks``.

A workflow plan itself is *not* persisted (there is no workflow table in V1);
what survives a pause is the executor's own audit trail: one ``agent_tasks`` row
per step, carrying ``workflow_id`` + ``node_id`` + ``status`` +
``approval_ticket_id``. That is enough to answer the only two questions a resume
needs:

* which steps already completed (so they are replayed, never re-executed)?
* which step is parked at ``awaiting_approval``, and is its ticket accepted?

The plan (the step list with its arguments) comes from either the resume request
body or the runner's process-local pause cache — see
:meth:`app.modules.platform.workflow.WorkflowRunner.resume`. Keeping the plan out
of the database is deliberate: step arguments are user content, and the V1 rule
is "no new persistent store without an owned migration". The trade-off is
documented: an explicit resume after a restart must resend ``steps``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.kernel.db.database import Database
from app.modules.platform.models import AgentTask

#: Prefix used for the per-step node id (``step-0``, ``step-1``, ...).
NODE_ID_PREFIX = "step-"

TASK_STATUS_AWAITING_APPROVAL = "awaiting_approval"


def node_id_for(index: int) -> str:
    """Return the canonical node id of the step at ``index``."""

    return f"{NODE_ID_PREFIX}{index}"


def node_index(node_id: str | None) -> int | None:
    """Parse ``step-N`` back to ``N``; return ``None`` for foreign node ids."""

    if not isinstance(node_id, str) or not node_id.startswith(NODE_ID_PREFIX):
        return None
    suffix = node_id[len(NODE_ID_PREFIX) :]
    if not suffix.isdigit():
        return None
    return int(suffix)


@dataclass(frozen=True, slots=True)
class CompletedStep:
    """One step whose ``agent_tasks`` row already says ``completed``."""

    index: int
    node_id: str
    tool_name: str
    result: Any
    idempotency_key: str


@dataclass(frozen=True, slots=True)
class AwaitingStep:
    """One step parked at ``awaiting_approval``."""

    index: int
    node_id: str
    tool_name: str
    task_id: str
    ticket_id: str | None
    ticket_status: str | None

    @property
    def approved(self) -> bool:
        return self.ticket_status == "accepted"


@dataclass(frozen=True, slots=True)
class ResumeState:
    """Everything the runner needs before it may continue a workflow."""

    workflow_id: UUID
    completed: tuple[CompletedStep, ...] = ()
    awaiting: tuple[AwaitingStep, ...] = ()
    failed: tuple[str, ...] = ()

    @property
    def completed_indexes(self) -> dict[int, CompletedStep]:
        return {step.index: step for step in self.completed}

    @property
    def has_awaiting(self) -> bool:
        return bool(self.awaiting)

    @property
    def awaiting_approved(self) -> bool:
        """True when there is at least one awaited step, all of them approved."""

        return self.has_awaiting and all(step.approved for step in self.awaiting)

    @property
    def resume_index(self) -> int | None:
        """Lowest index that still has to run (the breakpoint)."""

        candidates = [step.index for step in self.awaiting]
        if candidates:
            return min(candidates)
        if not self.completed:
            return 0
        return max(step.index for step in self.completed) + 1

    def describe(self) -> dict[str, Any]:
        """JSON-friendly view used by the API/diagnostics."""

        return {
            "workflow_id": str(self.workflow_id),
            "completed_indexes": sorted(self.completed_indexes),
            "awaiting": [
                {
                    "index": step.index,
                    "node_id": step.node_id,
                    "tool_name": step.tool_name,
                    "ticket_id": step.ticket_id,
                    "ticket_status": step.ticket_status,
                    "approved": step.approved,
                }
                for step in self.awaiting
            ],
            "failed": list(self.failed),
            "resume_index": self.resume_index,
        }


def _row_ticket_id(row: AgentTask) -> str | None:
    return str(row.approval_ticket_id) if row.approval_ticket_id else None


async def load_resume_state(
    db: Database,
    *,
    space_id: UUID | None,
    workflow_id: UUID,
) -> ResumeState:
    """Read the step rows of one workflow and classify them.

    Rows of another space are invisible (scoped query). Unknown ``node_id``
    shapes (manually invoked tools carry ``node_id="manual"``) are ignored: they
    are not workflow steps and must not affect the breakpoint.
    """

    statement = select(AgentTask).where(AgentTask.workflow_id == workflow_id)
    if space_id is not None:
        statement = statement.where(AgentTask.space_id == space_id)
    statement = statement.order_by(AgentTask.created_at.asc())
    async with db.session() as session:
        rows = (await session.scalars(statement)).all()

    completed: list[CompletedStep] = []
    awaiting: list[AwaitingStep] = []
    failed: list[str] = []
    for row in rows:
        index = node_index(row.node_id)
        if index is None:
            continue
        if row.status == "completed":
            completed.append(
                CompletedStep(
                    index=index,
                    node_id=str(row.node_id),
                    tool_name=str(row.tool_name or ""),
                    result=row.result,
                    idempotency_key=str(row.idempotency_key or ""),
                )
            )
        elif row.status == TASK_STATUS_AWAITING_APPROVAL:
            awaiting.append(
                AwaitingStep(
                    index=index,
                    node_id=str(row.node_id),
                    tool_name=str(row.tool_name or ""),
                    task_id=str(row.id),
                    ticket_id=_row_ticket_id(row),
                    ticket_status=None,
                )
            )
        elif row.status in {"failed", "audit_failed"}:
            failed.append(str(row.node_id))

    return ResumeState(
        workflow_id=workflow_id,
        completed=tuple(sorted(completed, key=lambda item: item.index)),
        awaiting=tuple(sorted(awaiting, key=lambda item: item.index)),
        failed=tuple(failed),
    )


async def apply_ticket_statuses(
    db: Database,
    *,
    space_id: UUID | None,
    state: ResumeState,
) -> ResumeState:
    """Attach each awaiting step's real ``pending_confirmations.status``.

    Split from :func:`load_resume_state` so the read model stays a single pass
    and the approval lookup can be reused by the auto-resume path. ``None`` for
    an unknown ticket id is kept as "no ticket" — the caller decides whether
    that blocks the resume.
    """

    if not state.awaiting:
        return state
    # Imported lazily to keep the read model importable without the ORM model
    # cycle (models import audit, audit imports contracts).
    from app.modules.platform.models import PendingConfirmation

    wanted = [step.ticket_id for step in state.awaiting if step.ticket_id]
    if not wanted:
        return state
    statement = select(PendingConfirmation).where(
        PendingConfirmation.id.in_([UUID(ticket) for ticket in wanted])
    )
    if space_id is not None:
        statement = statement.where(PendingConfirmation.space_id == space_id)
    async with db.session() as session:
        rows = (await session.scalars(statement)).all()
    status_by_id = {str(row.id): str(row.status) for row in rows}
    return ResumeState(
        workflow_id=state.workflow_id,
        completed=state.completed,
        awaiting=tuple(
            AwaitingStep(
                index=step.index,
                node_id=step.node_id,
                tool_name=step.tool_name,
                task_id=step.task_id,
                ticket_id=step.ticket_id,
                ticket_status=(
                    status_by_id.get(step.ticket_id) if step.ticket_id else None
                ),
            )
            for step in state.awaiting
        ),
        failed=state.failed,
    )


async def find_approval_workflows(
    db: Database,
    *,
    space_id: UUID | None,
    ticket_id: UUID,
) -> list[tuple[UUID, str]]:
    """Return ``(workflow_id, node_id)`` of tasks parked on ``ticket_id``.

    Used by ``POST /confirmations/{id}/accept`` to decide whether an accepted
    ticket should auto-resume a workflow (``workflow.auto_resume_on_approval``).
    """

    statement = select(AgentTask.workflow_id, AgentTask.node_id).where(
        AgentTask.approval_ticket_id == ticket_id,
        AgentTask.status == TASK_STATUS_AWAITING_APPROVAL,
        AgentTask.workflow_id.is_not(None),
    )
    if space_id is not None:
        statement = statement.where(AgentTask.space_id == space_id)
    async with db.session() as session:
        rows = (await session.execute(statement)).all()
    found: list[tuple[UUID, str]] = []
    seen: set[UUID] = set()
    for workflow_id, node_id in rows:
        if workflow_id is None or workflow_id in seen:
            continue
        seen.add(workflow_id)
        found.append((workflow_id, str(node_id or "")))
    return found


__all__ = [
    "AwaitingStep",
    "CompletedStep",
    "NODE_ID_PREFIX",
    "ResumeState",
    "TASK_STATUS_AWAITING_APPROVAL",
    "apply_ticket_statuses",
    "find_approval_workflows",
    "load_resume_state",
    "node_id_for",
    "node_index",
]