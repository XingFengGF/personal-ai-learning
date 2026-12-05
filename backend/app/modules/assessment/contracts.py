"""``assessment`` 模块对外契约（其他模块只允许 import 本文件）。

本模块只暴露一个服务 :class:`AssessmentService`：创建 / 列表 / 读取 / 开始 /
作答 / 提交 / 报告。DTO 全部是 ``frozen dataclass``，便于跨模块只读消费与
单测断言；API 层通过 ``ModuleContext.get_service(AssessmentService)`` 取实现。

设计约束（与任务书一致）：

* 写证据只经 kernel ``EvidenceEventStore``，本契约不暴露 ``attempt_events``；
* ``capability_id`` 与 ``knowledge_point_id`` 在 V1 是同一个 UUID（知识点即能力
  维度），保留两个名字只是为了与报告文案、``capability_results`` 对齐；
* 所有 DTO 不含「正确答案」，避免客户端在提交前泄题。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.kernel.contracts.context import RequestContext


@dataclass(frozen=True, slots=True)
class AssessmentItemView:
    """测评内一道题的投影（不含标准答案与解析）。"""

    item_id: UUID
    question_id: UUID
    order: int
    score: float
    is_correct: bool | None
    answer: Any | None
    duration_ms: int | None
    stem: str | None = None
    question_type: str | None = None

    @property
    def answered(self) -> bool:
        return self.answer is not None


@dataclass(frozen=True, slots=True)
class AssessmentView:
    """测评/套卷会话投影。"""

    assessment_id: UUID
    space_id: UUID
    user_id: UUID
    kind: str
    title: str
    stage_tag: str
    subject: str
    status: str
    config: dict[str, Any]
    score: float | None
    started_at: datetime | None
    submitted_at: datetime | None
    graded_at: datetime | None
    created_at: datetime
    updated_at: datetime
    items: tuple[AssessmentItemView, ...] = ()

    @property
    def question_count(self) -> int:
        raw = self.config.get("question_ids")
        return len(raw) if isinstance(raw, list) else len(self.items)

    @property
    def answered_count(self) -> int:
        return sum(1 for item in self.items if item.answered)

    @property
    def deadline_at(self) -> datetime | None:
        raw = self.config.get("deadline_at")
        if not isinstance(raw, str) or not raw.strip():
            return None
        try:
            value = datetime.fromisoformat(raw.strip())
        except ValueError:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value

    def is_expired(self, now: datetime) -> bool:
        deadline = self.deadline_at
        return deadline is not None and now > deadline


@dataclass(frozen=True, slots=True)
class KnowledgeChangeView:
    """单个知识点（能力维度）在本次测评中的掌握快照与相对变化。"""

    knowledge_point_id: UUID
    capability_id: UUID
    before_score: float | None
    after_score: float
    delta: float | None
    correct: int
    total: int
    accuracy: float


@dataclass(frozen=True, slots=True)
class CapabilityRadarView:
    """能力维度雷达图的一个点。"""

    capability_id: UUID
    score: float
    level: str
    uncertainty: float
    correct: int
    total: int


@dataclass(frozen=True, slots=True)
class AssessmentReportView:
    """测评报告（``provisional=True``：V1 小样本、规则判分，不做统计校准）。"""

    assessment_id: UUID
    kind: str
    status: str
    provisional: bool
    total_score: float
    max_score: float
    accuracy: float | None
    graded_count: int
    pending_review_count: int
    unanswered_count: int
    expired: bool
    generated_at: datetime
    knowledge_changes: tuple[KnowledgeChangeView, ...] = ()
    capability_radar: tuple[CapabilityRadarView, ...] = ()
    weak_points: tuple[CapabilityRadarView, ...] = ()


@dataclass(frozen=True, slots=True)
class CreateAssessmentCommand:
    """创建测评的输入（只接受选择条件，不接受 user/space/分值覆盖）。"""

    kind: str
    title: str | None = None
    subject: str | None = None
    knowledge_point_ids: tuple[UUID, ...] = ()
    time_limit_minutes: int | None = None


class AssessmentService(ABC):
    """能力测评 + 模拟套卷 + 报告的用例契约。"""

    @abstractmethod
    async def create(
        self,
        ctx: RequestContext,
        command: CreateAssessmentCommand,
    ) -> AssessmentView:
        """按学段/学科/知识点确定性选题（A/B 级优先）并落草稿。"""

    @abstractmethod
    async def list_assessments(
        self,
        ctx: RequestContext,
        *,
        kind: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AssessmentView], int]:
        """本人 + 本 space 的测评列表（不含其他用户、不含其他 space）。"""

    @abstractmethod
    async def get(self, ctx: RequestContext, assessment_id: UUID) -> AssessmentView:
        """单个测评详情（含题目预览与作答状态）。"""

    @abstractmethod
    async def start(
        self, ctx: RequestContext, assessment_id: UUID
    ) -> AssessmentView:
        """draft → active；``time_limit_minutes`` 生效时记录截止时间。"""

    @abstractmethod
    async def answer(
        self,
        ctx: RequestContext,
        assessment_id: UUID,
        *,
        question_id: UUID,
        answer: Any,
        duration_ms: int | None = None,
    ) -> AssessmentView:
        """记录一题作答（不在作答阶段判分，避免泄题）。"""

    @abstractmethod
    async def submit(
        self,
        ctx: RequestContext,
        assessment_id: UUID,
        *,
        force: bool = False,
    ) -> AssessmentView:
        """交卷：自动判分、写证据、生成报告、写 ``capability_results``。"""

    @abstractmethod
    async def report(
        self, ctx: RequestContext, assessment_id: UUID
    ) -> AssessmentReportView:
        """读取已生成的报告（未提交时 409）。"""


__all__ = [
    "AssessmentItemView",
    "AssessmentReportView",
    "AssessmentService",
    "AssessmentView",
    "CapabilityRadarView",
    "CreateAssessmentCommand",
    "KnowledgeChangeView",
]