# 后端核心链路运行时审计（进程内 TestClient，只读）

- 审计对象：`E:\个人ai学习与成长系统项目\backend`
- 方式：进程内 `TestClient(app)`（`create_app()` + lifespan + 临时 SQLite `create_all`），
  用 monkeypatch 计数包装真实实现类，逐步发真实 HTTP 请求并直接 SQL 查临时库
- 约束：未改任何仓库代码/测试/配置；未起服务、未联网；临时脚本放在 `%TEMP%`，跑完已删除
- 审计时间：2026-12-04
- 结论一句话：**identity / questions / attempts / planning-selection / tutor / ingestion
  主链路都真的被调用并落库；但事件总线在生产装配下是空的（0 订阅者），
  `attempt.recorded`（含 E3）与 `review.scheduled` 都是"只发不收"，
  复测入队与复习排程没有闭环。**

---

## 0. 环境基线

| 项 | 结果 |
|---|---|
| 解释器 | `backend/.venv/Scripts/python.exe` → CPython 3.12.10（项目锁定的 uv venv） |
| 依赖 | fastapi 0.165.1 / starlette 1.10.0 / httpx 0.29.0 / sqlalchemy 2.0.54+ / aiosqlite 0.22.1 |
| 现有测试基线 | `601 passed in 339.88s (0:05:39)`（`python -m pytest -q`，全量） |
| 系统 Python 3.10 | 无法跑该测试套件：`ModuleNotFoundError: pytest_asyncio`；且 `pyproject.toml` 的 `filterwarnings` 引用 `starlette.exceptions.StarletteDeprecationWarning`，与 starlette 0.46 不兼容。**结论：只能在该 venv 内复现。** |

> 说明：本轮只做"链路是否被调用并生效"，不做业务正确性/性能结论。

---

## 1. 总表（每一步都是真实 HTTP + 真实 SQL 查库）

| # | 环节 | 期望 | 实际（请求码 / DB 行数 / 计数值） | 结论 |
|---|---|---|---|---|
| 1 | 应用构建 + lifespan | 10 个模块全部 startup，无降级 | `app.modules` = evaluation, example, identity, knowledge, platform, questions, attempts, ingestion, planning, tutor；`startup_error=None`，`load_errors=[]` | ✅ |
| 2 | 注册 → 激活 → 登录 | 注册 201（inactive）；管理员激活 200；登录 200 发 JWT | `register` 201 `is_active=false, platform_role=student`；`admin/users/{id}/activate` 200 `is_active=true`；`login` 200 `expires_in=900` | ✅ |
| 3 | 建 space（stage=middle） | 201，且 `stage_tag` 注入 `ConfigRegistry` | `create_space` 201 `stage_tag=middle`；`switch-space` 200；`/auth/me` 返回 `current_space_id` | ✅ |
| 4 | 知识点 + 公共题 | 201×2 / 201×3，public 题自动 published | `knowledge/nodes` 201×2；`questions/` 201×3 `scope=public,status=published,version=1,quality_grade=C`（随后 DB 置 A 作为正式测评前置条件） | ✅ |
| 5 | 作答 E1 | 200 + `attempt_events` 1 行 + `user_knowledge_states` 行 + `evidence_weight=1.0` + `mastery_level` 非空 | 200；`attempt_events=1`；`user_knowledge_states=2`（两个知识点各一行）；`evidence_weight=1.0`；`mastery_level=preliminary`；`evid_a=1.0,evid_b=0.0,n_ind=1` | ✅ |
| 6 | 幂等（同 `client_attempt_id`） | 同 `attempt_id`，不新增行 | 200；`attempt_id` 完全相同；`attempt_events` 仍 = 1 | ✅ |
| 7 | 认知状态查询 | 200，返回 Beta 后验 | `states/knowledge` 200：`mastery_prob=0.6667, uncertainty=0.3755, independent_sample_count=1, mastery_level=preliminary, provisional=true` | ✅ |
| 8 | **E3 作答 → 变式/延迟复测入队** | 按项目书 §7.4，E3 后应产生复测任务 | 200；`evidence_weight=0.2`；**`tasks` 总数 = 0、`retest` = 0**；同时 E3 未污染后验（`evid_a/evid_b/n_ind` 与 E1 后一致） | ❌ |
| 9 | AQSE 选题 | 200，从真实题库挑题并打分 | `selection/next`（practice）200 `considered=3`，返回 3 题，`score=0.623`，`reason=mastery_gap=0.333;difficulty_fit=0.800;novelty=1.000;cost=0.700`；`formal_assessment` 同样 200/3 题（grade A 前置） | ✅ |
| 10 | 今日任务 | 200，含刚建的任务 | 建任务前 `list[0]`；`POST /planning/tasks`（`task_type=new`）201；之后 `tasks/today` = `list[1]` | ✅ |
| 11 | **复习排程** | 算出 `next_review_at` 且回写状态/生成到期任务 | `schedule/review` 200 `next_review_at=2026-12-06T…, step=1, algorithm=fixed_interval`；**但 `user_knowledge_states.next_review_at` 仍为 NULL、`sched_step=0`、`schedule_reason=NULL`；`GET /planning/due` = `list[0]`** | 🟡 |
| 12 | tutor 会话 + L0 轮 | L0 明确不调模型 | `sessions` 200（`policy=adaptive_L0L3, solution_view=after_attempt, max_hint_level=2`）；`turn` 200 `reply_source=rule`，`SqlLLMClient.chat` 计数 **+0** | ✅ |
| 13 | tutor L1 轮 | 必须经过唯一出口 `LLMClient.chat` | 200 `reply_source=llm`，`chat` 计数 **+1**，`task_type=tutor_economy, messages=5` | ✅ |
| 14 | 真实网关（未配置） | 不 500，降级为友好失败并记账 | `llm/health` 200 `gateway_reachable=false, degraded=true`；`turn` 200 `reply_source=degraded`；`llm_call_logs=1` | ✅（降级正确） |
| 15 | `solution` 按 `solution_view` 返回 | `after_attempt` 未作答拒绝、作答后放行并触发 E3 复测 | 未作答 403 `solution_not_available, reason=attempt_required`；置 `attempt_submitted=1` 后 200 `solution_view=after_attempt, evidence_type=E3, retest_triggered=true`，`tasks` 新增 1 条 `retest`（due=+24h） | ✅ |
| 16 | ingestion 文档 → 解析 → 检索 | 201 → 202 → 终态 succeeded → 同 space 命中 | `documents` 201；`parse` 202 `channel=edu_mark_agent`；轮询 task = `succeeded / text_passthrough / attempt_count=2 / parser_confidence=1.0`；`knowledge_chunks=1`；`retrieval/search("ZZAUDIT")` 200 命中 1 chunk（`route=keyword, fused=1`） | ✅ |
| 17 | 检索 space 隔离 | 另一 space 搜同一 query 必须空 | 切到 space B 后同 query：200 `chunks=[]`、`keyword.candidates=0`、`index_version=0` | ✅ |
| 18 | 服务注册矩阵 | 14 个契约全部 `has()` | 16/16 全部 `has=true`（见 §2） | ✅ |
| 19 | **事件订阅** | `attempt.recorded` / `review.scheduled` 至少各 1 个消费者 | `app.state.events._handlers == {}`；`subscriber_count`：`attempt.recorded=0, attempt.corrected=0, attempt.e3=0, review.scheduled=0, module.started=0, module.stopped=0, config.changed=0` | ❌ |

---

## 2. 服务注册矩阵（`app.state.services.has/get(requester='audit')`）

| 契约 | 有/无 | owner | 实现类 |
|---|---|---|---|
| IdentityService | ✅ | identity | SqlIdentityService |
| QuestionBankService | ✅ | questions | SqlQuestionBankService |
| EvidenceEventStore | ✅ | attempts | SqlEvidenceEventStore |
| CognitiveStateEstimator | ✅ | attempts | BetaCognitiveStateEstimator |
| SchedulerKernel | ✅ | planning | PlanningScheduler |
| ReviewScheduler | ✅ | planning | FixedIntervalReviewScheduler |
| QuestionSelector | ✅ | planning | AqseQuestionSelector |
| LearningTaskService | ✅ | planning | PlanningService |
| LLMClient | ✅ | tutor | SqlLLMClient |
| DocumentParser | ✅ | ingestion | DocumentPipeline |
| RetrievalService | ✅ | ingestion | HybridRetrievalService |
| ToolExecutor | ✅ | platform | DefaultToolExecutor |
| PiiScrubber | ✅ | platform | RegexPiiScrubber |
| KnowledgeGraphService | ✅ | knowledge | SqlKnowledgeGraphService |
| KnowledgeStateService（附加） | ✅ | attempts | SqlKnowledgeStateService |
| TutorService（附加） | ✅ | tutor | DefaultTutorService |

注册点：`backend/app/modules/attempts/module.py:49-51`、`planning/module.py:46-49`、
`tutor/module.py:112-114`、`ingestion/module.py:32-33`、`platform/module.py:72-80`、
`knowledge/module.py:31-33`、`identity/module.py:42`、`questions/module.py:25`。

---

## 3. 事件订阅计数（运行时实测）

```
app.state.events._handlers = {}          # 整个进程没有任何订阅者
attempt.recorded   : 0
attempt.corrected  : 0
attempt.e3         : 0
review.scheduled   : 0
module.started     : 0
module.stopped     : 0
config.changed     : 0
```

发布侧实测（包装 `EventBus.publish` 记录 topic + 当时订阅者数）：

| 触发动作 | topic | 当时订阅者 | delivered | payload 关键字段 |
|---|---|---|---|---|
| 提交 E1 作答 | `attempt.recorded` | 0 | 0 | `evidence_type=E1, requires_variant_retest=false` |
| 提交 E3 作答 | `attempt.recorded` | 0 | 0 | `evidence_type=E3, requires_variant_retest=true` |
| `POST /planning/schedule/review` | `review.scheduled` | 0 | 0 | `next_review_at=2026-12-06T…, step=1` |
| `POST /tutor/sessions/{id}/solution` | `tutor.solution_viewed` | 0 | 0 | `session_id=…` |

静态证据（代码里根本没有订阅方）：

```
$ cd backend && grep -rn "\.subscribe(" app --include=*.py
（无输出，exit=1）
```

`EventBus.subscribe` 只在 `backend/app/kernel/events.py:44-54` 定义，
`app/` 内无任何调用点；`tests/` 里才有（`tests/kernel/test_events.py:18`、
`tests/modules/test_attempts.py:922`、`tests/modules/test_planning.py:776`）。

---

## 4. 详细证据（按链路）

### 4.1 应用装配

- `backend/app/main.py:28` `create_app()`；`:64-70` lifespan → `registry.startup()`；
  `:81-89` 把 `settings/db/config/events/services/ctx/registry/token_decoder` 全部挂到 `app.state`。
- `backend/app/kernel/registry.py:235-259` 拓扑序启动；失败即回滚并抛 `ModuleLoadError`。
- `backend/app/kernel/context.py:20-75` `ServiceRegistry.register/get/has/owner`。
- 实测：10 个模块全部 started，`startup_error=None`。

### 4.2 identity（真 JWT，未用 dev 头）

- 注册：`backend/app/modules/identity/api.py:62-76` → `service.py:186-212`
  （`is_active=False, platform_role=student`，设计如此）。
  实测 201：`{"user_id": "...", "is_active": false, "platform_role": "student"}`。
- 首个平台管理员**无 API 路径**：本轮为引导测试用一次性 SQL 置
  `platform_role='admin', is_active=1`（该事实本身是问题 P2-5）。
- 激活：`identity/api.py:277-292`（`require_platform_admin`）。
  实测：注册第二个用户 → 管理员调用 `POST /api/v1/identity/admin/users/{id}/activate`
  → 200 `is_active=true` → 该用户 `login` 200。
- 空间：`identity/api.py:136-157` → `service.py:320-365`，`stage_tag="middle"`
  经 `_sync_space_settings` 写入 `ConfigRegistry`，这是 AQSE 能读到 `stage_tag` 的前提。
  实测 201 + `switch-space` 200（新 token 带 `space_id`，`/auth/me` 回显）。
- 成员校验：`service.py:158-182` `ensure_member`，被 attempts 每次写事件调用。
  **计数器 `SqlIdentityService.ensure_member` = 3**（E1、E1 重放、E3 各一次）→ 真实调用、非空实现。

### 4.3 questions

- 建公共题：`backend/app/modules/questions/api.py:234-246` → `service.py:950-1043`；
  `scope=public` 时强制平台 admin（`service.py:979-986`），并直接 `status="published"`。
- 取题（作答作用域校验）：`service.py:321-327` `get_question_for_attempt`
  → `_resolve_visible`（`:787-809`）会校验 `stage_tag` / `status` / space。
  **计数器 = 3**（与作答次数一致）。
- 实测：3 题均 201，`scope=public, status=published, version=1`；
  `questions_db` 显示 `quality_grade` 被置 A（作为 formal 分支前置）。

### 4.4 attempts（唯一写入口 + Beta 后验）

- 路由：`backend/app/modules/attempts/api.py:141-151`；服务：`service.py:821` `record()`。
- 事务内先查幂等键 → 写 `attempt_events` → 对每个知识点 `apply_event` 写
  `user_knowledge_states` → 提交后才 `publish`（`service.py:892`）。
- 状态持久化：`service.py:379-417` `_persist` 只写 `evid_a/evid_b/as_of/n_ind/
  last_independent_result/estimator_version/mastery_level/provisional/unstable`；
  创建行时 `service.py:335-339` 把 `sched_step=0, next_review_at=None, schedule_reason=None`。
  → **没有任何代码路径把调度结果写回这张表**（全仓 `next_review_at=` 只有
  `planning/api.py:433` 的出参和 `service.py:336` 的初始 None）。
- 权重：`kernel/contracts/evidence.py:47-56` E1=1.00、E3=0.20，与响应一致。
- **计数器 `SqlEvidenceEventStore.record` = 3，errors=0**。
- 幂等实测：同 `client_attempt_id` 再提交 → 200，`attempt_id` 相同，行数仍 1
  （`metadata.from_cache` 语义见 `schemas.py:130`）。
- 响应字段缺口：`schemas.py:129-158` `AttemptEventResponse` 没有
  `knowledge_state_changes` / `mastery_level`（内部 `_event_payload` 里有，
  `service.py:737-771`），HTTP 只回 `metadata.from_cache` + `knowledge_point_ids`。
  实测响应里这两个字段确实为空 → 客户端必须再发 `GET /attempts/states/knowledge`。

### 4.5 planning（AQSE / 任务 / 排程）

- 装配：`planning/module.py:42-49` 注册四个契约；但 **API 每次请求都
  `container.build_bundle(module_ctx)` 重建全新实例**（`planning/api.py:66-68`），
  因此计数必须打到类上（本轮即如此）。
- 选题：`planning/api.py:465-523` → `selector.py:185-300` `select()`。
  实测 `considered=3`，两轮（practice/formal_assessment）都返回 3 题；
  `AqseQuestionSelector.select` **计数 = 2**。
- 排程：`planning/api.py:415-439` → `scheduler.py:444-495`；
  `PlanningScheduler.fixed_interval_due` **计数 = 1**（仅由该接口触发，
  作答链路一次都没有调过它）。
- 任务：`planning/api.py:241-249` `tasks/today`；`planning/api.py:251-270` 建任务。
  实测 `task_type="practice"` → 422 `invalid_enum`（合法集合 `new/review/ability/exam_prep/retest/other`，
  `planning/domain.py:14-21`）；`task_type="new"` → 201，随后 `tasks/today` = `list[1]`。
- `tasks_after_tutor_solution`：`tasks` 共 2 行 = 1 条 `new` + 1 条 `retest`
  （`payload.source_event="E3", is_retest=true, due=+24h`）——这条复测**是 tutor 直接调
  `LearningTaskService.create_retest_task` 产生的**（`tutor/service.py:349-359`），
  不是事件订阅产生的。

### 4.6 tutor（L0 不调模型 / 唯一 LLM 出口 / solution 门禁）

- L0 短路：`tutor/service.py:406-407` `if level_index(level) <= 0: return L0_REPLY, "rule", False`。
  实测 `reply_source=rule`，`SqlLLMClient.chat` 计数 **+0**。
- L1 真调用：`tutor/service.py:424-432` → `llm.chat(...)`；实现唯一出口
  `tutor/llm_client.py:271`。实测 `reply_source=llm`，计数 **+1**，
  `task_type=tutor_economy`、`messages=5`。
- 未配置网关：`Settings.gateway_base_url=""`（`kernel/config/settings.py:41`）。
  实测 `llm/health` 200 `gateway_reachable=false, degraded=true`；
  `turn` 200 `reply_source=degraded`，不 500，且 `llm_call_logs` 落 1 行（成本/失败记账生效）。
- `solution_view` 门禁：`tutor/service.py:775-842`，默认 `after_attempt`
  （`kernel/config/defaults.json` tutor 段）。实测未作答 403 `attempt_required`，
  置 `attempt_submitted=1` 后 200 `available=true, solution_view=after_attempt,
  evidence_type=E3, e3_required=true, retest_triggered=true`。
- 进度检测：`tutor/progress.py:155-223`；规则 1 需连续两轮同 `error_type`。
  实测两轮同 `error_type=concept_confusion` 后 `tutor_progress_events` 落 2 行
  （`same_error_twice` + `no_new_steps`，`turn_index=7`），会话 `no_progress_streak=1`。
- 事件：`tutor/service.py:372` 在拿不到 planning 时 `publish("attempt.e3")`；
  本轮 planning 可用，走的是直接创建任务，故 `attempt.e3` 未触发（该 topic 同样 0 订阅者）。

### 4.7 ingestion（解析 → 分块 → 检索 → 隔离）

- 文档：`ingestion/api.py:209-233` 201（`size_bytes=253, status=pending, index_version=1`）。
- 解析：`ingestion/api.py:263-298` 202 + `BackgroundTasks`（`:91-97` `_advance`），
  TestClient 会在响应后同步执行背景任务，因此一次请求即可拿到终态：
  `status=succeeded, channel=text_passthrough, attempt_count=2, parser_confidence=1.0`。
  （`attempt_count=2` 说明文本直通前先按 `edu_mark_agent` 路由失败重试一次——
  未配置网关/无外部解析器时的预期噪声，非错误。）
- 分块落库：`knowledge_chunks=1`（`space_id` 与 space A 一致）。
- 检索：`ingestion/api.py:355-384` → `retrieval.py:139-228` → 关键词路
  `retrieval.py:244-266`（`content ILIKE`）。实测命中 1 条，
  `routes.keyword.status=ok, candidates=1, fused=1`，`route=keyword`，
  `vector.status=skipped/no_embeddings`（无向量库时的正确降级）。
- 隔离：同一 query 在 space B → `chunks=[]`，`candidates=0`，`index_version=0`。

---

## 5. 断开 / 半通的点（含证据）

### 5.1 断（P0）：事件总线生产装配下为 0 订阅者，E3 复测闭环不存在

- 代码注释声称"真正的入队由 planning 订阅 attempt.recorded 完成"：
  `backend/app/modules/attempts/service.py:755-756`；
  发布在 `service.py:892`，更正事件在 `service.py:1009`，
  `review.scheduled` 发布在 `planning/scheduler.py:483`。
- 但全仓 `app/` 内 `.subscribe(` 调用点为 **0**（`grep -rn "\.subscribe(" app` 无输出）；
  运行时 `app.state.events._handlers == {}`。
- 后果实测：E3 作答 200、`attempt_events` 增 1 行、payload
  `requires_variant_retest=true`，但 `tasks` 表 0 行、`retest` 0 行。
  同一功能在 tutor 侧因为**直接调用** `LearningTaskService.create_retest_task`
  才产生复测任务（`tutor/service.py:349-359`）→ 证明"能建"，是"没人接事件"。
- 影响：项目书 §7.4「E3 写入后必须触发变式/延迟复测入队」、`attempt.corrected`
  的重排程，在当前装配下都不发生；只有走 tutor 解析页这一条旁路能补。

### 5.2 半通（P1）：复习排程只算不落

- `POST /planning/schedule/review` 200 且给出 `next_review_at`，
  `fixed_interval_due` 计数=1；但 `user_knowledge_states.next_review_at` 仍 NULL、
  `sched_step=0`、`schedule_reason=NULL`（`states_after_schedule`）。
- 原因：`scheduler.py:422-428` 文档明确"planning 不持久化 next_review_at，只发事件"，
  而 `review.scheduled` 零订阅者（§5.1）；
  attempts 的 `_persist`（`attempts/service.py:379-417`）也从不写调度列。
- 后果：`GET /planning/due` 只按"`task_type='review'` 且到期"的任务过滤
  （`planning/tasks.py:558-580`），而 `schedule/review` 不建任务行 → 该接口
  与"排程结果"之间没有数据通路。作答链路也没有自动排程（`fixed_interval_due` 在作答时计数 0）。

### 5.3 半通（P1）：作答响应不含认知状态快照

- 内部 payload 有 `knowledge_state_changes`（`attempts/service.py:737-771`），
  但 HTTP 模型没有该字段（`attempts/schemas.py:129-158`），实测响应里
  `mastery_level` / `knowledge_state_changes` 均为 null。
- 前端必须紧跟一次 `GET /attempts/states/knowledge` 才能刷新掌握度；
  "作答即见反馈"的契约在 HTTP 层没有闭合。

### 5.4 安全（P1，超出链路但同批发现）：dev 头默认信任

- `kernel/config/settings.py:47` `dev_auth_enabled: bool = True`（默认开）。
- `kernel/http/middleware.py:131-145` 只要带 `X-User-Id/X-Space-Id/X-Role` 就直接
  采信 `role`；而 `kernel/http/security.py:13-28` 的 `space_guard` 只校验
  `space_id` 非空、不校验成员/角色。
- 后果：若生产忘记设 `APP_DEV_AUTH_ENABLED=false`，任何人可伪造 `X-Role: admin`
  直接调知识图谱写接口（`knowledge/api.py:48-61` `WRITE_ROLES`）等。本轮为验证真实 JWT
  链路显式关掉了它（`dev_auth_enabled=False`）。

---

## 6. 复现命令

```bash
cd "E:\个人ai学习与成长系统项目\backend"

# 0) 基线（必须用项目 venv；系统 Python3.10 缺 pytest_asyncio）
.venv/Scripts/python.exe -m pytest -q        # 601 passed in 339.88s

# 1) 运行审计探针（脚本放 %TEMP%，跑完删除）
.venv/Scripts/python.exe "C:\Users\XFGF\AppData\Local\Temp\audit_backend_core.py" \
  > "C:\Users\XFGF\AppData\Local\Temp\audit_out.txt" 2>&1
```

临时脚本核心片段（与实跑版本一致，节选）：

```python
settings = Settings(env="test", database_url=f"sqlite+aiosqlite:///{db_path}",
                    jwt_secret="audit-only-secret-that-is-at-least-32-bytes-long",
                    dev_auth_enabled=False, cors_origins=[])
app = create_app(settings=settings)
asyncio.run(app.state.db.create_all())          # 仅测试/审计：create_all

with TestClient(app) as client:                 # 触发 lifespan（10 模块 startup）

    # ---- 计数包装：打在真实实现类上（planning 每请求重建实例，必须打类） ----
    class Counter:
        def patch_class(self, cls, attr):
            orig = getattr(cls, attr)
            def wrapper(*a, **k):
                self.calls += 1
                return orig(*a, **k)
            setattr(cls, attr, wrapper)

    Counter().patch_class(SqlEvidenceEventStore, "record")
    Counter().patch_class(SqlIdentityService, "ensure_member")
    Counter().patch_class(SqlQuestionBankService, "get_question_for_attempt")
    Counter().patch_class(PlanningScheduler, "fixed_interval_due")
    Counter().patch_class(AqseQuestionSelector, "select")
    Counter().patch_class(SqlLLMClient, "chat")

    # ---- 发布侧观测：包一层 EventBus.publish，记 topic + 当时订阅者数 ----
    orig_publish = app.state.events.publish
    async def counting_publish(topic, payload=None):
        subs = app.state.events.subscriber_count(topic)
        delivered = await orig_publish(topic, payload)
        PUBLISHES.append({"topic": topic, "subscribers": subs, "delivered": delivered})
        return delivered
    app.state.events.publish = counting_publish

    # 注册 → DB 置 admin/active → 登录 → 建 space(middle) → switch-space → 知识点 → 公共题
    r = client.post("/api/v1/identity/auth/register",
                    json={"email": email, "password": password, "display_name": "audit"})
    # 首个平台 admin 无 API，只能一次性 SQL（见 P2-5）
    ex("UPDATE users SET platform_role='admin', is_active=1 WHERE email=?", (email,))
    token = client.post("/api/v1/identity/auth/login",
                        json={"email": email, "password": password}).json()["access_token"]
    H = {"Authorization": f"Bearer {token}"}
    space = client.post("/api/v1/identity/spaces", headers=H,
                        json={"name": "审计空间A", "stage_tag": "middle"}).json()["space_id"]
    token = client.post("/api/v1/identity/auth/switch-space", headers=H,
                        json={"space_id": space}).json()["access_token"]
    H = {"Authorization": f"Bearer {token}"}

    # 作答 E1 / 幂等重放 / E3
    r = client.post("/api/v1/attempts", headers=H, json={
        "question_id": qid, "question_version": 1, "evidence_type": "E1",
        "hint_level_used": "L0", "client_attempt_id": str(uuid.uuid4()),
        "is_correct": True, "duration_ms": 4500})
    assert r.status_code == 200 and r.json()["evidence_weight"] == 1.0

    # tutor L0（chat 计数应 +0）/ 置 L1 后 L1（计数应 +1）
    sid = client.post("/api/v1/tutor/sessions", headers=H,
                      json={"question_id": qid}).json()["session_id"]
    before = COUNTERS["chat"].calls
    client.post(f"/api/v1/tutor/sessions/{sid}/turn", headers=H,
                json={"message": "我不知道从哪里下手"})        # reply_source=rule
    assert COUNTERS["chat"].calls - before == 0

    # ingestion：文档 → 解析 → 检索
    doc = client.post("/api/v1/ingestion/documents", headers=H, json={
        "name": "a.txt", "mime": "text/plain",
        "content_base64": base64.b64encode("…ZZAUDIT…".encode()).decode()}).json()["id"]
    task = client.post(f"/api/v1/ingestion/documents/{doc}/parse", headers=H,
                       json={"parse_generation": 1}).json()["task_id"]
    client.get(f"/api/v1/ingestion/parse-tasks/{task}", headers=H)   # status=succeeded
    client.post("/api/v1/ingestion/retrieval/search", headers=H,
                json={"query": "ZZAUDIT", "top_k": 5})               # 1 chunk
```

---

## 7. 问题清单（按严重度）

### P0（断链，功能闭环不成立）

1. **`EventBus` 在生产装配下 0 订阅者，`attempt.recorded`/`attempt.corrected`/`review.scheduled` 全部"只发不收"。**
   - 期望：`attempts/service.py:755-756` 注释所述"planning 订阅 attempt.recorded 完成入队"。
   - 实际：`grep -rn "\.subscribe(" app` 无输出；运行时 `_handlers={}`；
     E3 作答后 `tasks`/`retest` 均为 0；`review.scheduled` 订阅数 0。
   - 影响：项目书 §7.4 的 E3 变式/延迟复测、更正后的重排程、复习排程持久化全部缺失；
     仅 tutor 的 `solution` 旁路（直接调用 `create_retest_task`）能补一条复测。

### P1（半通 / 安全）

2. **复习排程结果不落库也不建任务**：`POST /planning/schedule/review` 200 返回
   `next_review_at`，但 `user_knowledge_states.next_review_at` 恒 NULL、`sched_step=0`、
   `schedule_reason=NULL`；`GET /planning/due` 依赖 `task_type='review'` 任务行，
   而该接口不建行。作答时 `fixed_interval_due` 计数 0。
   证据：`planning/scheduler.py:422-428,483`；`attempts/service.py:335-339,379-417`。
3. **作答响应缺掌握度快照**：`AttemptEventResponse`（`attempts/schemas.py:129-158`）
   无 `knowledge_state_changes`/`mastery_level`，内部 `_event_payload`
   （`attempts/service.py:737-771`）算出来的快照被丢弃，前端需二次请求。
4. **dev 认证默认开启且无条件信任 `X-Role`**：`kernel/config/settings.py:47`
   `dev_auth_enabled=True`；`kernel/http/middleware.py:131-145` 直接采信头；
   `kernel/http/security.py:13-28` 的 `space_guard` 不校验成员/角色。
   生产漏配即等于"任意人可伪造 admin"。

### P2（未消费 / 运维缺口 / 噪声）

5. **首个平台管理员没有任何创建入口**：`register` 固定写 `platform_role=student, is_active=False`
   （`identity/service.py:200-206`）；全仓无写 `admin` 的代码路径，
   且 `users` 上有"最多一个 admin"的部分唯一索引（`identity/models.py:52-61`）。
   部署必须手工 SQL/迁移，否则 `require_platform_admin` 全不可用。
6. **`attempt.e3` 是字符串字面量、不在 kernel 常量表**：`tutor/service.py:75`
   自己定义 `EVENT_ATTEMPT_E3`，`kernel/events.py:24-29` 没有该常量，
   事件契约不可发现；且该 topic 同为 0 订阅者（`tutor/service.py:372`）。
7. **`module.started` / `module.stopped` / `config.changed` 无订阅者**：
   `registry.py:247,282` 发布的启动/停止事件无消费者（当前仅诊断价值），
   `config.changed` 也没有监听者，配置热更新只依赖 `ConfigRegistry` 内部 TTL 缓存。
8. **文本直通解析也会先失败重试一次**：`parse_tasks.attempt_count=2`
   （`ingestion/api.py:263-298` 的路由在无外部解析器时先走 `edu_mark_agent` 再回退
   `text_passthrough`）。功能正确，但会产生无意义的尝试计数与日志噪声。
9. **检索向量路始终 skipped**：无 embedding 时 `vector.status=skipped/no_embeddings`
   （`retrieval.py:271-292`），属预期降级；但因此"混合检索"在当前环境只有关键词一路，
   不能据此宣称向量召回有效。