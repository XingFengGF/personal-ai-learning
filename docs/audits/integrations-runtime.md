# 集成审计：Redis+pgvector、云解析适配器、AI 配置与模型发现的运行时真实性

- 审计日期：2026-12-04
- 审计对象：`backend/app/adapters/redis_store.py`、`backend/app/modules/platform/{module,tool_executor}.py`、`backend/alembic/versions/003_pgvector_embedding_vec.py`、`backend/app/adapters/parse/**`、`backend/app/modules/ingestion/pipeline.py`、`backend/app/modules/tutor/{api,schemas,llm_client,module}.py`、`frontend/src/modules/settings/**`
- 审计问题：**这三套集成是真接线（startup 注入 / 请求可观测 / 数据可落库），还是只有文件与注释？**
- **只读声明**：未修改任何源码 / 测试 / 配置，未部署、未联网、未装包。唯一写入的仓库文件是本报告 `docs/audits/integrations-runtime.md`；其他文件仅被读取，运行期产生的只有 `__pycache__` 与系统临时目录产物。
- 中间产物：4 个探针脚本、1 份离线迁移 SQL 渲染、若干临时 SQLite 库，全部写在 `%TEMP%` 下（不在仓库内），路径见附录 A。
- 执行环境：`E:\个人ai学习与成长系统项目\backend`，全部命令用 `uv run --offline`（uv 0.11.32 / Python 3.12.10 / 仓库自带 `.venv`）。

---

## 0. 结论摘要（先看这一节）

| 能力 | 调用链起点 → 终点 | 运行时证据 | 生效？ | 缺口 |
|---|---|---|---|---|
| Redis kill-switch 镜像 | `platform/module.py:60 build_kv` → `DefaultToolExecutor(kv=…)` `module.py:62-69` → `invoke` 前 `_prefetch_redis_killswitches` `tool_executor.py:415` → 四级判定 `is_killed` `tool_executor.py:332-349` | 真实 lifespan 下 `executor._kv = app.adapters.redis_store.InMemoryKV`、`redis_enabled=True`（§1.2-A）；`set_killswitch` 后 KV 快照 `{'killswitch.tool.demo.echo': '1'}`；第二个 worker 首调用被拦 `error_code='killswitch'`，被管工具执行 **0 次**（§1.2-C） | **✅ 真接线** | 生产零工具/零 `tool_policies` 种子（§5）；`redis_enabled` 语义易误读（L4）；space 级开关仍写 global 行（L5） |
| Redis 依赖与降级 | `pyproject.toml:19` / `uv.lock:885` → `build_kv` `redis_store.py:527-553` | `redis 6.4.0` 已锁且已安装；空 URL → `InMemoryKV`；`ping=False` → `InMemoryKV`（§1.2-A） | **✅ 已锁依赖，缺 Redis 不阻断启动** | compose 有真 Redis（`docker-compose.yml:42,80`）；单机若只留空 URL 则镜像只在进程内 |
| pgvector 列 + HNSW 索引 | `alembic upgrade head` → `003_pgvector_embedding_vec` `003_…py:121-129` | `alembic heads` = `003_pgvector_embedding_vec`（§2.1）；Postgres 离线 SQL 渲染出 `CREATE EXTENSION vector`、`ADD COLUMN embedding_vec halfvec(1024)`、`USING hnsw … WITH (m=16, ef_construction=128)`（§2.2） | **⚠️ 已建但未消费**：`grep embedding_vec app/` **0 命中**，检索仍 JSONB + Python 余弦（§2.3） | **V2 半成品**：列/索引在库里，读写路径完全没接（M1）；检索仍是全表 + 内存余弦 |
| SQLite 安全性 | `003._is_postgresql()` `003_…py:110-124` | SQLite `upgrade head` 后 `PRAGMA table_info(knowledge_chunks)` **无** `embedding_vec`，`alembic_version='003_pgvector_embedding_vec'`（§2.4） | **✅ no-op 成立** | — |
| 云解析 HTTP 适配器 | `DocumentPipeline.parse` `pipeline.py:502` → `process_task` `:401` → `_step_submit` `:534` → `registry.resolve` `registry.py:80` → `HttpJsonParseProvider.submit` `http_json.py:228` → `_send` `:542` → 惰性 `httpx.Client` `:682-698`；回程 `_step_poll` `pipeline.py:704` → `provider.poll` `http_json.py:276` → `parse_tasks` 落库 `pipeline.py:690,701` | `httpx.MockTransport` 全链路：`ParsedDocument.channel_used='edu_mark_agent'`、`external_task_id='ext-task-42'`、`cost_credits=1.25`、`pii_scrubbed=True`；`parse_tasks` 行 `status='succeeded'`、`external_task_id='ext-task-42'`、`cost_credits=1.25`（§3.2-C） | **✅ 适配器与落库都是真的** | 四通道默认 `enabled=false/live=false`（默认 0 请求，符合设计）；**只接受已脱敏文本**，PDF/图片二进制直传未启用（M3） |
| 云解析默认零请求 | `registry.resolve` `registry.py:86` / `http_json._require_live` `http_json.py:383-394` | 默认配置 `resolve('edu_mark_agent') → ProviderDisabled('disabled')`，工厂 0 次、HTTP 0 次；`live=false` 时 `submit → ProviderDisabled('not_live')`，HTTP 仍 0 次（§3.2-A/B） | **✅ 结构性拦截**（非注释承诺） | 4 个 channel 在 `defaults.json:140,171,202,233` 全是 `enabled:false` |
| PII 先于适配器 | `_step_submit` 内 `self._gate.scrub(...)` `pipeline.py:604` → 组 `ParseSource(text=egress_text)` `:636-647` → `provider.submit` `:656` | 抓到的出站 body 为 `{"content":"<PII_PERSON_1>的学习笔记：光合作用。",…}`——原文「张三」没有出网（§3.2-C）；`scrubber.scrub` 调用 1 次 | **✅ 顺序正确** | `poll` 侧不做还原（设计如此），还原在 `_load_parsed` |
| AI 模型发现 | `GET /api/v1/tutor/llm/models` `api.py:467` → `_models_catalog` `:152-191` → `LLMClient.list_models` / 一次性 `LLMGatewayAdapter` | monkeypatch `LLMGatewayAdapter.list_models` 返回 2 个模型 → `200 available=true models=[tutor_main, tutor_lite] default_model='tutor_main'`，响应体**不含 Key**（只有 `api_key_configured: true` 布尔）（§4.2-A）；网关抛异常 → `200 available=false reason='gateway_unreachable'`（§4.2-C） | **✅ 生效** | 无 |
| AI 配置读写 + 非 admin 拒绝 | `PUT /llm/config` `api.py:536` → `DefaultTutorService.update_llm_config` `service.py:990` → `space_llm_config` 表；读回 `GET /llm/config` `api.py:493` → `SqlLLMClient.read_space_config` `llm_client.py:1067` | PUT 写入后 GET `config_present=true / model_alias='tutor_main' / max_tokens=1024`；SQLite 行 `('…','tutor_main','tutor_lite',1024,0.2,1)`；member 调 GET/PUT 均 `403 admin_required`（§4.2-D/E） | **✅ 生效** | 未知别名在网关可用时被 `422 unknown_model` 挡下（§4.2-F） |
| 前端 AI 设置页 | `frontend/src/modules/settings/api.ts:74-90` → `SettingsPage.tsx:91,99,140` | 三个封装与三处调用都在，路径 `/tutor/llm/models`、`/tutor/llm/config`（§4.3） | **✅ 已接** | 前端只展示 `has_api_key: bool`，无 Key 回传通道（§4.1） |

**一句话结论**：**三条集成都不是"纸面接线"**——Redis 在真实 lifespan 里被注入并对 `invoke` 产生拦截效果、云解析在 `MockTransport` 下真跑出 `external_task_id`/`cost_credits` 并落 `parse_tasks`、AI 配置的模型发现与读写都返回真实数据且从不回传 Key。**但有两处"已建但未消费"必须点名**：① `knowledge_chunks.embedding_vec halfvec(1024)` + HNSW 索引已在迁移里建好，`app/` 里 **0 处**读写，V1 检索仍是 JSONB + Python 余弦（§2.3、§5）；② `ToolExecutor` 的工具注册表在生产代码里 **从来没有 register_tool**，`tool_policies` 也没有任何种子数据，所以这套"唯一写闸门"当前管着 0 个工具（§5）。

---

## 1. Redis 接线（kill-switch 跨进程镜像）

### 1.1 接线点（代码事实）

| 位置 | 作用 |
|---|---|
| `app/adapters/redis_store.py:527` `build_kv(settings)` | 唯一工厂：`settings.redis_url` 为空 → `InMemoryKV()`（`:540-542`）；有值 → `RedisKV` 并 `health()` 探测一次，失败 `logger.warning` 后仍返回 `InMemoryKV`（`:544-553`） |
| `redis_store.py:402` `RedisKV` | `redis.asyncio` 薄封装；构造无 I/O，首次操作才连接（`:441-456`）；操作异常统一 `RedisUnavailable`（`:458-467`） |
| `redis_store.py:213` `InMemoryKV` | 同接口进程内实现，`pipeline()` `:323`、`snapshot()` `:335`（测试/诊断用） |
| `platform/module.py:9` | `from app.adapters.redis_store import build_kv` |
| `platform/module.py:60` | **startup 里真的调用**：`kv = await build_kv(ctx.settings)` |
| `platform/module.py:62-69` | `DefaultToolExecutor(..., kv=kv)` 注入 |
| `platform/module.py:78` | `ctx.register_service(ToolExecutor, executor)`（同一实例也注册为 `ToolCatalog` `:79`、`DefaultToolExecutor` `:80`） |
| `platform/module.py:89-100` | shutdown 遍历服务调 `aclose()`（`executor.aclose` = `tool_executor.py:231-240`，关池） |
| `tool_executor.py:90,103` | 构造参数 `kv: KV \| None = None`，存 `self._kv` |
| `tool_executor.py:181-208` `_prefetch_redis_killswitches` | 每次 `invoke` 前按候选键做 **一次 pipeline（4 个 GET）**；`decode_bool(None)` 时**清除**该键的镜像值，`RedisUnavailable` 只 warning 不抛 |
| `tool_executor.py:210-224` `_mirror_killswitch` | 写 `kv.set(full_key, "1"/"0")`，失败不阻断 |
| `tool_executor.py:242-312` `set_killswitch` | 先写内存镜像 `:262`，再写 Redis 镜像 `:264`，再写 `config_registry` 表（global 行）`:267-295`，再 `set_override` `:297`，再审计 `:298` |
| `tool_executor.py:332-349` `is_killed` | **优先级：Redis 镜像 `:343` → 进程内存 `:345` → merged config payload `:347`**；四级顺序 `tool → agent → space → global`（`_LEVEL_ORDER` `:59-64`） |
| `tool_executor.py:406-431` `invoke` | `:415` 先刷新镜像，`:416` 直读判定；命中即 `ToolResult(allowed=False, error_code="killswitch")` 并在 `:418` 写 `tool.denied` 审计 |
| `tool_executor.py:314-330` `killswitch_state` | 把 `redis_mirror` / `redis_enabled` 暴露成运维视图（`redis_enabled` = "注入了镜像"，`InMemoryKV` 也为 `True`，见 `:317-320`） |
| `kernel/contracts/config.py:40-51` | `kill_switch_key()`：`killswitch.all_writes` / `killswitch.tool.<n>` / `killswitch.agent.<n>` / `killswitch.space.<uuid>` |

### 1.2 运行时证据

探针脚本用 `InMemoryKV` 的计数子类（统计 `pipeline` / `pipeline_get` / `pipeline_execute` / `set`），**没有 socket**。

**A. `build_kv` 降级（含真实 lifespan 注入）**

```
build_kv(Settings(redis_url=None)) -> app.adapters.redis_store.InMemoryKV
build_kv(url set, ping=False probe) -> app.adapters.redis_store.InMemoryKV
$ uv run python -c "import asyncio; from app.adapters.redis_store import build_kv; …print(type(kv).__name__)"
app.adapters.redis_store.InMemoryKV
```

真实 `TestClient(app)` lifespan 之后（`APP_REDIS_URL` 为空）：

```
app.state.settings.redis_url = None
ToolExecutor concrete type = app.modules.platform.tool_executor.DefaultToolExecutor
executor._kv type = app.adapters.redis_store.InMemoryKV
executor.killswitch_state() = {'global_all_writes': False, 'memory_overrides': {}, 'redis_mirror': {}, 'redis_enabled': True, 'config': {'all_writes': False}}
```

→ 证明 `module.py:60-69` 的注入在**真实启动路径**里发生，不是只在单测栈里。

**B. `set_killswitch` 真写 KV**

```
killswitch_state before = {'global_all_writes': False, 'memory_overrides': {}, 'redis_mirror': {}, 'redis_enabled': True, 'config': {'all_writes': False}}
set_killswitch(tool=demo.echo, enabled=True) -> key='killswitch.tool.demo.echo' enabled=True
KV snapshot after set = {'killswitch.tool.demo.echo': '1'}
KV stats after set = {'pipeline': 0, 'pipeline_get': 0, 'pipeline_execute': 0, 'set': 1, 'get': 0}
```

→ 键名与 `kill_switch_key(TOOL,…)` 一致；`set` 1 次，读 0 次。

**C. 「另一个 worker」只有 Redis 知道开关 → 被拦截（关键证据）**

第二个 `DefaultToolExecutor`：**共享同一个 KV，但全新的 `ConfigRegistry`（未 backfill、无 killswitch override）**，即"另一进程/另一 worker"的最小模型：

```
worker B killswitch_state (before invoke) = {... 'memory_overrides': {}, 'redis_mirror': {}, 'redis_enabled': True ...}
worker B invoke -> allowed=False error_code='killswitch' msg='kill switch 生效: killswitch.tool.demo.echo'
worker B killswitch_state (after invoke) redis_mirror = {'killswitch.tool.demo.echo': True}
tool function calls so far = 0  KV stats = {'pipeline': 1, 'pipeline_get': 4, 'pipeline_execute': 1, 'set': 1, 'get': 0}
```

→ **一次 invoke 恰好 1 次 pipeline / 4 个 GET**（global、space、tool、agent 四个候选键），随后 `is_killed` 在 Redis 镜像上命中并**在工具函数被调用前返回**（`calls=0`）。这是"读取优先 Redis 且能拦截"的直接证据。

**D. 镜像置 `0` 后恢复放行**

```
KV snapshot after set False = {'killswitch.tool.demo.echo': '0'}
worker B invoke -> allowed=True requires_approval=False result={'ok': True, 'echo': 'redis-proof'}
tool function calls so far = 1  KV stats = {'pipeline': 2, 'pipeline_get': 8, 'pipeline_execute': 2, 'set': 2, 'get': 0}
```

**E. 镜像值不会"粘住"**：把 KV 改回 `0` 后 `refresh_killswitches`，worker B 的 `redis_mirror={'…': False}`，下一次 invoke 放行（`allowed=True`）。说明镜像每次直读、不缓存（与 `invoke` 注释 `tool_executor.py:412-414` 一致）。

**E2. 优先级方向是有意的 fail-safe**：本进程内存已置 `True`、KV 被别的进程改成 `0` 时：

```
KV={'killswitch.tool.demo.echo': '0'} A.redis_mirror={'killswitch.tool.demo.echo': False} A.memory={'killswitch.tool.demo.echo': True}
worker A invoke (memory=True, KV='0') -> allowed=False error_code='killswitch'
```

→ 镜像**只能追加禁令、不能隐藏**本进程已置位的开关（`tool_executor.py:341-346` 的注释被实测验证）。

**F. 完全不注入 KV** → 回到 pre-Redis 语义：`kv=None invoke -> allowed=True`、`killswitch_state.redis_enabled=False`。

### 1.3 依赖、部署与既有测试

```
$ grep -n "redis" pyproject.toml uv.lock | head
pyproject.toml:19:    "redis>=5,<7",
uv.lock:885:name = "redis"
uv.lock:886:version = "6.4.0"
$ uv run python -c "import redis; print(redis.__version__)"
redis 6.4.0
```

- `backend/app/kernel/config/settings.py:18-24`：`env_prefix="APP_"`；`:30 redis_url: str | None = None` → 环境变量名就是 `APP_REDIS_URL`。
- `docker-compose.yml:42` `image: redis:7-alpine`、`:80 APP_REDIS_URL: redis://redis:6379/0` → compose 部署走真 Redis。
- `.env.example:29 APP_REDIS_URL=redis://localhost:6379/0`（未注释，见 L3）。
- 仓库自带覆盖：`backend/tests/modules/test_redis_vector.py`（KV 语义、`build_kv` 三态、killswitch 双写/优先/回落/不遮蔽、迁移链）；本次与云解析、AI 配置测试一起跑：

```
$ uv run python -m pytest tests/modules/test_redis_vector.py tests/adapters/test_cloud_parse.py tests/modules/test_ai_config.py -q
96 passed in 12.57s
```

---

## 2. pgvector 迁移（003）

### 2.1 迁移链

```
$ uv run alembic heads
003_pgvector_embedding_vec (head)
```

`alembic/versions/003_pgvector_embedding_vec.py`：

| 位置 | 内容 |
|---|---|
| `:55` `revision = "003_pgvector_embedding_vec"`；`:56` `down_revision = "002_postgres_hardening"` | 链尾 |
| `:61-62` `COLUMN_NAME="embedding_vec"`、`INDEX_NAME="ix_pg_knowledge_chunks_embedding_vec_hnsw"` | 对象名 |
| `:65-73` `EXTENSION_SQL` | `DO $$ … EXECUTE 'CREATE EXTENSION IF NOT EXISTS vector' … EXCEPTION WHEN OTHERS THEN RAISE NOTICE`（缺扩展只 NOTICE，不阻断迁移） |
| `:77-87` `COLUMN_SQL` | `IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname='halfvec') … RETURN;` 后 `ADD COLUMN IF NOT EXISTS embedding_vec halfvec(1024)` + `COMMENT ON COLUMN` |
| `:91-102` `INDEX_SQL` | `CREATE INDEX IF NOT EXISTS ix_pg_knowledge_chunks_embedding_vec_hnsw ON knowledge_chunks USING hnsw (embedding_vec halfvec_cosine_ops) WITH (m = 16, ef_construction = 128)` |
| `:110-124` `_is_postgresql()` / `upgrade()` | 非 Postgres 直接 return（SQLite no-op） |
| `:132-140` `downgrade()` | 先删索引再删列，**不删 extension**（共享资产） |
| `alembic/env.py:54,60-62,74,79` | `PG_ONLY_INDEX_PREFIXES=("ix_pg_",)`、`PG_ONLY_COLUMNS={("knowledge_chunks","embedding_vec")}`，`include_object` 过滤，避免 autogenerate 反复 `drop_index`/`drop_column` |

### 2.2 渲染出的 Postgres DDL（离线模式，无连接）

> 下面 `L####` 是渲染产物 `%TEMP%\pgvector_migration.sql`（1315 行）的行号，不是源代码行号；源代码位置见 §2.1。

```
$ APP_DATABASE_URL="postgresql+asyncpg://u:p@localhost:5432/db" uv run alembic upgrade head --sql
L1282: EXECUTE 'CREATE EXTENSION IF NOT EXISTS vector';
L1295: EXECUTE 'ALTER TABLE knowledge_chunks ADD COLUMN IF NOT EXISTS embedding_vec halfvec(1024)';
L1296: EXECUTE 'COMMENT ON COLUMN knowledge_chunks.embedding_vec IS ''V2 semantic search column: halfvec(1024) + HNSW (m=16, ef_construction=128). V1 keeps the JSONB embedding column and Python cosine.''';
L1306: EXECUTE 'CREATE INDEX IF NOT EXISTS ix_pg_knowledge_chunks_embedding_vec_hnsw '
L1307: || 'ON knowledge_chunks USING hnsw (embedding_vec halfvec_cosine_ops) '
L1308: || 'WITH (m = 16, ef_construction = 128)';
L1312: UPDATE alembic_version SET version_num='003_pgvector_embedding_vec' WHERE alembic_version.version_num = '002_postgres_hardening';
```

### 2.3 「列已建但未被使用」——生产代码 0 处读写

```
$ grep -rn "embedding_vec" app/ | head
（0 命中）
```

`app/` 下 0 命中；仓库里 `embedding_vec` 只出现在 `alembic/env.py:60-62`（autogenerate 忽略名单）与迁移/注释文件里，**没有模型列、没有查询、没有写入**。V1 的真实读路径：

| 位置 | 事实 |
|---|---|
| `app/modules/ingestion/models.py:181` | `embedding: Mapped[list[float] \| None] = mapped_column(JSONB, nullable=True)` ← 仍是 JSONB |
| `app/modules/ingestion/pipeline.py:1222` | `chunk.embedding = vector`（云端 embedding 写 JSONB 列） |
| `app/modules/ingestion/retrieval.py:282-291` | `select(KnowledgeChunk.id).where(KnowledgeChunk.embedding.is_not(None))` 判断是否存在向量 |
| `app/modules/ingestion/retrieval.py:312-322` | `select(KnowledgeChunk)` 取行后 `similarity = _cosine(query_vector, row.embedding)` |
| `app/modules/ingestion/retrieval.py:588` `_cosine()` | Python 内存余弦 |

**结论：`halfvec(1024)` 列与 HNSW 索引已在库里，但业务代码一次都没碰过它。** V1 的向量召回仍然是「取满足过滤条件的行 → Python 余弦 → 排序」，没有 `ORDER BY embedding_vec <=> $1`、没有 ANN 索引加速。这正是迁移文件 `003_…py:19-34`、`migrations/sql/006_indexes.sql:14-21` 里标注的 V2 切换步骤——**尚未执行**；`docs/integrations/redis_pgvector.md:128-135` 也自认「可空，V1 不写不读」。

### 2.4 SQLite 下是 no-op（安全性验证）

```
$ APP_DATABASE_URL="sqlite+aiosqlite:///<tmp>/audit_sqlite_003.db" uv run alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade 002_postgres_hardening -> 003_pgvector_embedding_vec, pgvector V2: …
$ python -c "PRAGMA table_info(knowledge_chunks)"
cols: ['id','source_id','parse_generation','index_version','chunk_type','title','content','content_hash','source_page','source_bbox','embedding','owner_acl','created_at','space_id']
has embedding_vec: False
version: [('003_pgvector_embedding_vec',)]
```

→ 版本号推进到 003，但列**没有**被创建，`create_all` 路径不受影响。

### 2.5 部署现实：迁移会真的跑在 pgvector 镜像上

| 位置 | 事实 |
|---|---|
| `backend/Dockerfile:58` | `CMD ["sh","-c","alembic upgrade head && exec uvicorn app.main:app …"]` |
| `docker-compose.yml:21` | `image: pgvector/pgvector:pg16`（内置 `vector` 扩展） |

→ 在 compose 部署里 003 **确实会创建** `embedding_vec` 与 HNSW 索引（不是只在测试里），因此"已建但未消费"在**生产环境同样成立**。

---

## 3. 云解析适配器（config-driven JSON over HTTP）

### 3.1 调用链（起点 → 终点）

```
app/modules/ingestion/pipeline.py
  DocumentPipeline.parse                :502   提交（幂等 enqueue）并驱动到终态
├─ enqueue                              :322   建 parse_tasks（route 决策，无外呼）
└─ process_task                         :401
   ├─ _step_submit                      :534
   │  ├─ _resolve_provider              :962   provider_overrides 优先 → registry.resolve
   │  │   └─ ParseProviderRegistry.resolve  registry.py:80
   │  │        ├─ channel conf 缺失/disabled → ProviderDisabled   registry.py:83-87
   │  │        ├─ adapter 缺失 → ProviderDisabled("missing_adapter")  :88-90
   │  │        └─ _build                registry.py:115-120 → _load_adapter :123 或注入的 http_provider_factory
   │  ├─ PiiGate.scrub                  :604   ★ 外发前脱敏（见 §3.3）
   │  ├─ ParseSource(text=egress_text)  :636-647
   │  └─ provider.submit(source, conf)  :656   asyncio.to_thread（同步协议）
   │      └─ HttpJsonParseProvider.submit  http_json.py:228
   │           ├─ _resolve_config       http_json.py:396  （submit 可吃最新 conf：live 热更）
   │           ├─ _require_live         http_json.py:383  live=false → ProviderDisabled("not_live")
   │           ├─ _build_submit_body    http_json.py:435  模板渲染，缺值直接报错不外发
   │           ├─ _authorized_request   http_json.py:414  从环境变量取 key（Query/Header/Bearer 三种）
   │           └─ _send                 http_json.py:542 → _get_client :682（httpx 惰性导入，:688）
   │  ├─ 状态机 SUBMITTED + external_task_id 落 task  :688-702
   └─ _step_poll                        :704
      ├─ provider.poll(external_task_id) http_json.py:276 → 状态归一 normalize_status :297
      ├─ cost/confidence 提取           http_json.py:301-303；成功节点 _build_nodes :493
      ├─ task.cost_credits 累加         pipeline.py:756-760
      └─ 终态 payload（channel_used / pii / submit / cost）  pipeline.py:887,951-953
```

### 3.2 运行时证据（全部 `httpx.MockTransport`，无 socket）

**A. 默认配置：注册表直接拒绝，工厂与 HTTP 都没被调用**

```
resolve('edu_mark_agent') -> ProviderDisabled(reason='disabled')
http provider factory calls = 0   httpx requests = 0
  defaults.edu_mark_agent: enabled=False live=False adapter='adapters.parse.edu'
  defaults.cn_doc_parse:   enabled=False live=False adapter='adapters.parse.cn'
  defaults.general_vl:     enabled=False live=False adapter='adapters.parse.vision'
  defaults.academic_latex: enabled=False live=False adapter='adapters.parse.latex'
```

→ `defaults.json:140,171,202,233` 的 `enabled:false` 是**结构性**的：`registry.py:86` 在实例化之前就抛，不会存在"构造了但没请求"的灰色地带。

**B. `enabled=true` 但 `live=false`：构造成功、请求仍为 0**

```
submit(live=False) -> ProviderDisabled(reason='not_live')
http provider factory calls = 1   httpx requests = 0
```

→ 双保险：`enabled` 管"是否构造"，`live` 管"是否出网"（`http_json.py:383-394`）。

**C. 全链路（`DocumentPipeline.parse` + `MockTransport`）**

出站请求（2 条：提交 + 轮询）：

```
req#1 POST https://parser.test/v1/parse auth=Bearer sk-audit-never-log-this
      body={"content":"<PII_PERSON_1>的学习笔记：光合作用。","mime":"text/markdown","sha256":"3e1d3142f50e…"}
req#2 GET https://parser.test/v1/parse/ext-task-42 auth=Bearer sk-audit-never-log-this
```

返回值（`ParsedDocument`）：

```
ParsedDocument.channel_used=edu_mark_agent external_task_id=ext-task-42
ParsedDocument.cost_credits=1.25 pii_scrubbed=True confidence=0.93
ParsedDocument.nodes=[('text', '脱敏后的解析正文', 1)]
pipeline http provider factory calls = 1   httpx requests = 2
scrubber.scrub calls = 1
```

落库（`parse_tasks` 行）：

```
status='succeeded' channel='edu_mark_agent' external_task_id='ext-task-42'
cost_credits=1.25 attempt_count=2 document_id=70c5c6d8-…
payload.channel_used='edu_mark_agent'
payload.pii={'scrubbed': True, 'pii_found': True, 'entity_count': 1, 'policy': 'scrub_required', 'raw_allowed': False}
payload.submit={'attempt': 1, 'external_task_id': 'ext-task-42', 'provider_channel': 'edu_mark_agent'}
last_error=None
```

→ 「成功状态 / `external_task_id` / `cost_credits` 真的被返回并落 `parse_tasks`」成立；`attempt_count=2` 是"submit 一次 + poll 一次"各计一次（`pipeline.py:653,727`）。

### 3.3 PII 在 adapter 之前（顺序证据）

```bash
$ grep -n "scrub\|pii" app/modules/ingestion/pipeline.py | head
pipeline.py:601: policy_pii = pii_policy(self._config, task.space_id)
pipeline.py:604: outcome = self._gate.scrub(
pipeline.py:607: allow_external_raw=bool(policy_pii.get("allow_external_raw", False))
pipeline.py:608: policy_name="scrub_required" if policy_pii.get("scrub_required", True) else "optional"
pipeline.py:610: except Exception as exc:  # PiiScrubRequired and anything unexpected
pipeline.py:614: "pii_scrubbed_required"
pipeline.py:619: repo.add_pii_log(
pipeline.py:626: payload["pii"] = {
```

代码顺序：`scrub`（`:604`）→ `egress_text = outcome.text`（`:634`）→ `ParseSource(text=egress_text)`（`:644`）→ `provider.submit`（`:656`）。任一异常 → `_fail_task(..., "pii_scrubbed_required")` 并 `return _STOP`（`:610-618`），**fail-closed**。运行时抓包实测出站 body 是 `<PII_PERSON_1>` 而非原文（§3.2-C）。

适配器侧还有同向断言：`http_json.py:233-240` 拒绝 `source.text is None`（二进制来源），`pipeline.py:591-600` 在外部通道 + 无文本时直接失败——两道闸都指向"只允许已脱敏文本外发"。

### 3.4 Key 只在环境变量里

| 位置 | 事实 |
|---|---|
| `parse/config.py:346-370` `api_key()` | 只读 `api_key_env` 指定的环境变量；缺失抛 `ProviderAuthError`（说变量名，不说值） |
| `parse/config.py:392-400` `secrets_in()` | 仅用于日志脱敏 |
| `parse/http_json.py:414-433` `_authorized_request` | 三种 scheme；`_register_log_redaction((key,))` 把 httpx/httpcore 日志里的 key 改写成 `***` |

实测：`config.get(...)` 导出的 channel 配置里 `api_key_env` 存在、**raw key 不存在**：

```
api_key_env present: True; raw key present: False
```

### 3.5 云解析的缺口

1. **二进制/图片/PDF 直传未启用**：外部通道只接受 `text`，`pipeline.py:592-600` 与 `http_json.py:233-240` 双重拒绝；`hint` 明说"对象存储签名 URL 尚未启用"。四个 channel 里 `general_vl`（视觉）因此实际上无法处理扫描件/照片（→ M3）。
2. **`poll` 不吃最新配置**：`_resolve_config` 只在 `submit` 被调用；`poll` 用构造期 `self.config`（`http_json.py:396-412` docstring 自述）。`live=false` 热更只在下一次 submit 生效；`enabled=false` 由 registry 在取 provider 时挡住（`pipeline.py:718-721`）。
3. 默认值全部禁用意味着**开箱零请求**——这是刻意的安全设计，不是缺陷；但反过来说，"云解析可用"只在运维把 `enabled` + `live` 都置 true 且配好 `api_key_env` 之后才成立。

---

## 4. AI 配置与模型发现

### 4.1 路由、守卫与「Key 永不回传」

| 位置 | 事实 |
|---|---|
| `tutor/api.py:59` | `AI_CONFIG_ADMIN_ROLES = frozenset({"owner","admin"})` |
| `tutor/api.py:92-100` `require_ai_admin` | 非 owner/admin → `Forbidden("admin_required", …)` |
| `tutor/api.py:467-490` `GET /llm/models` | 依赖 `space_guard`（任一已登录成员可读）；返回 `available / models / default_model / cached / base_url_configured / api_key_configured / reason / hint` |
| `tutor/api.py:152-191` `_models_catalog` | 优先 `LLMClient.list_models(force=…)`；任何异常 → `ModelCatalog(available=False, reason="gateway_unreachable")`，**绝不 500**；无 LLMClient 服务时退回一次性 `LLMGatewayAdapter` |
| `tutor/api.py:493-533` `GET /llm/config` | `require_ai_admin` 前置；返回 `base_url` + `has_api_key: bool` |
| `tutor/api.py:536-592` `PUT /llm/config` | `require_ai_admin` 先于网关调用（`:549-550`）；网关可用则校验别名，不可用则保存并回 `warning=gateway_unreachable_validation_skipped`（`:552-567`） |
| `tutor/schemas.py:191-192,214-215,233-234` | 三个响应模型只有 `base_url` / `has_api_key` / `api_key_configured`，**没有任何 `api_key` 字段** |
| `tutor/llm_client.py:1047-1065` | `SqlLLMClient.list_models` 再次兜底：异常 → `available=False` |
| `tutor/llm_client.py:1067-1097` | `read_space_config` 从 `space_llm_config` 表读，缺行回落 `llm` 配置段 |

`grep -n "base_url\|api_key" app/modules/tutor/api.py app/modules/tutor/schemas.py` 的完整命中里，唯一出现真实 key 值的地方是 `api.py:177`（**构造一次性 adapter 时读取 `settings.gateway_api_key`**，不进入响应）；其余全是 `*_configured` 布尔或 `base_url`。

### 4.2 运行时证据（TestClient + monkeypatch，无网络）

`llm_gateway.LLMGatewayAdapter.list_models` 被 monkeypatch 成返回 2 个模型；`probe` 被 patch 成不联网（避免 lifespan 探活出网）。

**A. `GET /llm/models`（owner）**

```
status=200 available=True models=[{'id': 'tutor_main', 'owned_by': 'gateway'}, {'id': 'tutor_lite', 'owned_by': 'gateway'}]
default_model='tutor_main' cached=False base_url_configured=True api_key_configured=True
raw body keys=['api_key_configured', 'available', 'base_url_configured', 'cached', 'default_model', 'hint', 'models', 'reason']
key leaked in models response: False
```

**B. 成员可读**（`space_guard` 只要求登录）：`status=200 available=True count=2`。

**C. 网关异常 → 200 + `available=false`**

```
status=200 available=False reason='gateway_unreachable' hint='读取网关模型列表失败：检查 APP_GATEWAY_BASE_URL 与网关日志。' models=[]
key leaked: False
```

**D. PUT → `space_llm_config` → GET 读回**

```
PUT status=200 body={"space_id": "1b672ee0-…", "model_alias": "tutor_main", "fallback_alias": "tutor_lite", "max_tokens": 1024, "temperature": 0.2, "enabled": true, "updated_at": "2026-12-04T14:03:49", "warning": null, "base_url": "http://gateway.test", "has_api_key": true, "default_model": "tutor_main"}
GET status=200 model_alias='tutor_main' fallback_alias='tutor_lite' max_tokens=1024 temperature=0.2 config_present=True
sqlite space_llm_config rows=[('1b672ee060214299a274dda1cad70154', 'tutor_main', 'tutor_lite', 1024, 0.2, 1)]
```

**E. 非 admin 403**

```
member GET /llm/config -> 403 {'error': {'code': 'admin_required', 'message': '只有 space 管理员（owner/admin）可以查看或修改 AI 接入配置', …}}
member PUT /llm/config -> 403 {'error': {'code': 'admin_required', …}}
```

**F. 未知别名（网关可用时）**

```
PUT unknown alias status=422 body={"error": {"code": "unknown_model", "message": "模型不在网关 /v1/models 列表中，请先刷新模型列表再选择", "details": {"model_alias": "not_a_model", "available_models": ["tutor_main", "tutor_lite"]}, …}}
```

### 4.3 前端是否真调这两个端点

```
frontend/src/modules/settings/api.ts:74  /** ``GET /tutor/llm/models``；``force`` 绕过后端 60s 进程内缓存。 */
frontend/src/modules/settings/api.ts:76  return api.get<ModelsResponse>('/tutor/llm/models', { query: { force } });
frontend/src/modules/settings/api.ts:81  return api.get<AiConfigOverview>('/tutor/llm/config');
frontend/src/modules/settings/api.ts:86  return request<AiConfigSaveResponse>('/tutor/llm/config', { method: 'PUT', json: payload });
frontend/src/modules/settings/SettingsPage.tsx:13-14  getAiConfig, listModels（import）
frontend/src/modules/settings/SettingsPage.tsx:91  const config = useAsyncData(getAiConfig, []);
frontend/src/modules/settings/SettingsPage.tsx:99  return listModels(force);
frontend/src/modules/settings/SettingsPage.tsx:140 const result = await saveAiConfig(payload);
```

→ 三个封装都被页面真实调用；`api.ts:93-100` 还把后端稳定 `reason` 码翻成人话，说明前端消费的是真实契约而非占位。

---

## 5. 「已建但未消费」清单（本次审计重点）

| 对象 | 建在哪 | 消费点 | 判定 |
|---|---|---|---|
| **`knowledge_chunks.embedding_vec halfvec(1024)`** | `alembic/versions/003_pgvector_embedding_vec.py:77-87`（生产：`Dockerfile:58` 自动 `upgrade head` + `docker-compose.yml:21` pgvector 镜像） | `grep -rn embedding_vec app/` = **0 命中**；`alembic/env.py:60-62` 只把它登记为 autogenerate 忽略项 | **已建但未被使用**（M1） |
| **HNSW 索引 `ix_pg_knowledge_chunks_embedding_vec_hnsw`** | `003_…py:91-102` | 无 `ORDER BY … <=>` 查询；`retrieval.py:312-322` 是 Python `_cosine` | **已建但未被使用**（M1） |
| **`ToolExecutor` 工具注册表** | `tool_executor.py:109-120` `register_tool` | 生产代码 **0 处** `register_tool()`（只有 `tests/modules/test_platform.py:140-141`、`test_redis_vector.py:374`）；真实 lifespan 下 `executor.registered_tools() == ()` | **闸门存在但管着 0 个工具**（M2） |
| **`tool_policies` 表** | `6551151e80a5_initial_schema.py:471-490`、`platform/models.py:309` | `load_policies()` 只读；仓库内**无任何种子/写入**（migrations/scripts/代码均无） | **空表**（M2） |
| **`killswitch_state.redis_enabled`** | `tool_executor.py:328` | `/api/v1/platform/killswitch` 原样透出（`platform/api.py:283-289`） | **语义易误读**：`InMemoryKV` 也是 `True`（L4） |

---

## 6. 问题清单（按严重度）

### M1（中）pgvector 只落了库对象，检索路径没有消费——V2 能力"已建未用"

- 证据：`003_…py:77-102` 建列+索引；`app/` 中 `embedding_vec` **0 命中**；`ingestion/models.py:181` 仍是 `JSONB`；`retrieval.py:312-322` 全表取行后 `_cosine` 计算；`retrieval.py:282-291` 的 `has_embeddings` 也只判 JSONB 列非空。
- 影响：`knowledge_chunks` 上有一个**永远为空**的 `halfvec` 列和一棵**永远用不到**的 HNSW 索引；向量召回仍是 O(候选行) 的内存计算，规模化后无法靠索引兜底。迁移注释与 `migrations/sql/006_indexes.sql:14-21` 已经把切换步骤写清楚（回填 UPDATE → 改 `ORDER BY`），只差执行与读路径改造。
- 补充：仓库文档**没有**谎称已在用——`docs/integrations/redis_pgvector.md:128-135` 明写「可空，V1 不写不读」，`:155-177` 给出了回填与 `EXPLAIN` 验证步骤。因此这条是"V2 尚未执行"，不是"文档过度宣传"。
- 建议（不在本次执行）：V2 上线时按 `003_…py:22-29` / `docs/integrations/redis_pgvector.md:155-177` 的回填 SQL 分批 `UPDATE`，再把 `_vector_route` 换成 `ORDER BY embedding_vec <=> :q`，并保留 `space_id` 过滤。

### M2（中）写闸门 `ToolExecutor` 在生产中零工具、零策略

- 证据：真实 lifespan 下 `registered_tools() == ()`（§1.2-A 的运行输出）；生产代码无 `register_tool(`；`tool_policies` 无种子；`load_policies()` 读到空表。
- 影响：这套"策略 → 预算 → 审批 → 幂等 → 执行"的闸门**当前没有任何受管工具**，`invoke` 对任何调用都会停在 `policy_not_found` / `tool_not_registered`。Redis 镜像的联调价值目前只在单测/未来接入时兑现（`tutor/api.py:3-6` 也说明 V1 tutor 不走工具调用）。
- 建议：接入第一个真实工具时，同步补 `tool_policies` 种子与启动自检（例如启动日志打印 `len(registered_tools())`，为 0 时 `warning`）。

### M3（中）云解析"可用"有前提：四通道默认禁用，且只接受已脱敏文本

- 证据：`defaults.json:140,171,202,233` 全 `enabled:false`（实测默认 0 请求）；`http_json.py:233-240` 与 `pipeline.py:591-600` 拒绝二进制来源，`hint` 明示"对象存储签名 URL 尚未启用"。
- 影响：`general_vl`（视觉）与 `edu_mark_agent`（拍照批改）在**没有文本层**的扫描件/照片上不可用；"云解析已接入"目前只对文本类文档成立。这是**刻意的 V1 安全边界**（PII 必须先在文本上脱敏），但对外表述需与之对齐。

### L1（低）文档漂移：`platform/README.md:64` 仍写「V1 只有 `config_registry` + 进程内存」

- 代码事实：Redis 镜像已接线（`module.py:60-69`、`tool_executor.py:210-224`），compose 也配了 `APP_REDIS_URL`（`docker-compose.yml:80`）。README 该行会把读者引向"没有 Redis"的错误结论。

### L2（低）索引名与注释不一致

- `003_…py:62` 建的是 `ix_pg_knowledge_chunks_embedding_vec_hnsw`；`migrations/sql/006_indexes.sql:17` 的 V2 注释写的是 `ix_knowledge_chunks_embedding_hnsw`（无 `_pg_` 前缀）。切换 V2 时若照注释去 `DROP INDEX`，会找不到对象。

### L3（低）`.env.example:29` 默认启用本机 Redis 探测

- `APP_REDIS_URL=redis://localhost:6379/0` 是**未注释**的默认值：开发者照抄 `.env` 后每次启动都会对 `127.0.0.1:6379` 做一次 `PING`。无 Redis 时只是 `warning` + `InMemoryKV`（`redis_store.py:549-553`），不阻断启动，但"零网络启动"的直觉会被打破。注释里已写明"留空则退化"，建议把它也注释掉或置空。

### L4（低）`redis_enabled` 名字骗人，且直接暴露在 API

- `tool_executor.py:317-328`：`redis_enabled = self._kv is not None`，`InMemoryKV` 降级后同样是 `True`；`platform/api.py:283-289` 把整个 `killswitch_state` 原样返回。运维看到 `redis_enabled: true` 会以为跨进程镜像在工作，实际可能是进程内。建议改名为 `kv_injected` 或额外返回 `kv_backend: "redis" | "memory"`。

### L5（低）space/agent/tool 级开关共用同一行 `config_registry`（global scope）

- `tool_executor.py:265-295`：不论哪一级，都读改写同一条 `scope=global, space_id IS NULL, section='killswitch'` 行（`flag_key` 才区分级别）。读-改-写之间无 `FOR UPDATE`，两个并发 `set_killswitch`（例如两个 space 同时切换）存在丢失更新的窗口；同时该行的 `version` 会被跨 space 的切换推高，审计里难以区分归属。
- 建议：或按 space 分行存储，或对该行加 `SELECT … FOR UPDATE`。

### L6（低）云解析 `poll` 不接受 `live` 热更

- `http_json.py:396-412` 自述：`submit` 用最新 conf，`poll` 用构造期 config。关掉 `live` 后，已在途任务的下一次 `poll` 仍会出网，直到 registry 因 `enabled=false` 拒绝（`pipeline.py:718-721`）。注释已知，属设计取舍；若要"立刻停"，需同时置 `enabled=false`。

### I1（信息）`InMemoryKV` 不跨进程

- 无 Redis 时 `uvicorn --workers > 1` 每个 worker 各自一份镜像，kill switch 不共享（`redis_store.py:213-218` 已声明）。compose 有真 Redis，所以这条只影响"单机多 worker + 未配 Redis"的部署。

### I2（信息）镜像只能追加禁令，不能隐藏本进程已置位的开关

- 实证 E2（§1.2）：memory=True、KV='0' 时仍拦截。这是有意的 fail-safe（`tool_executor.py:341-346`），记录在此避免被误判为 bug。

### I3（信息）每次 `invoke` 都有固定 1 次 pipeline / 4 次 GET

- 实测 `{'pipeline': 1, 'pipeline_get': 4}` per invoke（§1.2-C）。已是"直读不缓存"的最小实现，但高频工具调用下 Redis QPS = 4×调用量，需在容量规划里体现。

---

## 附录 A：探针脚本与临时产物（均在仓库外）

| 路径 | 用途 | 关键输出 |
|---|---|---|
| `%TEMP%\audit_runtime\redis_check.py` | `build_kv` 降级 + `CountingKV`(InMemoryKV 子类) + 双 worker killswitch 拦截 + 优先级 | §1.2 A–F |
| `%TEMP%\audit_runtime\parse_check.py` | 默认零请求 + `live=false` 拦截 + `MockTransport` 全链路 + `parse_tasks` 落库 + PII 出站抓包 | §3.2 A–C |
| `%TEMP%\audit_runtime\ai_config_check.py` | TestClient + monkeypatch `LLMGatewayAdapter.list_models/probe`，`/llm/models`、`/llm/config`、403、422 | §4.2 A–F |
| `%TEMP%\audit_runtime\startup_check.py` | 真实 lifespan 下取 `ToolExecutor` 检查 `_kv` 注入 | §1.2-A 第二段 |
| `%TEMP%\pgvector_migration.sql` | `alembic upgrade head --sql` 全量渲染（1315 行） | §2.2 |
| `%TEMP%\audit_sqlite_003.db` / `audit_runtime\*.db` | SQLite 迁移/探针库 | §2.4、§4.2-D |

## 附录 B：命令清单（可复跑）

> 本机是 Windows + PowerShell 7：路径用 `$env:TEMP\audit_runtime\…`，下文 `grep -n "x" f` 的等价写法是 `Select-String -Path f -Pattern "x"`（正文引用的都是等价输出）。

```bash
# 环境
cd backend
uv run --offline python -c "import sys, fastapi, sqlalchemy, redis; print(sys.version)"

# Redis
uv run --offline python -c "import asyncio; from app.adapters.redis_store import build_kv; from app.kernel.config.settings import Settings; kv=asyncio.run(build_kv(Settings(redis_url=None))); print(type(kv).__module__+'.'+type(kv).__name__)"
uv run --offline python "$env:TEMP\audit_runtime\redis_check.py"
grep -n "redis" pyproject.toml uv.lock | head

# pgvector
uv run --offline alembic heads
APP_DATABASE_URL="postgresql+asyncpg://u:p@localhost:5432/db" uv run --offline alembic upgrade head --sql
APP_DATABASE_URL="sqlite+aiosqlite:///<tmp>/x.db" uv run --offline alembic upgrade head
grep -rn "embedding_vec" app/

# 云解析
uv run --offline python "$env:TEMP\audit_runtime\parse_check.py"
grep -n "enabled\|live" app/adapters/parse/http_json.py app/adapters/parse/registry.py
grep -n "scrub\|pii" app/modules/ingestion/pipeline.py | head

# AI 配置
uv run --offline python "$env:TEMP\audit_runtime\ai_config_check.py"
grep -n "base_url\|api_key" app/modules/tutor/api.py app/modules/tutor/schemas.py
grep -n "llm/models\|llm/config" frontend/src/modules/settings/api.ts frontend/src/modules/settings/SettingsPage.tsx

# 既有回归（不联网，全部 MockTransport / 临时 SQLite）
uv run --offline python -m pytest tests/modules/test_redis_vector.py tests/adapters/test_cloud_parse.py tests/modules/test_ai_config.py -q
```

## 附录 C：本次未做（及原因）

- **未连真实 Redis / 真实 PostgreSQL / 真实供应商**：任务要求不联网，且 `pgvector` 与 `redis` 服务端不在本机；Postgres 侧只看离线渲染 SQL，SQLite 侧只验证 no-op。
- **未验证多进程真实并发**：L5 的丢失更新是代码结构推断（无行锁），没有起两个真实进程去撞；E2/C 证明的是"双 executor 共享同一 KV"的语义，不是真实网络并发。
- **未跑全量测试套件**：只跑与本次三项集成直接相关的三个文件（96 passed），避免把无关失败混入结论。