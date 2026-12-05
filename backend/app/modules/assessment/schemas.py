"""Pydantic 请求/响应模型（``/api/v1/assessment``）。

请求体只接受「选择条件 + 作答事实」：``user_id`` / ``space_id`` 来自
``RequestContext``，``score`` / ``report`` / 证据权重全部由服务端权威计算。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.assessment.contracts import (
    AssessmentItemView,
    AssessmentReportView,
    AssessmentView,
    CapabilityRadarView,
    CreateAssessmentCommand,
    KnowledgeChangeView,
)

AssessmentKind = Literal["capability", "mock_exam"]


class AssessmentCreateIn(BaseModel):
    """创建测评：capability 选 10 题；mock_exam 选 20 题 + 时限。"""

    model_config = ConfigDict(extra="forbid")

    kind: AssessmentKind
    title: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=64)
    knowledge_point_ids: list[UUID] = Field(
        default_factory=list,
        description="能力维度/知识点过滤；capability 建议至少给一个",
    )
    time_limit_minutes: int | None = Field(
        default=None,
        ge=1,
        le=600,
        description="mock_exam 省略时默认 90 分钟；capability 默认不限时",
    )

    def to_command(self) -> CreateAssessmentCommand:
        return CreateAssessmentCommand(
            kind=self.kind,
            title=self.title,
            subject=self.subject,
            knowledge_point_ids=tuple(dict.fromkeys(self.knowledge_point_ids)),
            time_limit_minutes=self.time_limit_minutes,
        )


class AssessmentAnswerIn(BaseModel):
    """一题作答；``answer`` 允许字符串/数字/数组/对象，由服务端归一化判分。"""

    model_config = ConfigDict(extra="forbid")

    question_id: UUID
    answer: Any
    duration_ms: int | None = Field(default=None, ge=0)


class AssessmentItemOut(BaseModel):
    """测评内一道题（不含标准答案，提交前不泄题）。"""

    item_id: UUID
    question_id: UUID
    order: int
    score: float
    is_correct: bool | None = None
    answer: Any | None = None
    duration_ms: int | None = None
    answered: bool = False
    stem: str | None = None
    question_type: str | None = None


class AssessmentOut(BaseModel):
    """测评列表项（不展开 items/report）。"""

    assessment_id: UUID
    space_id: UUID
    user_id: UUID
    kind: str
    title: str
    stage_tag: str
    subject: str
    status: str
    config: dict[str, Any] = Field(default_factory=dict)
    score: float | None = None
    question_count: int = 0
    answered_count: int = 0
    deadline_at: datetime | None = None
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    graded_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AssessmentDetailOut(AssessmentOut):
    """测评详情（含题目判分状态，已交卷时附带报告）。"""

    items: list[AssessmentItemOut] = Field(default_factory=list)
    report: AssessmentReportOut | None = None


class AssessmentListOut(BaseModel):
    items: list[AssessmentOut]
    total: int
    limit: int
    offset: int


class KnowledgeChangeOut(BaseModel):
    """知识点掌握变化（``before`` 来自该账号上一次 ``capability_results``）。"""

    knowledge_point_id: UUID
    capability_id: UUID
    before_score: float | None = None
    after_score: float
    delta: float | None = None
    correct: int
    total: int
    accuracy: float


class CapabilityRadarOut(BaseModel):
    """能力维度雷达图的一个点（V1：知识点即能力维度）。"""

    capability_id: UUID
    score: float
    level: str
    uncertainty: float
    correct: int
    total: int


class AssessmentReportOut(BaseModel):
    """报告（``provisional=True``：小样本、规则判分，不做统计校准）。"""

    assessment_id: UUID
    kind: str
    status: str
    provisional: bool = True
    total_score: float
    max_score: float
    accuracy: float | None = None
    graded_count: int = 0
    pending_review_count: int = 0
    unanswered_count: int = 0
    expired: bool = False
    generated_at: datetime
    knowledge_changes: list[KnowledgeChangeOut] = Field(default_factory=list)
    capability_radar: list[CapabilityRadarOut] = Field(default_factory=list)
    weak_points: list[CapabilityRadarOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# DTO → pydantic 投影
# ---------------------------------------------------------------------------
def _item_out(item: AssessmentItemView) -> AssessmentItemOut:
    return AssessmentItemOut(
        item_id=item.item_id,
        question_id=item.question_id,
        order=item.order,
        score=item.score,
        is_correct=item.is_correct,
        answer=item.answer,
        duration_ms=item.duration_ms,
        answered=item.answered,
        stem=item.stem,
        question_type=item.question_type,
    )


def assessment_out(view: AssessmentView) -> AssessmentOut:
    return AssessmentOut(
        assessment_id=view.assessment_id,
        space_id=view.space_id,
        user_id=view.user_id,
        kind=view.kind,
        title=view.title,
        stage_tag=view.stage_tag,
        subject=view.subject,
        status=view.status,
        config=view.config,
        score=view.score,
        question_count=view.question_count,
        answered_count=view.answered_count,
        deadline_at=view.deadline_at,
        started_at=view.started_at,
        submitted_at=view.submitted_at,
        graded_at=view.graded_at,
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


def assessment_detail_out(
    view: AssessmentView,
    report: AssessmentReportView | None = None,
) -> AssessmentDetailOut:
    base = assessment_out(view)
    return AssessmentDetailOut(
        **base.model_dump(),
        items=[_item_out(item) for item in view.items],
        report=report_out(report) if report is not None else None,
    )


def _radar_out(point: CapabilityRadarView) -> CapabilityRadarOut:
    return CapabilityRadarOut(
        capability_id=point.capability_id,
        score=point.score,
        level=point.level,
        uncertainty=point.uncertainty,
        correct=point.correct,
        total=point.total,
    )


def _change_out(row: KnowledgeChangeView) -> KnowledgeChangeOut:
    return KnowledgeChangeOut(
        knowledge_point_id=row.knowledge_point_id,
        capability_id=row.capability_id,
        before_score=row.before_score,
        after_score=row.after_score,
        delta=row.delta,
        correct=row.correct,
        total=row.total,
        accuracy=row.accuracy,
    )


def report_out(view: AssessmentReportView) -> AssessmentReportOut:
    return AssessmentReportOut(
        assessment_id=view.assessment_id,
        kind=view.kind,
        status=view.status,
        provisional=view.provisional,
        total_score=view.total_score,
        max_score=view.max_score,
        accuracy=view.accuracy,
        graded_count=view.graded_count,
        pending_review_count=view.pending_review_count,
        unanswered_count=view.unanswered_count,
        expired=view.expired,
        generated_at=view.generated_at,
        knowledge_changes=[_change_out(row) for row in view.knowledge_changes],
        capability_radar=[_radar_out(point) for point in view.capability_radar],
        weak_points=[_radar_out(point) for point in view.weak_points],
    )


__all__ = [
    "AssessmentAnswerIn",
    "AssessmentCreateIn",
    "AssessmentDetailOut",
    "AssessmentItemOut",
    "AssessmentKind",
    "AssessmentListOut",
    "AssessmentOut",
    "AssessmentReportOut",
    "CapabilityRadarOut",
    "KnowledgeChangeOut",
    "assessment_detail_out",
    "assessment_out",
    "report_out",
]