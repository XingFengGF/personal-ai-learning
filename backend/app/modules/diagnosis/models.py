"""``diagnosis`` 模块持久化模型（项目书 4.4 第 0/1 层）。

四张表：

* ``user_prior_signals`` —— 第 0 层输入（导入成绩 / 自评 / 图谱拓扑 / 跨用户
  聚合 / LLM 图草案 / 兜底）。唯一键 ``(user_id, knowledge_point_id, source)``。
* ``diagnosis_sessions`` —— 会话生命周期与预算（单 session ≤20 题、同 stage
  ≤3 个 session）。
* ``diagnosis_nodes`` —— 本次会话的作答节点（每题一行，供停诊规则与结论回溯）。
* ``diagnosis_verdicts`` —— 每个已作答知识点的三档结论（``provisional``）。

跨模块外键刻意不落 DDL（与 attempts/planning 一致）：``user_id → users``
由 identity 在应用层校验，成员关系经 ``IdentityService.ensure_member``。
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
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base
from app.kernel.db.types import JSONB
from app.modules.diagnosis.contracts import PRIOR_SOURCES

SESSION_STATUSES = ("active", "stopped", "completed")

#: 三档粗分类（4.4 输出：大概率会 / 大概率不会 / 说不准）。
VERDICT_LEVELS = ("likely_mastered", "likely_unmastered", "unsure")

#: 停诊原因码（规则 ①–⑤ / 用户主动）。
STOP_REASONS = (
    "question_budget_exhausted",
    "credible_interval_narrow",
    "prediction_streak",
    "duration_exceeded",
    "user_stopped",
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class UserPriorSignal(Base):
    """第 0 层先验信号（4.4 优先级 0–3 + 兜底）。"""

    __tablename__ = "user_prior_signals"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "knowledge_point_id",
            "source",
            name="uq_user_prior_signals_user_kp_source",
        ),
        Index("ix_user_prior_signals_user_kp", "user_id", "knowledge_point_id"),
        CheckConstraint(_in_list("source", PRIOR_SOURCES), name="source"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DiagnosisSession(Base):
    """一次诊断会话（单 session ≤ ``question_budget`` 题）。"""

    __tablename__ = "diagnosis_sessions"
    __table_args__ = (
        Index(
            "ix_diagnosis_sessions_user_stage_status",
            "user_id",
            "stage_tag",
            "status",
        ),
        Index("ix_diagnosis_sessions_user_space", "user_id", "space_id"),
        CheckConstraint(_in_list("status", SESSION_STATUSES), name="status"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    space_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    stage_tag: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", server_default="active"
    )
    question_budget: Mapped[int] = mapped_column(
        Integer, nullable=False, default=20, server_default="20"
    )
    asked_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    max_sessions: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default="3"
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verdict: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    provisional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    stopped_reason: Mapped[str | None] = mapped_column(String(32))


class DiagnosisNode(Base):
    """会话内的作答节点（每题一行；``order`` 为会话内序号）。"""

    __tablename__ = "diagnosis_nodes"
    __table_args__ = (
        Index("ix_diagnosis_nodes_session_order", "session_id", "order"),
        Index(
            "ix_diagnosis_nodes_session_kp", "session_id", "knowledge_point_id"
        ),
        UniqueConstraint(
            "session_id",
            "question_id",
            name="uq_diagnosis_nodes_session_question",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    session_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    question_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    question_type: Mapped[str | None] = mapped_column(String(32))
    difficulty: Mapped[float | None] = mapped_column(Float)
    order: Mapped[int] = mapped_column(Integer, nullable=False)
    answered: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    #: 选题时的预测通过概率（停诊规则③「结果与预测一致」需要它）。
    predicted_probability: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DiagnosisVerdict(Base):
    """单知识点的三档结论（``is_provisional`` 默认真：复测后转 confirmed）。"""

    __tablename__ = "diagnosis_verdicts"
    __table_args__ = (
        Index("ix_diagnosis_verdicts_session", "session_id"),
        Index(
            "ix_diagnosis_verdicts_session_kp",
            "session_id",
            "knowledge_point_id",
        ),
        CheckConstraint(_in_list("level", VERDICT_LEVELS), name="level"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    session_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    mastery_estimate: Mapped[float] = mapped_column(Float, nullable=False)
    uncertainty: Mapped[float] = mapped_column(Float, nullable=False)
    level: Mapped[str] = mapped_column(String(24), nullable=False)
    is_provisional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "DiagnosisNode",
    "DiagnosisSession",
    "DiagnosisVerdict",
    "SESSION_STATUSES",
    "STOP_REASONS",
    "UserPriorSignal",
    "VERDICT_LEVELS",
]