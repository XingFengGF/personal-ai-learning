# `ingestion` — 文档解析与混合检索

本项目书 7.2 / 7.3（DOMAIN_MAP §7）的完整实现。对外只注册两个 kernel 契约：

| 契约 | 实现 | 用途 |
|---|---|---|
| `app.kernel.contracts.document.DocumentParser` | `pipeline.DocumentPipeline` | 原始资料 → `ParsedDocument`（带 page/bbox/router_decision） |
| `app.kernel.contracts.retrieval.RetrievalService` | `retrieval.HybridRetrievalService` | 带 `space_id` 的混合检索唯一入口 |

模块边界：**不本地解析 PDF / 不做本地 OCR / 不做本地 embedding**；云解析只经
`app/adapters/parse/` 的 HTTP 适配器；Web 请求内不长轮询。

## 1. 表（DOMAIN_MAP §7.3）

| 表 | 关键点 |
|---|---|
| `source_documents` | 唯一 `(space_id, sha256)`；`metadata` 映射为 `doc_metadata`；`parse_generation` / `index_version` |
| `parse_tasks` | 唯一 `idempotency_key`；`(status, next_poll_at)` 索引；活跃任务部分唯一索引 `(document_id, parse_generation) WHERE status NOT IN (终态)` |
| `knowledge_chunks` | 唯一 `(source_id, parse_generation, content_hash)`；`(space_id, index_version)` 索引；`source_page` / `source_bbox` / `embedding` / `owner_acl` |
| `pii_scrub_logs` | 只记 `entity_count` 与 `policy`，**不存明文** |

## 2. 三层路由（配置在 `parse_routing`，代码零分支）

`routing.select_route` 的选择顺序：

1. 请求显式 `profile`（且该键存在于 `parse_routing`）；
2. 当前学段的 `stage_profiles[stage_tag].parse_profile`；
3. `stage_tag` 自身作为路由键；
4. `parse_routing.default` 或某个条目的 `default: true`；
5. 配置中第一条含 `primary` 的条目（JSON 声明顺序）。

条目字段：`primary` / `fallback` / `min_confidence` / `max_pages` /
`allow_handwriting` / `latex_heavy`。页面数超过 `max_pages` 时首选回退通道
（`reason` 带 `page_limit_exceeded`），但供应商选择永远来自
`parse_providers`。决策结果写进 `parse_tasks.payload.router_decision`。

**选通道**：`task.channel` → `decision.fallback` → 本地 `text_passthrough`（仅文本
来源）。某通道 `enabled=false` 时构造器根本不会被调用（`ProviderDisabled`），
因此不会产生任何网络请求。

## 3. 状态机与 worker

```
queued → submitted → polling → succeeded
   │          │          │
   │          │          ├─ 低置信度 → queued（换 fallback，最多 1 次）
   │          │          ├─ 失败/超时 → 退避后重提，attempt 上限 → failed
   │          └─ 提交失败 → 退避后重提 / failed
   └─ 预算/通道/PII 失败 → failed（终态）
任意活跃态 → SLA（默认 24h / 30min）→ failed
```

* 合法跃迁集中在 `state._ALLOWED`，所有写入口过 `assert_transition`；非法跃迁抛
  `invalid_task_transition`（409）。
* 指数退避 `5/10/20/40/60s`（`backoff_seconds` 可配）；`attempt_count` 超
  `max_attempts` 收敛为 `failed`，错误码 `max_attempts_exceeded`。
* 同一 `(document, parse_generation)` 重复提交返回同一任务（幂等键
  `document:<id>:<generation>`），不会重复建行。
* HTTP 只负责建记录并返回 `task_id`；实际推进由 `BackgroundTasks` 调用
  `process_task(task_id)` 完成（单步推进、可重复调用、终态幂等）。
* 独立 worker：`python -m app.modules.ingestion.worker --once`（扫描一轮）或
  `--interval 5`（常驻）。数据库是唯一事实源。

## 4. PII 硬前置与预算

* 外部通道提交前调用 `platform.PiiScrubber.scrub`；`pii_scrubbed=False`、
  脱敏异常或 scrubber 缺失时**拒绝外发**，任务失败为 `pii_scrubbed_required`。
  仅当 space 显式 `pii_policy.allow_external_raw=true` 才允许原始文本，默认关。
* 适配器拿到的是脱敏文本；入库前用 `restore` 还原，`pii_scrub_logs` 只记数量。
* 预算读 `budget`：`per_doc_max_credits` + 当月 `monthly_credits.parse` 累计；
  超限按 `on_exceed`（`degrade_to_free_tier` 尝试 `free_tier` 通道，`reject`
  直接失败）收敛为 `failed` + `budget_exceeded`，绝不静默。

## 5. 混合检索

* 三路召回：`keyword`（SQL `ILIKE`/`LIKE` 兜底，PostgreSQL 可切 pg_trgm/tsvector，
  代码留注释）、`vector`（`embedding` 有值时 Python 余弦；无 embedding / 无 query
  向量则跳过并在 `routes` 说明）、`metadata`（source/page/chunk_type 过滤）。
* **每条 SQL 都经 `_scope_query` 加 `space_id`**；候选不足只减少召回，绝不去掉
  space 或其它过滤。
* RRF：`score = Σ weight_route / (k + rank)`，`k=60`、权重均可配；稳定排序
  （分数降序，chunk_id 兜底）。
* 缓存：进程内 LRU，key = `space_id + index_version + query + top_k +
  filters_hash + prompt_version`；`index_version` 变化即失效；命中后仍按 space
  二次校验 chunk 归属，校验失败按 miss 重算。
* 返回 `RetrievedChunk`（`chunk_id/source_id/content/score/route/source_page/
  source_bbox/metadata`），`metadata.routes` 记录贡献路数。

## 6. REST（`/api/v1/ingestion`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/documents` | `{name,mime,content_base64?/storage_uri?}`；同 space 同 sha 复用 |
| GET | `/documents` / `/documents/{id}` | 只返回本 space；不回显原文，只给 `text_chars` |
| POST | `/documents/{id}/parse` | 入队并返回 `{task_id,channel,status}`（202） |
| GET | `/parse-tasks/{id}` / `/parse-tasks?status=` | 任务查询 |
| POST | `/parse-tasks/{id}/retry` | 仅 failed/cancelled 且未耗尽尝试次数 |
| POST | `/retrieval/search` | `{query,top_k?,filters?}` → chunks + routes + cached |
| POST | `/chunks/{id}/embed` | 走 `LLMClient.embed`；无提供者时 503 |
| GET | `/parse/config` | 生效路由表、provider 启用状态、budget（**无密钥**） |

## 7. 扩展点：新增一个云解析通道

1. 在 `config_registry.parse_routing` 的某个 profile 里把 `primary`/`fallback`
   改成新的逻辑通道名（如 `my_parser`）；
2. 在 `parse_providers.my_parser` 配 `{"adapter": "adapters.parse.my_parser",
   "enabled": true, "base_url": "...", "live": true}`；
3. 在 `app/adapters/parse/` 增加一个模块，导出 `create_provider(channel, conf)`
   或 `Provider` 类，实现 `submit/poll`（沿用 `ParsePollResult` 形状）。

**不需要改** `DocumentPipeline`、状态机、表结构或 API。仓库内置的四个逻辑通道
当前都解析到占位适配器 `HttpJsonParseProvider`，只有 `live=true` 才真正发请求，
未启用的通道连 httpx 都不会 import。

## 8. 已知边界 / 后续

* 本地 `TextPassthroughProvider` 的 submit→poll 依赖进程内缓冲；worker 重启后
  对 `submitted` 状态的本地任务会走重提（数据库状态仍是事实源）。二进制直传
  对象存储的真实适配器待接。
* `retrieval_metrics` 成本表未在本次数据表清单内，检索成本暂由调用方
  （LLM/解析任务）各自记账；接入云端 rerank 时补表。
* 月度预算只读 `parse_tasks.cost_credits`，与供应商账单的对账 >10% 告警属于
  运维任务，未在模块内实现定时任务。
* `parse_generation` 递增后旧 generation 的 chunk 会保留到新解析成功（随后被
  事务替换），解析期间的检索可能命中旧版本；`index_version` 负责缓存失效。