"""Tables of the ``questions`` module (project book 8.3 / DOMAIN_MAP §2.3).

One content table (``questions``) carries the three resource classes with
``scope`` + nullable ``space_id`` + nullable ``owner_user_id``:

* ``public``   —— 学段公共题库：``space_id IS NULL``，只有 admin 审核发布可写；
* ``space``    —— space 题库：``space_id NOT NULL``，本 space 成员可见；
* ``personal`` —— 个人私有题：``owner_user_id NOT NULL``，仅所有者可见。

用户学习记录（错题/收藏/笔记）永远归账号：``user_question_set_items`` 没有
``space_id`` 列，切换 space 不复制、不删除。

题目之间的关系单独建表：``question_variants`` 保存有向的「源题 → 变式题」链接
（P2-3 / C-11），相似题不落表（``variants.py`` 按知识点 + 难度 + 题型实时排序）。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin
from app.kernel.db.types import JSONB

QUESTION_SCOPES = ("public", "space", "personal")
QUESTION_GRADES = ("A", "B", "C")
QUESTION_STATUSES = ("draft", "pending", "published", "rejected", "archived")
QUESTION_TYPES = ("choice", "fill", "simple_calc", "proof", "essay", "complex_calc")
QUESTION_SOURCES = ("manual", "import", "ai", "contribution")
SET_KINDS = ("wrong", "favorite", "note")
CONTRIBUTION_STATUSES = ("pending", "approved", "rejected")
#: 变式关系类型（P2-3 / C-11）：同概念、换数字、迁移情境。
VARIANT_TYPES = ("same_concept", "new_numbers", "transfer")


def _utcnow() -> datetime:
    """Python-side UTC timestamp (keeps attributes loaded; DB default is a fallback)."""

    return datetime.now(UTC)


class UtcTimestamps:
    """``created_at`` / ``updated_at`` in UTC; Python defaults avoid lazy reloads."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
        onupdate=_utcnow,
    )


class CreatedAtOnly:
    """``created_at`` only (immutable audit rows)."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class Question(Base, UtcTimestamps, SchemaVersionMixin):
    """Question content; the only content table of this module."""

    __tablename__ = "questions"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="personal")
    space_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    owner_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    stage_tag: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    question_type: Mapped[str] = mapped_column(String(32), nullable=False)
    stem: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[Any] | dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    answer: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    solution_steps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    error_taxonomy: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    knowledge_point_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    difficulty: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_grade: Mapped[str] = mapped_column(
        String(1), nullable=False, default="C"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="manual"
    )
    source_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    parent_question_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            f"scope IN ({_quoted(QUESTION_SCOPES)})",
            name="scope_values",
        ),
        CheckConstraint(
            f"quality_grade IN ({_quoted(QUESTION_GRADES)})",
            name="quality_grade_values",
        ),
        CheckConstraint(
            f"status IN ({_quoted(QUESTION_STATUSES)})",
            name="status_values",
        ),
        CheckConstraint(
            f"source IN ({_quoted(QUESTION_SOURCES)})",
            name="source_values",
        ),
        # 三条归属约束（DOMAIN_MAP §2.3）：public 无 space；space 必有 space；
        # personal 必有 owner。用蕴含式表达，personal 允许携带来源 space_id。
        CheckConstraint(
            "(scope <> 'public' OR space_id IS NULL) "
            "AND (scope <> 'space' OR space_id IS NOT NULL) "
            "AND (scope <> 'personal' OR owner_user_id IS NOT NULL)",
            name="scope_ownership",
        ),
        UniqueConstraint("id", "stage_tag", name="uq_questions_id_stage_tag"),
        Index("ix_questions_stage_quality", "stage_tag", "quality_grade"),
        Index("ix_questions_scope_space", "scope", "space_id", "stage_tag"),
        Index("ix_questions_owner", "owner_user_id"),
        Index("ix_questions_status", "status"),
        Index("ix_questions_parent", "parent_question_id"),
    )


class QuestionVersion(Base, CreatedAtOnly):
    """Immutable snapshot per content change; ``(question_id, version)`` unique."""

    __tablename__ = "question_versions"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    change_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "question_id", "version", name="uq_question_versions_question_version"
        ),
    )


class QuestionVariant(Base, CreatedAtOnly):
    """Directed "变式题" link: ``source`` can be re-tested with ``variant``.

    The pair (source, variant) is unique, so a link is created at most once;
    the variant itself is a normal row in ``questions`` (same visibility rules
    apply — a link never widens what a caller can see). ``variant_type`` is one
    of :data:`VARIANT_TYPES` and is stored as a string so new kinds do not need
    a migration.
    """

    __tablename__ = "question_variants"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    source_question_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    variant_question_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    variant_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="same_concept"
    )
    created_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "source_question_id",
            "variant_question_id",
            name="uq_question_variants_source_variant",
        ),
        CheckConstraint(
            f"variant_type IN ({_quoted(VARIANT_TYPES)})",
            name="variant_type_values",
        ),
        Index(
            "ix_question_variants_source_created",
            "source_question_id",
            "created_at",
        ),
        Index("ix_question_variants_variant", "variant_question_id"),
    )


class QuestionProfile(Base):
    """UQFP profile (profile JSONB + the V1 structured knowledge/quality fields).

    The JSONB ``profile`` keeps the six UQFP groups of project book 3.3. The
    dedicated columns below are the ones other code must query/update without
    parsing JSON:

    * ``knowledge_links`` —— UQFP 知识结构：关联知识点 id 列表（组合关系）；
    * ``prereq_codes`` —— 先修知识（知识点 ``code``，跨版本稳定，不随导入换 id）；
    * ``difficulty_source`` —— 预设难度的来源（manual / imported / statistical …）；
    * ``validated_by`` —— 最近一次确定性验证器或人工审核者标识。
    """

    __tablename__ = "question_profiles_uqfp"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    profile: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    knowledge_links: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    prereq_codes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    difficulty_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    validated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    schema_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
        onupdate=_utcnow,
    )


class UserQuestionSetItem(Base, UtcTimestamps):
    """Account-level personal set item (wrong / favorite / note).

    Intentionally **no** ``space_id``: switching space must not duplicate or
    delete personal records (project book 8.3 / CONTRACTS §14).
    """

    __tablename__ = "user_question_set_items"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    question_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_attempt_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "question_id",
            "kind",
            name="uq_user_question_set_items_user_question_kind",
        ),
        CheckConstraint(
            f"kind IN ({_quoted(SET_KINDS)})",
            name="kind_values",
        ),
        Index("ix_user_question_set_items_user_kind", "user_id", "kind"),
    )


class QuestionContribution(Base, CreatedAtOnly):
    """A user's explicit request to publish one personal question publicly."""

    __tablename__ = "question_contributions"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    contributor_user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    source_question_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_stage_tag: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    submit_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_preprocess: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    published_question_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "contributor_user_id",
            "source_question_id",
            name="uq_question_contributions_contributor_source",
        ),
        CheckConstraint(
            f"status IN ({_quoted(CONTRIBUTION_STATUSES)})",
            name="status_values",
        ),
        Index("ix_question_contributions_status", "status", "created_at"),
    )


class QuestionReviewEvent(Base, CreatedAtOnly):
    """Admin review audit trail; every admin edit/approve/reject writes one row."""

    __tablename__ = "question_review_events"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    contribution_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("question_contributions.id", ondelete="CASCADE"),
        nullable=False,
    )
    reviewer_user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "action IN ('approve', 'reject', 'edit')",
            name="action_values",
        ),
        Index("ix_question_review_events_contribution", "contribution_id"),
    )


__all__ = [
    "CONTRIBUTION_STATUSES",
    "QUESTION_GRADES",
    "QUESTION_SCOPES",
    "QUESTION_SOURCES",
    "QUESTION_STATUSES",
    "QUESTION_TYPES",
    "Question",
    "QuestionContribution",
    "QuestionProfile",
    "QuestionReviewEvent",
    "QuestionVariant",
    "QuestionVersion",
    "SET_KINDS",
    "UserQuestionSetItem",
    "VARIANT_TYPES",
]