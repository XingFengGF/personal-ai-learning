"""postgres hardening

Revision ID: 002_postgres_hardening
Revises: 6551151e80a5
Create Date: 2026-12-04 20:30:00.000000

PostgreSQL 专属加固，**SQLite 下是 no-op**（升级/回滚都只打一条 debug 日志）。

覆盖项目书 8.2 / 8.3 / 12.3：

1. ``001_extensions.sql``        —— pgvector、pg_trgm（缺失不失败）。
2. ``002_foreign_keys.sql``      —— ``attempt_events`` 复合外键
   ``(space_id,user_id) → space_memberships``、``user_id → users``、
   ``user_knowledge_states.user_id → users``、``goals`` 成员外键。
3. ``003_trigger_attempt_membership.sql`` —— ``validate_space_id()`` +
   ``trg_attempt_membership``：写入时必须存在 active membership。
4. ``004_trigger_question_scope.sql``     —— ``validate_question_scope()`` +
   ``trg_attempt_question_scope``：题目必须在 user/stage/space 上下文可见。
5. ``005_trigger_public_question_guard.sql`` —— 公共题身份列冻结、禁止删除。
6. ``006_indexes.sql``           —— trigram 索引、``knowledge_chunks.embedding``
   的 V2 halfvec/HNSW 注释与升级步骤。

为什么单独一个 revision 而不是塞进 001：复合外键依赖
``space_memberships(space_id,user_id)`` 主键，触发器是 plpgsql；SQLite 两者都不
支持，混进 001 会让 `create_all` 的测试路径与迁移路径产生分叉。分开后
``upgrade head`` 在 SQLite 上是「建表 + 空跑」，在 PG 上是「建表 + 加固」。

执行方式：SQL 原文在 ``backend/migrations/sql/``，本文件只负责方言判断与逐条
``op.execute``。这样可以 `psql -f` 手工重放，也能被 review 成 diff。
"""

from __future__ import annotations

import logging
from typing import Sequence, Union

from alembic import op

from migrations import down_path, iter_statements, sql_path

logger = logging.getLogger("alembic.migrations")

# revision identifiers, used by Alembic.
revision: str = "002_postgres_hardening"
down_revision: Union[str, None] = "6551151e80a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: Forward SQL, applied in this order. Each file is idempotent on its own.
FORWARD_FILES: tuple[str, ...] = (
    "001_extensions.sql",
    "002_foreign_keys.sql",
    "003_trigger_attempt_membership.sql",
    "004_trigger_question_scope.sql",
    "005_trigger_public_question_guard.sql",
    "006_indexes.sql",
)

#: Rollback SQL, one file, dependency-reversed.
ROLLBACK_FILE = "900_rollback.sql"


def _is_postgresql() -> bool:
    """True only when the upgrade target is a real PostgreSQL dialect.

    Works in both online and ``--sql`` offline mode: Alembic's offline bind still
    carries the configured dialect. SQLite (tests, dev, migration-smoke) returns
    False and the revision becomes a no-op.
    """

    return op.get_bind().dialect.name == "postgresql"


def _apply(name: str) -> int:
    """Execute every statement of one SQL asset; return the statement count."""

    path = sql_path(name)
    count = 0
    for statement in iter_statements(path):
        op.execute(statement)
        count += 1
    logger.info("已应用 %s（%d 条语句）", name, count)
    return count


def upgrade() -> None:
    if not _is_postgresql():
        logger.debug("跳过 002_postgres_hardening：当前方言非 PostgreSQL")
        return
    for name in FORWARD_FILES:
        _apply(name)


def downgrade() -> None:
    if not _is_postgresql():
        logger.debug("跳过 002_postgres_hardening 回滚：当前方言非 PostgreSQL")
        return
    for statement in iter_statements(down_path(ROLLBACK_FILE)):
        op.execute(statement)
    logger.info("已回滚 002_postgres_hardening")