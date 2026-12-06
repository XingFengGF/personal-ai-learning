# 开源能力利用率审计（OSS utilization）

> **契约**：只读审计。本文件是本次审计**唯一写入**的文件；未改任何代码、未执行 git 操作、
> 未输出任何 Key / 密钥 / 数据库口令。
>
> **要回答的问题**：项目书点名要复用的开源项目 / 论文能力，有多少是"真在用"，
> 多少只是"接了接口 / 放了占位"。
>
> **状态三分法**（全文统一口径）：
>
> | 状态 | 判据 |
> |---|---|
> | **满血** | 生产路径**真调用**，且**有数据/有产物**能证明它跑过 |
> | **半血** | 代码在、链路上有调用点，但**无写入 / 无真实通道 / 仅离线可跑** |
> | **空转** | 只有接口、占位或纯文档；生产路径要么恒抛、要么从不触达 |
>
> **取证时间**：2026-12-05。代码证据指向本仓库当前工作树；线上证据取自
> `<DEPLOY_DIR>`（Pi，`personal-ai-backend.service` active）的**只读**
> `SELECT`、`GET /openapi.json`、`GET /v1/models` 与 `.env` 键名/形态（未读取值）。

---

## 0. 一页结论

| 计数 | 数量 | 明细 |
|---|---|---|
| **满血** | **2** | 网关 `chat`、网关 `/v1/models` 发现+缓存 |
| **半血** | **8** | 三档冷启动口径、FSRS 离线 PoC、taxonomy 导入器、网关 `embed`、用量/计费、pgvector 读路径、Redis kill-switch 镜像、云解析适配器 |
| **空转** | **8** | PyEdmine `predict`/`convert`、FSRS 生产调度+`fsrs_params`、taxonomy 线上图谱数据、网关 `stream`、pgvector 写路径、Redis 缓存/限流、IRT/BKT 探测与 `skipped`、EduCDM/pyKT/csKT/StanBKT |

**一句话**：真正跑起来的外部依赖只有**一个项目、一条外发通道**——OpenAI 兼容网关的
`chat`（线上 2 次成功调用、记账落库），外加同一网关的 `/v1/models` 发现。
其余 16 项里，**8 项代码完整但没有任何真实数据或真实通道**，
**8 项在生产中从不触达**。

**最名不副实的 3 项**：

1. **cn-math-taxonomy 图谱数据** —— 线上 10 行节点的 `source_ref` 写着
   `cn-math-taxonomy@v2026.01.01`，实际是 `seed.py` 手写的 10 条示例；
   真实上游数据**入库 0 字节**，导入器在线上**一次也没跑过**。
2. **PyEdmine** —— 文档口径是"探测 + 数据格式适配"，实际
   `convert()`（数据适配）**全仓只有测试在调用**、`predict()` **恒抛**
   `BackendNotReady`，`backend/offline/` 下根本没有 `evaluation/` 目录。
   连"接到某个调用方"都没做到。
3. **pgvector** —— 集成文档 Wave2 把状态上调为"读路径已消费"，但
   `embedding_vec` 的**写入者在全仓 0 命中**、**回填脚本不存在**，且线上库是
   SQLite、venv 里没有 `asyncpg` —— `<=>` 这条 SQL **一次也没执行过**。

> 紧邻第 4 名：**Redis**。"缓存 / 熔断 / 限流"三项声明里，Redis 只承担
> kill-switch 镜像；线上 `APP_REDIS_URL` 为空，包装了但**从未建立连接**。

---

## 1. 一页矩阵

| # | 能力（点名来源） | 状态 | 生产调用点（`文件:行`） | 缺什么 |
|---|---|---|---|---|
| 1 | PyEdmine 适配 + `predict`（§13.1 / 7.6） | **空转** | `evaluation/adapters.py:246-255`（恒抛）；`runner.py:170-184`（恒 `skipped`）；`api.py:85` 只读元数据 | 训练/推理调用；真实 `predict`；`offline/evaluation/` 入口 |
| 2 | PyEdmine 三档冷启动口径（16.2） | **半血** | `evaluation/contracts.py:38-64`（口径常量）、`runner.py:223-254`（逐档计算） | 只是**手写复刻**口径，不调用 PyEdmine；线上 `attempt_events=0`，连基线都出不了数 |
| 3 | FSRS 离线 PoC（13.3 / 阶段 3） | **半血** | `offline/fsrs/cli.py`（实测 exit 0，产出 `fsrs_params.json` + 校准 CSV） | 真实拟合（`torch`/`fsrs-optimizer` 未装）；PG `\copy` 未跑 |
| 4 | FSRS 生产调度 + `fsrs_params` | **空转** | `planning/scheduler.py:337-346`（fail-closed 拒绝）；`attempts/models.py:216`（默认 `fixed_interval`） | `fsrs_params` 表 / 迁移 / 影子运行 / 参数消费方 |
| 5 | cn-math-taxonomy 导入器（8.4） | **半血** | `importers/cli.py:195` → `taxonomy.py:1214` → `service.py:798 write_graph` | 上游真实字段映射（现为通用别名）；真实数据；线上从未执行 |
| 6 | taxonomy 线上图谱数据 | **空转** | `knowledge/seed.py:36-43`（10 节点 / 10 边的**手写示例**） | 真实上游数据集（线上 10 行来自 seed，非导入） |
| 7 | 网关 · `chat`（7.1） | **满血** | `tutor/service.py:425`、`tutor/rubric.py:143` → `llm_client.py:404` → `llm_gateway.py:357` | — （线上 2 次 `status=ok`） |
| 8 | 网关 · `embed`（7.3） | **半血** | `ingestion/pipeline.py:1460`、`ingestion/retrieval.py:443` → `llm_client.py:624` | 生产一次没调过：`llm_call_logs` 无 `embed` 行、`knowledge_chunks=0` |
| 9 | 网关 · `stream`（流式） | **空转** | **0 处流式实现**（`llm_gateway.py` 只有 `chat`/`embed`/`probe`/`list_models`；`stream` 仅命中 5 处 `application/octet-stream` MIME 常量） | 流式能力本身 |
| 10 | 网关 · `/v1/models` + TTL 缓存（7.2） | **满血** | `llm_gateway.py:506-541`（TTL + `force`）；`tutor/api.py:214`；前端 `settings/api.ts:76` | — |
| 11 | 网关 · 用量与计费落库 | **半血** | `llm_client.py:1262-1325`（`llm_call_logs` + `space_cost_monthly` 同事务） | `pricing` 默认 `{}`（`defaults.json:272`）→ 线上 2 次调用中 1 次 `cost_credits=NULL` |
| 12 | pgvector · 写路径 | **空转** | **全仓 0 命中**（`embedding_vec` 只出现在读路径与注释） | INSERT/UPDATE 写入者 + 回填脚本 |
| 13 | pgvector · 读路径 `<=>` | **半血** | `ingestion/retrieval.py:1099-1120`（`<=>` 表达式）、`:814-830`（三重前置门） | 写入者；真实 PG 部署（线上 SQLite，venv 无 `asyncpg`）→ 前置门恒假 |
| 14 | Redis · kill-switch 镜像 | **半血** | `platform/module.py:74 build_kv`；`platform/tool_executor.py:261/286/307` | 真实连接（线上 `APP_REDIS_URL` 为空 → `InMemoryKV`） |
| 15 | Redis · 缓存 / 限流 | **空转** | 缓存是进程内 `RetrievalCache`（`retrieval.py:89,150`）、`_LruCache`（`llm_client.py:145`）；限流是进程内 `identity/throttle.py:1` | 任何走 Redis 的缓存/限流调用点（0 命中） |
| 16 | IRT / BKT / PyEdmine 探测 + `skipped` | **空转** | `adapters.py:142-147 find_spec`、`:258-273 describe`、`runner.py:170-184 skipped` | 关键：**装了也不跑** —— `predict` 恒抛，`skipped` 不是"缺依赖"分支而是唯一分支 |
| 17 | EduCDM / pyKT / csKT / StanBKT | **空转** | **全仓 0 命中**（仅 `requirements-eval.txt:44` 的"明确不装"注释与文档） | 代码、依赖、模型路由全缺 |
| 18 | 云解析适配器（8.x） | **半血** | `adapters/parse/registry.py` → `http_json.py`；`ingestion/pipeline.py` 调用 | 真实供应商（`enabled=false` + `live=false`）；线上 `source_documents=0`、`parse_tasks=0` |

> 图例：**满血** 2 ／ **半血** 8 ／ **空转** 8（合计 18）。

---

## 2. 逐项详述

### 2.1 PyEdmine —— 空转（接口占位，且适配层无生产调用方）

**代码有没有 import？** 没有。全仓唯一"加载"动作在
`evaluation/adapters.py:172-188`：先 `find_spec` 探测（`:142-147`），
再 `importlib.import_module("pyedmine")`。线上 venv 实测 `pyedmine: no`。

**是不是只做口径复刻？** 是，而且**复刻在别的地方**：

- `evaluation/contracts.py:38-64` 手写三个枚举 + 三段中文定义（`seqEnd5` / `queNum5` / `double_cold`）；
- `evaluation/runner.py:223-254` 逐档筛子集、逐档算指标。
- 这条链**完全不引用 `pyedmine`**，只是"沿用它的定义"。

**`predict()` 是否恒返回接口占位？** 比"占位"更彻底 —— 它**恒抛**：

```text
backend/app/modules/evaluation/adapters.py:246-255
    def predict(self, evaluated, *, history=()):
        self.load()                      # 未装 → OptionalDependencyMissing
        raise BackendNotReady(self.spec.name, reason="v1_interface_only")
```

两个分支都进不了预测：未装抛 `OptionalDependencyMissing`，装了抛 `BackendNotReady`。
`runner.py:170-184` 把两者都收成 `status="skipped"`，并在
`runner.py:185` 写了注释"生产上走不到：真适配器一定抛 `BackendNotReady`"。

**"数据格式适配"有没有真跑？（本条是最容易被误读的地方）**

`OptionalBackendAdapter.convert()`（`adapters.py:191-236`，把这批
`attempt_events` 转成 `triples(user_id, item_id, score)`）**全仓只有 3 个调用点，
全在测试里**：

```text
backend/tests/modules/test_evaluation.py:578   payload = adapter.convert(evaluated, history=history)
backend/tests/modules/test_evaluation.py:590   pybkt_rows = PyBKTAdapter().convert(...)
backend/tests/modules/test_evaluation.py:592   py_irt_rows = PyIrtAdapter().convert(...)
```

生产代码里 `app/**` **0 个 `convert` 调用点**。生产只用到
`describe_backends()`（`api.py:85` 的 `GET /baselines`、`cli.py:242` 的
`--check-backends`），那是**纯元数据**（名字/上游/许可证/装没装）。

**`backend/offline/` 里有什么？** 只有 `fsrs/`，**没有 `evaluation/`**
（`glob backend/offline/**/*` = 28 个条目，全部 `offline/fsrs/*`）。
`docs/gap/open-source-orchestration.md` 建议的"新建 `backend/offline/evaluation/`
离线 runner"至今 **0 命中**。

**线上有没有跑过？** 没有。`llm_call_logs`（2 行）与 `attempt_events`（0 行）
说明连评估需要的输入都没有；`docs/CONFORMANCE.md:129` 也自认
"`predict()` 恒 `BackendNotReady`"。

---

### 2.2 FSRS —— 半血（离线真能跑，生产 0 消费）

**`app/**` 有没有 import？** 0 命中。`grep -i "fsrs|offline\.|from offline|torch"`
在 `backend/app/**` 上返回 **0 条**。`planning` 侧唯一的"fsrs"字样是
`platform/config_schema.py:177` 的**下拉枚举**（`choices=("fixed_interval","fsrs")`），
不 import 任何东西。

**离线 PoC 是否可跑？** 可跑，本次实测（`backend/.venv`，Python 3.12.10）：

```text
$ python -m offline.fsrs.cli --check-isolation        # exit 0
  app/** 227 + migrations/** 1 + alembic/** 6 + scripts/** 8，共 242 文件，无 torch/fsrs/offline import

$ python -m offline.fsrs.cli --input attempts.csv --dry-run --out <tmp>/out   # exit 0
  序列：5 张卡 / 6 条记录（丢弃重复 0，会话合并 1，E6 排除 1）
  参数来源: builtin-default（fitted=False）
  结论: insufficient_data（below_min_events）
  产物: fsrs_params.json (10233 B) + fsrs_calibration.csv (256 B)
```

即：**纯 Python FSRS-4.5 + 双基线 + 分箱校准 + 发布门**这条流水线是真实现、真能跑，
并且在无 `torch` 机器上可复现。

**`fsrs_params` 表是否存在？** 不存在。

- 迁移：`backend/alembic/versions/**` 全量搜 `fsrs_params` → **0 命中**；
- 线上库：61 张表里**没有** `fsrs_params`；
- 只有文件名：`offline/fsrs/params.py:84 DEFAULT_PARAMS_FILENAME = "fsrs_params.json"`；
- `offline/fsrs/pipeline.py:3` 与 `:346` 明写"**不落库**……V2 才建 `fsrs_params` 表"。

**参数是否落库 / 被调度消费？** 都没有。

- 落库：无（只写 `<out>/fsrs_params.json`）；
- 消费：`planning/scheduler.py:342-346` 只要 `scheduler_poc.enabled=true` 就
  `raise ValidationFailed("scheduler_poc_enabled", ...)` —— **fail-closed**，
  宁可拒绝算 `due_at` 也不让两套排程并存；
- 线上默认：`attempts/models.py:216` 与 `planning/models.py:139` 的
  `scheduler_algorithm` 默认值都是 `"fixed_interval"`。

---

### 2.3 cn-math-taxonomy —— 半血（导入器真能用，但只用通用格式，线上 0 真实数据）

**导入器是否只支持通用 JSON/CSV？** 是。
`importers/taxonomy.py:91 FORMATS = ("auto","json","jsonl","csv")`，
后缀识别 `:337-343`（`.json/.jsonl/.ndjson/.jsonlines/.csv/.tsv`），
解析器只有 `_document_from_json`（:394）/`_document_from_jsonl`（:446）/
`_document_from_csv`（:472）三个。

**有没有真实的 taxonomy 字段映射？** 没有"cn-math-taxonomy 专属映射"，只有两层通用机制：

- 内置别名表 `importers/mapping.py:46-101`（`code/name/parent_code/stage_tag/subject/...`
  的英文 + 少量中文别名），**没有任何上游专有字段**；
- `--mapping mapping.json` 由运维手动指定（`mapping.py:1-19` 的设计说明）。
- 全仓搜 `cn_math / cn-math-taxonomy`：**除注释、README、CLI 帮助文本外 0 处代码逻辑**。

**上游数据是否入库？** **没有**。

- 线上 `knowledge_nodes` = **10 行**、`knowledge_edges` = **10 行**，
  与 `seed.py:20` 自述的"10 / 10 / 5"完全一致（手写示例，非上游）；
- 每行 `source_ref` 都是 `cn-math-taxonomy@v2026.01.01`，但
  `license_ref` 是 `internal-seed; upstream license archived separately (8.4 rule 4)`
  —— **`license_ref` 自证这是种子数据**（`seed.py:39-43` 的注释也这么写）；
- 仓库不含上游数据文件（`tests/fixtures/taxonomy_sample.*` 是 12 节点手写 fixture）。

**线上有没有跑过导入器？** 没有生产调用链：

| 入口 | 是否触达 `import_taxonomy` |
|---|---|
| `scripts/import_taxonomy.py:19` → `importers/cli.py:195` | ✅（CLI，需人工执行） |
| HTTP `POST /api/v1/knowledge/graph/import` | ❌ 走 `service.py:1997-2066` **另一条**通用 JSON → `write_graph` |
| 服务启动 / 请求链路 | ❌ 0 命中 |

即 `docs/INTEGRATIONS.md:36` 的"CLI 与 HTTP 共用 `write_graph`"**只对写库内核成立**，
不代表 HTTP 能导 taxonomy 文件。

---

### 2.4 OpenAI 兼容网关 —— chat 满血 / embed 半血 / stream 空转

**`chat`：满血。** 调用点 2 处，都通到真实网关：

```text
backend/app/modules/tutor/service.py:425      await llm.chat(ctx, messages, task_type=..., cache_policy=NONE)
backend/app/modules/tutor/rubric.py:143       response = await llm.chat(...)
  → tutor/llm_client.py:404 (SqlLLMClient.chat)
  → tutor/llm_client.py:1136 (_call_alias)
  → adapters/llm_gateway.py:357 (LLMGatewayAdapter.chat)
```

线上证据（`llm_call_logs`，只读 SELECT）：

| task_type | model | input/output tokens | cost_credits | status | pii_scrubbed | created_at |
|---|---|---|---|---|---|---|
| `tutor_economy` | `deepseek-v4.1-flash` | 413 / 51 | `NULL` | `ok` | 1 | 2026-12-04 23:50 |
| `tutor_economy` | `deepseek-v4.1-flash` | 466 / 141 | `0.000748` | `ok` | 1 | 2026-12-05 15:26 |

网关本身是真的：`GET http://<gateway>/v1/models` 未带 token 返回
`http=401 {"error":...Invalid token}`（说明是 OpenAI 兼容的鉴权网关，不是 mock）。

**`embed`：半血。** 代码链路完整，但**线上一次没调过**：

```text
backend/app/modules/ingestion/pipeline.py:1460   vectors = await llm.embed(ctx, [chunk.content], purpose=DOCUMENT)
backend/app/modules/ingestion/retrieval.py:443   vectors = await llm.embed(ctx, [query], purpose=QUERY)
  → tutor/llm_client.py:624 (SqlLLMClient.embed) → adapters/llm_gateway.py:419
```

证据：`llm_call_logs` 里 **没有 `task_type=embed` 的行**；
线上 `knowledge_chunks = 0`；路由 `POST /api/v1/ingestion/chunks/{chunk_id}/embed`
虽已在 OpenAPI 中（162 条路径之一），但入参依赖一个不存在的 chunk。

**`stream`：空转。** `llm_gateway.py` 的公开方法只有
`chat`（:357）/`embed`（:419）/`probe`（:463）/`list_models`（:506）/
`invalidate_models_cache`（:537）；`LLMClient` 契约（`kernel/contracts/llm.py:68`）
也没有 `stream`。全仓搜 `stream|text/event-stream|StreamingResponse` 在
`backend/app/**` 只有 **5 处 `application/octet-stream` MIME 常量**
（`ingestion/models.py:66`、`pipeline.py:387`、`schemas.py:16`、`storage.py:90`、
`upload.py:63`），**0 处流式实现**。前端也没有流式消费。

**`/v1/models` 缓存：满血。** `llm_gateway.py:520-535` 按 `models_ttl_s` 做进程内 TTL
缓存、`force=True` 绕过、`invalidate_models_cache()` 清理；失败一律返回
`ModelCatalog(available=False, reason=...)` 而**不抛 500**（`:543-567`）。
消费点：`tutor/api.py:214`（无 `LLMClient` 时的一次性适配器）与前端
`frontend/src/modules/settings/api.ts:76`（`GET /tutor/llm/models?force=`）。

**用量与计费：半血（真落库，但定价默认为空）。**

- 真落库：`llm_client.py:1262-1325` 把 `LLMCallLog` 与月度聚合
  `space_cost_monthly` 放在**同一个 session**，失败只 `logger.exception` 不吞响应；
- 线上 `space_cost_monthly` 1 行：`used_credits=0.000748`、`limit_credits=300.0`、
  **`unpriced_calls=1`**；
- 原因：`app/kernel/config/defaults.json:272 "pricing": {}`，默认**没有任何价目**；
  线上 `config_registry` 只有 `pricing` 段 1 行（version 1，12-05 之后才补），
  所以第一笔（12-04）记成 `NULL` 而不是 0 —— 这与
  `docs/audits/README.md:131`（"`pricing` 空 → 预算闸门空转"）一致。

---

### 2.5 pgvector —— 写路径空转，读路径半血（生产不可达）

**写入者是否存在？** **全仓 0**。

`grep embedding_vec backend` 共 59 条，分类后：

| 类别 | 位置 | 是否写 |
|---|---|---|
| 迁移 DDL | `alembic/versions/003_pgvector_embedding_vec.py:84`（加列）、`:98`（HNSW 索引） | 只建空列，不填数 |
| 迁移文档字符串里的**注释 SQL** | `003_...py:25`（`SET embedding_vec = embedding::text::halfvec(1024)`）、`migrations/sql/006_indexes.sql:15` | ❌ 是注释，不是代码 |
| autogenerate 排除 | `alembic/env.py:61 PG_ONLY_COLUMNS` | ❌ |
| 读路径 | `ingestion/retrieval.py:1076-1120` | ❌ 只 SELECT |
| 边界规则 / 测试 | `scripts/check_boundaries.py`、`tests/**` | ❌ |

业务写入点只有 JSONB：`ingestion/pipeline.py:1468 chunk.embedding = vector`
（对应 `ingestion/models.py:184` 的 `JSONB` 列）。

**回填作业在哪？** 不存在。`backend/scripts/` 只有
`backup/check_boundaries/create_admin/import_taxonomy/license_check/new_module/verify`
7 个脚本，**没有回填脚本**。回填 SQL 只以"注释 + 文档步骤"存在：
`003_...py:20-34`、`migrations/sql/006_indexes.sql:14-22`、
`docs/integrations/redis_pgvector.md:157`。
该文档自己在 `:227` 承认"回填双写期应用层写路径（**本任务未改 ingestion 业务模块**）"。

**读路径是否真走 `<=>`？** 代码是，运行不是。

- 表达式存在：`retrieval.py:1099-1101`
  `_PGVECTOR_COLUMN.op("<=>")(...)`，`:1114` 的 `ORDER BY ... LIMIT k`；
- 但有**三重前置门**（`retrieval.py:814-830`）：方言必须是 PG、列必须存在、
  **该 space 必须有非空 `embedding_vec` 行**；任一不满足就回落 JSONB + Python 余弦。
- 线上三条全不满足：`.env` 的 `APP_DATABASE_URL` 方言是 **`sqlite+aiosqlite`**；
  生产 venv **没有 `asyncpg`**；`knowledge_chunks=0`（自然也 0 个非空向量）。
- 结论：`<=>` **在线上一次也没执行过**。`docs/INTEGRATIONS.md:69` 的
  "读路径已消费"应改读为"读路径已写好，前置门恒假"。

---

### 2.6 Redis —— 半血（代码就绪，线上从未连接，场景只剩 kill-switch）

**真实连接是否配置？** 没有。线上 `.env`：

```text
APP_REDIS_URL len=0        # 空值（awk 按 "=" 切分后长度为 0）
```

`.env` 的键名清单里它存在、值为空 → 走 `redis_store.py:539-542` 的分支：
`logger.info("Redis 未配置（APP_REDIS_URL 为空）…")` → 返回 `InMemoryKV`。
生产 venv 里 `redis` 包**装着**（`find_spec("redis") -> yes`），但**从未建立连接**。

**哪些场景真用？** 只有 kill-switch 镜像：

| 场景 | 是否走 Redis | 证据 |
|---|---|---|
| kill-switch 镜像 | ✅（唯一） | `platform/module.py:74 kv = await build_kv(ctx.settings)`；`platform/tool_executor.py:261/286/307` 用 `pipeline`/`set`/`aclose` |
| LLM 熔断状态 | ⚠️ 另一条独立路径，**不经** `redis_store` | `tutor/circuit.py:223-249 try_redis_store()` + `redis.asyncio.from_url` 直连 |
| 检索缓存 | ❌ 进程内 `RetrievalCache` | `ingestion/retrieval.py:89,150` |
| LLM 响应缓存 | ❌ 进程内 `_LruCache` | `tutor/llm_client.py:145` |
| 登录限流 | ❌ 进程内滑动窗口，零三方依赖 | `identity/throttle.py:1,54,211` |

**空 URL 时降级是否正确？** 正确。

- `build_kv`（`redis_store.py:527-553`）：空 URL → `InMemoryKV`（零网络）；
  有 URL → `RedisKV` 并 `health()` 探测一次，失败只 `logger.warning` 后降级；
- `RedisKV.__init__`（`:402-417`）构造零 I/O，首次操作才建池；
- 日志用 `safe_url()` 脱敏（`:546,551`）；
- 单测覆盖三条路径（`tests/modules/test_redis_vector.py:293,299,310`）。

**为什么这条只能算半血？** 线上 `--workers 1`（`personal-ai-backend.service`
的 `ExecStart`），跨进程镜像本身没有收益；`InMemoryKV` 语义等价，
所以"接线正确"与"从未生效"同时成立。

---

### 2.7 评估 / 心理测量库 —— 空转（`skipped` 是唯一分支）

**`find_spec` 探测在哪？** `evaluation/adapters.py:142-147`（`_module_available`），
对外暴露为 `describe()` 的 `available/status`（`:258-273`）。

**`skipped` 分支在哪？** `evaluation/runner.py:170-184`：

```text
predictor = self._predictor(model_name, request)          # runner.py:170
try:  predictor.predict(test.records, history=train.records)   # :172
except (OptionalDependencyMissing, BackendNotReady) as exc:    # :173
    return ModelResult(status="skipped", ...)                  # :174-184
```

**是不是"装了才跑"？** **不是**。装了也不跑。`predict()` 在 `load()` 成功之后
仍无条件 `raise BackendNotReady`（`adapters.py:254-255`），所以：

| 依赖状态 | 结果 |
|---|---|
| 未安装（本地/线上实测都是 `None`） | `OptionalDependencyMissing` → `skipped` |
| 已安装 | `BackendNotReady(reason="v1_interface_only")` → `skipped` |

`runner.py:185` 自己的注释写得更直接："生产上走不到：真适配器一定抛
`BackendNotReady`。自定义适配器除外。"（例外只有测试注入的假适配器。）

**IRT / BKT 具体是哪两个库？** `py_irt`（1PL/2PL/4PL，`adapters.py:73-81`）和
`pyBKT`（技能级，`adapters.py:61-72`），都在 `requirements-eval.txt:28,32` 登记，
本地与线上 venv 都是 `None`。

**EduCDM / pyKT / csKT / StanBKT？** **代码 0 命中**（`grep -i` 只命中
`ordinal` 里的 `dina` 子串、README 与文档文案）。`requirements-eval.txt:44`
明确写着"`pykt / EduCDM` —— V2 评估再引，届时单独开文件"。
`contracts.py:77-86` 的 `SUPPORTED_MODELS` 只有
`rule_beta / majority / pybkt / py_irt / pyedmine`。

---

### 2.8 `docs/INTEGRATIONS.md` / `licenses/inventory.json` 其余依赖逐条核对

**默认门禁的 22 个直接依赖**（后端 14 + 前端 8），声明用途 vs 实际调用点：

| 依赖 | 声明用途 | 实际调用点 | 判定 |
|---|---|---|---|
| `fastapi` | HTTP 框架 | `kernel/http/**`、各模块 `api.py` | 满血 |
| `pydantic` / `pydantic-settings` | 模型 / 配置 | 各 `schemas.py`；`kernel/config/settings.py` | 满血 |
| `sqlalchemy[asyncio]` | ORM | 全模块 `models.py` | 满血 |
| `alembic` | 迁移 | `alembic/versions/{6551151e80a5,002,003,004,005}`，线上 head=`005_wave2_modules` | 满血 |
| `aiosqlite` | SQLite 驱动 | 线上方言 `sqlite+aiosqlite` | 满血 |
| `asyncpg` | PG 驱动 | **线上 venv 无此包**（`find_spec -> no`）；代码只在 PG 分支用 | **空转**（本部署不可达） |
| `uvicorn` | ASGI 服务器 | `systemd ExecStart=.../uvicorn app.main:app` | 满血 |
| `pyjwt` | JWT | `kernel/auth.py:8`、`identity/security.py:18` | 满血 |
| `bcrypt` | 口令哈希 | `identity/security.py:17` | 满血 |
| `redis` | KV / 熔断 | 包已装，**线上 0 连接**（`APP_REDIS_URL` 空）；`circuit.py` 直连分支未启用 | **半血** |
| `httpx` | 网关 / 云解析 HTTP | `llm_gateway.py:34`（**模块级 import**）、`parse/http_json.py:615,697`（懒加载） | 满血**但依赖分组错位**（见下） |
| `pytest` / `pytest-asyncio` | 测试 | `tests/**`、`pyproject.toml:32-37` | 满血（dev） |
| 前端 `react` / `react-dom` | UI | `App.tsx:9-10`、`AuthProvider.tsx:12-13` 等 | 满血 |
| 前端 `react-router-dom` | 路由 | `App.tsx:16-17`、`AuthProvider.tsx:14` | 满血 |
| 前端 `vite` / `@vitejs/plugin-react` / `typescript` | 构建 | `frontend/vite.config.ts`、`tsconfig` | 满血（dev） |
| 前端 `@types/react` / `@types/react-dom` | 类型 | `tsconfig` types | 满血（dev） |

**两处必须点名的错位**：

1. **`httpx` 被登记为 dev 依赖，却在生产路径硬 import。**
   `backend/pyproject.toml:22-27` 把 `httpx` 放在 `[dependency-groups].dev`，
   而 `adapters/llm_gateway.py:34` 是**模块级** `import httpx`。
   生产镜像若真按"`uv sync --frozen --no-dev`"构建就会 `ImportError`；
   线上之所以能跑，是因为 venv 里 `httpx -> yes`（dev 组被装了）。
   `docs/INTEGRATIONS.md:396` 自己也记着"`httpx` 当前只在 dev 依赖组"，
   但 **§7 的 chat 又是满血**——这两句只能同时成立于"生产装了 dev 依赖"这一非预期状态。
2. **`asyncpg` 在生产完全缺席。** 它决定"能不能用 PostgreSQL"，而 `003_pgvector`
   的价值 100% 押在 PG 上。线上没有它 → pgvector 的所有前置条件从部署层就被否掉。

**`--include-optional` 的 8 个可选依赖**：

| 包 | 登记 | 本地 venv | 线上 venv | 声明用途 | 判定 |
|---|---|---|---|---|---|
| `pyedmine` | `requirements-eval.txt:38`（git tag v1.0.0） | no | no | 离线评估统一底座 | 空转 |
| `pybkt` | `:28` | no | no | 技能级 KT | 空转 |
| `py-irt` | `:32` | no | no | 题目参数标定 | 空转 |
| `fsrs` | `requirements-offline.txt` | no | no | FSRS 库（PoC 用纯 Python 兜底） | 空转（未用，也不需要） |
| `fsrs-optimizer` | 同上 | no | no | 真实拟合 | 空转 |
| `torch` | 同上 | no | no | 拟合/推理 | 空转 |
| `numpy` / `pandas` | 同上 | no | no | 数据装载 | 空转 |

> 注：FSRS 的 `builtin` 路径**刻意**不用 `fsrs`/`fsrs-optimizer`/`numpy`
> （`builtin.py` 纯 Python），所以"这 4 个包没装"不影响 PoC 可跑性——
> 但也就意味着**上游 FSRS 参考实现从未被本仓库执行过一次**。

---

## 3. "声明 vs 实际"差异清单

| # | 声明（出处） | 实际（证据） | 差异性质 |
|---|---|---|---|
| D1 | "`pyBKT / py-irt / PyEdmine` 只做 `find_spec` 探测 + **数据格式适配**"（`INTEGRATIONS.md:93`） | `convert()` 生产 0 调用点，仅 `test_evaluation.py:578,590,592` | **把测试用例说成了生产能力** |
| D2 | 同上，暗含"适配后的数据会喂给后端" | `predict()` 无论装没装都抛异常（`adapters.py:254-255`），runner 恒 `skipped`（`:173`） | **接口未生效**（文档 §1 未点明这层） |
| D3 | "离线评估……统一走 PyEdmine"（项目书 1769、`CONTRACTS.md:353`） | `backend/offline/` 下无 `evaluation/`；`grep pyedmine` 在离线目录 0 命中 | **能力缺失但表述为架构已定** |
| D4 | "pgvector **读路径已消费**"（`INTEGRATIONS.md:69`，Wave2 状态上调） | `embedding_vec` 写入者 0、回填脚本 0、线上 SQLite、venv 无 `asyncpg` → 前置门恒假（`retrieval.py:814-830`） | **代码上线 ≠ 路径执行**；同一仓库的 `redis_pgvector.md:227` 自己承认未改写路径 |
| D5 | "`embedding_vec` 已回填时走 `<=>`"（`INTEGRATIONS.md:310-312`） | 回填 SQL 只存在于注释（`003_...py:20-34`、`006_indexes.sql:14-22`）与文档步骤 | **"已回填"这个状态不可能出现** |
| D6 | "Redis：缓存 / 熔断 / 限流"（`INTEGRATIONS.md:38` 的 `build_kv` 叙事 + 常见理解） | 缓存是 `RetrievalCache` / `_LruCache`（进程内）；限流是 `identity/throttle.py`（进程内）；熔断走 `circuit.py` 直连；`redis_store` 只服务 kill-switch | **场景清单被放大** |
| D7 | "线上 `APP_REDIS_URL` 后启动自动 `build_kv`"（`INTEGRATIONS.md:330`） | 线上该变量存在但**值为空** → `InMemoryKV`；`redis` 包装着从未连 | **配置项存在 ≠ 配置已生效** |
| D8 | 数据库 `source_ref = cn-math-taxonomy@v2026.01.01`（线上 10 行） | 同 10 行的 `license_ref = internal-seed`；`seed.py:45-46` 明写"NOT upstream taxonomy content" | **数据层标签与真实来源矛盾**（`seed.py` 注释是诚实的，DB 字段会误导） |
| D9 | "导入器支持 `cn-math-taxonomy`"（`INTEGRATIONS.md:36`） | 只有通用 `json/jsonl/csv` + 别名表（`mapping.py:46-101`），无上游专有字段/预设 | **"支持某数据集"被表述成"支持该数据集格式"** |
| D10 | "CLI 与 HTTP 共用 `write_graph`"（`INTEGRATIONS.md:36`、`audits/README.md:104`） | 只在写库内核层成立；HTTP 走 `service.py:1997` 的通用 JSON，**不能**导 taxonomy 文件 | **共用内核被读成共用入口** |
| D11 | "`httpx` 需提到运行依赖"（`INTEGRATIONS.md:396,420`，列为"遗留"） | `pyproject.toml:26` 仍在 dev 组；`llm_gateway.py:34` 已是模块级硬依赖 | **P0 级依赖错位被降级为"遗留"** |
| D12 | "22 个直接依赖：后端 14 + 前端 8"（`INTEGRATIONS.md:71`） | 后端 14 里含 3 个 dev 包（`pytest`/`pytest-asyncio`/`httpx`）与 1 个生产缺席的 `asyncpg` | **"直接依赖"口径混装运行时/开发** |
| D13 | "AI 配置与模型发现 🟡 未接真实网关实测"（`INTEGRATIONS.md:40,485`） | 线上**已接真实网关**：2 次 `status=ok` 调用 + `space_cost_monthly` 落库 | **状态比文档更乐观**（这条是反向偏差，对项目有利） |
| D14 | "网关 chat 支持 json_schema / 结构化输出"（`llm_client.py:1164-1173`） | 仅在网关返回 400/422 时**降级去掉** `response_format` 重试；无成功用例证据 | 未验证的乐观分支 |

> D13 是唯一"低估"项；其余 13 条全是"高估"。这份清单的价值就在于区分
> **代码存在**、**链路接通**、**生产执行** 三件不同的事。

---

## 4. 若要满血，最小改动（每条 ≤2 行，不写实现）

| # | 对象 | 最小改动 |
|---|---|---|
| M1 | PyEdmine / pyBKT / py-irt | 要么在 `runner` 里真正调 `convert()` 并把 `rows` 落成离线数据集，要么删掉 `convert()` 与"数据格式适配"的表述——现在是测试专用代码冒充生产能力。 |
| M2 | 三档冷启动 | 把口径常量与 PyEdmine 版本绑定（一条 `requirements-eval.txt` → `contracts.py` 的引用），否则"采用其定义"永远无法校验漂移。 |
| M3 | FSRS → 生产 | 加 `fsrs_params` 迁移（`space_id,user_id,params,graph_version`）+ 一个把 `fsrs_params.json` 导入该表的脚本；调度侧另开 `scheduler_algorithm="fsrs"` 分支并保留 fail-closed。 |
| M4 | taxonomy 数据 | 真实上游文件入库一次（哪怕只 1 个学段），把 `seed.py` 的 `source_ref` 改成 `internal-seed@v0`，让 DB 不再自相矛盾。 |
| M5 | taxonomy 映射 | 把上游字段名固化成一份 `presets/cn_math_taxonomy.json`（`--mapping` 的默认值），否则每次导入都要人工猜字段。 |
| M6 | 网关 embed | 先造 1 个 `source_document` + 1 个 chunk 并调 `POST /chunks/{id}/embed`，让 `llm_call_logs` 出现第一条 `embed`；否则 embed 永远只是"代码完整"。 |
| M7 | 网关 stream | 明确写"V1 不做流式"并从任何"三能力"表述里删掉 stream；若要做，先加 `LLMClient.stream` 契约再谈实现。 |
| M8 | 计费 | 给 `defaults.json:272` 的 `pricing` 填至少一个 `provider/model/task_type` 三元组（现在默认 `{}`，`unpriced_calls` 会一直涨）。 |
| M9 | pgvector 写 | 在 `pipeline.py` 落 `chunk.embedding` 的同处补 `embedding_vec` 写入（或提供 `scripts/backfill_embedding_vec.py`），否则 `003` 的列永远为空。 |
| M10 | pgvector 读 | 部署侧换 PG + 装 `asyncpg`（`pyproject.toml` 已有声明，只需真的装），并在 CI 的 `pg-smoke` 里跑一次 `EXPLAIN` 断言走 HNSW。 |
| M11 | Redis | 线上填 `APP_REDIS_URL` 或明确"单 worker 不需要 Redis"并把 kill-switch 镜像标为可选；两种都可，但别让"已接线"暗示"已生效"。 |
| M12 | Redis 缓存/限流 | 若要跨进程缓存，先把检索缓存与登录限流改成走 `KV` 接口（现在两处都是进程内），否则 Redis 只值一个 kill-switch。 |
| M13 | httpx | 把 `httpx` 从 `[dependency-groups].dev` 移到 `[project].dependencies`——`llm_gateway.py:34` 是模块级 import，这不是"遗留"而是启动阻断。 |
| M14 | asyncpg | 要么在生产镜像装 `asyncpg` 并接受"PG 才启用"的分支，要么把它标成 optional-extra，避免"依赖清单里有、运行时装不上"。 |
| M15 | 文档口径 | 把 `INTEGRATIONS.md:93` 的"数据格式适配"改成"仅 `convert()`，无生产调用方"，把 `:69` 的"读路径已消费"改成"读路径已编码，前置门恒假"。 |

---

## 5. 取证方法与可复跑证据

### 5.1 代码侧（本机只读）

```bash
cd backend

# PyEdmine：生产 0 调用点 / predict 恒抛
grep -rn "\.convert(\|\.predict(" app/modules/evaluation/    # 只有 def 与 runner 的占位调用
sed -n '246,256p' app/modules/evaluation/adapters.py          # predict 恒 raise

# FSRS：app/** 0 import
grep -rniE "fsrs|offline\.|from offline|torch" app/          # 0 命中
python -m offline.fsrs.cli --check-isolation                  # exit 0（242 文件）
python -m offline.fsrs.cli --input attempts.csv --dry-run     # exit 0 + 两份产物

# taxonomy：只支持通用格式
grep -n "FORMATS = " app/modules/knowledge/importers/taxonomy.py   # ("auto","json","jsonl","csv")

# 网关：stream 0 处实现
grep -rn "\bstream\b\|text/event-stream\|StreamingResponse" app/   # 仅 5 处 octet-stream MIME

# pgvector：写入者 0
grep -rn "embedding_vec" app/ | grep -vi "select\|order by\|column("   # 只剩读与注释

# Redis：KV 的真实使用面
grep -rn "kv\.\|build_kv" app/     # 业务侧仅 platform/module.py + tool_executor.py（其余为适配器内部自引用）
```

### 5.2 线上只读核对（Pi `<DEPLOY_DIR>`）

> 全部为只读：`sqlite3` 以 `mode=ro` 打开、HTTP 只发 `GET`、`.env` 只读**键名与形态**
> （不打印值、不打印 Key、不打印口令）。

```bash
# 1) .env 形态（长度 + scheme，不含值）
awk -F= '/^[A-Z]/ {k=$1; v=substr($0,index($0,"=")+1); printf "%s len=%d\n", k, length(v)}' .env
#   APP_DATABASE_URL len=57 / APP_GATEWAY_BASE_URL len=23 / APP_GATEWAY_API_KEY len=51
#   APP_REDIS_URL     len=0   <-- 空

# 2) 数据库方言（只看 scheme）
#   dialect=sqlite+aiosqlite:  contains_postgres=0

# 3) 行数（只读 SELECT）
python3 -c "import sqlite3;c=sqlite3.connect('file:data/app.db?mode=ro',uri=True);..."
#   knowledge_nodes 10 | knowledge_edges 10 | knowledge_chunks 0
#   llm_call_logs 2    | space_cost_monthly 1 | retrieval_metrics 0
#   attempt_events 0   | source_documents 0  | parse_tasks 0 | questions 0
#   tutor_sessions 4   | tutor_turns 17      | alembic_version 005_wave2_modules

# 4) 生产 venv 的模块实况
for m in httpx redis aiosqlite asyncpg pyedmine pyBKT py_irt fsrs torch; do
  ./.venv/bin/python -c "import importlib.util as u;print('$m', bool(u.find_spec('$m')))"
done
#   httpx yes | redis yes | aiosqlite yes | asyncpg **no**
#   pyedmine no | pyBKT no | py_irt no | fsrs no | torch no

# 5) 已挂载路由（GET /openapi.json，162 条路径）
#   /api/v1/evaluation/{ping,baselines,run}
#   /api/v1/ingestion/chunks/{chunk_id}/embed
#   /api/v1/tutor/llm/{models,config,health,calls,cost}

# 6) 网关真伪（不带 token）
curl -s -o /dev/null -w '%{http_code}\n' http://<gateway>/v1/models   # 401（OpenAI 兼容鉴权网关）
```

### 5.3 本次实测输出摘录

```text
# FSRS 离线 PoC（本机 backend/.venv，Python 3.12.10）
[offline-fsrs] 序列：5 张卡 / 6 条记录（丢弃重复 0，会话合并 1，E6 排除 1）
== FSRS 离线 PoC ==
参数来源        : builtin-default（fitted=False）
ECE / MCE       : 0.1861 / 0.1861（门槛 ≥+15% 且 ECE ≤0.05）
结论            : insufficient_data（below_min_events）
→ exit 0，产出 fsrs_params.json (10233 B) + fsrs_calibration.csv (256 B)

[offline-fsrs] 隔离检查通过：app/** 227 + migrations/** 1 + alembic/** 6 + scripts/** 8
               共 242 文件，无 torch/fsrs/offline import → exit 0
```

---

## 6. 局限与未取证项（不隐瞒）

1. **线上只读口径**：`data/app.db` 是**当前快照**，`llm_call_logs=2` 只代表这台机器
   自 12-04 启用以来的调用次数；不能推断"历史上有没有跑过"。
2. **远端指令通道不可用**：`pi_ctl_*` 的远端队列从 18:15 起全部 `pending`
   （任务 67–74），本报告的线上证据改走 `ssh <DEPLOY_USER>@<PI_HOST>` 直连只读采集。
3. **未验证项**：
   - 网关 `/v1/models` 的**成功**响应（无 token，只能拿到 401）→ "模型发现满血"
     依据的是**代码完整性 + 前端路由真实存在**，不是线上成功列表；
   - 云解析四通道的真实外发（`enabled=false` 结构性禁止）；
   - `json_schema` 结构化输出（只在 400/422 时降级，无成功证据）；
   - HNSW 的实际查询计划（无 PG 实例）。
4. **未审计**：前端 8 个依赖之外的三方包（`node_modules` 传递依赖）、
   项目书里提到但仓库完全没有引用的能力（LangGraph / Graphiti / Bandit / BN /
   PyMuPDF 等，`docs/gap/acceptance-ops.md:74` 已列为"V1 未引入"）——
   它们属于"声明了但连占位都没有"，不在本表 18 行内。
5. **口径说明**：本报告的"满血"只要求"生产路径真调用 + 有数据/产物"，
   不对**效果**做任何背书（例如 chat 只调用过 2 次、样本不足以谈质量）。

---

## 7. 2026-12-06 复核（本节覆盖上面部分结论）

> 复核范围：本报告 D1–D14 / M1–M15 中**已被本轮改动影响**的部分。其余结论仍然成立。

| 原结论 | 复核结果 | 证据 |
|---|---|---|
| D11 `httpx` 在 dev 依赖组，生产会 ImportError | **已修复**：`httpx` 在 `[project].dependencies` | `backend/pyproject.toml` |
| §2.8 `asyncpg` 在生产 venv 缺席 | 清单里已声明（`asyncpg>=0.29,<1.0`）；是否装进生产镜像仍取决于构建命令 | `pyproject.toml` / `Dockerfile` |
| M9 pgvector 写路径「0 命中」 | **已实现**：`pipeline.embed_chunk` 在 PG 上双写 `embedding_vec`，带模型/维度/时间/错误记录 | `ingestion/pipeline.py` / `repository.write_embedding_vec` / `007_embedding_provenance.py` |
| M8 `pricing: {}` 无解释 | **已改为显式未知**（`status:"unknown"` + `source:null`），`pricing_configured()` 只在有可用数字时为真 | `defaults.json` / `platform/cost.py` |
| M4 taxonomy 的 `source_ref` 冒充上游 | **已改为 `internal-seed@v0`**，并新增可版本管理的字段映射预设 | `knowledge/seed.py` / `importers/presets/cn_math_taxonomy.json` |
| §2.8 云解析「默认零请求」 | **仍然成立**；但二进制来源不再必然失败：`local_document` 在本地解析 PDF/DOCX，质量不足才升级云 | `adapters/parse/local_document.py` / `docs/integrations/local_parse.md` |
| §2.1–2.7 的 KT/FSRS/Redis/网关结论 | **未变**，本轮没有接通任何真实外部服务 | 同上 |

> 结论仍然是那句：**代码存在 / 链路接通 / 生产执行是三件事**。本轮只把"本地解析"和
> "向量写入"从「代码不存在」推进到「代码存在且本机可验证」，**没有**把它们说成"生产已跑"。
