"""pgvector V2: ``knowledge_chunks.embedding_vec halfvec(1024)`` + HNSW

Revision ID: 003_pgvector_embedding_vec
Revises: 002_postgres_hardening
Create Date: 2026-12-04 21:00:00.000000

背景（项目书 7.3 / 8.4，``migrations/sql/006_indexes.sql`` 的 V2 注释）
---------------------------------------------------------------------
V1 的向量检索**不是** pgvector：``knowledge_chunks.embedding`` 是可移植的 JSONB
float 数组，读路径是「结构化过滤 + Python 余弦」，能跑但没有索引、全表扫描。
本 revision 把 V2 要用的真列与索引**提前建好**（列可空，不影响写路径）：

* ``embedding_vec halfvec(1024)`` —— 可空，V1 不写、不读；
* ``ix_pg_knowledge_chunks_embedding_vec_hnsw`` ——
  ``USING hnsw (embedding_vec halfvec_cosine_ops) WITH (m=16, ef_construction=128)``；
* 扩展 ``vector`` 只 ``CREATE EXTENSION IF NOT EXISTS``，缺装时 NOTICE 后跳过
  列与索引（与 002 的 pgvector/pg_trgm 处理一致，绝不阻断迁移）。

**V1 仍然走 JSONB ``embedding`` + Python 余弦**；``embedding_vec`` 是 V2 的切换
列。切换步骤（发布 V2 读路径之前执行回填）：

.. code-block:: sql

    UPDATE knowledge_chunks
       SET embedding_vec = embedding::text::halfvec(1024)
     WHERE embedding IS NOT NULL
       AND embedding_vec IS NULL;

    ANALYZE knowledge_chunks;

回填完成后再把检索改成 ``ORDER BY embedding_vec <=> $1::halfvec(1024) LIMIT k``
（多租户下必须同时带 ``space_id`` 过滤；数据量更大时改成「partial index per
space」或先按 space 过滤再排序）。回填与索引构建都是**在线**操作：本 revision
只建空列 + 索引，大表回填应分批 ``UPDATE ... LIMIT`` 并观察 ``maintenance_work_mem``。

关于 ``ix_pg_`` 前缀：``alembic/env.py`` 的 ``include_object`` 会跳过这个前缀
的索引，避免 ``--autogenerate`` 把库里存在、``Base.metadata`` 里没有的索引
当成「多余索引」反复生成 drop_index。列 ``embedding_vec`` 同理，在
``PG_ONLY_COLUMNS`` 里登记。

SQLite（测试、本地 dev）：整个 revision 是 no-op（只打 debug 日志），
``upgrade head`` 不新增列/表，``create_all`` 路径不受影响。
"""

from __future__ import annotations

import logging
from typing import Sequence, Union

from alembic import op

logger = logging.getLogger("alembic.migrations")

# revision identifiers, used by Alembic.
revision: str = "003_pgvector_embedding_vec"
down_revision: Union[str, None] = "002_postgres_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: The V2 switch column and its ANN index. ``ix_pg_`` keeps autogenerate quiet.
COLUMN_NAME = "embedding_vec"
INDEX_NAME = "ix_pg_knowledge_chunks_embedding_vec_hnsw"

#: Ensure pgvector. A missing extension is a NOTICE, never an error.
EXTENSION_SQL = """
DO $$
BEGIN
    EXECUTE 'CREATE EXTENSION IF NOT EXISTS vector';
EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'pgvector 不可用，003 跳过 embedding_vec 列与 HNSW 索引';
END
$$"""

#: Add the nullable V2 column only when the ``halfvec`` type really exists.
#: ``RETURN`` inside the DO block skips the rest when pgvector is absent.
COLUMN_SQL = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'halfvec') THEN
        RAISE NOTICE 'halfvec 类型不存在（pgvector 缺失），跳过 knowledge_chunks.embedding_vec';
        RETURN;
    END IF;
    EXECUTE 'ALTER TABLE knowledge_chunks ADD COLUMN IF NOT EXISTS embedding_vec halfvec(1024)';
    EXECUTE 'COMMENT ON COLUMN knowledge_chunks.embedding_vec IS ''V2 semantic search column: halfvec(1024) + HNSW (m=16, ef_construction=128). V1 keeps the JSONB embedding column and Python cosine.''';
END
$$"""

#: HNSW index with the project-book parameters (006_indexes.sql V2 注释).
#: Guarded on ``halfvec`` so a server without pgvector only sees NOTICEs.
INDEX_SQL = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'halfvec') THEN
        RAISE NOTICE 'halfvec 类型不存在（pgvector 缺失），跳过 HNSW 索引';
        RETURN;
    END IF;
    EXECUTE 'CREATE INDEX IF NOT EXISTS ix_pg_knowledge_chunks_embedding_vec_hnsw '
         || 'ON knowledge_chunks USING hnsw (embedding_vec halfvec_cosine_ops) '
         || 'WITH (m = 16, ef_construction = 128)';
END
$$"""

#: Symmetric rollback. The extension is shared database infrastructure (002 also
#: never drops it); only the objects this revision created are removed.
DROP_INDEX_SQL = f"DROP INDEX IF EXISTS {INDEX_NAME}"
DROP_COLUMN_SQL = "ALTER TABLE knowledge_chunks DROP COLUMN IF EXISTS embedding_vec"


def _is_postgresql() -> bool:
    """True only for a real PostgreSQL dialect (online *and* ``--sql`` mode).

    Alembic's offline bind still carries the configured dialect, which is what
    lets the test suite assert the rendered DDL for an asyncpg URL. SQLite (dev,
    tests, migration smoke) returns False and the revision becomes a no-op.
    """

    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgresql():
        logger.debug("跳过 003_pgvector_embedding_vec：当前方言非 PostgreSQL")
        return
    for statement in (EXTENSION_SQL, COLUMN_SQL, INDEX_SQL):
        op.execute(statement)
    logger.info(
        "已创建 %s（halfvec(1024)）与 HNSW 索引 %s", COLUMN_NAME, INDEX_NAME
    )


def downgrade() -> None:
    if not _is_postgresql():
        logger.debug("跳过 003_pgvector_embedding_vec 回滚：当前方言非 PostgreSQL")
        return
    # Index first (it depends on the column), then the column. The extension
    # stays: it is a shared, database-level asset.
    for statement in (DROP_INDEX_SQL, DROP_COLUMN_SQL):
        op.execute(statement)
    logger.info("已回滚 003_pgvector_embedding_vec：索引与列已删除")


__all__ = [
    "COLUMN_NAME",
    "INDEX_NAME",
    "down_revision",
    "downgrade",
    "revision",
    "upgrade",
]