-- 006_indexes.sql —— pgvector / pg_trgm 与 V2 语义检索预留（项目书 7.3、8.4）
--
-- V1 事实：knowledge_chunks.embedding 是 JSONB（float 数组），可读可写但**不**建
-- 向量索引；检索走关键词（pg_trgm）+ 结构化过滤。这是 DOMAIN_MAP §7.3 的
-- V1 口径，不是遗漏。
--
-- 索引命名约定：本文件建的索引一律 `ix_pg_` 前缀。alembic/env.py 的
-- include_object 会跳过这个前缀，避免 `alembic revision --autogenerate`
-- 把它们当成「模型里没有的索引」反复生成 drop_index。
--
-- V2 升级路径（写死在注释里，避免换人接手时重新推导）：
--   1) CREATE EXTENSION IF NOT EXISTS vector;
--   2) ALTER TABLE knowledge_chunks
--        ADD COLUMN embedding_vec halfvec(1024);
--   3) UPDATE knowledge_chunks SET embedding_vec = embedding::text::halfvec(1024)
--        WHERE embedding IS NOT NULL;
--   4) CREATE INDEX ix_pg_knowledge_chunks_embedding_vec_hnsw
--        ON knowledge_chunks USING hnsw (embedding_vec halfvec_cosine_ops)
--        WITH (m = 16, ef_construction = 128);
--      索引名与 003_pgvector_embedding_vec.py 的 INDEX_NAME 完全一致
--      （`ix_pg_` 前缀 → alembic/env.py 的 include_object 会跳过它）。
--   5) 读路径改为 `ORDER BY embedding_vec <=> $1::halfvec(1024) LIMIT k`。
--   halfvec(1024) 而非 vector(1024)：1024 维下 halfvec 体积减半、HNSW 建索引更快，
--   召回损失对小模型 embedding 可忽略（项目书 7.3「embedding 走云端」）。
--   多租户下必须带 space_id 过滤，V2 用部分索引 + 查询侧强制 space_id。

COMMENT ON COLUMN knowledge_chunks.embedding IS
    'V1: JSONB float array (dialect-neutral, no vector index). '
    'V2: migrate to halfvec(1024) + HNSW (m=16, ef_construction=128); '
    'see backend/migrations/sql/006_indexes.sql for the exact steps.';

-- trigram 索引：V1 关键词检索的主路径（ILIKE / %关键词%）。
-- pg_trgm 缺失时自动跳过（001 只发 NOTICE 不失败）。
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm') THEN
        EXECUTE 'CREATE INDEX IF NOT EXISTS ix_pg_knowledge_chunks_content_trgm '
             || 'ON knowledge_chunks USING gin (content gin_trgm_ops)';
        EXECUTE 'CREATE INDEX IF NOT EXISTS ix_pg_questions_stem_trgm '
             || 'ON questions USING gin (stem gin_trgm_ops)';
        EXECUTE 'CREATE INDEX IF NOT EXISTS ix_pg_source_documents_name_trgm '
             || 'ON source_documents USING gin (name gin_trgm_ops)';
    ELSE
        RAISE NOTICE 'pg_trgm 未安装，跳过 3 个 trigram 索引';
    END IF;
END
$$;

-- 每周自动化巡检（16.3）按 space + user + 时间倒序抽样事件；模型已有
-- (space_id,user_id,question_id,created_at) 索引，这里补一个更窄的倒序索引，
-- 让「最近 N 条事件」不用回表排序。
CREATE INDEX IF NOT EXISTS ix_pg_attempt_events_space_user_created
    ON attempt_events (space_id, user_id, created_at DESC);