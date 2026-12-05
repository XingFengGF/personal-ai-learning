-- 900_rollback.sql —— 002 的回滚：按依赖逆序拆掉 002 建的所有对象。
--
-- 扩展（vector / pg_trgm）**不删**：它们是共享的数据库级资产，别的 schema 或
-- 后续 V2 可能已经在用；回滚一次业务迁移不该顺手拆掉。若确需清理，单独执行
-- DROP EXTENSION。
--
-- 索引用 IF EXISTS；函数用 IF EXISTS；触发器先于函数删除。

DROP TRIGGER IF EXISTS trg_public_questions_no_delete ON questions;
DROP TRIGGER IF EXISTS trg_public_questions_guard ON questions;
DROP FUNCTION IF EXISTS guard_public_questions();

DROP TRIGGER IF EXISTS trg_attempt_question_scope ON attempt_events;
DROP FUNCTION IF EXISTS validate_question_scope();

DROP TRIGGER IF EXISTS trg_attempt_membership ON attempt_events;
DROP FUNCTION IF EXISTS validate_space_id();

ALTER TABLE attempt_events DROP CONSTRAINT IF EXISTS fk_attempt_events_space_membership;
ALTER TABLE attempt_events DROP CONSTRAINT IF EXISTS fk_attempt_events_user;
ALTER TABLE user_knowledge_states DROP CONSTRAINT IF EXISTS fk_user_knowledge_states_user;
ALTER TABLE goals DROP CONSTRAINT IF EXISTS fk_goals_space_membership;

DROP INDEX IF EXISTS ix_pg_attempt_events_space_user_created;
DROP INDEX IF EXISTS ix_pg_questions_stem_trgm;
DROP INDEX IF EXISTS ix_pg_source_documents_name_trgm;
DROP INDEX IF EXISTS ix_pg_knowledge_chunks_content_trgm;

-- COMMENT ON COLUMN 的回滚：置空而不是删列。
COMMENT ON COLUMN knowledge_chunks.embedding IS NULL;