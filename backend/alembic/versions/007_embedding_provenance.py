"""embedding 溯源列：模型 / 维度 / 时间 / 错误

Revision ID: 007_embedding_provenance
Revises: 006_curriculum
Create Date: 2026-12-06

背景：``knowledge_chunks.embedding`` 只有向量本身，无法回答三个运维问题——

1. 这条向量是**哪个模型 / 哪个维度**生成的？（换模型后旧向量必须重算）
2. 什么时候生成的？（幂等与重算窗口）
3. 上一次为什么失败？（不能只有日志）

因此新增四列。它们**不改变**任何既有读写语义：
``embedding`` 仍是 JSONB 真源（SQLite 可跑），PG 的 ``embedding_vec``
（003 迁移）由写入路径同步填充，二者维度必须一致。

SQLite 不支持 ``DROP COLUMN`` 的普通语法，upgrade/downgrade 都走
``batch_alter_table``，保证双向可跑。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "007_embedding_provenance"
down_revision: str | None = "006_curriculum"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_chunks") as batch:
        batch.add_column(sa.Column("embedding_model", sa.String(length=128), nullable=True))
        batch.add_column(sa.Column("embedding_dim", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("embedding_error", sa.String(length=512), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_chunks") as batch:
        batch.drop_column("embedding_error")
        batch.drop_column("embedded_at")
        batch.drop_column("embedding_dim")
        batch.drop_column("embedding_model")
