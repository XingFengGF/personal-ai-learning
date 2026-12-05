-- 001_extensions.sql —— PostgreSQL 扩展（项目书 7.3 检索、8.4 图谱、12.3 数据域）
--
-- 目标库镜像：pgvector/pgvector:pg16（见仓库根 docker-compose.yml）。
-- 扩展不可用时**不阻断迁移**：V1 的检索是关键词 + 结构化过滤，pgvector 只在 V2
-- 语义检索启用时才是硬依赖。缺少扩展会留下 NOTICE，docker-compose 与
-- docs/VERIFICATION.md 都记录了补齐方式。
--
-- 幂等：CREATE EXTENSION IF NOT EXISTS，重复执行安全。

DO $$
BEGIN
    EXECUTE 'CREATE EXTENSION IF NOT EXISTS vector';
EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'pgvector 不可用，已跳过：%（V2 语义检索前必须补齐镜像）', SQLERRM;
END
$$;

DO $$
BEGIN
    EXECUTE 'CREATE EXTENSION IF NOT EXISTS pg_trgm';
EXCEPTION
    WHEN OTHERS THEN
        RAISE NOTICE 'pg_trgm 不可用，已跳过 trigram 索引：%', SQLERRM;
END
$$;