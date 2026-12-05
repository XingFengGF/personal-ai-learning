-- 002_foreign_keys.sql —— 数据库纵深约束（项目书 8.2「数据库纵深约束」）
--
-- 为什么不是全部写在 001 里：这些约束依赖 PostgreSQL 的复合外键与
-- `space_memberships` 的 (space_id, user_id) 主键；SQLite 不能建复合外键、
-- 也不能建触发器，放在 __init__/001 会让测试库建表路径变脏。故单独一个
-- revision，SQLite 下整段 no-op。
--
-- 与项目书 DDL 的差异（诚实标注）：
--   项目书写 `goals(space_id, owner_user_id) -> space_memberships`，实现里
--   `goals` 的列名是 `user_id`（app/modules/planning/models.py）。语义相同，
--   这里按实现的列名落约束，避免迁移在真实表上直接报错。
--
-- 全部用 `DO $$ ... $$` + `pg_constraint` 探测，保证可重复执行（重放/回滚后
-- 再升级不会 duplicate_object）。

-- 作答事件必须属于一个真实存在的成员关系：space_id + user_id 复合外键。
-- 注意：成员退出只把 status 改成 'left'，不删行，所以历史事件不会被这条
-- 外键挡住（项目书 8.2「成员退出与降级」）。
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_attempt_events_space_membership'
    ) THEN
        ALTER TABLE attempt_events
            ADD CONSTRAINT fk_attempt_events_space_membership
            FOREIGN KEY (space_id, user_id)
            REFERENCES space_memberships (space_id, user_id)
            ON DELETE RESTRICT ON UPDATE CASCADE;
    END IF;
END
$$;

-- 作答事件的 user_id 指向账号表；同理用于 user_knowledge_states。
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_attempt_events_user'
    ) THEN
        ALTER TABLE attempt_events
            ADD CONSTRAINT fk_attempt_events_user
            FOREIGN KEY (user_id) REFERENCES users (id)
            ON DELETE RESTRICT ON UPDATE CASCADE;
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_user_knowledge_states_user'
    ) THEN
        ALTER TABLE user_knowledge_states
            ADD CONSTRAINT fk_user_knowledge_states_user
            FOREIGN KEY (user_id) REFERENCES users (id)
            ON DELETE CASCADE ON UPDATE CASCADE;
    END IF;
END
$$;

-- space 场景数据的成员约束：目标/计划/任务的所有者必须是该 space 成员。
-- 只给 goals 落（项目书 8.2 的示例表），plans/tasks 通过 goal 归属传递。
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_goals_space_membership'
    ) THEN
        ALTER TABLE goals
            ADD CONSTRAINT fk_goals_space_membership
            FOREIGN KEY (space_id, user_id)
            REFERENCES space_memberships (space_id, user_id)
            ON DELETE RESTRICT ON UPDATE CASCADE;
    END IF;
END
$$;