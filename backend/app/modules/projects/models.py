"""``projects`` 模块持久化模型（V2 项目与实践，V1 只建表预留）。

两张表，均为 **space + user** 级：

* ``projects`` —— 一个学习项目/实践成果。``metadata`` 是 JSONB 扩展位
  （前端自定义字段、来源链接、外部平台 id 等）。注意 SQLAlchemy 的
  :class:`~sqlalchemy.orm.DeclarativeBase` 已占用 ``metadata`` 属性名，因此
  ORM 属性叫 ``project_metadata``，**列名仍是 ``metadata``**。
* ``project_milestones`` —— 项目里程碑。``order`` 是 SQL 关键字，同样用
  ``order_index`` 作属性名、列名为 ``order``，保证 DDL 与项目书一致。

状态机（由 service 强制，DDL 只兜底枚举）：

* ``projects.status``：``active`` → ``completed`` → ``archived``；
  ``completed`` 可回退 ``active``（重新打开）；``archived`` 是终态。
* ``project_milestones.status``：``pending`` → ``completed``（终态，幂等）。

E6 证据只落 ``project_milestones.evidence`` JSONB（原因见 README
「E6 证据限制」）：kernel ``AttemptEventIn`` 的 ``question_id`` /
``question_version`` 是必填且会被 ``QuestionBankService`` 校验，项目里程碑
没有对应题目，无法构造合法的作答事件。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin, TimestampMixin
from app.kernel.db.types import JSONB

PROJECT_STATUSES: tuple[str, ...] = ("active", "completed", "archived")
MILESTONE_STATUSES: tuple[str, ...] = ("pending", "completed")
#: 允许的项目类型是开放枚举：V1 不限制取值，只在 API 层约束长度。
PROJECT_TYPES: tuple[str, ...] = (
    "course_project",
    "practice",
    "competition",
    "open_source",
    "research",
    "other",
)

#: 状态机：key 是当前状态，value 是允许迁移到的目标状态。
PROJECT_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "active": ("active", "completed", "archived"),
    "completed": ("completed", "active", "archived"),
    "archived": ("archived",),
}


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class Project(Base, TimestampMixin, SchemaVersionMixin):
    """学习项目/实践成果（V2 前置，V1 预留）。"""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(_in_list("status", PROJECT_STATUSES), name="status"),
        Index("ix_projects_space_status", "space_id", "status"),
        Index("ix_projects_space_user", "space_id", "user_id"),
        Index("ix_projects_space_created", "space_id", "created_at"),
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
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    project_type: Mapped[str] = mapped_column(
        String(48),
        nullable=False,
        default="other",
        server_default=text("'other'"),
    )
    github_url: Mapped[str | None] = mapped_column(String(500))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 列名 ``metadata`` 与声明式基类的 ``Base.metadata`` 冲突，属性改名。
    project_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )


class ProjectMilestone(Base, TimestampMixin, SchemaVersionMixin):
    """项目里程碑；完成时把 E6 证据写进 ``evidence`` JSONB。"""

    __tablename__ = "project_milestones"
    __table_args__ = (
        CheckConstraint(_in_list("status", MILESTONE_STATUSES), name="status"),
        UniqueConstraint(
            "project_id",
            "order",
            name="uq_project_milestones_project_order",
        ),
        Index("ix_project_milestones_project_status", "project_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    project_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    target_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    # ``order`` 是 SQL 保留字，属性改名，列名保持项目书口径。
    order_index: Mapped[int] = mapped_column(
        "order",
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )