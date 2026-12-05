# Redis 接线与 pgvector 真列/HNSW 迁移

本文覆盖两件事：

1. **Redis 真正接线**：`app/adapters/redis_store.py` + `platform` kill-switch 的
   可选跨进程镜像；
2. **pgvector V2 物理结构就位**：Alembic revision
   `003_pgvector_embedding_vec` 给 `knowledge_chunks` 加 `halfvec(1024)` 真列与
   HNSW 索引。

> 本机（开发机）没有 PostgreSQL / Redis / Docker，因此本文所有「真实服务」步骤
> 都是**待在有 PG / Redis 的机器上执行**的验证清单，仓库内只验证了
> SQLite/no-op 路径、离线 `--sql` 渲染与单测。未实测项在文末单列。

---

## 1. Redis 接线

### 1.1 组件

| 组件 | 位置 | 说明 |
| --- | --- | --- |
| `RedisUnavailable` | `app/adapters/redis_store.py` | Redis 不可达 / 客户端未安装 / 操作失败统一异常；业务层捕获后降级 |
| `RedisKV` | 同上 | `redis.asyncio` 薄封装：`get/set/delete/incr/expire`、最小 `pipeline`、`health()`；**惰性连接**（构造零 I/O，首次操作才 `from_url` + 建池） |
| `InMemoryKV` | 同上 | 同接口进程内实现，语义对齐 Redis（`set(ex=)` 过期、原子 `incr`、流水线按入队顺序执行） |
| `build_kv(settings)` | 同上 | 应用启动唯一工厂：URL 为空 → `InMemoryKV`；有值 → `RedisKV` 并 `health()` 探测一次，失败 `logger.warning` 后降级 |
| `encode_bool` / `decode_bool` | 同上 | `"1"/"0"` 文本与布尔互转；`decode_bool` 对未知值返回 `None`（表示「Redis 没给确定答案」，继续回落） |

依赖：`backend/pyproject.toml` 的主依赖新增 `redis>=5,<7`（`uv sync` 已装
`redis 6.4.0`）。但**代码不 import 顶层 `redis`**，只在默认客户端工厂里
`importlib.import_module("redis.asyncio")`；没装包时 `import app.adapters.redis_store`
仍然成功，只有第一次真正连接才会抛 `RedisUnavailable` 并触发降级。

### 1.2 接线点（只碰 platform，未动 tutor）

- `app/modules/platform/module.py`
  - startup：`kv = await build_kv(ctx.settings)`，注入
    `DefaultToolExecutor(..., kv=kv)`；
  - shutdown：对注册服务调用可选的 `aclose()`，释放 Redis 连接池。
- `app/modules/platform/tool_executor.py`（仅 kill-switch 部分）
  - `set_killswitch`：内存 → **Redis 镜像** → `config_registry` 三处写；镜像失败
    只 `logger.warning`，不影响开关翻转与审计；
  - `invoke`：读开关前先 `_prefetch_redis_killswitches()`，把本次可能命中的
    `killswitch.all_writes` / `killswitch.tool.<tool>` /
    `killswitch.agent.<agent>` / `killswitch.space.<space>` 拉到本地；
  - `is_killed`：判定顺序 **Redis 镜像 → 进程内存 → `config_registry`**；任一层
    为 `True` 即拦截（Redis 只能「增加」拦截，不会掩盖内存/DB 里已打开的开关）；
  - `killswitch_state`：新增 `redis_enabled` / `redis_mirror` 两个只读字段，原有
    `global_all_writes` / `memory_overrides` / `config` 不变。注意 `redis_enabled`
    表示「已注入镜像层」：`APP_REDIS_URL` 为空或探测失败时 `build_kv` 返回
    `InMemoryKV`，该字段也是 `True`（此时镜像就是进程内存，行为与未接线一致）。
- `app/modules/tutor/circuit.py` **未改**：它已有自己的 Redis 熔断存储，遵循
  「一个模块一个实现」的现状。

### 1.3 降级语义

| 场景 | 行为 |
| --- | --- |
| `APP_REDIS_URL` 为空 | `build_kv` 返回 `InMemoryKV`，**不发任何网络请求**；kill-switch 行为与接线前完全一致（内存 + `config_registry`） |
| URL 有值、Redis 连不上 / 进程启动时探测失败 | `health()` 返回 `False` → `logger.warning("…已降级为进程内 KV…")` → 启动继续，功能降级为单进程 |
| 运行中 Redis 掉线 | 每次操作抛 `RedisUnavailable`：`invoke` 的预读跳过（回落内存/DB）、镜像写入只 warning；四级 kill switch 语义不变 |
| 未安装 `redis` 包 | 模块可 import；第一次连接失败 → `RedisUnavailable` → 同「连不上」 |
| 多 worker | Redis 镜像让 kill-switch 跨进程可见（A 进程翻转，B 进程下一次 `invoke` 即可读到）；无 Redis 时退回原单进程语义 |

关键约束：**Redis 是加速/共享层，不是事实来源**。任何 Redis 异常都不会阻断启动、
工具调用、开关写入或审计。

### 1.4 配置

```bash
# backend/.env 或部署环境
APP_REDIS_URL=redis://:<password>@127.0.0.1:6379/0
```

- 日志里的 URL 会经 `safe_url()` 打码（密码替换为 `***`）。
- kill-switch 键：`killswitch.all_writes`、`killswitch.tool.<name>`、
  `killswitch.agent.<name>`、`killswitch.space.<uuid>`，值为 `"1"` / `"0"`，
  **不设 TTL**（开关是状态，不是缓存；如需清理请显式 `DEL`）。
- 多个环境共用一个 Redis 时，请使用独立 db index 或部署级隔离。

### 1.5 验证（本机已做，离线）

```bash
cd backend
uv run pytest tests/modules/test_redis_vector.py -q
uv run python -m scripts.check_boundaries
uv run python -c "
import asyncio
from app.adapters.redis_store import build_kv, InMemoryKV
kv = asyncio.run(build_kv(None))
print(type(kv).__name__, asyncio.run(kv.health()))
print(isinstance(kv, InMemoryKV))
"
```

有真实 Redis 的机器（未实测）：

```bash
docker run --rm -p 6379:6379 redis:7-alpine
APP_REDIS_URL=redis://127.0.0.1:6379/0 uv run uvicorn app.main:create_app --factory --port 8000
# 另开一个进程翻转全局开关，再在第一个进程调用工具，应用日志应无异常
redis-cli SET killswitch.all_writes 1
redis-cli KEYS 'killswitch.*'
```

---

## 2. pgvector 真列 + HNSW

### 2.1 迁移链

```
(none) → 6551151e80a5 (initial schema)
       → 002_postgres_hardening
       → 003_pgvector_embedding_vec   ← head
```

`003` 的 `down_revision = "002_postgres_hardening"`，`uv run alembic heads` 显示
唯一 head。文件：`backend/alembic/versions/003_pgvector_embedding_vec.py`。

### 2.2 DDL 行为

- **SQLite（测试 / 本地 dev）**：整个 revision no-op，只打 debug 日志；`upgrade head`
  仍成功，不新增表/列（已验证）。
- **PostgreSQL**：
  1. `DO` 块内 `CREATE EXTENSION IF NOT EXISTS vector`；扩展缺失只 `RAISE NOTICE`，
     不失败（与 `002` 的 001_extensions 处理一致）；
  2. `ALTER TABLE knowledge_chunks ADD COLUMN IF NOT EXISTS embedding_vec
     halfvec(1024)`（**可空**，V1 不写不读）；
  3. `CREATE INDEX IF NOT EXISTS ix_pg_knowledge_chunks_embedding_vec_hnsw
     ON knowledge_chunks USING hnsw (embedding_vec halfvec_cosine_ops)
     WITH (m = 16, ef_construction = 128)`；
     该名字与 `006_indexes.sql` 的 V2 注释、`003_…py` 的 `INDEX_NAME` 三处一致
     （历史注释里曾写作 `ix_knowledge_chunks_embedding_hnsw`，已统一）；
  4. 列/索引语句同样用 `pg_type` 探测 `halfvec`，pgvector 缺席时只 NOTICE。
- **V1 口径不变**：检索仍是 JSONB `embedding` + Python 余弦 + 结构化过滤；
  `embedding_vec` 是 V2 切换列。
- 索引前缀 `ix_pg_` + `alembic/env.py` 的 `PG_ONLY_COLUMNS` 登记
  （`knowledge_chunks.embedding_vec`）：避免以后
  `alembic revision --autogenerate` 把 PG 专属对象当成「模型里已删除」而生成
  `drop_index` / `drop_column`。

### 2.3 在有 PG 的机器上验证（未实测）

```bash
cd backend
export APP_DATABASE_URL='postgresql+asyncpg://user:pass@localhost:5432/appdb'
uv run alembic upgrade head

psql "$PG_URL" -c '\d+ knowledge_chunks'
# 期望：embedding jsonb（V1 保留）+ embedding_vec halfvec(1024)
#       + ix_pg_knowledge_chunks_embedding_vec_hnsw hnsw (embedding_vec halfvec_cosine_ops)

psql "$PG_URL" -c "SELECT extname FROM pg_extension WHERE extname = 'vector';"
```

回填 V2 列（**先回填再切读路径**；大表分批做，观察 `maintenance_work_mem`）：

```sql
UPDATE knowledge_chunks
   SET embedding_vec = embedding::text::halfvec(1024)
 WHERE embedding IS NOT NULL
   AND embedding_vec IS NULL;      -- 生产建议加 LIMIT / 按 id 区间分批

ANALYZE knowledge_chunks;
```

确认 HNSW 被选中（空表/小表 planner 可能仍走 seq scan，`enable_seqscan=off`
只为证明索引可用）：

```sql
SET enable_seqscan = off;
EXPLAIN (ANALYZE, BUFFERS)
SELECT id
  FROM knowledge_chunks
 WHERE space_id = '...'::uuid
 ORDER BY embedding_vec <=> '[0.1,0.2,...]'::halfvec(1024)
 LIMIT 10;
-- 期望出现 Index Scan using ix_pg_knowledge_chunks_embedding_vec_hnsw
```

V2 查询必须保留 `space_id` 过滤（多租户）；数据量再大时考虑按 space 的部分索引
或先过滤再排序。

### 2.4 成本 / 体积（估算，未实测）

- JSONB float 数组：1024 维每个 float 文本约 19–20 字节 + 逗号 ≈ **20 KB/行**
  （TOAST 压缩后仍远大于二进制）。
- `halfvec(1024)`：2 字节/维 = **约 2 KB/行**（含头部），≈ 10× 缩小。
- HNSW 索引（`m=16`）：索引内保存向量副本 + 图链接，量级 **2–3 KB/行**。
- 合计：`embedding_vec` + HNSW ≈ **4–5 KB/行**；100 万 chunk ≈ 2 GB 列 +
  2.5–3 GB 索引，总计约 5 GB（对比 V1 JSONB 的 ~20 GB）。
- 构建：`ef_construction=128` 建索引内存约需 `maintenance_work_mem ≥ 1–2 GB`
  （百万级），构建时间量级为十分钟级（依机器而定）；写入路径在切换期需同时写
  JSONB 与 `embedding_vec`，切换完成后再停写旧列。

### 2.5 回滚

```bash
uv run alembic downgrade 002_postgres_hardening
```

- 按依赖逆序：`DROP INDEX IF EXISTS ix_pg_knowledge_chunks_embedding_vec_hnsw`
  → `ALTER TABLE knowledge_chunks DROP COLUMN IF EXISTS embedding_vec`。
- **不删 `vector` 扩展**（数据库级共享资产，可能被其他 schema/表使用）。
- 数据影响：只丢 `embedding_vec`（V2 派生数据）；JSONB `embedding` 与业务表不受
  影响，回滚后 V1 读路径照常工作。
- 若已经切到 V2 读路径，**先回退代码再执行 downgrade**。

### 2.6 本机已验证 / 未实测

已验证（SQLite + 离线渲染 + 单测，见 `tests/modules/test_redis_vector.py`）：

- `alembic heads` 唯一 head；`003.down_revision == 002_postgres_hardening` 链完整；
- `APP_DATABASE_URL=postgresql+asyncpg://… uv run alembic upgrade head --sql`
  渲染出 `halfvec(1024)` / `USING hnsw` / `halfvec_cosine_ops` /
  `WITH (m = 16, ef_construction = 128)` / `CREATE EXTENSION IF NOT EXISTS vector`；
- 同一 `--sql` 反向渲染只含一条 `DROP COLUMN` + 索引 drop，**不含** `DROP EXTENSION`；
- `sqlite+aiosqlite` 下 `upgrade head` 成功，`knowledge_chunks` 只有 JSONB
  `embedding`，没有 `embedding_vec`。

未实测（需真实 PG / Redis）：

- 真实 PG 上 `upgrade head`（扩展存在 / 不存在两种）与 `\d+`、HNSW 的 `EXPLAIN`
  计划、回填耗时与索引体积；
- 真实 Redis 的连接、`killswitch.*` 双写、多 worker 传播、连接池关闭；
- 回填双写期应用层写路径（本任务未改 ingestion 业务模块）。