"""Module descriptor for ``planning``; auto-discovered as a module spec.

Besides registering the kernel contracts it owns, ``startup`` subscribes
``attempt.recorded`` so that作答会触发完整的复习闭环（项目书 6.2.1 / §7.4）:

* 受影响的每个考点先用 ``SchedulerKernel.fixed_interval_due`` 算出
  ``next_review_at``，并发布 ``review.scheduled``（attempts 订阅后回写
  ``sched_step`` / ``next_review_at``）；
* ``next_review_at <= now + 1 天`` 时创建一条 ``review`` 任务（幂等）；
* E3 仍然额外入队 24h 变式/延迟复测（既有行为不变）；复测任务带原题
  ``question_id``，并在没有可用变式时标 ``retest_degraded=True``（证据降权）。

attempts can only publish (it must not depend on planning: identity → questions
→ attempts → planning), so the consumer lives here.
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.scheduler import ReviewScheduler, SchedulerKernel
from app.kernel.contracts.selector import QuestionSelector
from app.kernel.events import EventBus
from app.modules.planning import container
from app.modules.planning import events as planning_events
from app.modules.planning import models as _models  # noqa: F401 - register tables
from app.modules.planning.api import router as api_router
from app.modules.planning.auto_schedule import AttemptScheduler
from app.modules.planning.contracts import LearningTaskService

logger = logging.getLogger(__name__)

# Declared dependencies (DOMAIN_MAP §9.1 DAG: identity → knowledge → questions
# → attempts → planning). While a sibling module is still being scaffolded in
# parallel, a missing directory is skipped so this module stays bootable; once
# all four exist the tuple is exactly the declared list.


def _declared_depends() -> tuple[str, ...]:
    declared = ("identity", "questions", "knowledge", "attempts")
    available: list[str] = []
    for name in declared:
        try:
            present = importlib.util.find_spec(f"app.modules.{name}") is not None
        except (ImportError, ValueError):
            present = False
        if present:
            available.append(name)
    return tuple(available)


def _parse_uuid(value: Any) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return UUID(value.strip())
    except (TypeError, ValueError):
        return None


def _knowledge_point_ids(payload: Mapping[str, Any]) -> tuple[UUID, ...]:
    """按「单值 → 列表 → 状态增量」的顺序取受影响考点，去重保序。"""

    raw_values: list[Any] = []
    single = payload.get("knowledge_point_id")
    if single is not None:
        raw_values.append(single)
    many = payload.get("knowledge_point_ids")
    if isinstance(many, (list, tuple, set)):
        raw_values.extend(many)
    if not raw_values:
        changes = payload.get("knowledge_state_changes")
        if isinstance(changes, list):
            raw_values.extend(
                item.get("knowledge_point_id")
                for item in changes
                if isinstance(item, Mapping)
            )
    result: list[UUID] = []
    for value in raw_values:
        parsed = _parse_uuid(value)
        if parsed is not None and parsed not in result:
            result.append(parsed)
    return tuple(result)


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


class AttemptRecordedHandler:
    """作答 → 自动排程（6.2.1）＋ E3 幂等入队延迟/变式复测。

    attempts 的 payload 用 ``requires_variant_retest`` 标记 E3；handler 只在
    该标记为真时建复测任务（同 user + kp 的开放任务只留一条）。无论证据类型，
    受影响考点都会重算 ``next_review_at`` 并广播 ``review.scheduled``。
    任何异常只记日志，作答主流程不受影响。
    """

    def __init__(
        self,
        *,
        service: LearningTaskService,
        scheduler: AttemptScheduler | None = None,
    ) -> None:
        self._service = service
        self._scheduler = scheduler

    async def __call__(self, payload: Mapping[str, Any] | None) -> None:
        try:
            if not isinstance(payload, Mapping):
                return
            user_id = _parse_uuid(payload.get("user_id"))
            space_id = _parse_uuid(payload.get("space_id"))
            knowledge_point_ids = _knowledge_point_ids(payload)
            if user_id is None or space_id is None or not knowledge_point_ids:
                logger.warning(
                    "attempt.recorded 缺少 user_id/space_id/knowledge_point_id，"
                    "跳过自动排程：attempt=%r",
                    payload.get("attempt_id"),
                )
                return
            trace = str(payload.get("attempt_id") or "")
            ctx = RequestContext(
                user_id=user_id,
                space_id=space_id,
                role="system",
                request_id=f"event:attempt.recorded:{trace}",
                trace_id=f"event:attempt.recorded:{trace}",
            )
            is_retest_write = bool(payload.get("requires_variant_retest"))
            if is_retest_write:
                await self._create_retests(ctx, payload, user_id, knowledge_point_ids)
            if self._scheduler is not None:
                await self._schedule_reviews(
                    ctx,
                    payload,
                    user_id,
                    knowledge_point_ids,
                    retest_write=is_retest_write,
                )
        except Exception:  # noqa: BLE001 - 订阅者失败不能污染作答主流程
            logger.exception("attempt.recorded 订阅者执行失败")

    async def _create_retests(
        self,
        ctx: RequestContext,
        payload: Mapping[str, Any],
        user_id: UUID,
        knowledge_point_ids: tuple[UUID, ...],
    ) -> None:
        # attempts 的 ``attempt.recorded`` payload 带 ``question_id``（本次作答的
        # 原题）。E3 复测任务必须带题，因此把它透传给 ``create_retest_task``；
        # 变式选择由调用方经 ``POST /questions/{id}/variant-for-retest`` 完成，
        # 这里不带 ``variant_type`` → 任务 payload 标 ``retest_degraded=True``。
        question_id = _parse_uuid(payload.get("question_id"))
        for knowledge_point_id in knowledge_point_ids:
            try:
                await self._service.create_retest_task(
                    ctx,
                    user_id=user_id,
                    knowledge_point_id=knowledge_point_id,
                    question_id=question_id,
                    reason=planning_events.E3_RETEST_REASON,
                )
            except Exception:  # noqa: BLE001 - 单个考点失败不阻断其余
                logger.exception(
                    "E3 复测入队失败：user=%s kp=%s",
                    user_id,
                    knowledge_point_id,
                )

    async def _schedule_reviews(
        self,
        ctx: RequestContext,
        payload: Mapping[str, Any],
        user_id: UUID,
        knowledge_point_ids: tuple[UUID, ...],
        *,
        retest_write: bool,
    ) -> None:
        scheduler = self._scheduler
        if scheduler is None:
            return
        evidence_type = str(payload.get("evidence_type") or "")
        is_correct = bool(payload.get("is_correct"))
        duration_ms = _int_or_none(payload.get("duration_ms"))
        for knowledge_point_id in knowledge_point_ids:
            try:
                await scheduler.schedule_point(
                    ctx,
                    user_id=user_id,
                    knowledge_point_id=knowledge_point_id,
                    evidence_type=evidence_type,
                    is_correct=is_correct,
                    duration_ms=duration_ms,
                    # E3：24h 复测任务已覆盖该 due，不再建重复的 review 任务。
                    create_task=not retest_write,
                )
            except Exception:  # noqa: BLE001 - 单个考点失败不阻断其余
                logger.exception(
                    "自动排程失败：user=%s kp=%s evidence=%s",
                    user_id,
                    knowledge_point_id,
                    evidence_type,
                )


class PlanningModule:
    name = "planning"
    version = "0.1.0"
    depends_on: tuple[str, ...] = _declared_depends()
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        # startup 幂等：注册表只启动一次，但测试/嵌入式装配可能重复调用。
        self._wired_events: EventBus | None = None
        self._unsubscribe: list[Callable[[], None]] = []

    async def startup(self, ctx: ModuleContext) -> None:
        """Register the kernel contracts this module owns, then subscribe."""

        bundle = container.build_bundle(ctx)
        ctx.register_service(SchedulerKernel, bundle.scheduler)
        ctx.register_service(ReviewScheduler, bundle.review)
        ctx.register_service(QuestionSelector, bundle.selector)
        ctx.register_service(LearningTaskService, bundle.service)
        self._wire_events(
            ctx,
            bundle.service,
            review=bundle.review,
            kernel=bundle.scheduler,
            knowledge_states=bundle.knowledge_states,
        )

    def _wire_events(
        self,
        ctx: ModuleContext,
        service: LearningTaskService,
        *,
        review: Any | None = None,
        kernel: Any | None = None,
        knowledge_states: Any | None = None,
    ) -> None:
        """订阅 ``attempt.recorded``；同一总线重复 startup 不重复订阅。

        ``review`` / ``kernel`` / ``knowledge_states`` 都是可选协作者：缺省时
        退化为「仅 E3 建复测」的旧行为，模块仍可启动。
        """

        if self._wired_events is ctx.events:
            return
        self._wired_events = ctx.events
        scheduler = None
        if review is not None:
            scheduler = AttemptScheduler(
                service=service,
                review=review,
                kernel=kernel,
                knowledge_states=knowledge_states,
            )
        handler = AttemptRecordedHandler(service=service, scheduler=scheduler)
        self._unsubscribe = [
            ctx.events.subscribe(planning_events.ATTEMPT_RECORDED, handler)
        ]
        logger.info(
            "planning 已订阅事件：%s", planning_events.ATTEMPT_RECORDED
        )

    async def shutdown(self) -> None:
        """Release the event subscriptions; services are stateless."""

        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe.clear()
        self._wired_events = None


module = PlanningModule()