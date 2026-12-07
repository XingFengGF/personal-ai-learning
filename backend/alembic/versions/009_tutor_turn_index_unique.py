"""tutor_turns (session_id, turn_index) 唯一约束

Revision ID: 009_tutor_turn_index_unique
Revises: 008_tutor_turn_degraded
Create Date: 2026-12-07

背景：``turn_index`` 由 ``max(turn_index) + 1`` 分配（``service.py``）。两个并发
请求读到的最大值相同，就会写出两行同序号，历史顺序从此不确定，而且没有任何
报错（N6a）。

加上唯一约束后，输的那一方会被数据库拒绝，服务层捕获后重新取号重试；正常
（串行）路径行为完全不变。

注意：若某个历史库已经存在重复 ``(session_id, turn_index)``，本迁移会失败——
那是脏数据，必须人工确认后再升级，不能被静默跳过。

运维提示（SQLite）：``batch_alter_table`` 失败时可能留下 ``_alembic_tmp_tutor_turns``
临时表，此时即使清掉重复行，重跑仍会报
``table _alembic_tmp_tutor_turns already exists``；处理办法是先
``DROP TABLE _alembic_tmp_tutor_turns;`` 再重试。当前实现改为**先查重复、再改表**，
正常路径不会留下临时表，异常信息里也直接给出这条提示。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "009_tutor_turn_index_unique"
down_revision: str | None = "008_tutor_turn_degraded"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT = "uq_tutor_turns_session_turn_index"


def _duplicate_slots() -> list[tuple[str, int, int]]:
    """``(session_id, turn_index, count)`` slots that already hold >1 turn."""

    # Offline mode (``alembic upgrade head --sql``) only renders SQL against a
    # MockConnection: there is no database to query, and the constraint DDL is
    # what matters there.
    if op.get_context().as_sql:
        return []
    rows = op.get_bind().exec_driver_sql(
        "SELECT session_id, turn_index, COUNT(*) AS n FROM tutor_turns"
        " GROUP BY session_id, turn_index HAVING COUNT(*) > 1"
        " ORDER BY session_id, turn_index"
    ).fetchall()
    return [(str(row[0]), int(row[1]), int(row[2])) for row in rows]


def upgrade() -> None:
    # Check *before* touching the table: a failed ``batch_alter_table`` would
    # leave ``_alembic_tmp_tutor_turns`` behind on SQLite and block every retry.
    duplicates = _duplicate_slots()
    if duplicates:
        preview = "; ".join(
            f"session={session_id} turn_index={index} 有 {count} 条"
            for session_id, index, count in duplicates[:10]
        )
        more = "" if len(duplicates) <= 10 else f"（共 {len(duplicates)} 组，只列前 10 组）"
        raise RuntimeError(
            "tutor_turns 已有重复的 (session_id, turn_index)，无法建立唯一约束。"
            f"请先人工合并或删除重复回合再重试：{preview}{more}。"
            "若上次失败留下了临时表，先执行 DROP TABLE _alembic_tmp_tutor_turns; 再重试。"
        )
    with op.batch_alter_table("tutor_turns") as batch:
        batch.create_unique_constraint(_CONSTRAINT, ["session_id", "turn_index"])


def downgrade() -> None:
    with op.batch_alter_table("tutor_turns") as batch:
        batch.drop_constraint(_CONSTRAINT, type_="unique")