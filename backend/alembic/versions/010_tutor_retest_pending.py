"""tutor_sessions.retest_pending — 把"复测没建成"从事件改成可补建的欠条

Revision ID: 010_tutor_retest_pending
Revises: 009_tutor_turn_index_unique
Create Date: 2026-12-08

背景（N1）：达到 L3 或查看解析时应调用 ``planning.create_retest_task`` 建延迟
复测。planning 没加载或调用失败时，旧实现只发一个 ``attempt.e3`` 事件——全仓
没有订阅者，等于把义务扔进垃圾桶，复测永远不会发生，只在日志里留一行 warning。

本迁移加一列 ``retest_pending``：失败时置真，下一次导师交互（``respond`` /
``accept_hint``）会重新尝试建任务，成功后清掉。列有默认值 FALSE，存量会话不受影响。

默认值用 ``sa.false()`` 而不是 ``sa.text("0")``：SQLite 渲染成 0，PostgreSQL
渲染成 false；后者不接受整数默认值赋给 boolean，生产库会升级失败（004/005/008
同样用 ``sa.false()``）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "010_tutor_retest_pending"
down_revision: str | None = "009_tutor_turn_index_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 纯新增列：SQLite 原生支持 ALTER TABLE ADD COLUMN（带常量默认值），
    # 不需要 batch 重建表——重建会连带处理外键，能避就避。
    op.add_column(
        "tutor_sessions",
        sa.Column(
            "retest_pending",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    # SQLite 删除列要走 batch 重建。
    with op.batch_alter_table("tutor_sessions") as batch:
        batch.drop_column("retest_pending")