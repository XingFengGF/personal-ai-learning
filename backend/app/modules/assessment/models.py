"""``assessment`` 模块持久化模型（P1-5 能力测评 / P2-4 模拟套卷）。

三张表：

* ``assessments`` —— **space + user** 级的测评/套卷会话。``config``（JSONB）保存
  题目 id 列表、题目版本快照、时限与分值口径；``report``（JSONB）保存提交时
  生成的报告快照，读接口不重算。
* ``assessment_items`` —— 测评与题目的有序关联（唯一键 ``(assessment_id, order)``）。
  ``score`` 是**该题分值**，``is_correct`` 是判分结果（``None`` = 主观题待复核 /
  未作答）。
* ``capability_results`` —— **账号级**能力维度结果（无 ``space_id``）：每次提交为
  每个能力维度追加一行，供报告计算「掌握变化」与前端雷达图历史。

能力维度的 V1 口径：一道题可能挂多个知识点，本模块把「知识点」直接当作能力
维度（``capability_id = knowledge_point_id``），因为 V1 只有
``question_capability_links`` 的人工关联、没有独立的能力测评量表。该口径写在
模块 docstring 与报告字段说明里，不跨模块 import 任何内部实现。

跨模块外键刻意不落 DDL（与 attempts 一致）：``user_id`` 属于 identity、``question_id``
属于 questions，AK 建表/测试顺序耦合。成员关系与题目作用域在应用层用
``IdentityService.ensure_member`` + ``QuestionBankService`` 校验。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin, TimestampMixin
from app.kernel.db.types import JSONB

#: ``assessments.kind`` 允许值。
ASSESSMENT_KINDS: tuple[str, ...] = ("capability", "mock_exam")
#: ``assessments.status`` 允许值；``submitted`` 表示仍有主观题待人工复核。
ASSESSMENT_STATUSES: tuple[str, ...] = ("draft", "active", "submitted", "graded")
#: ``capability_results.level`` 允许值（V1 与知识点掌握展示同名的四档）。
CAPABILITY_LEVELS: tuple[str, ...] = (
    "unmastered",
    "preliminary",
    "basic",
    "proficient",
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _utcnow() -> datetime:
    """Python 侧时间戳（微秒精度）：``capability_results`` 的「最近一次」排序用。"""

    return datetime.now(UTC)


class Assessment(Base, TimestampMixin, SchemaVersionMixin):
    """一次测评/模拟套卷会话（space + user 级）。"""

    __tablename__ = "assessments"
    __table_args__ = (
        Index(
            "ix_assessments_space_user_created",
            "space_id",
            "user_id",
            "created_at",
        ),
        Index("ix_assessments_user_kind_status", "user_id", "kind", "status"),
        CheckConstraint(_in_list("kind", ASSESSMENT_KINDS), name="kind"),
        CheckConstraint(_in_list("status", ASSESSMENT_STATUSES), name="status"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    space_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    stage_tag: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(
        String(64), nullable=False, default="general", server_default="general"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", server_default="draft"
    )
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    score: Mapped[float | None] = mapped_column(Float)
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssessmentItem(Base, TimestampMixin):
    """测评内的一道题（``order`` 从 1 开始，``(assessment_id, order)`` 唯一）。"""

    __tablename__ = "assessment_items"
    __table_args__ = (
        UniqueConstraint(
            "assessment_id",
            "order",
            name="uq_assessment_items_assessment_order",
        ),
        Index("ix_assessment_items_assessment", "assessment_id"),
        Index("ix_assessment_items_question", "question_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    assessment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    # ``order`` 是 SQL 保留字：DDL 由 SQLAlchemy 自动加引号（SQLite/PostgreSQL 均可）。
    order: Mapped[int] = mapped_column("order", Integer, nullable=False)
    score: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default="1.0"
    )
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    answer: Mapped[Any | None] = mapped_column(JSONB)
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class CapabilityResult(Base):
    """账号级能力维度结果（每次提交追加，不覆盖历史）。"""

    __tablename__ = "capability_results"
    __table_args__ = (
        Index(
            "ix_capability_results_user_capability_created",
            "user_id",
            "capability_id",
            "created_at",
        ),
        Index("ix_capability_results_source", "source_assessment_id"),
        CheckConstraint(_in_list("level", CAPABILITY_LEVELS), name="level"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    capability_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    uncertainty: Mapped[float] = mapped_column(Float, nullable=False)
    source_assessment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )


__all__ = [
    "ASSESSMENT_KINDS",
    "ASSESSMENT_STATUSES",
    "CAPABILITY_LEVELS",
    "Assessment",
    "AssessmentItem",
    "CapabilityResult",
]