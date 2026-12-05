"""``memory`` 模块持久化模型（AI 记忆，V1 预留 + 强证据约束）。

只有一张表：

* ``user_memory_facts`` —— **账号级**长期记忆断言（偏好、目标、习惯、约束…）。
  ``user_id`` 是唯一归属键；``space_id`` 只记录事实产生时的空间来源，**不参与
  权限过滤**（跨 space 切换不复制、不丢失记忆，和 ``user_knowledge_states``
  的账号级口径一致）。

强约束（由 service 在写入前校验，DDL 只保证非空）：

* ``source_event_ids`` **NOT NULL**：每条记忆断言必须引用至少一条证据事件；
* 每个 id 必须能在同库 ``attempt_events`` 查到，且属于同一账号；
* 无证据的断言一律 422 ``evidence_required``。

``attempt_events`` 属于 ``attempts`` 模块。本模块**不 import 它的内部实现**，
而是在独立 :class:`~sqlalchemy.MetaData` 里做**只读 Core 镜像**（与
``evaluation`` 模块同一手法）：镜像不参与建表、不写库，只用于 ``SELECT``。
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    Index,
    MetaData,
    String,
    Table,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin, TimestampMixin
from app.kernel.db.types import JSONB

MEMORY_FACT_STATUSES: tuple[str, ...] = ("active", "archived")
#: 事实类型是开放枚举，但只接受 snake_case slug（防止写入自由文本）。
MEMORY_FACT_TYPES: tuple[str, ...] = (
    "preference",
    "goal",
    "habit",
    "constraint",
    "difficulty",
    "style",
    "other",
)

#: 只读镜像：与 ``attempts.models.AttemptEvent`` 列名一一对应，只取校验/回查
#: 需要的 8 列。独立 MetaData ⇒ 不参与 ``create_all``、不触发建模冲突。
READ_METADATA = MetaData()
ATTEMPT_EVENTS_READ = Table(
    "attempt_events",
    READ_METADATA,
    Column("attempt_id", Uuid(as_uuid=True), primary_key=True),
    Column("space_id", Uuid(as_uuid=True)),
    Column("user_id", Uuid(as_uuid=True)),
    Column("question_id", Uuid(as_uuid=True)),
    Column("knowledge_point_id", Uuid(as_uuid=True)),
    Column("evidence_type", String(2)),
    Column("is_correct", Boolean),
    Column("created_at", DateTime(timezone=True)),
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class UserMemoryFact(Base, TimestampMixin, SchemaVersionMixin):
    """账号级长期记忆断言；``source_event_ids`` 非空是硬约束。"""

    __tablename__ = "user_memory_facts"
    __table_args__ = (
        CheckConstraint(_in_list("status", MEMORY_FACT_STATUSES), name="status"),
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0", name="confidence_range"
        ),
        Index("ix_user_memory_facts_user_status", "user_id", "status"),
        Index("ix_user_memory_facts_user_type", "user_id", "fact_type"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    #: 仅来源记录；账号级读取永不用它过滤（跨 space 记忆连续）。
    space_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    fact_type: Mapped[str] = mapped_column(String(48), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    #: 证据事件 id 列表（JSONB，存字符串）；NOT NULL 是「无证据不记忆」的 DDL 兜底。
    source_event_ids: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )
    confidence: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.5,
        server_default=text("0.5"),
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    @property
    def evidence_count(self) -> int:
        return len(self.source_event_ids or ())


__all__ = [
    "ATTEMPT_EVENTS_READ",
    "MEMORY_FACT_STATUSES",
    "MEMORY_FACT_TYPES",
    "READ_METADATA",
    "UserMemoryFact",
]