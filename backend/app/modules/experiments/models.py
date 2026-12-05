"""``experiments`` 模块持久化模型（2.1-B 干预对照实验：分臂记录）。

两张表，均 **space 级**（实验属于某个 space，分臂记录随实验走）：

* ``strategy_experiments`` —— 一次干预对照实验（预注册的配置载体）。
  ``config`` 是 JSONB 扩展位（假设、主指标、停止规则、样本量…）；``status``
  三态 ``draft → running → stopped``，只有 ``running`` 接受**新**分臂。
* ``experiment_assignments`` —— 用户 × 知识块 → 实验臂的一次性分配凭证。
  唯一键 ``(experiment_id, user_id, block_key)`` + 「写入后不可改」由 service
  保证：同一三元组重复请求只回原行，绝不重算/改写 ``arm``。

``arm`` 取值与 ``tutor.contracts.Policy`` 的 2.1-B 两臂一致
（``capped_L1`` / ``adaptive_L0L3``）。这里**复制字符串常量**而不是 import
tutor 契约：本模块 ``depends_on=()``，不应在导入期把 tutor 拖进自己的导入图；
测试 ``test_arms_match_tutor_policy`` 负责守住两处常量不漂移。

与 ``platform`` 的占位表关系
---------------------------
``platform.models.StrategyExperiment`` 是 V3 占位（只声明 6 列：id/name/
space_id/status/config/created_at，且从未被读写）。本模块把它扩展成真实表：
``__table_args__`` 里的 ``extend_existing`` 让同一张表追加 ``started_at`` /
``stopped_at`` / ``updated_at`` / ``schema_version`` 四列，列归属、DDL 与
Alembic autogenerate 都回到 ``Base.metadata`` 这一份权威定义。

SQLAlchemy 只允许「后定义者扩展先定义者」，而模块注册器按目录名字母序导入
（``experiments`` 早于 ``platform``），因此 :func:`_declare_placeholder_first`
必须先加载占位声明。**迁移落地时应删除 ``platform`` 的占位模型与该函数**。
"""

from __future__ import annotations

import importlib
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin, TimestampMixin
from app.kernel.db.types import JSONB

EXPERIMENT_STATUSES: tuple[str, ...] = ("draft", "running", "stopped")
#: 2.1-B 两臂；顺序即 ``sha256 % 2`` 的落点（0 → capped_L1）。
EXPERIMENT_ARMS: tuple[str, ...] = ("capped_L1", "adaptive_L0L3")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _declare_placeholder_first() -> None:
    """先声明 ``platform`` 的 V3 占位表，再让本模块扩展它。

    ``extend_existing`` 要求原表已存在；注册器按字母序先导入本模块，所以这里
    显式加载占位声明。这是**临时的迁移期安排**：``platform.models`` 删掉
    ``StrategyExperiment`` 后，本函数与 ``extend_existing`` 一并删除。
    """

    importlib.import_module("app.modules.platform.models")


_declare_placeholder_first()


class StrategyExperiment(Base, TimestampMixin, SchemaVersionMixin):
    """一次干预对照实验（预注册配置 + 生命周期时间戳）。"""

    __tablename__ = "strategy_experiments"
    __table_args__ = (
        CheckConstraint(_in_list("status", EXPERIMENT_STATUSES), name="status"),
        Index("ix_strategy_experiments_space_status", "space_id", "status"),
        # 见模块 docstring：扩展 platform 的 V3 占位表（列定义以本文件为准）。
        {"extend_existing": True},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    #: 实验归属空间；分臂读写一律按它隔离（跨 space 统一 404）。
    space_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="draft",
        server_default=text("'draft'"),
    )
    #: 预注册配置：假设、主/次指标、停止规则、目标样本量等，键自由。
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def is_running(self) -> bool:
        return self.status == "running"


class ExperimentAssignment(Base):
    """用户 × 知识块 → 实验臂（一次性写入，唯一键兜底并发）。"""

    __tablename__ = "experiment_assignments"
    __table_args__ = (
        UniqueConstraint(
            "experiment_id",
            "user_id",
            "block_key",
            name="uq_experiment_assignments_experiment_user_block",
        ),
        CheckConstraint(_in_list("arm", EXPERIMENT_ARMS), name="arm"),
        Index("ix_experiment_assignments_user_block", "user_id", "block_key"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    experiment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("strategy_experiments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    #: 知识块键（如 ``kp:<uuid>`` 或周块 ``week:2026-W49``），≤64 字符。
    block_key: Mapped[str] = mapped_column(String(64), nullable=False)
    arm: Mapped[str] = mapped_column(String(16), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


__all__ = [
    "EXPERIMENT_ARMS",
    "EXPERIMENT_STATUSES",
    "ExperimentAssignment",
    "StrategyExperiment",
]