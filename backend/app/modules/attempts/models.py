"""``attempts`` 模块持久化模型（DOMAIN_MAP §4.3）。

三张表：

* ``attempt_events`` —— **space + user** 级、只追加的证据事件。全系统唯一写入口
  是本模块的 ``SqlEvidenceEventStore``；其他模块只能通过 kernel 的
  ``EvidenceEventStore`` 契约间接写入（禁止直接 INSERT）。
* ``user_knowledge_states`` —— **账号级**（不含 ``space_id``）Beta 后验状态。
* ``user_capability_states`` —— **账号级**能力维度占位表（V1 只建表，不写）。

跨模块外键刻意不落 DDL（项目书 §4.3.3 要求 ``user_id → users``，但 ``users``
属于 identity 模块；SQLite 不支持触发器，且跨模块 FK 会让测试/建表顺序耦合）。
成员与题目作用域由 ``EvidenceEventStore`` 在应用层用
``IdentityService.ensure_member`` + ``QuestionBankService.get_question_for_attempt``
校验。PostgreSQL 生产库需要：

* ``attempt_events`` 上的 ``validate_space_id`` 触发器（校验 ``space_memberships``
  复合键，见项目书 8.2 / 2155–2197）与 ``trg_attempt_question_scope``；
* ``user_knowledge_states.user_id`` 的 FK 到 ``users``。

这些由 Alembic 迁移补；本文件的 ``create_all`` 路径（SQLite 测试）不依赖它们。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin
from app.kernel.db.types import JSONB

EVIDENCE_TYPE_CODES = ("E1", "E2", "E3", "E4", "E5", "E6")
HINT_LEVEL_CODES = ("L0", "L1", "L2", "L3", "L4")
WEIGHT_SOURCES = ("v1_prior", "calibrated", "degraded")
MASTERY_LEVELS = ("unmastered", "preliminary", "basic", "proficient", "transfer")
PRIOR_SOURCES = (
    "self_report",
    "imported",
    "graph_topology",
    "peer_aggregate",
    "llm_draft",
    "uniform",
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class AttemptEvent(Base):
    """只追加的作答证据事件（项目书 7.4 / 1691–1728）。

    ``knowledge_point_id`` / ``knowledge_point_ids`` 是把题目 ``QuestionInfo``
    的知识点列表**快照**到事件上：题目改版后旧事件仍能正确归属考点，
    并且 ``(user_id, knowledge_point_id)`` 索引支撑按考点取证据链。
    项目书 DDL 未显式列出这两列，属本模块为「按考点重算」做的最小物化扩展。
    """

    __tablename__ = "attempt_events"
    __table_args__ = (
        UniqueConstraint(
            "space_id",
            "user_id",
            "client_attempt_id",
            name="uq_attempt_events_client_attempt",
        ),
        Index(
            "ix_attempt_events_space_user_question_created",
            "space_id",
            "user_id",
            "question_id",
            "created_at",
        ),
        Index(
            "ix_attempt_events_user_question_created",
            "user_id",
            "question_id",
            "created_at",
        ),
        Index("ix_attempt_events_user_knowledge_point", "user_id", "knowledge_point_id"),
        Index("ix_attempt_events_user_created", "user_id", "created_at"),
        CheckConstraint(
            _in_list("evidence_type", EVIDENCE_TYPE_CODES), name="evidence_type"
        ),
        CheckConstraint(
            _in_list("hint_level_used", HINT_LEVEL_CODES), name="hint_level"
        ),
        CheckConstraint(_in_list("weight_source", WEIGHT_SOURCES), name="weight_source"),
    )

    attempt_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    space_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    question_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    question_version: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_tag: Mapped[str | None] = mapped_column(String(32))

    evidence_type: Mapped[str] = mapped_column(String(2), nullable=False)
    hint_level_used: Mapped[str] = mapped_column(String(2), nullable=False)
    viewed_solution_before_answer: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    step_records: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_type: Mapped[str | None] = mapped_column(String(64))

    evidence_weight: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    weight_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="v1_prior", server_default="v1_prior"
    )
    soft_evidence_weight: Mapped[float | None] = mapped_column(Numeric(4, 3))
    hint_detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    parser_confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))

    external_task_id: Mapped[str | None] = mapped_column(String(128))
    is_retest: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    parent_attempt_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))

    client_attempt_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    corrects_attempt_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))

    knowledge_point_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    knowledge_point_ids: Mapped[list[str] | None] = mapped_column(JSONB)

    estimator_version: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class UserKnowledgeState(Base, SchemaVersionMixin):
    """账号级 Beta 后验 + 五级展示状态（项目书 4.3.3 / 620–659）。

    **没有** ``space_id``：切换 space 不复制、不重置（DOMAIN_MAP §4.4-13）。
    ``mastery_prob`` / ``uncertainty`` 为读时派生，不落库；只存证据部分
    ``evid_a`` / ``evid_b`` 与 ``as_of``，读时懒衰减，无需回放历史。
    """

    __tablename__ = "user_knowledge_states"
    __table_args__ = (
        CheckConstraint(_in_list("mastery_level", MASTERY_LEVELS), name="mastery_level"),
        CheckConstraint(_in_list("prior_source", PRIOR_SOURCES), name="prior_source"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True
    )
    canonical_concept_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))

    evid_a: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0")
    )
    evid_b: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default=text("0")
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    prior_alpha: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default=text("1")
    )
    prior_beta: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default=text("1")
    )
    half_life_days: Mapped[float] = mapped_column(
        Float, nullable=False, default=45.0, server_default=text("45")
    )

    independent_sample_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_independent_result: Mapped[bool | None] = mapped_column(Boolean)
    prev_independent_result: Mapped[bool | None] = mapped_column(Boolean)

    mastery_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unmastered", server_default="unmastered"
    )
    unstable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    provisional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    sched_step: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduler_algorithm: Mapped[str] = mapped_column(
        String(32), nullable=False, default="fixed_interval", server_default="fixed_interval"
    )
    scheduler_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="v1", server_default="v1"
    )
    schedule_reason: Mapped[str | None] = mapped_column(String(64))

    prior_source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="uniform", server_default="uniform"
    )
    prior_confidence: Mapped[float | None] = mapped_column(Numeric(3, 2))
    prior_version: Mapped[str | None] = mapped_column(String(32))

    estimator_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="beta-v1", server_default="beta-v1"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class UserCapabilityState(Base, SchemaVersionMixin):
    """账号级能力维度状态占位（项目书 12.3 / 2782；V1 只建表）。

    V2 由 pyBKT / EduCDM / IRT 等可插拔算法写入；V1 保持空表，避免为不存在的
    模型提前造列。
    """

    __tablename__ = "user_capability_states"

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    capability_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    estimate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    uncertainty: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sample_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    estimator_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="v1", server_default="v1"
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


__all__ = [
    "AttemptEvent",
    "UserCapabilityState",
    "UserKnowledgeState",
]