# 只读性能审计：业务链路 N+1 / 重复查询 / 无缓存 / 全表扫描

- 审计日期：2026-12-05
- 审计对象：`E:\个人ai学习与成长系统项目`，后端 `backend/`（`app/` 223 个模块文件）
- 审计范围：作答链路、选题（AQSE）、检索（RRF）、4 个列表页、后台 worker、`platform/metrics`、三处缓存
- 只读声明：**未改动任何业务代码/配置/测试**，唯一写入文件为本文件；未联网、未启动常驻服务、未安装任何包。
  全部测量在系统临时目录 `%TEMP%\perf_audit\` 的脚本里完成，用 `TestClient` + 临时 SQLite 文件，
  不触碰仓库内任何状态（临时脚本与产物不在仓库内，见 §0）。
- 口径：SQL 次数 = 通过 SQLAlchemy `event.listen(engine.sync_engine, "before_cursor_execute")`
  捕获的**实际下发语句数**（含 `BEGIN`/`SAVEPOINT` 之外的全部 SELECT/INSERT/UPDATE/DELETE；实测未出现显式事务语句被计入）。
  1 次与 3 次均在**同一进程、同一数据库、已 warm 过**的条件下串行调用（SQLite 为 `NullPool`，无连接复用差异）。

### 评分口径

| 标记 | 含义 |
|---|---|
| **A** | 单请求 SQL 数与数据量无关，索引命中，分页/过滤真正下推 |
| **B** | SQL 数常数，但有与空间/租户规模成正比的全量扫描或重复聚合；有缓存但收益有限 |
| **C** | 存在 N+1（SQL 数随知识点/候选数线性增长）或"取全量再切"的分页，随数据增长不可控 |

---

## 0. 复核方法与可复跑命令

复跑环境：`backend\.venv\Scripts\python.exe`（Python 3.12.10，SQLAlchemy 2.0.58，FastAPI 0.165.1）。
脚本位于系统临时目录（非仓库文件）：`harness.py`（建库/播种/计数）、`run_audit.py`（接口矩阵）、
`details.py`（有序语句）、`scaling.py`（选题伸缩）、`probe.py`（作答变体）、`extras.py`、
`explain.py`（`EXPLAIN QUERY PLAN`）、`marginal.py`、`retrieval3.py`。

```powershell
cd $env:TEMP\perf_audit
$env:PYTHONIOENCODING="utf-8"
$py = "E:\个人ai学习与成长系统项目\backend\.venv\Scripts\python.exe"
& $py run_audit.py    # 表 1 的 1×/3× 列
& $py details.py      # 有序语句 + 事件标记
& $py scaling.py      # 选题 K 伸缩
& $py explain.py      # EXPLAIN QUERY PLAN
& $py probe.py        # 作答变体（答错 / E3 / 幂等）与订阅者数量
```

数据集（可复算的规模侧写）：1 个 space（`stage_tag=middle`）、2 个用户（1 个 `platform_role=admin`）、
3 个知识点（`knowledge_nodes` 真实行）、**1206 道**同 space 可见题（6 道绑定 2 个考点，1200 道绑定 1 个考点）、
300 个 `knowledge_chunks`、1 份已解析文档。选择题为 `POST /attempts`（`E1/L0/correct`，2 个考点）。

**快照声明**：本仓库工作树在本轮审计期间被并行修改过（`backend/app/modules/ingestion/retrieval.py`
在 15:11 被改写，`retrieval.py` 的向量回退路换成"count + keyset 分页"）。报告中所有
`ingestion/retrieval.py` 的行号与结论已按**读取时的最新版本重新核对**（检索 SQL 计数在改版前后一致：
未命中 5 / 命中 4），其余被引用的文件行号在收尾时逐条 grep 复验过。

---

## 1. 汇总表（接口 / SQL 次数 / 扫描 / N+1 / 缓存 / 评分）

SQL 列格式为 `1 次 / 3 次`；"3 次"是同一请求重复 3 次的总和（用于验证线性）。

| # | 接口 | SQL（1 次 / 3 次） | 最大表扫描（实测执行计划口径） | N+1 / 重复查询证据 | 缓存 | 评分 | 主要问题 |
|---|---|---|---|---|---|---|---|
| 1 | `POST /api/v1/attempts`（1 个考点） | **15 / 45** | `attempt_events`：该用户**全历史**（索引 `ix_attempt_events_user_created` 扫描 + `USE TEMP B-TREE FOR LAST TERM OF ORDER BY`，上限 `MAX_REPLAY_EVENTS=20000` 行）；`user_knowledge_states`：该用户全部行（`TEMP B-TREE FOR ORDER BY`） | 考点维度 +7 SQL/考点（1 考点 15 → 2 考点 22）；`load_samples` 对同一用户历史**每考点各扫一遍** | 无 | **C** | 全历史重放 × K、写路径每考点 4 次状态读（1 次是全用户扫描）、响应里再按考点回读 |
| 2 | `POST /api/v1/attempts`（2 个考点，稳态） | **22 / 66** | 同上（×2） | 同上；另 `create_review_task` 无 LIMIT 拉该用户**全部 open review 任务**再在 Python 里按 payload JSON 过滤 | 无 | **C** | 同上 + 任务表"取全量再过滤" |
| 3 | `POST /api/v1/attempts`（答错，首次收录） | **27** | 同上 + `tasks` 全 open 集 + `user_question_set_items` | 错题本订阅者 +2 SQL；review 任务扫描 ×2 | 无 | **C** | 同上 |
| 4 | `POST /api/v1/attempts`（E3，24h 复测入队） | **26** | 同上 + `tasks`（retest 扫描 ×2、insert ×2） | `create_retest_task` 同样是"拉全部 open retest 再过滤" | 无 | **C** | 同一题/同一考点在一次作答里被查 2–4 次 |
| 5 | `POST /api/v1/attempts`（同 `client_attempt_id` 幂等命中） | **8** | `questions`、`space_memberships`、`user_knowledge_states` 单行 | 幂等判断排在 4 条权限/题目校验之后 | 无 | **B** | 空转仍付 8 SQL |
| 6 | `POST /api/v1/planning/selection/next`（3 个考点） | **17 / 51** | `questions` 可见集（`MULTI-INDEX OR` 三路索引 + `USE TEMP B-TREE FOR ORDER BY`，固定取 ≤1000 行）；`knowledge_nodes`/`knowledge_edges`/`space_graph_overrides` 每考点 5 条 | **每考点 5 条图查询** → K=10:52、K=20:102、K=40:202、K=60:**287** SQL（见 §2.2 伸缩表） | 无（config 走内存） | **C** | 先修前置依赖查询会随考点数线性膨胀 |
| 7 | `POST /api/v1/ingestion/retrieval/search`（未命中 / 命中） | **5 / 4**；3 次同 query=**12**，3 个不同 query=**15** | `knowledge_chunks`：该 space **全部 chunk**（`ix_knowledge_chunks_space_id` 前导列扫描）+ `USE TEMP B-TREE FOR ORDER BY`；`LIMIT` 只限制输出不限制扫描 | 无 N+1（冷却/过滤均已批量）；但每次检索固定 2 条 `max(index_version)` 聚合 | LRU 128，**命中且计数可查** | **B** | 关键词路不可索引 + 内存排序；命中仍付 4 SQL |
| 8 | `GET /api/v1/questions/` | **4 / 12** | `questions` 可见集**固定取 ≤1000 行**（`_SCAN_CAP`）+ `TEMP B-TREE FOR ORDER BY`，再在 Python 切片 | 分页未下推：`limit/offset` 只作用于内存列表；`knowledge_point_id` 过滤在 SQL 之后；`total=len(records)` | 无 | **C** | 取全量再切；`total` 在 >1000 时**报错值**（实测 1206 行 → `total=1000`，`offset=1000` 返回空页） |
| 9 | `GET /api/v1/attempts` | **2 / 6** | 走 `(space_id,user_id,...)` 索引 + `limit/offset` | 无 | 无 | **A** | 分页与计数均下推（对照组） |
| 10 | `GET /api/v1/planning/tasks/today` | **1 / 3** | `tasks`：`ix_tasks_space_user_status_due` 四列前缀命中 | 无 | 无 | **A** | 单条查询即完成（对照组） |
| 11 | `GET /api/v1/tutor/llm/calls` | **2 / 6** | `ix_llm_call_logs_space_created` + `limit/offset` | 无 | 无 | **A** | 计数+分页均下推（对照组） |
| 12 | `GET /api/v1/platform/metrics` | **13 / 39** | `llm_call_logs` **过去 24h 全窗口**（被扫 4 次）；`parse_tasks`、`agent_tasks`、`pending_confirmations` 全表 `GROUP BY`（无 space 维度） | 同一窗口 4 条独立聚合（status/ tokens / credits / NULL count）+ 2 条 count；12 条 collector 查询**各开一个 session** | 无（每抓取重算） | **B** | 聚合可合并、可短 TTL 缓存 |
| 13 | `python -m app.modules.ingestion.worker --once`（队列为空） | **1** | `ix_parse_tasks_status_next_poll_at` + `LIMIT` | 每任务 `process_task` 另有 1 次 task + 1 次 document 查询（N 任务 = 2N+1） | 无 | **A** | 扫描本身合格；无 space 维度（跨租户批=设计取舍） |
| 14 | `GET /api/v1/planning/load/status`（附带发现） | **9 / 27** | `tasks` 按天各查一次（`window_days=7` → **7 条形状完全相同的 count/状态查询**） | 逐日循环查询，可用一条 `GROUP BY date(due_at)` 取代 | 无 | **C** | 重复查询最直观的一处 |

> 说明：`POST /attempts` 在 PostgreSQL 上还要 +1 SQL/考点（`pg_advisory_xact_lock`，`attempts/service.py:686-690`），
> 即 2 考点 = 24 条。其余计数与语句形状与方言无关。

---

## 2. 逐链路分解

### 2.1 作答链路 `POST /attempts` → 事件 → 状态 → 订阅者

**一次作答（2 个考点、E1 正确）实测 22 条 SQL，按执行顺序：**

| # | 语句归属 | 条数 | 说明 |
|---|---|---|---|
| 1 | `identity.ensure_member` | 1 | `space_memberships` |
| 2 | `questions.get_question_for_attempt` | 1 | `questions` 主键 |
| 3-5 | 同上 → `current_stage` → `identity.get_space` | 3 | `spaces` + `users.platform_role` + `space_memberships`（**为了拿一个稳定的 `stage_tag` 每次付 3 条**） |
| 6 | 幂等预检 `_find_by_client_attempt_id` | 1 | 走 `(space_id,user_id,client_attempt_id)` 索引 ✔ |
| 7-10 | 每考点：`_get_or_create_row` + `load_samples` | 4 | **`load_samples` 一次一条该用户全历史扫描**（2 考点 = 2 次） |
| 11-12 | `INSERT attempt_events` + `UPDATE user_knowledge_states` | 2 | 写事务（两个考点的状态更新列集合相同，被 SQLAlchemy 合并成一次 `executemany`） |
| 13-20 | `attempt.recorded` 订阅者（planning）：每考点 `list_scheduled_states` + `nearest_exam_date` + `review.scheduled` 回写 `get_row` + `UPDATE` | 8 | **写回路径再读一次该用户全部状态 + 再查一次考试**，均 ×K |
| 21-22 | API 层 `_knowledge_state_changes` 回读状态 | 2 | **写事务里刚算出的 `snapshots` 已经通过事件 payload 带出去了，这里又逐考点 `get_state` 重查**（N+1） |

**事件处理数（实测 `EventBus.subscriber_count`）**：`attempt.recorded` **2 个订阅者**
（`planning` 自动排程 + `questions`/`wrongbook`），`review.scheduled` **1 个**（`attempts` 状态回写），
`attempt.corrected` **0 个**。一次 2 考点作答的总交付次数 = `2 + 2×1 = 4` 次 handler 调用。

**跨模块调用数**：同步契约调用 2 个（`IdentityService.ensure_member`、`QuestionBankService.get_question_for_attempt`，
后者内部再调 `IdentityService.get_space`）；事件跨模块订阅 2 个（planning、questions），事件回写 1 个（attempts 自身）。

**同一题/知识点是否重复查询 —— 是，且可枚举：**
- 同一考点的 `user_knowledge_states` 在一次作答里被读 **4 次**：`_get_or_create_row`（写事务，主键）→
  `list_scheduled_states`（planning 排程，读的是**该用户全部**状态）→ `apply_schedule.get_row`（回写，主键）→
  `_knowledge_state_changes.get_state`（响应，主键）。2 考点 ⇒ 8 条状态查询，其中 6 条是主键查询
  （实测 6 条 `AS user_knowledge_states_*` + 2 条无别名，与语句计数一致）。
- 同一题：1 次 `questions` 主键 + 3 条作用域校验（`spaces` / `users.platform_role` / `space_memberships`）；
  这 4 条在**幂等命中时也照付**（实测空转 8 条，见汇总表 #5）。
- `attempt_events`：幂等检查 1 条/请求（`(space_id,user_id,client_attempt_id)` 索引）；
  `load_samples` 1 条/**考点**（另一种形状，扫该用户全历史）；答错时错题本再按
  `(user_id, question_id, kind)` 查 1 条 `user_question_set_items`；更正路径走整体 `recompute`（再扫一遍全历史）。

### 2.2 选题 `POST /planning/selection/next`

- 候选获取：`QuestionBankService.list_candidates(..., limit=200)`（`planning/api.py:663-668`）→
  `questions/service.py:380-398` 实际下发 `LIMIT min(_SCAN_CAP, 200*5)=1000`，再按 `limit=200` **在 Python 里切片**，
  响应 `considered=200`。即 **SQL 取 1000 行只为了用 200 行**（5× 过取），且考点过滤在 SQL 之后。
- AQSE 8 维：`_mastery_gaps` 是**批量**的（1 条 `user_knowledge_states ... IN (...)`）✔；
  `_last_attempts`（冷却）是**批量**的（1 条 `GROUP BY question_id`）✔ —— 这两处做对了。
- **前置依赖 `prereq_gap` 是 N+1**：`selector.py:645` 在候选循环里调用，`scheduler.py:246-257` 每次做
  1 次 `graph.prerequisite_ids`（内含 `knowledge_nodes` 存在性、`graph_version`、`knowledge_edges`、`space_graph_overrides`
  共 5 条）+ 每个前置考点 1 次 `states.get_state`。selector 里只有一个 `prereq_cache`（按考点缓存），
  因此 SQL 数 ≈ **5 × 候选里出现的不同考点数**。

实测伸缩（60 题/考点，`considered` 触及 200 上限后趋平）：

| 候选里不同考点数 K | 候选题数 | `considered` | 总 SQL | 其中图查询 |
|---|---|---|---|---|
| 3 | 60 | 60 | **17** | 12 |
| 10 | 200 | 200 | **52** | 40 |
| 20 | 400 | 200 | **102** | 80 |
| 40 | 800 | 200 | **202** | 160 |
| 60 | 1200 | 200 | **287** | 228 |

斜率 ≈ 5 SQL/考点。默认配置下 `aqse.cooldown_days=0`、`task_profiles.*.exclude_recent_days=0`，
所以**冷却查询默认根本不会被调用**（`needed = recent_days > 0`，`selector.py:603-605`）；
显式设 `cooldown_days=7` 后只 +1 条 SQL（批量，符合预期）。

### 2.3 检索 `POST /ingestion/retrieval/search`

| 阶段 | 未命中 | 命中（有 10 个 chunk） |
|---|---|---|
| 缓存 key 计算：`max(knowledge_chunks.index_version)` + `max(source_documents.index_version)` | 2 | 2 |
| 关键词路（`LIKE` 全 space 扫描 + 排序，`LIMIT 50`） | 1 | — |
| 向量路就绪探测（`knowledge_chunks.embedding IS NOT NULL ... LIMIT 1`） | 1 | — |
| 命中后 id 复核（`... WHERE id IN (10 个)`） | — | 1 |
| RRF 融合 | 0 | 0 |
| 指标写入 `INSERT retrieval_metrics`（**独立 session**） | 1 | 1 |
| **合计** | **5** | **4** |

- **是否全表扫描**：关键词路是 `lower(content) LIKE '%q%' OR lower(coalesce(title,'')) LIKE '%q%'`
  （`retrieval.py:345-353`），执行计划为 `SEARCH knowledge_chunks USING INDEX ix_knowledge_chunks_space_id (space_id=?)`
  + `USE TEMP B-TREE FOR ORDER BY` —— 即**扫该 space 全部 chunk、再全量排序、最后才 LIMIT 50**。
  `knowledge_chunks` 上只有 `(space_id)` 与 `(space_id, index_version)` 两个索引，没有 FTS/trigram。
- **召回缺陷（同时是效率问题的另一面）**：整串 query 作为一个 `LIKE` pattern，多词查询
  `"光合作用 叶绿体"` 命中 **0** 条（内容里两词之间还有别的字），单词查询才命中 50 条上限。
- **缓存命中路径**：`routes.status="cache_hit"`、`cached=true`，并落 `retrieval_metrics.route='cache_hit'`、
  `cached=1`，因此**命中率是可统计的**（`GET /ingestion/retrieval/metrics`）。key 正确：
  `(space_id, index_version, prompt_version, query, top_k, sha256(filters))`（`retrieval.py:946-964`），
  `index_version` 取 chunk 与 document 两个 max 的较大值，re-parse 会自然失效；config 变更另有
  `register_listener(invalidate_cache)` 兜底（`ingestion/module.py:36`）。
- **改进空间**：命中路径仍有 2 条全 space `max()` 聚合 + 1 条复核 + 1 条指标写入 = 4 SQL，
  与未命中的 5 SQL 只差 1 条 —— 缓存省下的是扫描与排序，不是 SQL 往返。
- **未在本轮触发但已计入评估的分支**：向量回退路（`_jsonb_vector_route` → `_score_vector_candidates`，
  `retrieval.py:455-524`）在**当前工作树**已改为"先 `count(*)`，再按 `(id)` keyset 每页 500 行精确余弦、
  上限 `vector_candidate_cap=5000`"。因此有 embedding 的 space 上检索 SQL 数 =
  `5 + 1(count) + ceil(min(N,5000)/500)`（300 chunk → 8 条；≥5000 chunk → 16 条）。
  本轮数据集没有 embedding 行，故实测仍是 5/4，但选型时应按这个公式估算；该路径的收益是召回正确性
  （旧实现只对最近 50 行算余弦），代价是每页一次往返 —— 值得把 `batch_size` 调大（如 2000）来减少往返。

### 2.4 列表页

| 接口 | 分页是否真下推 SQL | `total` 是否可信 | N+1 |
|---|---|---|---|
| `GET /questions/` | **否**：`LIMIT _SCAN_CAP(1000)` 无 `OFFSET`，Python 切片（`questions/service.py:433-451`） | **否**：`total = len(records)`，>1000 时恒为 1000（实测 1206 行 → `total=1000`；`offset=1000` 返回空页，第 1000 条之后**永远不可达**） | 无（`_record()` 是纯函数） |
| `GET /attempts` | 是：`count()` + `limit/offset`（`attempts/service.py:1110-1124`） | 是 | 无 |
| `GET /planning/tasks/today` | 是（单条、无分页需求） | 是 | 无 |
| `GET /tutor/llm/calls` | 是：`count()` + `limit/offset`（`tutor/api.py:529-543`） | 是 | 无 |

`GET /questions/` 的可见性谓词本身是三条分支 OR（`_visible_clause`，`service.py:953-976`），执行计划为
`MULTI-INDEX OR` + `USE TEMP B-TREE FOR ORDER BY`；`created_at` 上没有索引，因此 1000 行要**全量排序**。

### 2.5 后台 / worker 与 metrics

- **worker 每轮**：`due_task_ids` 1 条（`ix_parse_tasks_status_next_poll_at` + `ORDER BY next_poll_at NULLS FIRST` + `LIMIT`），
  候选量 = `worker_batch_size`（默认 50，实测 `limit=20`）。每任务 `process_task` 另开 session：
  1 次 task + 1 次 document，之后每个状态步进再若干次（provider 调用不计入）。扫描侧没有可优化的全表。
- **`platform/metrics` 每次请求 13 条**：`db.ping` 1 + `max(parse_tasks.updated_at)` 1 + `GROUP BY status` 1 +
  `llm_call_logs` 4 条窗口聚合 + `agent_tasks` 1 + `llm_call_logs` 2 条窗口 count + `pending_confirmations` 1 +
  `agent_tasks awaiting` 1（另有 1 条 `users` 由 admin 依赖产生）。
  `_scalar()`/`_rows()`（`metrics.py:316-323`）**每条查询各开一个 session/事务**，12 条 collector 查询 = 12 次事务开销；
  `llm_call_logs` 的同一个 24h 窗口被扫 4 遍（status group / tokens / credits / unpriced），
  再加 `collect_agent_activity` 里 2 条（total / failed）= **6 遍**。

### 2.6 缓存现状核实

| 缓存 | 实现 | 命中是否可观测（计数） | TTL | key 正确性 | 结论 |
|---|---|---|---|---|---|
| **LLM 精确缓存** | 进程内 `_LruCache(256)`（`llm_client.py:140-175`），`OrderedDict` + `RLock` | 仅内存计数器 `hits/misses`（**未暴露到任何 API/指标**）；DB 侧每次命中写 1 行 `llm_call_logs(status='cached', cached=true)`，可经 `GET /tutor/llm/calls` 计数 | **无 TTL**（只按 LRU 淘汰） | ✔ `space_id + task_type + prompt_version + sha256(messages/model_alias/temperature/max_tokens/json_schema)`（`llm_client.py:786-817`）；导师对话/解析/报告**禁止缓存**（`CACHE_FORBIDDEN_TASK_TYPES`）；SEMANTIC 策略在 V1 降级为 EXACT | 命中真的省 token，但**每次命中仍付 1 次 INSERT**；跨进程不共享（多 worker 各自 cold） |
| **检索缓存** | 进程内 `RetrievalCache(128)`（`retrieval.py:89-130`），单例（module startup 注册） | ✔ `routes.status=cache_hit` + `retrieval_metrics.route/cached` 落库 | 无（靠 `index_version` + config listener 失效） | ✔ 见 §2.3 | 有效；命中仍 4 SQL，收益主要在扫描/排序 |
| **模型列表 TTL** | 网关适配器 `_models_cache`（`llm_gateway.py:506-535`） | ✔ 响应字段 `cached=true`；`force=true` 绕过 | ✔ `APP_GATEWAY_MODELS_TTL_S`（默认 60s，`ttl<=0` 关闭） | ✔ 无参数 key（单网关单目录） | 正确；但 `_models_catalog` 在**没有注册 LLMClient** 的装配下会 `force=True`（`tutor/api.py:214`），该路径永远不命中 |
| 作答 / 选题 / 列表 | **无任何缓存** | — | — | — | Redis/KV 只被 `platform/tool_executor`（killswitch 镜像）与熔断器使用，**上述链路完全未接** |

---

## 3. Top 10 优化项

优先级依据：P0 = 明确 N+1 或"取全量再切"、随数据增长不可控；P1 = 可索引/可批量/可合并；P2 = 微优化。

### P0-1 `load_samples` 对同一用户全历史每考点各扫一遍
- 位置：`backend/app/modules/attempts/service.py:309-347`（查询 329-337），调用点 `:497`（`apply_event` 内）
- 证据：执行计划 `SEARCH attempt_events USING INDEX ix_attempt_events_user_created (user_id=?)` +
  `USE TEMP B-TREE FOR LAST TERM OF ORDER BY`；`WHERE` 只有 `user_id`，`limit(MAX_REPLAY_EVENTS=20000)`，
  考点过滤在 **Python 侧**（`_event_involves`，`:294-297`）。2 考点 = 2 次全历史扫描，边际 +1 SQL/考点。
- 建议：把"取样本"改成一次批量：`WHERE user_id=? AND (knowledge_point_id IN (:kps) OR knowledge_point_ids ??? :kps)`
  （PG 用 `jsonb ?|` + GIN，SQLite 用 `json_each`），在事务内**一次取回**所有受影响考点的样本再按考点分组；
  `apply_event` 改为接受 `samples` 参数。预期：2 考点 2 条 → 1 条，且扫描量不再 ×K。
  更彻底的做法：写路径不需要 `replay` 历史（增量 Beta 已经在 `row.evid_a/evid_b` 里），
  `replay` 只为 `_merge_flags` 的历史标记——把 E2/E3/E4/E5 标记落成 4 个小计数列即可彻底去掉这次扫描。

### P0-2 选题的 `prereq_gap` 是考点维度的 N+1（K=60 → 287 SQL）
- 位置：`backend/app/modules/planning/selector.py:645-648`（循环内调用）、`:366-388`；
  `backend/app/modules/planning/scheduler.py:228-269`（每次 5 条图查询：`:246` `graph.prerequisite_ids`、`:257` `states.get_state`）
- 证据：§2.2 伸缩表，斜率 5 SQL/考点；`considered` 达到 200 后仍继续增长（K=60 → 287）。
- 建议：selection 前置**一次**批量加载：① 候选考点集合的 `knowledge_edges`（`from_node_id IN (...)` + `relation_type='prerequisite'`）
  与 `space_graph_overrides`；② 一次 `list_states` 取所有前置考点的状态（已是现有能力）。
  然后把 `prereq_gap` 改造成纯函数 `prereq_gap_from(graph, states, kp)`。预期：`5K` → **2–3** 条常数 SQL。
  同一改造可复用到 `GET /planning/due`、`/capacity/*`（都走 `SchedulerKernel.prereq_gap`）。

### P0-3 `GET /questions/` 分页与计数未下推（且 `total` 是错值）
- 位置：`backend/app/modules/questions/service.py:433-451`（`LIMIT _SCAN_CAP` 438 / `total = len(records)` 450 / 内存切片 451）、
  `:59`（`_SCAN_CAP = 1000`）；路由 `backend/app/modules/questions/api.py:286-303`
- 证据：实测 1206 行可见题 → `limit=10` 时 `total=1000`；`offset=1000` 返回 `items=[]`，第 1000 条之后不可达。
  执行计划 `MULTI-INDEX OR` + `USE TEMP B-TREE FOR ORDER BY`（无 `created_at` 索引）。
- 建议：`SELECT count(*)` 与 `SELECT ... ORDER BY created_at DESC, id LIMIT :limit OFFSET :offset` 分开下推；
  `knowledge_point_id` 过滤改为 SQL 谓词（PG `knowledge_point_ids @> :json` + GIN；SQLite `json_each`）；
  为 `questions(created_at, id)`（或 `(scope, space_id, stage_tag, created_at)`）补索引以消掉临时排序。
  这会同时修掉"分页取不到第 2 页"的用户可见缺陷。

### P0-4 `create_review_task` / `create_retest_task`：无 LIMIT 拉全部 open 任务再 Python 过滤
- 位置：`backend/app/modules/planning/tasks.py:583-596`（review）与 `:537-550`（retest）
- 证据：`SELECT tasks... WHERE space_id=? AND user_id=? AND task_type=? AND status IN (...)`，
  **没有 `knowledge_point_id` 条件、没有 `LIMIT`**，随后逐行 `payload.get("knowledge_point_id")` 比对；
  一次作答里按考点各调一次（E3 时实测 2 条该查询 + 2 条 INSERT）。
- 建议：把 `knowledge_point_id`（`task_type`/`status` 已有索引）提升为**独立列**并加唯一约束
  `(space_id, user_id, task_type, knowledge_point_id, due_at) WHERE status IN (open...)`，
  幂等交给数据库（`INSERT ... ON CONFLICT DO NOTHING` / `IntegrityError` 收敛，与错题本同一套写法）。
  过渡方案（0 迁移）：PG `payload->>'knowledge_point_id' = :kp` + `payload` 上的 GIN，SQLite `json_extract`。

### P0-5 写回路径每考点重读"该用户全部状态"
- 位置：`backend/app/modules/planning/auto_schedule.py:123-126`（`load_scheduled_states` 在 `schedule_point` 内）
  → `backend/app/modules/attempts/service.py:1213-1273`（查询 1250-1256，`limit=MAX_REPLAY_EVENTS`，
  `ORDER BY next_review_at ASC`，独立 session）
- 证据：执行计划 `SEARCH user_knowledge_states USING INDEX (user_id=?)` + `USE TEMP B-TREE FOR ORDER BY`；
  一次 2 考点作答里出现 2 次（外加 `apply_schedule` 的 2 次单行 `get_row`）。
- 建议：`AttemptRecordedHandler._schedule_reviews` 在循环**之前**取一次 `load_scheduled_states`，
  把 `state=` 传给每个 `schedule_point`（函数已支持 `state` 形参，`auto_schedule.py:109`）。
  顺带消除 `nearest_exam_date` 的 ×K（`:686-714` 每次一条 `exam_dates`），改为循环外取一次。
  预期：2 考点由 4 条降为 2 条，且不再全表排序。

### P1-6 响应里的 `knowledge_state_changes` 逐考点回读（重复查询）
- 位置：`backend/app/modules/attempts/api.py:153-190`（循环 172、`get_state` 177）
- 证据：2 考点 = 2 条 `user_knowledge_states` 主键查询（汇总表 #1 的 #21-22），而**同样的快照在写事务内
  已经算出并放进事件 payload**（`_event_payload` → `knowledge_state_changes`）。
- 建议：`AttemptEventOut.metadata["knowledge_state_changes"]` 直接由 `_to_out` 携带（或让 `record/correct`
  返回 `(out, snapshots)`），API 层不再查库。预期：-1 SQL/考点，并让幂等命中路径也能返回真实快照。

### P1-7 关键词路：`LIKE '%q%'` 全 space 扫描 + 内存排序 + 多词整串匹配
- 位置：`backend/app/modules/ingestion/retrieval.py:329-353`
- 证据：§2.3；`candidates=0`（多词）vs `candidates=50`（单词）；执行计划确认 space 级扫描 + `TEMP B-TREE`。
- 建议：PostgreSQL 侧用 `tsvector`（`to_tsvector('simple', content) @@ websearch_to_tsquery(...)`）或
  `pg_trgm`（`content % :q ORDER BY similarity(content, :q)`）+ GIN/`gist_trgm_ops` 索引；
  最低成本改进：把 query 按空白切词后 `OR` 各词（避免多词全 0 命中），并把 `ORDER BY created_at`
  换成 `ORDER BY rank`（`created_at` 排序对召回无意义，却强制全量排序）。

### P1-8 每次检索的 2 条全 space `max(index_version)`（缓存 key 计算）
- 位置：`backend/app/modules/ingestion/repository.py:143-159`，调用点 `retrieval.py:238`
- 证据：命中/未命中都会执行（汇总表 #7）；`knowledge_chunks` 侧可走覆盖索引，
  `source_documents` 侧只有 `space_id` 单列索引，`max(index_version)` 需扫该 space 全部文档行。
- 建议：把"索引版本"物化成 space 级计数器（re-parse 时 `UPDATE ... SET version=version+1` 或 Redis `INCR`），
  或给 `source_documents(space_id, index_version)` 加索引；再叠加 5–15s 进程内 TTL。
  预期：2 条聚合 → 0（缓存命中时）。

### P1-9 `/metrics` 的重复聚合与逐条事务
- 位置：`backend/app/modules/platform/metrics.py:414-479`（`collect_llm`）、`:482-528`（`collect_agent_activity` 的 LLM 部分）、
  `:316-323`（`_scalar`/`_rows` 每条查询一个 session）
- 证据：13 条/次（12 条 collector + 1 条 admin 依赖的 `users` 查询）；`llm_call_logs` 同一 24h 窗口被扫 6 遍。
- 建议：① 一条 `SELECT status, count(*), sum(input_tokens+output_tokens), sum(cost_credits), count(*) FILTER (WHERE cost_credits IS NULL) ... GROUP BY status` 取代 4 条（agent 里那 2 条 count 可复用同一结果）；
  ② 一个 session 内跑完整个 collector（`async with db.session()` 复用）；
  ③ 给 `collect_all` 加 5s 结果缓存（Prometheus 抓取间隔 15s，缓存完全安全）。
  预期：13 → **7–8** 条、事务 12 → 1；叠加 5s 缓存后稳态接近 0。

### P2-10 `evaluate_load` 逐日循环查询（7 条同形 SQL）
- 位置：`backend/app/modules/planning/tasks.py:1608-1626`（循环 1610、`_day_completion` 1612）
- 证据：`GET /planning/load/status` = 9 SQL，其中 **7 条形状完全相同**（只有日期区间不同）。
- 建议：单条 `SELECT date(due_at) AS d, count(*) FILTER (...) ... WHERE due_at >= :since GROUP BY 1`，
  在 Python 里补零日。预期 7 → 1。

---

## 4. 附录：其他发现（P2 级，未进 Top 10）

| 位置 | 问题 | 建议 |
|---|---|---|
| `questions/service.py:380-398` | `list_candidates` 取 `min(1000, limit*5)` 行只为返回 200 行（5× 过取），考点过滤在 Python | 考点过滤下推后 `LIMIT :bounded`（与 P0-3 同一改造） |
| `tutor/llm_client.py:669-687`、`billing.py:194-206` | 每次 LLM 调用各 1 条 `space_llm_config` / `space_cost_monthly` 单行查询 | 按 config 版本号做 60s 进程内缓存 |
| `tutor/llm_client.py:140-175`、`:328-357` | LLM 缓存**无 TTL**；摘要内容变更但 `prompt_version` 未升会命中旧答案；`hits/misses` 未外露 | 加 TTL（如 24h）+ 把 `hits/misses` 暴露为 gauge；命中仍写 1 行 DB（可接受，用于计费/审计，但可考虑异步批写） |
| `attempts/service.py:881-895`、`:904-907` | 幂等命中前已完成成员/题目/身份校验（8 SQL） | 先按 `(space_id,user_id,client_attempt_id)` 查事件，命中即返回（唯一约束仍兜底） |
| `questions/service.py:237-267` | `current_stage` 每次 `identity.get_space`（3 SQL：space + platform_role + membership）只为取 `stage_tag` | 按 space 做 60s 缓存，或把 `stage_tag` 放进请求上下文（middleware 已解析 token） |
| `attempts/service.py:1099-1106` | `cast(knowledge_point_ids, String).like('%"kp"%')` 非 sargable | PG `knowledge_point_ids @> :json` + GIN（与 P0-1 同一索引） |
| `ingestion/retrieval.py:874-900` | 每次检索再开一个 session 写 `retrieval_metrics`（同步、在请求内） | 已是 best-effort；可改为队列/批量写，避免每次多一次事务 |
| `attempts/service.py`（`Events.ATTEMPT_CORRECTED` 无订阅者） | 更正事件不触发重排（`review.scheduled` 不发），功能缺口而非性能问题，但会让"重算后仍需手工 `/schedule/from-state`" | 若补订阅者，注意沿用 P0-2/P0-5 的批量写法，勿再引入 ×K |

## 5. 方法与覆盖限制

1. 测量在 **SQLite + TestClient（同进程）** 完成，因此**延迟数字不具代表性**（未使用），结论全部基于
   **SQL 条数与执行计划形状**；PG 上与 SQLite 的差异只有：`pg_advisory_xact_lock`（+1/考点）、
   `jsonb`/GIN 谓词、以及 `ILIKE` 的等价语义。
2. "最大表扫描"以 `EXPLAIN QUERY PLAN` 的 `SCAN`/`SEARCH ... USING INDEX` + `TEMP B-TREE` 判定，
   行数无法从 SQLite 游标直接读出，故用"固定上限 + 数据集规模（1206 题 / 300 chunk / 20000 事件上限）"表达；
   `total` 与 `offset` 的实际返回值已作为可复核证据。
3. 未触发真实 LLM/检索网关：LLM 缓存的"命中"是静态代码判定 + DB 日志字段可观测性验证，
   没有做真实 token 计费对比；`_space_model_config`/`guard`/`_persist_call` 的 SQL 数为静态计数
   （各 1 条，与 `POST /attempts` 的实测风格一致）。检索的向量回退路因数据集无 embedding 行未触发，
   其 SQL 数按当前实现公式给出（见 §2.3 末条），未实测。
4. worker 的"每任务"成本用代码路径计数（1 task + 1 document + 步进），未构造真实的 queued→submitted→polling
   全流程（那会引入 provider 调用，超出只读/离线约束）。
5. 未审计：`diagnosis`、`assessment`、`memory`、`projects`、`evaluation` 等模块（不在本次 6 个重点内），
   它们的 `list_*` 里仍可能有个别"取全量再切"的写法，建议下一轮用本报告 §0 的脚本骨架批量扫。