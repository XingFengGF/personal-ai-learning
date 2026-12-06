# 个人 AI 学习与成长系统 · 最终状态总账

> **文档性质**：单一可读文件，汇总「已完成 / 实现方式 / 部分完成 / 未完成与困难 / 验证与效率 / 部署运维 / 下一步」。
> **数据时点**：2026-12-05（Asia/Shanghai）。代码基线：`1212 collected / 1207 passed / 7 skipped`、`162 paths / 192 ops`、15 后端模块、61 表、Alembic head `005_wave2_modules`、边界 **238 文件 0 违规**。
> **来源**：合并自 `docs/CONFORMANCE.md`、`docs/conformance/`（7 份只读核查）、`docs/GAP_ANALYSIS.md`、`docs/VERIFICATION.md`、`docs/DEPLOY_PI.md`，以及 2026-12-05 的效率审计与修复记录。
> **数字纪律**：条数与人日一律引用总账，本文只做归并与减法，不重估总量。标注 † 的效率数字来自审计代理实测（脚本在系统临时目录，未入库），对外引用前建议复测。

---

## 0. 一页纸

| 维度 | 现状 |
|---|---|
| 项目 | 模块化单体（FastAPI + SQLAlchemy async + React SPA），面向个人学习者，支持多账号/多空间/多学段 |
| 线上 | `http://192.168.4.1:8084`（nginx 静态）→ `127.0.0.1:8000`（uvicorn）+ `personal-ai-worker` |
| 规模 | **15 个后端模块** / **13 个前端页面域**（+`auth` 公共域）/ **61 张表** / **162 路径 192 操作** / **1178 条测试** |
| 迁移 | head = `005_wave2_modules`（001→005 五条 revision） |
| 安全加固 | 登录失败限流（邮箱 5/15min 锁定、IP 20/15min）+ 注册闸门 + prod 禁 CORS 通配；PII 统一 9 类规则、二进制默认拒绝外发；线上 `app.db` 600、unit `UMask=0077`、后端只监听 `127.0.0.1:8000` |
| 数据库 | 线上 **SQLite**（`backend/app.db`）；PG 的 compose 与 CI 负例已就绪但未切换 |
| AI | **真实链路已跑通**：L0 两次后升级 L1 触发真实 LLM 调用（`reply_source=llm`），`llm_call_logs` 记录 466/141 tokens、`cost_credits=0.000748`，月度聚合同步；网关 `/v1/models` 200。单价为占位值待供应商账单替换；熔断仅单测覆盖 |
| 测试 | **1212 collected → 1207 passed / 7 skipped**（7 条为 PG-only 负例） |
| 合规（严格口径） | **212 ✅ / 223 🟡 / 64 ❌ = 41.6%**；含部分实现 **85.3%** |
| 缺口 | 功能口径 **298 条**，主口径 **310 条**（345 条旧账 − 35 条本轮净关闭） |
| 两波已关 | ≈105–135 条 / ≈115–155 人日（Wave1 + Wave2） |
| 剩余人日 | ≈475–515 人日（630 − 115~155，减法非重估） |
| 一句话结论 | **框架与主链路已真实跑通并上线；项目书没有全部实现，剩余约 300 条主要是 V2/V3 与外部条件（真实供应商、生产 PG、真实数据）。** |

### 0.1 体验与开源能力审计（2026-12-05 夜，三份只读报告）

| 审计 | 结论 | 报告 |
|---|---|---|
| 新用户旅程 / UI bug | **P0×2、P1×5、P2×10**：注册后无激活入口、无 space 时无「建空间」入口（空库死锁）；练习页选择题只渲染字母、拍照只建文档不解析、登出不吊销 refresh、邀请无落地页、429 不读 `Retry-After` | [docs/audits/ux-bugs.md](audits/ux-bugs.md) |
| 学段选择 | **新用户不能选学段**：注册无学段、建空间入口被 admin 闸门挡住、改学段前端零入口；学段有**两个真相源**；换学段后旧 section 残留（半新半旧配置） | [docs/audits/stage-selection.md](audits/stage-selection.md) |
| 开源能力使用度 | **满血 2 / 半血 8 / 空转 8**：真正在生产跑的只有网关 `chat` 与模型发现；taxonomy 图谱是 10 条手写 seed（`source_ref` 却写上游版本）、PyEdmine `convert()` 零调用、pgvector 无写入者、Redis 未连 | [docs/audits/oss-utilization.md](audits/oss-utilization.md) |

**修复进展（当轮已修）**：空库死锁/学段自选（前端建空间表单 + 学段下拉）、激活页、选择题选项文本、拍照后入队解析、登出吊销 refresh、429 提示、学段白名单校验、换学段清旧 section、`/platform/config/stage_tag` 500、`httpx` 生产依赖。**未修**：邀请落地页、导航角色过滤、nav 顺序撞号、`ingestion/documents` 无 `total`、taxonomy 真实数据、pgvector 写入者。

---

## 1. 已完成（含实现方式）

> 只记录「仓库里确有代码 / 接口 / 测试或构建证据」的能力。文档声称但无证据的降级为 🟡 并标「待核实」。
> 标记：✅ 已完成（代码 + 接口/测试可指认）｜🟡 部分完成（有实现，差一环）。
>
> **AI 状态口径（避免自相矛盾）**：适配器、配置读写、模型发现、计费/熔断/预算的**代码路径**均已实现并有单测；但**从未对真实网关跑过一次 chat→记账→熔断**，因此「AI 已接通」应读作「接口与链路已就绪、真实调用待验证」。以 §1.4 #1 为准。

### 1.1 内核层（共享内核，单一实现）

| # | 能力 | 状态 | 实现方式 | 证据 |
|---:|---|---|---|---|
| 1 | 模块注册器 | ✅ | `pkgutil` 扫描 `app/modules/*`，`heapq` 拓扑排序解析依赖，校验 name=目录名/无环/无重名，每模块挂 `/api/v1/<name>`，关闭逆序 | `kernel/registry.py:55`、`tests/kernel/test_registry.py`（11 例） |
| 2 | 跨模块契约 | ✅ | 10 个 ABC（TokenDecoder / ToolExecutor / DocumentParser / CognitiveStateEstimator / EvidenceEventStore / LLMClient / RetrievalService / SchedulerKernel / ReviewScheduler / QuestionSelector），模块间只允许 import 对方 `contracts.py` | `kernel/contracts/__init__.py`、`tests/kernel/test_contracts.py` |
| 3 | 配置外置与热更 | ✅（写路径 🟡） | `defaults.json`（491 行）唯一默认源，`ConfigRegistry` 做「默认 + space 段级覆盖」深合并，版本 TTL 1s；`platform` 落 `config_versions` 并支持回滚；无 `if stage == ...` 硬分支 | `kernel/config/registry.py:30,46`、`platform/config_schema.py`、`tests/kernel/test_config.py`（16 例） |
| 4 | 数据库层 | ✅ | SQLAlchemy 2 async；`Base` 带命名约定 + 三个 mixin（时间戳/版本/`SpaceScopedMixin` 强制 space_id）；`Database.session()` 短事务 commit/rollback；SQLite 用 StaticPool/NullPool，PG 用 `pool_pre_ping` | `kernel/db/base.py:22`、`kernel/db/database.py:24`、`tests/kernel/test_db.py` |
| 5 | HTTP 层 | ✅ | Bearer 解 `{user_id, space_id, role}` 注入上下文；透传/生成 `X-Request-Id` 与 `traceparent`；`/api/v1/**` 强制 space（豁免 health/_meta/auth/identity）；`env=prod` 无条件拒开发头（401 `dev_auth_forbidden`）；错误统一信封 | `kernel/http/middleware.py:26,93,136`、`kernel/http/errors.py:32`、`tests/kernel/test_http.py`（16 例） |
| 6 | 架构边界门禁 | ✅ | AST 扫描 12 条规则 + `migration-write-scope`（迁移裸 UPDATE/DELETE 必须带 space_id 或 `# data_scope: global`）；0 违规才允许启动 | `scripts/check_boundaries.py:851`、`tests/kernel/test_boundaries.py`（21 例）、实测 234 文件 0 违规 |
| 7 | 事件总线 | ✅ 进程内 / 🟡 跨进程 | `EventBus` 异步 pub/sub，订阅返回退订函数，handler 异常隔离；6 个事件常量 | `kernel/events.py:21-81`、`tests/modules/test_event_wiring.py`（16 例） |
| 8 | Redis / KV 降级 | ✅ 代码 / 🟡 未连真实 Redis | `build_kv()` 惰性 import，URL 空直接 `InMemoryKV`（零网络）；kill-switch 三写读序，返回真实 `kv_backend` | `adapters/redis_store.py`、`platform/tool_executor.py`、`tests/modules/test_redis_vector.py`（28 例） |
| 9 | 指标 | ✅ / 🟡 无 Prometheus 服务端 | 自写 Prometheus 文本导出（无三方依赖），路由级计时；覆盖 HTTP、DB ping、worker 心跳、LLM 调用/成本/未计价、审批积压、备份新鲜度 | `platform/metrics.py`、`GET /api/v1/platform/metrics`、23 个指标名 |
| 10 | 备份 / 恢复 | ✅ / 🟡 线上已核对 | `scripts/backup.py run\|list\|verify\|restore`；SQLite `VACUUM INTO` + `integrity_check`，PG `pg_dump`；保留 14 份；`.last_backup.json` 喂 metrics；恢复默认 dry-run | `scripts/backup.py`、`deploy/systemd/personal-ai-backup.{service,timer}`、`docs/runbooks/backup-restore.md` |

### 1.2 后端 15 个业务模块

> 证据根 `backend/app/modules/<name>/`；测试根 `backend/tests/modules/`。

#### 1.2.1 `identity` — 账号 / 空间 / 成员 ✅
- **职责**：维护用户、空间、成员关系，签发只含 `{user_id, space_id, role}` 的轻量 JWT。
- **实现**：16 路由（register/login/refresh/me/switch-space、space CRUD + 成员列表/邀请/接受/移除、平台 admin 启停）；bcrypt；access 15min / refresh 7d 且每次轮换、旧 jti 立即吊销；refresh token 刻意不带 space_id；`startup()` 把 space settings 逐 section 写进 ConfigRegistry。
- **证据**：`identity/api.py`、`identity/service.py`（831 行）、`tests/modules/test_identity.py`（30 例）、`test_user_guard.py`（36 例）。
- **已知差异**：退出成员只改 status 不删个人数据；`ensure_member` 覆盖 7/12 模块。

#### 1.2.2 `questions` — 题库 / 错题本 / 变式 / 质量 ✅
- **职责**：题目内容与审核链路的唯一 owner；不做检索、判分、学习记录。
- **实现**：7 张表（questions / question_versions / question_profiles_uqfp / user_question_set_items / question_contributions / question_review_events / question_variants）；23 路由含 CRUD、导入、贡献审核、版本/审核事件只读、UQFP 档案、变式、相似题、复测取题、`/wrongbook/stats`。
- **关键算法**：`quality.py::derive_quality_grade` 纯函数派生 A/B/C（用户确认只到 C；规则/权威引用最高 B；管理员独立证据才 A）；`validators.py`（760 行）注册式题型验证器 6 类（`math_expression` 用 `ast` 安全求值 + `Fraction` 精确比较、choice_single/multiple、text_exact/normalized、rubric_manual 一律人工）；`variants.py` 相似题排序键固定 `(-共享知识点数, |难度差|, 质量等级, question_id)` + 24h 冷却。
- **事件链**：订阅 `attempt.recorded` → 答错自动收录错题；E4/E5 通过自动销号并发 `wrongbook.sold`；统计接口按窗口算收录/销号/销号率/日曲线。
- **证据**：`tests/modules/test_questions.py`（34 例）、`test_variant_vector.py`（26 例）、`test_wrongbook_sell.py`（25 例）、`test_validators_graph.py`（18 例）、`test_read_questions.py`（10 例）。
- **已知限制**：`_SCAN_CAP=1000` 仅剩 `list_candidates`/`list_contributions` 使用；列表分页已下推 SQL。

#### 1.2.3 `knowledge` — 知识图谱 / 能力维度 ✅
- **职责**：图谱节点/边/能力维度唯一 owner，跨模块只读契约 `KnowledgeGraphService`；先修是否满足归 SchedulerKernel。
- **实现**：22 路由（节点 CRUD + 先修/子节点、边增删、边权、graph/import、stats、tree、search、link-chunk、能力维度 CRUD + 题目关联）；`service.py`（1991 行）回答前应用 `space_graph_overrides`；`seed.py` 提供初中数学 10 节点 / 10 边 / 5 能力种子。
- **证据**：`knowledge/api.py`、`tests/modules/test_knowledge.py`（19 例）、实测 22 路由。
- **注**：`knowledge/README.md` 是 `_template` 残留，不作能力证据。

#### 1.2.4 `attempts` — 作答证据与认知状态 ✅
- **职责**：全系统唯一证据源 `attempt_events` 的唯一写入口，账号级 Beta 后验状态唯一维护方。
- **实现**：8 路由（记录、更正、列表、知识点状态单/列表、能力状态、recompute、六档权重说明）；`service.py`（1296 行）`UNIQUE(space_id,user_id,client_attempt_id)` 幂等 + 进程内 `asyncio.Lock` 按 (user,kp) 串行（PG 下 `pg_advisory_xact_lock`）；`estimator.py`（596 行）先验 `Beta(m·n0,(1−m)·n0)` 且 n0 封顶 10，仅 E1/E4/E5 进后验，增量 `A←A·λ+w·y`、读时 `λ(Δ)=2^(−Δ/H)`（H 45 天），区间 [5%,95%] 分位、`uncertainty=半宽`；`mastery_level` 只由 `map_mastery_level` 产出。
- **证据**：`tests/modules/test_attempts.py`（68 例）、`test_attempts_http.py`（29 例）、`test_event_wiring.py`（16 例）。

#### 1.2.5 `diagnosis` — 先验链 + 诊断会话 🟡
- **实现**：7 路由（prior-signals、sessions、next-question、answer、stop、verdict）；会话内每题只经 kernel `EvidenceEventStore.record` 写 E1/L0，本模块不碰 attempts 表；结论落 `diagnosis_verdicts` 且 `provisional=True`；`prior.py` 四档降级 + 置信度。
- **证据**：`tests/modules/test_diagnosis.py`（30 例）。
- **🟡 差一环**：`stop_rules.py` 是另一套 5 条规则（探针 2 连对/2 连错/一正一负均不停诊），"节点"是逐题行而非知识节点；`prior_confidence` 只写不读。

#### 1.2.6 `planning` — 目标 / 计划 / 任务 / 容量 / 调度 / AQSE ✅
- **职责**：唯一生产复习调度器 + 目标计划任务闭环 + AQSE 两阶段选题；V1 不实现 FSRS（`scheduler_poc.enabled` 时 fail-closed）。
- **实现**：5 张表（goals / plans / tasks / capacity_ledger / exam_dates）+ `accountability_events`；29 路由含 CRUD、complete/postpone/renegotiate、load/status、accountability、capacity/today|allocate、exams、schedule/review|from-state、due、selection/next、aqse/config、scheduler/config。
- **关键算法**：`intervals.py` 固定间隔 `eff(s)=max(1,round(intervals[s]×scale))`；`capacity.py` `raw_capacity=floor(daily_minutes×60/weighted_avg_sec×completion_factor)` + 类别软上限 + `(user_id,day)` upsert 幂等回放；`auto_schedule.py` 订阅 attempt.recorded → 状态机 → 计算 due → 发 review.scheduled → 24h 内建幂等任务；`selector.py` 硬约束 → `ranking.py` AQSE 8 维（默认等价 4 维）+ 冷却 + profile；`tasks.py` 复测任务带 `question_id/variant_type/retest_degraded`；负荷保护连续 3 天低完成降 10%。
- **证据**：`tests/modules/test_planning.py`（83 例）、`test_aqse.py`（23 例）、`test_load.py`（18 例）。
- **已知偏差**：容量账本多一个 spec 外 review 池，E3 可被饿死。

#### 1.2.7 `tutor` — AI 导师（L0–L4）+ LLM 客户端 ✅ / 🟡 未接真实网关
- **职责**：唯一允许出现供应商协议细节的模块（压在 `adapters/llm_gateway.py`），业务只依赖内核 `LLMClient`。
- **实现**：6 张表（llm_call_logs / space_llm_config / space_cost_monthly / tutor_sessions / tutor_turns / tutor_progress_events）；15 路由。
- **关键链路**：`llm_client.py`（1371 行）固定顺序「PII → 缓存 → 预算 → 熔断 → 适配器 → 同事务记账」；`ladder.py` L0–L4 纯函数（L0 零 LLM、连续 2 次无进展升一级、L2→L3 需同意、L3 起强制 E3）；`progress.py` 三条确定性无进展判据；`circuit.py` 供应商级熔断（内存/Redis 双写）；`billing.py` 单价表 + 预算门禁 + 月度聚合；`prompts.py` 版本化提示词且答案永不进提示词。
- **证据**：`tests/modules/test_tutor.py`（77 例）、`test_ai_config.py`（21 例）、`test_security_egress.py`（40 例）。
- **🟡 差一环**：无真实网关实测（仅 MockTransport）。

#### 1.2.8 `ingestion` — 文档解析 / 混合检索 / 待确认 🟡
- **职责**：`DocumentParser` 与 `RetrievalService` 两个内核契约的唯一实现；不做本地 PDF 解析 / OCR / embedding。
- **实现**：4 张表（source_documents / parse_tasks / knowledge_chunks / pii_scrub_logs）+ retrieval_metrics；12 路由。
- **关键链路**：三层路由 `select_route`（显式 profile → 学段 parse_profile → stage_tag → default → 首个含 primary）；状态机 queued→submitted→polling→succeeded，退避 5/10/20/40/60s，幂等键 `document:<id>:<generation>`；二进制 PDF/PNG/JPEG ≤20MB + MIME 白名单 + 对象存储 + page_type 四分类；PII 硬前置 + 预算；检索三路召回（keyword/vector/metadata）每条 SQL 都过 `_scope_query` 加 space_id，RRF `Σw/(k+rank)` k=60，缓存 key 含 space_id + index_version；解析失败 3 类终态 → `pending_confirmations(kind=parse_failure)`。
- **证据**：`tests/modules/test_ingestion.py`（29 例）、`test_ingestion_binary.py`（15 例）、`test_redis_vector.py`（28 例）、`test_variant_vector.py`（26 例）。
- **🟡 差一环**：真实云解析供应商仍 enabled=false / live=false（四通道占位）。

#### 1.2.9 `assessment` — 测评套卷 / 自动判分 / 报告 ✅
- **实现**：3 张表（assessments / assessment_items / capability_results）；7 路由。
- **关键算法**：选题**只接 A/B 级题**，C 级在候选阶段被 `eligible_candidates` 硬过滤（不是排到最后），候选全 C → 422 `no_eligible_questions`，不足 → 422 `insufficient_questions`，绝不静默降级；判分全规则化（NFKC + 大小写不敏感 + 空白压缩 + 数值等价 `1==1.0`），主观题 `is_correct=None` 计 pending 且不写证据；交卷逐题写 kernel `EvidenceEventStore`（capability→E1、mock_exam→E4），`client_attempt_id=uuid5("assessment:{id}:{question_id}")` 确定性幂等。
- **证据**：`tests/modules/test_assessment.py`（35 例）。

#### 1.2.10 `projects` — 项目实践 / 里程碑 ✅（E6 客观判分不可得）
- **实现**：2 张表（projects / project_milestones）；11 路由。
- **实现方式**：space 隔离 + 非管理员只见自己创建（跨 space 一律 404）；写权限 = 项目 owner 或平台 admin；E6 证据带 `kernel_evidence_store=not_supported:no_question`（V1 无沙箱，客观 0.85 不可得，只能 0.60 主观自评）。
- **证据**：`tests/modules/test_projects.py`（20 例）。

#### 1.2.11 `memory` — 记忆断言 + 证据强校验 ✅
- **实现**：1 张表（user_memory_facts）；4 路由。
- **实现方式**：写入三连校验（任一失败 422 `evidence_required`）：source_event_ids 非空、每个 id 在同库 attempt_events（只读 Core 镜像）可查、事件必须属当前账号；创建/归档幂等。
- **证据**：`tests/modules/test_memory.py`（18 例）。

#### 1.2.12 `experiments` — 干预对照实验（分臂）✅
- **实现**：2 张表（strategy_experiments 扩展 + experiment_assignments）；8 路由。
- **实现方式**：状态机 draft→running→stopped（stopped 终态）；分臂预注册纯函数 `arm=("capped_L1","adaptive_L0L3")[sha256(f"{eid}:{uid}:{block_key}")%2]`，写入后不可改，并发靠唯一键兜底回读赢家。
- **证据**：`tests/modules/test_experiments.py`（9 例）。
- **说明**：本模块不产生 attempt_events，A/B 教学增益（E6）不能由它单独证明。

#### 1.2.13 `platform` — 平台治理 ✅
- **职责**：配置热更唯一入口 + 待确认队列 + 写操作唯一闸门 + 审计/kill switch + 成长快照 + 指标 + 成本对账。
- **实现**：9 张表；24 路由。
- **关键链路**：`ToolExecutor.invoke` 固定 10 步（kill switch 四级 → 策略 → enabled → 角色 → 外部成本上限 → 当日调用预算 → 当日 token 预算 → 审批解锁 → 幂等键 → 执行 + 确定性审计）；`workflow.py`（833 行）三步预算 + 10 分钟重复 plan 熔断 + resume 断点续跑（409 阶梯）；`auditor.py` 6 类确定性校验；`growth.py` `rebuild()` 落快照、`top_gains` 由快照对比产出。
- **证据**：`tests/modules/test_platform.py`（32 例）、`test_platform_ops.py`（41 例）、`test_workflow.py`（22 例）、`test_growth.py`（21 例）、`test_read_platform.py`（22 例）。

#### 1.2.14 `evaluation` — 离线评估 ✅（真实数据 ⏳）
- **实现**：3 路由 + CLI；两条零依赖基线 `rule_beta`（与 attempts.estimator 逐点对拍）与 `majority`；指标 AUC / log loss / Brier / ECE / MCE / 覆盖率 / 校准单调性 / Cohen's κ，按 PyEdmine 三档冷启动口径报告。
- **实现方式**：独立 MetaData 的 `ATTEMPT_EVENTS_READ` 只读镜像 8 列；用户内 1-based order 一次算定；三档口径 seqEnd5 / queNum5 / double_cold；可选后端只 `find_spec` 探测 + 懒加载，缺依赖或 V1 不训练统一 `skipped`。
- **证据**：`tests/modules/test_evaluation.py`（37 例）。**⏳ 需 ≥500 条真实作答才能出效果结论。**

#### 1.2.15 `example` — 脚手架示例 ✅
- 最小可运行模板（1 表 1 路由），验证注册器自动发现；`_template` 以 `_` 开头不注册。
- **证据**：`tests/kernel/test_scaffold.py`（2 例）。
### 1.3 前端 13 个页面域

> 证据根 `frontend/src/modules/<id>/`；`kernel/modules/registry.ts` 用 `import.meta.glob` 自动发现 + 校验。构建产物 **176 modules，JS 621.50 kB / gzip 184.96 kB，CSS 87.73 kB**。

| # | 模块 | 导航 | 路由 | 调用接口 | 状态 |
|---:|---|---|---|---|---|
| 1 | `dashboard` 今日任务 | 10 | `/` | `/planning/tasks/today`、`/planning/capacity/today`、`/attempts/states/knowledge` | ✅ |
| 2 | `questions` 题库 | 20 | `/`、`wrongbook`、`import`、`:questionId` | `/questions`（CRUD/导入）、`/wrongbook/stats`、`/questions/my/set` | ✅ |
| 3 | `tutor` AI 导师 | 25 | `/`、`:sessionId` | `/tutor/*`、`/questions/{id}` | ✅ |
| 4 | `planning` 目标与计划 | 30 | `/`、`goals`、`plans`、`tasks` | `/planning/goals\|plans\|tasks` | ✅ |
| 5 | `practice` 练习 | 30 | `/` | `/planning/due`、`/selection/next`、`/attempts`、`/ingestion/documents` | ✅ |
| 6 | `diagnosis` 诊断 | 33 | `/`、`:sessionId` | `/diagnosis/sessions*`、`/questions/wrongbook` | ✅ |
| 7 | `assessment` 测评 | 35 | `/`、`:assessmentId`、`/report` | `/assessment/*` | ✅ |
| 8 | `library` 知识库 | 40 | `/`、`search` | `/ingestion/documents`、`parse-tasks`、`retrieval/search` | ✅ |
| 9 | `graph` 知识图谱 | 42 | `/` | `/knowledge/graph/{tree,stats,search}`、边权 | ✅ |
| 10 | `report` 学习报告 | 45 | `/` | `/platform/growth/{overview,report,snapshots}` | ✅ |
| 11 | `projects` 项目实践 | 50 | `/`、`:projectId` | `/projects`、milestones、summary | ✅ |
| 12 | `admin` 管理 | 90 | `/`、`review`、`spaces` | `/identity/*`、`/platform/*`、贡献审核 | ✅ |
| 13 | `settings` 设置 | 90 | `/` | `/tutor/llm/{config,models}` + 空间策略 | ✅ |
| — | `auth` 公共账号域 | 无 | `login`、`register`、`logout` | `/identity/auth/*`、`/spaces*` | ✅（不计入 13） |

- **跨模块前端基础设施**：`kernel/offline/queue.ts`（IndexedDB 弱网队列）、`practice/offline.ts` + `OfflineStatusBar.tsx`、`practice/photo.ts` + `PhotoCapture.tsx`（拍题 ≤20MB）、`practice/judge.ts`、`practice/evidence.ts`（证据类型判定）。
- **🟡 统一差的一环**：无浏览器端 E2E 联调（只过 `pnpm typecheck` + `build`）。

### 1.4 外部 / 离线集成

| # | 集成 | 已实现 | 状态 |
|---:|---|---|---|
| 1 | LLM 网关 | `adapters/llm_gateway.py`（OpenAI 兼容 + `/v1/models` 60s 缓存）；`tutor/llm_client.py` 六段链路；Key 只在 env | ✅ 代码 / 🟡 无真实网关实测 |
| 2 | 云解析适配器 | `ParseProviderRegistry` + `HttpJsonParseProvider` + `TextPassthroughProvider`，四通道全配置驱动 | ✅ 适配器 / 🟡 真实通道 0 家 |
| 3 | Redis | `build_kv` 惰性连接 + health 探测；URL 空 → InMemoryKV | 🟡 已接线未连真实 |
| 4 | pgvector | `003` 建 `halfvec(1024)` + HNSW；`retrieval.py` PG 且已回填时走 `<=>`，否则回落 JSONB + Python 余弦 | 🟡 读路径已消费，写者仍空 |
| 5 | PII / Egress | `RegexPiiScrubber`（手机/身份证/邮箱/中文姓名 → 稳定占位符）+ `ConfigEgressPolicy`；每次外发先 assert 再逐条 scrub | ✅ 已接线（40 例） |
| 6 | taxonomy 导入 | `knowledge/importers/`（JSON/JSONL/CSV/TSV、别名映射、版本化幂等、dry-run、溯源）；CLI 与 HTTP 共用 `write_graph` | ✅ 导入器 / ⏳ 真实上游数据未接 |
| 7 | 离线评估 | 见 1.2.14 | ✅ / ⏳ 真实数据 |
| 8 | FSRS PoC | `backend/offline/fsrs/`：rating 映射、序列构造、纯 Python FSRS-4.5、分箱校准、双基线、torch 隔离扫描、CLI | ✅ 可跑 / 🟡 真实拟合未实测 |
| 9 | 许可证门禁 | `scripts/license_check.py`（deny-by-default，读 inventory.json + allowlist.json），CI 内置 | ✅ 22 依赖通过 / ⏳ 可选 8 个与 LICENSE 原文待归档 |
| 10 | 备份 / 指标 | 见 1.1 #9/#10 | ✅ 离线可验 / 🟡 线上已核对（kept=5） |

### 1.5 部署与运维已完成项

| # | 项 | 实现 | 状态 |
|---:|---|---|---|
| 1 | 树莓派 venv + systemd | `.venv` + `pip install -e .`；uvicorn 监听 127.0.0.1:8000；`ExecStartPre` 先跑 check_boundaries（不通过拒绝上线）；`Restart=always` | ✅ active |
| 2 | worker 常驻 | `--interval 30 --with-services`（必须带，否则 PII/LLM/待确认不装配）；DB 唯一事实源 | ✅ active |
| 3 | SQLite 生产形态 | 线上 `backend/app.db`，迁移由 alembic 推进 | 🟡 可跑 / 未切 PG |
| 4 | 备份 timer | 每日 03:00 + 5min 抖动、`Persistent=true`、保留 14 份、状态文件喂 metrics | ✅ active，已产出 5 份 |
| 5 | 回滚锚点 | `app.db.bak-<STAMP>`、`dist.bak-<STAMP>`、`backend.bak-<STAMP>.tar.gz`、worker unit 备份；迁移层 005→004（有损，优先恢复备份） | ✅ |
| 6 | AI 配置 | `/tutor/llm/{config,models,health}` + 前端 `/settings`；未配网关返回结构化 `available=false` | ✅ 接口 / 🟡 无真实网关 |
| 7 | 反向代理 | 线上 nginx 8084 → 8000，保留 `X-Request-Id` | 🟡 配置文件不在版本库 |
| 8 | CI | 5 个 job（backend + license / frontend / migration-smoke / pg-smoke / compose-lint） | 🟡 YAML 通过但从未在 GitHub 实跑 |

---

## 2. 部分完成 / 半通（🟡）

> 把「已完成里的 🟡」与「未完成里的工程债」交叉去重后的集中清单。这些**有实现**，但差一环，不能算过验收。

| # | 事项 | 已有部分 | 差哪一环 | 证据 |
|---:|---|---|---|---|
| 1 | 云解析真实通道 | 适配器、二进制上传、page_type、待确认全通 | 4 通道 `enabled/live=false`，无供应商账号/条款/定价 | `kernels-tenancy.md:523` |
| 2 | 生产 PG | compose + CI pg-smoke + 负例测试 | 无真实 PG 实例；触发器/复合外键/pgvector 在线上 no-op | `DEPLOY_PI.md:19` |
| 3 | pgvector | 列 + HNSW + 读路径 + 回退 | 全仓无 `embedding_vec` 写入者，回填 SQL 只在迁移注释 | `kernels-tenancy.md:518` |
| 4 | 多 worker 一致性 | 单进程全可用 | EventBus 进程内、`version_source` 恒等无注入、缓存进程内、Redis 空 | `kernels-tenancy.md:522` |
| 5 | PII 跨进程还原 | 4 类规则 + 稳定占位符 + 映射落哈希 | 无 `plaintext_enc`、学号/学校/准考证号不识别、二进制外发 `scrubbed:false` | `kernels-tenancy.md:427-428` |
| 6 | 可观测性 | metrics + 备份 + timer + runbook | 六条告警只有文档阈值，无规则文件/通道/部署；RTO 未演练 | `ops-acceptance.md:436-437` |
| 7 | AI 计划生成 | planning 容量/排程全确定性可用 | 无 LLM 调用点、无 `plan_change` 生产者、无拆解/确认/影响范围三件 | `product.md:392` |
| 8 | 待确认生产者 | `parse_failure` 已通 | `question_fix`/`plan_change` 无创建点；无 `auto_expire_at` 清扫；前端无纠错页 | `product.md:396` |
| 9 | 诊断可信度 | 会话/先验/结论落库 | 停诊规则与项目书不一致；"节点"是逐题行；`prior_confidence` 只写不读 | `CONFORMANCE.md` §3-9 |
| 10 | 复测变式 | 任务带 `question_id`/`retest_degraded`，变式 API 有 | 自动入队只能带原题，变式需调用方再回填 | `CONFORMANCE.md` §3-10 |
| 11 | 能力画像 | assessment 报告页可画能力雷达 | 无独立 `/profile` 页（六维 + 样本量 + 不确定性）；能力估计器缺 | `product-ui.md:180` |
| 12 | 训练模式 | 知识训练后端可选题 | 三种模式入口缺；L-2 能力训练 0 实现 | `product-ui.md:269-270` |
| 13 | 题库筛选 | 后端支持 6 维 | 前端只发 `q` + `scope` | `QuestionListPage.tsx:25-40` |
| 14 | 变式/相似题前端 | 后端 3 组端点 + 19 例 | 前端 0 引用 | `CONFORMANCE.md:77` |
| 15 | E6 客观判分 | projects 里程碑可完成 | `objective` 由调用方自报，0.60/0.85 可自证；无沙箱/规则校验器 | `ops-acceptance.md:493` |
| 16 | 工具目录 | 3 个只读/建任务工具 | 无写操作工具；审批恢复仅同步 | `GAP_ANALYSIS.md:280` |
| 17 | CI | 5 job 定义齐全 | 从未实跑（0 commit）；`pip-audit` 空跑；`npm license-checker` 缺 | `ops-acceptance.md:478` |
| 18 | 浏览器 E2E | typecheck + build 通过 | 无 Playwright/e2e 脚本，页面无浏览器内点击证据 | 本次复核 `package.json` |
| 19 | 效率 N+1 | 已修 6 处（检索召回/题库分页/taxonomy/配置/prereq/attempts 部分） | 剩 7 条：`load_samples` 全历史、`create_review/retest` 无 LIMIT、写回全历史、`/metrics` 39 SQL、`evaluate_load` 逐日、关键词 LIKE 全 space | `CONFORMANCE.md:139-148` |
| 20 | 16.1 溯源列 | 指标定义在 | `source_block_id` 全仓 0 命中 → 三个 100% 指标无法度量 | `ops-acceptance.md:487` |---

## 3. 未完成与完成有困难

> 分四类：⛔ 外部条件、🕓 V2/V3、❌/🟡 工程债务、🟡 体验 UI。**已修复项不在此列**（见 §1）。

### 3.1 计数

| 分类 | 条数 | 人日 | 说明 |
|---|---:|---:|---|
| ⛔ 外部条件 | 6 | ≈12（工程侧） | 不含商务周期 |
| 🕓 V2/V3 | 10 | ≈85 | 沿用 GAP_ANALYSIS P2 总量 |
| 🟡/❌ 工程债务 | 17 | ≈105 | P0 九条 62 + 工程债八条 43 |
| 🟡/❌ 体验 UI | 9 | ≈24 | 界面 7 条 17.5 + 知识库五页合一 6 |
| **合计** | **42** | **≈225** | 与总账 ≈310 条/≈475–515 人日对齐（差额为未拆细验收点） |

### 3.2 Top 10 阻塞项

| # | 阻塞项 | 一句话 | 状态 |
|---:|---|---|---|
| 1 | 云解析零真实通道 | 拍题链路物理上不可用 | ⛔ |
| 2 | CI 从未实跑 | 所有门禁只在本地成立 | ❌ |
| 3 | 生产仍 SQLite | 触发器/复合外键/pgvector 整层 no-op | ⛔ |
| 4 | 多 worker 不一致 | 扩到 3 worker 热更/缓存/resume 全退化 | 🟡 |
| 5 | PII 跨进程不可还原 | 学生数据无法回到正确答案，隐私闸门有洞 | ❌ |
| 6 | 告警未部署 + RTO 未演练 | 出事时无闸门、无恢复证据 | 🟡 |
| 7 | pgvector 无写入者 | 混合检索的向量分量在生产恒假 | ⛔ |
| 8 | AI 计划生成缺 | 第十部分第 5/9 步永久手工 | ❌ |
| 9 | 真实用户数据缺 | 16.1/16.2/16.5 的 9 条无数据全悬空 | ⛔ |
| 10 | 体验最后一公里 | 后端齐备、前端不可达 | 🟡 |

### 3.3 P0 仍卡住的（逐条）

| 项 | 现状 | 卡点 | 需要什么 | 可验收标志 | 人日 |
|---|---|---|---|---|---:|
| 真实云解析 | 4 通道全占位，submit 必 `provider_disabled` | 无账号/Key/条款；`pricing:{}` 对账不了 | 采购开户 + 留存/训练用途书面答复 + 定价表 | 拍照 → 解析入库（非 passthrough）→ 16.1 有样本 | ≈6 + 商务 |
| 生产 PG | 线上 SQLite；compose/CI 已配 | 无 PG 实例；005 对 `strategy_experiments.space_id NOT NULL` 有前置清洗 | 一台可写 PG + 首次迁移演练 | 16.3 五条真 PG 全绿；7 条负例不再 skip | ≈10 |
| AI 计划生成 | planning 无 LLM import；`plan_change` 无创建点 | 整段缺失（拆解/确认/影响范围） | LLM 网关 + 产品定口径 | 建目标 → AI 出计划 → `plan_change` 待确认 → 任务落库 | ≈6 |
| pgvector 写入 | 列/HNSW 在，写者空 | 依赖 PG + embedding 通道 | PG + Key + 离线回填作业 | 写入路径落 `embedding_vec`；`_pgvector_ready=true`；recall@10 对照 | ≈6 |
| PII 跨进程 | 映射只在进程内；二进制不脱敏 | 安全设计题：加密列 + 密钥 + 合规边界 | 安全/合规定边界 + 密钥托管 | worker 能还原；二进制 `scrubbed:true`；学号/学校/准考证号入规则 | ≈7 |
| 多 worker | 单进程全可用 | Redis 实例 + 事件总线改造 + 版本源注入 | 运维起 Redis + 3 worker 回放验收 | 热更 1s 全进程生效；缓存跨进程共享；resume 可重放 | ≈12 |
| 告警/演练 | metrics/备份/runbook 有 | 无接收方、无停机窗口 | 告警通道 + 计划内窗口 | 6 条告警逐条触发有通知；RTO ≤30min 有记录 | ≈5 |
| 待确认生产者 | 只 `parse_failure` | 权责设计 + 前端纠错页 + 到期清扫 | 产品定哪些变更必须确认 | 低置信度/计划变更自动建单；过期自动收敛 | ≈6 |
| 16.1 溯源列 | `source_block_id` 0 命中 | 列 + 写点 + 统计 + 抽检四层都缺 | 纯工程 + 人工抽检 | 任一入库题可回溯文档块；三指标有脚本 | ≈4 |

### 3.4 工程债务（第 10–17 条，≈43 人日）

| # | 事项 | 状态 | 缺口 | 人日 |
|---:|---|---|---|---:|
| 10 | CI 首次实跑 + 3 条门禁 | ❌ | commit + 一次绿 + 补 npm license-checker / pip-audit 真跑 / 成本回归 | 2 |
| 11 | 16.4 性能与成本九条 | ❌ | 解析耗时字段、预算/熔断计数、缓存命中指标、压测 harness | 8 |
| 12 | N+1 待修 7 条 | 🟡 | 批量查询改造 + 回归基准 | 8 |
| 13 | 检索/配置读放大 | 🟡 | 索引/物化 latest 版本 + 请求内缓存 | 3 |
| 14 | 隐私/运维五件套 | ❌ | SSRF 白名单、导出/级联清除、gitleaks、审计分区、parse 并发上限 | 6 |
| 15 | E6 客观判分器 | ❌ | 输出贴写 + 规则校验器 | 5 |
| 16 | 工具目录扩写 | 🟡 | 写操作工具 + 审批恢复联动 | 3 |
| 17 | 浏览器 E2E | ❌ | 8–12 条冒烟路径 | 8 |

### 3.5 体验 / UI（9 条，≈24 人日）

| # | 事项 | 状态 | 现状 | 缺口 | 人日 |
|---:|---|---|---|---|---:|
| 1 | 题库筛选 6 维 UI | 🟡 | 后端支持，前端只发 q+scope | 知识点/题型/难度/质量筛选器 + URL 状态 | 2 |
| 2 | 能力画像页 | ❌ | 无独立页面；无 `profile` 目录 | 六维 + 样本量 + 不确定性 + 能力估计器 | 5 |
| 3 | 三种训练模式入口 | 🟡 | L-1 后端可选题，L-2 0 实现 | 模式选择器 + 认知操作字段 | 3 |
| 4 | 邀请接受入口 | ❌ | 只有 admin 侧发邀请 | `/invite?token=` 落地页 + 接受跳转 | 1 |
| 5 | 题库空态引导 | 🟡 | 空态无 CTA | 去导入按钮 + 一键样例 | 0.5 |
| 6 | 变式/相似题入口 | 🟡 | 后端 3 组端点，前端 0 引用 | 题目详情/练习页入口 | 3 |
| 7 | 知识库五页合一 | 🟡 | 导入/进度/溯源分散 | 合一页面 + 溯源视图 | 6 |
| 8 | UI 打磨 | 🟡 | 判分猜 answer 键名、登出不撤 token、知识点名只取 200 条、4.6 直出百分比 | 契约固化 + 撤销端点 + 全量取名 + band | 3 |

### 3.6 V2 / V3（10 条，≈85 人日）

| # | 事项 | 为何暂缓 | 依赖 | 人日 |
|---:|---|---|---|---:|
| 1 | 干预对照实验分析 | 项目书定在阶段 3；缺样本无意义 | ≥8 用户、预注册、真实分配 | 6 |
| 2 | Bandit / 成熟期切换 / 权重校准 | 需 ≥500 条真实作答或影子运行 | 真实数据 + 影子通道 | 10 |
| 3 | IRT / BKT / EduCDM 训练 | 三方 KT `predict()` 恒 `v1_interface_only`；V2 判据未定 | 训练数据 + 依赖决策 + 门槛报告 | 12 |
| 4 | FSRS 参数落表 + 影子 | `fsrs_params` 表不存在；torch 未装 | 真实复习数据 + 迁移 + 影子对照 | 6 |
| 5 | 月 / 学期报告 | 快照已修，但需 ≥1 月真实数据 | 连续使用 ≥4 周 | 5 |
| 6 | 目标结案 / 多目标协调 | 单目标用户不痛 | 产品定结案条件 | 7 |
| 7 | 知识库结构化抽取 | XL 且依赖解析通道 | 真实云解析 + 抽取规则 | 10 |
| 8 | `projects` 生态 | 表/API 已建，数据未接 | 产品定模板与评价维度 | 6 |
| 9 | `shadow_compare` 影子对比 | 项目书自标 V2；影子 2 周未启动 | 影子通道 + 窗口 + 指标口径 | 8 |
| 10 | 其余 P2 打包（主动介入/综合套卷/难度四维/structural_log+EMA） | 需题库规模与真实数据 | 题库 + 数据 + assessment 成熟 | 15 |

### 3.7 外部依赖（不是代码问题）

| # | 依赖 | 阻塞了什么 | 谁去拿 |
|---:|---|---|---|
| 1 | 云解析供应商账号/Key/条款 | P0-1 全部、13.2 整节、16.1 七条 | 商务/采购 |
| 2 | 留存期与训练用途书面答复 | 17.2#1/#3、`retention_external_days=0` | 商务 + 法务 |
| 3 | 定价表 → 真实账单 | 16.4#6、成本偏差 ≤10% | 商务 |
| 4 | PG 实例（PG16 + pgvector） | P0-2、P0-4、16.3 全部 | 运维/DBA |
| 5 | cn-math-taxonomy 上游数据 + 许可原文 | 8.4 导入、附录 A.4、先修边抽检 | 数据方 + 法务 |
| 6 | 真实用户 ≥500 条 / ≥8 人×4 周 | 16.1/16.2/16.5 的 9 条无数据 | 产品/运营 |

### 3.8 已知小瑕疵（均 ≤1 人日）

| # | 现象 | 根因 | 修法 |
|---:|---|---|---|
| 1 | worker 日志 `round` 恒 1 | `run_loop` 每轮把 summary 整体替换（不含 round 键） | 只累加 `summary["round"] += 1` |
| 2 | 既有 space 名称乱码 | 早期注册写入中文编码错误 | 一条 UPDATE 订正 + 注册强制 UTF-8 |
| 3 | `app.db` 权限 644 | 只约束了 `.env` | `chmod 600` + unit `UMask=0077` + 备份脚本显式 chmod |
| 4 | 7 条 PG 负例恒 skip | 无 `PG_TEST_URL` | 起 compose PG 后带 URL 跑一次 |
| 5 | CI 从未实跑 | 0 commit，全仓 untracked | 首次 commit + 一次绿色 CI |
---

## 4. 验证与效率

### 4.1 验证基线（2026-12-05 实测）

| 项 | 值 | 命令 |
|---|---|---|
| 全量单测 | **1178 collected → 1171 passed / 7 skipped** | `uv run pytest -q` |
| 用例分布 | modules 970 / kernel 88 / offline 73 / adapters 47 | `pytest --collect-only` |
| 架构边界 | **234 文件 / 0 违规** | `scripts.check_boundaries` |
| 模块加载 | **15 个** | `scripts.verify --skip-pytest` |
| 数据表 | **61 张**（60 业务 + alembic_version） | 同上 |
| 迁移 head | **005_wave2_modules**（唯一） | `alembic heads` |
| OpenAPI | **162 路径 / 192 操作** | `create_app().openapi()` |
| 许可证 | **PASS**（22 直接依赖） | `scripts.license_check` |
| 前端 | typecheck 0；**176 modules，JS 621.50 kB / gzip 184.96 kB，CSS 87.73 kB** | `pnpm typecheck && pnpm build` |

### 4.2 合规数据

| 指标 | 数值 |
|---|---:|
| V1 功能 + 指标条目 | **510** |
| ✅ / 🟡 / ❌ | **212 / 223 / 64**（另有 👻2、无数据 9） |
| 实现率（✅/510） | **41.6%** |
| 含部分（✅+🟡）/510 | **85.3%** |
| 功能缺口 | **298** |
| 主口径缺口 | **310**（345 − 35 净关闭） |

**按章矩阵**（详见 `docs/CONFORMANCE.md`）

| 章节 | 条目 | ✅ | 🟡 | ❌ | 实现率 |
|---|---:|---:|---:|---:|---:|
| 2.1 六大系统 | 59 | 21 | 37 | 1 | 35.6% |
| 3.1–3.5 题库/质量/UQFP/图谱/训练 | 23 | 8 | 14 | 1 | 34.8% |
| 9.1 成长分析 | 11 | 3 | 4 | 4 | 27.3% |
| 第十部分 考试测评 | 10 | 1 | 9 | 0 | **10.0%** |
| 第 4 章 认知状态/冷启动 | 32 | 15 | 13 | 4 | 46.9% |
| 第 5 章 AQSE | 13 | 4 | 6 | 3 | 30.8% |
| 第 6 章 复习/目标/计划 | 42 | 20 | 16 | 6 | 47.6% |
| 第 7 章 共享内核 | 86 | 41 | 34 | 10 | 47.7% |
| 第 8 章 多账号/空间/学段 | 52 | 19 | 24 | 8 | 36.5% |
| 第 12 章 技术架构 | 22 | 10 | 8 | 4 | 45.5% |
| 第 13 章 开源复用 | 44 | 24 | 17 | 3 | 54.5% |
| 第 14 章 AI 编排 | 21 | 15 | 6 | 0 | **71.4%** |
| 第 15 章 实施顺序 | 38 | 24 | 11 | 3 | 63.2% |
| 第 16 章 验收指标 | 57 | 7 | 24 | 17 | **12.3%** |
| 第 17 章 风险 | 58 | — | — | — | 缓解 23 / 敞开 30 / 不适用 5 |
| 附录 A–E | 122 | — | — | — | 覆盖 54/122 |

**口径说明**：345 是取证时「不扣减」口径；310 是按当前状态重算的第二轨，差 35 条 = 本轮可验证净关闭。两套数字不可互算。17 章与附录不计入 510，避免与功能缺口双算。

### 4.3 效率实测

| 能力 | 修复前 | 修复后 | 评级 | 说明 |
|---|---|---|---|---|
| LLM `chat` 单次 | 1 HTTP、2 DB 会话、4.78ms | 不变 | A | 固定 2 会话为 P2 |
| `embed(250)` | 3 HTTP `[100,100,50]` | 不变 | A | `MAX_EMBEDDING_BATCH=100` |
| 精确缓存命中 | 0 HTTP、cost=0 | 不变 | A | 仍写 1 条 cached 日志 |
| LLM 配置读取 | 12 次（pii_policy 5） | **1 次**† | A | 调用级 snapshot |
| Redis 空 URL | 0 连接 0 factory | 不变 | A | InMemoryKV |
| Redis invoke | 1 pipeline + 4 GET | 不变 | A | 策略缺失也付 1 RTT（P2） |
| 云解析默认 | 0 provider / 0 HTTP | 不变 | A | 真实通道 0 家 |
| 检索 search（1000 chunks） | 先 LIMIT 50 再算余弦 → **历史召回失效** | 全量打分 + cap 分批 | B→A | P0 已修 |
| taxonomy 导入 100 节点 | 107 SQL（99 条父链 N+1） | **9 SQL**† | C→A | 批量 `WHERE code IN` |
| 选题 `prereq_gap` K=60 | 287–780 SQL | **5 SQL**† | C→A | 请求内批量预取 |
| 作答 2 考点 | 22 SQL（边际 +7/考点） | **18 SQL**（边际 +4）† | C→B | attempts 侧已批量；剩 4 条在 api/planning |
| 题库分页 | `LIMIT 1000` 后内存切片，total 错 | COUNT(*) + OFFSET/LIMIT | C→A | 1200 题测试通过 |
| `/metrics` | 13 SQL/次 | 未修 | B | 12 collector 各开会话 |
| worker 轮询 | 1 SQL/轮 | 不变 | A | 索引 + LIMIT |

> † 标注数字来自审计代理实测（脚本在系统临时目录，未入库），仓库文档无出处，对外引用前建议复测。

### 4.4 安全与门禁

| 门禁 | 内容 | 状态 |
|---|---|---|
| 架构边界 12 条 | vendor-sdk / local-ai-import / cross-module-import / hardcoded-branch / agent-raw-sql / attempt-events-direct-sql / vendor-http-direct / raw-question-sql / embedding-order / cache-key-space / external-tool-cost / agents-write-sql | ✅ 234 文件 0 违规 |
| 迁移写作用域 | 裸 UPDATE/DELETE 必须带 space_id 或 `# data_scope: global` | ✅（文件级启发式） |
| 许可证 | deny-by-default，22 依赖 allowlist | ✅ PASS |
| PII/Egress | 4 通道 allow_list、deny_by_default、scrub_required、audit_every_call | ✅ 40 例 |
| prod 禁 dev 头 | `APP_ENV=prod` 强制 `dev_auth_enabled=False`，误配也 401 | ✅ |
| 平台 admin | 按 identity `platform_role` 判定（不是 JWT role） | ✅ 已修 |
| CI 5 job | backend+license / frontend / migration-smoke / pg-smoke / compose-lint | ⚠️ 仅定义，从未实跑 |

### 4.5 风险与限制（10 条）

1. **SQLite 下加固全部 no-op**：触发器、复合外键、`validate_*.()` 在 SQLite（含线上）不生效，完整性只靠应用层。
2. **pgvector 未消费**：`embedding_vec` 列恒空，PG 上也走 JSONB 回落。
3. **事件总线进程内**：attempt.recorded 2 订阅者、review.scheduled 1、attempt.corrected 0，跨进程不投递。
4. **真实供应商一条没接**：云解析 4 provider 全 disabled，AI 网关只有 MockTransport 用例。
5. **真实数据指标不可验收**：16.2/16.5 依赖真实作答与真实用户，当前一律 ❌/🟡。
6. **CI 从未在 GitHub 实跑**：全仓 untracked，pg-smoke 本机 skip；告警只有 YAML 片段。
7. **浏览器 E2E 未做**：页面只过 typecheck + build，前端埋点指标无数据。
8. **N+1 残留**：`load_samples` 全历史、任务查重无 LIMIT、写回全历史、`/metrics` 6 遍扫描、`evaluate_load` 逐日。
9. **迁移升级/回滚有坑**：005 前置 `space_id` 非空；004/005 downgrade 有损；`alembic check` 不指定 URL 会建空 dev.db。
10. **效率修复后部分数字缺出处**：† 标注项需复测或注明口径。

---

## 5. 部署与运维（线上实测）

### 5.1 目录 / 服务 / 端口

| 项 | 值 |
|---|---|
| 代码根 | `/opt/personal-ai-learning`（backend / frontend / data / backups / .env） |
| API | `personal-ai-backend.service`：uvicorn `127.0.0.1:8000`，`ExecStartPre` 跑 check_boundaries |
| worker | `personal-ai-worker.service`：`--interval 30 --with-services`，`Restart=always` |
| 前端 | nginx `8084` 静态站 → 反代 `127.0.0.1:8000` |
| 备份 | `personal-ai-backup.timer` 每日 03:00 + 5min 抖动，保留 14 份 |
| 数据库 | SQLite `backend/app.db`（迁移已到 005，61 表） |
| 日志 | `journalctl -u personal-ai-backend/-worker -f`；备份失败 `systemctl --failed` 可见 |

### 5.2 线上验收（2026-12-05 实测）

| 项 | 结果 |
|---|---|
| 页面 | `/ /diagnosis /assessment /graph /projects /tutor /planning /library /admin /report /settings` → **11/11 = 200** |
| 模块 | `_meta/modules` → **15 个**，loaded/started 全 true |
| 表 / 迁移 | **61 表**，head `005_wave2_modules` |
| 平台 API | `/platform/metrics` 200（text/plain）；`platform_backup_kept_files=5`、`last_success>0`；`/platform/config/tutor` 200 |
| 业务 API | `/diagnosis/sessions` 201、`/questions/wrongbook/stats` 200、`/platform/growth/overview` 200、`/growth/snapshots/rebuild` 200、`/tutor/llm/models` 200（deepseek-v4.1-flash） |
| 前端产物 | `index-CaI1XORl.js` 621,502 B，md5 与本机一致；含 diagnosis/wrongbook 字符串 |
| worker | `active`，`--with-services`，日志 `errors: []` |
| 备份 | 5 份快照，`.last_backup.json` 存在，integrity ok |
| 服务 | backend / worker / nginx / backup.timer 全 active；`systemctl --failed` 0 项 |

### 5.3 备份与回滚

| 项 | 策略 |
|---|---|
| 快照 | SQLite `VACUUM INTO` + `integrity_check`；PG `pg_dump -Fc` |
| RPO | **≤ 24h**（日备 + 抖动 + Persistent 补跑） |
| RTO | **≤ 30min**（停服 → 校验快照 → 覆盖库 → 启服务；演练步骤在 runbook） |
| 回滚锚点 | `app.db.bak-<STAMP>`、`dist.bak-<STAMP>`、`backend.bak-<STAMP>.tar.gz`、worker unit 备份 |
| 回滚原则 | **优先恢复备份**，不要先跑 downgrade（004/005 有损） |

### 5.4 账号与密钥

| 项 | 说明 |
|---|---|
| 平台管理员 | `admin@local.lan`（`platform_role=admin`）；引导入口 `python -m scripts.create_admin` |
| 密码 | **不入库、不入文档**：部署者保存在密码管理器或部署机 `.env` 的 `APP_ADMIN_PASSWORD`（600） |
| AI Key | `APP_GATEWAY_API_KEY` 只在服务端 env，永不下发前端 |
| 权限 | `/platform/*` 需真实用户身份 + 平台管理员（按 identity 判定）；space 由 token claim 决定；prod 强制关闭 dev 头 |

### 5.5 加固记录（2026-12-05 夜）

| 项 | 结果 |
|---|---|
| 线上 `data/app.db` 权限 | `-rw-------`（600），`.env` 仍 600 |
| backend / worker unit | 均加 `UMask=0077`；backend 改为 `--host 127.0.0.1`（局域网直连 8000 已不可达） |
| 登录限流 | 邮箱 5 次/15min → 锁 15min；IP 20 次/15min；线上实测第 6 次 **429 + `Retry-After: 900`** |
| 注册闸门 | `auth.registration_enabled` / `auth.require_admin_activation` 可配，默认维持「需管理员激活」 |
| CORS | 默认空列表（同源部署不需要）；prod 下配 `*` 启动即失败 |
| PII | 规则统一到 `app/adapters/pii/rules.py`（9 类：身份证/银行卡/准考证/学号/手机/邮箱/学校/班级/姓名）；二进制默认拒绝外发 |
| 真实 AI 闭环 | L1 调用成功、计费落库 0.000748 credits、月度聚合累加；`/platform/config/pricing` 热更（占位单价） |
| 首次提交 | `14980ee`（583 文件，工作区干净）；gitleaks 配置与 CI job 已入库 |
| 备份 | `--encrypt`（age→gpg 回退）+ `--target-dir`；解密后 sha256 与明文一致 |
| 交付脚本 | `deploy/nginx/personal-ai.conf`、`deploy/scripts/{deploy,rollback,smoke}.sh` 入库；Pi 上 smoke **4/4 PASS** |
| 密钥扫描 | `gitleaks` 配置 + CI job；本机等价正则扫描 581 文件 **0 命中** |

| 恢复演练 | 备份 `--no-dry-run` 恢复到 `/tmp`：`integrity=ok`、61 表、**218ms**；未占用生产停机窗口 |
| 备份单元 | 发现一次性真实故障：`app.db` 收紧到 600 后，备份单元（原 `personal-ai` 用户）读不到库 → 改 `User=post`、`backups/` 归 `post:post 700`、unit 加 `UMask=0077`；现 `kept=7`、`integrity=ok` |

> **运维教训**：收紧文件权限会连带打断以其他用户身份运行的定时任务。改权限后必须立刻手动触发一次备份/巡检，不能等到第二天定时器才发现。

> 注意：本轮 `alembic upgrade head` 曾在 `backend/` 下误建 `dev.db`（因为 `.env` 在仓库根、alembic 默认读 CWD），已删除；线上 `data/app.db` 未被触碰，仍为 005 / 61 表。**后续在 Pi 上跑迁移必须显式 `export APP_DATABASE_URL=sqlite+aiosqlite:////opt/personal-ai-learning/data/app.db`。**

---

## 6. 下一步路线

| 路线 | 内容（按序） | 人日 | 出口 |
|---|---|---:|---|
| **A. 先外部条件**（推荐主线） | 供应商开户/条款 → 定价表 → 云通道 live 联调 → 真实账单对账 → 招募 ≥8 人 | ≈16 + 商务周期 | 拍题真入库；16.1 有样本；成本可答 |
| **B. 先工程**（依赖 A 的 PG） | CI 首次 commit+绿 → 切 PG → pgvector 回填 → Redis/多 worker → PII 跨进程 → 告警+恢复演练 → 16.4 埋点/N+1/隐私五件套 | ≈65 | 16.3 真 PG 全绿；RTO 有记录；3 worker 一致 |
| **C. 先体验**（可与 A 并行） | 画像页 → 6 维筛选 → 三种训练模式 → 变式入口 → 空态 CTA → 邀请落地页 → UI 打磨 → E2E | ≈30 | 12 页面域可点通；E2E 8–12 条绿 |

> 三线合计 ≈111 人日；未纳入：AI 计划生成 6 + 待确认生产者 6 + 工具目录 3 + E6 判分 5 + 16.1 溯源 4 = 24，加 V2/V3 ≈85，合计 ≈220（与 §3.1 的 ≈225 对齐）。

**排序理由**：A 不启动，B 的 pgvector 与成本永远无法验收；B 不做，C 的画像/趋势只能是空壳；CI 首次绿应插在 A 与 B 之间（≈1–2 人日），越晚返工越多。

---

## 7. 附录

### 7.1 文档索引

| 文件 | 用途 |
|---|---|
| `docs/CONFORMANCE.md` | 合规与效率总账（按章矩阵、Top 20、N+1） |
| `docs/conformance/product.md` | 产品章节逐条（127 条） |
| `docs/conformance/learning-engine.md` | 学习引擎逐条（92 条） |
| `docs/conformance/kernels-tenancy.md` | 内核/多空间逐条（160 条） |
| `docs/conformance/ops-acceptance.md` | 工程/验收/风险/附录 |
| `docs/conformance/integration-llm-parse.md` | LLM/云解析/Redis 调用效率 |
| `docs/conformance/integration-offline.md` | 评估/FSRS/taxonomy/检索/PII 效率 |
| `docs/conformance/system-efficiency.md` | 系统 N+1 与缓存审计 |
| `docs/GAP_ANALYSIS.md` | 345 条 / ≈630 人日、Wave1/Wave2/Wave3 |
| `docs/VERIFICATION.md` | 测试与验收口径 |
| `docs/DEPLOY_PI.md` | 树莓派部署手册 |
| `docs/runbooks/backup-restore.md` | 备份/恢复/RTO 演练 |
| `docs/runbooks/observability.md` | 指标与告警阈值 |

### 7.2 复现命令

```bash
# 后端
cd backend
uv sync
uv run pytest -q                                   # 1178 collected → 1171 passed / 7 skipped
uv run python -m scripts.verify --skip-pytest      # 4 步 PASS
uv run python -m scripts.check_boundaries          # 0 violations / 234 files
uv run python -m scripts.license_check             # PASS
uv run alembic heads                               # 005_wave2_modules

# 迁移（临时库）
APP_DATABASE_URL="sqlite+aiosqlite:///./_mig.db" uv run alembic upgrade head
APP_DATABASE_URL="sqlite+aiosqlite:///./_mig.db" uv run alembic check
rm -f _mig.db

# 前端
cd frontend
pnpm typecheck
pnpm run build                                     # 176 modules / JS 621.50 kB

# 线上
curl -s http://127.0.0.1:8000/api/v1/health
curl -sI http://192.168.4.1:8084
systemctl is-active personal-ai-backend personal-ai-worker
systemctl list-timers personal-ai-backup.timer --no-pager
```

### 7.3 术语

| 术语 | 含义 |
|---|---|
| E1–E6 | 证据类型：E1 首次独立作答 / E2 提示后 / E3 变式复测 / E4 延迟复测 / E5 变式迁移 / E6 项目成果 |
| AQSE | Adaptive Question Selection Engine，8 维选题排序 |
| UQFP | Universal Question Format Profile，题目格式档案 |
| RRF | Reciprocal Rank Fusion，倒数排名融合（k=60） |
| L0–L4 | 导师提示梯度：L0 零 LLM → L4 完整讲解 |
| 冷启动三档 | seqEnd5 / queNum5 / double_cold（PyEdmine 口径） |

---

## 从零学新主题（curriculum 模块，2026-12-06 上线）

**能力**：用户输入任意主题（「傅里叶变换」「日本战国史」「Kubernetes 网络」），
AI 拆成 8–25 个概念节点 + 前置关系，写入共享知识图谱，再按拓扑序排出从零开始的学习顺序。

**为什么不新建学习引擎**：编排/排序/间隔/诊断规则已经存在（Beta 后验、AQSE 8 维、L0–L4 阶梯、
间隔调度、诊断停止规则）。curriculum 只负责「把一个陌生主题变成图谱里的节点和边」，
之后完全走既有链路。这也是它能一周内落地的原因。

### 线上验收（2026-12-06，真实 LLM）

| 步骤 | 结果 |
|---|---|
| 建主题 | `201`，status=`draft` |
| 生成大纲 | `200`，**17–36s**，22–23 个节点，model=`deepseek-v4.1-flash` |
| 写入图谱 | `200`，22 节点 + 34 边（另一轮 23 节点 + 37 边） |
| 学习顺序 | `200`，拓扑序 L0→L11，深度正确 |
| 删除主题 | `204`，图谱节点同步清理（**0 残留**） |

实测产出质量（傅里叶变换，第二轮）：从「函数与图像」→「三角函数」→「欧拉公式」→「傅里叶级数」
→「变换定义」→「DFT」→「FFT」→「频谱分析实战」，22 步、11 层依赖，顺序合理且无环。

### 7 个接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/curriculum/topics` | 建主题（不调模型） |
| GET | `/curriculum/topics` | 我的主题列表 |
| GET | `/curriculum/topics/{id}` | 主题详情 |
| DELETE | `/curriculum/topics/{id}` | 删除（级联清理图谱） |
| POST | `/curriculum/topics/{id}/generate` | 生成大纲（校验后才存） |
| POST | `/curriculum/topics/{id}/materialize` | 写入知识图谱 |
| GET | `/curriculum/topics/{id}/path` | 从零开始的学习顺序 |

### 大纲校验（模型输出不可用是常态，不是异常）

| 规则 | 违反后果 |
|---|---|
| code 唯一非空 | `invalid_outline`，主题置 `failed` |
| prereqs 不得悬空 | 同上 |
| 不得成环（A→B→A） | 同上 |
| difficulty ∈ 1–5 | 同上 |
| 非 JSON | 重试 1 次后失败，原始输出截断 400 字存档 |

### 图算法（`knowledge/graph_algo.py`，298 行，纯 stdlib）

拓扑排序（Kahn，稳定 tie-break）、环检测（Tarjan SCC 迭代实现）、依赖深度、
学习路径（目标前置闭包 + 拓扑序）。**全部自己实现**——教科书算法自己写不受许可约束，
而两个代码质量最高的外部项目（`concept-dependency`、`dsh-learn-expert`）**都无 LICENSE**。

实测：三元环正确识别、菱形 10 次结果一致、100 层深链不爆栈、2000 节点 0.002s。

### 许可门禁（堵住 P0 漏洞）

审计发现 `license_check` **只扫依赖清单**，粘开源代码进仓库 CI 仍全绿。新增：

| 文件 | 作用 |
|---|---|
| `docs/licenses/vendored.json` | 登记「抄进来的代码」（当前为空） |
| `docs/licenses/denied.json` | 4 个无许可项目 + 7 种禁用许可类型 |
| `backend/scripts/vendored_check.py`（531 行） | 结构校验 + SPDX 头校验 + **反向扫描** |

反向扫描 398 个源文件：有人粘贴带 SPDX 头的上游文件、或代码里出现禁用项目名，CI 直接红。

> **AGPL 提醒**：AGPL §13「网络交互即分发」——内部团队用**不**豁免。
> 现有 15 个审计项目里没有 AGPL，但新增依赖时必须查。
