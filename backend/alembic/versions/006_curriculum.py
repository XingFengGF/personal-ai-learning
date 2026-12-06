"""curriculum 模块：主题 / 大纲 / 生成任务三张表

Revision ID: 006_curriculum
Revises: 005_wave2_modules
Create Date: 2026-12-06

**手写迁移**，只有新增结构，不碰任何既有表。

* ``curriculum_topics``：用户输入的学习主题（「傅里叶变换」这种）。
  ``status`` 走 draft/generating/ready/failed；``graph_version`` 记录已
  物化进 knowledge 图谱的次数。
* ``curriculum_outlines``：模型产出的大纲，**保留多版本**（``version``
  递增），便于回溯与「换一个模型再试」的对比。``payload`` 存完整 JSON。
* ``curriculum_jobs``：生成尝试的记账表，与 worker 的任务表同构，
  失败原因落 ``last_error``。

所有表都带 ``space_id`` 索引（多空间隔离是硬要求）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "006_curriculum"
down_revision: str | None = "005_wave2_modules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "curriculum_topics",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("space_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("stage_tag", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=64), nullable=False),
        sa.Column("goal", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("graph_version", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_curriculum_topics_space", "curriculum_topics", ["space_id"])
    op.create_index(
        "ix_curriculum_topics_space_status",
        "curriculum_topics",
        ["space_id", "status"],
    )

    op.create_table(
        "curriculum_outlines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "topic_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("curriculum_topics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_curriculum_outlines_topic", "curriculum_outlines", ["topic_id"]
    )
    op.create_index(
        "ix_curriculum_outlines_topic_version",
        "curriculum_outlines",
        ["topic_id", "version"],
    )

    op.create_table(
        "curriculum_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "topic_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("curriculum_topics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_curriculum_jobs_topic", "curriculum_jobs", ["topic_id"])


def downgrade() -> None:
    op.drop_index("ix_curriculum_jobs_topic", table_name="curriculum_jobs")
    op.drop_table("curriculum_jobs")
    op.drop_index("ix_curriculum_outlines_topic_version", table_name="curriculum_outlines")
    op.drop_index("ix_curriculum_outlines_topic", table_name="curriculum_outlines")
    op.drop_table("curriculum_outlines")
    op.drop_index("ix_curriculum_topics_space_status", table_name="curriculum_topics")
    op.drop_index("ix_curriculum_topics_space", table_name="curriculum_topics")
    op.drop_table("curriculum_topics")
