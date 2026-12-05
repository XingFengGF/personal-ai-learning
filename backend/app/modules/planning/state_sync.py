"""只读桥接 ``attempts.KnowledgeStateService`` 的排程字段（6.2.1）。

``user_knowledge_states`` 归 ``attempts`` 所有，planning 绝不 import 它的模型
（边界门禁 ``cross-module-internal-import``）。跨模块契约
``app.modules.attempts.contracts.KnowledgeStateService`` 的签名被任务书逐字
固定，没有 ``sched_step`` / ``next_review_at``；因此本模块对**可选扩展方法**
``list_scheduled_states`` 做鸭子类型探测：

* 真实装配（``SqlKnowledgeStateService``）提供该方法 → 读到权威排程字段；
* 契约替身 / 旧实现没有该方法 → 返回空表，调用方回落到本模块的任务账本。

探测失败（实现抛错）只记日志，绝不影响作答与排产主流程。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.kernel.contracts.context import RequestContext
from app.modules.planning.domain import ensure_utc

logger = logging.getLogger(__name__)

#: 可选扩展方法名（attempts/service.py 的 SqlKnowledgeStateService 提供）。
SCHEDULED_STATES_METHOD = "list_scheduled_states"


@dataclass(frozen=True, slots=True)
class ScheduledState:
    """一个 ``(user, kp)`` 的排程状态快照（只读）。"""

    knowledge_point_id: UUID
    sched_step: int = 0
    next_review_at: datetime | None = None
    mastery_prob: float = 0.0
    independent_sample_count: int = 0


def _as_uuid(value: Any) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return UUID(value.strip())
        except (TypeError, ValueError):
            return None
    return None


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return ensure_utc(value)
    if isinstance(value, str) and value.strip():
        try:
            return ensure_utc(datetime.fromisoformat(value.strip()))
        except ValueError:
            return None
    return None


def supports_scheduled_states(states: Any | None) -> bool:
    """Return whether the injected service exposes the read extension."""

    return callable(getattr(states, SCHEDULED_STATES_METHOD, None))


async def load_scheduled_states(
    states: Any | None,
    ctx: RequestContext,
    user_id: UUID,
    *,
    due_before: datetime | None = None,
) -> dict[UUID, ScheduledState]:
    """Read the authoritative ``sched_step`` / ``next_review_at`` per KP."""

    reader = getattr(states, SCHEDULED_STATES_METHOD, None) if states else None
    if not callable(reader):
        return {}
    try:
        rows = await reader(ctx, user_id, due_before=due_before)
    except Exception:  # noqa: BLE001 - 排程桥接失败必须可降级
        logger.warning("读取排程状态失败，回落任务账本", exc_info=True)
        return {}
    result: dict[UUID, ScheduledState] = {}
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        point_id = _as_uuid(row.get("knowledge_point_id"))
        if point_id is None:
            continue
        step = row.get("sched_step")
        result[point_id] = ScheduledState(
            knowledge_point_id=point_id,
            sched_step=max(0, int(step)) if isinstance(step, int) else 0,
            next_review_at=_as_datetime(row.get("next_review_at")),
            mastery_prob=float(row.get("mastery_prob") or 0.0),
            independent_sample_count=int(row.get("independent_sample_count") or 0),
        )
    return result


__all__ = [
    "SCHEDULED_STATES_METHOD",
    "ScheduledState",
    "load_scheduled_states",
    "supports_scheduled_states",
]