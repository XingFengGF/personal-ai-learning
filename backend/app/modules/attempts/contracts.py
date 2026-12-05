"""``attempts`` 模块对外契约（其他模块只允许 import 本文件）。

本模块独占两张账号级状态表 ``user_knowledge_states`` /
``user_capability_states``，并独占 ``attempt_events`` 的唯一写入口
（``EvidenceEventStore`` 实现在 ``service.py``，通过 kernel 契约注册）。

``KnowledgeStateService`` 的签名由任务书逐字固定：``planning`` / ``tutor``
会直接 ``from app.modules.attempts.contracts import ...`` 后向内核要服务，
**不得修改**。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class KnowledgeStateView:
    """一个 ``(user, knowledge_point)`` 的只读认知状态快照。

    ``mastery_prob`` / ``uncertainty`` 是**读时**由 Beta 后验懒衰减派生，
    不落库；``mastery_level`` 是最近一次写入时由 ``mastery_mapping`` 产出的
    展示状态（只由该函数写）。
    """

    user_id: UUID
    knowledge_point_id: UUID
    mastery_prob: float
    uncertainty: float
    independent_sample_count: int
    mastery_level: str
    as_of: datetime
    provisional: bool


class KnowledgeStateService(ABC):
    """跨模块只读访问账号级认知状态（画像、选题、导师共用同一后验）。"""

    @abstractmethod
    async def get_state(
        self,
        ctx: RequestContext,
        user_id: UUID,
        knowledge_point_id: UUID,
    ) -> KnowledgeStateView | None:
        """返回状态；从未产生过证据时返回 ``None``（由调用方决定 404 或空态）。"""

    @abstractmethod
    async def list_states(
        self,
        ctx: RequestContext,
        user_id: UUID,
        *,
        knowledge_point_ids: tuple[UUID, ...] = (),
    ) -> list[KnowledgeStateView]:
        """返回该用户的全部（或指定知识点集合内的）状态。"""


__all__ = ["KnowledgeStateService", "KnowledgeStateView"]