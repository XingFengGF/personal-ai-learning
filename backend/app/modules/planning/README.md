# `planning` — 目标 / 计划 / 任务 / 容量账本 / 调度内核 / AQSE 选题

唯一生产复习调度器 + 目标计划任务闭环 + AQSE 两阶段选题。V1 **不实现 FSRS**；
`scheduler_poc.enabled` 为 true 时内核拒绝计算生产 `due_at`（fail closed），
代码中不出现 `fsrs` / `torch` import。

## 目录

| 文件 | 职责 |
|---|---|
| `models.py` | `goals` / `plans` / `tasks` / `capacity_ledger` / `exam_dates` 五张表 |
| `domain.py` | 枚举、UTC 时间工具（无学段/供应商字面量分支） |
| `intervals.py` | 6.2.1 固定间隔纯函数：`eff(s)=max(1, round(intervals_days[s]×scale))` |
| `capacity.py` | 6.2.3 时间账本与分配纯函数（raw_capacity 公式、类别软上限、ability 保底、exam 提比例、确定性排序） |
| `auto_schedule.py` | `attempt.recorded` → 6.2.1 状态机事件映射 + 自动排程（`review.scheduled` + 24h 内 review 任务） |
| `state_sync.py` | 只读桥接 attempts 的 `sched_step` / `next_review_at`（鸭子类型探测，缺省降级） |
| `ranking.py` | AQSE 第二层规则排序（`mastery_gap/difficulty_fit/novelty/cost`） |
| `scheduler.py` | `SchedulerKernel` + `ReviewScheduler` 实现（容量账本事务 / upsert） |
| `selector.py` | `QuestionSelector` 实现（硬约束 → 规则排序） |
| `tasks.py` | 目标/计划/任务/容量查询服务，实现 `LearningTaskService` |
| `contracts.py` | 对外契约：`TaskInfo`、`LearningTaskService`（`tutor` 只 import 本文件） |
| `container.py` | 启动/请求期装配：延迟解析 identity/questions/knowledge/attempts 契约 |
| `api.py` / `schemas.py` | `/api/v1/planning` REST |

## 表

- `goals(id, space_id, user_id, title, description, goal_type, priority,
  target_date, status, parent_goal_id, metadata, schema_version, created_at, updated_at)`
- `plans(id, space_id, user_id, goal_id, title, start_date, end_date, status,
  config, schema_version, …)`
- `tasks(id, space_id, user_id, plan_id, goal_id, task_type, title, due_at,
  status, payload, postponed_count, completed_at, defer_reason,
  scheduler_algorithm, scheduler_version, schedule_reason, …)`，
  索引 `(space_id, user_id, status, due_at)`
- `capacity_ledger(id, user_id, day, allocated_new, allocated_review,
  allocated_other, used_minutes, daily_minutes, weighted_avg_sec,
  completion_factor, avg_minutes_by_type, last_request_key, last_batch,
  schema_version, …)`，**唯一 `(user_id, day)`**（账号级，多 space 不重复分配）
- `exam_dates(id, space_id, user_id, subject, exam_date, note, schema_version,
  created_at, updated_at)`，**唯一 `(space_id, user_id, subject, exam_date)`**

跨模块外键（`space_memberships` / `goals` 复合外键）V1 不落 DDL：身份模块并行
开发且 SQLite 测试需要可建表；所有权在查询层强制（`space_id` + `user_id`）。

## 契约实现

| 内核 ABC | 实现 | 关键行为 |
|---|---|---|
| `SchedulerKernel.fixed_interval_due` | `PlanningScheduler` | 读 `config.get(space_id,"scheduler")`；step 越界取最后一项；UTC |
| `SchedulerKernel.prereq_gap` | `PlanningScheduler` | 图谱先修 + `KnowledgeStateService`；`n_ind≥2 且 mastery<prereq_floor(0.35)` 返回 `floor-mastery`，否则 `None`；**唯一实现** |
| `SchedulerKernel.allocate_daily_batch` | `PlanningScheduler` | 账本同事务读写、`(user_id,day)` upsert、限额内确定性分配、超额顺延 |
| `ReviewScheduler.schedule` | `FixedIntervalReviewScheduler` | 只计算 + `publish("review.scheduled")`，**不 import/写 attempts 模型** |
| `ReviewScheduler.next_due` | `FixedIntervalReviewScheduler` | 先读 `user_knowledge_states.next_review_at`（权威），降级读本模块 review/retest 任务 |
| `QuestionSelector.select` | `AqseQuestionSelector` | 硬约束 → 权重排序；`question_id` 字符串 tie-break；绝不扩大候选集 |
| `LearningTaskService` | `PlanningService` | `create_task` / `create_retest_task` / `create_review_task`（同 user+kp+due 幂等） |

## REST（`/api/v1/planning`）

- goals：`GET/POST /goals`、`PATCH /goals/{id}`、`POST /goals/{id}/archive`
- plans：`GET/POST /plans`、`PATCH /plans/{id}`、`POST /plans/{id}/archive`
- tasks：`GET /tasks?status=&due_before=`、`POST /tasks`、`PATCH /tasks/{id}`、
  `POST /tasks/{id}/complete`、`POST /tasks/{id}/postpone`、`GET /tasks/today`
- capacity：`GET /capacity/today`、`POST /capacity/allocate`（可选
  `daily_minutes` 临时下调 / `exam_date` 指定考试）
- scheduling：`POST /schedule/review`、`POST /schedule/from-state`
  （把状态表里的 `next_review_at` 落成 review 任务，定时任务/管理端用）、
  `GET /due?user_id=&limit=`
- exams：`GET/POST /exams`、`DELETE /exams/{id}`
- selection：`POST /selection/next`
- debug：`GET /aqse/config`、`GET /scheduler/config`
- smoke：`GET /ping`

## 规则落点

- 6.2.1 间隔表 + 更新规则：`intervals.py`；`step` 语义由调用方（attempts 拥有
  `sched_step`）传入，planning 不复制 `user_knowledge_states`。
- 6.2.1 自动排程闭环：`module.AttemptRecordedHandler` → `auto_schedule.AttemptScheduler`：
  证据类型映射事件（E1/E4→pass、E5→E5、E2→E2、E3→first_contact、错→fail，并判定
  `pass_slow` / `overdue_pass`）→ `fixed_interval_due`（可被 `exam_date` 裁剪）→
  广播 `review.scheduled` → 24h 内建一条幂等 review 任务（E3 由 retest 任务覆盖）。
- 6.2.2 `prereq_gap`：`scheduler.py`；AQSE 硬约束经注入的同一方法调用。
- 6.2.3 时间账本：`raw_capacity = floor(daily_minutes×60 / weighted_avg_sec ×
  completion_factor)`，`daily_quota = min(raw_capacity, 三类 cap 之和)`；
  `weighted_avg_sec` 由近 7 日类别占比 × 各类 `avg_sec`（来源：任务完成时
  `duration_sec` 的 EMA `avg_minutes_by_type`，无历史用
  `capacity.default_item_seconds` 默认 180s），`completion_factor` 是近 7 日完成率
  的 EMA（clamp 0.5–1.0，无历史 0.8）。
- 6.2.3 分配：类别上限（overdue 50% / due_recent 40% / e3 15% / exam 比例 /
  new）、`exam_prep` 独立池（不被 `daily_other_max` 挤压）、距考试 ≤14 天提比例、
  ability 每周保底 `max(1,10%)`、`sum(alloc) ≤ quota`、被动顺延
  `defer_reason='capacity'` 且次日优先级 +1、同请求指纹幂等回放（`last_request_key`
  + `last_batch`，不返回空批）。
- 6.6 顺延：逾期 ≤2 天 → 次日；>2 天 → 下一学习日（`scheduler.study_weekdays`）；
  `postponed_count` 递增，≥3 触发负荷再协商标记。

## 扩展点

- **Bandit（V3）**：新增 `ContextualBanditSelector(QuestionSelector)`，复用
  现有 `select()` 的硬约束结果与 `SelectedQuestion.reason` 结构；奖励用延迟保持率，
  在 `ranking.py` 旁边以“策略”实现，不改动 `container.build_bundle` 的契约类型。
- **FSRS**：离线脚本写 `fsrs_params`（另表/另模块），生产只读；升级时新增
  `FsrsReviewScheduler(ReviewScheduler)`，由发布开关替换 `ReviewScheduler` 注册，
  `scheduler_poc.enabled` 仍负责阻止 V1 混用。`PlanningScheduler` 的
  `fixed_interval_due` 保持固定间隔单一职责。
- 容量 EMA：`capacity_ledger.avg_minutes_by_type` 由
  `POST /tasks/{id}/complete` 的 `duration_sec` 写入（α 默认 0.2），直接喂
  `weighted_avg_sec`；`used_minutes` 同口径累加。

## 已知限制

- 容量账本并发：SQLite 无行锁；PostgreSQL 使用 `SELECT … FOR UPDATE` + upsert。
  SQLite 下并发写依赖唯一约束兜底（upsert），跨请求强一致留给 PG。
- `next_due` / `GET /due` 以 `user_knowledge_states.next_review_at` 为权威：
  attempts 契约（`KnowledgeStateView`）的签名被任务书固定，故读取走
  `SqlKnowledgeStateService.list_scheduled_states` 这个**可选读扩展**（`state_sync.py`
  鸭子类型探测），旧实现/替身缺该方法时降级到本模块任务账本。
- `exam_dates` 与 `capacity_ledger` 的新列需要一次 Alembic revision（本模块
  只改 `app/modules/planning/**`，迁移由后续版本化任务补）。
- `goals` / `plans` 的复核、结案报告（6.5）仅落状态与元数据，不含评估流程。