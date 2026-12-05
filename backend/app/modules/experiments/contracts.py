"""``experiments`` 模块对外契约（其他模块只允许 import 本文件）。

V1 只暴露**只读**能力：读某个用户在某个知识块上的实验臂。写路径（实验
生命周期、分臂落库）一律留在 HTTP 层，其他模块不得绕过 space 隔离。

约定：

* 分臂是 ``(experiment_id, user_id, block_key)`` 三元组的一次性凭证，读取
  永不改变它；
* 实验不可见（跨 space / 不存在）时返回 ``None``，不抛业务异常；
* ``RequestContext`` 是唯一身份来源，不接受调用方传入的 user/space。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class AssignmentView:
    """一条实验臂分配（只读投影）。"""

    experiment_id: UUID
    user_id: UUID
    block_key: str
    arm: str
    assigned_at: datetime


class ExperimentService(ABC):
    """跨模块只读访问实验分臂。"""

    @abstractmethod
    async def get_assignment_view(
        self,
        ctx: RequestContext,
        experiment_id: UUID,
        block_key: str,
    ) -> AssignmentView | None:
        """返回该用户在该块上的实验臂；实验不可见或未分配时返回 ``None``。"""


__all__ = ["AssignmentView", "ExperimentService"]