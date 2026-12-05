"""Public contract of the ``planning`` module.

Other modules (notably ``tutor``) may import only this file and resolve the
implementation via ``ctx.get_service(LearningTaskService)``. They must never
import ``models`` / ``service`` / ``api`` / ``schemas``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class TaskInfo:
    """Cross-module view of one planning task."""

    task_id: UUID
    user_id: UUID
    title: str
    task_type: str
    due_at: datetime | None
    status: str
    payload: dict


class LearningTaskService(ABC):
    """Task creation facade used by ``tutor`` and other consumers.

    ``identity`` always comes from ``ctx``/explicit member ids supplied by the
    caller; the HTTP layer never accepts a user id from the request body.
    """

    @abstractmethod
    async def create_task(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        title: str,
        task_type: str,
        due_at: datetime | None = None,
        payload: dict | None = None,
    ) -> TaskInfo:
        """Create one task; idempotency is the caller's responsibility."""

    @abstractmethod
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
        """Create the E3-forced retest task; same (user, KP, due) is idempotent.

        复测题（E3 验收：复测任务必须带题）：

        * ``question_id`` —— 本次复测要作答的题目（缺省 = 历史调用，不带题）；
        * ``variant_type`` —— 非空表示调用方已经通过
          ``POST /questions/{id}/variant-for-retest`` 选到一条合规变式，
          任务 payload 会写 ``retest_degraded=False``；
        * 只有原题、没有变式时 payload 写 ``retest_degraded=True``，供证据写入
          时降权（attempts 记为 ``weight_source=degraded``，E4 0.90→0.80）。

        两个参数都可省略，因此对既有调用方（tutor / platform tools）向后兼容。
        """