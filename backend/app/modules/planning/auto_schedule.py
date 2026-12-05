"""``attempt.recorded`` → 固定间隔自动排程（项目书 6.2.1 闭环）。

修复的断链：此前只有 E3 会入队复测，作答**从不**触发下一次复习。这里把
evidence type → 6.2.1 状态机事件做完映射，然后：

1. 用 ``user_knowledge_states`` 的当前 ``sched_step`` / ``next_review_at``
   （经 :mod:`app.modules.planning.state_sync` 的只读桥接）判定事件；
2. 调 ``SchedulerKernel.fixed_interval_due`` 算 ``next_review_at``；
3. 发布 ``review.scheduled``（attempts 的订阅者回写状态行）；
4. ``next_review_at <= now + 1 天`` 时创建一条 ``review`` 任务（幂等）。

E3 例外：24h 强制复测任务已经由 ``create_retest_task`` 生成，它本身就是那次
「排期」，因此不再额外建 review 任务，避免同一考点同一天两条任务。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.scheduler import ReviewSchedule
from app.kernel.errors import ValidationFailed
from app.modules.planning.domain import ensure_utc, utcnow
from app.modules.planning.intervals import STEP_EVENTS
from app.modules.planning.state_sync import ScheduledState, load_scheduled_states

logger = logging.getLogger(__name__)

#: ``next_review_at`` 落在该窗口内才立刻建 review 任务（其余靠 from-state 补齐）。
REVIEW_TASK_HORIZON = timedelta(days=1)


def review_event_for_attempt(
    *,
    evidence_type: str,
    is_correct: bool,
    due_at: datetime | None,
    now: datetime,
    step: int,
    effective_interval_days: int,
    duration_ms: int | None,
    expected_sec: float,
) -> str:
    """Map one attempt onto a 6.2.1 step-transition event (pure function).

    * 答错（任何证据类型）→ ``fail``；
    * E3（引导后）→ ``first_contact``（s 归零，24h 内复测）；
    * E5 变式通过 → ``E5``（s+2）；E2 提示后通过 → ``E2``（s 不变）；
    * E1/E4 无提示通过：从未排过期 → ``first_contact``；逾期超过当前间隔 →
      ``overdue_pass``（不升级）；耗时 > 2 × 预计 → ``pass_slow``；否则 ``pass``。
    """

    kind = (evidence_type or "").strip().upper()
    if not is_correct:
        return "fail"
    if kind == "E3":
        return "first_contact"
    if kind == "E5":
        return "E5"
    if kind == "E2":
        return "E2"
    if due_at is None:
        return "first_contact"
    current = ensure_utc(now)
    due = ensure_utc(due_at)
    if current > due + timedelta(days=max(0, int(effective_interval_days))):
        return "overdue_pass"
    if duration_ms is not None and expected_sec > 0:
        if float(duration_ms) > 2.0 * float(expected_sec) * 1000.0:
            return "pass_slow"
    return "pass"


class AttemptScheduler:
    """Shared implementation consumed by ``planning.module.AttemptRecordedHandler``."""

    def __init__(
        self,
        *,
        service: Any,
        review: Any,
        kernel: Any,
        knowledge_states: Any | None = None,
        now: Any | None = None,
    ) -> None:
        self._service = service
        self._review = review
        self._kernel = kernel
        self._knowledge_states = knowledge_states
        self._clock = now

    def _current(self, now: datetime | None) -> datetime:
        current = now or (self._clock() if callable(self._clock) else utcnow())
        return ensure_utc(current)

    async def schedule_point(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        evidence_type: str,
        is_correct: bool,
        duration_ms: int | None,
        now: datetime | None = None,
        state: ScheduledState | None = None,
        next_review_at: datetime | None = None,
        create_task: bool = True,
    ) -> ReviewSchedule:
        """Schedule one knowledge point from one attempt (idempotent task)."""

        current = self._current(now)
        review = self._review
        if review is None:
            raise ValidationFailed("scheduler_unavailable", "复习调度器未就绪")
        kernel = self._kernel or getattr(review, "_kernel", None)
        if state is not None:
            resolved: ScheduledState | None = state
        else:
            states = await load_scheduled_states(
                self._knowledge_states, ctx, user_id
            )
            resolved = states.get(knowledge_point_id)
        step = resolved.sched_step if resolved is not None else 0
        due = resolved.next_review_at if resolved is not None else None
        event = review_event_for_attempt(
            evidence_type=evidence_type,
            is_correct=bool(is_correct),
            due_at=due,
            now=current,
            step=step,
            effective_interval_days=(
                kernel.effective_interval_days(ctx, step) if kernel is not None else 0
            ),
            duration_ms=duration_ms,
            expected_sec=(
                kernel.expected_item_seconds(ctx, "review")
                if kernel is not None
                else 180.0
            ),
        )
        if event not in STEP_EVENTS:  # pragma: no cover - defensive
            event = "pass"
        schedule: ReviewSchedule = await review.schedule(
            ctx,
            user_id=user_id,
            knowledge_point_id=knowledge_point_id,
            now=current,
            step=step,
            reason=f"attempt:{event}",
            event=event,
        )
        resolved_due = next_review_at or schedule.next_review_at
        if create_task and resolved_due <= current + REVIEW_TASK_HORIZON:
            await self._service.create_review_task(
                ctx,
                user_id=user_id,
                knowledge_point_id=knowledge_point_id,
                due_at=resolved_due,
                step=schedule.step,
                reason=event,
            )
        return schedule


__all__ = ["AttemptScheduler", "REVIEW_TASK_HORIZON", "review_event_for_attempt"]