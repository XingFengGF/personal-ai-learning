"""V1 minimal deterministic workflow runner (project book 7.8 / 14.1–14.3).

One workflow is a *static* plan: an ordered list of ``{tool_name, intent, args,
deterministic_target_id}`` steps. Nothing here calls a module service directly —
every step is a :class:`~app.kernel.contracts.config.ToolCallRequest` handed to
:meth:`ToolExecutor.invoke`, so the policy / approval / kill-switch / idempotency
gates stay the single write entry point.

V1 budgets (three of the five project-book budget items):

* ``max_steps`` — hard cap 10; a plan longer than the cap runs the allowed
  prefix and terminates with ``budget_max_steps`` (never silently truncates);
* ``max_wall_clock_s`` — hard cap 120 s, checked *before* each step; on expiry
  the remaining steps are marked ``skipped`` and the run ends with
  ``budget_wall_clock``;
* ``max_cost_credits`` — cumulative declared per-call ceiling (a tool's
  ``max_cost_per_call``), checked before each step; over budget ends the run
  with ``budget_cost``.

Cost is an upper bound taken from the tool policy *before* execution, so a
workflow can be rejected without spending anything; a local tool declares
``max_cost_per_call=0`` and therefore never consumes the budget.

Repeated-plan circuit breaker (14.3 budget ⑤): the same canonical plan hash
seen again within 10 minutes for the same space returns ``duplicate_plan``
without touching the executor. The registry is process-local in V1 (the same
trade-off as the in-memory config registry); V2 can move it to
``agent_tasks`` / Redis without changing this API.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from app.kernel.contracts.config import ToolCallRequest, ToolExecutor
from app.kernel.contracts.context import RequestContext
from app.kernel.db.database import Database
from app.kernel.errors import Conflict, ValidationFailed
from app.modules.platform.auditor import Auditor
from app.modules.platform.workflow_resume import (
    CompletedStep,
    ResumeState,
    apply_ticket_statuses,
    load_resume_state,
    node_id_for,
)

logger = logging.getLogger(__name__)

#: Project-book hard caps (14.3 预算①②).
MAX_STEPS_HARD_LIMIT = 10
MAX_WALL_CLOCK_HARD_LIMIT_S = 120
#: Duplicate-plan circuit-breaker window (14.3 预算⑤「N 轮内」).
DUPLICATE_PLAN_WINDOW_S = 600.0
#: Defensive cap on the raw step list before validation (API also caps it).
MAX_STEPS_ACCEPTED = 50

STEP_STATUS_SUCCEEDED = "succeeded"
STEP_STATUS_DENIED = "denied"
STEP_STATUS_ERROR = "error"
STEP_STATUS_AWAITING_APPROVAL = "awaiting_approval"
STEP_STATUS_SKIPPED = "skipped"
#: The tool ran but the deterministic auditor refused its result (14.2).
STEP_STATUS_AUDIT_FAILED = "audit_failed"

RUN_STATUS_COMPLETED = "completed"
RUN_STATUS_FAILED = "failed"
RUN_STATUS_BUDGET_EXCEEDED = "budget_exceeded"
RUN_STATUS_AWAITING_APPROVAL = "awaiting_approval"
RUN_STATUS_DUPLICATE = "duplicate_plan"

ERROR_BUDGET_MAX_STEPS = "budget_max_steps"
ERROR_BUDGET_WALL_CLOCK = "budget_wall_clock"
ERROR_BUDGET_COST = "budget_cost"
ERROR_DUPLICATE_PLAN = "duplicate_plan"
ERROR_TOOL_DENIED = "tool_denied"
ERROR_TOOL_ERROR = "tool_error"
#: 14.2: the step's result failed the deterministic auditor.
ERROR_AUDIT_FAILED = "audit_failed"
#: Resume endpoint refusals (all HTTP 409).
ERROR_NOTHING_TO_RESUME = "nothing_to_resume"
ERROR_APPROVAL_PENDING = "approval_pending"
ERROR_RESUME_PLAN_MISSING = "resume_plan_missing"
ERROR_RESUME_PLAN_MISMATCH = "resume_plan_mismatch"
ERROR_RESUME_UNAVAILABLE = "resume_unavailable"

Clock = Callable[[], float]


@dataclass(frozen=True, slots=True)
class WorkflowStep:
    """One deterministic step; ``args`` are structured fields, never free text."""

    tool_name: str
    intent: str = ""
    args: Mapping[str, Any] = field(default_factory=dict)
    deterministic_target_id: str = ""


@dataclass(frozen=True, slots=True)
class WorkflowPlan:
    """A validated-by-construction plan; use :func:`coerce_plan` for raw dicts."""

    workflow_id: UUID
    steps: tuple[WorkflowStep, ...]
    max_steps: int = MAX_STEPS_HARD_LIMIT
    max_wall_clock_s: int = MAX_WALL_CLOCK_HARD_LIMIT_S
    max_cost_credits: float | None = None
    agent_name: str = "workflow_runner"


@dataclass(frozen=True, slots=True)
class WorkflowStepResult:
    """Per-step status + duration (the API contract of ``/workflows/run``)."""

    index: int
    node_id: str
    tool_name: str
    status: str
    duration_ms: int = 0
    error_code: str | None = None
    error_message: str | None = None
    requires_approval: bool = False
    from_cache: bool = False
    idempotency_key: str | None = None
    result: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "node_id": self.node_id,
            "tool_name": self.tool_name,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "requires_approval": self.requires_approval,
            "from_cache": self.from_cache,
            "idempotency_key": self.idempotency_key,
            "result": self.result,
        }


@dataclass(frozen=True, slots=True)
class WorkflowResult:
    """Outcome of one run: overall status plus every step's status/elapsed."""

    workflow_id: UUID
    status: str
    steps: tuple[WorkflowStepResult, ...]
    plan_hash: str
    elapsed_ms: int = 0
    total_cost_credits: float = 0.0
    error_code: str | None = None
    error_message: str | None = None
    #: True when this result came from ``POST /workflows/{id}/resume``.
    resumed: bool = False
    #: Index the resume actually restarted from (``None`` for a normal run).
    resume_index: int | None = None
    #: Steps replayed from ``agent_tasks`` instead of being executed again.
    skipped_completed: int = 0

    @property
    def ok(self) -> bool:
        return self.status == RUN_STATUS_COMPLETED

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": str(self.workflow_id),
            "status": self.status,
            "plan_hash": self.plan_hash,
            "elapsed_ms": self.elapsed_ms,
            "total_cost_credits": self.total_cost_credits,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "resumed": self.resumed,
            "resume_index": self.resume_index,
            "skipped_completed": self.skipped_completed,
            "steps": [step.to_dict() for step in self.steps],
        }


# ---------------------------------------------------------------------------
# coercion + validation
# ---------------------------------------------------------------------------
def _invalid(path: str, message: str) -> ValidationFailed:
    return ValidationFailed(
        "workflow_plan_invalid",
        f"workflow plan 非法：{path}: {message}",
        details={"field": path, "message": message},
    )


def _parse_uuid(value: Any, path: str) -> UUID:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise _invalid(path, "必须是 UUID") from exc


def _parse_step(raw: Any, index: int) -> WorkflowStep:
    path = f"steps[{index}]"
    if isinstance(raw, WorkflowStep):
        step = raw
    elif isinstance(raw, Mapping):
        tool_name = raw.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise _invalid(f"{path}.tool_name", "必须是非空字符串")
        intent = raw.get("intent", "")
        if not isinstance(intent, str):
            raise _invalid(f"{path}.intent", "必须是字符串")
        args = raw.get("args", {})
        if not isinstance(args, Mapping):
            raise _invalid(f"{path}.args", "必须是 JSON object")
        target = raw.get("deterministic_target_id", "")
        if not isinstance(target, str):
            raise _invalid(f"{path}.deterministic_target_id", "必须是字符串")
        step = WorkflowStep(
            tool_name=tool_name.strip(),
            intent=intent,
            args=dict(args),
            deterministic_target_id=target,
        )
    else:
        raise _invalid(path, "必须是对象")
    if not isinstance(step.tool_name, str) or not step.tool_name.strip():
        raise _invalid(f"{path}.tool_name", "必须是非空字符串")
    if not isinstance(step.args, Mapping):
        raise _invalid(f"{path}.args", "必须是 JSON object")
    return step


def coerce_plan(raw: WorkflowPlan | Mapping[str, Any]) -> WorkflowPlan:
    """Validate a raw plan mapping and return an immutable :class:`WorkflowPlan`."""

    if isinstance(raw, WorkflowPlan):
        plan = raw
    elif isinstance(raw, Mapping):
        steps_raw = raw.get("steps")
        if not isinstance(steps_raw, Sequence) or isinstance(steps_raw, (str, bytes)):
            raise _invalid("steps", "必须是数组")
        if not steps_raw:
            raise _invalid("steps", "至少需要一个步骤")
        if len(steps_raw) > MAX_STEPS_ACCEPTED:
            raise _invalid("steps", f"最多 {MAX_STEPS_ACCEPTED} 个步骤")
        steps = tuple(_parse_step(step, index) for index, step in enumerate(steps_raw))
        workflow_id = raw.get("workflow_id")
        plan = WorkflowPlan(
            workflow_id=(
                _parse_uuid(workflow_id, "workflow_id")
                if workflow_id is not None
                else uuid4()
            ),
            steps=steps,
            max_steps=raw.get("max_steps", MAX_STEPS_HARD_LIMIT),
            max_wall_clock_s=raw.get("max_wall_clock_s", MAX_WALL_CLOCK_HARD_LIMIT_S),
            max_cost_credits=raw.get("max_cost_credits"),
            agent_name=raw.get("agent_name", "workflow_runner"),
        )
    else:
        raise _invalid("$", "必须是 WorkflowPlan 或对象")

    # -- invariant checks (the dataclass path still has to be validated) ----
    if not isinstance(plan.workflow_id, UUID):
        raise _invalid("workflow_id", "必须是 UUID")
    if not isinstance(plan.steps, tuple) or not plan.steps:
        raise _invalid("steps", "至少需要一个步骤")
    if len(plan.steps) > MAX_STEPS_ACCEPTED:
        raise _invalid("steps", f"最多 {MAX_STEPS_ACCEPTED} 个步骤")
    for index, step in enumerate(plan.steps):
        if not isinstance(step, WorkflowStep):
            raise _invalid(f"steps[{index}]", "必须是 WorkflowStep")
        if not step.tool_name or not str(step.tool_name).strip():
            raise _invalid(f"steps[{index}].tool_name", "必须是非空字符串")
        if not isinstance(step.args, Mapping):
            raise _invalid(f"steps[{index}].args", "必须是 JSON object")
    max_steps = plan.max_steps
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        raise _invalid("max_steps", "必须是整数")
    if not 1 <= max_steps <= MAX_STEPS_HARD_LIMIT:
        raise _invalid(
            "max_steps",
            f"必须在 1..{MAX_STEPS_HARD_LIMIT} 之间",
        )
    wall = plan.max_wall_clock_s
    if isinstance(wall, bool) or not isinstance(wall, (int, float)):
        raise _invalid("max_wall_clock_s", "必须是数值")
    if not 1 <= wall <= MAX_WALL_CLOCK_HARD_LIMIT_S:
        raise _invalid(
            "max_wall_clock_s",
            f"必须在 1..{MAX_WALL_CLOCK_HARD_LIMIT_S} 之间",
        )
    cost = plan.max_cost_credits
    if cost is not None:
        if isinstance(cost, bool) or not isinstance(cost, (int, float)):
            raise _invalid("max_cost_credits", "必须是数值或 null")
        if cost < 0:
            raise _invalid("max_cost_credits", "不能小于 0")
    if not isinstance(plan.agent_name, str) or not plan.agent_name:
        raise _invalid("agent_name", "必须是非空字符串")
    return plan


def plan_fingerprint(plan: WorkflowPlan) -> str:
    """Hash the deterministic plan content (workflow_id / agent excluded)."""

    payload = {
        "steps": [
            {
                "tool_name": step.tool_name,
                "intent": step.intent,
                "args": _canonical(step.args),
                "deterministic_target_id": step.deterministic_target_id,
            }
            for step in plan.steps
        ],
        "max_steps": plan.max_steps,
        "max_wall_clock_s": plan.max_wall_clock_s,
        "max_cost_credits": plan.max_cost_credits,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _canonical(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    return value


# ---------------------------------------------------------------------------
# duplicate-plan circuit breaker
# ---------------------------------------------------------------------------
class _RecentPlanStore:
    """Process-local ``plan hash -> last seen`` window (V1, best effort)."""

    def __init__(self, window_s: float = DUPLICATE_PLAN_WINDOW_S, clock: Clock | None = None) -> None:
        self._window_s = max(0.0, float(window_s))
        self._clock = clock or time.monotonic
        self._seen: dict[str, float] = {}

    def _prune(self, now: float) -> None:
        expired = [
            key for key, seen_at in self._seen.items() if now - seen_at >= self._window_s
        ]
        for key in expired:
            self._seen.pop(key, None)

    def is_duplicate(self, key: str) -> bool:
        now = self._clock()
        self._prune(now)
        seen_at = self._seen.get(key)
        return seen_at is not None and now - seen_at < self._window_s

    def remember(self, key: str) -> None:
        self._seen[key] = self._clock()

    def clear(self) -> None:
        self._seen.clear()

    def __len__(self) -> int:
        return len(self._seen)


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------
class WorkflowRunner:
    """Execute a plan step by step through :meth:`ToolExecutor.invoke`.

    ``cost_resolver(tool_name)`` returns the declared per-call ceiling (0 for a
    local tool). ``clock`` is injectable so wall-clock budgets are testable
    without sleeping.

    ``db`` enables the resume path (pause → accept → resume): when it is ``None``
    the runner behaves exactly like the V1 pre-resume version (``resume`` raises
    ``409 resume_unavailable``). ``auditor`` is the deterministic result
    validator (14.2); ``None`` disables the extra check.
    """

    #: Bound on the process-local pause cache (one entry per paused workflow).
    MAX_PAUSED_PLANS = 128

    def __init__(
        self,
        executor: ToolExecutor,
        *,
        cost_resolver: Callable[[str], float] | None = None,
        clock: Clock | None = None,
        duplicate_window_s: float = DUPLICATE_PLAN_WINDOW_S,
        db: Database | None = None,
        auditor: Auditor | None = None,
    ) -> None:
        self._executor = executor
        self._cost_resolver = cost_resolver or (lambda _tool_name: 0.0)
        self._clock = clock or time.monotonic
        self._recent_plans = _RecentPlanStore(duplicate_window_s, self._clock)
        self._db = db
        self._auditor = auditor
        #: ``workflow_id -> plan`` of runs that stopped at ``awaiting_approval``.
        #: Process-local on purpose (same trade-off as the duplicate-plan
        #: window): the durable part — which step is parked and whether its
        #: ticket is accepted — lives in ``agent_tasks`` / ``pending_confirmations``.
        self._paused: dict[UUID, WorkflowPlan] = {}

    # -- introspection ----------------------------------------------------
    @property
    def duplicate_plan_count(self) -> int:
        return len(self._recent_plans)

    @property
    def paused_workflows(self) -> tuple[UUID, ...]:
        return tuple(sorted(self._paused))

    def reset_duplicate_window(self) -> None:
        """Clear the duplicate-plan window (operator/test escape hatch)."""

        self._recent_plans.clear()

    def peek_paused_plan(self, workflow_id: UUID) -> WorkflowPlan | None:
        """Return the cached plan of a paused workflow (``None`` after restart)."""

        return self._paused.get(workflow_id)

    # -- run --------------------------------------------------------------
    async def run(
        self,
        ctx: RequestContext,
        plan: WorkflowPlan | Mapping[str, Any],
    ) -> WorkflowResult:
        """Execute ``plan`` for ``ctx``; never raises for a per-step failure."""

        parsed = coerce_plan(plan)
        started_at = self._clock()
        plan_hash = plan_fingerprint(parsed)

        duplicate_key = f"{ctx.space_id}:{plan_hash}"
        if self._recent_plans.is_duplicate(duplicate_key):
            logger.warning(
                "重复 workflow plan 已拦截: workflow=%s hash=%s",
                parsed.workflow_id,
                plan_hash[:12],
            )
            return self._duplicate_result(parsed, plan_hash, started_at)
        self._recent_plans.remember(duplicate_key)

        return await self._execute_plan(
            ctx,
            parsed,
            plan_hash=plan_hash,
            started_at=started_at,
        )

    async def resume(
        self,
        ctx: RequestContext,
        workflow_id: UUID,
        plan: WorkflowPlan | Mapping[str, Any] | None = None,
    ) -> WorkflowResult:
        """Continue a workflow that stopped at ``awaiting_approval`` (P0-10).

        Preconditions (each refused with a typed ``409``):

        * the workflow has at least one ``awaiting_approval`` step
          (``nothing_to_resume``);
        * every such step's confirmation ticket is ``accepted``
          (``approval_pending``);
        * the plan is known — from ``plan`` or the process-local pause cache
          (``resume_plan_missing``) and matches the parked steps
          (``resume_plan_mismatch``).

        Idempotency: steps whose ``agent_tasks`` row is already ``completed`` are
        replayed (never re-executed) and reported with ``from_cache=True``; the
        executor's own idempotency key returns the stored result of a rerun. A
        second resume therefore answers ``409 nothing_to_resume`` once the run
        finished, and performs no write.
        """

        if self._db is None:
            raise Conflict(
                ERROR_RESUME_UNAVAILABLE,
                "该 WorkflowRunner 未注入数据库，无法读取 workflow 断点",
            )
        state = await load_resume_state(
            self._db,
            space_id=ctx.space_id,
            workflow_id=workflow_id,
        )
        state = await apply_ticket_statuses(
            self._db,
            space_id=ctx.space_id,
            state=state,
        )
        self._assert_resumable(state)
        parsed = self._resume_plan(workflow_id, plan, state)

        started_at = self._clock()
        return await self._execute_plan(
            ctx,
            parsed,
            plan_hash=plan_fingerprint(parsed),
            started_at=started_at,
            completed=state.completed_indexes,
            resumed=True,
            resume_index=state.resume_index,
        )

    # -- resume helpers ----------------------------------------------------
    @staticmethod
    def _assert_resumable(state: ResumeState) -> None:
        details = state.describe()
        if not state.has_awaiting:
            raise Conflict(
                ERROR_NOTHING_TO_RESUME,
                f"workflow {state.workflow_id} 没有处于 awaiting_approval 的步骤，"
                "无可恢复的断点",
                details=details,
            )
        if not state.awaiting_approved:
            pending = [step.node_id for step in state.awaiting if not step.approved]
            raise Conflict(
                ERROR_APPROVAL_PENDING,
                f"审批单尚未通过：{', '.join(pending)}",
                details=details,
            )

    def _resume_plan(
        self,
        workflow_id: UUID,
        plan: WorkflowPlan | Mapping[str, Any] | None,
        state: ResumeState,
    ) -> WorkflowPlan:
        """Resolve and validate the plan a resume must continue."""

        raw: WorkflowPlan | Mapping[str, Any] | None = plan
        if raw is None:
            raw = self._paused.get(workflow_id)
        if raw is None:
            raise Conflict(
                ERROR_RESUME_PLAN_MISSING,
                (
                    "服务端没有该 workflow 的 plan 快照（进程已重启）；"
                    "请在请求体里重新提交 steps 以恢复执行"
                ),
                details=state.describe(),
            )
        parsed = coerce_plan(self._rebind_workflow(raw, workflow_id))
        if len(parsed.steps) <= max(step.index for step in state.awaiting):
            raise Conflict(
                ERROR_RESUME_PLAN_MISMATCH,
                "提交的 steps 少于断点位置，无法恢复到 awaiting_approval 之后",
                details=state.describe(),
            )
        for step in state.awaiting:
            plan_step = parsed.steps[step.index]
            if step.tool_name and plan_step.tool_name != step.tool_name:
                raise Conflict(
                    ERROR_RESUME_PLAN_MISMATCH,
                    (
                        f"断点 {step.node_id} 的工具是 {step.tool_name!r}，"
                        f"提交的 steps 是 {plan_step.tool_name!r}"
                    ),
                    details=state.describe(),
                )
        return parsed

    @staticmethod
    def _rebind_workflow(
        plan: WorkflowPlan | Mapping[str, Any],
        workflow_id: UUID,
    ) -> WorkflowPlan | Mapping[str, Any]:
        """Force the plan's ``workflow_id`` to the path parameter."""

        if isinstance(plan, WorkflowPlan):
            if plan.workflow_id == workflow_id:
                return plan
            return WorkflowPlan(
                workflow_id=workflow_id,
                steps=plan.steps,
                max_steps=plan.max_steps,
                max_wall_clock_s=plan.max_wall_clock_s,
                max_cost_credits=plan.max_cost_credits,
                agent_name=plan.agent_name,
            )
        return {**dict(plan), "workflow_id": workflow_id}

    async def _execute_plan(
        self,
        ctx: RequestContext,
        parsed: WorkflowPlan,
        *,
        plan_hash: str,
        started_at: float,
        completed: Mapping[int, CompletedStep] | None = None,
        resumed: bool = False,
        resume_index: int | None = None,
    ) -> WorkflowResult:
        """Shared step loop for a fresh run and a resume."""

        results: list[WorkflowStepResult] = []
        replay = dict(completed or {})
        skipped_completed = 0
        total_cost = 0.0
        status = RUN_STATUS_COMPLETED
        error_code: str | None = None
        error_message: str | None = None

        for index, step in enumerate(parsed.steps):
            previous = replay.get(index)
            if previous is not None:
                # Already executed before the pause: replay, never re-run.
                results.append(
                    WorkflowStepResult(
                        index=index,
                        node_id=node_id_for(index),
                        tool_name=step.tool_name,
                        status=STEP_STATUS_SUCCEEDED,
                        from_cache=True,
                        idempotency_key=previous.idempotency_key or None,
                        result=previous.result,
                    )
                )
                skipped_completed += 1
                continue

            elapsed_s = self._clock() - started_at
            if index >= parsed.max_steps:
                status, error_code = RUN_STATUS_BUDGET_EXCEEDED, ERROR_BUDGET_MAX_STEPS
                error_message = (
                    f"已执行 {parsed.max_steps} 步，超出 max_steps={parsed.max_steps}"
                )
                break
            if elapsed_s >= float(parsed.max_wall_clock_s):
                status, error_code = (
                    RUN_STATUS_BUDGET_EXCEEDED,
                    ERROR_BUDGET_WALL_CLOCK,
                )
                error_message = (
                    f"已耗时 {elapsed_s:.3f}s，超出 max_wall_clock_s="
                    f"{parsed.max_wall_clock_s}"
                )
                break
            step_cost = self._step_cost(step.tool_name)
            if (
                parsed.max_cost_credits is not None
                and total_cost + step_cost > float(parsed.max_cost_credits)
            ):
                status, error_code = RUN_STATUS_BUDGET_EXCEEDED, ERROR_BUDGET_COST
                error_message = (
                    f"预计累计成本 {total_cost + step_cost:g} 超过 "
                    f"max_cost_credits={parsed.max_cost_credits:g}"
                )
                break

            outcome = await self._run_step(ctx, parsed, step, index)
            if outcome.status == STEP_STATUS_SUCCEEDED:
                outcome = self._audit_step(step, outcome)
            results.append(outcome)
            if outcome.status == STEP_STATUS_SUCCEEDED:
                total_cost += step_cost
                continue
            if outcome.status == STEP_STATUS_AWAITING_APPROVAL:
                status = RUN_STATUS_AWAITING_APPROVAL
            else:
                status = RUN_STATUS_FAILED
            error_code = outcome.error_code
            error_message = outcome.error_message
            break

        # Mark every step that never ran, so the API always returns one entry
        # per plan step (indexes stay aligned with the submitted plan).
        for index in range(len(results), len(parsed.steps)):
            results.append(
                WorkflowStepResult(
                    index=index,
                    node_id=node_id_for(index),
                    tool_name=parsed.steps[index].tool_name,
                    status=STEP_STATUS_SKIPPED,
                )
            )

        if status == RUN_STATUS_AWAITING_APPROVAL:
            self._remember_paused(parsed)
        else:
            self._paused.pop(parsed.workflow_id, None)

        elapsed_ms = max(0, int(round((self._clock() - started_at) * 1000)))
        return WorkflowResult(
            workflow_id=parsed.workflow_id,
            status=status,
            steps=tuple(results),
            plan_hash=plan_hash,
            elapsed_ms=elapsed_ms,
            total_cost_credits=round(total_cost, 6),
            error_code=error_code,
            error_message=error_message,
            resumed=resumed,
            resume_index=resume_index,
            skipped_completed=skipped_completed,
        )

    def _remember_paused(self, plan: WorkflowPlan) -> None:
        """Cache the plan of a paused run, evicting the oldest entries."""

        while len(self._paused) >= self.MAX_PAUSED_PLANS:
            oldest = next(iter(self._paused))
            self._paused.pop(oldest, None)
        self._paused[plan.workflow_id] = plan

    def _audit_step(
        self,
        step: WorkflowStep,
        outcome: WorkflowStepResult,
    ) -> WorkflowStepResult:
        """Run the deterministic auditor on a successful step (14.2).

        The executor already audits and writes the verdict to ``agent_tasks``;
        this second check keeps the runner safe with *any* ``ToolExecutor``
        implementation (a fake executor in a test, a future adapter), because the
        rule "a result that violates the contract must not be treated as
        success" belongs to the orchestrator as well.
        """

        if self._auditor is None:
            return outcome
        try:
            verdict = self._auditor.check(step.tool_name, outcome.result)
        except Exception:  # noqa: BLE001 - an auditor bug must not crash the run
            logger.exception("workflow auditor 异常: %s", step.tool_name)
            verdict = None
        if verdict is None or verdict.ok:
            return outcome
        logger.warning("workflow 步骤审计失败: %s -> %s", step.tool_name, verdict.summary)
        return WorkflowStepResult(
            index=outcome.index,
            node_id=outcome.node_id,
            tool_name=outcome.tool_name,
            status=STEP_STATUS_AUDIT_FAILED,
            duration_ms=outcome.duration_ms,
            error_code=ERROR_AUDIT_FAILED,
            error_message=verdict.summary,
            idempotency_key=outcome.idempotency_key,
            result=outcome.result,
        )

    async def _run_step(
        self,
        ctx: RequestContext,
        plan: WorkflowPlan,
        step: WorkflowStep,
        index: int,
    ) -> WorkflowStepResult:
        call = ToolCallRequest(
            tool_name=step.tool_name,
            intent=step.intent,
            args=dict(step.args),
            agent_name=plan.agent_name,
            workflow_id=plan.workflow_id,
            node_id=node_id_for(index),
            deterministic_target_id=step.deterministic_target_id or step.tool_name,
        )
        step_started = self._clock()
        try:
            result = await self._executor.invoke(ctx, call)
        except Exception as exc:  # noqa: BLE001 - one bad step must not crash the run
            logger.exception("workflow 步骤执行异常: %s", step.tool_name)
            return WorkflowStepResult(
                index=index,
                node_id=node_id_for(index),
                tool_name=step.tool_name,
                status=STEP_STATUS_ERROR,
                duration_ms=_elapsed_ms(step_started, self._clock()),
                error_code=ERROR_TOOL_ERROR,
                error_message=str(exc)[:500],
            )
        duration_ms = _elapsed_ms(step_started, self._clock())
        if not result.allowed:
            audit_failed = result.error_code == ERROR_AUDIT_FAILED
            return WorkflowStepResult(
                index=index,
                node_id=node_id_for(index),
                tool_name=step.tool_name,
                status=(
                    STEP_STATUS_AUDIT_FAILED if audit_failed else STEP_STATUS_DENIED
                ),
                duration_ms=duration_ms,
                error_code=result.error_code or ERROR_TOOL_DENIED,
                error_message=result.error_message or "工具被拒绝执行",
                idempotency_key=result.idempotency_key,
            )
        if result.requires_approval:
            return WorkflowStepResult(
                index=index,
                node_id=node_id_for(index),
                tool_name=step.tool_name,
                status=STEP_STATUS_AWAITING_APPROVAL,
                duration_ms=duration_ms,
                error_code="approval_required",
                error_message="该步骤需要人工审批，工作流在此暂停",
                requires_approval=True,
                idempotency_key=result.idempotency_key,
            )
        return WorkflowStepResult(
            index=index,
            node_id=node_id_for(index),
            tool_name=step.tool_name,
            status=STEP_STATUS_SUCCEEDED,
            duration_ms=duration_ms,
            from_cache=result.from_cache,
            idempotency_key=result.idempotency_key,
            result=result.result,
        )

    def _step_cost(self, tool_name: str) -> float:
        try:
            value = float(self._cost_resolver(tool_name) or 0.0)
        except (TypeError, ValueError):
            logger.warning("工具成本解析失败，按 0 计: %s", tool_name, exc_info=True)
            return 0.0
        return max(0.0, value)

    def _duplicate_result(
        self,
        plan: WorkflowPlan,
        plan_hash: str,
        started_at: float,
    ) -> WorkflowResult:
        steps = tuple(
            WorkflowStepResult(
                index=index,
                node_id=_node_id(index),
                tool_name=step.tool_name,
                status=STEP_STATUS_SKIPPED,
            )
            for index, step in enumerate(plan.steps)
        )
        return WorkflowResult(
            workflow_id=plan.workflow_id,
            status=RUN_STATUS_DUPLICATE,
            steps=steps,
            plan_hash=plan_hash,
            elapsed_ms=_elapsed_ms(started_at, self._clock()),
            error_code=ERROR_DUPLICATE_PLAN,
            error_message=(
                f"同一 plan 在 {DUPLICATE_PLAN_WINDOW_S:g}s 内重复提交，已熔断"
            ),
        )


def _node_id(index: int) -> str:
    """Backward-compatible alias of :func:`workflow_resume.node_id_for`."""

    return node_id_for(index)


def _elapsed_ms(started_at: float, ended_at: float) -> int:
    return max(0, int(round((ended_at - started_at) * 1000)))


#: Mutable default planner helper used by the HTTP layer / tests.
def build_plan(
    steps: Sequence[WorkflowStep | Mapping[str, Any]],
    *,
    workflow_id: UUID | None = None,
    max_steps: int = MAX_STEPS_HARD_LIMIT,
    max_wall_clock_s: int = MAX_WALL_CLOCK_HARD_LIMIT_S,
    max_cost_credits: float | None = None,
    agent_name: str = "workflow_runner",
) -> WorkflowPlan:
    """Convenience constructor that validates like :func:`coerce_plan`."""

    return coerce_plan(
        {
            "workflow_id": workflow_id or uuid4(),
            "steps": list(steps),
            "max_steps": max_steps,
            "max_wall_clock_s": max_wall_clock_s,
            "max_cost_credits": max_cost_credits,
            "agent_name": agent_name,
        }
    )


__all__ = [
    "DUPLICATE_PLAN_WINDOW_S",
    "ERROR_APPROVAL_PENDING",
    "ERROR_AUDIT_FAILED",
    "ERROR_BUDGET_COST",
    "ERROR_BUDGET_MAX_STEPS",
    "ERROR_BUDGET_WALL_CLOCK",
    "ERROR_DUPLICATE_PLAN",
    "ERROR_NOTHING_TO_RESUME",
    "ERROR_RESUME_PLAN_MISMATCH",
    "ERROR_RESUME_PLAN_MISSING",
    "ERROR_RESUME_UNAVAILABLE",
    "ERROR_TOOL_DENIED",
    "ERROR_TOOL_ERROR",
    "MAX_STEPS_ACCEPTED",
    "MAX_STEPS_HARD_LIMIT",
    "MAX_WALL_CLOCK_HARD_LIMIT_S",
    "RUN_STATUS_AWAITING_APPROVAL",
    "RUN_STATUS_BUDGET_EXCEEDED",
    "RUN_STATUS_COMPLETED",
    "RUN_STATUS_DUPLICATE",
    "RUN_STATUS_FAILED",
    "STEP_STATUS_AUDIT_FAILED",
    "STEP_STATUS_AWAITING_APPROVAL",
    "STEP_STATUS_DENIED",
    "STEP_STATUS_ERROR",
    "STEP_STATUS_SKIPPED",
    "STEP_STATUS_SUCCEEDED",
    "WorkflowPlan",
    "WorkflowResult",
    "WorkflowRunner",
    "WorkflowStep",
    "WorkflowStepResult",
    "build_plan",
    "coerce_plan",
    "plan_fingerprint",
]