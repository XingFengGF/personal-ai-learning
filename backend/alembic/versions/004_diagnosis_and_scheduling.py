"""diagnosis 四张表 + ``exam_dates`` + ``capacity_ledger`` 6.2.3 新列

Revision ID: 004_diagnosis_and_scheduling
Revises: 003_pgvector_embedding_vec
Create Date: 2026-12-05 09:32:36.295217

由 ``uv run alembic revision --autogenerate -m "diagnosis and scheduling"``
（临时 SQLite 库升到 003）生成后人工审阅：把 revision id 从随机哈希改成
``004_diagnosis_and_scheduling``（与 001–003 的命名一致），并修正了
autogenerate 的三类可移植性问题，见下面「人工修正」。

本 revision 的内容（**只有本轮新增结构**，无既有表的 drop/create）：

* ``diagnosis`` 模块四张表（项目书 4.4 第 0/1 层）：
  ``user_prior_signals`` / ``diagnosis_sessions`` / ``diagnosis_nodes`` /
  ``diagnosis_verdicts``，含各自的唯一键、CHECK 与索引；
* ``planning`` 模块新增 ``exam_dates``（``(space_id, user_id, subject,
  exam_date)`` 唯一）与 ``ix_exam_dates_space_user_date``；
* ``capacity_ledger`` 新增 6.2.3 时间账本列 ``daily_minutes`` /
  ``weighted_avg_sec`` / ``completion_factor`` 与幂等列
  ``last_request_key`` / ``last_batch``。

人工修正（相对 autogenerate 输出）
----------------------------------
1. 布尔默认值：autogenerate 在 SQLite 上把 ``true()`` 渲染成
   ``sa.text('1')``，该 DDL 在 PostgreSQL 上非法（boolean 列不能取 integer
   默认值）。按 001 的约定改回 ``sa.true()``：PG 出 ``true``、SQLite 出 ``1``。
2. 新增的**非空**列 ``capacity_ledger.daily_minutes`` / ``last_batch`` 补
   ``server_default``。两个原因：SQLite 的 ``ALTER TABLE ADD COLUMN`` 对
   ``NOT NULL`` 列强制要求非 NULL 默认值（空表也一样，否则整条 revision 在
   SQLite 上直接失败）；PostgreSQL 上已有行的库靠它回填，避免 ``ADD COLUMN
   NOT NULL`` 因存量行报错。默认值与模型侧 python ``default`` 一致
   （``60`` / ``{}``）。
3. ``JSONB`` 用与 001 相同的「jsonb on PG / JSON on SQLite」表达式：autogenerate
   写出的 ``postgresql.JSONB(astext_type=Text())`` 引用了未导入的 ``Text``，
   直接执行会 ``NameError``。

降级对称：先删 ``capacity_ledger`` 新列（后加的列无依赖），再按「索引 → 表」
逆序删除五张新表，顺序与 upgrade 相反。全部只涉及本 revision 创建的对象，
既有表（``capacity_ledger`` 本体、``attempt_events`` 等）一律不 drop。

SQLite（测试 / 本地 dev）：所有语句都是可移植 DDL，可以直接升级与回退；
``create_all`` 路径（测试）不经过本文件。
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# Dialect-neutral JSON: jsonb on PostgreSQL, JSON on SQLite. The business models
# use the identical expression from ``app.kernel.db.types``.
JSONB = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

# revision identifiers, used by Alembic.
revision: str = "004_diagnosis_and_scheduling"
down_revision: Union[str, None] = "003_pgvector_embedding_vec"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: The five tables this revision creates, in creation order (downgrade reverses).
CREATED_TABLES = (
    "diagnosis_nodes",
    "diagnosis_sessions",
    "diagnosis_verdicts",
    "exam_dates",
    "user_prior_signals",
)

#: ``capacity_ledger`` 6.2.3 columns added here, in creation order.
ADDED_LEDGER_COLUMNS = (
    "daily_minutes",
    "weighted_avg_sec",
    "completion_factor",
    "last_request_key",
    "last_batch",
)


def upgrade() -> None:
    # -- diagnosis: 第 0 层先验信号 -----------------------------------------
    op.create_table(
        "user_prior_signals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("version", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source IN ('imported', 'self_report', 'graph_topology', "
            "'peer_aggregate', 'llm_draft', 'uniform')",
            name=op.f("ck_user_prior_signals_source"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_prior_signals")),
        sa.UniqueConstraint(
            "user_id",
            "knowledge_point_id",
            "source",
            name="uq_user_prior_signals_user_kp_source",
        ),
    )
    op.create_index(
        "ix_user_prior_signals_user_kp",
        "user_prior_signals",
        ["user_id", "knowledge_point_id"],
        unique=False,
    )

    # -- diagnosis: 第 1 层会话 / 作答节点 / 结论 ---------------------------
    op.create_table(
        "diagnosis_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("space_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("stage_tag", sa.String(length=32), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="active", nullable=False
        ),
        sa.Column(
            "question_budget", sa.Integer(), server_default="20", nullable=False
        ),
        sa.Column("asked_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_sessions", sa.Integer(), server_default="3", nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verdict", JSONB, nullable=True),
        sa.Column(
            "provisional", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("stopped_reason", sa.String(length=32), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'stopped', 'completed')",
            name=op.f("ck_diagnosis_sessions_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diagnosis_sessions")),
    )
    op.create_index(
        op.f("ix_diagnosis_sessions_space_id"),
        "diagnosis_sessions",
        ["space_id"],
        unique=False,
    )
    op.create_index(
        "ix_diagnosis_sessions_user_space",
        "diagnosis_sessions",
        ["user_id", "space_id"],
        unique=False,
    )
    op.create_index(
        "ix_diagnosis_sessions_user_stage_status",
        "diagnosis_sessions",
        ["user_id", "stage_tag", "status"],
        unique=False,
    )

    op.create_table(
        "diagnosis_nodes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=True),
        sa.Column("question_type", sa.String(length=32), nullable=True),
        sa.Column("difficulty", sa.Float(), nullable=True),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column(
            "answered", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("is_correct", sa.Boolean(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("predicted_probability", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diagnosis_nodes")),
        sa.UniqueConstraint(
            "session_id",
            "question_id",
            name="uq_diagnosis_nodes_session_question",
        ),
    )
    op.create_index(
        op.f("ix_diagnosis_nodes_session_id"),
        "diagnosis_nodes",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_diagnosis_nodes_session_kp",
        "diagnosis_nodes",
        ["session_id", "knowledge_point_id"],
        unique=False,
    )
    op.create_index(
        "ix_diagnosis_nodes_session_order",
        "diagnosis_nodes",
        ["session_id", "order"],
        unique=False,
    )

    op.create_table(
        "diagnosis_verdicts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("mastery_estimate", sa.Float(), nullable=False),
        sa.Column("uncertainty", sa.Float(), nullable=False),
        sa.Column("level", sa.String(length=24), nullable=False),
        sa.Column(
            "is_provisional", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "level IN ('likely_mastered', 'likely_unmastered', 'unsure')",
            name=op.f("ck_diagnosis_verdicts_level"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diagnosis_verdicts")),
    )
    op.create_index(
        "ix_diagnosis_verdicts_session",
        "diagnosis_verdicts",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_diagnosis_verdicts_session_kp",
        "diagnosis_verdicts",
        ["session_id", "knowledge_point_id"],
        unique=False,
    )

    # -- planning: 考试日期（6.2.1 / 6.2.3） --------------------------------
    op.create_table(
        "exam_dates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(length=64), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "schema_version",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("space_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exam_dates")),
        sa.UniqueConstraint(
            "space_id",
            "user_id",
            "subject",
            "exam_date",
            name="uq_exam_dates_space_user_subject_date",
        ),
    )
    op.create_index(
        op.f("ix_exam_dates_space_id"), "exam_dates", ["space_id"], unique=False
    )
    op.create_index(
        "ix_exam_dates_space_user_date",
        "exam_dates",
        ["space_id", "user_id", "exam_date"],
        unique=False,
    )
    op.create_index(
        op.f("ix_exam_dates_user_id"), "exam_dates", ["user_id"], unique=False
    )

    # -- planning: capacity_ledger 6.2.3 时间账本 + 幂等列 ------------------
    # ``server_default`` 不是装饰：SQLite 的 ADD COLUMN 要求 NOT NULL 列带
    # 非 NULL 默认值，PostgreSQL 靠它回填存量行。默认值与模型的 python
    # default 一致（daily_minutes=60、last_batch={}）。
    op.add_column(
        "capacity_ledger",
        sa.Column(
            "daily_minutes", sa.Integer(), server_default=sa.text("60"), nullable=False
        ),
    )
    op.add_column(
        "capacity_ledger", sa.Column("weighted_avg_sec", sa.Float(), nullable=True)
    )
    op.add_column(
        "capacity_ledger", sa.Column("completion_factor", sa.Float(), nullable=True)
    )
    op.add_column(
        "capacity_ledger",
        sa.Column("last_request_key", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "capacity_ledger",
        sa.Column(
            "last_batch", JSONB, server_default=sa.text("'{}'"), nullable=False
        ),
    )


def downgrade() -> None:
    # ``capacity_ledger`` 新列：与 upgrade 相反顺序（后加的列无依赖，直接删）。
    op.drop_column("capacity_ledger", "last_batch")
    op.drop_column("capacity_ledger", "last_request_key")
    op.drop_column("capacity_ledger", "completion_factor")
    op.drop_column("capacity_ledger", "weighted_avg_sec")
    op.drop_column("capacity_ledger", "daily_minutes")

    # 新表：索引 → 表，逆序回滚（``capacity_ledger`` 本体保留）。
    op.drop_index("ix_user_prior_signals_user_kp", table_name="user_prior_signals")
    op.drop_table("user_prior_signals")

    op.drop_index(op.f("ix_exam_dates_user_id"), table_name="exam_dates")
    op.drop_index("ix_exam_dates_space_user_date", table_name="exam_dates")
    op.drop_index(op.f("ix_exam_dates_space_id"), table_name="exam_dates")
    op.drop_table("exam_dates")

    op.drop_index("ix_diagnosis_verdicts_session_kp", table_name="diagnosis_verdicts")
    op.drop_index("ix_diagnosis_verdicts_session", table_name="diagnosis_verdicts")
    op.drop_table("diagnosis_verdicts")

    op.drop_index(
        "ix_diagnosis_sessions_user_stage_status", table_name="diagnosis_sessions"
    )
    op.drop_index("ix_diagnosis_sessions_user_space", table_name="diagnosis_sessions")
    op.drop_index(
        op.f("ix_diagnosis_sessions_space_id"), table_name="diagnosis_sessions"
    )
    op.drop_table("diagnosis_sessions")

    op.drop_index(
        "ix_diagnosis_nodes_session_order", table_name="diagnosis_nodes"
    )
    op.drop_index("ix_diagnosis_nodes_session_kp", table_name="diagnosis_nodes")
    op.drop_index(op.f("ix_diagnosis_nodes_session_id"), table_name="diagnosis_nodes")
    op.drop_table("diagnosis_nodes")


__all__ = [
    "ADDED_LEDGER_COLUMNS",
    "CREATED_TABLES",
    "down_revision",
    "downgrade",
    "revision",
    "upgrade",
]