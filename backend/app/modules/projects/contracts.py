"""``projects`` 模块对外契约（其他模块只允许 import 本文件）。

V1 阶段本模块只对外暴露**只读概览**：V2 的成长报告/端到端项目实践会消费项目
与里程碑进度，但不应看到本模块的 ORM 细节。写入口一律留在 HTTP 层，避免其他
模块绕过 space 隔离。

约定：

* ``get_summary`` 在项目不存在或调用者无权限时返回 ``None``（由调用方决定
  404 或空态），不抛业务异常；
* ``space_id`` 过滤由实现内部完成，调用方只传 ``RequestContext``。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class MilestoneView:
    """里程碑只读投影。"""

    milestone_id: UUID
    title: str
    status: str
    target_date: datetime | None
    order: int


@dataclass(frozen=True, slots=True)
class ProjectSummaryView:
    """项目概览只读投影（账号/空间权限已在实现内校验）。"""

    project_id: UUID
    space_id: UUID
    user_id: UUID
    title: str
    status: str
    project_type: str
    github_url: str | None
    milestones_total: int
    milestones_completed: int
    progress: float
    evidence_counts: dict[str, int]
    started_at: datetime | None
    completed_at: datetime | None
    last_milestone_completed_at: datetime | None
    next_milestone: MilestoneView | None
    created_at: datetime
    updated_at: datetime


class ProjectsService(ABC):
    """跨模块只读访问项目进度。"""

    @abstractmethod
    async def get_summary(
        self,
        ctx: RequestContext,
        project_id: UUID,
    ) -> ProjectSummaryView | None:
        """返回项目概览；不可见时返回 ``None``。"""


__all__ = ["MilestoneView", "ProjectSummaryView", "ProjectsService"]