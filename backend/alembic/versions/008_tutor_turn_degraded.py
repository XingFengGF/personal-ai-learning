"""tutor_turns.degraded：降级回复落库标记

Revision ID: 008_tutor_turn_degraded
Revises: 007_embedding_provenance
Create Date: 2026-12-07

背景：``tutor_turns`` 过去只存 ``content`` / ``hint_level``，模型不可用时写入的
``DEGRADED_REPLY`` 与真实讲解在库里完全一样，事后无法回答“这条到底是 AI 讲的
还是兜底文案”。``llm_call_logs`` 虽有 ``status`` / ``fallback_from``，但没有
``session_id`` / ``turn_id`` 关联键，回不到具体回合（#17）。

新增列默认 false，不改变任何既有读写语义：历史行一律视为“非降级”（当时的
降级回复本来也已无法回溯）。upgrade/downgrade 都走 ``batch_alter_table``，
保证 SQLite 与 PostgreSQL 双向可执行。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "008_tutor_turn_degraded"
down_revision: str | None = "007_embedding_provenance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tutor_turns") as batch:
        batch.add_column(
            sa.Column("degraded", sa.Boolean(), server_default=sa.false(), nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("tutor_turns") as batch:
        batch.drop_column("degraded")