# 审计报告索引

本目录存放**只读审计报告**。报告正文记录审计时的事实与问题，**不回写修复结果**；
修复进度统一在本文件维护。本轮（审计 → 修复）的最终状态以本文件为准。

> **当前状态：本轮修复已完成（2026-12-04）。**
> P0 三项全部关闭并加了回归测试；P1 关键项已验收（事件装配、只读接口、生产安全、
> taxonomy 版本化、FSRS 隔离闸门）；仍未闭环的项在 §4 逐条写明原因，**没有虚报**。
>
> 全量测试：`uv run pytest -q` 最新实测 **746 passed**。本文件更新时用
> `uv run pytest --collect-only -q` 复核为 **746 tests collected**（未重跑约 8 分钟的全量）。

## 报告清单

| # | 报告 | 审计对象 | 结论要点（摘自报告 §0） | 修复状态 |
|---|---|---|---|---|
| 1 | [`backend-core.md`](backend-core.md) | 后端核心链路（进程内 `TestClient`） | identity / questions / attempts / planning-selection / tutor / ingestion 主链路真实调用并落库；但生产装配下事件总线 0 订阅者，`attempt.recorded` / `review.scheduled` 只发不收 | **已修复**：P0-1/2/3 关闭，P1 3 项关闭；P2 部分（见 §2、§4） |
| 2 | [`deadcode.md`](deadcode.md) | 后端死代码 / 断链（44 张表、123 条路由、27 次 `register_service`） | 数据层与路由层真接线；但 27 个注册服务中 9 个生产代码从不解析，11 个事件主题 0 个生产订阅者，6 条「事件驱动闭环」不成立 | **已修复主体**：P0 3/3、P1 3/8 关闭 + 1 项缓解；P2 部分（见 §3、§4） |
| 3 | [`frontend.md`](frontend.md) | 前端 React/Vite 只读审计 | 不是壳子：15 个后端端点 / 18 处调用点全部命中，typecheck 与 build 通过；问题集中在错误路径精细度与少量校验/口径不一致 | **已修复**：P0 0 项，P1 2/2 关闭，P2 6/10 关闭（见 §3） |
| 4 | [`integration-eval.md`](integration-eval.md) | `evaluation` 模块调用链与生效性 | ✅ 被调用且生效（HTTP + CLI 双入口，指标逐项手算复核一致） | **结论不变**；P1「离线孤岛」仍开放（见 §4） |
| 5 | [`integration-fsrs.md`](integration-fsrs.md) | FSRS 离线 PoC 的离线性与生产隔离 | 生产代码确实不引用 FSRS；但隔离闸门存在缺口：只扫 `app/`、禁止根缺 `offline`、离线清单检查为子串匹配、`.dockerignore` 未排除 `offline/` | **已修复**：P2-1/P2-2/P3-2/P3-3 关闭；P3-1 仍开放、P3-4 保留（见 §3、§4） |
| 6 | [`integration-taxonomy.md`](integration-taxonomy.md) | `cn-math-taxonomy` 导入器与知识图谱读取 | 「导入后图谱可读」成立；「走同一写库路径」只在 DB/ORM 层成立，实际未经过 `SqlKnowledgeStore`，另有并行第二套导入实现与 `graph_version` 隔离缺陷 | **已修复**：5.1–5.5 关闭（版本化幂等 + 单一 `write_graph`）；5.6/5.7 保留 |
| 7 | [`integrations-runtime.md`](integrations-runtime.md) | Redis + pgvector、云解析适配器、AI 配置与模型发现 | 三套集成均为真接线（startup 注入 / 请求可观测 / 数据可落库）；低风险项含文档漂移（platform README）、索引名注释不一致、`.env.example` 默认探测本机 Redis | **已修复**：L1–L4 关闭；M1–M3、L5–L6 仍开放（V2/设计边界，见 §4） |

> 说明：上表按目录中**实际存在**的报告登记（7 份）。报告正文保持只读；
> 修复证据统一见 §1，逐项状态见 §2–§4。

## 修复状态图例

| 状态 | 含义 |
|---|---|
| 已修复 | 有本机可复跑的验收命令与真实输出（见 §1），且修复落点明确 |
| 已缓解 | 缺陷的存在条件被消除或风险显著下降，但完整闭环还差一步（如编排/生产数据） |
| 仍开放 | 未修，或只做了记录；**原因**写在对应行，不冒充已完成 |
| 保留 / 不适用 | 明确记录理由（V2 预留、设计边界、信息项），不阻塞发布 |

## 1. 本轮验收证据（均可复跑）

```bash
cd backend

uv run python -m scripts.verify --skip-pytest     # 结果 PASS（见下方输出）
uv run pytest tests/modules/test_event_wiring.py -q           # 9 passed
uv run pytest tests/modules/test_attempts_http.py -q          # 21 passed
uv run pytest tests/modules/test_read_questions.py -q         # 10 passed
uv run pytest tests/modules/test_read_platform.py -q          # 19 passed
uv run pytest tests/modules/test_security_egress.py -q        # 40 passed
uv run pytest tests/modules/test_taxonomy_import.py -q        # 30 passed
uv run python -m offline.fsrs.cli --check-isolation           # 退出码 0（178 文件）
uv run alembic heads                                          # 003_pgvector_embedding_vec (head)
```

本文件更新时的真实输出（2026-12-04 本机，Windows / `uv`）：

```
[PASS] boundaries      1.04s  OK: 0 boundary violations (167 files checked)
[PASS] module_load     1.47s  10 个模块加载成功
[PASS] migration       3.16s  45 张表（含 alembic_version）
[PASS] seed            1.06s  knowledge seed 幂等写入成功
总计 5 步：通过 4，失败 0，跳过 1，耗时 6.73s
结果：PASS

[offline-fsrs] 隔离检查通过：app/** 167 文件 + migrations/** 1 文件 +
alembic/** 4 文件 + scripts/** 6 文件，共 178 文件，无 torch/fsrs/offline import
```

上述定向测试合计 **129 passed**（9+21+10+19+40+30，两条命令跑完）；
全量 746 条以 `uv run pytest -q` 的最新实测为准。

## 2. P0（3 项，全部已修复）

| 编号 | 问题 | 修复落点 | 验收证据 | 状态 |
|---|---|---|---|---|
| P0-1（backend-core §5.1、deadcode P0-1） | 生产装配下 `EventBus` 0 订阅者，事件「只发不收」 | `planning/module.py` 订阅 `attempt.recorded`；`attempts/module.py` 订阅 `review.scheduled`；`shutdown` 退订、重复 startup 不重复订阅 | `grep -n "\.subscribe(" app/modules/*/module.py` → `attempts/module.py:173`、`planning/module.py:173`（各 1 条）；`test_event_wiring.py::test_startup_subscribes_both_topics_exactly_once` | **已修复** |
| P0-2（deadcode P0-2、backend-core §5.2） | E3 写入后不产生变式/延迟复测任务 | `planning/module.py::AttemptRecordedHandler`：`requires_variant_retest=True` 时调 `LearningTaskService.create_retest_task` | `test_e3_enqueues_exactly_one_retest_task`（E3 → 恰好 1 条任务）、`test_e1_does_not_enqueue_retest`、`test_repeated_e3_is_idempotent` | **已修复** |
| P0-3（deadcode P0-3、backend-core §5.3） | `review.scheduled` 无人消费，`next_review_at` / `sched_step` / `schedule_reason` 永不回写 | `attempts/module.py::ReviewScheduledHandler` → `StateRepository.apply_schedule`（按 user+kp 定位，找不状态行不凭空建行） | `test_review_scheduled_updates_knowledge_state`（三项字段均回写）；`test_review_scheduled_ignores_missing_state_row`；订阅者抛错不影响作答 200（`test_handler_exception_does_not_break_attempt`） | **已修复** |

> 旁注：`attempt.recorded` / `review.scheduled` 在真实 lifespan 下**各有且只有 1 个订阅者**，
> 由 `test_event_wiring.py` 断言；事件总线仍是**进程内**实现，多 worker 不共享（见 §4）。

## 3. P1 逐项状态

| 编号（来源） | 问题 | 状态 | 证据 / 原因 |
|---|---|---|---|
| backend-core P1-2 | 复习排程只算不落 | **已修复** | 同 P0-3：`/planning/schedule/review` 发布的事件被 attempts 回写；回归用例见 `test_event_wiring.py` |
| backend-core P1-3 | 作答响应不含认知状态快照 | **已修复** | `attempts/schemas.py` 的作答响应已含 `mastery_level` + `knowledge_state_changes`；`test_event_wiring.py` / `test_attempts.py` 覆盖 |
| backend-core P1-4 | dev 头默认信任（`X-Role` 可伪造 admin） | **已修复** | `kernel/config/settings.py`：`env == "prod"` 时强制 `dev_auth_enabled=False`；`kernel/http/middleware.py` 只在开关开启时采信 dev 头。`test_security_egress.py`（40 passed，含 prod 下强行打开也被忽略） |
| deadcode P1-1 | `attempts` 8 条路由 0 HTTP 测试 | **已修复** | 新增 `tests/modules/test_attempts_http.py`（21 passed）：幂等、422、correct、states、weights |
| deadcode P1-2 | `external_egress` 白名单零引用 | **已修复** | 新增 `platform/egress.py::ConfigEgressPolicy` + `platform/contracts.py::EgressPolicy`；`platform/module.py` 注册，ingestion `pipeline.py` 与 tutor `llm_client.py` 外发前调用；`test_security_egress.py` 覆盖放行/拒绝/降级 |
| deadcode P1-3 | `question_types` 配置零引用 | **仍开放** | `defaults.json` 有该段，但 `app/**` 仍无读取点（`grep question_types app` 仅 `models.py` 的常量与 defaults）；本轮未接题型校验 |
| deadcode P1-4 | `unstable` 只写不读 | **仍开放** | 内部 `StateSnapshot` 有值，但 HTTP DTO（`attempts/contracts.py::KnowledgeStateView`、`schemas.py`）仍未暴露；前端拿不到「状态抖动」 |
| deadcode P1-5 | `canonical_concept_id` 永远 NULL | **仍开放** | `attempts/service.py` 仍写死 `canonical_concept_id=None`；同义归一未实现，列保留 |
| deadcode P1-6 | `question_versions` / `question_review_events` 只写不读 | **已修复** | 新增 `GET /api/v1/questions/{id}/versions`、`GET .../review-events`（`questions/api.py`）；`test_read_questions.py`（10 passed）覆盖权限、分页、404/归档、字段白名单 |
| deadcode P1-7 | 5 类事件（`ParseTerminal`/`BudgetExceeded`/…）0 实现 | **仍开放** | 全仓仍无 `BudgetExceeded` / `MembershipLeft` 等发布点；治理闭环未做 |
| deadcode P1-8 | `ingestion` worker 无驱动入口 | **已缓解** | 已有 `app/modules/ingestion/worker.py`（`--once` / `--interval 5`），但 `docker-compose.yml` 与 `Makefile` 仍未提供 worker 服务/目标；按需手工运行 |
| frontend P1-#1 | 登录 401 被当「会话过期」，误清会话 + 误导提示 | **已修复** | `kernel/api/client.ts`：登录/注册/刷新类请求 `skipAuthRefresh`，`invalid_credentials` 不广播 unauthorized；`AuthProvider.tsx` 只处理真正的会话失效 |
| frontend P1-#2 | E6 展示 0.85、实际按 0.60 入账 | **已修复** | `modules/practice/evidence.ts`：只展示 0.60，文案注明「客观判分 0.85 需 `step_records.objective=true`」 |
| fsrs P2-1 | 隔离扫描只覆盖 `app/**` | **已修复** | `offline/fsrs/isolation.py` 的 `PRODUCTION_SCAN_ROOTS = ("app","migrations","alembic","scripts")`；实测 178 文件（app 167 + migrations 1 + alembic 4 + scripts 6） |
| fsrs P2-2 | 禁止根缺 `offline`，`app` 可 import 离线包而不报错 | **已修复** | `FORBIDDEN_IMPORT_ROOTS` 已含 `"offline"`；`tests/offline/test_fsrs_poc.py` 有负例断言 |
| fsrs P3-1 | `checked=0` 时单调性判 `ok=True`（空洞通过） | **仍开放** | `offline/fsrs/calibration.py::rating_monotonicity` 仍返回 `ok=not inversions`，无三态；当前靠 `insufficient_data` 兜底 |
| fsrs P3-2 | 离线清单检查是子串匹配，注释可骗过 | **已修复** | 新增 `parse_requirement_names()`：逐行去注释、按 PEP 508 包名匹配 |
| fsrs P3-3 | `.dockerignore` 未排除 `offline/` | **已修复** | `backend/.dockerignore` 已排除 `offline/` 与 `requirements-*.txt`；隔离检查含 dockerignore 断言 |
| fsrs P3-4 | `--check-isolation` 成功文案硬编码 | **保留** | 文件计数已改为变量渲染，但 DDL/依赖三句仍是静态文案；不影响判定 |
| taxonomy 5.1 | CLI 未复用 `SqlKnowledgeStore`，两套导入实现 | **已修复** | 新增 `knowledge/service.py::write_graph`；CLI（`importers/taxonomy.py`）与 HTTP `SqlKnowledgeStore.import_graph()` 都只调它 |
| taxonomy 5.2 | `graph_version` 不进幂等键，换版本原地覆盖 | **已修复** | 节点自然键 `(stage_tag, code, graph_version)`、边键 `(from,to,relation,graph_version)`；旧版本保留，并在新版本节点 `metadata.previous_graph_versions` 记录前代。`test_taxonomy_import.py`（30 passed）含换版本共存用例 |
| taxonomy 5.3 | 边去重忽略 `weight` / `graph_version` | **已修复** | 同版本同三元组命中时更新 `weight` / `source_ref`（`write_graph` → `edges_updated`）；换版本则新建边 |
| taxonomy 5.4 | CLI 与 HTTP 校验语义不一致 | **已修复** | 两个入口共用 `write_graph` 的校验与计数（未知 code / 悬空边语义统一） |
| taxonomy 5.5 | 读取服务不按 `graph_version` 过滤 | **已修复** | `service.py` 增加版本谓词与 `_latest_graph_version()`（默认读最新版本，指定版本时精确过滤）；`knowledge_nodes/edges` 唯一约束带 `graph_version`（改在 initial revision，见 `docs/VERIFICATION.md` §6.2） |
| integrations-runtime L1 | `platform/README.md` 文档漂移（仍写只有进程内存） | **已修复** | README 已写明跨进程 Redis 镜像 + `kv_backend` 可观测字段 |
| integrations-runtime L2 | 索引名注释不一致（缺 `ix_pg_` 前缀） | **已修复** | `migrations/sql/006_indexes.sql` 已统一为 `ix_pg_knowledge_chunks_embedding_vec_hnsw` |
| integrations-runtime L3 | `.env.example` 默认启用本机 Redis 探测 | **已修复** | `APP_REDIS_URL=` 留空，注释说明「留空 = 进程内 KV、零网络启动」 |
| integrations-runtime L4 | `redis_enabled` 名不副实且直接暴露 | **已修复** | kill-switch 视图新增 `kv_backend: "memory" \| "redis"`（`platform/api.py`），由实际注入实现判定；`test_read_platform.py` 断言 |

## 4. P2 与仍开放项（保留 / 延后）

### 4.1 后端 / 集成

| 编号 | 问题 | 状态 | 说明 |
|---|---|---|---|
| backend-core P2-5 | 首个平台管理员无创建入口 | **已修复** | 新增 `scripts/create_admin.py`（`ensure_platform_admin`，幂等；支持 `--password` / `APP_ADMIN_PASSWORD` / 交互式），`test_security_egress.py` 覆盖 |
| backend-core P2-2 | `attempt.e3` 是字符串字面量、不在 kernel 常量表 | 仍开放 | `tutor/service.py` 仍自定义 `EVENT_ATTEMPT_E3`，主题不可发现（当前 0 订阅者） |
| backend-core P2-3 / deadcode P2-9 | `module.started` / `module.stopped` / `config.changed` 无订阅者；`config.changed` 从不发布 | 仍开放 | 仅诊断价值，本轮未接线 |
| backend-core P2-4 | 文本直通解析先失败重试一次（`attempt_count=2`） | 未处理 | 未在本轮修复范围，未复核 |
| backend-core P2-10 | 检索向量路始终 `skipped`（无 embedding） | 保留 | 预期降级；不能据此宣称混合检索的向量召回有效 |
| deadcode P1-3 / P2-8 | 死配置键（`prereq_gap_threshold`、`max_interval_days`、`desired_retention`、`l0_l4_thresholds`、`intervention_experiment`、`question_types`） | 仍开放 | `app/**` 仍无读取点（本轮复核）；「看起来可调、其实无效」未消除 |
| deadcode P2-1 | 9 个注册服务从未被解析 | 仍开放 | 未删注册；矩阵噪声仍在 |
| deadcode P2-2/3/4 | 死表 `learning_spaces` / `strategy_experiments` / `example_notes` | 仍开放 | 未删模型/迁移，表数仍是 45（含 `alembic_version`） |
| deadcode P2-5/6 | `tool_policies` 无写入路径、`growth_snapshots` 空壳 | 仍开放 | 无 seed / 聚合实现；`ToolExecutor` 在生产仍是零工具零策略（runtime M2） |
| deadcode P2-7 | `llm_call_logs` / `pii_scrub_logs` 只写不读 | **已修复** | 新增 `GET /api/v1/tutor/llm/calls`、`GET /api/v1/platform/pii/stats`；`test_read_platform.py`（19 passed）覆盖权限、分页、月份过滤、space 隔离、不回传 prompt/response |
| deadcode P2-10 | `tutor` 5 个主题未登记进 `Events` | 仍开放 | 主题名仍散落在 `tutor/service.py` |
| deadcode P2-11 | `pricing` 空 → 预算闸门空转 | 仍开放 | 运营填表；预算门禁仍按空表运行 |
| deadcode P2-12 | `parse_polling`/`chunking`/`retrieval` 不在 `defaults.json` | **已修复** | `defaults.json` 已补三段（管理读接口不再恒返回 `{}`） |
| integrations-runtime M1 | pgvector 只落库对象，检索路径未消费 | 仍开放 | V2 预留：`embedding_vec` / HNSW 仍未读；V1 仍是 JSONB + Python 余弦 |
| integrations-runtime M2 | `ToolExecutor` 生产零工具、零策略 | 仍开放 | 无 `register_tool()`、`tool_policies` 无种子 |
| integrations-runtime M3 | 云解析四通道默认禁用、只接受已脱敏文本 | 保留（设计边界） | 二进制/视觉通道未启用，PII 必须先脱敏；见 `INTEGRATIONS.md` §6 |
| integrations-runtime L5 | kill-switch 各级共用一行 `config_registry`，并发有丢失更新窗口 | 仍开放 | 未加行锁/分行存储 |
| integrations-runtime L6 | 云解析 `poll` 不接受 `live` 热更 | 仍开放 | `submit` 用最新配置、`poll` 用构造期配置；需同时 `enabled=false` 才能立刻停 |
| integration-eval P1 | 评估是「离线孤岛」：无调度、无 CI 回归、无在线消费方 | 仍开放 | 单测随全量 pytest 跑，但没有按天归档/cron，也没有在线模块读取评估结论 |
| integration-eval P2/P3 | 可选后端在 admin 请求线程内真 import；`api.py` 兜底分支不可达 | 保留 | 低风险；未改 |
| 事件总线多 worker | `EventBus` 进程内，不跨进程投递/去重 | 仍开放（V1 范围外） | 同一进程内 publish 后两个订阅者都会跑；独立进程（如单独 worker）发布的事件不会传到 API 进程；Redis 镜像只共享 kill-switch 开关 |
| taxonomy 5.6 | 审计样本非真实上游数据 | 仍开放 | 仓库只有手写 fixture；真实数据/版次/许可证未接 |
| taxonomy 5.7 | CLI 绕过模块生命周期 | 保留 | CLI 自建 `Database`，不跑 `ModuleRegistry.startup`；落库目标一致 |
| fsrs E-1 | 目录里出现临时 `*.db` 导致卫生用例偶发红 | 已消除（环境） | 复核时已清掉 `backend/dev.db`（只有 `alembic_version` 的空库，默认 alembic 连接会顺手生成）；跑全量前请确认 `backend/*.db` 为空，该用例对并发产物仍敏感 |

### 4.2 前端 P2

| 编号 | 问题 | 状态 | 说明 |
|---|---|---|---|
| P2-#3 | 非 UUID `question_id` 文案写成 404 | **已修复** | `PracticePage.tsx` 先用 `isUuid()` 拦截，并按 `validation_failed` / 404 分开提示 |
| P2-#4 | 长度/上限校验缺口 | **已修复** | `SettingsPage`（`MODEL_ALIAS_MAX`）/ `RegisterPage`（`DISPLAY_NAME_MAX`）/ PracticePage 已加 `maxLength` |
| P2-#5 | 422 字段级明细不展示 | **已修复** | `client.ts` 从 `details.errors[].loc/msg` 抽 `fieldIssues`，表单可逐字段展示 |
| P2-#6 | 自动判分靠猜 `answer` 键名，无契约 | 仍开放 | `judge.ts` 仍按 `value/values/answer/correct/text` 猜；契约未固化到 `CONTRACTS.md` |
| P2-#7 | 刷新令牌时网络失败直接强制登出 | **已修复** | `client.ts` 区分 401 与网络错误（status 0 保留会话并提示重试） |
| P2-#8 | 登出不撤销 token | 仍开放 | 前端只清 localStorage，后端无 logout/revoke；refresh 到期自然失效 |
| P2-#9 | 容量接口失败只降级为一行提示，无重试 | **已修复** | Dashboard 已提供「重试」按钮（`onRetry` / `reload`） |
| P2-#10 | 知识点名称只取前 200 条 | 仍开放 | `useKnowledgeNames.ts` 仍 `limit: 200`；节点更多时显示截断名 |
| P2-#11 | 8 处死代码 | **已修复** | 复核 `dropSessionAndNotify` / `invalidateSessionCache` / `getModule` / `InlineLoading` / `api.patch` / `api.delete` 等已无引用 |
| P2-#12 | 404 页/未知路由 | 保留（记录） | `App.tsx` 的 `path:'*'` 落到 NotFoundPage，体验可接受 |

## 5. 关键更新摘要（给 lead 的一页纸）

- **P0 全关**：事件总线两个主题各 1 个生产订阅者；E3 自动建复测任务；`review.scheduled` 回写
  知识状态的 `next_review_at` / `sched_step` / `schedule_reason`。回归 9 例。
- **只读接口补齐**：questions `versions` / `review-events`（10 例）、tutor `llm/calls` +
  platform `pii/stats`（合计 19 例）、killswitch `kv_backend`。
- **安全**：`APP_ENV=prod` 强制关闭 dev 头；`EgressPolicy` 接线到 ingestion / tutor 外发点；
  `scripts/create_admin.py` 提供首管理员引导。回归 40 例。
- **taxonomy**：节点/边按 `(stage,code,graph_version)` 幂等，旧版本保留；CLI 与 HTTP
  共用 `write_graph`；30 例回归。迁移 head 仍是 `003`（唯一键改在 initial revision）。
- **FSRS 隔离**：扫描扩到 `app/migrations/alembic/scripts`（178 文件），禁止 `offline` 导入，
  `.dockerignore` 排除离线物；`--check-isolation` 退出码 0。
- **仍开放（不阻塞本轮，但不要当成已完成）**：真实 PG/Redis、真实供应商/网关、
  真实 taxonomy 数据、FSRS 真实拟合、多 worker 事件不跨进程，以及 §4 列出的
  P1/P2 残留（`question_types`、`unstable`、`canonical_concept_id`、5 类事件、
  worker 编排、pgvector 消费、ToolExecutor 零工具等）。

## 6. 维护约定

1. **报告只读**：修复改动只落在代码/配置/文档，不回写审计报告正文。
2. **状态必须有证据**：把「已修复」写成结论前，先贴验收命令与真实输出，
   并在证据处注明修复落点。
3. **状态表集中维护**：各修复工程师只提交「改了哪些文件 + 验收输出」，
   由汇总人统一更新本表，避免多人并发写入产生不一致。
4. **修复范围与审计报告一一对应**：同一问题被多份报告提及时，以最早报告为主
   条目，其余报告在状态列引用同一编号，不重复立项。