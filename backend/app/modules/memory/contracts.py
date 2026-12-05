"""``memory`` 模块对外契约（其他模块只允许 import 本文件）。

V1 只预留**只读**能力：V2 的导师/规划在生成解释与计划时，可以读取当前账号
已被证据支撑的长期记忆，但绝不允许绕过 HTTP 写入口（写路径必须过
``attempt_events`` 证据校验）。

约定：

* 记忆是账号级资源，``RequestContext.user_id`` 是唯一过滤键；``space_id``
  只作来源记录，不参与权限判断；
* 只返回 ``status="active"`` 的事实（归档断言不再参与推理）。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class MemoryFactView:
    """一条被证据支撑的记忆断言（只读投影）。"""

    fact_id: UUID
    user_id: UUID
    space_id: UUID | None
    fact_type: str
    content: str
    confidence: float
    source_event_ids: tuple[UUID, ...]
    created_at: datetime


class MemoryService(ABC):
    """跨模块只读访问当前账号的长期记忆。"""

    @abstractmethod
    async def list_facts(
        self,
        ctx: RequestContext,
        *,
        fact_type: str | None = None,
        status: str = "active",
    ) -> list[MemoryFactView]:
        """返回该账号的记忆断言（默认只看 active，按创建时间倒序）。"""


__all__ = ["MemoryFactView", "MemoryService"]