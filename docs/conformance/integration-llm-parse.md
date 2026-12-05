# 集成效率只读审计：LLM / 云解析 / Redis

- 审计对象：`backend/app/modules/tutor/llm_client.py`、`backend/app/adapters/llm_gateway.py`、
  `backend/app/modules/ingestion/pipeline.py`、`backend/app/adapters/parse/*`、
  `backend/app/adapters/redis_store.py`、`backend/app/modules/platform/tool_executor.py`。
- 方式：只读。临时脚本放在系统临时目录（`%TEMP%\dsh_audit_llm_parse\`），直接驱动生产代码；
  未改仓库代码、未联网、未启动服务、未跑 pytest。
- 环境：`backend/.venv/Scripts/python.exe`（Python 3.12.10），cwd=`backend`。
- 计数口径：LLM 在 **gateway adapter 边界**计数（fake adapter 的 1 次 `chat/embed` = 1 次 HTTP；
  另用 `httpx.MockTransport` 对真实 adapter 复核 POST 次数）；解析在 **provider 协议边界**计数
  （`submit/poll` 调用数 + 注入 client 的实际 HTTP 数）；Redis 在 **KV 操作边界**计数。
- 重要：本报告中所有数字都来自本次脚本运行的生产代码路径，未把测试用例的调用计入。

## 结论总表

| 能力 | 调用链（文件:行） | 实际次数 / 耗时 | 评分 | 问题 |
| --- | --- | --- | --- | --- |
| 单次 `SqlLLMClient.chat` | `llm_client.py:288` → `:891` → `llm_gateway.py:273` | HTTP **1**；DB 会话 2（配置查询 + 记账）；日志 1；用量 1；budget guard 1；4.78 ms | **A** | 每次调用固定 2 个 DB 会话（P2） |
| `embed(250)` 分批 | `llm_client.py:539-541`、`:948` | HTTP **3**，批次 `[100,100,50]`；250 向量；日志 3；DB 会话 4；1.22 ms | **A** | 每批独立记账事务（P2） |
| 精确缓存第二次 | `llm_client.py:328-357` | 第二次 HTTP **0**，cost=0；两次日志 `ok`/`cached`；0.89 ms→0.27 ms | **A** | 命中仍先查库、仍写 1 条日志（P2） |
| 熔断（连续失败） | `llm_client.py:381`、`:904`、`:914`；`circuit.py:391-434` | 逻辑调用 1/2 各 2 次 HTTP，第 3/4 次 HTTP **0**；2 次逻辑失败后 `open`（consecutive=4，冷却 1800 s） | **B** | 重试被计 2 次失败，早于"3 次"阈值（P1） |
| 记账同事务 | `llm_client.py:1046-1057` | 日志行与 `add_usage` 在**同一 session**、同一次 commit | **A** | — |
| 超时/重试（chat） | `llm_client.py:902-915`；`llm_gateway.py:278-301` | HTTP **2**，`x-request-id` 两次相同；日志 **1**；用量 1；未重复计费 | **A** | 无 |
| 超时/重试（embed 批量中途失败） | `llm_client.py:539-541`、`:600-614`、`:954-960` | 首轮 3 次 HTTP（1 成功 + 2 次失败重试）；调用方重试后累计 **6** 次，日志 5、用量 4 | **B** | 已完成批次被重复计费（P1） |
| 默认配置云解析 | `pipeline.py:692-705`；`registry.py:84-87` | 云 provider 构建 **0**、cloud submit **0**、HTTP **0**；文本走 `text_passthrough`（local submit 1） | **A** | 无 |
| `enabled=true, live=false` | `registry.py:86`；`http_json.py:391-402`、`:231` | HTTP **0**；但 provider 构建 1、`submit` 被调用 1 次后抛 `not_live` | **B** | live 闸门在 submit 内，候选筛选未预检（P2） |
| 云解析轮询/幂等 | `pipeline.py:517-578`、`:879-955`；`registry.py:91-107` | fake live：submit **1**、poll **3**；同钟重复驱动 0 调用；终态后再驱动 0；重复 enqueue 同 task、行数 1 | **A** | 首轮退避 10 s 而非 5 s（P2） |
| `tool_executor.invoke` 的 KV | `tool_executor.py:484` → `:250-277` | `pipeline()` 1 次、`get` **4** 次、`execute` 1 次（共 6 个 KV 操作）；0.16–5.3 ms | **A** | 策略不存在时也先付 1 个 RTT（P2） |
| 空 `redis_url` | `redis_store.py:539-542` | client factory **0** 次；`redis.asyncio` 未 import；0 连接；返回 `InMemoryKV`；0.02 ms | **A** | 无 |
| Redis 故障降级 | `redis_store.py:544-553`、`:497-510` | factory **1** 次、health/ping **1** 次后降级；降级后读写正常，无额外探测 | **A** | 失败 client 未 `aclose`（P2） |

> 综合：三块核心能力都已真实接线，未发现 P0（"实现了但没被调用"）。主要问题是
> **熔断计数口径**与 **embed 部分失败后重试的重复计费**（P1），其余为可优化项（P2）。

---

## 1. LLM：`SqlLLMClient` + `LLMGatewayAdapter`

### 1.1 一次 `chat` 到底发几次 HTTP

生产路径：`SqlLLMClient.chat`（`llm_client.py:288`）→ `_call_alias`（`:875`）→
`self._gateway.chat`（`:891`）→ `LLMGatewayAdapter.chat`（`llm_gateway.py:357`）→
`_post`（`:270`）→ `client.post`（`:273`）。一次成功调用只发 **1** 次
`POST /v1/chat/completions`。

实测（fake gateway 边界）：

```
{"case":"llm.chat_once","http_chat_calls":1,"db_sessions_opened":2,"db_commits":2,
 "llm_call_log_rows":1,"usage_rows":1,"log_and_usage_same_session":true,
 "budget_guard_calls":1,"elapsed_ms":4.78}
```

用真实 `LLMGatewayAdapter` + `httpx.MockTransport`（首个响应 503、第二个 200）复核，
计数与 adapter 调用数一致，且两次使用同一个 `x-request-id`：

```
{"case":"llm.real_adapter_http_503_retry","http_requests":2,
 "paths":["/v1/chat/completions","/v1/chat/completions"],
 "request_ids":["summarize-1e6e...","summarize-1e6e..."],
 "llm_call_log_rows":1,"elapsed_ms":1.55}
```

### 1.2 `embed(250)` 是否 ≤100/批

`MAX_EMBEDDING_BATCH = 100`（`llm_client.py:91`），循环在 `:539-541` 按
`min(cfg.embed_batch_size, 100)` 切片。实测 250 条文本：

```
{"case":"llm.embed_250","texts":250,"http_embed_calls":3,
 "batch_sizes":[100,100,50],"vectors_returned":250,
 "distinct_request_ids":3,"llm_call_log_rows":3,"usage_rows":3,
 "db_sessions_opened":4,"budget_guard_calls":1,"elapsed_ms":1.22}
```

结论：3 次请求、批上限 100 生效；但每批各写一条日志/用量（3 个事务，加配置查询共 4 个
DB 会话）。

### 1.3 缓存命中是否 0 请求

`chat` 先算 exact cache key（`:328-339`）再查进程内 LRU（`:340`）。命中时写一条
`status="cached"`、`cost_credits=0` 的日志（`:342-356`）并直接返回，**不进入网关**。
实测（`CachePolicy.EXACT`、`TaskType.SUMMARIZE`，非禁止缓存类型）：

```
{"case":"llm.cache_exact","http_chat_calls":1,"first_cached":false,
 "second_cached":true,"second_cost":0.0,"log_rows":2,
 "log_statuses":["ok","cached"],"usage_rows":1,
 "first_ms":0.89,"second_ms":0.27}
```

注意：导师对话/解析/报告类任务（`:87-89`）会被强制降为 `NONE`，这类调用永远 0 缓存命中。

### 1.4 熔断：连续失败后的第 N 次

`_call_alias` 的 `except GatewayError` 分支在**每次可重试失败**都调用
`record_failure`（`:904`），随后同 request_id 重试一次（`:905-914`）。因此一次逻辑调用失败 =
2 次 `record_failure`；阈值 `consecutive_threshold=3`（`circuit.py:263`）在**第 2 次逻辑调用**
内就被触发。实测：

```
{"case":"llm.circuit_breaker","per_logical_call":[
  {"call":1,"http":2,"error":"llm_unavailable"},
  {"call":2,"http":2,"error":"llm_unavailable"},
  {"call":3,"http":0,"error":"llm_unavailable"},
  {"call":4,"http":0,"error":"llm_unavailable"}],
 "http_calls_before_each":[2,4,4,4],"total_http":4,
 "circuits":{"alias:default":{"state":"open","consecutive_failures":4,
   "retry_after_seconds":1800,"backoff_minutes":30}}}
```

所以"连续 3 次失败后第 4 次是否不再发"的答案是：**第 3 次就已经不再发了**（第 2 次逻辑
调用内 consecutive 已达 4）。这不是"重复请求"，而是熔断口径把"重试"也算作独立失败；
若产品语义是"3 次逻辑调用失败"，熔断会提前一倍触发（可用性风险；反之也更快止损）。

### 1.5 记账是否同事务

`_persist_call`（`llm_client.py:1003-1064`）在**一个** `async with self.db.session()` 中
`session.add(log)` 并调用 `accountant.add_usage(session, ...)`（`:1046-1057`），只有一次
commit。审计脚本用 `FakeAccountant.add_usage` 记录收到的 session 对象并比对，得到
`log_and_usage_same_session=true`。异常被吞掉并记录日志（`:1058-1064`），响应仍返回。

### 1.6 超时/重试是否重复计费/重复请求

- 成功前重试一次：HTTP 2 次、同 request_id、只写 **1** 条成功日志、用量 1，`cost` 只算一次
  （`:907-914` 重试复用 `request_id`；`llm_gateway.py:261-268` 写入 `x-request-id`）。
- 两次都失败：HTTP 2 次、只写 **1** 条 `status="error"` 日志（`cost_credits=NULL`）、
  `add_usage` 0 次，不存在"失败也计费"。
- 配了 `fallback_alias` 时：每个 alias 各自最多 2 次尝试，一次逻辑调用最多 **4** 次 HTTP；
  实测 2 次失败 + 回退成功 = 3 次，全部同 request_id，日志/用量仍只有 1 条：

```
{"case":"llm.provider_fallback_amplification","http_chat_calls":3,
 "same_request_id":true,"fallback_from":"primary","log_rows":1,
 "log_status":["degraded"],"usage_rows":1}
```

- **例外（P1）**：`embed` 按批循环，每批成功后立即记账；若第 2 批连续失败，第 1 批已完成并计费，
  调用方整体重试时会再次发送第 1 批。实测：

```
{"case":"llm.embed_partial_failure_retry","error_code":"llm_unavailable",
 "first_attempt":{"calls":3,"log_rows":2,"usage_rows":1},
 "calls_after_retry":6,"batch_sizes_after_retry":[100,100,100,100,100,50],
 "total_log_rows":5,"total_usage_rows":4,"vectors":250}
```

250 条文本首轮 3 次调用（batch1 成功、batch2 两次失败重试），重试后累计 6 次调用；
`batch#1` 的 100 条被重复计费/重复发送。

### 1.7 本机开销（不含网络）

200 次成功 `chat`（fake gateway 直接返回，含 PII、预算、记账、熔断）：

```
{"case":"llm.chat_overhead","runs":200,"http_chat_calls":200,
 "mean_ms":0.305,"p50_ms":0.301,"p95_ms":0.48,"max_ms":0.625,
 "db_sessions":400,"log_rows":200}
```

即每次调用固定 2 个 DB 会话（`_space_model_config` 查 `space_llm_config` + `_persist_call`），
约 0.3 ms 的进程内开销（SQLite/fake session 口径，不含网络与真实 DB）。

---

## 2. 云解析：`DocumentPipeline` → `adapters/parse/*`

测试方式：真实 `DocumentPipeline` + 真实 `ConfigRegistry`（仓库 `defaults.json`）+ 临时 SQLite
（`Base.metadata.create_all`）；仅 provider 边界注入 fake，并用 `NoNetworkClient.request()`
抛异常来证明"0 HTTP"。时钟可推进，不 sleep。

### 2.1 默认配置：submit 次数

- 文本（`text/markdown`）：路由落到 `page_type_overrides.text` 的
  `primary=cn_doc_parse`（disabled）+ `fallback=text_passthrough`；`cn_doc_parse` 在
  `registry.resolve` 的 `enabled` 检查处（`registry.py:86-87`）直接 `ProviderDisabled`，
  **provider 从未被构建**，随后走本地 `text_passthrough`：

```
{"case":"parse.default_config_text","status":"succeeded","channel":"text_passthrough",
 "cloud_provider_builds":0,"cloud_submit_calls":0,"local_submit_calls":1,
 "local_poll_calls":1,"http_requests":0,"chunk_count":2}
```

- 二进制（`application/pdf`，无文本）：`general_vl`/`cn_doc_parse` 均 disabled，0 构建、0 submit、
  0 HTTP，任务按 `provider_disabled` 失败：

```
{"case":"parse.default_config_binary","status":"failed","error_code":"provider_disabled",
 "channel_skipped":{"general_vl":"disabled","cn_doc_parse":"disabled"},
 "cloud_provider_builds":0,"cloud_submit_calls":0,"http_requests":0}
```

结论：默认配置下云解析 submit = **0**（文本不会去云端；二进制直接报"通道未配置"，也不会发请求）。

### 2.2 `enabled=true / live=false`

用配置把 `edu_mark_agent` 打开但 `live=false`，路由显式指向它：

```
{"case":"parse.enabled_true_live_false","status":"failed","error_code":"provider_disabled",
 "cloud_provider_builds":1,"provider_submit_invocations":1,
 "provider_poll_invocations":0,"http_requests":0,"local_submit_calls":0}
```

HTTP **0** 成立：`live` 闸门在 `HttpJsonParseProvider.submit` 内、`_send` 之前
（`http_json.py:391-402`），`client.request` 一次都没被调用。但代价是：候选筛选
（`pipeline.py:692-705`）只检查 registry 的 `enabled`，不看 `live`，因此仍会 **构建 provider 1 次
并调用 submit 1 次**（随后抛 `not_live`），且 `attempt_count` 已在调用前 +1
（`pipeline.py:824-828`）。若存在 fallback 通道，还要再走一轮重新排队。

### 2.3 fake live provider 完整任务：submit/poll/间隔/幂等

注入一个真实的可运行 fake（`submit` 返回 `ext-audit-1`；poll 序列
`pending → pending → succeeded`）：

```
{"case":"parse.fake_live_full_task","steps":[
  {"step":"enqueue","status":"queued","submit":0,"poll":0},
  {"step":"advance#1","status":"polling","submit":1,"poll":1,"next_poll_in_s":10.0},
  {"step":"duplicate_process_same_clock","status":"polling","new_submit":0,"new_poll":0},
  {"step":"advance#2_+10s","status":"polling","new_submit":0,"new_poll":1,"next_poll_in_s":20.0},
  {"step":"advance#3_+20s","status":"succeeded","new_submit":0,"new_poll":1}],
 "total_submit_calls":1,"total_poll_calls":3,
 "poll_status_sequence":["pending","pending","succeeded"],
 "local_submit_calls":0,
 "terminal_extra_calls":{"new_submit":0,"new_poll":0},
 "duplicate_enqueue":{"same_task_id":true,"new_submit":0,"new_poll":0,"task_rows":1},
 "parse_after_success":{"new_submit":0,"new_poll":0,"nodes":2},
 "final_status":"succeeded","task_attempt_count":4,"chunk_count":2}
```

要点：

- submit **恰好 1 次**、poll **3 次**；同一时钟重复驱动 `process_task` 0 调用
  （`next_poll_at` 门禁，`pipeline.py:530-533`）；终态后再驱动 0 调用。
- 重复 `enqueue` 同一个 `(document, generation)` 返回同一 task id，`parse_tasks` 仍 1 行
  （幂等键 `pipeline.py:461-464` + 唯一键冲突回收 `:502-511`）。
- 成功后再调 `parse()` 只读快照，0 provider 调用（`:525-528`）。
- **轮询间隔 = 10 s、20 s**，不是配置里的 5 s、10 s：`submit` 先把 `attempt_count` 置 1
  （`:824-828`），首次 `poll` 内 `next_attempt=2`，`backoff_for_attempt(2)` 取
  `backoff_seconds[1]=10`（`options.py:154-162`）。即提交也算一次 attempt，首轮退避整体后移一档。

---

## 3. Redis：`redis_store` + `tool_executor`

用 `CountingKV`/`CountingPipeline` 代理 `InMemoryKV`，`DefaultToolExecutor` 注入 fake
db/config/audit；`build_kv` 用可注入 `client_factory` 计数，确保不碰真实 Redis。

### 3.1 一次 `invoke` 的 get/set 次数

`invoke` 第一步就刷新 kill-switch 镜像（`tool_executor.py:484`），
`_killswitch_candidates` 生成 4 个键：`global`、`space`、`tool`、`agent`
（`:234-248`），`_prefetch_redis_killswitches` 用**一个 pipeline** 发出 4 个 `GET`
再统一 `execute()`（`:250-277`）。

```
{"case":"redis.invoke_policy_missing","kv.get":0,"kv.set":0,"kv.pipeline()":1,
 "pipeline.get":4,"pipeline.set":0,"pipeline.execute":1,"kv_ops_total":6}
{"case":"redis.invoke_full_success", ...同上... ,"allowed":true,"from_cache":false,
 "db_sessions":3,"elapsed_ms":5.28}
```

结论：与预期一致——**1 次 pipeline + 4 次读 + 1 次 execute**，invoke 路径 **0 次写**。
（`set` 只发生在 `set_killswitch`：`:333` → `_mirror_killswitch` `:286`。）

### 3.2 空 URL 是否零连接

`build_kv` 在 `redis_url` 为空时直接返回 `InMemoryKV`（`redis_store.py:539-542`），
连 `redis` 包都不 import（`RedisKV` 的 `_default_factory` 才做 lazy import）：
client factory 0 次、`redis.asyncio` 未出现在 `sys.modules`、0 连接、0.016 ms（两次配置）。

### 3.3 故障降级是否只一次探测

`build_kv` 对 `RedisKV` 只调用一次 `health()`（`redis_store.py:544-553`），失败即
`logger.warning` + 返回 `InMemoryKV`；`RedisKV.health` 内部只 ping 一次（`:497-510`），
不重试、不循环。

- factory 直接抛异常：factory **1** 次、health 探测 1 次 → 降级；降级后 `get/set` 正常、
  没有额外连接尝试，0.56 ms。
- factory 成功但 ping 失败：factory 1 次、ping 1 次 → 降级，0.08 ms。

---

## 4. 问题清单

### P0（能力实现但未接线）

未发现。已确认：

- `build_kv` 在 platform 启动时被调用并注入 `DefaultToolExecutor`
  （`backend/app/modules/platform/module.py:71-88`），不是"死代码"。
- `invoke` 每次都真实读取 Redis 镜像（`tool_executor.py:484`），`set_killswitch` 每次都写镜像
  （`:333`）。
- LLM 的 egress、PII、预算、缓存、熔断、记账、embed 分批均在 `chat/embed` 主路径上被调用；
  本次运行中被逐项计数命中（见第 1 节）。
- 解析的 registry、PII 闸门、路由、idempotency、backoff、chunking 均在 `process_task` 主路径上
  被调用。

### P1（重复 / 口径不一致）

1. **熔断把"重试"计成独立失败**：`llm_client.py:904` 在每次可重试失败都 `record_failure`，
   一次逻辑调用失败 = 2 次；阈值 3 → **2 次逻辑调用即 open**，第 3 次起完全不再发。
   实测 `consecutive_failures=4`、`http_calls_before_each=[2,4,4,4]`。建议：按逻辑调用计数，
   或在同 request_id 的重试中不重复 `record_failure`。
2. **embed 部分失败后整体重试会重复发送/计费已完成批次**：批循环内逐批 `_persist_call`
   （`llm_client.py:600-614`），无"已完成批次"断点/幂等。实测 250 条首轮 3 次 HTTP（1 成功 +
   2 次失败重试），重试后累计 6 次，`batch#1`（100 条）被付费两次。建议：按 `(space, purpose,
   text_hash)` 做批次幂等，或整次 embed 成功后一次性记账。

### P2（优化）

1. **每次 `chat` 固定 2 个 DB 会话**：`_space_model_config` 每次都查 `space_llm_config`
   （`llm_client.py:680-687`），缓存命中路径也先查库；可加短 TTL 缓存，或把缓存查找提前到
   配置查询之前（cache key 只依赖 prompt_version/model 等，可用缓存快照）。
2. **embed 每批一次记账事务**：250 条 = 4 个 DB 会话/3 个事务，建议按调用聚合一条日志或批量写。
3. **云解析首次轮询从 10 s 起**（跳过 5 s）：`submit` 消耗 attempt=1，`backoff_for_attempt(2)`
   取第二档（`pipeline.py:824-828`、`:939-945`，`options.py:154-162`）。若希望首轮快速轮询，
   退避索引应使用"纯 poll 次数"。
4. **`live=false` 仍构建 provider 并调用 submit 一次**：`pipeline.py:692-705` 只按 registry
   `enabled` 选通道，`live` 检查在 provider 内部（`http_json.py:391-402`）。可在
   `registry.resolve` 或候选筛选阶段把 `live=false` 视为 `ProviderDisabled`，避免构建/调用/消耗
   attempt_count。
5. **缓存命中仍写一条 `llm_call_logs`**（`status="cached"`）：审计需要，可考虑异步/批量写，
   避免缓存命中也被 DB 事务拖慢（实测命中 0.27 ms，其中数据库会话占主要部分）。
6. **Redis 探测失败的 client 未显式关闭**：`build_kv` 返回 `InMemoryKV` 前没有
   `await kv.aclose()`（`redis_store.py:544-553`），连接池靠 GC；建议显式关闭。
7. **invoke 在策略不存在时也先做 4 键 Redis 预取**（`tool_executor.py:484`）：被拒绝的调用也付
   1 个 RTT。kill-switch 必须先查，属设计取舍；若在意，可在 policy 缺失的快速失败路径跳过
   镜像预取（需确认安全语义）。
8. **InMemoryKV 也走一次 pipeline**：即使 Redis 未配置，`invoke` 仍执行
   `pipeline()` + 4 `get` + `execute`（纯内存，开销很小）；如追求极致可对
   `InMemoryKV` 走本地短路。

---

## 5. 复现方式（脚本要点）

脚本位于系统临时目录，不在仓库内：

```
%TEMP%\dsh_audit_llm_parse\
  llm_audit.py     # LLM：fake gateway + FakeDB/FakeAccountant + MockTransport 复核
  parse_audit.py   # 云解析：真实 pipeline + 临时 SQLite + fake provider
  redis_audit.py   # Redis：CountingKV + build_kv 注入 factory
  *_result.json    # 本次运行的结构化结果
```

运行（cwd 必须是 `backend`，使用仓库 venv；不联网、不启服务）：

```bat
cd /d E:\个人ai学习与成长系统项目\backend
.venv\Scripts\python.exe %TEMP%\dsh_audit_llm_parse\llm_audit.py
.venv\Scripts\python.exe %TEMP%\dsh_audit_llm_parse\parse_audit.py
.venv\Scripts\python.exe %TEMP%\dsh_audit_llm_parse\redis_audit.py
```

关键手法：

- **LLM**：`SqlLLMClient(..., gateway=FakeGateway(), db=FakeDB(), accountant=FakeAccountant(),
  scrubber=FakeScrubber(), probe_on_startup=False)`。`FakeGateway.chat/embed` 计数即为 HTTP 数；
  `FakeDB` 记录每个 session 及 `add()` 的对象，`FakeAccountant.add_usage` 记录收到的 session
  id，用于证明"日志 + 用量同事务"。另建一个真实 `LLMGatewayAdapter(transport=MockTransport)`
  统计 `POST` 次数与 `x-request-id` 复用。
- **云解析**：`Database(sqlite+aiosqlite:///<tmp>.db)` + `import app.main` 后
  `create_all()`；`ParseProviderRegistry(config, http_provider_factory=...)` 注入
  `CountingProvider` / `NoNetworkClient`；`FakeLiveProvider` 控制 `poll` 序列；
  `Clock` 手动推进 `next_poll_at` 而不 sleep。
- **Redis**：`CountingKV(InMemoryKV())` 统计 `get/set/pipeline/execute`；
  `build_kv(SimpleNamespace(redis_url=...), client_factory=...)` 的 factory 计数用于验证
  "空 URL 0 连接""探测失败只 1 次"。

限制：fake gateway 不含真实网络延迟；SQLite 计时不代表生产 DB；本次运行按仓库默认行为
"未注册 EgressPolicy → 告警并放行"（仅测试隔离态），不影响调用次数；生产必须由
`platform.startup` 绑定 `external_egress`。