"""Planning application service: goals, plans, tasks, capacity and queries.

Every method receives :class:`RequestContext` and derives ``space_id`` /
``user_id`` from it. Task creation is also exposed through
``LearningTaskService`` so ``tutor`` can call it with an explicit member id.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.scheduler import DailyCapacity, ReviewCandidate
from app.kernel.errors import Conflict, NotFound, ValidationFailed
from app.modules.planning.contracts import LearningTaskService, TaskInfo
from app.modules.planning.domain import (
    GOAL_STATUSES,
    GOAL_TYPES,
    OPEN_TASK_STATUSES,
    PLAN_STATUSES,
    TASK_STATUSES,
    TASK_TYPES,
    coerce_enum,
    day_bounds,
    ensure_utc,
    normalize_due,
    today_utc,
    utcnow,
)
from app.modules.planning.models import (
    AccountabilityEvent,
    CapacityLedger,
    ExamDate,
    Goal,
    Plan,
    Task,
)
from app.modules.planning.scheduler import (
    DEFAULT_DAILY_MINUTES,
    CapacityReport,
    FixedIntervalReviewScheduler,
    PlanningScheduler,
)
from app.modules.planning.state_sync import load_scheduled_states

logger = logging.getLogger(__name__)

DEFAULT_STUDY_WEEKDAYS: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7)
DEFAULT_DUE_HOUR_UTC = 9

#: 自动排程生成 review 任务的「提前量」：``next_review_at <= now + 1 天`` 才入队。
REVIEW_TASK_HORIZON = timedelta(days=1)

# --------------------------------------------------------------- 6.3 / 6.6 常量
#: 空间用途轴（6.3）：目标属于哪一类用途，供 ``GET /goals?usage=`` 过滤。
GOAL_USAGES: tuple[str, ...] = ("study", "exam", "ability", "project")
DEFAULT_GOAL_USAGE = "study"

#: 任务再协商三选项（6.3）。顺序即状态机允许的输入集合。
RENEGOTIATE_CHOICES: tuple[str, ...] = ("postpone", "reduce", "drop")

#: 督促事件类型（6.6）。
ACCOUNTABILITY_KINDS: tuple[str, ...] = (
    "deferred",
    "dropped",
    "low_completion",
    "nudge",
)

#: 降载/恢复事件主题；总线可以没有订阅者（发布即返回）。
LOAD_ADJUSTED_TOPIC = "planning.load_adjusted"

#: ``load`` 配置段缺失时的兜底（与 ``defaults.json`` 保持一致）。
DEFAULT_LOW_COMPLETION_THRESHOLD = 0.6
DEFAULT_LOAD_STREAK_DAYS = 3
DEFAULT_LOAD_REDUCE_RATIO = 0.1
DEFAULT_LOAD_MIN_DAILY_MINUTES = 30
DEFAULT_LOAD_WINDOW_DAYS = 7
DEFAULT_ACCOUNTABILITY_DAYS = 7
#: 目标数量下限：降到 1 条后不允许再「减半」（避免产生 0 条任务）。
MIN_TARGET_COUNT = 1


def _sanitize_json(value: Any) -> Any:
    """Make payloads JSON-safe (UUID/datetime become strings) without losing keys."""

    if isinstance(value, dict):
        return {str(key): _sanitize_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_json(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return ensure_utc(value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def _task_info(task: Task) -> TaskInfo:
    return TaskInfo(
        task_id=task.id,
        user_id=task.user_id,
        title=task.title,
        task_type=task.task_type,
        due_at=ensure_utc(task.due_at) if task.due_at else None,
        status=task.status,
        payload=dict(task.payload or {}),
    )


def _payload_knowledge_point(knowledge_point_id: UUID) -> Any:
    """SQL predicate ``payload->>'knowledge_point_id' == str(knowledge_point_id)``.

    Pushes the knowledge-point filter into the database (JSONB on PostgreSQL,
    ``json_extract`` on SQLite) so an idempotency probe never loads every open
    task of the user only to discard most of them in Python.
    """

    return Task.payload["knowledge_point_id"].as_string() == str(knowledge_point_id)


def _as_int(value: Any, default: int) -> int:
    """Best-effort int coercion for JSON payload values (bools excluded)."""

    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _target_count(payload: dict[str, Any] | None) -> int:
    """Read the "one task = N items" count from the JSON payload.

    ``target_count`` is authoritative; ``count`` and ``len(question_ids)`` are
    tolerated legacy spellings. A payload without any of them is a single item.
    """

    data = payload if isinstance(payload, dict) else {}
    for key in ("target_count", "count"):
        if key in data:
            return max(MIN_TARGET_COUNT, _as_int(data.get(key), MIN_TARGET_COUNT))
    question_ids = data.get("question_ids")
    if isinstance(question_ids, (list, tuple)) and question_ids:
        return len(question_ids)
    return MIN_TARGET_COUNT


def _retest_payload(
    *,
    knowledge_point_id: UUID,
    question_id: UUID | None,
    variant_type: str | None,
    reason: str,
) -> dict[str, Any]:
    """E3 复测任务的 payload；``retest_degraded`` 是证据降权开关。

    只有原题（``variant_type`` 为空）时 ``retest_degraded=True``：planning 不能
    读 ``questions`` 的内部实现（跨模块只允许契约），变式选择由调用方经
    ``POST /questions/{id}/variant-for-retest`` 完成后再回填本任务。
    """

    payload: dict[str, Any] = {
        "knowledge_point_id": str(knowledge_point_id),
        "source_event": reason,
        "is_retest": True,
        # 无变式 → 降级复测：attempts 以 weight_source=degraded 记账（−0.10）。
        "retest_degraded": variant_type is None,
        "scheduler_algorithm": "fixed_interval",
        "scheduler_version": "v1",
    }
    if question_id is not None:
        payload["question_id"] = str(question_id)
    if variant_type is not None:
        payload["variant_type"] = str(variant_type)
    return payload


def _parse_day(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


@dataclass(frozen=True, slots=True)
class RenegotiationOutcome:
    """Result of ``POST /planning/tasks/{id}/renegotiate`` (one of 3 choices)."""

    task: TaskInfo
    choice: str
    note: str = ""
    event_kind: str = "deferred"
    event_id: UUID | None = None
    target_due_at: datetime | None = None
    target_count: int | None = None
    postponed_count: int = 0
    load_renegotiation_required: bool = False


class PlanningService(LearningTaskService):
    """Default implementation of the planning use cases."""

    def __init__(
        self,
        *,
        db: Any,
        config: Any,
        events: Any | None = None,
        scheduler: PlanningScheduler | None = None,
        review: FixedIntervalReviewScheduler | None = None,
        knowledge_states: Any | None = None,
    ) -> None:
        self._db = db
        self._config = config
        self._events = events
        self._scheduler = scheduler
        self._review = review
        self._knowledge_states = knowledge_states

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _require_space(ctx: RequestContext) -> UUID:
        if ctx.space_id is None:
            raise ValidationFailed("space_required", "该操作需要 space 上下文")
        return ctx.space_id

    @staticmethod
    def _require_user(ctx: RequestContext) -> UUID:
        if ctx.user_id is None:
            raise ValidationFailed("identity_required", "该操作需要用户身份")
        return ctx.user_id

    async def _get_goal(
        self, session: AsyncSession, ctx: RequestContext, goal_id: UUID
    ) -> Goal:
        goal = await session.get(Goal, goal_id)
        if goal is None or goal.space_id != ctx.space_id or goal.user_id != ctx.user_id:
            raise NotFound("goal_not_found", f"目标不存在：{goal_id}")
        return goal

    async def _get_plan(
        self, session: AsyncSession, ctx: RequestContext, plan_id: UUID
    ) -> Plan:
        plan = await session.get(Plan, plan_id)
        if plan is None or plan.space_id != ctx.space_id or plan.user_id != ctx.user_id:
            raise NotFound("plan_not_found", f"计划不存在：{plan_id}")
        return plan

    async def _get_task(
        self, session: AsyncSession, ctx: RequestContext, task_id: UUID
    ) -> Task:
        task = await session.get(Task, task_id)
        if (
            task is None
            or task.space_id != ctx.space_id
            or task.user_id != ctx.user_id
        ):
            raise NotFound("task_not_found", f"任务不存在：{task_id}")
        return task

    def _study_weekdays(self, ctx: RequestContext) -> tuple[int, ...]:
        section = self._config.get(ctx.space_id, "scheduler")
        raw = section.get("study_weekdays") if isinstance(section, dict) else None
        if isinstance(raw, (list, tuple)) and raw:
            days = tuple(
                int(item) for item in raw if isinstance(item, int) and 1 <= int(item) <= 7
            )
            if days:
                return days
        return DEFAULT_STUDY_WEEKDAYS

    @staticmethod
    def _next_study_day(day: date, weekdays: tuple[int, ...]) -> date:
        """First configured study weekday strictly after ``day`` (bounded walk)."""

        candidate = day + timedelta(days=1)
        for _ in range(14):
            if candidate.isoweekday() in weekdays:
                return candidate
            candidate += timedelta(days=1)
        return candidate

    async def _assert_goal_link(
        self,
        session: AsyncSession,
        ctx: RequestContext,
        goal_id: UUID | None,
    ) -> None:
        if goal_id is None:
            return
        goal = await session.get(Goal, goal_id)
        if goal is None or goal.space_id != ctx.space_id or goal.user_id != ctx.user_id:
            raise NotFound("goal_not_found", f"目标不存在：{goal_id}")

    async def _assert_plan_link(
        self,
        session: AsyncSession,
        ctx: RequestContext,
        plan_id: UUID | None,
    ) -> None:
        if plan_id is None:
            return
        plan = await session.get(Plan, plan_id)
        if plan is None or plan.space_id != ctx.space_id or plan.user_id != ctx.user_id:
            raise NotFound("plan_not_found", f"计划不存在：{plan_id}")

    # -------------------------------------------------------------------- goals
    async def list_goals(
        self,
        ctx: RequestContext,
        *,
        status: str | None = None,
        usage: str | None = None,
    ) -> list[Goal]:
        """List goals, optionally filtered by status and 6.3 space usage axis."""

        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        async with self._db.session() as session:
            stmt = select(Goal).where(
                Goal.space_id == space_id, Goal.user_id == user_id
            )
            if status:
                stmt = stmt.where(Goal.status == coerce_enum(status, GOAL_STATUSES, field="status"))
            if usage:
                stmt = stmt.where(
                    Goal.usage == coerce_enum(usage, GOAL_USAGES, field="usage")
                )
            stmt = stmt.order_by(Goal.priority.asc(), Goal.created_at.asc(), Goal.id)
            return list(await session.scalars(stmt))

    async def create_goal(self, ctx: RequestContext, values: dict[str, Any]) -> Goal:
        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        title = str(values.get("title") or "").strip()
        if not title:
            raise ValidationFailed("title_required", "目标标题不能为空")
        goal = Goal(
            id=uuid4(),
            space_id=space_id,
            user_id=user_id,
            title=title,
            description=str(values.get("description") or ""),
            goal_type=coerce_enum(
                values.get("goal_type") or "short", GOAL_TYPES, field="goal_type"
            ),
            priority=int(values.get("priority", 3)),
            target_date=values.get("target_date"),
            status=coerce_enum(
                values.get("status") or "active", GOAL_STATUSES, field="status"
            ),
            usage=coerce_enum(
                values.get("usage") or DEFAULT_GOAL_USAGE,
                GOAL_USAGES,
                field="usage",
            ),
            parent_goal_id=values.get("parent_goal_id"),
            meta=_sanitize_json(values.get("metadata") or {}),
        )
        async with self._db.session() as session:
            session.add(goal)
            await session.flush()
        return goal

    async def update_goal(
        self, ctx: RequestContext, goal_id: UUID, values: dict[str, Any]
    ) -> Goal:
        async with self._db.session() as session:
            goal = await self._get_goal(session, ctx, goal_id)
            if "title" in values:
                title = str(values.get("title") or "").strip()
                if not title:
                    raise ValidationFailed("title_required", "目标标题不能为空")
                goal.title = title
            if "description" in values:
                goal.description = str(values.get("description") or "")
            if "goal_type" in values:
                goal.goal_type = coerce_enum(
                    values.get("goal_type"), GOAL_TYPES, field="goal_type"
                )
            if "priority" in values:
                goal.priority = int(values["priority"])
            if "target_date" in values:
                goal.target_date = values.get("target_date")
            if "status" in values:
                goal.status = coerce_enum(
                    values.get("status"), GOAL_STATUSES, field="status"
                )
            if "parent_goal_id" in values:
                goal.parent_goal_id = values.get("parent_goal_id")
            if "usage" in values:
                goal.usage = coerce_enum(
                    values.get("usage"), GOAL_USAGES, field="usage"
                )
            if "metadata" in values:
                goal.meta = _sanitize_json(values.get("metadata") or {})
            await session.flush()
            await session.refresh(goal)
        return goal

    async def archive_goal(self, ctx: RequestContext, goal_id: UUID) -> Goal:
        return await self.update_goal(ctx, goal_id, {"status": "archived"})

    # -------------------------------------------------------------------- plans
    async def list_plans(
        self,
        ctx: RequestContext,
        *,
        status: str | None = None,
    ) -> list[Plan]:
        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        async with self._db.session() as session:
            stmt = select(Plan).where(
                Plan.space_id == space_id, Plan.user_id == user_id
            )
            if status:
                stmt = stmt.where(Plan.status == coerce_enum(status, PLAN_STATUSES, field="status"))
            stmt = stmt.order_by(Plan.start_date.asc().nulls_last(), Plan.created_at.asc())
            return list(await session.scalars(stmt))

    async def create_plan(self, ctx: RequestContext, values: dict[str, Any]) -> Plan:
        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        title = str(values.get("title") or "").strip()
        if not title:
            raise ValidationFailed("title_required", "计划标题不能为空")
        plan = Plan(
            id=uuid4(),
            space_id=space_id,
            user_id=user_id,
            goal_id=values.get("goal_id"),
            title=title,
            start_date=values.get("start_date"),
            end_date=values.get("end_date"),
            status=coerce_enum(
                values.get("status") or "active", PLAN_STATUSES, field="status"
            ),
            config=_sanitize_json(values.get("config") or {}),
        )
        async with self._db.session() as session:
            await self._assert_goal_link(session, ctx, plan.goal_id)
            session.add(plan)
            await session.flush()
        return plan

    async def update_plan(
        self, ctx: RequestContext, plan_id: UUID, values: dict[str, Any]
    ) -> Plan:
        async with self._db.session() as session:
            plan = await self._get_plan(session, ctx, plan_id)
            if "title" in values:
                title = str(values.get("title") or "").strip()
                if not title:
                    raise ValidationFailed("title_required", "计划标题不能为空")
                plan.title = title
            if "goal_id" in values:
                plan.goal_id = values.get("goal_id")
            if "start_date" in values:
                plan.start_date = values.get("start_date")
            if "end_date" in values:
                plan.end_date = values.get("end_date")
            if "status" in values:
                plan.status = coerce_enum(
                    values.get("status"), PLAN_STATUSES, field="status"
                )
            if "config" in values:
                plan.config = _sanitize_json(values.get("config") or {})
            await session.flush()
            await session.refresh(plan)
        return plan

    async def archive_plan(self, ctx: RequestContext, plan_id: UUID) -> Plan:
        return await self.update_plan(ctx, plan_id, {"status": "archived"})

    # -------------------------------------------------------------------- tasks
    async def list_tasks(
        self,
        ctx: RequestContext,
        *,
        status: str | None = None,
        due_before: datetime | None = None,
    ) -> list[TaskInfo]:
        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        async with self._db.session() as session:
            stmt = select(Task).where(
                Task.space_id == space_id, Task.user_id == user_id
            )
            if status:
                stmt = stmt.where(
                    Task.status == coerce_enum(status, TASK_STATUSES, field="status")
                )
            if due_before is not None:
                stmt = stmt.where(Task.due_at <= ensure_utc(due_before))
            stmt = stmt.order_by(
                Task.due_at.is_(None), Task.due_at.asc(), Task.created_at.asc()
            )
            return [_task_info(task) for task in await session.scalars(stmt)]

    async def create_task(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        title: str,
        task_type: str,
        due_at: datetime | None = None,
        payload: dict | None = None,
        plan_id: UUID | None = None,
        goal_id: UUID | None = None,
    ) -> TaskInfo:
        space_id = self._require_space(ctx)
        clean_title = str(title or "").strip()
        if not clean_title:
            raise ValidationFailed("title_required", "任务标题不能为空")
        kind = coerce_enum(task_type, TASK_TYPES, field="task_type")
        task = Task(
            id=uuid4(),
            space_id=space_id,
            user_id=user_id,
            plan_id=plan_id,
            goal_id=goal_id,
            task_type=kind,
            title=clean_title,
            due_at=normalize_due(due_at),
            status="pending",
            payload=_sanitize_json(payload or {}),
        )
        async with self._db.session() as session:
            await self._assert_plan_link(session, ctx, task.plan_id)
            await self._assert_goal_link(session, ctx, task.goal_id)
            session.add(task)
            await session.flush()
        return _task_info(task)

    async def create_retest_task(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        question_id: UUID | None = None,
        variant_type: str | None = None,
        due_at: datetime | None = None,
        reason: str = "E3",
    ) -> TaskInfo:
        """Idempotent per ``(user_id, knowledge_point_id, due_at)``.

        When ``due_at`` is omitted the E3 retest is due in 24h (the hard
        deadline) and at most one open retest exists per knowledge point, so a
        retried event handler cannot enqueue duplicates.

        复测任务必须带题：``question_id`` 写入 payload；调用方拿到合规变式时再
        传 ``variant_type``（来源 ``POST /questions/{id}/variant-for-retest``），
        payload 的 ``retest_degraded`` 随之变 ``False``。只有原题时为 ``True``，
        attempts 会把该次证据记为 ``weight_source=degraded``（E4 0.90→0.80）。
        重复调用返回同一条任务；E3 先建了降级任务、稍后选到变式时，再调用一次
        即把变式回填进同一 payload（仍不产生第二条 open 任务）。

        查重条件全部下推到 SQL（space + user + ``task_type`` + open 状态 +
        ``payload->>knowledge_point_id`` + due），因此只取最多一行，不再把该
        用户所有 open 任务拉回 Python 过滤。
        """

        explicit_due = normalize_due(due_at)
        due = explicit_due or (utcnow() + timedelta(hours=24)).replace(microsecond=0)
        payload = _retest_payload(
            knowledge_point_id=knowledge_point_id,
            question_id=question_id,
            variant_type=variant_type,
            reason=reason,
        )
        stmt = (
            select(Task)
            .where(
                Task.space_id == ctx.space_id,
                Task.user_id == user_id,
                Task.task_type == "retest",
                Task.status.in_(OPEN_TASK_STATUSES),
                _payload_knowledge_point(knowledge_point_id),
            )
            .order_by(Task.created_at.asc(), Task.id.asc())
            .limit(1)
        )
        if explicit_due is not None:
            # Same due → same task; a retest for another due date is distinct.
            stmt = stmt.where(Task.due_at == due)
        async with self._db.session() as session:
            existing = await session.scalar(stmt)
            if existing is not None:
                current = existing.payload if isinstance(existing.payload, dict) else {}
                if variant_type is not None and current.get("variant_type") != str(
                    variant_type
                ):
                    # E3 自动入队只能带原题（degraded）；调用方选到变式后回填同一
                    # 任务：question_id 指向变式题、清掉降级标记。
                    merged = dict(current)
                    merged.update(
                        {
                            key: value
                            for key, value in payload.items()
                            if key
                            in ("question_id", "variant_type", "retest_degraded")
                        }
                    )
                    existing.payload = _sanitize_json(merged)
                    await session.flush()
                return _task_info(existing)
        return await self.create_task(
            ctx,
            user_id=user_id,
            title="变式/延迟复测",
            task_type="retest",
            due_at=due,
            payload=payload,
        )

    async def create_review_task(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        due_at: datetime,
        step: int = 0,
        reason: str = "review_scheduled",
    ) -> TaskInfo:
        """Idempotent per ``(user_id, knowledge_point_id, due_at)`` (6.2.1).

        自动排程只在该 ``next_review_at`` 距离现在 ≤ 1 天时才建任务；重复事件
        （E1 重放、from-state 定时任务）不会产生第二条 open 记录。

        查重条件全部下推到 SQL（space + user + ``task_type='review'`` + open
        状态 + ``payload->>knowledge_point_id`` + 精确 due），一次幂等调用只有
        一条 ``SELECT``（不存在时再加一条插入），不再全量拉取 open 任务。
        """

        due = normalize_due(due_at)
        stmt = (
            select(Task)
            .where(
                Task.space_id == ctx.space_id,
                Task.user_id == user_id,
                Task.task_type == "review",
                Task.status.in_(OPEN_TASK_STATUSES),
                _payload_knowledge_point(knowledge_point_id),
                Task.due_at == due,
            )
            .order_by(Task.created_at.asc(), Task.id.asc())
            .limit(1)
        )
        async with self._db.session() as session:
            existing = await session.scalar(stmt)
            if existing is not None:
                return _task_info(existing)
        return await self.create_task(
            ctx,
            user_id=user_id,
            title="复习",
            task_type="review",
            due_at=due,
            payload={
                "knowledge_point_id": str(knowledge_point_id),
                "source_event": reason,
                "sched_step": max(0, int(step)),
                "scheduled_from": "state",
                "scheduler_algorithm": "fixed_interval",
                "scheduler_version": "v1",
            },
        )

    # --------------------------------------------------------------------- exams
    async def list_exams(
        self,
        ctx: RequestContext,
        *,
        subject: str | None = None,
    ) -> list[ExamDate]:
        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        async with self._db.session() as session:
            stmt = select(ExamDate).where(
                ExamDate.space_id == space_id, ExamDate.user_id == user_id
            )
            if subject:
                stmt = stmt.where(ExamDate.subject == subject)
            stmt = stmt.order_by(ExamDate.exam_date.asc(), ExamDate.subject.asc())
            return list(await session.scalars(stmt))

    async def create_exam(
        self,
        ctx: RequestContext,
        *,
        subject: str,
        exam_date: date,
        note: str = "",
    ) -> ExamDate:
        """Create one exam date; the same ``(space, user, subject, date)`` is idempotent."""

        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        clean_subject = str(subject or "").strip()
        if not clean_subject:
            raise ValidationFailed("subject_required", "考试科目不能为空")
        async with self._db.session() as session:
            stmt = select(ExamDate).where(
                ExamDate.space_id == space_id,
                ExamDate.user_id == user_id,
                ExamDate.subject == clean_subject,
                ExamDate.exam_date == exam_date,
            )
            existing = await session.scalar(stmt)
            if existing is not None:
                if note and existing.note != note:
                    existing.note = str(note)
                    await session.flush()
                return existing
            exam = ExamDate(
                id=uuid4(),
                space_id=space_id,
                user_id=user_id,
                subject=clean_subject,
                exam_date=exam_date,
                note=str(note or ""),
                schema_version=1,
            )
            session.add(exam)
            await session.flush()
        return exam

    async def delete_exam(self, ctx: RequestContext, exam_id: UUID) -> None:
        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        async with self._db.session() as session:
            exam = await session.get(ExamDate, exam_id)
            if (
                exam is None
                or exam.space_id != space_id
                or exam.user_id != user_id
            ):
                raise NotFound("exam_not_found", f"考试日期不存在：{exam_id}")
            await session.delete(exam)
            await session.flush()

    async def nearest_exam_date(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID | None = None,
        subject: str | None = None,
        now: datetime | None = None,
    ) -> date | None:
        """Closest upcoming exam for the user (6.2.1 countdown / 6.2.3 prep)."""

        target_user = user_id or self._require_user(ctx)
        if self._scheduler is not None:
            return await self._scheduler.nearest_exam_date(
                ctx, target_user, now=now, subject=subject
            )
        current = ensure_utc(now or utcnow()).date()
        async with self._db.session() as session:
            stmt = (
                select(ExamDate)
                .where(
                    ExamDate.space_id == ctx.space_id,
                    ExamDate.user_id == target_user,
                    ExamDate.exam_date >= current,
                )
                .order_by(ExamDate.exam_date.asc())
                .limit(1)
            )
            row = await session.scalar(stmt)
            return row.exam_date if row is not None else None

    # ----------------------------------------------------------------- schedule
    async def materialize_review_tasks(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID | None = None,
        now: datetime | None = None,
        horizon: timedelta = REVIEW_TASK_HORIZON,
    ) -> list[TaskInfo]:
        """把 ``user_knowledge_states.next_review_at`` 落成可执行的 review 任务。

        V1 的「排期算得出、任务不生成」正断在这里：作答事件只在 24h 内建任务，
        更远的复习需要一个确定性入口（定时任务 / ``POST /schedule/from-state``）
        来补齐。幂等由 :meth:`create_review_task` 保证。
        """

        target_user = user_id or self._require_user(ctx)
        current = ensure_utc(now or utcnow())
        deadline = current + horizon
        states = await load_scheduled_states(
            self._knowledge_states, ctx, target_user, due_before=deadline
        )
        created: list[TaskInfo] = []
        for point_id, state in states.items():
            due = state.next_review_at
            if due is None or ensure_utc(due) > deadline:
                continue
            created.append(
                await self.create_review_task(
                    ctx,
                    user_id=target_user,
                    knowledge_point_id=point_id,
                    due_at=ensure_utc(due),
                    step=state.sched_step,
                    reason="schedule_from_state",
                )
            )
        return created

    async def schedule_from_state(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID | None = None,
        days: int = 1,
        now: datetime | None = None,
    ) -> list[TaskInfo]:
        """Public entry used by ``POST /planning/schedule/from-state``."""

        horizon = timedelta(days=max(0, int(days)))
        return await self.materialize_review_tasks(
            ctx, user_id=user_id, now=now, horizon=horizon
        )

    async def update_task(
        self, ctx: RequestContext, task_id: UUID, values: dict[str, Any]
    ) -> TaskInfo:
        async with self._db.session() as session:
            task = await self._get_task(session, ctx, task_id)
            if "title" in values:
                title = str(values.get("title") or "").strip()
                if not title:
                    raise ValidationFailed("title_required", "任务标题不能为空")
                task.title = title
            if "due_at" in values:
                task.due_at = normalize_due(values.get("due_at"))
            if "status" in values:
                status = coerce_enum(values.get("status"), TASK_STATUSES, field="status")
                task.status = status
                if status == "done":
                    if task.completed_at is None:
                        task.completed_at = utcnow()
                else:
                    task.completed_at = None
            if "payload" in values:
                task.payload = _sanitize_json(values.get("payload") or {})
            if "plan_id" in values:
                await self._assert_plan_link(session, ctx, values.get("plan_id"))
                task.plan_id = values.get("plan_id")
            if "goal_id" in values:
                await self._assert_goal_link(session, ctx, values.get("goal_id"))
                task.goal_id = values.get("goal_id")
            await session.flush()
            return _task_info(task)

    async def complete_task(
        self,
        ctx: RequestContext,
        task_id: UUID,
        *,
        now: datetime | None = None,
        duration_sec: int | None = None,
    ) -> TaskInfo:
        """Mark done and feed the 6.2.3 time ledger (used minutes + EMA).

        ``duration_sec`` (from ``POST /tasks/{id}/complete``) updates both
        ``used_minutes`` and the per-kind duration EMA
        (``capacity.avg_minutes_by_type``), which drives ``weighted_avg_sec``.
        """

        current = ensure_utc(now or utcnow())
        async with self._db.session() as session:
            task = await self._get_task(session, ctx, task_id)
            if task.status in ("cancelled",):
                raise Conflict("task_cancelled", "已取消的任务不能标记完成")
            task.status = "done"
            task.completed_at = current
            payload = dict(task.payload or {})
            minutes: int | None = None
            seconds: int | None = None
            if duration_sec is not None:
                seconds = max(0, int(duration_sec))
            elif isinstance(payload.get("duration_sec"), (int, float)):
                seconds = max(0, int(payload["duration_sec"]))
            if seconds is not None:
                payload["duration_sec"] = seconds
                minutes = max(0, int(round(seconds / 60.0)))
            else:
                legacy = payload.get("duration_minutes")
                if isinstance(legacy, (int, float)) and legacy > 0:
                    minutes = int(legacy)
            task.payload = _sanitize_json(payload)
            if minutes is not None:
                if self._scheduler is not None:
                    await self._scheduler.add_used_minutes(
                        ctx, user_id=task.user_id, minutes=minutes, now=current
                    )
                else:
                    await self._add_used_minutes(
                        session,
                        user_id=task.user_id,
                        day=today_utc(current),
                        minutes=minutes,
                    )
            await session.flush()
            info = _task_info(task)
            task_type = task.task_type
        if seconds is not None and self._scheduler is not None:
            await self._scheduler.record_duration(
                ctx,
                user_id=info.user_id,
                task_type=task_type,
                duration_sec=float(seconds),
                now=current,
            )
        # 6.6 负荷保护：每次完成都会顺带评估一次（幂等、无低完成序列时零写入），
        # 因此降载/恢复不需要额外的定时任务入口。
        try:
            await self.evaluate_load(ctx, now=current)
        except Exception:  # noqa: BLE001 - 评估失败不能回滚「已完成」
            logger.exception("负荷保护评估失败（不影响任务完成）")
        return info

    async def _postpone(
        self,
        ctx: RequestContext,
        task_id: UUID,
        *,
        reason: str = "user",
        note: str = "",
        now: datetime | None = None,
    ) -> tuple[TaskInfo, bool, UUID]:
        """顺延的唯一实现；返回 ``(task, needs_renegotiation, event_id)``。"""

        current = ensure_utc(now or utcnow())
        today = current.date()
        weekdays = self._study_weekdays(ctx)
        async with self._db.session() as session:
            task = await self._get_task(session, ctx, task_id)
            if task.status == "done":
                raise Conflict("task_done", "已完成的任务不能顺延")
            if task.status == "cancelled":
                raise Conflict("task_cancelled", "已取消的任务不能顺延")
            due = ensure_utc(task.due_at) if task.due_at else None
            due_day = due.date() if due is not None else today
            if due_day > today:
                raise Conflict("task_not_due", "未到期任务无需顺延，请直接修改截止时间")
            lateness = (today - due_day).days
            if lateness <= 2:
                target_day = today + timedelta(days=1)
                branch = "next_day"
            else:
                target_day = self._next_study_day(today, weekdays)
                branch = "next_study_day"
            clock = due.timetz().replace(tzinfo=None) if due is not None else time(
                DEFAULT_DUE_HOUR_UTC, 0
            )
            target_due = datetime.combine(target_day, clock, tzinfo=UTC)
            task.due_at = target_due
            task.postponed_count = int(task.postponed_count or 0) + 1
            task.status = "postponed"
            task.defer_reason = reason
            task.schedule_reason = f"postponed:{branch}"
            payload = dict(task.payload or {})
            payload["postponed_reason"] = reason
            payload["postponed_branch"] = branch
            payload["postponed_count"] = task.postponed_count
            task.payload = _sanitize_json(payload)
            needs_renegotiation = task.postponed_count >= 3
            await session.flush()
            info = _task_info(task)
            event_payload: dict[str, Any] = {
                "task_id": str(task.id),
                "choice": "postpone",
                "action": "postpone",
                "reason": reason,
                "branch": branch,
                "postponed_count": task.postponed_count,
                "source_due_at": due.isoformat() if due is not None else None,
                "target_due_at": target_due.isoformat(),
                "renegotiation_required": needs_renegotiation,
            }
            if note:
                event_payload["note"] = note
            event = await self._record_accountability(
                session,
                space_id=task.space_id,
                user_id=task.user_id,
                kind="deferred",
                payload=event_payload,
                now=current,
            )
            if needs_renegotiation:
                # 连续顺延 3 次 = 需要再协商；同时留一条督促事件（6.6）。
                await self._record_accountability(
                    session,
                    space_id=task.space_id,
                    user_id=task.user_id,
                    kind="nudge",
                    payload={
                        **event_payload,
                        "nudge": "renegotiate_after_three_postpones",
                    },
                    now=current,
                )
        return info, needs_renegotiation, event.id

    async def postpone_task(
        self,
        ctx: RequestContext,
        task_id: UUID,
        *,
        reason: str = "user",
        note: str = "",
        now: datetime | None = None,
    ) -> tuple[TaskInfo, bool]:
        """Deterministic 6.6 reschedule; returns ``(task, needs_renegotiation)``."""

        info, needs_renegotiation, _ = await self._postpone(
            ctx, task_id, reason=reason, note=note, now=now
        )
        return info, needs_renegotiation

    # ------------------------------------------------------- 6.3 任务再协商
    async def renegotiate_task(
        self,
        ctx: RequestContext,
        task_id: UUID,
        *,
        choice: str,
        note: str = "",
        now: datetime | None = None,
    ) -> RenegotiationOutcome:
        """任务再协商三选项（6.3）：顺延 / 减量 / 放弃。

        状态机（``done`` 与 ``cancelled`` 都是终态，任何选项都会被拒绝）：

        * ``postpone`` → 复用 6.6 顺延规则（``status=postponed``，``due_at``
          前移，``postponed_count += 1``），写 ``deferred`` 事件；
        * ``reduce`` → ``payload.target_count`` 减半（向下取整，下限 1），任务
          状态不变、不新建表，写 ``deferred`` 事件（``action=reduce``）；
        * ``drop`` → ``status=cancelled`` + ``defer_reason="dropped_by_user"``，
          写 ``dropped`` 事件。

        三种选择都会在同一个事务里写 ``accountability_events``，因此审计与
        状态变更要么同时生效、要么都不生效。
        """

        clean = coerce_enum(choice, RENEGOTIATE_CHOICES, field="choice")
        clean_note = str(note or "").strip()[:500]
        current = ensure_utc(now or utcnow())
        if clean == "postpone":
            info, needs_renegotiation, event_id = await self._postpone(
                ctx, task_id, reason="renegotiate", note=clean_note, now=current
            )
            return RenegotiationOutcome(
                task=info,
                choice=clean,
                note=clean_note,
                event_kind="deferred",
                event_id=event_id,
                target_due_at=info.due_at,
                target_count=_target_count(info.payload),
                postponed_count=_as_int(info.payload.get("postponed_count"), 0),
                load_renegotiation_required=needs_renegotiation,
            )
        if clean == "reduce":
            return await self._renegotiate_reduce(
                ctx, task_id, note=clean_note, now=current
            )
        return await self._renegotiate_drop(
            ctx, task_id, note=clean_note, now=current
        )

    async def _renegotiate_reduce(
        self,
        ctx: RequestContext,
        task_id: UUID,
        *,
        note: str,
        now: datetime,
    ) -> RenegotiationOutcome:
        async with self._db.session() as session:
            task = await self._get_task(session, ctx, task_id)
            if task.status == "done":
                raise Conflict("task_done", "已完成的任务不能减量")
            if task.status == "cancelled":
                raise Conflict("task_cancelled", "已取消的任务不能减量")
            payload = dict(task.payload or {})
            before = _target_count(payload)
            if before <= MIN_TARGET_COUNT:
                raise ValidationFailed(
                    "target_count_too_small",
                    "目标数量已是下限（1），无法再减半；请改选顺延或放弃",
                )
            after = max(MIN_TARGET_COUNT, before // 2)
            payload["target_count"] = after
            payload["target_count_before"] = before
            payload["renegotiated"] = True
            payload["renegotiated_at"] = now
            if note:
                payload["renegotiation_note"] = note
            task.payload = _sanitize_json(payload)
            if not task.defer_reason:
                task.defer_reason = "reduced_by_user"
            await session.flush()
            info = _task_info(task)
            event = await self._record_accountability(
                session,
                space_id=task.space_id,
                user_id=task.user_id,
                kind="deferred",
                payload={
                    "task_id": str(task.id),
                    "choice": "reduce",
                    "action": "reduce",
                    "target_count_before": before,
                    "target_count": after,
                    "note": note,
                },
                now=now,
            )
            event_id = event.id
        return RenegotiationOutcome(
            task=info,
            choice="reduce",
            note=note,
            event_kind="deferred",
            event_id=event_id,
            target_due_at=info.due_at,
            target_count=after,
            postponed_count=_as_int(info.payload.get("postponed_count"), 0),
        )

    async def _renegotiate_drop(
        self,
        ctx: RequestContext,
        task_id: UUID,
        *,
        note: str,
        now: datetime,
    ) -> RenegotiationOutcome:
        async with self._db.session() as session:
            task = await self._get_task(session, ctx, task_id)
            if task.status == "done":
                raise Conflict("task_done", "已完成的任务不能放弃")
            if task.status == "cancelled":
                raise Conflict("task_cancelled", "已取消的任务不能重复放弃")
            previous_status = task.status
            payload = dict(task.payload or {})
            payload["dropped_by_user"] = True
            payload["dropped_at"] = now
            if note:
                payload["drop_note"] = note
            task.payload = _sanitize_json(payload)
            task.status = "cancelled"
            task.completed_at = None
            task.defer_reason = "dropped_by_user"
            task.schedule_reason = "dropped_by_user"
            await session.flush()
            info = _task_info(task)
            event = await self._record_accountability(
                session,
                space_id=task.space_id,
                user_id=task.user_id,
                kind="dropped",
                payload={
                    "task_id": str(task.id),
                    "choice": "drop",
                    "action": "drop",
                    "previous_status": previous_status,
                    "note": note,
                },
                now=now,
            )
            event_id = event.id
        return RenegotiationOutcome(
            task=info,
            choice="drop",
            note=note,
            event_kind="dropped",
            event_id=event_id,
            target_due_at=info.due_at,
            target_count=_target_count(info.payload),
            postponed_count=_as_int(info.payload.get("postponed_count"), 0),
        )

    # ------------------------------------------------------- 6.6 督促事件表
    async def _record_accountability(
        self,
        session: AsyncSession,
        *,
        space_id: UUID,
        user_id: UUID,
        kind: str,
        payload: dict[str, Any],
        now: datetime,
    ) -> AccountabilityEvent:
        """Append one accountability event inside the caller's transaction."""

        event = AccountabilityEvent(
            id=uuid4(),
            space_id=space_id,
            user_id=user_id,
            kind=coerce_enum(kind, ACCOUNTABILITY_KINDS, field="kind"),
            payload=_sanitize_json(payload),
            created_at=ensure_utc(now),
        )
        session.add(event)
        await session.flush()
        return event

    async def list_accountability(
        self,
        ctx: RequestContext,
        *,
        days: int | None = None,
        kind: str | None = None,
        now: datetime | None = None,
    ) -> list[AccountabilityEvent]:
        """督促事件列表（``GET /planning/accountability``），空间/用户隔离。

        ``days`` 缺省取 ``load.accountability_days``（默认 7 天）。
        """

        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        clean_kind = (
            coerce_enum(kind, ACCOUNTABILITY_KINDS, field="kind") if kind else None
        )
        default_days = int(self.load_config(ctx)["accountability_days"])
        span = max(1, min(_as_int(days, default_days), 365))
        cutoff = ensure_utc(now or utcnow()) - timedelta(days=span)
        async with self._db.session() as session:
            stmt = select(AccountabilityEvent).where(
                AccountabilityEvent.space_id == space_id,
                AccountabilityEvent.user_id == user_id,
                AccountabilityEvent.created_at >= cutoff,
            )
            if clean_kind:
                stmt = stmt.where(AccountabilityEvent.kind == clean_kind)
            stmt = stmt.order_by(
                AccountabilityEvent.created_at.desc(), AccountabilityEvent.id
            )
            return list(await session.scalars(stmt))

    async def tasks_today(
        self, ctx: RequestContext, *, now: datetime | None = None
    ) -> list[TaskInfo]:
        """Today's executable list, ordered by ``due_at`` (6.2.3 due 排序).

        到期的 ``review`` / ``retest`` 任务（自动排程产物）与 ``new`` /
        ``ability`` / ``exam_prep`` 一起返回；排序稳定为 ``due_at`` 升序。
        """

        current = ensure_utc(now or utcnow())
        start, end = day_bounds(current.date())
        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        async with self._db.session() as session:
            stmt = (
                select(Task)
                .where(
                    Task.space_id == space_id,
                    Task.user_id == user_id,
                    Task.status.in_((*OPEN_TASK_STATUSES, "done")),
                    Task.due_at >= start,
                    Task.due_at < end,
                )
                .order_by(Task.due_at.asc(), Task.created_at.asc(), Task.id)
            )
            return [_task_info(task) for task in await session.scalars(stmt)]

    async def due_tasks(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID | None = None,
        limit: int = 50,
        now: datetime | None = None,
    ) -> list[TaskInfo]:
        """Due reviews (6.2.1), read from the state table first then tasks.

        ``user_knowledge_states.next_review_at`` 是排期的唯一权威；读之前先用
        :meth:`materialize_review_tasks` 把缺失的任务补齐（幂等），因此返回的
        永远是「真的到期且可执行」的 review 任务。
        """

        target_user = user_id or self._require_user(ctx)
        current = ensure_utc(now or utcnow())
        space_id = self._require_space(ctx)
        try:
            await self.materialize_review_tasks(
                ctx, user_id=target_user, now=current, horizon=timedelta(0)
            )
        except Exception:  # noqa: BLE001 - 状态不可读时回落到任务账本
            pass
        async with self._db.session() as session:
            stmt = (
                select(Task)
                .where(
                    Task.space_id == space_id,
                    Task.user_id == target_user,
                    Task.task_type.in_(("review", "retest")),
                    Task.status.in_(OPEN_TASK_STATUSES),
                    Task.due_at.is_not(None),
                    Task.due_at <= current,
                )
                .order_by(Task.due_at.asc(), Task.created_at.asc(), Task.id)
                .limit(max(1, min(int(limit), 500)))
            )
            return [_task_info(task) for task in await session.scalars(stmt)]

    # ----------------------------------------------------------------- capacity
    async def capacity_allocate(
        self,
        ctx: RequestContext,
        *,
        candidates: list[ReviewCandidate] | None = None,
        quota: int | None = None,
        now: datetime | None = None,
        daily_minutes: int | None = None,
        exam_date: date | None = None,
    ) -> CapacityReport:
        """Derive or accept candidates, allocate, then flag deferred tasks.

        调用前先补齐到期 review 任务（幂等），保证「排期算得出 → 任务真的生成」；
        ``daily_minutes`` 支持当日临时下调可用时长（6.2.3 验收场景），
        ``exam_date`` 缺省取用户最近一场考试。
        """

        if self._scheduler is None:
            raise ValidationFailed("scheduler_unavailable", "调度内核未就绪")
        current = ensure_utc(now or utcnow())
        user_id = self._require_user(ctx)
        try:
            await self.materialize_review_tasks(
                ctx, user_id=user_id, now=current, horizon=REVIEW_TASK_HORIZON
            )
        except Exception:  # noqa: BLE001 - 任务补齐失败不阻断分配
            pass
        pool = (
            list(candidates)
            if candidates is not None
            else await self.capacity_candidates(ctx, now=current)
        )
        capacity = self._scheduler.capacity_config(ctx)
        report = await self._scheduler.allocate_with_report(
            ctx,
            pool,
            capacity=DailyCapacity(
                daily_new_max=capacity["daily_new_max"],
                daily_review_max=capacity["daily_review_max"],
                daily_other_max=capacity["daily_other_max"],
                ability_min_per_week=capacity["ability_min_per_week"],
                exam_prep_max_ratio=capacity["exam_prep_max_ratio"],
            ),
            now=current,
            daily_minutes=daily_minutes,
            exam_date=exam_date,
            exam_prep_boost_days=int(capacity["exam_prep_boost_days"]),
        )
        deferred_task_ids = [
            UUID(str(candidate.metadata["task_id"]))
            for candidate in report.outcome.deferred
            if isinstance(candidate.metadata, dict) and candidate.metadata.get("task_id")
        ]
        if deferred_task_ids:
            async with self._db.session() as session:
                stmt = select(Task).where(Task.id.in_(deferred_task_ids))
                for task in await session.scalars(stmt):
                    task.defer_reason = "capacity"
                    payload = dict(task.payload or {})
                    payload["deferred_by"] = "capacity"
                    task.payload = _sanitize_json(payload)
        return report

    async def capacity_candidates(
        self, ctx: RequestContext, *, now: datetime | None = None
    ) -> list[ReviewCandidate]:
        """Map today's open tasks (plus overdue ones) to review candidates."""

        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        current = ensure_utc(now or utcnow())
        _, end = day_bounds(current.date())
        async with self._db.session() as session:
            stmt = (
                select(Task)
                .where(
                    Task.space_id == space_id,
                    Task.user_id == user_id,
                    Task.status.in_(OPEN_TASK_STATUSES),
                    Task.due_at.is_not(None),
                    Task.due_at < end,
                )
                .order_by(Task.due_at.asc(), Task.created_at.asc())
            )
            tasks = list(await session.scalars(stmt))
        candidates: list[ReviewCandidate] = []
        for task in tasks:
            candidates.append(self.candidate_from_task(task, now=current))
        return candidates

    @staticmethod
    def candidate_from_task(task: Task, *, now: datetime | None = None) -> ReviewCandidate:
        payload = task.payload if isinstance(task.payload, dict) else {}
        point_id = payload.get("knowledge_point_id")
        try:
            knowledge_point_id = UUID(str(point_id)) if point_id else task.id
        except (TypeError, ValueError):
            knowledge_point_id = task.id
        question_ids: list[UUID] = []
        for raw in payload.get("question_ids") or []:
            try:
                question_ids.append(UUID(str(raw)))
            except (TypeError, ValueError):
                continue
        priority = float(payload.get("priority", 0.0) or 0.0)
        if task.defer_reason == "capacity":
            # Passive deferral lifts the item one priority tier (6.2.3).
            priority += 1.0
        category = PlanningService.category_for_task(task, now=now)
        return ReviewCandidate(
            user_id=task.user_id,
            knowledge_point_id=knowledge_point_id,
            due_at=ensure_utc(task.due_at) if task.due_at else None,
            priority=priority,
            stage_tag=payload.get("stage_tag"),
            question_ids=tuple(question_ids),
            metadata={
                "category": category,
                "task_id": str(task.id),
                "task_type": task.task_type,
            },
        )

    @staticmethod
    def category_for_task(task: Task, *, now: datetime | None = None) -> str:
        payload = task.payload if isinstance(task.payload, dict) else {}
        kind = task.task_type
        if kind == "new":
            return "new"
        if kind == "ability":
            return "ability"
        if kind == "exam_prep":
            return "exam_prep"
        if kind == "retest":
            return "e3_retest"
        if kind == "review":
            if payload.get("source_event") == "E3" or payload.get("is_retest"):
                return "e3_retest"
            if task.due_at is not None:
                due = ensure_utc(task.due_at)
                reference = ensure_utc(now or utcnow())
                if due < reference.replace(microsecond=0) - timedelta(days=2):
                    return "overdue"
            return "due_recent"
        return "due_recent"

    async def capacity_today(
        self, ctx: RequestContext, *, now: datetime | None = None
    ) -> Any:
        if self._scheduler is None:
            raise ValidationFailed("scheduler_unavailable", "调度内核未就绪")
        return await self._scheduler.capacity_snapshot(ctx, now=now)

    async def _add_used_minutes(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        day: date,
        minutes: int,
    ) -> None:
        stmt = select(CapacityLedger).where(
            CapacityLedger.user_id == user_id, CapacityLedger.day == day
        )
        row = await session.scalar(stmt)
        if row is None:
            session.add(
                CapacityLedger(
                    id=uuid4(),
                    user_id=user_id,
                    day=day,
                    used_minutes=max(0, minutes),
                )
            )
        else:
            row.used_minutes = int(row.used_minutes or 0) + max(0, minutes)

    # --------------------------------------------------------- 6.6 负荷保护
    def load_config(self, ctx: RequestContext) -> dict[str, Any]:
        """Effective ``load`` policy (defaults.json ``load`` section).

        ``load`` 是独立配置段；若部署方把策略嵌在 ``capacity.load`` 里也兼容，
        便于老配置平滑迁移。
        """

        section = self._config.get(ctx.space_id, "load")
        if not isinstance(section, dict) or not section:
            capacity = self._config.get(ctx.space_id, "capacity")
            nested = capacity.get("load") if isinstance(capacity, dict) else None
            section = nested if isinstance(nested, dict) else {}
        threshold = _as_float(
            section.get("low_completion_threshold"),
            DEFAULT_LOW_COMPLETION_THRESHOLD,
        )
        return {
            "enabled": bool(section.get("enabled", True)),
            "low_completion_threshold": min(1.0, max(0.0, threshold)),
            "low_streak_days": max(
                1, _as_int(section.get("low_streak_days"), DEFAULT_LOAD_STREAK_DAYS)
            ),
            "high_streak_days": max(
                1, _as_int(section.get("high_streak_days"), DEFAULT_LOAD_STREAK_DAYS)
            ),
            "reduce_ratio": max(
                0.0,
                min(
                    1.0,
                    _as_float(section.get("reduce_ratio"), DEFAULT_LOAD_REDUCE_RATIO),
                ),
            ),
            "min_daily_minutes": max(
                1,
                _as_int(section.get("min_daily_minutes"), DEFAULT_LOAD_MIN_DAILY_MINUTES),
            ),
            "window_days": max(
                DEFAULT_LOAD_STREAK_DAYS,
                _as_int(section.get("window_days"), DEFAULT_LOAD_WINDOW_DAYS),
            ),
            "accountability_days": max(
                1,
                _as_int(
                    section.get("accountability_days"), DEFAULT_ACCOUNTABILITY_DAYS
                ),
            ),
        }

    def base_daily_minutes(self, ctx: RequestContext) -> int:
        """The user's non-reduced daily quota (``capacity.daily_minutes``)."""

        section = self._config.get(ctx.space_id, "capacity")
        raw = section.get("daily_minutes") if isinstance(section, dict) else None
        minutes = _as_int(raw, DEFAULT_DAILY_MINUTES)
        return max(1, minutes)

    @staticmethod
    def _minutes_for_steps(base: int, steps: int, config: dict[str, Any]) -> int:
        """Per-step 10% reduction of the base quota, floored at the minimum."""

        ratio = float(config["reduce_ratio"])
        floor = int(config["min_daily_minutes"])
        candidate = int(round(base * (1.0 - ratio * max(0, int(steps)))))
        # 下限不能高于基线：``daily_minutes < min_daily_minutes`` 的配置下不降载。
        return min(base, max(floor, candidate))

    async def _day_completion(
        self,
        session: AsyncSession,
        *,
        space_id: UUID,
        user_id: UUID,
        day: date,
    ) -> tuple[int, int]:
        """``(done, total)`` of tasks due on one UTC day (cancelled excluded)."""

        start, end = day_bounds(day)
        stmt = select(Task.status).where(
            Task.space_id == space_id,
            Task.user_id == user_id,
            Task.due_at.is_not(None),
            Task.due_at >= start,
            Task.due_at < end,
            Task.status != "cancelled",
        )
        rows = [str(status) for status in await session.scalars(stmt)]
        return sum(1 for status in rows if status == "done"), len(rows)

    async def _ledger_row(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        day: date,
    ) -> CapacityLedger | None:
        stmt = select(CapacityLedger).where(
            CapacityLedger.user_id == user_id, CapacityLedger.day == day
        )
        return await session.scalar(stmt)

    async def _load_state(
        self,
        session: AsyncSession,
        *,
        space_id: UUID,
        user_id: UUID,
    ) -> tuple[int, date | None, str | None]:
        """Latest load adjustment as ``(reduce_steps, adjust_day, direction)``.

        以 ``accountability_events`` 里最后一条 ``low_completion`` 为准：该表只追加，
        不会被分配链路重写，因此降载状态在跨日分配后仍然成立。
        """

        stmt = (
            select(AccountabilityEvent)
            .where(
                AccountabilityEvent.space_id == space_id,
                AccountabilityEvent.user_id == user_id,
                AccountabilityEvent.kind == "low_completion",
            )
            .order_by(AccountabilityEvent.created_at.desc(), AccountabilityEvent.id)
            .limit(1)
        )
        event = await session.scalar(stmt)
        if event is None:
            return 0, None, None
        payload = dict(event.payload or {})
        steps = max(0, _as_int(payload.get("reduce_steps"), 0))
        day = _parse_day(payload.get("day"))
        direction = "down" if str(payload.get("action") or "") == "reduced" else "up"
        return steps, day, direction

    async def evaluate_load(
        self,
        ctx: RequestContext,
        *,
        now: datetime | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        """负荷保护评估（6.6）：连续低完成降载 / 连续恢复回补。

        口径（UTC 日历日，账号级）：

        * 只看**已结束**的日子（``today - 1`` 往前 ``window_days`` 天），今天不完整
          不参与，避免"上午还没做完"被误判为低完成；
        * 当日完成率 = 当日到期且未取消的任务中 ``status == "done"`` 的占比；
          当日没有任务 → ``has_data=False``，既不算低也不算高（不降载），且会
          中断连续序列；
        * 恰好等于阈值（例如 0.6）**不算低**（严格小于才降载）；
        * 连续 ``low_streak_days``（默认 3）天低完成 → 当天账本
          ``daily_minutes`` 按基线降 10%，下限 ``min_daily_minutes``（默认 30），
          写 ``payload.auto_reduced=True`` 并记 ``low_completion`` 事件；
        * 每次调整后至少再累计 ``low_streak_days`` 个低完成日才会再降一档
          （避免一天一降的滚雪球）；
        * 连续 ``high_streak_days`` 天达标 → 回补一档（10%），退回基线后
          ``auto_reduced=False``；
        * 降载/回补都会发布 ``planning.load_adjusted``（总线可无订阅者）。

        返回的报告同时被 ``GET /planning/load/status`` 直接序列化。
        """

        space_id = self._require_space(ctx)
        user_id = self._require_user(ctx)
        current = ensure_utc(now or utcnow())
        today = current.date()
        config = self.load_config(ctx)
        base = self.base_daily_minutes(ctx)
        threshold = float(config["low_completion_threshold"])
        min_daily = int(config["min_daily_minutes"])

        days: list[dict[str, Any]] = []
        async with self._db.session() as session:
            for offset in range(1, int(config["window_days"]) + 1):
                day = today - timedelta(days=offset)
                done, total = await self._day_completion(
                    session, space_id=space_id, user_id=user_id, day=day
                )
                rate = (done / total) if total else None
                days.append(
                    {
                        "day": day,
                        "completed": done,
                        "total": total,
                        "rate": round(rate, 6) if rate is not None else None,
                        "has_data": total > 0,
                        "low": rate is not None and rate < threshold,
                        "meets": rate is not None and rate >= threshold,
                    }
                )

            low_streak = 0
            for item in days:
                if item["has_data"] and item["low"]:
                    low_streak += 1
                else:
                    break
            high_streak = 0
            for item in days:
                if item["has_data"] and item["meets"]:
                    high_streak += 1
                else:
                    break

            yesterday = today - timedelta(days=1)
            # 降载状态的唯一权威是不可变事件流：``capacity_ledger`` 行会被分配
            # 链路（``_upsert_ledger_totals``）按配置重写，而事件只追加。账本行的
            # ``payload`` 仍然写入 ``auto_reduced`` 等审计位，供当日快照阅读。
            steps, last_adjust_day, last_adjust = await self._load_state(
                session, space_id=space_id, user_id=user_id
            )
            minutes = self._minutes_for_steps(base, steps, config)
            is_reduced = steps > 0
            since_last = (
                (yesterday - last_adjust_day).days
                if last_adjust_day is not None
                else None
            )
            today_row = await self._ledger_row(session, user_id=user_id, day=today)
            ledger_minutes = (
                _as_int(today_row.daily_minutes, 0) if today_row is not None else 0
            )

            action = "none"
            reason = "no_action"
            target_steps = steps
            new_minutes = minutes

            if not config["enabled"]:
                reason = "disabled"
            elif low_streak >= int(config["low_streak_days"]):
                if (
                    last_adjust == "down"
                    and since_last is not None
                    and since_last < int(config["low_streak_days"])
                ):
                    reason = "reduction_already_applied"
                elif minutes <= min_daily and steps > 0:
                    reason = "at_floor"
                else:
                    candidate = self._minutes_for_steps(base, steps + 1, config)
                    if candidate < minutes:
                        action = "reduced"
                        reason = "low_completion"
                        target_steps = steps + 1
                        new_minutes = candidate
                    else:
                        reason = "at_floor"
            elif is_reduced and high_streak >= int(config["high_streak_days"]):
                if (
                    last_adjust == "up"
                    and since_last is not None
                    and since_last < int(config["high_streak_days"])
                ):
                    reason = "restore_already_applied"
                else:
                    candidate = self._minutes_for_steps(base, max(0, steps - 1), config)
                    if candidate > minutes:
                        action = "restored"
                        reason = "recovered"
                        target_steps = max(0, steps - 1)
                        new_minutes = candidate
                    else:
                        reason = "already_at_base"
            elif not is_reduced and high_streak >= int(config["high_streak_days"]):
                reason = "not_reduced"

            report: dict[str, Any] = {
                "space_id": space_id,
                "user_id": user_id,
                "day": today,
                "next_day": today + timedelta(days=1),
                "threshold": threshold,
                "window_days": int(config["window_days"]),
                "consecutive_low_days": low_streak,
                "consecutive_high_days": high_streak,
                "consecutive_days": low_streak,
                "is_reduced": is_reduced,
                "reduced": is_reduced,
                "reduce_steps": steps,
                "daily_minutes": minutes,
                "ledger_daily_minutes": ledger_minutes,
                "base_daily_minutes": base,
                "min_daily_minutes": min_daily,
                "auto_reduced": is_reduced,
                "action": action,
                "reason": reason,
                "days": days,
                "accountability_event_id": None,
            }
            adjusted_previous = minutes

            if persist and action in ("reduced", "restored"):
                row = await self._ledger_row(session, user_id=user_id, day=today)
                if row is None:
                    row = CapacityLedger(
                        id=uuid4(),
                        user_id=user_id,
                        day=today,
                        daily_minutes=new_minutes,
                        avg_minutes_by_type={},
                        last_batch={},
                    )
                    session.add(row)
                else:
                    row.daily_minutes = new_minutes
                ledger_payload = dict(row.payload or {})
                ledger_payload.update(
                    {
                        "auto_reduced": action == "reduced",
                        "reduce_steps": target_steps,
                        "load_reason": reason,
                        "load_streak": (
                            low_streak if action == "reduced" else high_streak
                        ),
                        "base_daily_minutes": base,
                        "previous_daily_minutes": minutes,
                        "daily_minutes": new_minutes,
                        "last_adjust_day": yesterday.isoformat(),
                        "last_adjust": "down" if action == "reduced" else "up",
                        "adjusted_at": current.isoformat(),
                    }
                )
                row.payload = _sanitize_json(ledger_payload)
                await session.flush()
                event = await self._record_accountability(
                    session,
                    space_id=space_id,
                    user_id=user_id,
                    kind="low_completion",
                    payload={
                        "day": today.isoformat(),
                        "action": action,
                        "reason": reason,
                        "threshold": threshold,
                        "streak": (
                            low_streak if action == "reduced" else high_streak
                        ),
                        "previous_daily_minutes": minutes,
                        "daily_minutes": new_minutes,
                        "reduce_steps": target_steps,
                        "base_daily_minutes": base,
                    },
                    now=current,
                )
                report.update(
                    {
                        "is_reduced": target_steps > 0,
                        "reduced": target_steps > 0,
                        "reduce_steps": target_steps,
                        "daily_minutes": new_minutes,
                        "auto_reduced": target_steps > 0,
                        "accountability_event_id": event.id,
                    }
                )

        if persist and action in ("reduced", "restored") and self._events is not None:
            try:
                await self._events.publish(
                    LOAD_ADJUSTED_TOPIC,
                    {
                        "space_id": str(space_id),
                        "user_id": str(user_id),
                        "day": today.isoformat(),
                        "direction": "down" if action == "reduced" else "up",
                        "action": action,
                        "reason": reason,
                        "previous_daily_minutes": adjusted_previous,
                        "daily_minutes": report["daily_minutes"],
                        "base_daily_minutes": report["base_daily_minutes"],
                        "reduce_steps": report["reduce_steps"],
                    },
                )
            except Exception:  # noqa: BLE001 - 事件总线故障不能阻断账本落库
                logger.exception("planning.load_adjusted 发布失败")
        return report

    async def load_status(
        self, ctx: RequestContext, *, now: datetime | None = None
    ) -> dict[str, Any]:
        """``GET /planning/load/status``：评估并返回降载状态（幂等）。"""

        return await self.evaluate_load(ctx, now=now, persist=True)