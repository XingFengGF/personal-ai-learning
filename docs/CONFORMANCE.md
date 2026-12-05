# 合规与效率总账（V1 合并）

> **合并日期**：2026-12-05　｜　**性质**：只做合并，不做新取证——所有判定与实测数字均来自 `docs/conformance/` 下 7 份只读报告；本文件只重算相加与去重。
> **代码基线**（各报告共用）：`1178 collected` / `162 paths / 192 ops` / `15 模块` / `61 表（60 业务 + alembic_version）` / `head 005_wave2_modules` / 边界门禁 `234 文件 0 违规`。
> **口径纪律**：`✅` 已实现且用户可达　`🟡` 有实现但差一环　`❌` 缺失　`👻` 幽灵（只有表/文档）　`无数据` 需真实用户或人工抽检　`缓解` 风险已缓解（17 章）　`覆盖` 附录机制覆盖（含部分）。

## 0. 一页纸（先看这个）

| 指标 | 数值 | 算式 / 口径 |
|---|---:|---|
| V1 条目（四份分章相加） | **690** | 103(product) + 87(engine) + 160(7/8/12 章) + 103(13–15 章) + 57(16 章) + 58(17 章) + 122(附录) |
| 去重后区间 | **690–731** | 731 = `GAP_ANALYSIS.md` 可核对总量（含 V2 33 / V3 1 / 不做 7）；**V1 口径 690** |
| 其中 V1 功能+指标条目 | **510** | 690 − 58(17 章风险) − 122(附录)；与 `GAP_ANALYSIS.md` §一 的 510 一致 |
| ✅ / 🟡 / ❌ | **212 / 223 / 64** | 另有 👻 2、无数据 9；212+223+64+2+9 = 510 ✓ |
| 实现率（✅/510） | **41.6%** | 分章 10.0%–71.4%；分报告 32.0%–61.2%；含 🟡 口径 **85.3%** |
| **V1 功能缺口** | **298 条** | 🟡223 + ❌64 + 👻2 + 无数据9 = 510 − 212 |
| V1 主口径缺口 | **310 条** | 298 + 17 章独立 12 = 345 − 35（§7 逐项对账） |
| 全量含同源缺口 | ≈**448** | 再计附录 68 + 17 章同源 22；沿用 `GAP_ANALYSIS.md` 口径，不重算 |

**三句话**

1. **不是 100%**。14 个功能章节里**没有一个** ✅ 率 ≥80%：最高 14 章 71.4%，最低第十部分 10.0%、16 章 12.3%。14 个功能章中 **7 个 <40%**。
2. **"能跑" ≠ "过验收"**：✅ 仅 41.6%，但含 🟡 达 85.3%——绝大多数是"代码在、接线差一环 / 前端无入口 / 生产形态不生效"。§3 的 Top 20 中，合并时复核 **4 条已被后续修复/模块已建**、**4 条确证仍成立**、1 条部分修复、11 条待复核。
3. **剩余 298 条（功能口径）/ 310 条（主口径）**。与 `GAP_ANALYSIS.md` 345 条的差额 35 条 = 本轮可验证的净关闭量；宣称的"累计 ≈105–135 条"是 P0/P1 条目口径，**不可与验收口径互算**（§7）。

## 1. 四份报告的分章贡献（相加即去重）

| 来源报告 | 覆盖章节 | V1 条目 | ✅ | 🟡 | ❌ | 其它 | 实现率 | 报告自报缺口 |
|---|---|---:|---:|---:|---:|---|---:|---:|
| [product.md](conformance/product.md) | 第 2 / 3 / 9.1 / 10 / 11 章 | 103 | 33 | 64 | 6 | 🅿️10 ⛔6（全表 127） | 32.0% | 70 |
| [learning-engine.md](conformance/learning-engine.md) | 第 4 / 5 / 6 章 | 87 | 39 | 35 | 13 | 🟦4 ⬜1（全表 92） | 44.8% | 48 |
| [kernels-tenancy.md](conformance/kernels-tenancy.md) | 第 7 / 8 / 12 章 | 160 | 70 | 66 | 22 | 👻2 | 43.8% | 90 |
| [ops-acceptance.md](conformance/ops-acceptance.md) 13–15 章 | 13.1–15.5 | 103 | 63 | 34 | 6 | V2 11 / V3 1（全表 115） | 61.2% | 40 |
| 同上 第 16 章 | 16.1–16.5 | 57 | 7 | 24 | 17 | 无数据 9 | 12.3% | 50 |
| 同上 第 17 章 | 17.1–17.5 | 58 | — | — | — | 缓解 23 / 敞开 30 / 不适用 5 | 43.4%（缓解率） | 30（同源 22） |
| 同上 附录 A–E | A/B/C/D/E | 122 | — | — | — | 覆盖 54（含部分） | 44.3% | 68 |
| **合计** | **四份 × 七段** | **690** | **212** | **223** | **64** | 👻2 + 无数据 9 | **41.6%** | **310** |

> 去重说明：第 7/8/12 章的粗粒度前稿（shared-kernels 88 + tenancy-architecture 66 = 154）已被 160 条最细粒度版吸收，**不重复累加**；13–15 章与 `platform-ops` 是同集合重排，只计一次。

## 2. 按章矩阵

| 章节 | 条目 | ✅ | 🟡 | ❌ | 实现率 | 主要缺口（一句话） |
|---|---:|---:|---:|---:|---:|---|
| 2.1 六大系统 | 59 | 21 | 37 | 1 | 35.6% | 导师/题库/规划页面补齐，工作台聚合、测评画像"有页无链" |
| 3.1–3.5 题库/质量/UQFP/图谱/训练模式 | 23 | 8 | 14 | 1 | 34.8% | UQFP 六组只 1 组 ✅，三种训练模式 0 条 ✅ |
| 9.1 成长分析 | 11 | 3 | 4 | 4 | 27.3% | 日/周报告能出数；月/学期迁移、效率、销号率全空 |
| 第十部分 考试测评 | 10 | 1 | 9 | 0 | **10.0%** | 9 步主路径只有"第 8 步更新状态"闭环 |
| 第 4 章 认知状态/冷启动 | 32 | 15 | 13 | 4 | 46.9% | 证据层与估计器扎实；冷启动第 1 层"有壳无核"、4.5/4.6 缺 |
| 第 5 章 AQSE | 13 | 4 | 6 | 3 | 30.8% | 8 维只有 8 个字段；5.3 四维难度/6 步干预全缺 |
| 第 6 章 复习/目标/计划 | 42 | 20 | 16 | 6 | 47.6% | 6.2.1 最完整；6.4/6.5 仍是 CRUD，容量多一个 `review` 池 |
| 第 7 章 共享内核 | 86 | 41 | 34 | 10 | 47.7% | 7.2 缺口率 80%（解析通道全占位）；7.4/7.5/7.8 达标 |
| 第 8 章 多账号/空间/学段 | 52 | 19 | 24 | 8 | 36.5% | 数据模型在、制度层缺（校验/发布角色/过期/继承） |
| 第 12 章 技术架构 | 22 | 10 | 8 | 4 | 45.5% | Redis 必选、留存/导出/未成年人、插件化空 |
| 第 13 章 开源复用 | 44 | 24 | 17 | 3 | 54.5% | 云解析 0 真实通道；KT/FSRS 只到接口与 PoC |
| 第 14 章 AI 编排 | 21 | 15 | 6 | 0 | **71.4%** | `WorkflowRunner`/预算五件套/工具注册已落地 |
| 第 15 章 实施顺序 | 38 | 24 | 11 | 3 | 63.2% | 阶段 3 三项外部交付（KT/通道/真实数据）未交 |
| 第 16 章 验收指标 | 57 | 7 | 24 | 17 | **12.3%** | 缺三个出口：真实通道/账单、统计脚本、埋点 |
| 第 17 章 风险 | 58 | — | — | — | 43.4%（缓解率 23/53） | 缓解 23 / 仍敞开 30 / 不适用 5；重心从架构移到外部依赖与隐私运维 |
| 附录 A–E | 122 | — | — | — | 44.3%（覆盖 54/122） | 缺口 68；机制满分、归档 0 分，B 论文 20 条全空 |
| **合计** | **510** | **212** | **223** | **64** | **41.6%** | — |

## 3. 「宣称已实现但生产不可用」Top 20（去重）

> 判据：`GAP_ANALYSIS.md` / `VERIFICATION.md` 记为 ✅ 或"已落地"，但按项目书验收标准**用户拿不到结果**、**语义冲突**或**当前生产形态下不生效**。同一能力跨报告重复出现只保留一行。
>
> 基线为各报告取证时点（08:19–15:05）。**合并时（15:2x）对 9 条做了静态复核**（见本节末"复核快照"）：其中 3 条已被后续修复、1 条已建模块、1 条部分修复、4 条仍成立。保留在表中作为"曾被夸大"的留痕，并标明现状。**合计：仍成立 4 + 部分已修 1 + 已修/已建 4 + 待复核 11 = 20 条。**

| # | 宣称 | 证据（`文件:行`） | 影响 |
|---:|---|---|---|
| 1 | 拍题/PDF/Word 解析链路可用 | `kernel/config/defaults.json:238-336` 四个 provider 全 `enabled:false/live:false`；`adapters/parse/*` 模块不存在（`adapters/parse/registry.py:26-33`）；`LibraryPage.tsx:214` 只放行文本；二进制外发不脱敏（`ingestion/pipeline.py:742-760`） | C-5/C-6/N-2/F-5、K-38；第十部分第 2 步断链；13.2/16.1 全节悬空 |
| 2 | 测评"仅 A/B 级题"（**已修复（2026-12-05）**，历史基线见复核快照） | 报告基线：`questions/service.py::list_candidates` 只有 `order_by(quality_grade.asc())`；`assessment/service.py:170-196` 只排序优先；测试只断言"优先"（当前已加 `is_eligible_grade` 硬过滤） | D-5/N-7、T-23；C 级题可进正式测评，报告不可用于验收 |
| 3 | diagnosis 已落地（7 路由/30 例）（**已修复（2026-12-05）**：前端已接入构建产物） | 15:05 快照 bundle `/diagnosis`=0、13 模块无 diagnosis；`learning-engine.md` §4.2-6 记 15:16 后新增 `frontend/src/modules/diagnosis/`，**构建与联调未验证** | D-1/D-2/N-3/N-4；初始诊断与薄弱点报告不可达（或未验证） |
| 4 | 成长总览/报告接口已落地（**已修复（2026-12-05）**） | 报告基线：`platform/growth.py:554-566` `rebuild_shell()` 返回 `not_implemented, created:0`、`top_gains: []` 硬编码（当前已由 `rebuild()` 实现） | M-5/M-6/M-8/M-10；9.1 月/学期迁移整段不可能产出 |
| 5 | 错题销号/统计可算（**部分已修**） | `GET /questions/wrongbook/stats` 前端 0 调用；`attempts/evidence.py:101` 只在 `is_retest=True` 要父事件 → 练习页 `is_retest` 恒 false；`wrongbook.sold` 无订阅者（`questions/wrongbook.py:6-15,74`） | C-10/M-7/N-8、LE-6.1-02；销号发生但产品不可见，且非真复测 |
| 6 | AI 制定训练与复习计划 | `planning` 无任何 LLM import（全仓调用点仅 tutor/ingestion）；`create_confirmation` 无 `plan_change` 生产者 | N-5/E-2/E-3/E-7；第十部分第 5/9 步永久手工 |
| 7 | 变式/相似题已落地 | bundle `/similar`=0、`/variants`=0；后端 3 组端点 + 19 例测试（`questions/variants.py`）；K-44 不在 `RetrievalService` 契约 | C-11/B-7/N-6；学生看不到相似题，E3 复测无题 |
| 8 | 能力画像 / AQSE 8 维 | `attempts/api.py:336-347` 自认"V1 仅建表占位，通常为空"；无 `/profile` 页；`planning/ranking.py` 无 uncertainty 分量、4 维默认权重 0 | D-4/D-8/J-3/M-6、LE-5.1-06/5.2-01；六维画像只有 1 维有数 |
| 9 | 冷启动第 1 层诊断闭环 | `diagnosis/stop_rules.py:1-13` 是另一套 5 条规则；探针 2 连对 / 2 连错 / 一正一负均不停诊；"节点"是逐题行 | LE-4.4-04/06/07、16.2；诊断结论不可信 |
| 10 | 变式复测带题 + 降档可审计（**已修复（2026-12-05）**） | 报告基线：`create_retest_task` 不收 `question_id`、`retest_degraded` 无列（`planning/tasks.py:519-564`）；**当前代码已含 `question_id/variant_type/retest_degraded`**，planning 是否回填变式未验证 | LE-4.4-09/10、LE-6.2.1-07；"带题率"需运行验证（疑已修） |
| 11 | 先验降级链四档 | `graph_topology`/`peer_aggregate` 无自动产出方；`llm_draft` 无人工确认闸门；`prior_confidence` 只写不读 | LE-4.4-01/02/03、A-22、8.7；生产常态仍 `uniform` |
| 12 | 容量账本当时间账本 | 多出 spec 外 `review` 池（`daily_review_max`）；探针 `due_recent` 32/8、`e3_retest` 0 | LE-6.2.3-02/05/06、K-60；E3 可被饿死，与"强制复测"冲突 |
| 13 | 负荷保护 | `evaluate_load` 只有"连续 3 天完成率 <0.6 → 降 `daily_minutes`"；spec 的答错率/耗时异常/主动反馈**无输入** | LE-6.6-03；该指标本实现产生不了 |
| 14 | 4.6 展示分级 | Dashboard / Practice / AssessmentReport 三处直出百分比与不确定性 | LE-4.6-01/02；与 840/842 "band + hint_text" 相反 |
| 15 | pgvector 混合检索 + PG 加固 | `alembic/versions/003_pgvector_embedding_vec.py:19-36` 回填只在注释、全仓无写 `embedding_vec`；`_pgvector_ready` 要求"已有向量"（`ingestion/retrieval.py:694-758`）；`alembic/versions/002_postgres_hardening.py:63-71` 全 PG-only，线上仍 SQLite | K-40/K-33/K-56、12.1/2723、16.3#1/#3；向量分量与触发器兜底同时为空 |
| 16 | 常驻 worker 推进解析（**已修复（2026-12-05）**：unit 已带 `--with-services`） | `deploy/systemd/personal-ai-worker.service:14` `ExecStart` 不带 `--with-services`；`ingestion/worker.py:125-141,205-210` interval 路径恒 `build_runtime()`（无 PII/LLM/确认队列） | K-24/K-25；失败不进待确认、embed 必失败 |
| 17 | Redis 多进程能力 / 多 worker 一致性 | 默认 `APP_REDIS_URL=` 空（`kernel/config/settings.py:30`）→ 熔断与 killswitch 回落内存；`kernel/config/registry.py:75-77` version_source 恒等；`kernel/events.py:1-5` EventBus 进程内 | K-07/K-74/O-1/O-2/K-78、17.1#2；扩到 3 worker 时热更/缓存/resume 全退化 |
| 18 | 退出成员立即撤权 | `kernel/http/middleware.py:30,42` 不校验 membership；ingestion/planning/tutor/platform/knowledge 无 `ensure_member` | 8.2/2209-2217；access token 15 min 内仍可访问 |
| 19 | 离线能力生产可消费（KT/FSRS/E6） | 三方 KT `predict()` 恒 `BackendNotReady(v1_interface_only)`（`evaluation/adapters.py:246-255`）；FSRS 只写 json/csv、`fsrs_params` 表不存在（`offline/fsrs/pipeline.py:3,346`）；E6 `objective` 由调用方自报（`projects/service.py:506-562`） | 13.1/13.3/13.5、18/97/39；V2 判据与 FSRS/E6 生产闭环全断 |
| 20 | CI/许可/告警/RTO 门禁生效 | 5 个 job 文本齐全但 `git log` 无 commit（全仓 untracked）、`pg-smoke` 本机 skip；`pip-audit --strict` 忽略退出码（仅告警，等于空跑）且 `requirements-pi.txt` 不存在→空跑；`npm license-checker` 缺；`docs/licenses/` 30 包登记但原文 0 份、`pyedmine`=UNKNOWN；六条告警无规则文件/通道；RTO 未演练 | 17.1#17、17.2、附录 A/E；首次绿色 CI 前所有"门禁达标"只能算 🟡 |

**同源、故未进 Top 20（高危但重复）**：未成年人保护 `guardian_consent_at` 死列（`identity/models.py:145`）、跨学段继承 `canonical_concept_id` 恒 NULL（`attempts/models.py:175`）、S3 仅占位（`ingestion/storage.py:221`）、`spaces.settings` 无强校验（`identity/api.py:171-186`）、ToolExecutor"100% 拦截率"只在 3 个工具、待确认 `auto_expire_at` 缺（T-44）。

**复核快照（合并时静态验证，只标可代码证伪的 9 条）**

| 条目 | 现状 | 证据 |
|---:|---|---|
| #2 测评仅 A/B | **✅ 已修复（2026-12-05）** | `assessment/service.py:187,212` 新增 `is_eligible_grade()`（只认 A/B）并在候选筛选处过滤 |
| #3 诊断入口 | **✅ 已修复（2026-12-05）** | `frontend/src/modules/diagnosis/` 已存在且进入 15:22 构建产物（`frontend/dist/assets/index-*.js` 含 `diagnosis/sessions`），路由经 `kernel/modules/registry.ts` 自动发现 |
| #4 成长快照 | **✅ 已修复（2026-12-05）** | `platform/growth.py:704 rebuild()` 落快照；`top_gains` 改由快照对比产出（`:461-519`），`not_implemented` 已消失 |
| #5 销号率 | **部分已修** | `WrongBookPage.tsx:102` 已调 `/wrongbook/stats`；但 `is_retest` 仍无前端写入点（`evidence.py:101` 约束仍在） |
| #10 复测带题 | **✅ 已修复（2026-12-05）** | `planning/tasks.py:519-564` 已含 `question_id/variant_type/retest_degraded` 逻辑；`planning/module.py:156-176` 已把事件 `question_id` 透传给复测任务，`attempts/service.py:118` 把 `retest_degraded` 翻成 `weight_source=degraded` |
| #11 先验链 | **仍成立** | 只有 `diagnosis/api.py:129 POST /prior-signals` 手工写入；无自动产出方 |
| #12 容量 review 池 | **仍成立** | `planning/capacity.py:343 daily_review_max` 仍在总配额内 |
| #15 pgvector 写入者 | **仍成立** | `ingestion/retrieval.py:821,1076` 注释自认该列 "stays empty"（deliberately V2） |
| #18 撤权覆盖 | **仍成立（改善）** | `ensure_member` 已覆盖 7/12 模块（assessment/attempts/diagnosis/experiments/identity/projects/questions），ingestion/planning/tutor/platform/knowledge 仍无 |

> 未复核的 #1/#6/#7/#8/#9/#13/#14/#16/#17/#19/#20 按源报告结论保留，标记为"待复核"而非"已确认"。**报告口径的 20 条 → 合并时：仍成立 4、部分 1、已修/已建 4、待复核 11。**

> **2026-12-05 状态更新（文档同步，不改口径）**：#2 测评 A/B 硬过滤、#3 诊断前端入口、#4 成长快照（`rebuild()` 落行、`top_gains` 由快照对比产出）、#10 复测带题（`question_id` + `retest_degraded`）、#16 worker `--with-services`，以及 §5 的 #3 检索历史召回、#5 题库分页 `total`，均已**修复**并经代码复核；上表与各条证据保留为修复前基线。测试侧旧空壳断言（`test_growth_snapshot_endpoints_return_shell`）已同步改为真实契约。

## 4. 开源/外部能力调用效率（真调用？A/B/C）

| 能力 | 真调用？ | 评分 | 问题（实测） |
|---|---|---|---|
| LLM `chat` 单次 | ✅ 1 次 `POST /v1/chat/completions` | **A** | 每次固定 2 个 DB 会话（配置查询 + 记账）；4.78 ms |
| `embed(250)` 分批 | ✅ 3 次 HTTP，批次 `[100,100,50]` | **A** | 每批独立记账事务（4 个 DB 会话 / 3 事务） |
| 精确缓存命中 | ✅ 0 HTTP、cost=0 | **A** | 命中仍先查库 + 仍写 1 条 `llm_call_logs`；0.89→0.27 ms |
| 熔断（连续失败） | ✅ 逻辑失败 2 次后 `open`（冷却 1800 s） | **B** | 重试被计为独立失败（`tutor/llm_client.py:904`），阈值 3 实际 2 次逻辑调用即熔断 |
| 超时/重试（chat） | ✅ 2 HTTP、`x-request-id` 相同、日志 1、用量 1 | **A** | 未重复计费 |
| 超时/重试（embed 批量中途失败） | ✅ 累计 6 HTTP、日志 5、用量 4 | **B** | 已完成批次被重复计费（无批次幂等，`tutor/llm_client.py:600-614`） |
| 云解析（默认配置） | ✅ 0 provider 构建 / 0 submit / 0 HTTP（文本走 `text_passthrough`） | **A** | 零请求正确；但**真实通道 0 家** → 能力本身不可用（§3-1） |
| 云解析 `enabled=true/live=false` | ✅ HTTP 0，但 provider 构建 1 + submit 1 后抛 `not_live` | **B** | live 闸门在 submit 内，候选筛选未预检 |
| 云解析轮询/幂等 | ✅ fake live：submit 1 / poll 3；同钟与终态重复驱动 0 | **A** | 首轮退避 10 s 而非 5 s；`pricing={}` |
| `tool_executor.invoke` KV | ✅ 1 pipeline + 4 get + 1 execute | **A** | 策略不存在时也先付 1 个 RTT |
| Redis（空 URL） | ✅ 0 连接、0 factory、返回 `InMemoryKV` | **A** | 无 |
| Redis（故障降级） | ✅ 1 次探测后降级，无额外探测 | **A** | 失败 client 未 `aclose` |
| 评估后端懒加载 | ✅ `find_spec` 6 次、`import_module` 0 次 | 4/5 | 每后端探测/文件读各 ×2；`GET /baselines` 每请求重扫 |
| 三方 KT（pyBKT/csKT/PyEdmine） | ❌ `predict()` 恒 `BackendNotReady(v1_interface_only)` | — | 接口未生效（设计如此）：V1 只探测+转换 |
| FSRS 隔离 / dry-run | ✅ `app/**` 0 import（AST）；dry-run 25.8 ms | 5/5 | 生产不可用（不入 `pyproject/Dockerfile`，`.dockerignore` 排除 `offline/`） |
| taxonomy 导入 | ✅ 生产可用（CLI/后台） | 3/5 → **已修** | 父链 N+1（107 SQL、99 条 by-PK）已改批量；dry-run 仍执行写 SQL 后回滚 |
| 检索 `search` | ✅ 6 SQL / 59.7 ms（1000 chunks） | 3/5 → **B** | 向量路"只取最新 50 条"已修；关键词 `LIKE` 全 space 扫 + 内存排序**待修**；缓存命中仍 4 SQL |
| PII / Egress | ✅ 每次外发先 `assert_allowed` 再逐条 `scrub` | 3.5/5 | 1 次外发 = 4 次 `scrub` + 10 次 `config.get`（`pii_policy` 5 次，N+1） |

## 5. N+1 Top 10（已修 / 待修）

| # | N+1 / 重复查询 | 位置 | 实测 | 状态 |
|---:|---|---|---|---|
| 1 | `load_samples` 对同一用户全历史每考点各扫一遍 | `attempts/service.py:309-347`（调用 `:497`/`:527`） | `POST /attempts` **15 / 45 SQL**（1 / 3 考点） | **待修** |
| 2 | 选题 `prereq_gap` 考点维度 N+1 | `planning/selector.py:366-388,645-648`、`planning/scheduler.py:228-269` | 17 / 51 SQL；K=60 → **287** | **待修**（已加请求内 `prereq_cache`，未批量） |
| 3 | 检索向量路先 `LIMIT 50` 再余弦，历史 chunk 永不召回 | `ingestion/retrieval.py:443-459` | 召回被腰斩（正确性缺陷） | **✅ 已修复（2026-12-05）**（`ingestion/retrieval.py:467-479` 扩候选池，注释记 "was the P0 recall defect"） |
| 4 | taxonomy 父链逐节点 `session.get()` | `knowledge/service.py::_apply_parents` | 100 节点 = 107 SQL（99 by-PK）、+2.5× 耗时 | **✅ 已修**（批量 `WHERE code IN` / `id IN`，500/批） |
| 5 | 题库分页与计数未下推、`total` 是错值 | `questions/service.py:433-451` | 1206 行 → `total=1000`，第 1000 条后不可达 | **✅ 已修复（2026-12-05）**（`func.count()` + 考点 SQL 谓词；`:719-722` 另一列表路径仍 `len(rows)`） |
| 6 | `create_review_task`/`create_retest_task` 无 LIMIT 拉全 open 再 Python 过滤 | `planning/tasks.py:537-596` | 一次作答按考点各调一次（E3 实测 2 查询 + 2 INSERT） | **待修** |
| 7 | 写回每考点重读"该用户全部状态" | `planning/auto_schedule.py:123-126` → `attempts/service.py:1213-1273` | 2 考点 = 2 次全历史排序读 | **待修** |
| 8 | 响应 `knowledge_state_changes` 逐考点回读 | `attempts/api.py:153-190` | 事件 payload 已有快照，仍 -1 SQL/考点 | **待修** |
| 9 | `/metrics` 同窗口 4 条聚合 + 12 个 session | `platform/metrics.py:414-479,316-323` | 13 / 39 SQL，`llm_call_logs` 被扫 6 遍 | **待修** |
| 10 | `evaluate_load` 逐日循环 | `planning/tasks.py:1608-1626` | `GET /planning/load/status` = 9 SQL，7 条同形 | **待修** |

**加时赛（同属 N+1 级，未进 Top 10）**：关键词 `LIKE '%q%'` 全 space 扫描 + 内存排序（`ingestion/retrieval.py:329-353`）**待修**；每次检索 2 条全 space `max(index_version)`（`ingestion/repository.py:143-159`）**待修**；每消息重读 `pii_policy`（`tutor/llm_client.py:736,756`）**待修**；`flush()` 存在性查询 N+1（`platform/pii.py:126-136`）**待修**。

## 6. 结论：达标 / 半通 / 基本没做

| 档 | 判据（✅ 率） | 章节 |
|---|---|---|
| **达标** | ≥80% | **0 个**。最高 14 章 71.4%（15/21），其次 15 章 63.2%、13–15 合计 61.2%、13 章 54.5% |
| **半通** | 40–80% | 14 章 71.4、15 章 63.2、13 章 54.5、7 章 47.7、6 章 47.6、4 章 46.9、12 章 45.5、附录 44.3（覆盖）、17 章 43.4（缓解） |
| **基本没做** | <40% | 2.1 35.6、3.1–3.5 34.8、5 章 30.8、8 章 36.5、9.1 27.3、16 章 12.3、第十部分 10.0 |

- 换"含 🟡"口径，**12/14 个功能章 ≥80%**（2.1 六大系统 98.3%、3.1–3.5 95.7%、4/5/6 章 85.1%、7/8/12 章 85.0%、13–15 章 94.2%；仅 16 章 54.4% 与 9.1 63.6% 不达标）。**缺的不是"从零到一"，而是"最后一公里"**：接线、前端入口、生产形态、真实供应商。
- 最高 ROI 的止血点（≈8–12 人日）：解析通道上真或明确降级文案（#1）、错题销号与复测产品面（#5）、变式/相似题前端入口（#7）、能力画像页（#8）。原列在此处的"测评仅 A/B""诊断页""成长快照"三项在合并时复核已修（§3 复核快照）。

## 7. 口径：与 `GAP_ANALYSIS.md` 345 条如何对应（避免矛盾）

| GAP_ANALYSIS 分项 | 旧值 | 本次重算 | Δ | 说明 |
|---|---:|---:|---:|---|
| product（2/3/9.1/10/11 章） | 86 | **70** | −16 | ✅ 17→33；❌ 47→6 |
| engine（4/5/6 章） | 55 | **48** | −7 | ✅ 32→39；7 条仅 ❌→🟡 |
| 7/8/12 章 | 86 | **90** | **+4** | ✅ 74→70：K-22/K-72/K-76/K-83/T-35/T-40/A-08 复核不成立 |
| 13–15 章 | 54 | **40** | −14 | ✅ 49→63；WorkflowRunner/预算/诊断/记忆落地 |
| 16 章 | 52 | **50** | −2 | ✅ 5→7；🟡24 + ❌17 + 无数据9 |
| 17 章独立项 | 12 | **12** | 0 | 敞开 30，其中 22 与功能缺口同源 |
| **合计** | **345** | **310** | **−35** | 净关闭 35 条 |

- **345 不动**：它是 08:19 分报告取证时的"不扣减"口径，保留以便逐条对照；本文件给的是"按当前分报告状态重算"的第二轨（310），两者差 **35 条 = 可验证净关闭**。
- **"累计 ≈105–135 条已关闭"与 35 条不矛盾但不可互算**：那是 P0/P1 条目口径，且大量是 `❌→🟡`（有实现、差一环）。功能+指标 510 条的三态对账最能说明问题：✅ 177→**212**、🟡 168→**223**、❌ 151→**64**。**❌ 减少 87 条，只有 35 条跨过验收门槛变成 ✅，另 52 条落在 🟡**（🟡 另 +3 来自 👻/⚠️ 归位）——这就是"方向是真的、幅度是夸大的"的量化来源。
- 三份报告独立给出同一结论：`product`"净增仅 16 条"、`learning-engine`"净收益 +7"、`kernels-tenancy`"实现率反而 46.3%→43.8%"。合并后净 **+35 ✅**（product +16、engine +7、13–15 +14、16 章 +2、7/8/12 章 −4）。
- 17 章与附录**不计入 510**，避免与功能缺口双算；全量含同源 ≈448 沿用 `GAP_ANALYSIS.md`，不重算。
- 反向修正 2 处（文档低报，以本文件为准）：LLM 缓存 key 的 space 隔离**已实现且有单测**（`tutor/llm_client.py:9-10,330-336`）；13–15 章实现率不是 45% 而是 61.2%。

## 8. 自检与来源

- **表格自检**：§1 合计 212+223+64 = 499，+👻2 +无数据9 = **510** ✓；§2 十四行逐列相加同为 212/223/64、条目 510 ✓；§7 345 − 35 = 310 = 298（510−212）+ 17 章独立 12 ✓。
- **链接自检**：本文件位于 `docs/`，下表相对链接均指向同目录既有文件；`README.md` 末尾已加一行指向本文件。
- **路径约定**：证据路径以 `backend/app/` 为根、模块路径省略 `modules/`：`platform/growth.py` = `backend/app/modules/platform/growth.py`，`attempts/service.py` = `backend/app/modules/attempts/service.py`；`kernel/`、`adapters/` 直接在 `backend/app/` 下；`tests/...` 相对 `backend/`；`alembic/`、`deploy/`、`frontend/` 相对仓库根；`offline/` 实为 `backend/offline/`。
- **未复跑**：本文件是合并而非新取证，未执行测试/服务；所有实测数字（SQL 次数、HTTP 次数、耗时、探针输出）均引自下列源报告。

| 源报告 | 覆盖 | 关键贡献 |
|---|---|---|
| [product.md](conformance/product.md) | 2/3/9.1/10/11 章 | 6 条 P0、7 条 P1、10 条有证据闭环 |
| [learning-engine.md](conformance/learning-engine.md) | 4/5/6 章 | 停诊/复测/先验/展示四类"外壳"证据 |
| [kernels-tenancy.md](conformance/kernels-tenancy.md) | 7/8/12 章 | 14 条"声称有但生产不生效" |
| [ops-acceptance.md](conformance/ops-acceptance.md) | 13–17 章 + 附录 | 10 条"宣称无证据"、12 条"只有离线/测试" |
| [integration-llm-parse.md](conformance/integration-llm-parse.md) | LLM / 云解析 / Redis | 逐调用计数：HTTP、DB 会话、批次 |
| [integration-offline.md](conformance/integration-offline.md) | 评估 / FSRS / taxonomy / 检索 / PII | 离线 vs 生产调用矩阵 |
| [system-efficiency.md](conformance/system-efficiency.md) | 业务链路 SQL 形状 | N+1 Top 10 与执行计划证据 |

相关总账：[GAP_ANALYSIS.md](GAP_ANALYSIS.md)（345 条 / ≈630 人日口径）　｜　[VERIFICATION.md](VERIFICATION.md)（验收细节）　｜　[../README.md](../README.md)（当前状态诚实版）