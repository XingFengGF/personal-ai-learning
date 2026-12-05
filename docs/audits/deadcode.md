# 死代码与断链审计：个人 AI 学习与成长系统（后端）

- 审计日期：2026-12-04
- **2026-12-05 更新**：事件订阅 / 工具注册 / growth 快照等已修复，详见 `docs/CONFORMANCE.md`；本文各节计数与结论保留为 2026-12-04 审计时点基线，不再逐条改写。
- 审计对象：`backend/`（FastAPI 0.165.1 / SQLAlchemy 2.0.58 / pydantic 2.14.4 / Python 3.12.10），对照 `frontend/src`（调用侧）与 `docs/`（承诺侧）
- 规模：`app/**` 164 个 `.py`、`tests/**` 25 个、`offline/**` 14 个；SQLAlchemy metadata **44 张表 / 521 列**；OpenAPI **123 条路由**；`ctx.register_service` **27 次**
- **只读声明**：未修改任何源码/测试/配置，未部署、未联网。唯一写入的文件是本报告 `docs/audits/deadcode.md`。临时脚本与中间产物全部写在 `%TEMP%\deadcode_audit\`，跑完已删除。
- 允许动作与副作用：`python -m` 运行 AST/内省脚本（只用仓库自带 `.venv`，不装包）、`ast.parse` 全量解析、`app.openapi()` 内存导出、`grep`/`Select-String`。**未启动 uvicorn、未连数据库**（`create_app()` 只构造对象，不建连接）。
- 口径：**「注册」= `ctx.register_service(X, ...)`；「解析」= `get_service(X)` / `services.get(X)`（含 `importlib+getattr` 的字符串动态解析，这类会单独标注）；写入/读取按 ORM 调用点统计，边界表用人工 grep 复核**（`execute(select(...))` 会被计数脚本误计为写，已在下文逐条复核）。

---

## 0. 结论摘要（先看这一节）

| 结论项 | 判定 | 依据 |
|---|---|---|
| 注册的服务数 | 27 | §1.1 |
| **注册但生产代码从不解析** | **9 / 27** | §1.2 |
| 解析了但没注册 | **0** | §1.3 |
| 数据表 | 44 张（迁移与 metadata 完全一致，无幽灵表） | §2.0 |
| **从未被写入的表** | **6 张**（`example_notes`、`learning_spaces`、`strategy_experiments`、`growth_snapshots`、`tool_policies`、`user_capability_states`；前 3 张另有「零引用」问题） | §2.2 |
| **写入了但从不被读取的表** | **4 张**（`llm_call_logs`、`pii_scrub_logs`、`question_review_events`、`question_versions`） | §2.3 |
| 配置段 | 18 段 | §3.1 |
| **配置了但代码从不读** | **8 处**（含 4 个整段的子键） | §3.2 |
| 发布的事件主题 | 11 个 | §4.1 |
| **生产代码订阅者** | **0 个**（`app/**` 内 `subscribe(` 出现 0 次；仅测试有 3 处） | §4.2 |
| 定义但从未发布的事件 | 1 个（`config.changed`） | §4.4 |
| 路由 | 123 条 | §5.1 |
| 前端实际调用的端点 | 15 个（18 处调用点） | §5.1 |
| **后端有、前端从不调用** | **108 条**（其中 91 条有测试覆盖） | §5.2 |
| **无任何 HTTP 测试** | **19 条**（attempts 整模块 8 条全在列） | §5.3 |
| 完全没测的写接口 | **9 条**（含证据主写入口 `POST /attempts`） | §5.4 |
| P0 问题（宣称闭环但链路断） | **3 个** | §8.1 |
| P1 问题（关键字段永远空 / 关键事件无订阅 / 核心接口无测试） | **8 个** | §8.2 |
| P2 问题（预留未用 / 冗余注册 / 死表死键） | **12 个** | §8.3 |

**一句话结论**：数据层与路由层是「真接线」——44 张表读写点齐全、123 条路由 104 条有 HTTP 测试、15 个前端端点全部命中；但**事件总线在生产代码里只有发布、没有订阅（`subscribe(` 在 `app/**` 中 0 次）**，而 `docs/DOMAIN_MAP.md §9.3` 把 7 个跨模块交互规定为「只能走事件总线」。因此 **E3 自动复测 / 复习调度回写 / 题目发布后重建索引 / 解析终态联动 / 预算超限告警 / 成员退出失效 这 6 条声称的闭环，代码中都不成立**；`attempts` 模块的 8 条 HTTP 路由（含证据主写入口 `POST /attempts`）也**一条都没有 HTTP 层测试**。

> 注：E3 复测存在一条**替代路径**（`tutor` 直接解析 `planning.LearningTaskService` 并调用 `create_retest_task`），所以「导师会话里的 E3」能跑通；断掉的是「`POST /attempts` 写入 E3 之后自动入队」这条**主链路**。详见 §4.5。

---

## 1. 服务契约矩阵

### 1.1 注册清单（27 条）与解析点

> 「解析点」只统计**生产代码**（`app/**`）。`P` 表示该服务被 HTTP 路由间接使用；`—` 表示注册项从未被任何代码取出。

| # | 契约 | 实现表达式 | 注册点 | 生产解析点 | P | 判定 |
|---|---|---|---|---|---|---|
| 1 | `EvidenceEventStore` | `store` | `app/modules/attempts/module.py:49` | `attempts/api.py:58` | 是 | ✅ 使用 |
| 2 | `CognitiveStateEstimator` | `estimator` | `app/modules/attempts/module.py:50` | — | 是（算法，非服务） | ⚠️ 冗余注册 |
| 3 | `KnowledgeStateService` | `knowledge_states` | `app/modules/attempts/module.py:51` | `attempts/api.py:67`；`planning/container.py:70`（动态） | 是 | ✅ 使用 |
| 4 | `EvaluationRunner` | `runner` | `app/modules/evaluation/module.py:30` | `evaluation/api.py:60` | 是 | ✅ 使用 |
| 5 | `ExampleService` | `DefaultExampleService()` | `app/modules/example/module.py:21` | `example/api.py:30` | 是（脚手架） | ✅ 使用 |
| 6 | `IdentityService` | `service` | `app/modules/identity/module.py:42` | `identity/dependencies.py:32`；`attempts/service.py:559`；`planning/container.py:76` | 是 | ✅ 使用（跨模块） |
| 7 | `DocumentParser` | `self._pipeline` | `app/modules/ingestion/module.py:32` | `ingestion/api.py:59`；`ingestion/worker.py:171` | 是 | ✅ 使用 |
| 8 | `RetrievalService` | `self._retrieval` | `app/modules/ingestion/module.py:33` | `ingestion/api.py:78` | 是 | ✅ 使用 |
| 9 | `KnowledgeGraphService` | `graph` | `app/modules/knowledge/module.py:31` | `knowledge/api.py:83`；`planning/container.py:67` | 是 | ✅ 使用（跨模块） |
| 10 | `SqlKnowledgeGraphService` | `graph` | `app/modules/knowledge/module.py:32` | — | 否（另 new 实例） | ⚠️ 冗余注册 |
| 11 | `SqlKnowledgeStore` | `store` | `app/modules/knowledge/module.py:33` | `knowledge/api.py:74` | 是 | ✅ 使用 |
| 12 | `SchedulerKernel` | `bundle.scheduler` | `app/modules/planning/module.py:46` | — | 否（每请求 new bundle） | ⚠️ 冗余注册 |
| 13 | `ReviewScheduler` | `bundle.review` | `app/modules/planning/module.py:47` | — | 否（每请求 new bundle） | ⚠️ 冗余注册 |
| 14 | `QuestionSelector` | `bundle.selector` | `app/modules/planning/module.py:48` | — | 否（每请求 new bundle） | ⚠️ 冗余注册 |
| 15 | `LearningTaskService` | `bundle.service` | `app/modules/planning/module.py:49` | `tutor/service.py:317`（**动态**：`importlib` + `getattr`） | 是 | ✅ 使用（跨模块） |
| 16 | `ConfigAdminService` | `config_service` | `app/modules/platform/module.py:72` | `platform/api.py:58` | 是 | ✅ 使用 |
| 17 | `PiiScrubber` | `scrubber` | `app/modules/platform/module.py:73` | `ingestion/factory.py:71`；`tutor/pii.py:93`（动态） | 是 | ✅ 使用（跨模块） |
| 18 | `RegexPiiScrubber` | `scrubber` | `app/modules/platform/module.py:74` | `platform/api.py:73` | 是 | ✅ 使用 |
| 19 | `PendingConfirmationService` | `confirmations` | `app/modules/platform/module.py:75` | `platform/api.py:62` | 是 | ✅ 使用 |
| 20 | `SqlPendingConfirmationService` | `confirmations` | `app/modules/platform/module.py:76` | — | 否 | ⚠️ 冗余注册 |
| 21 | `AuditService` | `audit` | `app/modules/platform/module.py:77` | — | 否（构造注入） | ⚠️ 冗余注册 |
| 22 | `ToolExecutor` | `executor` | `app/modules/platform/module.py:78` | — | 否 | ⚠️ 冗余注册（预留契约） |
| 23 | `ToolCatalog` | `executor` | `app/modules/platform/module.py:79` | — | 否 | ⚠️ 冗余注册（预留契约） |
| 24 | `DefaultToolExecutor` | `executor` | `app/modules/platform/module.py:80` | `platform/api.py:69` | 是 | ✅ 使用 |
| 25 | `QuestionBankService` | `service` | `app/modules/questions/module.py:25` | `questions/api.py:49`；`attempts/service.py:569`；`planning/container.py:73`；`tutor/service.py:304`（动态） | 是 | ✅ 使用（跨模块） |
| 26 | `LLMClient` | `client` | `app/modules/tutor/module.py:112` | `tutor/api.py:86`；`tutor/service.py:292`；`ingestion/factory.py:81` | 是 | ✅ 使用（跨模块） |
| 27 | `TutorService` | `DefaultTutorService(...)` | `app/modules/tutor/module.py:114` | `tutor/api.py:71` | 是 | ✅ 使用 |

### 1.2 注册但从未解析（9 条）

| 契约 | 注册点 | 为什么是死注册 | 判定 |
|---|---|---|---|
| `CognitiveStateEstimator` | `attempts/module.py:50` | 估计器在 `startup` 里直接 `new` 并**构造注入**给 `SqlEvidenceEventStore` / `StateRepository`（`attempts/service.py:171,528`），没人 `get_service`。算法在生产链路里跑，**契约项不跑**。 | P2 冗余 |
| `SqlKnowledgeGraphService` | `knowledge/module.py:32` | `knowledge/api.py:85` 在服务缺失时**每请求 `new` 一个实例**；正常路径用的是 `KnowledgeGraphService` 契约。具体类键永远取不到。 | P2 冗余 |
| `SchedulerKernel` | `planning/module.py:46` | `planning/api.py:66-68` 每请求 `container.build_bundle(ctx)` **重建一套**，注册的 startup 单例从未被取用。 | P2 冗余 |
| `ReviewScheduler` | `planning/module.py:47` | `planning/api.py:66-68` 每请求 `container.build_bundle(ctx)` **重建一套**；`POST /schedule/review`（`planning/api.py:421`）用的也是重建实例，startup 单例从未被取用。 | P2 冗余 |
| `QuestionSelector` | `planning/module.py:48` | 同上。 | P2 冗余 |
| `SqlPendingConfirmationService` | `platform/module.py:76` | `platform/api.py:62` 取的是父契约 `PendingConfirmationService` + `isinstance` 校验，具体类键没人取。 | P2 冗余 |
| `AuditService` | `platform/module.py:77` | 审计对象在 `startup` 里构造注入给 `ConfigService(audit=audit)`（`platform/module.py:52`）与 `ToolExecutor`（`:66`）。 | P2 冗余 |
| `ToolExecutor` | `platform/module.py:78` | 生产代码只走 `DefaultToolExecutor` 键（`platform/api.py:69`）。`ToolExecutor` 是文档承诺的「唯一写闸门」跨模块契约，当前无消费方（`tutor/api.py:4-5` 明确写「V1 没有工具调用，故意不接」）。 | P2 预留 |
| `ToolCatalog` | `platform/module.py:79` | 同 22；`register_tool(` 在生产代码 0 次调用（仅测试）。 | P2 预留 |

### 1.3 解析但未注册（0 条）

所有 `get_service` 目标都在某处注册过，`ServiceNotFound` 不会在正常启动顺序下触发。

**但有一个隐性风险**：多个解析点用 `except Exception: return None` 静默降级（`planning/container.py:42-43`、`tutor/pii.py:94-96`、`tutor/service.py:305-306`、`:318-319`、`attempts/service.py` 的可选依赖）。这意味着**未来一旦漏注册，启动不会失败、路由不会 500，只会静悄悄退化**——这也是本次审计必须靠静态比对而非运行时断言的原因。

---

## 2. 数据表 / 字段矩阵

### 2.0 总览（44 张表 / 521 列）

`Base.metadata.tables` 与 `alembic/versions/6551151e80a5_initial_schema.py` 的 `op.create_table` **完全一致（44 = 44，双向差集为空）**，`002`/`003` 只做列/索引加固，没有幽灵表。下表「写」「读」为生产 `app/**` 内的 ORM 调用点计数；⚠️ 行经人工复核（计数脚本会把 `execute(select(...))` 误计为写）。

| 表 | 列 | 写 | 读 | 判定 |
|---|---:|---:|---:|---|
| `agent_tasks` | 24 | 3 | 10 | ✅ |
| `attempt_events` | 27 | 4 | 5 | ✅ 唯一写入口，append-only |
| `audit_logs` | 9 | 2 | 1 | ✅ |
| `capability_dimensions` | 10 | 4 | 12 | ✅ |
| `capacity_ledger` | 11 | 4 | 2 | ✅ |
| `config_registry` | 12 | 4 | 6 | ✅ |
| `config_versions` | 10 | 4 | 6 | ✅ |
| `example_notes` | 7 | **0** | **0** | ❌ 死表（脚手架残留）§2.2 |
| `goals` | 14 | 1 | 3 | ✅ |
| `growth_snapshots` | 7 | **0** | 1 | ❌ 只读不写 §2.2 |
| `knowledge_chunks` | 14 | 5 | 8 | ✅ |
| `knowledge_edges` | 9 | 9 | 11 | ✅ |
| `knowledge_nodes` | 15 | 7 | 33 | ✅ |
| `learning_spaces` | 8 | **0** | **0** | ❌ 死表（被 `spaces` 取代）§2.2 |
| `llm_call_logs` | 21 | 2 | **0** | ⚠️ 只写不读（审计日志）§2.3 |
| `parse_tasks` | 18 | 1 | 6 | ✅ |
| `pending_confirmations` | 11 | 1 | 7 | ✅ |
| `pii_mappings` | 6 | 2 | 1 | ✅ |
| `pii_scrub_logs` | 6 | 2 | **0** | ⚠️ 只写不读（审计日志）§2.3 |
| `plans` | 12 | 1 | 3 | ✅ |
| `question_capability_links` | 7 | 2 | 5 | ✅ |
| `question_contributions` | 9 | 2 | 3 | ✅ |
| `question_profiles_uqfp` | 5 | 3 | 1 | ✅ |
| `question_review_events` | 8 | 6 | **0** | ⚠️ 只写不读 §2.3 |
| `question_versions` | 7 | 2 | **0** | ⚠️ 只写不读 §2.3 |
| `questions` | 24 | 3 | 9 | ✅ |
| `refresh_tokens` | 11 | 4 | 2 | ✅ |
| `source_documents` | 14 | 1 | 4 | ✅ |
| `space_cost_monthly` | 7 | 4 | 2 | ✅ 真实读写（`tutor/billing.py`） |
| `space_graph_overrides` | 7 | 2 | 7 | ✅ |
| `space_invitations` | 13 | 4 | 2 | ✅ |
| `space_llm_config` | 9 | 4 | 3 | ✅ |
| `space_memberships` | 9 | 4 | 7 | ✅ |
| `spaces` | 10 | 3 | 3 | ✅ |
| `strategy_experiments` | 6 | **0** | **0** | ❌ 死表（A/B 预留，无代码）§2.2 |
| `tasks` | 19 | 1 | 11 | ✅ |
| `tool_policies` | 14 | **0** | 2 | ❌ 只读不写 §2.2 |
| `tutor_progress_events` | 6 | 4 | 3 | ✅ |
| `tutor_sessions` | 20 | 3 | 1 | ✅（读点偏少：仅 1 处按 id 取） |
| `tutor_turns` | 13 | 4 | 3 | ✅ |
| `user_capability_states` | 8 | **0** | 1 | ❌ 只读不写 §2.2 |
| `user_knowledge_states` | 26 | 2 | 2 | ✅ |
| `user_question_set_items` | 8 | 2 | 3 | ✅ |
| `users` | 10 | 1 | 15 | ✅ |

### 2.2 从未被写入的表（6 张）

| 表 | 结论 | 证据 | 分类 |
|---|---|---|---|
| `tool_policies` | **永远空表** → `POST /platform/tools/invoke` 永远返回 `policy_not_found` | 唯一使用点 `platform/tool_executor.py:128-161` 只 `select(ToolPolicyRow)`；`register_policy(` 在生产 0 次；迁移里无 seed 数据 | 预留（V1 无工具调用，`tutor/api.py:4-5` 有声明），但**接口对外暴露**，属「应标注未就绪」 |
| `growth_snapshots` | **永远空表**；重建接口是空壳 | `platform/growth.py:37` 仅 `select`；`growth.py:63-73 rebuild_shell()` 直接返回 `status: not_implemented`，不落库；`REBUILD_TODO`（`growth.py:22-25`）自认未实现 | 预留（有 TODO 文档），但 `GET /platform/growth/snapshots` 恒空 |
| `user_capability_states` | **永远空表** → `GET /attempts/states/capability` 恒返回 `items: []` | 唯一使用点 `attempts/service.py:1166-1172` 是 `select`；模型 docstring 明写「V1 只建表…保持空表」（`attempts/models.py:240-245`） | 预留（有声明）；建议在响应里加 `not_ready` 标记 |
| `learning_spaces` | **零引用死表** | 全仓 `LearningSpace` 仅出现在 `identity/models.py:150,232`；迁移建表 `6551151e80a5_initial_schema.py:793`；与 `spaces` 语义重复 | P2 死表 |
| `example_notes` | **零引用死表** | 全仓 `ExampleNote` 仅出现在 `example/models.py:24`；`example/service.py` 的 `DefaultExampleService` 不碰 DB | P2 死表（示例模块脚手架） |
| `strategy_experiments` | **零引用死表** | 全仓 `StrategyExperiment` 仅出现在 `platform/models.py:254` | P2 死表（A/B 预留，无任何代码/文档入口） |

> 合计 6 行：`tool_policies`、`growth_snapshots`、`user_capability_states`、`learning_spaces`、`example_notes`、`strategy_experiments`——其中前 3 个有文档依据属「允许的预留」，后 3 个是纯死表。

### 2.3 写入了但从不被读取的表（4 张）

| 表 | 写入点 | 读点 | 判定 |
|---|---|---|---|
| `llm_call_logs` | `tutor/llm_client.py:963`、`:1020` | **无** | ⚠️ 审计流水只进不出；成本报表走 `space_cost_monthly`，本表无任何查询面（`GET /tutor/llm/cost` 不读它） |
| `pii_scrub_logs` | `ingestion/repository.py:223` | **无** | ⚠️ 同上（合规审计用，但无导出/查询接口） |
| `question_versions` | `questions/service.py:1115` | **无** | ⚠️ 版本历史落库但无任何路由返回；题目只暴露 `question.version` 整数 |
| `question_review_events` | `questions/service.py:1377`、`:1432`、`:1472` | **无** | ⚠️ 审核流水落库但无查询接口（`GET /questions/contributions` 不读本表） |

### 2.4 关键防呆字段：字段名 → 写入点 → 读取点

| 字段 | 是否真写 | 写入点 | 读取点 | 暴露接口 | 判定 |
|---|---|---|---|---|---|
| `attempt_events.evidence_weight` | ✅ | `attempts/service.py:804`（`weights.evidence_weight` ← `attempts/evidence.py:181` 六档表 + `degraded` 扣 0.10） | `attempts/service.py:710`（出参）、`:265`（回放）；`attempts/estimator.py:291,615` | `AttemptEventResponse.evidence_weight`；`GET /attempts/weights` | ✅ 通 |
| `attempt_events.weight_source` | ✅ | `attempts/service.py:805`；来源 `evidence.py:170-172`（`calibrated` 被 `evidence.py:108-113` 拒绝，V1 只有 `v1_prior`/`degraded`） | `attempts/service.py:711`；`evidence.py:108,170` | 出参 + `GET /attempts/weights` 文案 | ✅ 通 |
| `attempt_events.soft_evidence_weight` | ⚠️ 半通 | `attempts/service.py:806`；无入参时 E2 自动按符号生成（`evidence.py:175-178`） | **无业务读点**（仅 `service.py:727-729` 原样回填出参） | 仅在出参里 | **允许**：`docs/CONTRACTS.md:306` 明确「V1 存不用，V2 消费」 |
| `attempt_events.hint_detail` | ⚠️ 半通 | `attempts/service.py:807` ← 请求体 `AttemptCreate.hint_detail`（`schemas.py:49`） | `attempts/service.py:720`（原样回填） | 仅出参 | **无生产者**：前端 `AttemptCreatePayload`（`frontend/src/kernel/api/types.ts:126-139`）不含该字段；`tutor` 产生提示也不回写 attempts → 生产环境永远 NULL |
| `attempt_events.parser_confidence` | ⚠️ 半通 | `attempts/service.py:808` ← 请求体（`schemas.py:50`） | `attempts/service.py:721-723`；校验 `evidence.py:120-127` | 仅出参 | **无生产者**：OCR/解析结果（`ingestion` 的 `task.parser_confidence`，`pipeline.py:803`）从不流入 attempts；前端也不发 → 永远 NULL |
| `attempt_events.external_task_id` | ⚠️ 半通 | `attempts/service.py:809` ← 请求体（`schemas.py:51`） | `attempts/service.py:726` | 仅出参 | **无生产者**：同上，`ingestion` 的 `task.external_task_id`（`pipeline.py:466` 等 8 处）与 attempts 无通路 |
| `user_knowledge_states.provisional` | ✅ | `attempts/service.py:419`（`n_ind < 2`）、`:334`（建行）、`:240`（空态） | `attempts/service.py:217`（视图）、`:765`（事件 payload）；`attempts/api.py:132` | `provisional` 在两个状态 DTO 里（`schemas.py:206,211-214`）、`attempt.recorded` payload | ✅ 通（唯一真正闭环的「防呆」字段） |
| `user_knowledge_states.unstable` | ❌ 只写不读 | `attempts/service.py:420`（`last != prev` 导出）、`:333`（建行 `False`） | **无任何读取点** | **不在任何 DTO**（`KnowledgeStateView` 无此字段，`attempts/contracts.py:31-38`） | **应通而断**：算了、存了、没人看（P1） |
| `user_knowledge_states.canonical_concept_id` | ❌ 永远 NULL | 唯一写入 `attempts/service.py:323` 写死 `None` | **无任何读取点** | 无 | **应通而断**：字段存在但从未被赋予真实值（P1） |
| `knowledge_chunks.source_bbox` | ✅ | `ingestion/pipeline.py:895`、`:1195`、`:1348`；`repository.py:207`；`chunking.py:69` | `ingestion/api.py:377`、`retrieval.py:382`、`pipeline.py:1180,1372` | 切块出参 `source_bbox` | ✅ 通 |
| `knowledge_chunks.index_version` | ✅ | `ingestion/pipeline.py:1223`、`repository.py:201` | `retrieval.py:151-162,181,227,386`；`pipeline.py:1226` | `GET /ingestion/documents/{id}`（文档级） | ✅ 通（真正的索引版本门禁） |
| `space_cost_monthly` | ✅ | `tutor/billing.py:238-277`（`add_usage`：`update ... used_credits + delta`，无行则 insert） | `tutor/billing.py:194-206`（`usage`/`guard`）、`:279-290`（`report`） | `GET /tutor/llm/cost` | ✅ 通；但见 §3.3「`pricing` 为空 → 永远计 0」 |

**本节小结**：抽查 **11 个字段 + 1 张表**，结果为 **6 通 / 1 允许 / 5 断**——
- **6 通**：`evidence_weight`、`weight_source`、`provisional`、`source_bbox`、`index_version`、`space_cost_monthly`（链路完整可验证）；
- **1 允许**：`soft_evidence_weight`（`docs/CONTRACTS.md:306` 明示 V1 存不用）；
- **5 断**：`unstable`（只写不读）、`canonical_concept_id`（永远 NULL）、`hint_detail` / `parser_confidence` / `external_task_id`（列与校验都在，但系统内没有任何生产者，生产环境恒 NULL）。

---

## 3. 配置键矩阵

`defaults.json` 共 **18 个顶层段**。下表「读取点」为 `config.get(space, "<section>")` 的直接调用点；段内子键是否被读，另用字面量 + 属性访问双重核对。

### 3.1 段级读取矩阵

| 段 | 直接读取点 | 结论 |
|---|---|---|
| `stage_tag` | `identity/service.py:777`、`ingestion/options.py:133`、`planning/selector.py:75`、`questions/service.py:244` | ✅ 读 |
| `scheduler` | `attempts/estimator.py:464`、`planning/scheduler.py:96`、`planning/tasks.py:128` | ✅ 读（但 3 个子键从不读，见 §3.2） |
| `scheduler_poc` | `planning/scheduler.py:102` | ⚠️ 只读 `enabled`（仅作「必须关闭」断言，`:100,:123`）；`desired_retention` 死键 |
| `tutor` | `tutor/service.py:124,134,137`（`_section(space_id,"tutor")`） | ✅ 读（`l0_l4_thresholds`、`intervention_experiment` 死键，见 §3.2） |
| `aqse` | `planning/selector.py:66` | ✅ 读（`difficulty_range`/`weights`/`max_per_knowledge_point` 全被读） |
| `question_types` | — | ❌ **零读取**（§3.2） |
| `llm` | `tutor/api.py:201`、`tutor/llm_client.py:605,610,918` | ✅ 读（`embedding.dim` 死键） |
| `parse_profile` | `ingestion/options.py:150` | ✅ 读 |
| `capacity` | `planning/scheduler.py:329`（→ `tasks.py:614-615`、`capacity.py:106,147`） | ✅ 读（5 个键全被读） |
| `parse_routing` | `ingestion/pipeline.py:205,234,353` | ✅ 读（3 个 profile × 5 键全被读） |
| `budget` | `tutor/billing.py:182`；`ingestion/options.py:121-122`（`budget_policy`，被 `pipeline.py:806,999` 使用） | ✅ 读 |
| `pii_policy` | `ingestion/options.py:126`（`merged_section`）、`tutor/llm_client.py:676,696` | ✅ 读 |
| `mastery_mapping` | `attempts/estimator.py:473` | ✅ 读（8 个键全被读） |
| `external_egress` | — | ❌ **零读取、零字面量**（§3.2 / §8.1-P1） |
| `pricing` | `tutor/llm_client.py:918` | ⚠️ 读，但默认值是 `{}`（`defaults.json:136`）→ 见 §3.3 |
| `parse_providers` | `adapters/parse/registry.py:77` | ✅ 读（4 个 provider × 19 键全被读，适配器消费也算读） |
| `killswitch` | `platform/tool_executor.py:354-355`（`KILLSWITCH_SECTION` 常量）；`:272-297` | ✅ 读 |
| `stage_profiles` | `identity/service.py:754`、`ingestion/options.py:145` | ✅ 读（作为覆盖源；内容与顶层段重复，属设计） |

### 3.2 配置了但代码从不读（8 组）

| 配置键 | 位置 | 全仓引用 | 说明 | 分类 |
|---|---|---|---|---|
| `external_egress.allow_list` / `.deny_by_default` / `.retention_external_days` / `.audit_every_call` | `defaults.json:109-135` | **0 次**（`grep allow_list\|deny_by_default\|audit_every_call\|retention_external_days` → 无命中） | 12.4「外发白名单、默认全关」的唯一执行依据；`docs/SPEC_INDEX.md:145` 把它标成 ✅ 已完成，但代码里没有任何一段读它 | **P1 应通而断** |
| `question_types` | `defaults.json:42` | 0 次（仅 `identity/service.py:800` 的 docstring 提到「下游 `config.get(space_id,"question_types")` 能拿到空间值」——**下游并不存在**） | 题型白名单从未被校验；`questions`/`planning` 都不读 | P1 应通而断（或删） |
| `tutor.l0_l4_thresholds.{L1,L2,L3,L4}` | `defaults.json:21-26` | 0 次（`grep l0_l4_thresholds` → 无命中） | 阶梯升层阈值实际硬编码在 `tutor/ladder.py` / `tutor/service.py`（`level_index(...) >= 2` 等多处） | P2 死键（或补读） |
| `tutor.intervention_experiment.{enabled,split}` | `defaults.json:27-30` | 0 次 | 「干预实验 A/B 分桶」从未实现 | P2 死键（预留） |
| `scheduler.prereq_gap_threshold` | `defaults.json:7` | **0 次**（app/tests/offline 均无） | 先修缺口阈值；`knowledge` 的 `prereq_gap` 用别的方式判定 | P2 死键 |
| `scheduler.max_interval_days` | `defaults.json:8` | 生产 0 次；仅 `tests/kernel/test_config.py:220-222` 用作**配置合并机制**的样例 | 复习间隔上限从未生效（`planning/scheduler.py` 只用 `intervals_days` + `interval_scale`） | P2 死键 |
| `scheduler_poc.desired_retention` | `defaults.json:13` | 生产 0 次；`offline/fsrs/params.py:21,97,154,296` 用的是**离线 PoC 自己的参数**，不读引擎配置 | V1 生产链路不消费 | 允许（`docs/CONTRACTS.md` 写明 FSRS 仅离线） |
| `llm.embedding.dim` | `defaults.json:50` | 0 次（`grep "\bdim\b"` 仅命中 `ingestion/api.py:394-395`、`schemas.py:126` 的响应字段） | 向量维度不参与校验/建表；`_space_model_config` 只读 `model_alias`、`batch_size`（`llm_client.py:611-656`） | P2 死键 |

**附带发现**：`stage_profiles.{vocational,adult}._note`（`defaults.json:296,307`）是纯注释键，会被合并进配置树但无人读，属允许。

### 3.3 读了但实际不生效（不是死代码，是「空转」）

- `pricing` 默认 `{}`（`defaults.json:136`），`llm_client.py:910-918` 查不到单价 → `cost_credits=None`；`billing.py:250-251` 把 `used_credits` 只加 0、`unpriced_calls+1`。结果：`budget.monthly_credits` 的 4 个额度与 `on_exceed`/`warn_at` **永远不可能触发**。`docs/CONTRACTS.md:77-78` 明确「查不到单价 → NULL，不许记 0」并接受「未计价」口径，所以这是**待运营填表**而不是代码缺陷，但值得在验收文档里显式标红。
- `scheduler_poc.enabled=false` 是「必须关闭」的断言开关（`planning/scheduler.py:100,123`），不是功能开关；打开只会得到告警。属允许。

### 3.4 反方向缺口：代码在读、`defaults.json` 里没有的段（3 个）

| 段 | 读取点 | 现象 |
|---|---|---|
| `parse_polling` | `ingestion/options.py:106`（`merged_section(..., DEFAULT_POLLING)`） | `defaults.json` 无此段，默认值只在代码常量 `DEFAULT_POLLING` 里 |
| `chunking` | `ingestion/options.py:114`（`DEFAULT_CHUNKING`） | 同上 |
| `retrieval` | `ingestion/options.py:118`（`DEFAULT_RETRIEVAL`） | 同上 |

这三段的**运行时取值是对的**：`merged_section` 先试 `config.snapshot(space)`（`options.py:83-91`），`ConfigRegistry.snapshot()` 会把任意 section 的 space 覆盖合并进来；只有拿不到 `snapshot` 时才回落到 `get`。但它们**不在 `defaults.json` 里**，导致：

1. `GET /api/v1/platform/config/{section}` 对这三段恒返回 `{}`——因为 `ConfigService.effective()` 直接调 `self._registry.get(space, section)`（`platform/config_service.py:93-94`），而 `ConfigRegistry.get()` 对「不在 defaults 的 section」**提前返回 default、跳过 override**（`kernel/config/registry.py:106-107`）。
2. 同一条路径下 `PUT /platform/config/{section}` 的响应里 `value` 也是 `{}`（`platform/api.py:148-156`），运营会以为没生效，其实运行时已生效。

判定：P2（管理面读数与运行时不一致）。处置：把这三段的默认值补进 `defaults.json`，或让 `ConfigService.effective()` 改走 `snapshot(space).get(section)`。

---

## 4. 事件矩阵

### 4.1 发布清单（11 个主题 / 7 个 `publish` 调用点，`tutor` 5 个主题共用 `_publish`）

| 主题 | 发布点 | 订阅者（生产） | 订阅者（测试） |
|---|---|---|---|
| `module.started` | `kernel/registry.py:247` | 0 | 0 |
| `module.stopped` | `kernel/registry.py:282` | 0 | 0 |
| `attempt.recorded` | `attempts/service.py:892` | **0** | 2（`test_attempts.py:922,942`） |
| `attempt.corrected` | `attempts/service.py:1009` | **0** | 0 |
| `review.scheduled` | `planning/scheduler.py:482-494` | **0** | 1（`test_planning.py:776`） |
| `attempt.e3` | `tutor/service.py:372` | **0** | 0 |
| `tutor.hint_offered` | `tutor/service.py:617`（经 `_publish(topic)` `:375-377`） | **0** | 0 |
| `tutor.hint_accepted` | `tutor/service.py:724` | **0** | 0 |
| `tutor.hint_declined` | `tutor/service.py:753` | **0** | 0 |
| `tutor.paused` | `tutor/service.py:769` | **0** | 0 |
| `tutor.solution_viewed` | `tutor/service.py:804` | **0** | 0 |

### 4.2 订阅清单（生产 0 条）

```
$ grep -rn "\.subscribe(" backend/app   →  0 hit（仅 kernel/events.py:44 的定义与 :52 的内部调用）
$ grep -rn "\.subscribe(" backend/tests →  3 hit（test_events.py:18-19、test_attempts.py:922/942、test_planning.py:776）
```

`EventBus.subscriber_count()`（`events.py:67`）在生产代码 **0 次调用**，只有 `tests/kernel/test_events.py:25-27` 用它——**连「有没有订阅者」这件事都没人在运行时检查**，所以这条断裂不会被任何监控发现。

### 4.3 文档承诺 vs 实现（`docs/DOMAIN_MAP.md:630-638` §9.3「只能走事件总线的交互」）

| 文档声明的事件 | 产生方 → 消费方 | 代码现状 | 判定 |
|---|---|---|---|
| `AttemptRecorded` | `EvidenceEventStore` → `attempts`（状态增量） | 有发布（`attempt.recorded`），消费在同一事务内**同步完成**（`attempts/service.py:870-880`），无订阅者 | 名义存在、实际退化（可接受但违背「只能走事件总线」） |
| `StateUpdated` | `attempts` → `planning`（重算 `next_review_at`/`sched_step`） | **完全不存在**：无主题、无发布、无订阅 | ❌ P0 |
| `E3Recorded` | `EvidenceEventStore` → `planning`（变式/延迟复测入队） | **不存在该主题**；改为在 `attempt.recorded` payload 里放 `requires_variant_retest`（`attempts/service.py:757`），但该键**全仓仅 1 个引用（写它的那行）**，无人读 | ❌ P0 |
| `QuestionPublished` | `questions` → `ingestion`（索引/embedding 刷新） | **完全不存在**（`grep question.published\|QuestionPublished` → 0） | ❌ P1 |
| `ParseTerminal` | `ingestion` → `questions`（草稿）、`platform`（待确认） | **完全不存在**（`grep parse.terminal\|ParseTerminal` → 0；只有 `ingestion/state.py:90` 的异常类 `BudgetExceeded`） | ❌ P1 |
| `BudgetExceeded` / `CircuitOpened` | `tutor`、`ingestion` → `platform`（降级/告警/审计） | **完全不存在**；预算只在 `billing.guard()` 返回值里降级（`billing.py:203-236`），无事件、无告警 | ❌ P1 |
| `MembershipLeft` | `identity` → 全部 space 数据消费方 | **完全不存在**（`grep membership.left\|MembershipLeft` → 0） | ❌ P1 |

### 4.4 定义但从未发布

| 主题 | 定义处 | 发布次数 | 说明 |
|---|---|---|---|
| `config.changed` | `kernel/events.py:28`（`Events.CONFIG_CHANGED`），别名 `events.py:35` | **0** | `docs/MODULE_GUIDE.md:340` 的事件表把它列为「配置版本变化时发」；实际热更走 `ConfigRegistry.register_listener` 的同步回调（`platform/config_service.py:90`、`ingestion/module.py:36`），事件从未发出 |

另：`tutor` 的 5 个主题（`service.py:69-73`）**没有登记进 `Events` 类**，只有模块内字符串常量，违反 `docs/MODULE_GUIDE.md:350`「新增事件：先加到 `Events` 类」的约定。

### 4.5 特别核查：E3 自动复测与调度联动是否成立

**结论：主链路不成立，只有一条窄路径可用。**

1. **期望链路**（`docs/CONTRACTS.md:283`、`docs/DOMAIN_MAP.md:278,634`）：`POST /attempts` 写入 E3 → 自动触发变式/延迟复测任务入队（24h 内）。
2. **实际代码**：
   - `attempts/service.py:755-757` 的注释写着「真正的入队由 planning **订阅** `attempt.recorded` 完成」；
   - 但 `attempts` 的依赖是 `("identity","questions")`（`attempts/module.py:31`），**不含 `planning`**（否则 `identity→questions→attempts→planning` 会成环），所以它只能发事件；
   - 而 `planning` **没有 `subscribe`**（§4.2），`requires_variant_retest` 无人消费 → **E3 入队为 0**。
3. **唯一可用路径**：`tutor` 侧 `DefaultTutorService._trigger_retest()` 用 `importlib` 动态解析 `planning.LearningTaskService` 并直接调 `create_retest_task`（`tutor/service.py:308-319`、`:349-361`）。只有走过「导师会话 → 触发 E3」这一条时复测才入队；`POST /attempts` 直接写的 E3（前端练习页就是这条，`frontend/src/modules/practice/api.ts:31`）不会入队。
4. **降级事件是死的**：解析失败时发 `attempt.e3`（`tutor/service.py:371-372`），该主题 **0 订阅者** → 降级路径等于静默丢弃。

**调度联动同样断**：`FixedIntervalReviewScheduler.schedule()` 发布 `review.scheduled`（`planning/scheduler.py:481-494`），设计上由 `attempts` 消费并回写 `user_knowledge_states.next_review_at` / `sched_step`；但 `attempts` 无订阅者，且这两个字段**全仓只在建行时赋值一次**（`attempts/service.py:335-336`：`sched_step=0`、`next_review_at=None`，`:339` `schedule_reason=None`），之后再无 `Store`/`setattr` 写入（`grep sched_step\|next_review_at` 仅命中模型定义、建行、`schemas.py:180` 的出参 DTO、以及 planning 自己的 `ReviewSchedule`）。因此：**排期算得出来、事件发得出去、状态永远不回来**。

---

## 5. 路由覆盖对照（只列异常项）

### 5.1 总量

| 维度 | 数量 |
|---|---:|
| `app.openapi()` 路径 × 方法 | **123** |
| 前端 `frontend/src` 实际调用端点 | **15**（18 处调用点，与 `docs/audits/frontend.md:17` 一致） |
| 有 HTTP 测试覆盖（`tests/**` 中真实请求路径） | **104** |
| 前端从不调用 | **108** |
| 无任何 HTTP 测试 | **19**（其中 17 条前端也不用） |
| **前端在用但没有 HTTP 测试的端点** | **2**（都在 `attempts`） |
| 完全没测的写接口（POST/PUT/PATCH/DELETE） | **9** |

### 5.2 前端从不调用的 108 条（按模块归类）

| 模块 | 未接前端 | 其中被测试覆盖 | 判定 |
|---|---:|---:|---|
| `identity` | 11 | 11 | 管理/邀请/空间管理，**合理预留**（前端只有登录/注册/刷新/切换空间） |
| `platform` | 17 | 16 | 治理后台（配置热更、审计、确认单、killswitch、PII、工具闸门），**合理预留**（无管理端 UI） |
| `planning` | 20 | 15 | goals/plans/capacity/selection 全无 UI；**产品面预留**，但 `tasks`/`due` 是核心页面数据源，前端只用了 `tasks/today`，属**部分接通** |
| `ingestion` | 10 | 9 | 文档导入/解析/检索全无 UI，**明显预留**（P1：整个通道无前端入口 + worker 无驱动，见 §6.4） |
| `knowledge` | 16 | 15 | 知识图谱 CRUD 无 UI（前端只读 `GET /knowledge/nodes` 用于名称映射，`frontend/src/kernel/api/knowledge.ts:15`），**预留** |
| `tutor` | 11 | 8 | 导师会话全无 UI（前端只用了 `llm/models`、`llm/config` 三条），**预留** |
| `questions` | 11 | 11 | 出题/审题/贡献/我的题集无 UI（前端只用列表+详情），**预留** |
| `attempts` | 6 | **0** | 见 §5.3/§5.4，**P1** |
| `evaluation` | 3 | 3 | 离线评测，**合理预留**（`evaluation/module.py:3` 明示「不注册 HTTP 业务能力」） |
| `_meta` / `health` / `example` | 3 | 3 | 运维/脚手架，**合理** |

> 108 条里 **91 条有 HTTP 测试**，所以「前端不调」多数是**有测试背书的后端预留**，不是烂尾；真正异常的是下面两节。

### 5.3 从未被 HTTP 测试的 19 条

**其中 2 条恰恰是前端正在用的**：`POST /api/v1/attempts` 与 `GET /api/v1/attempts/states/knowledge`——练习页提交作答、看板/练习看掌握度全靠这两个接口（`frontend/src/modules/practice/api.ts:32,37`、`dashboard/api.ts:12`），但它们没有任何 HTTP 层测试。

| 方法 | 路径 | 备注 |
|---|---|---|
| GET | `/api/v1/attempts` | attempts 模块整体 0 HTTP 测试 |
| POST | `/api/v1/attempts` | **证据主写入口（record）**，`correct` 是另一条写入口 |
| GET | `/api/v1/attempts/states/capability` | 读永远空的表 |
| GET | `/api/v1/attempts/states/knowledge` | 前端 dashboard/practice 都在用，却无 HTTP 测试 |
| GET | `/api/v1/attempts/states/knowledge/{knowledge_point_id}` | |
| POST | `/api/v1/attempts/states/knowledge/{knowledge_point_id}/recompute` | |
| GET | `/api/v1/attempts/weights` | 权重口径自证接口 |
| POST | `/api/v1/attempts/{attempt_id}/correct` | 更正链路 |
| POST | `/api/v1/ingestion/parse-tasks/{task_id}/retry` | |
| GET | `/api/v1/knowledge/ping` | |
| GET | `/api/v1/planning/due` | |
| GET | `/api/v1/planning/ping` | |
| POST | `/api/v1/planning/selection/next` | AQSE 选题入口 |
| GET | `/api/v1/planning/tasks` | |
| PATCH | `/api/v1/planning/tasks/{task_id}` | |
| POST | `/api/v1/platform/confirmations/{confirmation_id}/reject` | |
| GET | `/api/v1/tutor/sessions/{session_id}` | |
| POST | `/api/v1/tutor/sessions/{session_id}/hint/accept` | |
| POST | `/api/v1/tutor/sessions/{session_id}/rubric` | |

### 5.4 测试覆盖缺口（模块级）

| 模块 | `api.py` 路由数 | HTTP 测试命中 | 覆盖率 | 结论 |
|---|---:|---:|---:|---|
| `attempts` | 8 | **0** | **0%** | ❌ **核心写入口零 HTTP 测试**；`tests/modules/test_attempts.py`（1082 行）全部是 service 层直调 |
| `ingestion` | 10 | 9 | 90% | ⚠️ 缺 `retry` |
| `tutor` | 14 | 11 | 79% | ⚠️ 缺 `session 详情`、`hint/accept`、`rubric` |
| `knowledge` | 17 | 16 | 94% | ⚠️ 缺 `ping`（可接受） |
| `planning` | 22 | 17 | 77% | ⚠️ 缺 5 条（含 `selection/next`、`PATCH tasks`） |
| `platform` | 17 | 16 | 94% | ⚠️ 缺 `reject` |
| `identity` | 16 | 16 | 100% | ✅ |
| `questions` | 13 | 13 | 100% | ✅ |
| `evaluation` | 3 | 3 | 100% | ✅ |
| `_meta`/`health`/`example` | 3 | 3 | 100% | ✅ |

**完全没测的写接口（9 条）**：`POST /attempts`、`POST /attempts/states/knowledge/{id}/recompute`、`POST /attempts/{id}/correct`、`POST /ingestion/parse-tasks/{id}/retry`、`POST /planning/selection/next`、`PATCH /planning/tasks/{id}`、`POST /platform/confirmations/{id}/reject`、`POST /tutor/sessions/{id}/hint/accept`、`POST /tutor/sessions/{id}/rubric`。

---

## 6. 适配器 / 离线模块 / 模块化残留

### 6.1 `app/adapters/**` 全部被生产代码引用（无孤儿）

| 适配器 | 引用点 | 判定 |
|---|---|---|
| `LLMGatewayAdapter` / `GatewayConfig` / `ModelCatalog` | `tutor/module.py:17,62`；`tutor/llm_client.py:40`；`tutor/api.py:17` | ✅ 真实使用 |
| `redis_store.build_kv` / `KV` / `RedisUnavailable` / `encode_bool` / `decode_bool` | `platform/module.py:9,60`；`platform/tool_executor.py:33,415` | ✅ 真实使用 |
| `parse.registry.ParseProviderRegistry` / `HttpJsonParseProvider` / `TextPassthroughProvider` / `config.*` / `mapping.*` | `ingestion/pipeline.py:35`；`adapters/parse/registry.py:15-23` | ✅ 真实使用 |

> 未发现「只在测试里被引用」的适配器类。`app/modules/evaluation/adapters.py` 的 `PyBKTAdapter`/`PyIrtAdapter`/`PyEdmineAdapter` 在 `adapters.py:313-315` 有注册表、`adapters.py:356-358` 有 `__all__`，`runner.py:23` 与 `api.py:23` 引入 `describe_backends`——属可选后端探测（`describe_backends` 只报告可用性，不实例化），符合「离线可选」定位。

### 6.2 `offline/**` 未被 `app/**` 引用（符合预期）

```
$ grep -rn "offline\|fsrs" backend/app
  → 10 处命中，全部是注释/文档字符串、`evaluation/schemas.py:226` 的 mode="offline"
    字面量、`evaluation/api.py:74` 的响应文案，以及 `planning/scheduler.py:100,123`
    的 scheduler_poc 断言守卫；**0 处 import offline / from offline**
```
`planning/scheduler.py:100,123` 只用 `scheduler_poc.enabled` 做「FSRS 必须保持关闭」的断言，不引入离线包。**结论：正确隔离**，与 `docs/integrations/fsrs_poc.md` 的「仅离线 PoC」一致。

### 6.3 startup 注册了服务但没有任何 API 使用

- `attempts`：`CognitiveStateEstimator`（§1.2 #2）
- `knowledge`：`SqlKnowledgeGraphService`（#10）
- `planning`：`SchedulerKernel`/`ReviewScheduler`/`QuestionSelector`（#12-14）
- `platform`：`SqlPendingConfirmationService`/`AuditService`/`ToolExecutor`/`ToolCatalog`（#20-23）

合计 9 条，见 §1.2。**没有**发现「模块 router 为空但注册了服务的死模块」——`_template` 被注册器按 `_` 前缀排除（`kernel/registry.py:332-335`），`example` 是脚手架但路由可访问。

### 6.4 未接线的进程入口（`ingestion` 解析轮询）

- `app/modules/ingestion/worker.py` 是独立 CLI（`worker.py:211-229` `main()` / `__main__`），API 只做 `BackgroundTasks` 的一次推进（`ingestion/api.py:91-97 _advance` → `pipeline.process_task`）。
- 但 `worker.py` **在 `app/**` 内 0 次被 import**（`grep "app.modules.ingestion.worker"` → 仅 `factory.py:1` 的 docstring），`docker-compose.yml` 只有 `postgres`/`redis`/`backend` 三个 service，`Makefile` 无 `worker` 目标，启动钩子也没有。
- 后果：解析任务进入 `SUBMITTED/POLLING` 后，**只有人手动 `python -m app.modules.ingestion.worker` 才会推进**。`docs/integrations/cloud_parse.md` 也没有给出这条命令（`grep worker` → 无命中）。
- 判定：P1（异步链路无驱动），处置见 §8.2。

---

## 7. 允许的预留 vs 应通而断

### 7.1 允许的预留（有文档/注释依据，不建议删）

| 项 | 依据 | 建议 |
|---|---|---|
| 9 个未解析的服务注册（§1.2 #2、#10、#12-14、#20-23） | 跨模块契约需要「先注册后有人用」；`tutor/api.py:4-5` 明示 V1 无工具调用 | 保留但**在契约文件里注明「当前无消费者」**，避免下次审计重复发现 |
| `soft_evidence_weight` 只写不读 | `docs/CONTRACTS.md:306`「V1 存不用，V2 消费」 | 保留 |
| `user_capability_states` 空表 + `GET /states/capability` 恒空 | `attempts/models.py:240-245` 明示「V1 只建表」 | 保留；响应加 `not_ready` 字段更诚实 |
| `growth_snapshots` + `rebuild` 空壳 | `platform/growth.py:1-7,22-25` 明示 TODO | 保留 |
| `tool_policies` 空 + 工具闸门 deny-all | V1 无 agent 工具；`register_tool` 仅测试 | 保留（安全默认 = deny） |
| `scheduler_poc.*`、（`offline/fsrs`） | FSRS 仅离线 PoC | 保留 |
| `stage_profiles.{vocational,adult}._note` | 占位注释 | 保留 |
| 91 条「有测试、无前端」的路由 | 管理/内部/离线评测接口 | 保留 |
| `example` 模块 + `example_notes` 表 | 脚手架示例 | 表可删（见 §8.3），模块保留 |

### 7.2 应通而断（真问题）

| 项 | 断在哪 | 级别 |
|---|---|---|
| 事件总线生产端 0 订阅者 | `app/**` 中 `subscribe(` 0 次，11 个主题全部无人消费 | **P0** |
| E3 → 变式/延迟复测入队 | `attempts` 只发 `attempt.recorded` + `requires_variant_retest` 标志；`planning` 不订阅；注释与文档都宣称已接 | **P0** |
| `review.scheduled` → `next_review_at`/`sched_step` 回写 | 订阅者缺失；两字段仅建行时赋值，之后永不再写 | **P0** |
| `attempts` HTTP 层 0 测试 | 8 条路由（含证据主写入口 `POST /attempts` 与更正入口 `POST /{id}/correct`）无任何 HTTP 测试 | **P1** |
| `external_egress` 白名单 | 配置 4 键 0 引用，但 `docs/SPEC_INDEX.md:145` 标 ✅ | **P1** |
| `question_types` | 0 引用，仅一处 docstring 谎称「下游会读」 | **P1** |
| `unstable` / `canonical_concept_id` | 只写不读 / 永远 NULL，且都不在 DTO 里 | **P1** |
| `question_versions` / `question_review_events` | 只写不读，无任何查询出口 | **P1** |
| `ParseTerminal` / `BudgetExceeded` / `MembershipLeft` / `QuestionPublished` / `StateUpdated` | 文档 §9.3 承诺，代码 0 实现 | **P1** |
| `ingestion` worker 无驱动入口 | 无 compose service / Makefile 目标 / 启动钩子 | **P1** |
| `config.changed` 常量 | 定义 + 文档登记，0 发布 | P2 |

---

## 8. 严重度清单与处置建议

> 处置一律给「建议」，**本次不修改任何代码**。

### 8.1 P0 —— 宣称闭环但链路断（3 个）

**P0-1｜事件总线在生产代码中只有发布、没有订阅**
- 证据：`app/**` 内 `subscribe(` 出现 **0 次**（唯一实现 `kernel/events.py:44`），故 11 个主题的 `subscriber_count()` 在生产中恒为 0；订阅只存在于测试（`test_events.py:18-19`、`test_attempts.py:922,942`、`test_planning.py:776`）。
- 影响：`EventBus` 事实上退化为「日志广播」。任何依赖事件的跨模块行为**全部静默失效**，且 `publish` 返回值被忽略、`subscriber_count` 无人调用，**监控也不可能发现**。
- 建议处置（三选一，需产品决策）：
  1. **补订阅**：按 §4.3 在 `planning`/`ingestion`/`platform` 的 `startup` 里 `ctx.events.subscribe(...)` 并保存 unsubscribe 回调到 `shutdown`；
  2. **改同步**：承认事件总线只用于可观测性，把文档 §9.3 改成「同步调用 + 事件仅观测」；
  3. **最小可行**：至少在启动日志里打印各主题订阅者数，并在 CI 里加断言「§4.3 的 6 类关键主题订阅者 ≥ 1」。

**P0-2｜E3 写入 → 变式/延迟复测入队不存在**
- 证据：`attempts/service.py:755-757` 注释宣称「真正的入队由 planning 订阅 `attempt.recorded` 完成」；`planning` 无订阅；`requires_variant_retest` 全仓仅 1 个引用（写它的那行）；`attempts/module.py:31` 的 `depends_on` 不含 `planning`（结构上也无法直调）。
- 影响：`POST /attempts` 写入 E3（前端练习页正是这条，`frontend/src/modules/practice/api.ts:31`）**不会产生任何复测任务**；只有 `tutor` 会话内的 E3 走直调路径能入队（`tutor/service.py:349-361`）。项目书 7.4 / `docs/CONTRACTS.md:283` 的验收口径不成立。
- 建议处置：在 `planning/module.py` 的 `startup` 里订阅 `Events.ATTEMPT_RECORDED`，命中 `requires_variant_retest==True` 时调 `PlanningService.create_retest_task`（payload 里已经带够字段：`space_id`/`user_id`/`question_id`/`knowledge_state_changes`）；`shutdown` 里退订。

**P0-3｜`review.scheduled` 无人消费 → 复习时间永不回写**
- 证据：发布点 `planning/scheduler.py:481-494`；`user_knowledge_states.sched_step`/`next_review_at`/`schedule_reason` 仅在建行时赋值（`attempts/service.py:335-336,339`），全仓无第二次写入；`attempts` 无订阅者。
- 影响：`attempts` 侧永远显示「从未排期」，`planning` 的 `next_due()`（`scheduler.py:497-527`）只能靠自己的 `tasks` 表兜底；6.2「StateUpdated 重算 next_review_at/sched_step」不成立。
- 建议处置：`attempts/module.py` 订阅 `Events.REVIEW_SCHEDULED`，用 payload 里的 `user_id`/`knowledge_point_id`/`next_review_at`/`step`/`reason` 更新状态行（按 user+kp 定位，注意 `space_id` 校验）；或明确删除这三列并在文档里声明「排期只存在于 planning.tasks」。

### 8.2 P1 —— 关键字段永远空 / 关键事件无订阅 / 核心接口无测试（8 个）

| 编号 | 问题 | 证据 | 建议处置 |
|---|---|---|---|
| P1-1 | **`attempts` 8 条路由 0 HTTP 测试** | §5.4；`tests/modules/test_attempts.py` 全为 service 直调 | 补 8 条冒烟测试（`POST /attempts` 幂等 + 422、`correct`、`states/*`、`weights`），复用 `tests/conftest.py` 的 app fixture |
| P1-2 | `external_egress` 白名单零引用 | `defaults.json:109-135`；全仓 0 命中；`docs/SPEC_INDEX.md:145` 标 ✅ | 在 `ingestion/pii.py` / `tutor/llm_client.py` 的外发点上读 `allow_list` 做通道校验；否则删段并把文档改 ❌ |
| P1-3 | `question_types` 零引用 | `defaults.json:42`；仅 `identity/service.py:800` docstring 提到 | 在 `questions`/`planning` 的题型校验里读它，或删段 |
| P1-4 | `unstable` 只写不读 | 写：`attempts/service.py:420`；读：0；DTO 无 | 加进 `KnowledgeStateView`/`KnowledgeStateResponse`（`attempts/contracts.py:31-38`、`schemas.py:198-206`），供导师/看板做「状态抖动」提示 |
| P1-5 | `canonical_concept_id` 永远 NULL | 唯一写入 `attempts/service.py:323` 写死 `None`；读 0 | 要么接入「同义知识点归一」写入，要么删列并在文档标注 V2 |
| P1-6 | `question_versions` / `question_review_events` 只写不读 | `questions/service.py:1115` / `:1377,1432,1472`；0 读 | 补 `GET /questions/{id}/versions` 与审核流水查询，或标注「仅审计留存」 |
| P1-7 | `ParseTerminal`/`BudgetExceeded`/`CircuitOpened`/`MembershipLeft`/`QuestionPublished` 五类事件 0 实现 | §4.3 | 至少为 `BudgetExceeded`（`billing.guard` 已经能判定）与 `MembershipLeft`（`identity` 已有移除成员路由）补发布 + platform 订阅；其余在 `DOMAIN_MAP §9.3` 标注「V2」 |
| P1-8 | `ingestion` worker 无驱动入口 | §6.4 | `docker-compose.yml` 加 `worker` service（`command: python -m app.modules.ingestion.worker --interval 5`）或 Makefile 目标，并在 `cloud_parse.md` 写运行方式 |

### 8.3 P2 —— 预留未用 / 冗余注册 / 死表死键（12 个）

| 编号 | 问题 | 证据 | 建议处置 |
|---|---|---|---|
| P2-1 | 9 个服务注册从未被解析 | §1.2 | 按归属逐条处理：`planning` 3 个（`SchedulerKernel`/`ReviewScheduler`/`QuestionSelector`）可直接删——HTTP 每次 `build_bundle` 重建；`platform` 的 `SqlPendingConfirmationService`（父契约已覆盖）与 `AuditService`（构造注入已足够）可删；`knowledge` 的 `SqlKnowledgeGraphService`、`attempts` 的 `CognitiveStateEstimator` 可删；`ToolExecutor`/`ToolCatalog` 保留并加「当前无消费者」注释 |
| P2-2 | `learning_spaces` 死表 | `identity/models.py:150`；0 引用 | 删模型 + 迁移（或注释标 legacy） |
| P2-3 | `strategy_experiments` 死表 | `platform/models.py:254`；0 引用 | 删表或补 A/B 的实现入口 |
| P2-4 | `example_notes` 死表 | `example/models.py:24`；0 引用 | 删表（保留 `example` 模块作脚手架） |
| P2-5 | `tool_policies` 无写入路径 | `tool_executor.py:128-161` 只读 | 提供 seed 脚本/管理接口，或在 `GET /platform/tools` 返回 `not_ready` |
| P2-6 | `growth_snapshots` 无写入路径 | `growth.py:63-73` 空壳 | 实现聚合或在路由返回 501 |
| P2-7 | `llm_call_logs` / `pii_scrub_logs` 只写不读 | §2.3 | 加导出/查询接口（合规需要），或注明「仅留存」 |
| P2-8 | 7 处死配置键 | §3.2（`prereq_gap_threshold`、`max_interval_days`、`desired_retention`、`l0_l4_thresholds`、`intervention_experiment`、`embedding.dim`，外加 §1 的 `question_types` 见 P1-3） | 逐条「补读或删除」；`l0_l4_thresholds` 建议补读（现在硬编码在 `ladder.py`） |
| P2-9 | `config.changed` 定义但从不发布 | `events.py:28,35`；0 发布 | 在 `ConfigRegistry` 版本变化处发布，或删常量+改文档 |
| P2-10 | `tutor` 5 个主题未登记进 `Events` | `tutor/service.py:69-73` | 移进 `kernel/events.py`，避免主题名散落 |
| P2-11 | `pricing` 空 → 预算闸门空转 | `defaults.json:136`；`billing.py:250-251` | 属运营填表；建议在 `docs/VERIFICATION.md` 标注「预算门禁未启用」直到 `pricing` 有值 |
| P2-12 | `parse_polling`/`chunking`/`retrieval` 三段不在 `defaults.json`，管理读接口恒返回 `{}` | §3.4；`ingestion/options.py:106,114,118`；`platform/config_service.py:93-94` | 三段默认值补进 `defaults.json`，或 `effective()` 改走 `snapshot(space)` |

---

## 9. 最小修复清单（按收益/成本排序）

| # | 动作 | 成本 | 收益 | 解决问题 | 涉及文件 |
|---|---|---|---|---|---|
| 1 | `planning/module.py` 订阅 `attempt.recorded`，对 `requires_variant_retest` 调 `create_retest_task`；`attempts/module.py` 订阅 `review.scheduled` 回写 `next_review_at`/`sched_step`/`schedule_reason` | **中**（2 个文件、各约 20 行 + 退订） | **极高**：一次性修复 P0-1/2/3，E3 自动复测与调度联动同时成立 | P0-1~3 | `planning/module.py`、`attempts/module.py` |
| 2 | 补 `attempts` 8 条路由的 HTTP 冒烟测试（含 `POST /attempts` 幂等与 422） | **低**（复用 conftest） | 高：证据主写入口从 0 覆盖到有回归网 | P1-1 | `tests/modules/test_attempts_api.py`（新） |
| 3 | 删/标注 9 个未解析注册（planning 3 个可直接删） | **极低**（删行） | 中：矩阵变干净，后续审计不再重复报 | P2-1 | 5 个 `module.py` |
| 4 | 死配置：能读的补读（`l0_l4_thresholds`、`max_interval_days`），无实现的删段（`intervention_experiment`、`embedding.dim`、`prereq_gap_threshold`）；`question_types` 见 #7 | **低** | 中：消除「配置看起来可调、其实无效」的误导 | P2-8 | `defaults.json` + 3 个读取点 |
| 5 | `external_egress` 落地或明确下线：外发点读 `allow_list` 校验 channel+purpose；做不到就把 `docs/SPEC_INDEX.md:145` 改 ❌ 并在 `CONTRACTS.md §13` 标「未实现」 | **中高**（安全语义，需评审） | 高：文档与代码不再互相打脸 | P1-2 | `ingestion/pii.py`、`tutor/llm_client.py`、文档 |
| 6 | `unstable` 进 DTO；`canonical_concept_id` 删或实现 | **低** | 中：防呆字段真正可用 | P1-4/5 | `attempts/contracts.py`、`schemas.py`、`models.py` |
| 7 | `question_types` 接到题型校验（或删） | **低** | 中：题型白名单恢复意义 | P1-3 | `questions/service.py` 或 `defaults.json` |
| 8 | `ingestion` worker 进 `docker-compose.yml` + 文档命令 | **低** | 中：异步解析链路由「手动」变「自愈」 | P1-8 | `docker-compose.yml`、`Makefile`、`cloud_parse.md` |
| 9 | 死表清理（`learning_spaces`、`strategy_experiments`、`example_notes`） | **低** | 低-中：44 → 41 张表，迁移更干净 | P2-2~4 | 3 个 `models.py` + 新迁移 |
| 10 | `BudgetExceeded`/`MembershipLeft` 发布 + platform 订阅告警 | **中** | 中：治理闭环 | P1-7 | `tutor/billing.py`、`identity/service.py`、`platform/module.py` |
| 11 | `tool_policies` seed + `growth` 聚合实现 | **中高** | 低（V1 未承诺可用） | P2-5/6 | `scripts/`、`platform/growth.py` |
| 12 | `question_versions` / `question_review_events` 查询接口 | **中** | 低-中 | P1-6 | `questions/api.py` |

> 只做 **#1 + #2 + #3**（成本约 1 人日）即可把 3 个 P0 与 1 个 P1 清零，是本轮性价比最高的三件事。

---

## 附录 A：方法与复现

1. **服务/事件/配置/表引用**：`ast.parse` 遍历 `backend/{app,tests,offline,alembic,scripts}` 下全部 `.py`（app 164、tests 25、offline 14，其余为迁移与运维脚本），对 `Attribute/Keyword/Call/Constant` 建索引；动态解析（`importlib` + `getattr`）单独标注。
2. **表/列**：`import app.modules.*.models` → `Base.metadata.tables` 导出 44 表 / 521 列；与 `alembic/versions/6551151e80a5_initial_schema.py` 的 `op.create_table` 做双向差集（空）。
3. **路由**：`from app.main import create_app; create_app().openapi()`（只构造对象，不连库）→ 123 条；前端路径从 `frontend/src/**/*.ts(x)` 的 `api.get/post/put` + `request(...)` 提取；测试路径用 AST 求值（含 `BASE = "/api/v1/..."` 常量拼接与 f-string），共 257 次请求、6 条无法归一（含 `/raise-not-found`、`/boom` 等故意的不存在路径）。
4. **逐条人工复核**：§2.2/2.3/2.4 的边界表、§3.2 的死配置键、§4.5 的 E3/调度链路，均用 `grep` 二次确认（脚本计数会把 `execute(select(...))` 误判为写、会把 `asyncio.Task` 误判为 `Task` 表）。

## 附录 B：已排除的误报（避免下轮重复挖）

| 一度疑似 | 复核结论 |
|---|---|
| `platform` 直读 `planning.tasks` 表（越界） | 误报：`platform/config_service.py:53` 是 `asyncio.Task`，不是 ORM `Task` |
| `scheduler_poc` 整段废弃 | 部分误报：`enabled` 被读（作「必须关闭」断言，`planning/scheduler.py:100,123`），只有 `desired_retention` 是死键 |
| `external_egress` 可能是「适配器读」 | 复核为否：`adapters/**` 与 `app/**` 全域 0 命中 |
| `pricing` 死配置 | 误报：`tutor/llm_client.py:918` 有读；问题是默认值 `{}`（运营填表），不是死代码 |
| `pii_policy` 零读取 | 误报：经 `merged_section(config, space_id, "pii_policy", ...)`（`ingestion/options.py:126`）与 `_section(space_id,"pii_policy")`（`tutor/llm_client.py:676,696`）读取，只是不叫 `config.get` |
| `app/modules/example` 是漏网死模块 | 保留：脚手架示例，路由 `GET /example/ping` 可达且有测试（`test_http.py:69-70`） |
| `app/modules/_template` 未被发现 | 正确：注册器按 `_` 前缀跳过（`kernel/registry.py:332-335`） |
| 源码中文乱码（`锛?`） | 误报：PowerShell 控制台显示问题；文件本身 UTF-8 正常（`grep "閰\|锛"` → 0 命中） |

---

*报告完 · 只读审计，未修改任何源码/测试/配置；唯一写入为本文档。*