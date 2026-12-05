"""Planning tables (DOMAIN_MAP §5.3).

* ``goals`` / ``plans`` / ``tasks`` are space-scoped business data.
* ``capacity_ledger`` is **account-level** (``user_id`` + ``day`` unique) so a
  user with several spaces is never allocated the same daily load twice.
* ``accountability_events`` is the 6.6 督促/审计账本: 顺延、放弃、低完成与提醒
  的不可变事件流，供 ``GET /planning/accountability`` 读取。

Tables deliberately avoid cross-module foreign keys: ``identity`` owns
``space_memberships`` and may not be importable at migration time. Ownership is
enforced in the repository queries (always ``space_id`` + ``user_id``) and by
the tests.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import (
    Base,
    SchemaVersionMixin,
    SpaceScopedMixin,
    TimestampMixin,
)
from app.kernel.db.types import JSONB


class Goal(Base, TimestampMixin, SchemaVersionMixin, SpaceScopedMixin):
    """Long/stage/short goal; priority is decided by the user (6.4)."""

    __tablename__ = "goals"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    goal_type: Mapped[str] = mapped_column(String(16), nullable=False, default="short")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    #: 6.3 空间用途轴：``study`` / ``exam`` / ``ability`` / ``project``。
    usage: Mapped[str] = mapped_column(
        String(16), nullable=False, default="study", server_default="study"
    )
    parent_goal_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    # ``metadata`` is reserved on declarative classes, so map attribute->column.
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict
    )


class Plan(Base, TimestampMixin, SchemaVersionMixin, SpaceScopedMixin):
    """A time-boxed plan attached to (at most) one goal."""

    __tablename__ = "plans"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    goal_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )


class Task(Base, TimestampMixin, SchemaVersionMixin, SpaceScopedMixin):
    """One executable unit; ``payload`` carries question ids / KP ids / origin."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index(
            "ix_tasks_space_user_status_due",
            "space_id",
            "user_id",
            "status",
            "due_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    plan_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    goal_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    task_type: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    postponed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Provenance required by project book 6.2 / 6.2.3 so a due date is auditable.
    defer_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scheduler_algorithm: Mapped[str] = mapped_column(
        String(32), nullable=False, default="fixed_interval"
    )
    scheduler_version: Mapped[str] = mapped_column(
        String(16), nullable=False, default="v1"
    )
    schedule_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CapacityLedger(Base, TimestampMixin, SchemaVersionMixin):
    """Account-level daily ledger; ``(user_id, day)`` is unique across spaces.

    Since 6.2.3 the quota is a **time ledger**, not an item count:
    ``daily_minutes`` is the temporary daily availability, ``weighted_avg_sec``
    the 7-day weighted cost of one item and ``completion_factor`` the EMA of the
    7-day completion rate. ``avg_minutes_by_type`` keeps the per-kind EMA of
    task duration (minutes) that feeds ``weighted_avg_sec``.
    """

    __tablename__ = "capacity_ledger"
    __table_args__ = (
        UniqueConstraint("user_id", "day", name="uq_capacity_ledger_user_day"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    allocated_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    allocated_review: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    allocated_other: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # -- 6.2.3 time ledger -------------------------------------------------
    #: 当日可用分钟数（可临时下调；默认取 ``capacity.daily_minutes``）。
    daily_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    #: 近 7 日按类别占比加权的单条平均耗时（秒）；无历史时用目录默认值。
    weighted_avg_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: 近 7 日完成率的 EMA，clamp 到 [0.5, 1.0]；无历史默认 0.8。
    completion_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    # EMA of minutes per category (review/new/ability/exam), filled by analytics.
    avg_minutes_by_type: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    # -- 6.2.3 idempotency -------------------------------------------------
    #: 上一次分配请求的指纹；同指纹重放直接回放 ``last_batch``（不重复消耗）。
    last_request_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 上一次分配的批次快照（任务 id / 分类 / counts），供幂等回放。
    last_batch: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    # -- 6.6 负荷保护 ------------------------------------------------------
    #: 负荷保护的审计位：``auto_reduced`` / ``reduce_steps`` / ``load_reason`` /
    #: ``last_adjust_day`` / ``last_adjust``。分配路径从不写这一列，因此降载
    #: 状态不会被幂等回放或重算覆盖。
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )

    @property
    def total(self) -> int:
        """Total allocated items (never the sum of per-space ledgers)."""

        return self.allocated_new + self.allocated_review + self.allocated_other


class ExamDate(Base, TimestampMixin, SchemaVersionMixin, SpaceScopedMixin):
    """One exam date per ``(space, user, subject, exam_date)`` (6.2.1/6.2.3)."""

    __tablename__ = "exam_dates"
    __table_args__ = (
        UniqueConstraint(
            "space_id",
            "user_id",
            "subject",
            "exam_date",
            name="uq_exam_dates_space_user_subject_date",
        ),
        Index("ix_exam_dates_space_user_date", "space_id", "user_id", "exam_date"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    subject: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    exam_date: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class AccountabilityEvent(Base, SpaceScopedMixin):
    """6.6 督促/审计事件（追加写，从不原地修改）。

    ``kind`` 取值见 ``planning.tasks.ACCOUNTABILITY_KINDS``：
    ``deferred``（顺延/减量协商）、``dropped``（用户放弃）、
    ``low_completion``（低完成触发的自动降载）、``nudge``（督促提醒）。

    ``created_at`` 由调用方显式写入（可回放测试的虚拟时钟），并保留
    ``server_default`` 供直接 SQL 插入时兜底；因此这里不继承
    ``TimestampMixin``（不需要 ``updated_at``）。
    """

    __tablename__ = "accountability_events"
    __table_args__ = (
        Index(
            "ix_accountability_events_space_user_created",
            "space_id",
            "user_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )