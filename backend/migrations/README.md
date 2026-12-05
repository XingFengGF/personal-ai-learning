# `backend/migrations/` —— PostgreSQL 专属 DDL

这里放**只有 PostgreSQL 才需要**的数据库对象。SQLite（测试、本地开发、CI 迁移冒烟）
不执行这些 SQL：`alembic/versions/002_postgres_hardening.py` 先判断方言，
非 PostgreSQL 直接 no-op。

## 为什么不在 Alembic 里写 Python 字符串

1. **可 review**：SQL 是 SQL，diff 一眼能看出改了哪个约束；
2. **可手工重放**：DBA 可以 `psql -f migrations/sql/003_trigger_attempt_membership.sql`
   在故障现场补对象，不必跑 Alembic；
3. **可测**：`migrations/__init__.py` 的 `split_statements()` 处理了 PG 的词法细节
   （单引号、双引号标识符、`--` 行注释、`/* */` 块注释、`$$` / `$tag$` 美元引用），
   不靠 `sql.split(";")` 这种会在触发器函数体里劈开语句的土办法。

## 文件顺序

| 文件 | 内容 | 项目书 |
|---|---|---|
| `001_extensions.sql` | `CREATE EXTENSION IF NOT EXISTS vector` / `pg_trgm`（缺失只 NOTICE，不失败） | 7.3、8.4 |
| `002_foreign_keys.sql` | `attempt_events` 复合外键 `(space_id,user_id) → space_memberships`、`user_id → users`、`user_knowledge_states.user_id → users`、`goals` 成员外键 | 8.2 |
| `003_trigger_attempt_membership.sql` | `validate_space_id()` + `trg_attempt_membership`：写事件必须有 active membership | 8.2、16.3 |
| `004_trigger_question_scope.sql` | `validate_question_scope()` + `trg_attempt_question_scope`：题目必须在 user/stage/space 上下文可见 | 8.2 |
| `005_trigger_public_question_guard.sql` | `guard_public_questions()`：公共题身份列冻结 + 禁止 DELETE（可用 GUC 逃生阀） | 16.3 |
| `006_indexes.sql` | trigram 索引、`knowledge_chunks.embedding` 的 V2 `halfvec(1024)` + HNSW 升级注释 | 7.3、8.4 |
| `down/900_rollback.sql` | 逆序删除上述对象（**不删**扩展） | — |

## 约定

- **幂等**：每个文件都能重复执行（`IF NOT EXISTS` / `DO $$ ... pg_constraint` /
  `DROP TRIGGER IF EXISTS` 后重建）。
- **索引前缀 `ix_pg_`**：`alembic/env.py` 的 `include_object` 会跳过这个前缀，
  避免 `alembic revision --autogenerate` 把它们当成"模型里没有的索引"而反复生成 drop。
- **不在 PG 上无脑回滚**：`downgrade` 会删触发器函数与复合外键，业务数据本身不动；
  扩展保留（可能是别的 schema 在用）。

## 验证

本机没有 Docker，未在真实 PostgreSQL 上执行过；已做的检查：

```bash
# 1) 语法结构可渲染（离线模式，不需要连库）
cd backend
APP_DATABASE_URL="postgresql+asyncpg://u:p@localhost:5432/db" \
  uv run alembic upgrade head --sql > /tmp/pg_ddl.sql
# 观察输出里包含 CREATE EXTENSION / 复合外键 / 三个触发器函数 / ix_pg_* 索引

# 2) SQLite 下必须是 no-op（CI migration-smoke 覆盖）
APP_DATABASE_URL="sqlite+aiosqlite:///./_mig.db" uv run alembic upgrade head

# 3) 真实 PG（在用户自己的环境）
docker compose run --rm backend alembic upgrade head
```

负例（PG 上应失败）：

```sql
-- 非成员写事件 → ERROR: attempt_events 需要 active space membership
INSERT INTO attempt_events (attempt_id, space_id, user_id, question_id, ...)
VALUES (gen_random_uuid(), '<unknown-space>', '<unknown-user>', '<q>', ...);

-- 删公共题 → ERROR: 公共题不允许删除
DELETE FROM questions WHERE scope = 'public';

-- 把公共题改成 space 题 → ERROR: 公共题的身份/归属列只读
UPDATE questions SET scope = 'space', space_id = '<some-space>' WHERE scope = 'public';
```