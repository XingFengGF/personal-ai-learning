# 第 16/17 章与附录 A–E 差距分析（验收 · 风险 · 附录 · 运维）

- 日期：2026-12-05
- 对照基线：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`
  - 16 章：3308–3429　17 章：3430–3532　附录 A–E：3533–3767
- 当前部署形态（本报告采用的判定前提）：**树莓派 + venv + systemd + SQLite + 单 worker**
  （由 lead 提供；仓库内未见 systemd unit / 备份脚本 / 监控配置，属仓库外，凡涉及项标「待确认」）
- 只读声明：本轮**未改任何代码 / 配置 / 测试**，唯一写入文件为本报告。执行过的命令均为只读或可复跑的验收命令
  （`scripts.check_boundaries`、`pytest --collect-only`、模型元数据 dump、`grep`/`read`），未联网、未启动服务、未装包。
- 判定口径（全篇统一）：

| 标记 | 含义 |
|---|---|
| ✅ | 已实现且可复跑通过：有脚本/单测/索引等硬证据，当前状态可复核 |
| 🟡 | 机制就位但只到单测/结构层：端到端未验证，或缺真实外部依赖（PG/Redis/供应商/前端） |
| ❌ | 代码、脚本、表、埋点或门禁**不存在**（含「可自动化但现在没有脚本」） |
| 无数据 | 指标定义本身依赖真实用户/人工抽检，当前无任何样本，且仓库内没有采集脚本 |
| 待确认 | 仓库内证据不足，需部署侧或负责人确认（不猜） |

> 本报告与 [`docs/VERIFICATION.md`](../VERIFICATION.md) 的关系：VERIFICATION 是交付方自述清单，
> 本报告按**当前仓库重新取证**，并补上 17 章、附录 A–E 与运维/CI 三块。两者冲突处在本报告
> 直接以代码/元数据为准并注明（见 §1.5「口径修正」）。

---

## 1. 汇总统计

### 1.1 16 章指标总条数

口径：**表格行 48 条 + 正文条款 9 条 = 57 条**（16.4 中被删除的「本地模型调用占比」不计入；
16.1 的分桶延迟按 <10/10–50/>50 页三档各计 1 条；16.2 的模型切换门槛计 1 条，其内含 5 个子条件）。

| 小节 | 条数 | 构成 |
|---|---|---|
| 16.1 导入与溯源 | 14 | 表格 11（3314–3324）+ 分桶延迟 3（3330–3332） |
| 16.2 认知状态与冷启动 | 15 | 表格 6（3349–3354）+ 折行 2（3356、3358）+ 切换门槛 1（3363–3367）+ 通用指标 6（3371–3372） |
| 16.3 隔离与权限 | 13 | 表格 12（3378–3389）+ 每周巡检 1（3391–3396） |
| 16.4 系统性能与成本 | 9 | 表格 8（3402–3409）+ 成本回归 1（3412–3415） |
| 16.5 学习体验 | 6 | 表格 6（3421–3426） |
| **合计** | **57** | |

### 1.2 当前状态分布（57 条）

| 状态 | 条数 | 占比 | 主要落点 |
|---|---|---|---|
| ✅ | 5 | 8.8% | 重复提交率、JWT 拒绝率、space_id 篡改、Agent 目录写语句零命中（空跑）、kill switch 时延 |
| 🟡 | 17 | 29.8% | 16.2 评估算法（9 条）、16.3 数据库加固（PG 未实测，6 条）、任务状态机、自愈重提 |
| ❌ | 26 | 45.6% | 16.4 全部 9 条、16.1 七条、16.2 六条、16.3 三条、16.5 一条 |
| 无数据 | 9 | 15.8% | 16.1 人工抽检/可用率 4 条（bbox 1 + 三档可用率 3）+ 16.5 全部用户侧指标 5 条 |
| **合计** | **57** | 100% | |

按小节：

| 小节 | ✅ | 🟡 | ❌ | 无数据 |
|---|---|---|---|---|
| 16.1 | 1 | 2 | 7 | 4 |
| 16.2 | 0 | 9 | 6 | 0 |
| 16.3 | 4 | 6 | 3 | 0 |
| 16.4 | 0 | 0 | 9 | 0 |
| 16.5 | 0 | 0 | 1 | 5 |

一句话结论：**16.3 是唯一有真实自动化的一节；16.4 全空；16.1/16.2 的「效果类」指标被
「通道未开 / 无数据 / 无统计脚本」三重卡住；16.5 只有等真实用户。**

### 1.3 17 章风险仍敞开条数

风险行合计 **58 条**：17.1 18（3436–3453）、17.2 11（3463–3473）、17.3 12（3491–3502）、
17.4 10（3508–3517）、17.5 7（3523–3529）。

| 判定 | 条数 | 说明 |
|---|---|---|
| 已缓解 | 16 | 缓解措施在仓库内可指认且成立（部分附「待确认」） |
| **仍敞开** | **34** | 至少一项项目书缓解措施缺失，或只在 PG/真实服务上才成立 |
| 不适用 | 8 | V1 未引入（LangGraph/Graphiti/IRT/BN/Bandit/PyMuPDF/PyEdmine/pyBKT） |

另有 17.2「自动化门禁」4 条（3478–3481：`pip-audit`、`pip-licenses`、
`npm license-checker`、`grep provider_sdk`）**全部未落地**——它们不是风险行，单列在 §4.2 与 §6「依赖更新」。

按小节：17.1 已缓解 7 / 仍敞开 9 / 不适用 2；17.2 已缓解 1 / 仍敞开 7 / 不适用 3；
17.3 已缓解 3 / 仍敞开 6 / 不适用 3；17.4 已缓解 4 / 仍敞开 6 / 不适用 0；
17.5 已缓解 1 / 仍敞开 6 / 不适用 0。

### 1.4 附录缺口数

| 附录 | 条目数 | 缺口数 | 结论一句话 |
|---|---|---|---|
| A 依赖与许可证 | 26（A.1 14 / A.2 6 / A.3 4 / A.4 2） | **14** | `docs/licenses/` 与仓库根 `LICENSE` **均不存在**，0 项归档；9 项库许可证待归档 + 4 项外部服务条款 + 1 项数据资产许可 |
| B 论文与引用 | 20 | **20** | 无任何引用归档/核实记录；书中 2 项仍带 ⚠️（CoLearn 未评审、cn-math-taxonomy 数据许可待核） |
| C 字段速查 | 38 | **20**（完全一致 18 / 部分漂移 10 / 缺失或不符 10） | 命名与主键漂移最大的是 `pending_confirmations`、`questions`、`llm_call_logs`、`capacity_ledger`；4 张表完全不存在 |
| D 调用禁区 | 31 | **21**（覆盖 10 / 部分 15 / 未覆盖 6） | `check_boundaries` 只有 6 条规则，且 `app/agents/` 不存在 → 1 条规则空跑 |
| E 兜底选型 | 7 | **6**（✅1 / 🟡3 / ❌3） | 只有 kill switch 直读落地；WAL-G 备份、tiktoken 截断、网关账单对账全缺 |
| **合计** | **122** | **81** | |

### 1.5 本轮取证对 VERIFICATION.md 的三处口径修正（重要）

| # | VERIFICATION.md 的说法 | 当前仓库实际 | 影响 |
|---|---|---|---|
| 1 | 16.1 溯源「`page_bboxes` + `source_block_id` … 只是列已建」 | `source_block_id` **全仓 0 命中**；`knowledge_chunks` 只有 `source_page` / `source_bbox`；`page_bboxes` 只在 `parse_tasks.payload` JSON 里，不落列 | 16.1 #1 不是「有列没数据」，是**指标定义缺一列** |
| 2 | 「001 迁移已加 `data_scope` 标注」 | `grep -rn "data_scope" backend/` 仅命中 001 迁移**文档字符串里的一张清单**（`alembic/versions/6551151e80a5_initial_schema.py:21-40`），无语句级 `-- data_scope:` 标注 | 迁移门禁不是「差一个扫描器」，而是**标注格式也需先落地**（§3 #1） |
| 3 | 「app/agents/ 不存在 → 规则空跑」 | 属实；且 `register_tool()` 全仓无调用方（0 个工具） | 16.3「ToolExecutor 越权拦截率」与 D 第 7 条都只是**空转通过** |

复跑证据（本轮实测，2026-12-05）：

```
$ backend/.venv/Scripts/python.exe -m scripts.check_boundaries
OK: 0 boundary violations (167 files checked)

$ backend/.venv/Scripts/python.exe -m pytest -q --collect-only | tail -1
746 tests collected in 0.51s
```

（全量 `pytest` 约 8 分钟，本轮只复核收集数，未重跑；VERIFICATION 记录的 746 与之相符。）

### 1.6 部署形态（SQLite + 单 worker）对验收的硬约束

这是本报告最重要的一条结构性结论，直接影响 16.3 与 17.1：

| 项目书依赖的兜底 | 仓库实现 | 生产（SQLite）是否生效 |
|---|---|---|
| DB 触发器（`trg_attempt_membership` 等 3 个） | `backend/migrations/sql/003–005`，仅 PG | **否**（SQLite 无触发器；002/003 迁移在 SQLite 是 no-op） |
| 复合外键 `(space_id, user_id)` | `002_foreign_keys.sql`，仅 PG | **否** |
| `pg_advisory_xact_lock` 防丢更新 | `attempts/service.py:674-680`，PG 分支 | **否**（SQLite 走进程内锁，单 worker 下勉强成立） |
| 多 worker kill switch 共享 | Redis 镜像 + 内存回落 | **否**（单 worker 成立；多 worker 且无 Redis 即失效） |
| HNSW / halfvec 向量索引 | `003_pgvector_embedding_vec`（SQLite no-op） | **否**（读路径仍 Python 全表 cosine） |

推论：**16.3「触发器拦截率 100%」「迁移脚本门禁 100%」在当前生产形态下不可能达成**，
只能靠「应用层单测 + CI 静态扫描」替代；`16.3 跨 space 泄露` 的「数据库触发器兜底」要改写为
「应用层 + CI」，或把生产切到 PG（另议）。

---

## 2. 16 章逐条表

> 目标值取自项目书；「验证方式」写项目书口径 + **本仓库可执行的命令**；行号指项目书。
> 证据里的路径均相对仓库根；`backend/` 命令默认 `cd backend` 后执行。

### 2.1 16.1 导入与溯源（14 条）

| 指标（行号） | 目标值 | 验证方式 | 当前状态 | 证据/命令 | 缺口 | 建议 |
|---|---|---|---|---|---|---|
| 溯源绑定覆盖率（3314） | 100% | SQL 统计 `page_bboxes` + `source_block_id` 非空率 | ❌ | `grep -rn "source_block_id" backend/app` → 0；`knowledge_chunks` 列 = `source_page/source_bbox`（`app/modules/ingestion/models.py`）；`page_bboxes` 只在 `parse_tasks.payload` | 指标要的 `source_block_id` 列不存在；无覆盖率 SQL 脚本；`page_bboxes` 不可查询 | 补 `knowledge_chunks.source_block_id` + `parse_tasks.page_bboxes` 列或视图；写 `scripts/trace_coverage.py`（SQL 按通道/批次统计），纳入 `make verify` |
| bbox 抽检命中率（3315） | ≥95% | 每通道每批随机 50 题人工核对 | 无数据 | 无标注集、无抽检工具；`tests/modules/test_ingestion.py:616` 只验「bbox 落库不丢」 | 无通道（4 个 `parse_providers.*.enabled=false`，`defaults.json:163+`）、无人工抽检模板 | 先做 `docs/qa/bbox-sample-template.csv` + 抽检脚本导出 50 题；通道开后再执行 |
| 解析器路由准确率（3316） | ≥90% | `router_decision` 与人工标注比对 | ❌ | `router_decision` 有产出（`pipeline.py:398,888`）但无标注集/比对脚本；通道全关 | 无标注集、无脚本 | 同 bbox：加标注文件 + `scripts/router_accuracy.py`（混淆矩阵 + 按页面类型） |
| 清晰打印体结构化可用率（3317） | ≥95% | 分档人工抽检 | 无数据 | 同上，无样本 | 无真实扫描件与人工抽检流程 | 待阶段 1 通道开后建样本库 |
| 手写体结构化可用率（3318） | ≥70% | 人工抽检；低于转人工 | 无数据 | 同上；无「转人工」队列 UI（前端模块仅 auth/dashboard/practice/questions/settings） | 无手写样本、无转人工入口 | 与 16.5 一起排前端「待确认/纠错」入口 |
| 低清扫描件可用率（3319） | ≥50% | 人工抽检 | 无数据 | 同上 | 同上 | 同上 |
| 人工纠错平均耗时（3320） | ≤20s/题 | 待确认队列操作计时 | ❌ | 前端无纠错/待确认页面（`frontend/src/modules/` 无 ingestion/review）；后端 `pending_confirmations` 只有模型 | 无 UI、无计时埋点、无队列服务 | 先落 `pending_confirmations` 服务与页面，再打点（`opened_at/submitted_at`） |
| 异步任务终态达成率（3321） | ≥95%（24h 内 DONE/FAILED_FINAL） | 按 `parse_tasks.status` 时间窗统计 | 🟡 | 状态机 `app/modules/ingestion/state.py`（终态 `succeeded/failed/cancelled`）+ 单测；`worker.py` 有 `--once/--interval` | 无 24h 统计脚本；worker 非常驻（compose 无 worker 服务，Makefile 无入口）；状态名与书中 DONE/FAILED_FINAL 不同名 | 加 `scripts/parse_terminal_rate.py`（24h 窗口 + 中间态滞留分组）；worker 进 compose/Makefile |
| 重复提交率（3322） | 0 | 查重复 task_id；唯一部分索引兜底 | ✅ | 唯一部分索引 `uq_parse_tasks_active_doc_gen`（`where status NOT IN ('succeeded','failed','cancelled')`，模型元数据实测）；`tests/modules/test_ingestion.py:338,822` | 无统计脚本（但索引保证 0） | 加一条 SQL 报表即可闭环；无代码改动 |
| 成本对账偏差（3323） | ≤10% | 外部账单 vs `parse_tasks.cost_credits` | ❌ | 字段存在（`parse_tasks.cost_credits`、`llm_call_logs.cost_credits`）；无供应商账单、无对账脚本 | 无账单源、无 `pricing_version` 快照、无对账脚本 | 先写 `scripts/cost_reconcile.py`（按 provider/month 聚合 + 差额分列「改价漂移 vs 计数差」）；账单接入待供应商 |
| 卡住任务自愈成功率（3324） | ≥90% | 注入超时后统计幂等重提成功 | 🟡 | 状态机含 `failed → queued` 重试边（`state.py:36-60`）、`idempotency_key` 复用（`test_ingestion.py:822`） | 无「轮询超时→幂等重提」定时任务；无成功率统计 | 在 `worker.py` 加超时扫描 + 重提计数；指标落 `parse_tasks` 或新表 |
| 分桶延迟 P95/P99 <10 页（3330） | P95<60s / P99<120s / 超时<2% | 压测 + 埋点 | ❌ | 无压测脚本、无耗时埋点（`duration_ms` 只在 `attempt_events`/`tutor_turns`，不在解析链路） | 无 harness、无埋点、无数据源 | 加 `scripts/parse_bench.py`（固定语料 × 分桶）+ 解析耗时字段；CI 可选 nightly |
| 分桶延迟 10–50 页（3331） | P95<180s / P99<300s / 超时<5% | 同上 | ❌ | 同上 | 同上 | 同上 |
| 分桶延迟 >50 页（3332） | P95<400s / P99 记录 / 超时<10% | 同上 | ❌ | 同上；`>50 页需显式确认` 未实现（`options.py` 无该阈值） | 同上 + 大文件确认门禁 | 同上 |

### 2.2 16.2 认知状态与冷启动（15 条）

| 指标（行号） | 目标值 | 验证方式 | 当前状态 | 证据/命令 | 缺口 | 建议 |
|---|---|---|---|---|---|---|
| 停诊所需题数中位数（3349） | ≤3 题；单 session ≤20 题 | 回放诊断会话 | ❌ | 全仓无诊断 session / 停诊规则（`grep -rn "停诊\|diagnos" backend/app` 仅 `estimator.py:425` 注释）；只有 Beta 估计器 | 无诊断会话实体、无停诊判据、无回放脚本 | 明确 V1 是否做诊断期；若做，先定 `diagnosis_session` 表 + 停诊函数 + 单测 |
| 三档粗分类与 7 天后实测一致率（3350） | ≥70% 且 κ≥0.3（并报基线） | 离线评估，≥500 条独立作答 | 🟡 | `evaluation/metrics.py` 有 `cohens_kappa`、`COLD_START_SPLITS`（seqEnd5/queNum5/double_cold）、`MIN_SWITCH_SAMPLE=500`；`cli.py` 可跑 fixture | 无真实数据；无「7 天后复测」对齐脚本；基线报数未接线到验收 | 用 `eval_cold_start.json` 跑通报告格式；数据到位后只补数据源 |
| 停诊后变式复测改判率（3351） | 记录（<20%） | 离线统计 | ❌ | 无复测改判统计（复测任务有建，见 16.5；无「改判」判定） | 无判定口径实现、无脚本 | 先定义「改判」= confirmed 状态翻转；在 attempts 上加只读报表 |
| 首日推荐题过难/过易反馈率（3352） | ≤20% | 前端埋点 + 人工反馈 | ❌ | 前端无反馈入口；后端无反馈事件/表 | 无埋点、无反馈表 | 加 `feedback` 事件（`attempt_events` 扩展或新表）+ 前端两个按钮 |
| 先验被后续证据推翻比例（3353） | 记录（观察） | 回放统计 | ❌ | 有 `prior_source/prior_confidence/prior_version`，无「推翻」判定与回放脚本 | 无口径、无脚本 | 定义「推翻」= 先验区间不含后验；写回放 SQL |
| 五级状态单调性（3354） | 迁移≥熟练≥基本≥初步≥未掌握 | 7 天复测分组统计 | 🟡 | 逻辑单测 `test_mastery_mapping_is_monotone_in_probability`（`test_attempts.py:653`）；`map_mastery_level` 为唯一产出（`estimator.py:477,623`） | 无「按状态分组 7 天复测通过率」统计；破单调时无告警/调阈值流程 | 加 `scripts/mastery_monotonicity.py`（分组率 + 单调校验），纳入周报 |
| `unstable` 判定率（3356） | 记录（预期 10–25%） | 统计 | 🟡 | `unstable` 字段 + `provisional` 逻辑（`estimator.py:640`） | 无统计脚本；`unstable` 未进 DTO（`docs/audits/README.md` P1 残留） | 先补 DTO，再写统计（一行 SQL 按 space/周） |
| 停诊子序列被 E3 断开的比例（3358） | 记录 | 统计 | ❌ | 无该统计；E3 事件本身有（`requires_variant_retest`） | 无口径实现、无脚本 | 与 3351 一并做 attempts 只读报表 |
| 模型切换门槛（3363–3367） | 三档优于基线 + ECE 降 15% + 覆盖率偏差 ≤8pp + 单调 + 影子 2 周 | 离线评估报告 | 🟡 | 门槛常量已写（`evaluation/contracts.py:105-111`：`ECE_RELATIVE_IMPROVEMENT=0.15`、`COVERAGE_TOLERANCE=0.08`、`MIN_SWITCH_SAMPLE=500`），报告出告警 | 无「优于基线」判定、无 `shadow_compare`（`contracts.py:307` 明示 V1 不做）、无 2 周影子、无放行脚本 | V1 保持「只告警」；把 5 个条件写成 `scripts/switch_gate.py`（读报告→PASS/FAIL），影子留 V2 |
| AUC（3371） | 报告 | 离线评估 | 🟡 | `metrics.py:82 roc_auc` + bootstrap 区间；37 例单测含手算值 | 无真实数据；无报告归档路径约定 | 报告写 `docs/eval/` 固定目录，CI 只校验格式 |
| ECE（3371） | 报告 | 离线评估 | 🟡 | `metrics.py:191 expected_calibration_error` + MCE | 同上 | 同上 |
| 后验覆盖率（3371） | 与标称 95% 偏差 ≤8pp | 离线评估 | 🟡 | `metrics.py:276 posterior_coverage` + `beta_interval` 闭式单测 | 无数据；标称 95% 与代码 `CREDIBLE_MASS=0.90` 不一致（书中 95%） | 确认口径：90% 还是 95%；若是 95% 改常量并复跑单测 |
| 校准单调性（3371） | 不破 | 离线评估 | 🟡 | `metrics.py:236 calibration_monotonicity` + `test_metrics_calibration_monotonicity_perfect` | **可自动化但现在没有脚本**：无 CI/CLI 门禁、无破单调即失败 | 在 `evaluation/cli.py` 加 `--fail-on-nonmonotonic`，CI 用 fixture 跑一次（见 §3） |
| 小样本稳定性（3371） | 报告 | 离线评估 | 🟡 | `bootstrap_interval`（固定种子 20260101、500 次）、`MIN_COVERAGE_SAMPLE=30`、`min_samples*` 过滤 | 无「稳定性」专项报告（重采样方差/分组样本量） | 在报告里加 `n_per_bucket` 与区间宽度，验收时人工读 |
| 跨学段泛化（3371–3372） | middle / college 分别报告 | 离线评估 | ❌ | 只有 middle 数据（`seed.py` 初中数学）；无 college 空间/数据 | 无 college 数据与对照 | 先用 fixture 造 college 子集验证「分学段报告」格式；真实数据等学段题库 |

### 2.3 16.3 隔离与权限（13 条）

| 指标（行号） | 目标值 | 验证方式 | 当前状态 | 证据/命令 | 缺口 | 建议 |
|---|---|---|---|---|---|---|
| 跨 space 数据泄露（3378） | 0 起（渗透 + 单测 + DB 触发器） | 单测 + 渗透 | 🟡 | 单测（`tests/modules/test_identity.py:326,343,448`、`tests/modules/test_attempts.py:828,837`）：`test_non_member_cannot_read_space`、`test_switch_space_to_foreign_space_is_403`、`test_space_settings_are_isolated_per_space`、`test_cross_space_question_is_rejected`、`test_space_mismatch_is_rejected`；触发器见 003 | 无渗透用例集；触发器在 SQLite 生产**不生效**；PG 未实测 | ① 把渗透用例固化为 `tests/security/test_space_isolation.py`；② 生产切 PG 或明确「触发器非兜底」 |
| 缺 `space_id` 查询被拒率（3379） | 100% | 强制校验单测 | 🟡 | `space_guard`（`kernel/http/security.py`）+ `RequireSpace`/`require_space`；有单测 | 无静态扫描「所有 SQL 是否带 `space_id`」；只覆盖 HTTP 入口 | 加 `check_boundaries` 规则或独立 `scripts/check_space_filter.py`（AST 扫 `select/update/delete`） |
| 触发器拦截率（3380） | 100%（直连 INSERT 非法 space_id 必 RAISE） | PG 上跑负例 | 🟡 | `migrations/sql/003_trigger_attempt_membership.sql`（`BEFORE INSERT` + `RAISE EXCEPTION`）；模型/测试无 PG 执行 | PG 未实测；**SQLite 生产无触发器** | 生产形态二选一：切 PG 或把该指标降级为「应用层 100% + CI 扫描」 |
| 迁移脚本门禁命中率（3381） | 100%（裸 UPDATE/DELETE 缺 space_id 必须 build 失败） | CI 静态扫描 | ❌ | **无扫描脚本**：`backend/scripts/` 只有 `check_boundaries/create_admin/import_taxonomy/new_module/verify`；`grep -rn "data_scope"` 仅 001 docstring | 无扫描器；无语句级 `-- data_scope:` 标注 | 新增 `scripts/check_migration_scope.py`：扫 `backend/migrations/**.sql` + `alembic/versions/*.py` 的 `op.execute`，命中裸 UPDATE/DELETE 即 exit 1；同时把标注格式定为机器可读（§3 #1） |
| 公共题库被应用层写操作污染（3382） | 0 起（物理无写入路径） | 代码审查 + 触发器 | 🟡 | `questions/service.py:860 _assert_can_edit`（仅平台管理员）；`005_trigger_public_question_guard.sql` 冻结 6 个身份列 + 禁 DELETE；应用层有 `test_public_question_create_requires_admin`、`test_contribution_approve_copies_to_independent_public_question` | 实现**允许**管理员改公共题内容（非「物理无路径」）；SQLite 生产无触发器；**无触发器负例测试**（PG 上「删公共题必失败」未验） | 明确口径（「管理员可改 + 审计」替代「物理无写入」）；在 PG 补 `test_public_question_guard` 负例 |
| JWT 过期/篡改拒绝率（3383） | 100% | 单测 | ✅ | `tests/modules/test_identity.py`：过期、错签名、refresh 冒充 access 均 401 | — | 保持 |
| `space_id` 篡改拒绝率（3384） | 100%（改 header 必 403） | 单测 | ✅ | `test_switch_space_to_foreign_space_is_403`；space 取自 token claim（`middleware.py`），header 不参与授权 | — | 保持 |
| ToolExecutor 越权拦截率（3385） | 100%（Agent 直连写工具必被拒） | 渗透 + 单测 | 🟡 | `platform/tool_executor.py` 闸门链齐全；`test_platform.py` 覆盖无策略/禁用/角色/预算/审批/kill switch | **0 个工具注册**（`grep -rn "register_tool(" backend/app` 只有定义）；无渗透用例；执行器在真实链路空转 | 先注册 ≥1 个真实写工具（或明确的 no-op 工具）跑通端到端，再谈「拦截率」；否则该指标只能记为「单测 100%」 |
| Agent 目录写语句零命中（3386） | 0 | CI grep | ✅（空跑） | 规则 `agent-raw-sql` 已启用；`app/agents/` 不存在 → 空集通过 | 目录不存在 → 规则**vacuous truth**；f-string/拼接 SQL 不在 AST 常量里 | 建 `app/agents/` 后补 f-string 检测；短期把该条标「空跑」而非达标 |
| LLM 缓存跨 space 污染（3387） | 0 起（语义 ≥0.95 也不命中） | 双 space 同 prompt 打缓存 | 🟡 | 精确 key = `space:task:prompt_version:hash`（`tutor/llm_client.py:786-817`）+ `test_cache_key_contains_space_task_and_prompt_version`（断言不跨 space）；`llm_client.py:779` 明示 V1 无语义缓存 | 语义缓存未实现 → 该口径**无法被证伪**；无「内容不同但语义相近」反例 | 在文档里把指标改为「精确缓存键隔离 100%」；语义缓存上线时补 0.95 反例测试 |
| 记忆断言证据挂载率（3388） | 100%（`source_event_ids` 非空） | SQL 统计 | ❌ | `user_memory_facts` 表**不存在**（44 表元数据实测，无此表） | 无表、无记忆模块 | V1 若不做记忆，把指标标「V2」；若做，先建表 + `source_event_ids NOT NULL` |
| kill switch 生效时延（3389） | 翻开关后 ≤5s 内写调用被拒 | 单测 + 手工 | ✅ | `test_killswitch_is_read_directly_not_cached`（`test_platform.py:245`）；执行前直读 + Redis 镜像（`tool_executor.py:165-229`） | 无真实 Redis 多 worker 验证（单 worker 下无差别） | 多 worker 前补 Redis 实测；当前形态可保持 |
| 每周自动化巡检（3391–3396） | 跑起来（membership / 画像回放抽样） | 定时任务 | ❌ | 无 cron/systemd timer、无巡检脚本（`backend/scripts/` 无相关文件） | 无巡检脚本、无调度、无告警出口 | 写 `scripts/weekly_audit.py`（抽样 SQL + 输出 JSON），用 systemd timer 周跑；异常时阻断 space 写入的逻辑需另行设计 |

### 2.4 16.4 系统性能与成本（9 条）

| 指标（行号） | 目标值 | 验证方式 | 当前状态 | 证据/命令 | 缺口 | 建议 |
|---|---|---|---|---|---|---|
| 常规查询 P95（3402） | <300ms | 压测 | ❌ | 无压测脚本、无查询耗时埋点；`RequestContextMiddleware` 只加 `X-Request-Id` | 无 harness、无指标导出 | 加 `scripts/bench_api.py`（关键只读端点 × 并发）+ 中间件记耗时 |
| LLM 调用 P95（网关开销）（3403） | <1s | 网关侧指标 | ❌ | 无真实网关（`adapters/llm_gateway.py` 只有 MockTransport 用例）；`llm_call_logs.latency_ms` 有列无生产数据 | 无网关、无指标 | 网关接入后从 `llm_call_logs` 聚合即可（脚本另写） |
| 文档解析延迟（3404） | 按 16.1 分桶 | 压测 | ❌ | 同 16.1 分桶三行 | 同 16.1 | 同 16.1 |
| 精确缓存命中率（3405） | ≥40% | 运行统计 | ❌ | 缓存为进程内 LRU（`llm_client.py`），`llm_call_logs.cached` 有列；无统计脚本 | 无运行数据、无报表 | 加 `scripts/cache_hit_rate.py`（按 space/日聚合 `cached`） |
| embedding 缓存命中率（3406） | ≥60% | 运行统计 | ❌ | 无 embedding 通道；`embedding_cache` 表**不存在** | 无表、无通道、无统计 | 与 16.1 通道一起排；先建 `embedding_cache`（C 附录 3641 也要求） |
| 月度总成本 / 活跃用户（3407） | 记录（按 space/学段/cost_class） | 账单聚合 | ❌ | 聚合有：`tutor/billing.py add_usage` → `space_cost_monthly`（PK `space_id,month,cost_class`）+ `service.py:963 report` | 无外部账单；无活跃用户口径与报表脚本；无学段分列 | 写 `scripts/cost_monthly_report.py`（含 DAU/MAU 口径）；学段分列需 join `spaces.stage_tag` |
| 预算门禁触发次数（3408） | 记录 | 运行统计 | ❌ | `billing.guard` 返回 `BudgetDecision`（含 `on_exceed`），但**不落计数**；只在调用处影响流程 | 无计数器、无表、无报表 | 加 `budget_events` 表或 `llm_call_logs.rejected_reason` + 聚合脚本 |
| 熔断触发次数与恢复时长（3409） | 记录；恢复 >30min 复盘 | 运行统计 | ❌ | `tutor/circuit.py` 有状态机 + `RedisCircuitStore` 快照（`CircuitSnapshot`），但无事件表/无恢复时长计算 | 无触发计数、无恢复时长、无复盘触发 | 熔断状态变化写 `audit_logs` 或新表；加 `scripts/circuit_report.py` |
| 成本回归测试（3412–3415） | 每 PR 固定语料跑，涨幅 >20% 需说明 | CI job | ❌ | **无脚本/无语料/无基线/CI 无此 job**（`.github/workflows/ci.yml` 四 job 无成本项） | 全套缺失 | 建 `backend/tests/cost_baseline.json` + `scripts/cost_regression.py`（固定 10 卷 + 5 扫描件，用 mock 通道计 token/cost），CI 加第 5 个 job（§3 #2） |

### 2.5 16.5 学习体验（6 条）

| 指标（行号） | 目标值 | 验证方式 | 当前状态 | 证据/命令 | 缺口 | 建议 |
|---|---|---|---|---|---|---|
| 错题 ITT 14 天独立通过率（3421） | 记录基线 | 数据统计 | 无数据 | `user_question_set_items`（kind 含错题）+ `attempt_events.is_retest` 可支撑，但无统计脚本；无真实用户 | 无脚本、无数据 | 数据到位后加一条 SQL 报表（分母 = 全部入错题本的题） |
| 错题销号后 7 天复测通过率（3422） | ≥75%（过程指标） | 数据统计 | 无数据 | 同上；销号语义（`kind`/`status`）未在代码中固化 | 无「销号」状态机与统计 | 先定销号规则，再写报表 |
| E3 后变式/延迟复测完成率（3423） | ≥80% | 数据统计 | 无数据 | 机制在：`planning/module.py:90-134` E3 → `create_retest_task`（幂等）；`test_event_wiring` 验「E3 建 1 条复测」 | 无完成率统计；无真实任务数据 | 加 `scripts/retest_completion.py`（按 E3 派生任务统计完成率） |
| 每日任务完成率（3424） | 记录（验证负荷保护） | 数据统计 | 无数据 | `planning/capacity.py`（daily quota/ledger）+ `tasks.status`；前端 practice 页存在 | 无统计、无真实数据 | 同上，一条 SQL |
| 连续答错后系统降难度触发率（3425） | 记录 | 数据统计 | 无数据 | 负荷保护/降难逻辑在 `planning`（capacity + selector），有单测 | 无「连续答错」事件计数与降难标记 | 在任务生成时记 `schedule_reason`（已有字段）并统计 |
| L0–L4 干预的教学增益（3426） | 个人内对照可行性试验 | 对照试验 | ❌ | 无预注册、无实验分组表（`strategy_experiments` 表存在但无服务）、无试验流程 | 试验未启动 | 先写预注册文档（`docs/experiments/`）+ 用 `strategy_experiments` 落分组；V1 只做可行性 |

---

## 3. 「可自动化但现在没有脚本」清单（本轮重点）

这些指标**不依赖真实用户**，只缺一个脚本/CI 步骤；按投入产出排序，建议优先补：

| # | 指标 | 现在有什么 | 缺什么（最小实现） | 预计工作量 |
|---|---|---|---|---|
| 1 | 迁移 SQL 过滤键扫描（16.3 #4 / 附录 D-19） | `data_scope` 只在 001 docstring；`migrations/sql/*.sql` 6 个文件 | `scripts/check_migration_scope.py`：AST/正则扫 `op.execute` 与 `*.sql`，裸 `UPDATE/DELETE` 无 `space_id` → exit 1；同时定机器可读标注 `-- data_scope: space` | M（1 天） |
| 2 | 成本回归（16.4 #9 / 17.1 #7） | `pricing` 配置 + `compute_cost` + `space_cost_monthly` | 固定语料（10 卷文本 + 5 扫描件 mock）+ `scripts/cost_regression.py` + 基线 JSON + CI job | M–L（2–3 天） |
| 3 | 溯源覆盖率（16.1 #1） | chunk 级 `source_bbox/source_page`；`test_ingestion.py:616` | **先补 `source_block_id`**（或改指标口径为 bbox 覆盖率）+ `scripts/trace_coverage.py` | M（1 天，含迁移） |
| 4 | 越权拦截率（16.3 #8 / D-7） | `ToolExecutor` 全链 + 40 例单测 | 注册 ≥1 个真实工具 + 端到端渗透用例集；否则只能报「单测覆盖」 | M |
| 5 | 校准单调性门禁（16.2 #13） | `calibration_monotonicity` + 2 例单测 | `evaluation/cli.py --fail-on-nonmonotonic` + CI 用 fixture 跑 | S（0.5 天） |
| 6 | 每周巡检（16.3 #13） | 所有数据都在（membership/attempts/states） | `scripts/weekly_audit.py` + systemd timer（或 cron） | S–M |
| 7 | 终态达成率（16.1 #8） | 状态机 + `parse_tasks` | 24h 窗口 SQL 报表；worker 常驻 | S（报表）/M（worker） |
| 8 | 分桶延迟 / 查询 P95（16.1 #12–14、16.4 #1/#3） | 无 | 中间件耗时 + `scripts/bench_api.py` + 解析耗时字段 | M–L |
| 9 | 成本对账偏差（16.1 #10） | `cost_credits` 字段 | `scripts/cost_reconcile.py`（按 provider/month，分列改价漂移） | M（无账单时先出「内部一致性」版） |
| 10 | 缓存命中率（16.4 #4/#5） | 进程内缓存 + `llm_call_logs.cached` | 一条聚合 SQL + 报表脚本；embedding 另需建表 | S（精确）/M（embedding） |

---

## 4. 17 章风险逐条

> 判定只有三档：**已缓解 / 仍敞开 / 不适用**。「部分缓解」一律落「仍敞开」并在证据里写已做部分。
> 证据列给出文件与行号，便于复核；部署侧（树莓派 systemd/备份/监控）无法从仓库取证，标「待确认」。

### 4.1 17.1 架构与工程风险（18 条）

| 风险（行号） | 等级 | 项目书缓解 | 判定 | 证据 | 缺口/建议 |
|---|---|---|---|---|---|
| 七个共享内核成为单点故障（3436） | 高 | 熔断 + 双通道 fallback + 指标告警 | 仍敞开 | `tutor/circuit.py`（Closed/Open/HalfOpen）、`adapters/parse/registry.py`（4 通道配置驱动）、`/api/v1/health` | **无指标告警**；4 通道默认全关（`defaults.json:163+`）；无「内核健康」看板。建议：熔断/通道降级写 `audit_logs` + 告警 |
| Redis 成为新的单点依赖（3437） | 中 | AOF；DB 为真源、Redis 镜像；不可用退 DB | 已缓解 | `docker-compose.yml:47-54`（`--appendonly yes`）；`adapters/redis_store.py build_kv` 降级；`tool_executor.py:165-229` 读序 Redis→内存→DB；`test_redis_vector.py` 28 例 | 真实 Redis 连接/多 worker 传播未实测（待确认）。生产形态为单 worker + SQLite，Redis 若未启用则退化为内存（可接受但需知情） |
| 账号/space/学段三类边界混淆（3438） | 高 | 按表声明归属键；CI + DB 约束校验 | 仍敞开 | 归属键基本齐（`attempt_events.space_id/user_id`、`user_knowledge_states` 账号级、`knowledge_nodes.stage_tag`）；`002_foreign_keys.sql` 复合外键；`001` docstring 有归属清单 | CI **无**归属键扫描；DB 约束只在 PG；`questions` 同时有 `scope/space_id/owner_user_id/stage_tag`（易混）。建议：先落 §3 #1 扫描器 |
| V1 范围偏大「永远发不出」（3439） | 高 | 1.2 硬约束 + CR 拦 PoC；torch 不进生产；每阶段可独立运行 | 已缓解 | `pyproject.toml` 无 torch；`requirements-offline.txt` 隔离；`offline.fsrs.cli --check-isolation`（178 文件 0 命中）；`Dockerfile` 只 `uv sync --frozen --no-dev` | Code Review 属流程，不在仓库；无「阶段可运行」的发布清单。建议：加 `docs/release-stages.md` |
| Agent 借提示注入越权写库（3440） | 高 | ToolExecutor 进程边界 + 不可信输入铁律 + 四级 kill switch + CI grep 零命中 | 仍敞开 | 执行器与 kill switch 实（`tool_executor.py:81-310`）；`agent-raw-sql` 规则 | **0 工具、0 编排**（`WorkflowRunner` 不存在）；CI grep 空跑；「工具参数只从结构化字段取」无执行点可验。建议：先落 1 个只读工具 + 1 个写工具走完闸门 |
| 云解析接口停机 → K12 导入不可用（3441） | 高 | ≥2 家通道 + 逻辑通道解耦 + L3 人工兜底 + 允许延后导入 | 仍敞开 | `adapters/parse/registry.py` 4 通道；`parse_providers.*.enabled/live=false` | 无真实通道、无 L3 人工兜底（前端无纠错/待确认入口）、无「延后导入」开关。建议：先接 1 家真通道打通全链路 |
| 账单失控 / 重复计费（3442） | 高 | 单文件成本上限 + 月度预算 + on_exceed + 幂等索引 + 对账 >10% 告警 + CI 成本回归 | 仍敞开 | 月度预算/降级：`billing.py:203 guard`；幂等：`uq_parse_tasks_active_doc_gen` | **无单文件成本上限**、**无对账脚本/告警**、**无成本回归**（§3 #2/#9） |
| 异步任务卡在中间态（3443） | 中 | 7.2 状态机 + 24h FAILED_FINAL + 终态率 ≥95%；禁止盲目重提 | 仍敞开 | `state.py`（含重试边）+ `worker.py` | 无 24h 终态超时任务（无「超时→FAILED_FINAL」），无终态率统计；worker 非常驻 |
| 缓存 key 漏权限域/学段（3444） | 高 | key 含归属域/stage/prompt_version；个人化禁缓存；专项单测 | 已缓解 | `llm_client.py:786-817`（space+task+prompt_version+hash）；`test_cache_key_contains_space_task_and_prompt_version` 断言不跨 space；`llm_client.py:86,297` 对话/解析/报告默认 `CachePolicy.NONE` | 语义缓存 V1 关闭（`llm_client.py:779`）；stage_tag 未进 key（因 space 已绑学段，可接受） |
| 配置热更改错导致全系统异常（3445） | 中 | JSON Schema 校验 + 秒级回滚 + 按 space 灰度 | 仍敞开 | 版本历史 + 回滚：`platform/config_service.py:96-205`；`ConfigRegistry` 段级覆盖 | **无 JSON Schema 校验**（全仓无 jsonschema 校验器）；无按 space 灰度发布。建议：`spaces.settings` 与 `config_registry` 各写一份 schema |
| LRU 缓存 key 漏 version（3446） | 中 | key 必含 prompt_version；单测「改配置后下一请求用新值」 | 已缓解 | `build_cache_key` 含 `prompt_version`；`test_cache_key_contains_space_task_and_prompt_version` 覆盖「不同 prompt_version 不同 key」 | 无「改配置→下一请求生效」的专门用例（可补 1 例） |
| embedding 维度被改动（3447） | 中 | `embedding_dim` 建表即锁；改配置需迁移 + 显式确认 | 仍敞开 | `knowledge_chunks` **无** `embedding_dim/embedding_model` 列（元数据实测）；维度锁在 `003_pgvector_embedding_vec` 的 `halfvec(1024)` | 无「显式确认」流程；改维度只能靠换迁移。建议：补两列 + 启动校验 |
| 供应商 API 静默变更（3448） | 中 | adapter 隔离 + 契约测试 + 价格表热更不发版 | 仍敞开 | `adapters/llm_gateway.py`、`adapters/parse/http_json.py`；`MockTransport` 用例 | 契约测试全 mock，无真实字段断言；`pricing` 热更在配置里但无 `pricing_version` 快照（对账会误报） |
| FSRS rating 映射未经实证（3449） | 中 | V1 PoC；校准单调性破即回退固定间隔 | 已缓解 | V1 生产用固定间隔（`planning/scheduler.py fixed_interval_due`）；FSRS 只在 `backend/offline/fsrs/`（73 例）；`planning/README.md` 明示生产不 import fsrs | 无 `fsrs_params` 表、无影子运行（附录 E-1） |
| SchedulerKernel 三合一后调试困难（3450） | 中 | `due_at` 可下钻（规则/boost/裁剪/先修）+ 日志埋全 | 已缓解 | `tasks` 表：`scheduler_algorithm/scheduler_version/schedule_reason/due_at`；`prereq_gap` 单一来源（`selector.py:151-161` 调 kernel） | 无 boost/裁剪维度（V1 未实现）→ 该维度日志不存在，属设计范围 |
| PyEdmine API 变更（3451） | 低 | 锁 v1.0.0 + adapter 隔离 | 不适用 | V1 未安装：`requirements-eval.txt:38` 已锁 `git+.../EduKTM.git@v1.0.0`，`uv.lock` 无 pyedmine/pybkt/py-irt | 引入时补锁与 LICENSE 归档 |
| pyBKT 版本漂移（3452） | 低 | 锁 `>=1.5,<2`，CI 断言；报告记版本 | 不适用 | 未安装；约束已写在 `requirements-eval.txt` | 值 V2；届时 CI 加断言 |
| cn-math-taxonomy 上新导致先验漂移（3453） | 低 | `graph_version` + `prior_version` 双记 | 已缓解 | `knowledge_nodes.graph_version`、`user_knowledge_states.prior_version`；导入器版本化幂等（`importers/taxonomy.py`） | 无真实上游数据/版次；先修边 10% 抽检未做 |

### 4.2 17.2 许可证、条款与法律（11 条 + 4 道门禁）

| 项（行号） | 项目书状态 | 判定 | 证据 | 缺口/建议 |
|---|---|---|---|---|
| 云解析/批改 API 服务条款（3463） | ❌ 必须核 | 仍敞开 | 无条款归档；`defaults.json` 通道全关 | 逐家核「数据训练/留存/未成年人/转售」并写入 `docs/compliance/`；拿不到书面答复的通道不得承载 L3 |
| 云解析价格与免费额度（3464） | ⚠️ 会变 | 仍敞开 | `pricing` 配置段存在，无官方定价数字 | 阶段 0 核官方页写入 `config_registry.pricing`，记 `pricing_version` |
| cn-math-taxonomy 数据与题目许可（3465） | ⚠️ 需核 | 仍敞开 | `knowledge_nodes.license_ref` 列存在但无值；无归档 | 代码许可与数据许可分开归档；先修边抽检 10% |
| EduCDM（3466） | ✅ Apache-2.0，待归档 | 仍敞开 | 未安装；`docs/licenses/` 不存在 | 首次 import 前归档 LICENSE + CI 白名单 |
| PyMuPDF（3467） | ⚠️ 仅本地启发式 | 不适用 | 未使用（`grep -rn "fitz\|pymupdf" backend/app` 无业务命中；`check_boundaries` 反而禁止） | 若开源本仓库需复评 |
| fsrs-rs / py-fsrs / ts-fsrs（3468） | ✅ BSD/MIT，归档即可 | 仍敞开 | 未安装（仅 `requirements-offline.txt`）；无归档 | 归档 LICENSE；离线 venv 也需记录版本 |
| pyBKT / py-irt / PyEdmine / FastAPI / Pydantic / pgvector / PostgreSQL（3469） | ✅ 归档即可 | 仍敞开 | FastAPI/Pydantic 在 `pyproject.toml`；PostgreSQL/pgvector 在 compose；**均无 LICENSE 归档**，CI 无白名单 | 建 `docs/licenses/`（至少 7 份）+ `scripts/license_check.py` |
| LangGraph（3470） | ⚠️ 未交叉验证 | 不适用 | 未引入 | V2 前核 MIT |
| Graphiti / Zep / Mem0 / Letta（3471） | ❌ 未核 | 不适用 | 未引入 | V3 前核完 |
| OATutor 内容（3472） | ⚠️ CC BY，禁抓取 | 已缓解 | 无 OATutor 内容入库（`grep -rn "oatutor" backend/` 无业务引用；`docs/audits` 仅提及设计借鉴） | 保持纪律；如引题目需另评 |
| LLM 网关所用供应商条款（3473） | 需核 | 仍敞开 | 无真实网关（`MockTransport`） | 与阶段 0 一起核「API 数据是否用于训练」 |
| 门禁①`pip-audit --strict`（3478） | — | ❌ 无 | CI 四 job 无安全扫描 | 加 job 或 pre-commit |
| 门禁②`pip-licenses` + 白名单（3479） | — | ❌ 无 | 无 `pip-licenses` 配置/脚本 | 写 `scripts/license_check.py`（JSON 白名单 MIT/Apache-2.0/BSD-3/PostgreSQL/LicenseRef-*） |
| 门禁③`npm license-checker`（3480） | — | ❌ 无 | 前端 CI 只有 typecheck+build | 前端 job 加 `--onlyAllow` |
| 门禁④`grep provider_sdk`（3481） | — | 🟡 部分 | `check_boundaries` 的 `vendor-sdk-outside-adapters` 已覆盖「import 厂商 SDK」，但**不覆盖**字符串/动态 import | 补字符串级检测或接受 AST 口径；在 CI 里跑 |

> 4 道门禁判定：1 道部分覆盖（④）、3 道完全没有。CI 只有 `backend/frontend/migration-smoke/compose-lint` 四个 job。

### 4.3 17.3 模型与效果风险（12 条）

| 风险（行号） | 项目书缓解 | 判定 | 证据 | 缺口/建议 |
|---|---|---|---|---|
| L0–L4 教学增益未独立验证（3491） | V1 个人内随机可行性试验，预注册、ITT | 仍敞开 | 无试验代码/预注册；`strategy_experiments` 表无服务 | 先写预注册 + 分组落表；16.5 #6 同源 |
| E1–E6 权重主观（3492） | 每档写理由；`weight_source` 区分；满 2000 条才校准 | 仍敞开 | 六档表在 `attempts/evidence.py:148`（`EVIDENCE_WEIGHTS`），`/weights` 端点返回表 + `weight_source`（`attempts/api.py:401-417`）；`weight_source` 已落库 | 权重仍是拍值：无「每档可辩驳理由」文档、无 2000 条/3 space 校准门槛校验、无敏感性分析 |
| 五级阈值/间隔/`half_life_days` 经验值（3493） | 全进 `ConfigRegistry`；敏感性分析；单调性回测 | 仍敞开 | 阈值在 `defaults.json`（`scheduler`/`scheduler_poc`/`mastery` 段）；`half_life_days=45` | **无敏感性分析**（{30,45,90} 未跑）；单调性只有概率层单测 |
| LLM 生成 BN 先验无校准（3494） | LLM 只出结构不出 CPT；公共图谱命中不调 LLM | 不适用 | V1 无贝叶斯网络/CPT 代码（全仓无 `bn`/`cpt` 业务实现） | V2 若做需强制均匀 CPT |
| `unstable` 被误当「不会」（3495） | 独立标记、进待巩固区、判定率纳入验收 | 仍敞开 | `unstable`/`provisional` 字段与阈值（`estimator.py:425-642`） | `unstable` 未进 DTO（`docs/audits/README.md` P1 残留）；无「待巩固区」视图；判定率无统计 |
| 认知模型把预测正确率当掌握度（3496） | 模型中立层区分观测单位 | 已缓解 | `estimator` 输出概率；`mastery_mapping`（`map_mastery_level`）单独映射；证据写 `mastery_level` 只由映射产出（`evidence.py:11`） | — |
| IRT/MIRT 冷启动失效（3497） | 数据不足降级规则模型 + 展示不确定性 | 不适用 | V1 无 IRT（`requirements-eval.txt` 可选，未装） | 降级逻辑已有（rule_beta） |
| FSRS 把卡片当独立项（3498） | `apply_structural_boost` 先修抑制 | 已缓解 | V1 不启用 FSRS；`prereq_gap` 先修抑制在 `selector.py:151-161`；`apply_structural_boost` 未实现但无 FSRS 消费 | V2 启用 FSRS 时需补 boost（契约名与实现名漂移见 `docs/gap/shared-kernels.md` 7.5） |
| 过度追求短期正确率（3499） | V3 用延迟保持率作奖励 | 不适用 | V3 未实现（无 bandit 代码） | V3 |
| 云 OCR 公式识别错却高置信度（3500） | 分通道统计 `.tex` 编译失败率；数学题强制编译校验 | 仍敞开 | 无 OCR 通道；全仓无 LaTeX 编译校验（只有通道名 `academic_latex` 与 `node_type=latex_heavy`，`adapters/parse/` 不编译） | 通道开后补「强制编译校验后再入库」 |
| cn-math-taxonomy 题目质量不均（3501） | 批次上限 B；先修边抽检 10%；不合格整批降 C | 仍敞开 | `importers/taxonomy.py` 有校验（缺 id/名称/悬挂边）；无 10% 抽检与整批降级 | 补抽检脚本 + 降级流程 |
| CoLearn 等预印本数值不可信（3502） | 只借思想不引数值 | 已缓解 | 无 CoLearn 数值进代码；`soft_evidence_weight` 仅字段预留 | 保持 |

### 4.4 17.4 隐私与安全（10 条）

| 风险（行号） | 项目书缓解 | 判定 | 证据 | 缺口/建议 |
|---|---|---|---|---|
| 姓名/学号随扫描件出域（3508） | 外发前 PII 脱敏 + `pii_scrubbed` 断言；映射本地加密；无豁免 | 已缓解 | `ingestion/pii.py:117-135`（`pii_scrubbed=False` 硬拒）、`pipeline.py:646`；`questions/service.py:1304` 发布硬门槛；`pii_mappings` 只存 `entity_hash`（不存明文，比「加密存」更强） | 映射表无 `plaintext_enc`（与 C 附录 3635 不符，但方向更安全）；无「映射表不进备份」的备份策略（备份本身缺失） |
| `attempt_events` 整批发外部（3509） | 12.4 规则 2 禁止；只允许单题/聚合 | 已缓解 | 无批量外发路径；`platform/egress.py` 白名单 + 硬拒；`llm_call_logs` 无 attempt 明细字段 | 无静态门禁「禁止把 attempt_events 塞进 prompt」（可加规则） |
| 供应商留存/训练用途不明（3510） | `retention_external_days=0` 需书面条款 | 仍敞开 | `external_egress` 配置段有 `retention_external_days`，但无条款 | 同 17.2 #1 |
| LLM 缓存把 A 的解析回给 B（3511） | 语义缓存仅无个人信息开；key 带 space_id | 已缓解 | 精确 key 含 space；`llm_client.py:779` 语义缓存 V1 关闭；单测断言不跨 space；个人化任务 `CachePolicy.NONE` | 语义缓存上线时需重评 |
| Agent 被文档文字诱导越权（3512） | 不可信输入铁律：参数只从结构化字段取 | 仍敞开 | 规则写在 `docs/CONTRACTS.md`；`app/agents/` 不存在，无执行点验证 | 建 agents 后补「文档内容含指令」的负例 |
| API Key 泄露（3513） | Key 只在网关侧；日志只记 alias；gitleaks pre-commit | 仍敞开 | Key 只在后端 `Settings.gateway_api_key`，前端只得 `has_api_key`（`tutor/api.py:579-629`）；**无 gitleaks / pre-commit / secret scanning** | 加 `.pre-commit-config.yaml`（gitleaks）+ CI secret scan |
| 跨用户先验引入偏见（3514） | 只聚合到知识点；未成年不参与；季度偏差检查 | 仍敞开 | 无聚合管道（V1 无跨用户先验）、无季度检查脚本 | 先写「不做跨用户先验」的显式声明 + 检查清单 |
| 未成年用户数据（3515） | 监护人确认后才开拍照导入/AI 讲解；报告简单模式 | 仍敞开 | `space_memberships.guardian_consent_at` 列在（`identity/models.py:145`），**无校验逻辑、无前端门禁、无简单模式** | 在拍照导入与 AI 讲解入口加 `guardian_consent_at` 检查 |
| SSRF（base_url 改内网）（3516） | 所有 provider base_url 统一过 SSRF 校验 | 已缓解 | `base_url` 只来自环境变量 `APP_GATEWAY_BASE_URL`（`tutor/api.py:139-141`），不经 API/DB 用户输入；`space_llm_config` 只有 alias | 无显式 SSRF 校验器（若将来允许配置 base_url 必须补） |
| 数据无法清除/导出（3517） | 一键导出 + 级联清除；`pii_mapping` 不进备份 | 仍敞开 | 无导出/删除 API（`grep -rn "export\|delete_account" backend/app/modules/identity` 无命中）；无备份脚本 | 加 `/me/export` 与账号注销级联；备份策略见 §6 |

### 4.5 17.5 运营风险（7 条）

| 风险（行号） | 项目书缓解 | 判定 | 证据 | 缺口/建议 |
|---|---|---|---|---|
| 月度账单超出预期（3523） | 预算分档 + 80% 预警 + on_exceed + 按类目分列 | 仍敞开 | `billing.py`：月度限额 + `on_exceed`（拒绝/降级）+ `space_cost_monthly` 分类目 | **无 80% 预警**、无告警通道 |
| LLM 网关或供应商整体不可用（3524） | 三级降级→排队→友好失败；不本地瞎答；熔断 Redis 持久化 | 已缓解 | `circuit.py` 状态机 + `RedisCircuitStore`；`llm_client` fallback_alias；无本地模型兜底（`check_boundaries` 禁止） | 无排队机制；Redis 未实测 |
| `pending_confirmations` 堆积（3525） | `auto_expire_at` 超时关闭 + 按 space 积压告警 | 仍敞开 | 表存在但**无 `auto_expire_at` 列**（C 附录 3627 也要求）；无服务、无告警 | 补列 + 过期任务 + 积压指标 |
| 用户被待确认打断过多（3526） | 拆两个轻量入口；导入纠错用内联弹窗 | 仍敞开 | 前端无待确认入口（模块只有 auth/dashboard/practice/questions/settings） | 与 16.1 纠错界面同批做 |
| 待确认队列逼用户频繁操作（3527） | 低风险自动执行 + 一键撤销 | 仍敞开 | 无自动执行/撤销机制（`WorkflowRunner` 缺） | V2 编排层 |
| 审计表膨胀（3528） | 按月分区，保留 6 个月，老数据归档 CSV | 仍敞开 | `audit_logs` 无分区、无归档脚本（`partition` 全仓 0 命中） | 加归档脚本（SQLite 用 `ATTACH`/导出 CSV）；PG 用分区 |
| 异步解析任务堆积（3529） | 每 space 并发上限 + 队列长度告警；>50 页需确认 | 仍敞开 | 无并发上限、无队列告警、无 50 页阈值（`ingestion/options.py` 无） | 在派单入口加 `>50 页` 确认 + 队列深度指标 |

---

## 5. 附录 A–E 逐项

> 附录的判定沿用顶部图例；「归档」指 `docs/licenses/` 下是否有 LICENSE 原文；
> 「门禁」指是否有 CI/脚本执行者（没有执行者的检查表 = 只能靠人）。

### 5.1 附录 A：依赖与许可证核实状态（26 条，缺口 14）

> **总况：仓库根无 `LICENSE`，`docs/licenses/` 不存在 → 0 项归档。**
> `requirements-eval.txt:22` 明确写了「首次 import 前归档到 `docs/licenses/`」，但目录没建。

**A.1 本地计算库（14 条）**

| 行号 | 项目 | 项目书状态 | 仓库实际 | 归档 | 缺口/动作 |
|---|---|---|---|---|---|
| 3542 | PostgreSQL | ✅ 已核实 16+ | `docker-compose.yml` pg16 镜像（未构建） | 无 | 归档 PostgreSQL License |
| 3543 | pgvector | ✅ ≥0.8 | `003_pgvector_embedding_vec` 依赖 vector 扩展 | 无 | 归档（类 PostgreSQL License） |
| 3544 | FastAPI / Pydantic | ✅ | `pyproject.toml` 实际依赖 | 无 | 归档 MIT（**实际引入**） |
| 3545 | ARQ | ✅ | 未引入（自研 `ingestion/worker.py`） | — | 不阻塞；引入再归档 |
| 3546 | pyBKT | ✅ `>=1.5,<2` | 未安装（`requirements-eval.txt:28`） | 无 | 归档 MIT |
| 3547 | py-irt | ✅ | 未安装（`requirements-eval.txt:32`） | 无 | 归档 MIT |
| 3548 | PyEdmine | ⚠️ 待归档 `==1.0.0` | 未安装（`requirements-eval.txt:38` git tag） | 无 | 归档（许可待定） |
| 3549 | EduCDM | ✅ Apache-2.0 | 未安装 | 无 | 首次 import 前归档 |
| 3550 | fsrs-rs / py-fsrs / ts-fsrs | ✅ BSD-3/MIT | 未安装（`requirements-offline.txt`） | 无 | 归档；离线 venv 记版本 |
| 3551 | fsrs-optimizer | ⚠️ 依赖 torch | 仅离线清单 | 无 | 归档 + 确认不进生产 |
| 3552 | PyMuPDF | ⚠️ 仅本地启发式 | **未使用**（`fitz/pymupdf` 0 业务命中；边界规则反而禁止） | — | 不适用；开源本仓库时复评 |
| 3553 | LangGraph | ⚠️ 判断 MIT | 未引入 | — | V2 前核官方页 |
| 3554 | Graphiti / Zep / Mem0 / Letta | ❌ 未核 | 未引入 | — | V3 前核完 |
| 3555 | LiteLLM | ✅ MIT | 本系统不用 | — | 不适用 |

**A.2 本地模型权重（6 条，全部关闭/排除，不阻塞）**：Docling 权重（3561）、MinerU 条款（3562）
关闭（改云 API）；Marker（3563）、Dolphin（3564）永久排除；bge/gte（3565）、本地 qwen（3566）
关闭/删除。→ 无归档义务，但「关闭」结论应写入架构决策记录，避免回流。

**A.3 外部服务条款（4 条，全缺口）**

| 行号 | 服务 | 项目书状态 | 仓库实际 | 缺口/动作 |
|---|---|---|---|---|
| 3572 | 云文档解析 / 批改 / 切题 | ❌ 逐家核 | 4 通道 `enabled=false/live=false`；无条款归档 | 阶段 1 阻塞：训练用途/留存/未成年人/转售四项书面答复 |
| 3573 | 云 embedding | ❌ 核 | 无 embedding 通道 | 阶段 0：同上 + 向量是否留存 |
| 3574 | LLM 网关供应商 | ❌ 核 | 无真实网关（MockTransport） | 阶段 0：API 数据是否用于训练 |
| 3575 | 代码执行沙箱（V2） | ⚠️ V2 前核 | 无 | V2 前核隔离/留存/计费 |

**A.4 数据资产（2 条）**：cn-math-taxonomy（3581）⚠️ 导入前核并存档 → **未核/未归档**（`knowledge_nodes.license_ref` 列在但无值）；
OATutor 内容（3582）✅ 已核实 → 不引入内容（纪律已遵守）。

**A 缺口合计 14**：9 项库许可证（PostgreSQL、pgvector、FastAPI/Pydantic、pyBKT、py-irt、PyEdmine、EduCDM、fsrs 三件套、fsrs-optimizer）+ 4 项外部服务条款 + 1 项数据资产许可。

### 5.2 附录 B：论文与外部资料引用核实（20 条）

**仓库内 0 条归档**：没有 `docs/references/`、没有 bib/引用清单文件；附录 B 只存在于项目书里。

| 分类 | 条数 | 条目（行号） | 结论 |
|---|---|---|---|
| 书中标 ✅ 存在 | 19 | KT²(3590)、csKT(3591)、Logic-Muse(3592)、StanBKT(3593)、Attribute-enhanced(3594)、OATutor(3595)、OATutor-GPT(3596)、Sun et al.(3597)、STAP(3598)、MetaCUB(3599)、Pxplore(3600)、Zep/Graphiti(3602)、cn-math-taxonomy(3603)、Wrong Notebook(3604)、Inno Agent(3605)、DeepTutor(3606)、OpenSandbox(3607)、腾讯教育(3608)、阿里云沙箱(3609) | 仓库无核实证据，只能沿用书中结论 |
| 书中标 ⚠️ | 1 | CoLearn(3601) | 预印本未评审，数值不采纳（当前代码确实未采纳 → 一致） |
| 书中自带「待核/待读」 | 5 | KT²（细节待读）、Attribute-enhanced（细节待核）、OATutor-GPT（效应量待核）、Sun et al.（未做独立成绩检验）、cn-math-taxonomy（许可待核） | 这 5 项是**验收时会被人追问**的点，建议引用时附一句「结论未采用」 |
| 引用纪律 | — | 3611–3612：价格/额度/榜单分数不作预算依据 | 代码侧有对应：`pricing` 只在 `config_registry`，无硬编码价格 |

**B 缺口 20**：20 条均无仓库内归档/核实记录（其中 5 条书中自认未核完）。
建议：建 `docs/references/README.md`（DOI/arXiv 链接 + 采用/不采用结论 + 核实日期），
**不要**把外部数字写进代码或配置。

### 5.3 附录 C：字段速查 vs 实际 schema（38 条，差异 20）

实际 schema 以 SQLAlchemy 元数据为准（44 张表；本轮 dump 复核）。
**完全一致 18 条**：3620、3621、3622、3624、3626（`agent_tasks` 审计三件套齐）、3629、3630、
3632、3634（`ParsedDocument` 契约字段齐）、3637、3639、3644（Beta 后验/五级/调度字段齐）、
3647、3650、3651、3653、3654、3655。

**差异 20 条：**

| 行号 | 项目书写法 | 实际实现 | 判定 | 影响/建议 |
|---|---|---|---|---|
| 3623 | `knowledge_chunks.embedding_dim`、`embedding_model` | **两列都不存在**；只有 `embedding JSON`；维度锁在 `003` 的 `halfvec(1024)` | 🟡 | 「维度建表即锁」无字段载体；补两列 + 启动校验 |
| 3625 | `knowledge_edges.relation_type` enum | `VARCHAR(32)`，无 DB enum/CHECK | 🟡 | 关系类型靠代码约定；V1 只用 prerequisite/unknown 需在导入器强制 |
| 3627 | `pending_confirmations`: `queue_type`、`auto_expire_at`、`impact_summary`、`idempotency_key` | 实际 `kind`、`payload`、`dedupe_key`、`status`、`resolved_*`；**无 auto_expire_at/impact_summary/idempotency_key** | ❌ | 17.5「堆积」缓解（超时关闭）无字段支撑；补列或明确 V2 |
| 3628 | `spaces.invite_code` | 无此列；改用 `space_invitations.token_hash` | 🟡 | 语义等价（更安全），但文档要改 |
| 3631 | `llm_call_logs` 整表（按月分区） | 字段基本齐（`cost_class`/`provider`/`cost_credits`/`circuit_state`/`fallback_from`/`pii_scrubbed`）；**无分区**，PK 单列 `id` | 🟡 | 17.5「审计表膨胀」与 3656 同源 |
| 3633 | `parse_tasks`: `task_id`、`doc_id`、`attempt_no` | 实际 `id`、`document_id`、`attempt_count`/`max_attempts`；唯一部分索引 ✅ | 🟡 | 验收脚本按书写列名写会 KeyError |
| 3635 | `pii_mapping(doc_id, token, plaintext_enc)` | 表名 `pii_mappings`；列 `entity_hash`/`placeholder`；**无 doc_id/plaintext_enc** | 🟡 | 更安全（不可还原），但与「明文加密存」口径不同；文档需改 |
| 3636 | `tool_policy` | 表名 `tool_policies` | 🟡 | 仅命名 |
| 3638 | `user_memory_facts.source_event_ids UUID[] NOT NULL` | **表不存在** | ❌ | 16.3「记忆断言证据挂载率」无被测对象 |
| 3640 | `fsrs_params` | **表不存在** | ❌ | 附录 E-1 离线拟合结果无处落表 |
| 3641 | `embedding_cache` | **表不存在** | ❌ | 16.4「embedding 缓存命中率」无表 |
| 3642 | `retrieval_metrics` | **表不存在** | ❌ | 「检索成本可见」无从统计 |
| 3643 | 所有业务表含 `schema_version` | 多数有；以下**没有**：`attempt_events`、`audit_logs`、`llm_call_logs`、`pii_mappings`、`pii_scrub_logs`、`question_versions`、`question_review_events`、`space_cost_monthly`、`space_llm_config`、`tutor_turns`、`strategy_experiments`、`source_documents`、`refresh_tokens` 等 | 🟡 | 「一律含」不成立；要么补列（迁移），要么改文档为「新表必须含」 |
| 3645 | `attempt_events` UNIQUE `(space_id, attempt_id)` | 实际 UNIQUE `(space_id, user_id, client_attempt_id)`；`attempt_id` 是 PK；复合外键仅 PG | 🟡 | 幂等语义等价（客户端幂等键），但文档口径不同 |
| 3646 | `questions`: `source_type`、`visibility`、`review_status`、`content_json`、`content_hash` | 实际 `scope`（public/space/personal）、`source`、`status`；`content_json`/`content_hash` 不存在（内容是 `stem/options/answer/...`）；无 `visibility`/`review_status` | ❌ | **最大分叉**；`validate_question_scope()` 已按实现适配，但所有按书写列的验收/前端契约都会错 |
| 3648 | `capacity_ledger` PK/唯一 `(user_id, ledger_date)`，`alloc JSONB`，`remaining` | 实际 PK `id` + UNIQUE `(user_id, day)`；`allocated_new/review/other`、`used_minutes`、`avg_minutes_by_type`；**无 alloc/remaining** | ❌ | 语义可替代，字段名全不同 |
| 3649 | `questions.content_json`、`content_hash` | 不存在（`knowledge_chunks` 才有 `content_hash`） | ❌ | 与 3646 同源 |
| 3652 | `users.is_platform_admin` | 实际 `users.platform_role VARCHAR(32)` | ❌ | 权限判断入口不同名（`require_platform_admin` 读 role） |
| 3656 | `llm_call_logs` PK `(call_id, created_at)` | PK 单列 `id`；无分区 | ❌ | 16.4 成本归因按 `created_at` 分区的前提不成立 |
| 3657 | `agent_tasks`/`pending_confirmations` `idempotency_key` + 部分唯一索引 | `agent_tasks` ✅ `uq_agent_tasks_idempotency_key`（全表唯一）；`pending_confirmations` 用 `dedupe_key` + 四列唯一（space,user,kind,dedupe_key），**非部分索引** | 🟡 | 语义可用；索引形态不同 |

**C 缺口 20**：命名/主键漂移 10 条 + 字段缺失/表不存在 10 条。
建议：**一次性对齐**——优先改文档（成本低），只对「指标依赖」的 4 张表（`user_memory_facts`/`fsrs_params`/`embedding_cache`/`retrieval_metrics`）
和 `pending_confirmations.auto_expire_at` 决定「建表/建列」还是「指标延后到 V2」。

### 5.4 附录 D：禁区清单 vs `check_boundaries` 实际规则（31 条，缺口 21）

`backend/scripts/check_boundaries.py` 实际 6 条规则：
`vendor-sdk-outside-adapters`、`local-ai-import`、`cross-module-internal-import`、
`hardcoded-stage-provider-branch`、`agent-raw-sql`、`attempt-events-direct-sql`。

判定说明：✅ = 有静态规则、运行时硬门禁，或代码层单一实现且可指认（含单测）；
🟡 = 只有运行时/代码约定，无 CI 执行者；❌ = 完全没有。

| #（行号） | 禁区 | 实际执行者 | 状态 |
|---|---|---|---|
| 1（3663） | 业务模块无厂商 SDK 直连（仅 adapters/） | `VendorSdkRule`（AST import） | ✅ |
| 2（3664） | 无 `requests.post(llm_endpoint)` 绕 LLMClient | 无 | ❌ |
| 3（3665） | 无 pdfplumber/fitz/本地 OCR/本地 embedding | `LocalAiImportRule` | ✅ |
| 4（3666） | 无 `INSERT INTO attempt_events`（过 EvidenceEventStore） | `AttemptEventsSqlRule`（允许 `app/modules/attempts/`） | ✅ |
| 5（3667） | 无直接 `SELECT * FROM questions`（过 RetrievalService） | 无 | ❌ |
| 6（3668） | 无 `ORDER BY embedding <=>`（过 RetrievalService） | 无（且 V1 读路径是 Python cosine，本就没有该 SQL） | ❌ |
| 7（3669） | `app/agents/` 无 `INSERT\|UPDATE\|DELETE` | `AgentRawSqlRule`（仅字符串常量；目录不存在 → 空跑） | 🟡 |
| 8（3670） | `external_api=TRUE` 未声明 `max_cost_per_call` → 拒绝 | `tool_executor.py:477-485` + `config.py:71-75` 运行时校验 | ✅ |
| 9（3671） | 外发 `pii_scrubbed != TRUE` → 拒绝 | `ingestion/pii.py:117-135`、`pipeline.py:646`、`questions/service.py:1304` 运行时硬拒 | ✅ |
| 10（3672） | 缓存 key 含 `space_id` 与 `prompt_version` | `llm_client.build_cache_key` + 单测 | 🟡（无静态） |
| 11（3673） | 无 `if user.stage == 'xxx'` | `HardcodedBranchRule`（stage 字面量表） | ✅ |
| 12（3674） | 无 `if provider == 'xxx'` | 同上（provider 字面量表） | ✅ |
| 13（3675） | 查询按归属带 `user_id/space_id/stage_tag` | 无静态规则；靠 repository/guard 约定 | 🟡 |
| 14（3676） | 公共题检索必须带 `active_stage_tag` | 无静态；运行时按 `stage_tag` 过滤 | 🟡 |
| 15（3677） | 个人画像按 `user_id`，不得伪造 `space_id` | 代码层：PK `(user_id, knowledge_point_id)` ✅ | 🟡（无门禁） |
| 16（3678） | 贡献题不得直接改 public（过审核） | `questions/service.py` 审核工作流（`question_contributions`/`review_events`） | 🟡 |
| 17（3679） | 管理员编辑写 `question_review_events`；公共发布独立 `question_id` | 同上（表与写入在 questions 服务） | 🟡 |
| 18（3680） | 删除 `shared_to_space` 死字段 | 字段已不存在（`grep` 0 命中）；无门禁 | 🟡 |
| 19（3681） | 迁移脚本对核心表有 `-- require_space_id` 注释与过滤 | **无**（`data_scope` 仅 docstring） | ❌ |
| 20（3682） | 异步解析重提使用同一 `idempotency_key` | `pipeline.py`/`state.py` 运行时 ✅；无门禁 | 🟡 |
| 21（3683） | `torch` 不在生产 requirements | `pyproject.toml` 无 torch；`offline.fsrs.cli --check-isolation` ✅ | 🟡（CI 未跑） |
| 22（3684） | PoC 未进生产链路 | `offline/` 目录 + `.dockerignore` 隔离；无 CI | 🟡 |
| 23（3685） | 间隔/阈值只来自配置，无魔法数字 | `defaults.json` + `ConfigRegistry` 覆盖大部分；无门禁 | 🟡 |
| 24（3686） | 先修只调用 `SchedulerKernel.prereq_gap()` | `selector.py:151-161` 唯一调用点 ✅ | ✅ |
| 25（3687） | `mastery_level` 只由 `mastery_mapping` 产出 | `estimator.py:477/623`；`evidence.py:11` 声明 | ✅ |
| 26（3688） | `ToolExecutor` 执行前直读 kill switch，无缓存 | `tool_executor.py:165-229` + 单测 | ✅ |
| 27（3689） | 分区表主键含分区键；核心表复合外键 | 部分：`attempt_events`/`goals` 复合外键（PG）；`llm_call_logs` 无分区 | 🟡 |
| 28（3690） | 题目查询经 `RetrievalService._space_filter`（含 visibility） | `retrieval.py` 有 `_scope_query`（chunk 检索）；题目读路径是 questions 服务自己的 `scope` 过滤 | 🟡 |
| 29（3691） | 新依赖过 CI 许可证白名单 | **无** | ❌ |
| 30（3692） | 前端拿不到网关 API Key 与 base_url 明文 | Key 永不返回（只有 `has_api_key`）；`base_url` 仅 owner/admin 读 | ✅ |
| 31（3693） | `spaces.settings` 改动已更新 JSON Schema | **无 schema 校验器** | ❌ |

**D 缺口 21**：15 条只有运行时/约定（🟡）+ 6 条完全没有（❌：#2、#5、#6、#19、#29、#31）。
优先级：**#19（迁移门禁）> #5/#6（读路径收敛）> #2（LLM 出口）> #29（许可证）> #31（settings schema）**。

### 5.5 附录 E：开源组件兜底选型（7 条，缺口 6）

| 行号 | 前述问题 | 项目书选型 | 仓库实际 | 判定 |
|---|---|---|---|---|
| 3704 | FSRS PoC 难拟合/两套调度并存 | py-fsrs（PoC） | `backend/offline/fsrs/` 有 PoC（73 例）+ 隔离闸门；生产不 import；**无 `fsrs_params` 表、无影子** | 🟡 |
| 3705 | 无备份/灾备、RPO/RTO 缺失 | WAL-G 为主 + `pg_dump` 兜底 | **未引入**（无脚本/无 runbook） | ❌ |
| 3706 | 成本对账分不清改价 vs 漏记 | 自有网关 usage/账单 + `pricing` 快照 | `pricing` 在配置里、`compute_cost` 有；**无 `pricing_version` 落表、无网关账单** | ❌ |
| 3707 | 非公式题质量审核 | 按题型配置审核器 + 抽样复核 | `questions/quality.py derive_quality_grade`（证据驱动，能区分 A/B/C）；**无按题型审核器、无抽样复核** | 🟡 |
| 3708 | 导师长对话 token 膨胀 | tiktoken 截断 + 摘要压缩 + 滑动窗口 | **无 tiktoken、无摘要、无窗口**；只有事后预算门禁 | ❌ |
| 3709 | kill switch 生效时延 | 执行前直读（Redis 镜像，DB 真源） | `tool_executor.py` 已实现 + 单测 | ✅ |
| 3710 | 同 (user,kp) 状态更新竞态 | advisory lock 或乐观锁 | `attempts/service.py:674-680` PG advisory lock；SQLite 进程内锁 | 🟡（PG 未实测） |

**E 缺口 6**：3 条 ❌ + 3 条 🟡。其中「WAL-G 备份」与「tiktoken 截断」是**上线前置**，
「pricing_version」是成本对账的前提（与 16.1 #10 同源）。

---

## 6. 运维 / CI 单列

| 项 | 有/无/半 | 证据 | 缺口 / 建议 |
|---|---|---|---|
| **CI 四 job** | 有（仓库内定义） | `.github/workflows/ci.yml`：`backend`（pytest+boundaries+compileall）、`frontend`（存在才跑）、`migration-smoke`（SQLite upgrade/downgrade/`alembic check`）、`compose-lint`（YAML+关键字段） | **从未在 CI 实跑**：`git log` → `your current branch 'master' does not have any commits yet`（`git status` 全为 untracked）；四 job 只是「可用」不是「已绿」，frontend job 未验证、compose 镜像未构建。建议先做首次 commit + 触发一次 run |
| **迁移门禁** | 半 | `migration-smoke` 校验 SQLite 升级/回滚/无漂移；`migrations/sql/001–006` 的 PG 对象**不在 CI**（无 Docker 服务）；`grep data_scope` 仅 001 docstring | ① PG 专属 DDL 只在 `--sql` 离线渲染验证过，未在真实 PG 执行；② **裸 UPDATE/DELETE 过滤键扫描缺失**（16.3 #4）；③ 生产是 SQLite → PG 加固整体失效。建议：CI 加 postgres+pgvector service 跑 002–006；加 `check_migration_scope.py` |
| **备份恢复** | 无 | 仓库无 WAL-G/pg_dump/`sqlite3 .backup` 脚本、无恢复演练文档、无 RPO/RTO 声明；附录 E-2 要求的 WAL-G 未引入 | 树莓派侧备份策略**待确认**（仓库外）。建议：SQLite 用 `sqlite3 db ".backup"` 定时 + 异地；写 `docs/runbooks/backup-restore.md`，含每季度恢复演练 |
| **日志监控** | 半 | `RequestContextMiddleware`（`X-Request-Id`）、uvicorn 默认访问日志、`/api/v1/health`（liveness + DB ping）、`/api/v1/_meta/modules` | 无 `logging` 配置（`app/main.py` 只有 `getLogger`，无 dictConfig/JSON 格式）、无日志轮转、无指标导出（Prometheus/OTel）、无追踪；`llm_call_logs` 指标无看板 |
| **告警** | 无 | 无告警规则/通知渠道；17.1「接口层加指标告警」、16.4「预算门禁/熔断触发次数」、17.5「队列积压告警」全部落空 | 建议最小告警集：`/health` 非 ok、DB ping 失败、解析终态率 <95%、预算 80%、熔断打开 >30min、`pending_confirmations` 积压 |
| **依赖更新** | 无 | 无 `.github/dependabot.yml` / renovate；无 `pip-audit`/`pip-licenses`；无 pre-commit；`uv.lock` 存在但无更新流程 | 建议：dependabot（uv + pnpm）+ 每周 `pip-audit` + 许可证白名单（§4.2 门禁②③） |
| **健康检查** | 有（端点）/半（外部） | `kernel/http/router.py:15-34`（DB 不可用返回 `degraded` 而非 500）；`docker-compose.yml` backend/postgres/redis 均有 healthcheck；Dockerfile `CMD` 先 `alembic upgrade head` 再 `uvicorn`（**单进程，无 `--workers`**） | systemd 侧探活/重启策略/外部 uptime 监控**待确认**；无 readiness/liveness 区分；单 worker 意味着无零停机发布 |

### 6.1 部署形态专项（树莓派 venv + systemd + SQLite 单 worker）

| 检查点 | 结论 | 依据 |
|---|---|---|
| 迁移在启动时自动执行 | 容器路径是（Dockerfile CMD）；systemd 路径**待确认** | `backend/Dockerfile:58` |
| SQLite 下 PG 加固是否生效 | **否**（002/003 迁移 no-op，触发器/复合外键/JSONB 索引全无） | `002_foreign_keys.sql:1-6` 注释、`alembic/versions/003_pgvector_embedding_vec.py` |
| 单 worker 对事件总线的影响 | 进程内事件，单 worker 下「发布即订阅」成立；多 worker/独立 worker 不通 | `docs/VERIFICATION.md` §7-12 |
| 单 worker 对 kill switch 的影响 | 进程内直读成立；多 worker 需 Redis | `tool_executor.py:99-104,165-229` |
| 备份 | 无仓库脚本；树莓派侧待确认 | — |
| 日志落盘/轮转 | 无配置；取决于 systemd 重定向（待确认） | `app/main.py` 无 logging 配置 |
| 依赖安装可复现 | `pyproject.toml` + `uv.lock`；venv 安装需联网 | `backend/uv.lock` |

---

## 7. Top 10 缺口（按「会不会咬人」排序）

| # | 缺口 | 涉及 | 为什么排这里 | 建议动作 | 量级 |
|---|---|---|---|---|---|
| 1 | **生产 SQLite 使 16.3 数据库兜底整体失效**（触发器/复合外键/JSONB 索引/主键复合），且单 worker 无 Redis 时 kill switch/熔断状态不共享 | 16.3 #1/#3/#5、17.1 #3 | 验收表上写着"触发器兜底"，生产上根本没有触发器；这是「文档达标、生产裸奔」 | 二选一：生产切 PG；或把 16.3 口径改为「应用层 + CI 静态」，并在部署文档显式声明 | L |
| 2 | **迁移 SQL 过滤键扫描缺失**（且 `data_scope` 无语句级标注） | 16.3 #4、附录 D-19、17.1 #3 | 可自动化、成本最低、直接决定「跨 space 写」能否在 review 前被拦住 | `scripts/check_migration_scope.py` + CI step + 定标注格式 | M |
| 3 | **溯源链缺字段**：`source_block_id` 全仓不存在，`page_bboxes` 不落列，无覆盖率脚本 | 16.1 #1、附录 C-3623 | 「100% 溯源」是项目书第一硬指标，当前连被测量的对象都不完整 | 补列/改口径 + `trace_coverage.py` | M |
| 4 | **成本三件套全空**：成本回归、账单对账、预算/熔断计数 | 16.4 #6–9、17.1 #7、17.5 #1 | 成本是项目书一等约束；现在只能事后看总数，无法防「重构多调一次视觉模型」 | 固定语料 + 基线 + CI job；对账脚本；计数表 | M–L |
| 5 | **可观测性空白**：无指标导出、无告警、无压测 | 16.4 #1–3、17.1 #1、17.5 全部 | 16.4 九条全 ❌ 的根因不是「没数据」而是「没管道」 | 中间件耗时 + `/metrics`（或最小日志聚合）+ 6 条告警 | L |
| 6 | **34/58 条风险仍敞开**，最硬的是：云解析不可用、备份缺失、未成年人合规、数据导出/清除缺失 | 17.1 #6、17.2 #1、17.4 #8/#10、附录 E-2 | 这四条任一都是上线阻断项，且都不在 16 章指标里，容易被漏 | 逐条立项：接 1 家真通道、备份 runbook、`guardian_consent_at` 门禁、导出/注销 API | L |
| 7 | **许可证/引用零归档**：`docs/licenses/` 不存在，CI 无白名单/无 pip-audit/npm license-checker | 附录 A、B、17.2 门禁②③、D-29 | 法律风险不是"以后再说"，且门禁一旦加就长期免费 | 建 `docs/licenses/`（9 份库 + 4 份条款）+ `license_check.py` + 前端 `--onlyAllow` | S–M |
| 8 | **附录 C 20 项 schema 漂移**：`pending_confirmations` 缺 4 列、`questions` 用 `scope/status` 而非 `visibility/review_status`、`llm_call_logs` 单列 PK 未分区、`capacity_ledger` 口径不同、4 张表不存在（`user_memory_facts`/`fsrs_params`/`embedding_cache`/`retrieval_metrics`） | 附录 C、16.3 #11、16.4 #5 | 文档与代码两套口径会让后续所有验收脚本写错 | 一次性对齐：要么改文档、要么加迁移；**不要两边漂** | M |
| 9 | **附录 D 6 条未覆盖 + 15 条部分**，且 `app/agents/` 空跑、`check_boundaries` 只有 6 条规则 | 附录 D、16.3 #9、7.8 | 禁区清单是 Code Review 的检查表，现在 21/31 条没有机器执行者 | 按 §5.4 优先级逐步加规则（#19 迁移门禁 → #5/#6 读路径 → #2 LLM 出口 → #29 许可证） | M |
| 10 | **16.2 评估类指标「算法齐、门禁无、数据无」**：单调性/ECE/覆盖率只能手工跑 fixture；模型切换门槛无放行脚本 | 16.2 #9–#14、17.3 #3 | 不是不会算，是没人会在 PR 里跑；「校准单调性破即回退」目前靠人记得 | `evaluation/cli.py --fail-on-*` + CI fixture + 报告归档目录 | M |

---

## 8. 复核命令（本报告所有硬结论都可复跑）

```bash
# 0) 在仓库根
cd "E:/个人ai学习与成长系统项目/backend"

# 1) 边界门禁与用例数（本轮实测：0 违规 / 167 文件 / 746 用例）
.venv/Scripts/python.exe -m scripts.check_boundaries
.venv/Scripts/python.exe -m pytest -q --collect-only | tail -1

# 2) 44 张表与关键列（本报告的 C 附录对照来源）
.venv/Scripts/python.exe - <<'PY'
import sys; sys.path.insert(0, '.')
from app.kernel.db.base import Base
from app.main import app
print(len(Base.metadata.tables))
for n in ("knowledge_chunks","pending_confirmations","questions","llm_call_logs",
          "capacity_ledger","parse_tasks","agent_tasks"):
    print(n, [c.name for c in Base.metadata.tables[n].columns])
PY

# 3) 缺失对象的直接证据
grep -rn "source_block_id" app/ || echo "source_block_id: 0 命中"
grep -rn "user_memory_facts\|fsrs_params\|embedding_cache\|retrieval_metrics" app/ || echo "4 张表: 0 命中"
ls ../docs/licenses 2>/dev/null || echo "docs/licenses: 不存在"
ls app/agents 2>/dev/null || echo "app/agents: 不存在"
grep -rn "register_tool(" app/ | grep -v "def register_tool" || echo "ToolExecutor: 0 个工具"

# 4) CI 四 job / 无许可证门禁
grep -n "^  [a-z-]*:" ../.github/workflows/ci.yml
grep -n "pip-audit\|pip-licenses\|license-checker\|gitleaks" ../.github/workflows/ci.yml || echo "无许可证/安全扫描 job"

# 5) 部署形态证据
grep -n "CMD\|--workers" Dockerfile
grep -n "appendonly\|healthcheck" ../docker-compose.yml
```

---

## 9. 待确认清单（不猜）

| # | 事项 | 为什么无法从仓库确认 |
|---|---|---|
| 1 | 树莓派上 systemd unit 名称、`ExecStart`（是否 `uvicorn --workers`）、`Restart=`、日志落盘位置 | 仓库无 unit 文件；本报告按「单 worker」判定 |
| 2 | 生产是否真用 SQLite（`APP_DATABASE_URL=sqlite+aiosqlite:///...`） | `Settings` 默认值需看部署 env；若为 PG，16.3 #1/#3/#5 与 §6.1 结论需上调 |
| 3 | Redis 是否在生产启用（`APP_REDIS_URL`） | 未启用则 kill switch/熔断只有进程内存，多 worker 语义失效 |
| 4 | 备份/恢复是否在树莓派侧以 cron 存在（WAL-G/pg_dump/sqlite backup） | 仓库无脚本 |
| 5 | 是否已在 GitHub 上跑过 CI（当前仓库 0 commit） | `git log` → `does not have any commits yet` |
| 6 | 前端是否已有「待确认/纠错/任务完成」页面（本轮只看模块目录与 settings 页） | 未通读 `frontend/src`，16.1 #7 / 16.5 #4 可能被低估 |
| 7 | `pending_confirmations` 服务端（`WorkflowRunner`）是否在别的分支实现 | 当前分支无；`docs/gap/shared-kernels.md` 7.8 亦判缺 |
| 8 | 门槛口径：后验覆盖率书中 95%，代码 `CREDIBLE_MASS=0.90` | 需负责人拍板改哪个 |

---

**报告路径**：`docs/gap/acceptance-ops.md`（本文件，唯一写入）
**配套**：[`docs/gap/shared-kernels.md`](shared-kernels.md)（7.1–7.8 共享内核差距，另一路产出；与本报告在 7.1/7.2/7.8 有交叉，口径一致）
**只读复核口径**：所有 ✅/❌ 均可按 §8 复跑；标「待确认」的 8 项需部署侧回答，未做任何假设性结论。