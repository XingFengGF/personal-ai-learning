# 只读合规审计：第 13–17 章与附录 A–E（Wave2 重新核验）

- 审计日期：2026-12-05
- 审计对象：`E:\个人ai学习与成长系统项目`（后端 `backend/`，前端 `frontend/`，CI/部署 `deploy/`、`.github/`）
- 对照基准：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`
  - 13 章 2892–3101，14 章 3102–3189，15 章 3190–3307，16 章 3308–3429，17 章 3430–3532，附录 A–E 3533–3714
- 条目清单来源：`docs/gap/open-source-orchestration.md`（115 条）、`docs/gap/platform-ops.md`（352 条，含运维/CI/部署）、
  `docs/gap/acceptance-ops.md`（16 章 57 条 / 17 章 58 条 / 附录 122 条）。**去重后按当前工作树重新取证**。
- 只读声明：本轮**未改动任何代码/配置/测试**，唯一写入文件为本文件；未启动服务、未联网、未安装包。
  命令均为离线可复跑（见 §0 与文末复跑清单）。
- 输入路径更正两处：`backend/app/offline` **不存在**，离线侧代码在 `backend/offline/`（FSRS 14 文件）；
  仓库根**没有** `requirements-*.txt`，在 `backend/requirements-eval.txt`、`backend/requirements-offline.txt`。

### 判定口径（全篇统一）

| 标记 | 含义 |
|---|---|
| ✅ | 机制 + 可复跑证据（脚本/门禁/单测/DDL 约束）都在，当前状态可复核 |
| 🟡 | 机制在但只到「代码/单测/结构」，缺端到端验证、真实外部依赖或统计出口 |
| ❌ | 代码、脚本、表、埋点或门禁**不存在**（V1 应做） |
| ❌(V2)/❌(V3) | 项目书明确排到 V2 / V3，不计入 V1 缺口 |
| 无数据 | 指标依赖真实用户或人工抽检，当前无样本且仓库无采集脚本 |
| **可自动化** | 只在**脚本/数据源真实存在**时使用（16 章表内标注），否则写「不可自动化（缺 X）」 |

---

## 0. 复核环境与实测输出

以下 6 条命令本轮**全部实跑**（`backend/.venv/Scripts/python.exe`，Python 3.12.10）：

```
$ python -m scripts.verify --skip-pytest
[PASS] boundaries   OK: 0 boundary violations (234 files checked)
[PASS] module_load  15 个模块加载成功
[PASS] migration    61 张表（含 alembic_version）
[PASS] seed         knowledge seed 幂等写入成功
总计 5 步：通过 4，失败 0，跳过 1 → 结果：PASS

$ python -m scripts.check_boundaries
OK: 0 boundary violations (234 files checked)          # 12 条 AST 规则 + migration-write-scope 门禁

$ python -m scripts.license_check
license gate: 22 dependencies checked - inventory docs/licenses/inventory.json
PASS: all licenses within allowlist (Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, MIT, MIT-0, PSF)

$ python -m alembic heads
005_wave2_modules (head)                               # 单头，5 个 revision：…→002→003→004→005

$ python -m pytest --collect-only -q | tail -1
1119 tests collected in 0.73s                          # 47 个测试文件，25 467 行

$ git log --oneline -3
fatal: your current branch 'master' does not have any commits yet   # 全仓 untracked，CI 从未执行
```

规模侧写：`app/` 223 + `scripts/` 8 + `offline/` 14 = **245 个 `.py`（59 468 行）**；模块 15 个（module_load 计数）；
表 61 张；最近一次全量 pytest 记录在 `pytest_final.log`（2026-12-05 14:34，**1101 passed / 7 skipped / 25 分钟**），
当前收集 1119（+18 未跑，差额来自 Wave2 后续修改）。本轮按任务要求**未跑全量 pytest**。

---

## 1. 汇总

### 1.1 第 13–15 章（115 条）

| 章节簇 | 条目 | ✅ | 🟡 | ❌(V1) | ❌(V2/V3) | V1 缺口 | Wave1 缺口 | 变化 |
|---|---|---|---|---|---|---|---|---|
| 13.1 八个 KT/CDM 库 | 1–9 | 1 | 3 | 1 | 4 | 4 | 4 | 持平（边界层不动，仍是做得最好的一块） |
| 13.2 云解析选型纪律 | 10–14 | 1 | 3 | 1 | 0 | 4 | 4 | 持平（`httpx` 已进生产依赖，通道仍 0 家） |
| 13.3 FSRS PoC | 15–21 | 4 | 3 | 0 | 0 | 3 | 3 | 持平（`fsrs_params` 表仍缺） |
| 13.4 基础设施 | 22–27 | 2 | 3 | 1 | 0 | 4 | 4 | 持平（ARQ 未引入；页面分类改判 🟡） |
| 13.5 不引入 + V1 替代 | 28–39 | 10 | 1 | 0 | 1 | 1 | 1 | 持平（E6 仍只有权重） |
| 13.6 只借思想 | 40–50 | 6 | 4 | 0 | 1 | 4 | 5 | ↑ 记忆证据/审计器落地 |
| **13 章小计** | **1–50** | **24** | **17** | **3** | **6** | **20** | **21** | |
| 14.1–14.2 编排与职责 | 51–58 | 5 | 3 | 0 | 0 | 3 | 6 | ↑↑ `WorkflowRunner`/`Auditor`/工具注册落地 |
| 14.3 护栏与预算五件套 | 59–69 | 9 | 2 | 0 | 0 | 2 | 6 | ↑↑ 预算①③④⑤ 全部补齐 |
| 14.4–14.5 V2 与网关 | 70–72 | 1 | 1 | 0 | 1 | 1 | 1 | 持平 |
| **14 章小计** | **51–72** | **15** | **6** | **0** | **1** | **6** | **13** | |
| 15 阶段 0 | 73–80 | 5 | 3 | 0 | 0 | 3 | 4 | ↑ 迁移门禁落地 |
| 15 阶段 1 | 81–88 | 7 | 1 | 0 | 0 | 1 | 3 | ↑↑ 先验链/诊断落地 |
| 15 阶段 2 | 89–94 | 2 | 4 | 0 | 0 | 4 | 5 | ↑ 对账端点落地 |
| 15 阶段 3 | 95–100 | 2 | 1 | 3 | 0 | 4 | 5 | ↑ 成长看板落地 |
| 15 阶段 4 | 101–105 | 0 | 0 | 0 | 5 | 0 | 0 | V2 |
| 15 预留 10 项 | 106–115 | 8 | 2 | 0 | 0 | 2 | 3 | ↑ `user_memory_facts` 落地 |
| **15 章小计** | **73–115** | **24** | **11** | **3** | **5** | **14** | **20** | |
| **总计** | **115** | **63** | **34** | **6** | **12** | **40** | **54** | **缺口 −14（−26%）** |

**实现率口径**：V1 应做 = 115 − V2(11) − V3(1) = **103 条**；✅ **63/103 = 61.2%**；
V1 缺口 = 🟡34 + ❌6 = **40 条（38.8%）**（Wave1 为 54 条 / 52%）。
**按章实现率**：13 章 24/44 = 54.5%；14 章 15/21 = 71.4%；15 章 24/38 = 63.2%。
工作量：Wave1 估 94 人日，已消化约 40 人日（`WorkflowRunner`/预算五件套/诊断/记忆/实验/对账/迁移门禁），
剩余 V1 缺口粗估 **≈ 52 人日**，其中「卡在外部账号/真实数据」占 ≈ 22 人日（云解析通道、渠道条款、真实作答数据）。

**逐条状态网格**（数字为条目编号，与 `docs/gap/open-source-orchestration.md` 编号一一对应）：

- ✅（63）：9 10 16 17 19 20 22 24 28 29 30 31 32 33 34 35 36 37 40 42 44 45 48 50 51 53 54 55 56 60 62 63 64 65 66 67 68 69 71 73 75 76 78 80 81 82 83 84 85 86 87 90 94 99 100 106 107 108 109 110 111 112 113
- 🟡（34）：1 2 5 11 13 14 15 18 21 23 25 27 39 41 43 47 49 52 57 58 59 61 72 74 77 79 88 89 91 92 93 97 114 115
- ❌ V1（6）：6（StanBKT）12（两家真实通道）26（ARQ）95 96 98（阶段 3 三项外部交付）
- ❌ V2/V3（12）：3 4 7 8（EduCDM/csKT/pyKT/KT²）38 70 101 102 103 104 105（V2）、46（MetaCUB，V3）

> 计数自洽：63 + 34 + 6 + 12 = 115。变更最大的 12 条（1、15、21、39、43、51、52、56、83、84、111、114）证据见各章与 §5.1。

### 1.2 第 16 章 57 条（口径：表格 48 + 正文条款 9）

| 小节 | 条数 | ✅ | 🟡 | ❌ | 无数据 |
|---|---|---|---|---|---|
| 16.1 导入与溯源 | 14 | 1 | 4 | 5 | 4 |
| 16.2 认知状态与冷启动 | 15 | 0 | 10 | 5 | 0 |
| 16.3 隔离与权限 | 13 | 6 | 6 | 1 | 0 |
| 16.4 系统性能与成本 | 9 | 0 | 4 | 5 | 0 |
| 16.5 学习体验 | 6 | 0 | 0 | 1 | 5 |
| **合计** | **57** | **7** | **24** | **17** | **9** |

对比 Wave1（5 ✅ / 17 🟡 / 26 ❌ / 9 无数据）：**❌ 减少 9 条**，✅ +2（迁移门禁、缓存隔离；ToolExecutor 越权由「空跑」转为「有 3 个真实工具」）。
**能真正自动化的只有 3 条**（重复提交率、迁移门禁、缓存键隔离）；24 条 🟡 里**只有 11 条「数据已在库里、差一个统计出口」**，
13 条连数据源都没有（见 §2「缺口」列与 §5.2）。

### 1.3 第 17 章 58 条

| 小节 | 条数 | 已缓解 | 仍敞开 | 不适用 |
|---|---|---|---|---|
| 17.1 架构与工程 | 18 | 11 | 7 | 0 |
| 17.2 许可证与条款 | 11 | 1 | 7 | 3 |
| 17.3 模型与效果 | 12 | 5 | 5 | 2 |
| 17.4 隐私与安全 | 10 | 4 | 6 | 0 |
| 17.5 运营 | 7 | 2 | 5 | 0 |
| **合计** | **58** | **23** | **30** | **5** |

**仍敞开 30 条**（Wave1 为 34）。另有 17.2 的「自动化门禁 4 条」不是风险行，单列：
`pip-audit --strict` 🟡（CI 有但 `|| true` 仅告警，且引用的 `requirements-pi.txt` 不存在 → 实际跳过）、
`pip-licenses` 白名单 ✅（CI 实跑）、`npm license-checker --onlyAllow` ❌、`grep provider_sdk` ✅（`VendorSdkRule`）→ **2/4 落地**。

### 1.4 附录 A–E

| 附录 | 条目 | 缺口 | 结论一句话 |
|---|---|---|---|
| A 依赖与许可证 | 26（A.1 14 / A.2 6 / A.3 4 / A.4 2） | **13** | 目录/清单/门禁已建（30 个包登记、CI 实跑），但 **LICENSE 原文归档 0 份**、`pyedmine`=UNKNOWN、EduCDM 未登记、ARQ 未引入 |
| B 论文与引用 | 20 | **20** | 仍无一处原文归档/核验记录；`docs/integrations/*` 只有「存在性 + 待核」转述 |
| C 字段速查 | 38 | **20**（本轮只复核 4 个已知漂移点，4 项仍不符，其余沿用 Wave1 口径） | `llm_call_logs` 主键仍单列 `id`、`embedding_dim`/`source_block_id` 仍 0 命中、`fsrs_params` 表仍不存在 |
| D 调用禁区 | 31 | **11** | 20 条有 CI 规则或可复跑测试；10 条仅运行期/单测；1 条未覆盖（分区表主键含分区键） |
| E 兜底选型 | 7 | **4** | kill switch 直读 / advisory 锁 / 质量审核 ✅；WAL-G-PITR、账单分列、tiktoken 摘要压缩仍缺 |
| **合计** | **122** | **68** | Wave1 为 81，缺口 −13 |

### 1.5 本轮对 Wave1 的两处重大口径修正（先看这个再看明细）

| # | Wave1 结论 | 本轮实测 | 影响 |
|---|---|---|---|
| 1 | 「`WorkflowRunner` 全仓 0 命中」「生产工具零注册」「`user_memory_facts` 表不存在」「`Auditor`/停诊/先验链/对账/迁移门禁全缺」 | **全部已落地**：`platform/workflow.py`（34 KB，预算①②③④⑤）、`platform/tools.py`（3 个生产工具 + 默认策略）、`memory/models.py`（`source_event_ids` NOT NULL + 归属校验）、`platform/auditor.py`、`diagnosis/stop_rules.py`+`prior.py`、`platform/cost.py`（`GET /cost/reconcile`）、`check_boundaries.py` 的 `migration-write-scope` | 13–15 章缺口从 54 降到 40；14 章由 🟡/❌ 主导向 ✅ 转变 |
| 2 | 「`docs/licenses/` 不存在」「仓库内无 systemd/备份/监控」 | `docs/licenses/`（4 文件 + 30 包登记 + CI 门禁）、`deploy/systemd/`（backend + worker + backup.service + backup.timer）、`scripts/backup.py`（SQLite `VACUUM INTO` + integrity + 保留 14 份）、`/api/v1/platform/metrics`（Prometheus 文本） | 附录 A/E 与 17.5 的判定基线整体前移；但**归档/演练/告警仍未做**（见 §4） |

> 反向修正 1 处：`docs/VERIFICATION.md` §3 写「LLM 缓存跨 space 污染 ❌（缓存键 space 隔离未实现/未测）」——
> 代码事实相反：`tutor/llm_client.py:9-10,330-336` 缓存键 = `space_id + task_type + prompt_version`，
> `SEMANTIC` 在 V1 降级为 `EXACT`（隐私理由），另有单测 `test_cache_key_contains_space_task_and_prompt_version`。**文档低报**。

---

## 2. 第 16 章逐条表（57 条）

> 「可自动化」只在脚本/数据源真实存在时标注；`backend/scripts/` 仅 7 个入口
> （`backup / check_boundaries / create_admin / import_taxonomy / license_check / new_module / verify`），
> **没有任何 16 章统计脚本**（`trace_coverage / router_accuracy / terminal_rate / weekly_audit / cost_regression / bench_api / cache_hit / budget_event / circuit_report` 全 0 命中）。

### 2.1 16.1 导入与溯源（14 条）

| 指标（行号） | 目标 | 验证方式 | 当前状态 | 证据 / 命令 | 缺口 |
|---|---|---|---|---|---|
| 溯源绑定覆盖率（3314） | 100% | SQL 统计 `page_bboxes` + `source_block_id` 非空率 | ❌ 不可自动化（缺列 + 缺脚本） | `grep -rn source_block_id backend/app` → **0 命中**；`ingestion/models.py:182-185` 只有 `source_page/source_bbox/embedding`；`page_bboxes` 仅 `parse_tasks.payload` JSON | 指标要的 `source_block_id` 列不存在；无覆盖率 SQL |
| bbox 抽检命中率（3315） | ≥95% | 每通道每批抽 50 题人工核对 | 无数据 | 无标注集、无抽检导出脚本；通道全 `enabled=false` | 需人工抽检模板 + 通道 |
| 解析器路由准确率（3316） | ≥90% | `router_decision` vs 人工标注 | 🟡 不可自动化（缺标注集） | `ingestion/page_type.py:140-185` 四分类落地（mime/filename/magic，**不是** PDF 文本密度）；`router_decision` 写 `payload`；无准确率脚本 | 无 ≥50 页标注 fixture、无混淆矩阵脚本；扫描件与打印体无法区分 |
| 清晰打印体结构化可用率（3317） | ≥95% | 分档人工抽检 | 无数据 | 同上，无真实样本 | 通道 + 语料 |
| 手写体可用率（3318） | ≥70% | 人工抽检，低于转人工 | 无数据 | 同上；`parse_failure` 队列有（`ingestion/confirmations.py`），无转人工 UI | 前端 `ingestion/review` 页面不存在 |
| 低清扫描件可用率（3319） | ≥50% | 人工抽检 | 无数据 | 同上 | 同上 |
| 人工纠错平均耗时（3320） | ≤20 s/题 | 队列操作计时 | ❌ | 前端 13 个页面域（`admin/assessment/auth/dashboard/graph/library/planning/practice/projects/questions/report/settings/tutor`，另 `_template` 脚手架）**无纠错页**；`pending_confirmations` 无 `opened_at/submitted_at` 埋点 | 无 UI、无计时 |
| 异步任务终态达成率（3321） | ≥95%（24h 内 DONE/FAILED_FINAL） | 按 `parse_tasks.status` 窗口统计 | 🟡 数据在库（差统计出口） | 状态机 `ingestion/state.py`（终态 `succeeded/failed/cancelled`）+ `worker.py` + systemd unit + `/metrics` 的 `platform_parse_tasks`；无 24h 报表 | 缺终态率脚本；状态名与书中 `DONE/FAILED_FINAL` 不同名 |
| 重复提交率（3322） | 0 | 唯一部分索引 | ✅ 可自动化 | `ingestion/models.py:97-107`：`UniqueConstraint(idempotency_key)` + `uq_parse_tasks_active_doc_gen`（active 代唯一）+ 单测 | 只有索引保证，无报表（加 1 条 SQL 即可） |
| 成本对账偏差（3323） | ≤10% | 外部账单 vs `cost_credits` | 🟡 数据在库（缺账单源） | `platform/cost.py` + `GET /api/v1/platform/cost/reconcile`（按月、按 `cost_class`、`unpriced_calls/tokens` 单列）；`defaults.json:237 pricing={}` | 无供应商账单、无 `pricing_version` 快照、pricing 空导致估算恒 0 |
| 卡住任务自愈成功率（3324） | ≥90% | 注入超时统计重提 | 🟡 数据在库 | `pipeline.py:547,1172-1182` `sla_exceeded` 终态 + `pending_confirmations(kind=parse_failure)`；`attempt_count/max_attempts` 重提（`:824-828,898-902`） | 无「轮询超时→幂等重提」专用扫描器与成功率计数 |
| 分桶延迟 <10 页（3330） | P95<60s / P99<120s / 超时<2% | 压测 + 埋点 | ❌ 不可自动化（无埋点） | `parse_tasks` **无 started_at/finished_at/duration_ms**；无压测脚本 | 需解析耗时字段 + harness |
| 分桶延迟 10–50 页（3331） | P95<180s / P99<300s / 超时<5% | 同上 | ❌ | 同上 | 同上 |
| 分桶延迟 >50 页（3332） | P95<400s / 记录 / 超时<10% | 同上 | ❌ | 同上；「>50 页需显式确认」未实现（`ingestion/options.py` 无该阈值） | 同上 + 大文件确认门禁 |

### 2.2 16.2 认知状态与冷启动（15 条）

| 指标（行号） | 目标 | 验证方式 | 当前状态 | 证据 / 命令 | 缺口 |
|---|---|---|---|---|---|
| 停诊题数中位数 ≤3 / 单 session ≤20（3349） | ≤3 题；≤20 题 | 回放诊断会话 | 🟡 数据在库（差统计） | `diagnosis/service.py:86-87` `SESSION_QUESTION_CAP = MAX_QUESTIONS_PER_SESSION`；`stop_rules.evaluate`（题量预算 / 区间半宽 / 预测连击 / 时长） | 无「停诊题数」统计脚本；单测不替代分布 |
| 三档粗分类与 7 天后实测一致率（3350） | ≥70% 且 κ≥0.3 | 离线评估（≥500 条） | 🟡 可自动化但无数据 | `evaluation/metrics.py` `cohens_kappa`、`COLD_START_SPLITS`、`MIN_SWITCH_SAMPLE=500`；`evaluation/cli.py --dataset/--models/--out` | 无真实作答；无「7 天后复测」对齐脚本 |
| 停诊后变式复测改判率（3351） | 记录（<20%） | 离线统计 | ❌ | 无「改判」判定与脚本 | 需定义 confirmed 翻转口径 |
| 首日推荐题过难/过易反馈率（3352） | ≤20% | 前端埋点 | ❌ | 前端无反馈入口；后端无反馈事件/表 | 埋点 + 表 |
| 先验被后续证据推翻比例（3353） | 记录 | 回放统计 | ❌ | 有 `prior_source/prior_confidence/prior_version`（`diagnosis/prior.py`），无「推翻」判定 | 需口径 + 脚本 |
| 五级状态单调性（3354） | 迁移≥熟练≥基本≥初步≥未掌握 | 7 天复测分组统计 | 🟡 数据在库 | `estimator.map_mastery_level` + 单测 `test_mastery_mapping_is_monotone_in_probability`；`defaults.json:174` 阈值可配 | 无「按状态分组 7 天复测通过率」脚本/告警 |
| `unstable` 判定率（3356） | 记录（10–25%） | 统计 | 🟡 数据在库 | `estimator.py` 已算 `unstable`/`provisional`；`docs/audits/README.md` 记 `unstable` 未进 DTO | 无统计脚本；DTO 仍缺 |
| 停诊子序列被 E3 断开比例（3358） | 记录 | 统计 | ❌ | 无该统计；E3 事件本身有（`requires_variant_retest`） | 与 3351 同批做 |
| 模型切换门槛（3363–3367） | 三档全胜 + ECE 相对降 15% + 覆盖率偏差≤8pp + 单调 + 影子 2 周 | 离线报告 + 放行脚本 | 🟡 不可自动化（缺放行脚本/影子） | `evaluation/contracts.py:103-111`：`ECE_RELATIVE_IMPROVEMENT=0.15`、`COVERAGE_TOLERANCE=0.08`、`MIN_SWITCH_SAMPLE=500`、`CREDIBLE_MASS=0.90` | 无 `switch_gate.py`、无 `shadow_compare`、影子 2 周未启动；`CREDIBLE_MASS=0.90` 与书中「标称 95%」**口径冲突** |
| AUC（3371） | 报告 | 离线评估 | 🟡 可自动化但无数据 | `metrics.py` `roc_auc` + bootstrap（固定种子 20260101） | 无真实数据、无报告归档目录约定 |
| ECE（3371） | 报告 | 离线评估 | 🟡 | `metrics.py` `expected_calibration_error` + MCE | 同上 |
| 后验覆盖率（3371） | 与标称 95% 偏差 ≤8pp | 离线评估 | 🟡 | `metrics.py` `posterior_coverage` + `beta_interval` | 同上；90%/95% 口径待定 |
| 校准单调性（3371） | 不破 | 离线评估 | 🟡 可自动化但**无门禁** | `metrics.py` `calibration_monotonicity` + 2 例单测；`cli.py:212-219` 只打印 `monotonic=` | 无 `--fail-on-nonmonotonic`、无 CI 步骤 |
| 小样本稳定性（3371） | 报告 | 离线评估 | 🟡 | `bootstrap_interval`（500 次）、`MIN_COVERAGE_SAMPLE=30` | 无「重采样方差/分组样本量」报告 |
| 跨学段泛化（3371–3372） | middle / college 分报 | 离线评估 | ❌ | 只有 middle 数据（`knowledge/seed.py` 初中数学）；无 college 空间数据 | 需 college 题库与对照 |

### 2.3 16.3 隔离与权限（13 条）

| 指标（行号） | 目标 | 验证方式 | 当前状态 | 证据 / 命令 | 缺口 |
|---|---|---|---|---|---|
| 跨 space 数据泄露（3378） | 0 起（单测+渗透+触发器） | 单测 + 渗透 | 🟡 | `tests/modules/test_identity.py`、`test_attempts.py`：非成员读 space、header 换 space 403、跨 space 题拒答；触发器 `migrations/sql/003`（**仅 PG**） | 无渗透用例集；生产 SQLite 触发器不生效；CI `pg-smoke` 未在 GitHub 跑过 |
| 缺 `space_id` 查询被拒率（3379） | 100% | 强制校验单测 | 🟡 | `kernel/http/security.py` `space_guard`/`RequireSpace` + 单测 | 无 AST 级「所有查询带 space_id」扫描 |
| 触发器拦截率（3380） | 100%（非法 INSERT 必 RAISE） | PG 负例 | 🟡 | `migrations/sql/003_trigger_attempt_membership.sql`；CI `pg-smoke` + `tests/modules/test_pg_negative.py`（7 例，本机 skip：`PG_TEST_URL` 未设置） | 生产 SQLite → 0 触发器；本机 7 例 skip |
| 迁移脚本门禁命中率（3381） | 100% | CI 静态扫描 | ✅ 可自动化 | `check_boundaries.py:50,868-1008` `migration-write-scope`：扫 `migrations/sql/*.sql` + `alembic/versions/*.py` 的裸 `UPDATE/DELETE`，缺 `space_id` 或 `# data_scope: global` 即 exit 1；本轮 `check_boundaries` 通过 | 文件级启发式（不做 JOIN/子查询语句级分析） |
| 公共题库被应用层污染（3382） | 0 起（物理无写路径） | 代码审查 + 触发器 | 🟡 | `questions/service.py` `_assert_can_edit`（定义 :1002，调用 :473，仅平台管理员）+ `005_trigger_public_question_guard.sql`（冻结 6 个身份列、禁 DELETE）；单测 `test_public_question_create_requires_admin`、`test_contribution_approve_copies_to_independent_public_question` | 管理员仍可改公共题内容 → 与「物理无写入路径」措辞不符；PG 负例未在本机跑 |
| JWT 过期/篡改拒绝率（3383） | 100% | 单测 | ✅ | `tests/modules/test_identity.py`：过期、错签名、refresh 冒充 access → 401 | — |
| `space_id` 篡改拒绝率（3384） | 100%（改 header 必 403） | 单测 | ✅ | `test_switch_space_to_foreign_space_is_403`；space 取自 token claim（`middleware.py`），header 不参与授权 | — |
| ToolExecutor 越权拦截率（3385） | 100% | 渗透 + 单测 | ✅（单测） | `platform/tool_executor.py` 8 步闸门；`tests/modules/test_platform.py` 覆盖无策略/禁用/角色/预算/审批/kill switch；Wave2 已注册 **3 个真实工具**（`tools.py:180-262`：`task.create`/`retest.create`/`knowledge.node.read`） | 无渗透用例；业务写操作（题目入库、attempt 写入）仍直连 module service，不经 Executor |
| Agent 目录写语句零命中（3386） | 0 | CI grep | 🟡 空跑 | 规则 `agent-raw-sql`/`agents-write-sql` 已启用，`app/agents/` 不存在 → vacuous truth | 目录不存在；f-string 拼接 SQL 不在 AST 常量里 |
| LLM 缓存跨 space 污染（3387） | 0 起（语义 ≥0.95 不命中） | 双 space 同 prompt | ✅ | `tutor/llm_client.py:9-10,330-336`：key = `space_id+task_type+prompt_version`；`SEMANTIC` 降级 `EXACT`；单测断言不跨 space | 无语义缓存（不做即不污染）；`VERIFICATION.md` 此处写「❌ 未实现」→ 文档低报 |
| 记忆断言证据挂载率（3388） | 100%（`source_event_ids` 非空） | SQL 统计 | 🟡 | `memory/models.py:78-124`：`source_event_ids` JSONB **NOT NULL**；`memory/service.py:133-166` 校验非空 + 全部属本人 `attempt_events`（`empty/unknown/foreign_source_event_ids`）；18 例测试 | DDL 无 `cardinality>0` 约束（靠服务层）；库里无真实断言 |
| kill switch 生效时延（3389） | ≤5 s | 单测 + 手工 | ✅ | `test_killswitch_is_read_directly_not_cached`；执行前直读 内存→Redis→DB，`platform/api.py:590-626` 读写 | 无真实 Redis 多 worker 验证 |
| 每周自动化巡检（3391–3396） | 跑起来 | 定时任务 | ❌ | `backend/scripts/` 无巡检脚本；部署侧只有 backup timer（`deploy/systemd/personal-ai-backup.timer`） | 无 `weekly_audit.py`、无 membership/画像回放抽样 |

### 2.4 16.4 系统性能与成本（9 条）

| 指标（行号） | 目标 | 验证方式 | 当前状态 | 证据 / 命令 | 缺口 |
|---|---|---|---|---|---|
| 常规查询 P95（3402） | <300ms | 压测 | 🟡 数据在库（仅 platform 路由） | `platform/metrics.py:282-300` `platform_http_requests_total` + `platform_http_request_duration_seconds` 直方图（`TimedRoute` 只覆盖 platform 路由，见 `docs/runbooks/observability.md:28`） | 无压测脚本、无生产采样、业务路由未计时 |
| LLM 调用 P95（网关开销）（3403） | <1s | 网关侧指标 | 🟡 数据在库 | `llm_call_logs.latency_ms` + `/metrics` 的 `platform_llm_calls_24h/tokens/cost/unpriced`（24h 窗口） | 无分位计算端点；无真实网关流量 |
| 文档解析延迟（3404） | 按 16.1 分桶 | 压测 | ❌ | 同 16.1 分桶三行（无耗时字段） | 同 16.1 |
| 精确缓存命中率（3405） | ≥40% | 运行统计 | 🟡 数据在库（进程内） | `llm_client` `_LruCache`（hits/misses 在内存）；`llm_call_logs.cached` 落列 | 无 `/metrics` 计数器、无报表 |
| embedding 缓存命中率（3406） | ≥60% | 运行统计 | ❌ | `embedding_cache` 表**不存在**（`grep embedding_dim backend/app` → 0；附录 C 3641 也要求） | 表 + 通道 + 统计 |
| 月度总成本/活跃用户（3407） | 记录（按 space/学段/cost_class） | 账单聚合 | 🟡 数据在库 | `tutor/billing.py` → `space_cost_monthly`（PK `space_id,month,cost_class`）+ `platform/cost.py` 对账（含 unpriced 估算） | 无 DAU/MAU 口径；无学段分列；pricing 空 |
| 预算门禁触发次数（3408） | 记录 | 运行统计 | ❌ | `billing.guard` 返回 `BudgetDecision(on_exceed)`；`grep budget_events` 0 命中；`unpriced_calls` 不是拒绝计数 | 无计数器/表/报表 |
| 熔断触发次数与恢复时长（3409） | 记录；>30min 复盘 | 运行统计 | ❌ | `tutor/circuit.py`（滑窗 + `RedisCircuitStore`）有状态无事件表 | 无触发计数、无恢复时长 |
| 成本回归测试（3412–3415） | 每 PR 固定语料，涨幅>20% 需说明 | CI job | ❌ | `.github/workflows/ci.yml` 5 个 job（backend/frontend/migration-smoke/pg-smoke/compose-lint）**无成本项**；无语料/基线 | 全套缺失 |

### 2.5 16.5 学习体验（6 条）

| 指标（行号） | 目标 | 验证方式 | 当前状态 | 证据 / 命令 | 缺口 |
|---|---|---|---|---|---|
| 错题 ITT 14 天独立通过率（3421） | 记录基线 | 数据统计 | 无数据 | `questions/wrongbook.py`（21 KB）+ `user_question_set_items` + `attempt_events.is_retest` 可支撑 | 无统计脚本、无真实用户 |
| 错题销号后 7 天复测通过率（3422） | ≥75%（过程指标） | 数据统计 | 无数据 | 同上；销号状态机未固化 | 口径 + 报表 |
| E3 后变式/延迟复测完成率（3423） | ≥80% | 数据统计 | 无数据 | `planning` E3→`create_retest_task`（幂等）+ `test_event_wiring` | 无完成率统计 |
| 每日任务完成率（3424） | 记录 | 数据统计 | 无数据 | `planning/capacity.py`（配额账本）+ `tasks.status` | 无统计 |
| 连续答错降难度触发率（3425） | 记录 | 数据统计 | 无数据 | `planning/selector.py` 冷却/难度区间 + `schedule_reason` | 无「连续答错」事件计数 |
| L0–L4 教学增益（3426） | 个人内对照试验 | 对照试验 | ❌ | `experiments` 模块（块分配 `deterministic_arm(experiment_id,user_id,block_key)`、`experiment_assignments` 表、9 例测试）；试验未启动；无预注册文档（`docs/experiments/` 不存在） | 试验流程 + 预注册 + ITT 主结局 |

---

## 3. 第 17 章风险逐条（58 条）

> 三档判定：「部分缓解」一律落**仍敞开**，并在证据列写已做部分。

### 3.1 17.1 架构与工程（18 条）

| # | 风险（行号） | 判定 | 证据 |
|---|---|---|---|
| 1 | 七个共享内核单点故障（3436） | 仍敞开 | `LLMClient` 熔断 ✅（`tutor/circuit.py`）、`/metrics` 接口层指标 ✅；但 `DocumentPipeline` 双通道 fallback **无对象**（4 通道全 `enabled=false`），告警规则只在 `docs/runbooks/observability.md:72` 文档里，无 alerting 配置 |
| 2 | Redis 成为新单点（3437） | 已缓解 | `adapters/redis_store.py` `build_kv` 惰性探测 + `InMemoryKV` 降级；kill switch 读序 Redis→内存→DB（`tool_executor.py:234-330`）；28 例 `test_redis_vector.py`。**待确认**：真 Redis/AOF 未实测 |
| 3 | 账号/space/学段边界混淆（3438） | 已缓解 | 归属键建表即带（`SchemaVersionMixin` + `SpaceScopedMixin`）；CI：`raw-question-sql`/`attempt-events-sql`/`migration-write-scope`；DB：`002_foreign_keys.sql` + 3 触发器（PG） |
| 4 | V1 范围偏大（3439） | 已缓解 | `torch` 隔离三道闸（`offline/fsrs/isolation.py` + `.dockerignore` + `tests/offline/test_fsrs_poc.py:792-841`）；判分/口径见 `docs/CONTRACTS.md`；各阶段可独立运行 |
| 5 | Agent 借提示注入越权（3440） | 已缓解 | `ToolExecutor` 进程边界（8 步，`tool_executor.py:475-660`）+ 四级 kill switch + 12 条 AST 规则 + 1 个迁移门禁；3 个生产工具入参只从结构化字段取（`tools.py:80-137`） |
| 6 | 云解析停机 → K12 导入不可用（3441） | 仍敞开 | 逻辑通道名与厂商解耦 ✅（`ingestion/routing.py`、`parse/registry.py`）；**至少两家** = 0 家；L3 人工兜底只有 `parse_failure` 队列，无纠错 UI |
| 7 | 账单失控/重复计费（3442） | 仍敞开 | 单文件上限（`per_doc_max_credits=2.0`，`pipeline.py:981`）✅、月度预算 + `on_exceed=degrade_to_free_tier` + `warn_at=0.8` ✅、幂等唯一索引 ✅、`/cost/reconcile` ✅；**缺**：真实账单、`pricing` 空、CI 成本回归 |
| 8 | 异步任务卡中间态（3443） | 已缓解 | 状态机 `ingestion/state.py` 禁跳态；`sla_exceeded`/`max_attempts_exceeded` 终态 + 建单（`pipeline.py:547,1172-1182`）；`/metrics` 有 `platform_parse_tasks` |
| 9 | 缓存 key 漏权限域/学段（3444） | 已缓解 | key 含 `space_id + task_type + prompt_version`（`llm_client.py:330-336`）；语义缓存 V1 关闭；单测断言不跨 space |
| 10 | 配置热更改错（3445） | 仍敞开 | `config_schema.py` 只校验 **6 段**（scheduler/tutor/aqse/capacity/budget/external_egress，`:163-271`），其余段「pass through」→ `parse_routing`/`parse_providers`/`pricing`/`llm` 仍可写任意结构；回滚 ✅（`/config/rollback/{v}`）；按 space 灰度 ❌ |
| 11 | LRU key 漏 version（3446） | 已缓解 | key 必含 `prompt_version`；单测 `test_cache_key_contains_space_task_and_prompt_version` |
| 12 | embedding 维度被改动（3447） | 仍敞开 | `embedding_dim`/`embedding_model` 列**0 命中**（模型、`alembic/**`、`migrations/**` 均无）；维度只在 `003_pgvector_embedding_vec.py` 的 `halfvec(1024)` 硬编码 |
| 13 | 供应商 API 静默变更（3448） | 已缓解 | adapter 层隔离（4 通道 → `HttpJsonParseProvider` + `response_map`）；契约测试 `tests/adapters/test_cloud_parse.py`（47 例，固定样本断言字段） |
| 14 | FSRS rating 映射未经实证（3449） | 已缓解 | V1 仅离线：`offline/fsrs/rating.py` + `calibration.py` 分箱单调性；生产调度 `scheduler_poc.enabled=false` fail-closed（`planning/scheduler.py:160+`） |
| 15 | SchedulerKernel 三合一调试困难（3450） | 已缓解 | `schedule_reason` 下钻 + `scheduler_algorithm/version` 落列（`attempts/models.py`）；单测覆盖固定间隔与先修缺口 |
| 16 | PyEdmine API 变更（3451） | 已缓解 | `requirements-eval.txt` 固定 `git+…@v1.0.0`；`evaluation/adapters.py` 隔离 + `BackendNotReady` 探测路径 |
| 17 | pyBKT 版本漂移（3452） | 仍敞开 | `pybkt>=1.5,<2` 只在 `requirements-eval.txt:28`；`grep pybkt .github/workflows/ci.yml` → **0 命中**，CI 无版本断言 |
| 18 | cn-math-taxonomy 上新致先验漂移（3453） | 已缓解 | `graph_version` + `prior_version` 落列并参与自然键（`knowledge/models.py:98-100`）；导入缺溯源即报错（`taxonomy.py:1076-1090`） |

### 3.2 17.2 许可证、条款与法律（11 条）

| # | 项（行号） | 判定 | 证据 |
|---|---|---|---|
| 1 | 云解析/批改 API 条款（3463） | 仍敞开 | 无任何供应商账号/书面答复；`docs/integrations/cloud_parse.md` 只有待核清单 |
| 2 | 云解析价格与免费额度（3464） | 仍敞开 | `defaults.json:237 "pricing": {}`；`cost.py:202 pricing_configured()` 显式返回 False |
| 3 | cn-math-taxonomy 数据/题目许可（3465） | 仍敞开 | 无归档文件；导入器只要求 `--license-ref` 文本（`importers/cli.py:19`），未核数据许可 |
| 4 | EduCDM（3466） | 仍敞开 | 未进 `docs/licenses/inventory.json`（只有 30 个包）；无 LICENSE 原文 → 「首次 import 前归档」未完成（V2 前置） |
| 5 | PyMuPDF AGPL（3467） | 不适用 | 未引入：`fitz/pymupdf` 只在禁用名单（`check_boundaries.py` 的 `LocalAiImportRule`） |
| 6 | fsrs-rs / py-fsrs / ts-fsrs（3468） | 仍敞开 | 已登记（`fsrs`/`fsrs-optimizer`/`torch`/`pandas`/`numpy`），**原文 0 归档**；生产用自研 Python FSRS-4.5 核（`offline/fsrs/builtin.py:1`），与 `fsrs-rs` 数值对拍未做 |
| 7 | pyBKT/py-irt/PyEdmine/FastAPI/Pydantic/pgvector/PostgreSQL（3469） | 仍敞开 | 直接依赖 22 个登记 + 门禁 PASS；可选依赖 `pyedmine` = **UNKNOWN**（`--include-optional` 预期红）→ 归档未完成 |
| 8 | LangGraph（3470） | 不适用 | `langgraph` 全仓 0 命中 |
| 9 | Graphiti/Zep/Mem0/Letta（3471） | 不适用 | 0 命中 |
| 10 | OATutor 内容（3472） | 已缓解 | `tests/fixtures/` 自有 fixture；无批量灌库脚本；`authority_ref` 最多只能把行提到 B（`questions/service.py:1126`），公共发布需独立题 ID |
| 11 | LLM 网关供应商条款（3473） | 仍敞开 | 无网关实例/条款；`docs/integrations/ai_config.md` 只记录待确认 |
| G1 | `pip-audit --strict`（3478） | 🟡 不阻断 | `ci.yml:74-80` 是 `pip-audit -r requirements-pi.txt || true`，且该文件不存在 → 实际跳过 |
| G2 | `pip-licenses` 白名单（3479） | ✅ | `ci.yml:67-68` `license_check --json`；deny-by-default + GPL 家族拒绝（`docs/licenses/allowlist.json`） |
| G3 | `npm license-checker --onlyAllow`（3480） | ❌ | `ci.yml` frontend job 只有 install/typecheck/build |
| G4 | `grep provider_sdk`（3481） | ✅ | `VendorSdkRule`（`check_boundaries.py:345-369`），含 openai/anthropic 等 |

### 3.3 17.3 模型与效果（12 条）

| # | 风险（行号） | 判定 | 证据 |
|---|---|---|---|
| 1 | L0–L4 教学增益未独立验证（3491） | 仍敞开 | `experiments` 服务 + 块分配 + 表已就绪（`deterministic_arm`、`experiment_assignments`）；无预注册文档、无分组数据、试验未启动 |
| 2 | E1–E6 权重主观（3492） | 已缓解 | 六档常量 + `weight_source` 区分先验/校准（`kernel/contracts/evidence.py:39-85`、`attempts/evidence.py:156-182`）；E6 0.60/0.85 双档 |
| 3 | 五级阈值/间隔/半衰期为经验值（3493） | 仍敞开 | 全部进 `ConfigRegistry`（`defaults.json:3-11,174`）✅；`half_life_days ∈ {30,45,90}` 敏感性分析**无** |
| 4 | LLM 生成 BN 先验无校准（3494） | 已缓解 | 无 CPT 生成器；`prior_from_signal` 只产 `Prior(mean, n0)`（`diagnosis/prior.py:223-241`）；公共图谱命中不调 LLM |
| 5 | `unstable` 被误当「不会」（3495） | 已缓解 | `unstable` 独立布尔 + 独立标记（`estimator.py`、`attempts/models.py`），不并入五级 |
| 6 | 认知模型把答对率当掌握度（3496） | 已缓解 | `user_knowledge_states` 用 Beta 后验 `evid_a/evid_b/as_of`，`mastery_prob` 读时派生（`attempts/models.py`）；观测单位与输出分离 |
| 7 | IRT/MIRT 冷启动失效（3497） | 不适用 | V1 不上 IRT（`requirements-eval.txt` py-irt 仅可选；无 `statistical_difficulty` 列） |
| 8 | FSRS 把卡片当独立项（3498） | 仍敞开 | `SchedulerKernel.prereq_gap()` 存在（`planning/scheduler.py:228`），但**无 `apply_structural_boost` 间隔加成语义**；`grep apply_structural_boost` 0 命中 |
| 9 | 机械刷题（Bandit 奖励陷阱，3499） | 不适用 | V3 才做 Bandit |
| 10 | 云 OCR 公式错却高置信（3500） | 仍敞开 | 无通道、无 `.tex` 编译校验器；`parser_confidence` 只是透传字段 |
| 11 | taxonomy 题目质量不均（3501） | 仍敞开 | 批次上限 B 与质量分级有（`questions/quality.py` `derive_quality_grade`）；**先修边抽检 10% 无工具**（`taxonomy.py` 只做环样本） |
| 12 | CoLearn 预印本数值不可信（3502） | 已缓解 | 只借 `soft_evidence_weight` 设计（`attempts/evidence.py`），无引用数值 |

### 3.4 17.4 隐私与安全（10 条）

| # | 风险（行号） | 判定 | 证据 |
|---|---|---|---|
| 1 | 姓名/学号随扫描件出域（3508） | 已缓解 | `ingestion/pii.py` 强闸（submit 前断言 → `pii_scrubbed_required`，`pipeline.py:782`）+ `pii_scrubbed` 落列（`:1128,1415`）；`pii_mappings` 只存 hash/token（`platform/pii.py`）；40 例 `test_security_egress.py` |
| 2 | `attempt_events` 明细整批外发（3509） | 已缓解 | `platform/egress.py` deny-by-default + `deny_by_default` 配置（`defaults.json:184+`）；LLM 调用前 scrub 断言（`llm_client.py:59-101` egress 门禁） |
| 3 | 供应商留存/训练用途不明（3510） | 仍敞开 | `retention_external_days` 字段与 schema 在（`defaults.json`/`config_schema.py`/`egress.py`），但无书面条款、无通道 |
| 4 | LLM 缓存把 A 的解析回给 B（3511） | 已缓解 | 语义缓存 V1 关闭（`SEMANTIC→EXACT`）；key 带 `space_id`；导师/解析/报告任务 `cache_policy` 可配 NONE |
| 5 | Agent 被导入文档文字诱导越权（3512） | 已缓解 | 工具入参只走结构化字段（`tools.py` 的 `_required_str/_required_uuid/...`），无自由文本解析意图；无 `app/agents/` |
| 6 | API Key 泄露（3513） | 仍敞开 | Key 只在网关侧 ✅、日志只记 `model_alias` ✅；**`gitleaks` 0 命中** → pre-commit 未挂 |
| 7 | 跨用户先验引入偏见（3514） | 仍敞开 | `peer_aggregate` 先验已实现（`diagnosis/prior.py:168-193`，样本 <30 不出先验 ✅）；**未成年人排除**与**每季度偏差检查**均无 |
| 8 | 未成年用户数据（3515） | 仍敞开 | `space_memberships.guardian_consent_at` 列存在（`identity/models.py:145`）；无「监护人确认后才开拍照/讲解」闸门，无报告简单模式开关 |
| 9 | SSRF（base_url 改内网，3516） | 仍敞开 | `grep -i ssrf` → **0 命中**；`parse_providers.*.base_url` 无白名单/私网校验 |
| 10 | 数据无法清除/导出（3517） | 仍敞开 | 无导出/级联清除端点（`export_data/delete_account/purge` 0 命中）；`pii_mappings` 明文列未实现（只存 hash，与附录 C 的 `plaintext_enc` 不符） |

### 3.5 17.5 运营（7 条）

| # | 风险（行号） | 判定 | 证据 |
|---|---|---|---|
| 1 | 月度账单超预期（3523） | 已缓解 | 预算分档（text/vision/embedding/parse）+ `warn_at=0.8` + `on_exceed` 降级（`defaults.json:159-168`、`tutor/billing.py`）+ `space_cost_monthly` 按 `cost_class` |
| 2 | LLM 网关/供应商整体不可用（3524） | 已缓解 | 三级降级（`llm_client.py` `_candidates` + `fallback_from`）+ 熔断状态 `RedisCircuitStore`；「排队」语义无（无任务队列） |
| 3 | `pending_confirmations` 堆积（3525） | 仍敞开 | 表有 `dedupe_key`/`status`，**无 `auto_expire_at` 列、无过期 sweeper**（`grep auto_expire` 0 命中）；无积压告警 |
| 4 | 用户被待确认打断过多（3526） | 仍敞开 | 两个入口在（`platform/confirmations` 三类 kind + `parse_failure` 队列）；前端无待确认/纠错页 |
| 5 | 待确认队列逼用户频繁操作（3527） | 仍敞开 | 无「低风险自动执行 + 一键撤销」路径（确认项一律人工 accept/reject） |
| 6 | 审计表膨胀（3528） | 仍敞开 | `audit_logs`/`llm_call_logs` 无按月分区（`grep PARTITION` 仅 `storage.py` 的对象存储分片）、无 6 个月归档 CSV |
| 7 | 异步解析任务堆积（3529） | 仍敞开 | 无 per-space 并发上限（`grep concurrency/max_concurrent` 0 命中）、无队列长度告警；「>50 页需确认」未实现 |

---

## 4. 附录 A / D / E 逐项

### 4.1 附录 A（26 条，缺口 13）

| 组 | 条目 | 状态 | 证据 |
|---|---|---|---|
| A.1 | PostgreSQL | ✅ | 16+、`asyncpg`、`migrations/sql/002-005`（PG-only 设计正确） |
| A.1 | pgvector | 🟡 | `003_pgvector_embedding_vec.py` 有 `halfvec(1024)` + HNSW；`iterative_scan` **0 命中**；真实 PG EXPLAIN 未验 |
| A.1 | FastAPI / Pydantic | ✅ | `pyproject.toml` 生产依赖 + `app/main.py` |
| A.1 | ARQ | 🟡 缺口 | **未引入**（`grep arq` 命中只是 `SimilarQuestionOut` 子串）；异步用自研 DB 轮询 `ingestion/worker.py` + systemd unit |
| A.1 | pyBKT | 🟡 缺口 | `requirements-eval.txt:28` 锁 `>=1.5,<2` ✅；CI 无断言（同 17.1#17） |
| A.1 | py-irt | 🟡 缺口 | adapter 槽在（`evaluation/adapters.py:73-81`）；标定目标 `statistical_difficulty` **0 命中** |
| A.1 | PyEdmine | 🟡 缺口 | 固定 tag ✅、adapter ✅；`predict()` 恒 `BackendNotReady`（`adapters.py:246-255`）；许可 `UNKNOWN`、原文未归档 |
| A.1 | EduCDM | ❌ 缺口 | 未登记 inventory、无 LICENSE 归档、无 adapter 槽（代码里只有 `attempts/models.py` 一句注释） |
| A.1 | fsrs-rs / py-fsrs / ts-fsrs | 🟡 缺口 | 已登记 `fsrs>=6.0,<7.0`；**原文 0 归档**；生产核是自研 FSRS-4.5，`fsrs` 包未被 import |
| A.1 | fsrs-optimizer | 🟡 缺口 | 已登记 + torch 隔离 ✅（`offline/fsrs/isolation.py`）；原文未归档 |
| A.1 | PyMuPDF | 不适用 | 未引入（禁用名单） |
| A.1 | LangGraph | 不适用 | 0 命中 |
| A.1 | Graphiti / Zep / Mem0 / Letta | 不适用 | 0 命中 |
| A.1 | LiteLLM | ✅ | 未引入，自研薄网关（`adapters/llm_gateway.py`） |
| A.2 | Docling / MinerU / Marker / Dolphin / bge-gte / 本地 qwen（6 条） | ✅ 全部关闭 | 生产依赖无、`LocalAiImportRule` 禁 import（`check_boundaries.py:369-395`） |
| A.3 | 云文档解析 / 批改条款 | ❌ 缺口 | 无账号、无书面答复（与 17.2#1 同） |
| A.3 | 云 embedding 条款 | ❌ 缺口 | 无通道 |
| A.3 | LLM 网关各供应商 | ❌ 缺口 | 无网关实例 |
| A.3 | 代码执行沙箱（V2） | ⚠️ V2 | 无实现 |
| A.4 | cn-math-taxonomy 数据/题目许可 | ❌ 缺口 | 未核未归档；只有 `--license-ref` 文本要求 |
| A.4 | OATutor 内容 | ✅ | 未抓取（自有 fixture） |

**附录 A 结论**：机制层（清单 + 白名单 + CI 门禁）**已达标**——`license_check` 本轮 PASS，22 个直接依赖全登记；
**归档层 0 分**——`docs/licenses/` 下只有 4 个清单文件，`pypi/`、`npm/` 目录**未创建**，README 自认「所有 LICENSE 原文尚未归档」；
30 个包状态全为「已登记（原文待归档）」或 `pyedmine`=UNKNOWN。

### 4.2 附录 D（31 条，覆盖 20 / 部分 10 / 未覆盖 1）

| # | 禁区条目 | 状态 | 落地方式 |
|---|---|---|---|
| 1 | 业务模块无厂商 SDK 直连 | ✅ | `VendorSdkRule`（AST 调用点） |
| 2 | 无 `requests.post(llm_endpoint)` 绕过 LLMClient | ✅ | `VendorHttpDirectRule` |
| 3 | 无 pdfplumber/fitz/本地 OCR/本地 embedding | ✅ | `LocalAiImportRule`（denylist 含 docling/mineru/paddleocr/pytesseract/easyocr/fitz/sentence_transformers 等） |
| 4 | 无 `INSERT INTO attempt_events` | ✅ | `AttemptEventsSqlRule` + 允许前缀白名单 |
| 5 | 无直接 `SELECT * FROM questions` | ✅ | `RawQuestionSqlRule` |
| 6 | 无 `ORDER BY embedding <=>` | ✅ | `EmbeddingOrderRule`（不误伤 `embedding_vec` 列） |
| 7 | `app/agents/` grep 写语句 = 0 | 🟡 空跑 | `AgentsWriteSqlRule`/`AgentRawSqlRule`；目录不存在 |
| 8 | Tool 未声明 `max_cost_per_call` 而 `external_api=TRUE` → 拒绝 | ✅ | 契约 `__post_init__` 抛错 + 运行期 `max_cost_missing`（`tool_executor.py`）；`ExternalToolCostRule` |
| 9 | 外发 `pii_scrubbed != TRUE` → 拒绝 | ✅ | 运行期断言（`pipeline.py:782`、`llm_client.py` egress 门禁）+ 40 例测试 |
| 10 | 缓存 key 含 `space_id` 与 `prompt_version` | ✅ | `CacheKeySpaceRule` + 运行期 key 构造 |
| 11 | 无 `if user.stage == 'xxx'` | ✅ | `HardcodedBranchRule`（stage 字面量） |
| 12 | 无 `if provider == 'xxx'` | ✅ | 同上（provider 字面量） |
| 13 | 所有查询按归属带 `user_id/space_id/stage_tag` | 🟡 部分 | 只有 `RawQuestionSqlRule`/`AttemptEventsSqlRule` 两处 SQL 规则，无通用 AST 归属规则 |
| 14 | 公共题检索必须带 `active_stage_tag` | 🟡 部分 | 运行期 `retrieval.py` + 单测；无静态规则 |
| 15 | 个人画像查询按 `user_id` | 🟡 部分 | `attempts` 主键 `(user_id, knowledge_point_id)`（v2.4 迁移）+ 单测；无静态规则 |
| 16 | 贡献题不得直接改 public | ✅ | `QuestionPublicationService` + `test_contribution_approve_copies_to_independent_public_question` |
| 17 | 管理员编辑必须写 `question_review_events` | ✅ | `question_review_events` 表 + 发布服务写入 + 测试 |
| 18 | 删除 `shared_to_space` 死字段 | ✅ | `grep shared_to_space` → 0 命中 |
| 19 | 迁移脚本 `-- require_space_id` 注释与过滤 | 🟡 格式不同 | `migration-write-scope` 要求文件内出现 `space_id` 或 `# data_scope: global`（`check_boundaries.py:37-50`），不是 `-- require_space_id` |
| 20 | 异步解析重提同 `idempotency_key` | ✅ | `parse_tasks` 唯一键 + `test_ingestion.py` 重提用例 |
| 21 | `torch` 不在生产 requirements | ✅ | `pyproject.toml` 无 torch；`isolation.py` 扫描闸 + 单测 |
| 22 | PoC 代码未进生产链路 | ✅ | `CrossModuleImportRule` + FSRS 目录隔离 + `--check-isolation` |
| 23 | 固定间隔/映射阈值只来自配置 | 🟡 部分 | `defaults.json` 承载 ✅；无「魔法数字」静态规则 |
| 24 | 先修达标只调 `prereq_gap()` | 🟡 部分 | 只有 `planning/scheduler.py:228` 单点实现，无第二条规则检测 |
| 25 | `mastery_level` 只由 `mastery_mapping` 产出 | 🟡 部分 | 运行期唯一产出点（`estimator.map_mastery_level`）+ 单测；无静态规则 |
| 26 | ToolExecutor 执行前直读 kill switch | ✅ | `tool_executor.py:234-330` + `test_killswitch_is_read_directly_not_cached` |
| 27 | 分区表主键含分区键 | ❌ 未覆盖 | `llm_call_logs` 主键仍是单列 `id`（`tutor/models.py:49`；001 迁移 `sa.Column('id', sa.Uuid(), nullable=False)`） |
| 28 | 复合外键 `(space_id, user_id)` 已声明 | ✅ | `migrations/sql/002_foreign_keys.sql`；CI `pg-smoke` 负例（本机 skip） |
| 29 | 题目查询经 `RetrievalService._space_filter` | ✅ | `ingestion/retrieval.py` 的 `_space_filter` + visibility 条件 |
| 30 | 新依赖已过 CI 许可证白名单 | ✅ | `ci.yml:67-68` `license_check --json` |
| 31 | 前端无法获取 Key / base_url 明文 | 🟡 无证据 | 前端无此类配置读取（设计上成立），但无测试/规则断言 |

### 4.3 附录 E（7 条，缺口 4）

| # | 前述问题（行号） | 首选开源件 | 状态 | 证据 |
|---|---|---|---|---|
| 1 | FSRS PoC 小样本/两套调度（3704） | py-fsrs | 🟡 | 只有离线自研核（`offline/fsrs/builtin.py`）+ `fsrs_optimizer` 拟合；`fsrs` 包登记未 import；「前端不得另算复习日」无测试 |
| 2 | 无备份/灾备，RPO/RTO 缺失（3705） | WAL-G 为主 + pg_dump 兜底 | 🟡 | 已落地 **SQLite 快照**：`scripts/backup.py`（`VACUUM INTO` + `integrity_check` + 保留 14 + 状态文件）+ `deploy/systemd/personal-ai-backup.{service,timer}`（03:00，`Persistent=true`）+ `/metrics` 备份指标 + `docs/runbooks/backup-restore.md`（RPO≤24h / RTO≤30min）。**无 WAL-G/PITR、无 pg_dump、演练未执行** |
| 3 | 成本对账分不清改价/漏记（3706） | 自有网关 usage/账单 | 🟡 | `/cost/reconcile` 分列「已计价 / unpriced 调用与 tokens / 估算」，`pricing` 空时优雅降级；**无账单源、无 `pricing_version` 快照列、无 billing_ref** |
| 4 | 非公式题质量审核（3707） | 按题型配置审核器 | ✅ | `questions/quality.py derive_quality_grade`：证据驱动（rule_validated / admin_verified / user_confirmed / independent_evidence / grade_cap），不按学科封顶 |
| 5 | 导师长对话 token 膨胀（3708） | tiktoken + 摘要压缩 + 滑动窗口 | ❌ | `grep tiktoken` → 0；`trim/summarize/compact/max_context` → 0 命中（`llm_client.py`/`tutor/service.py`）；只有单次请求 `max_tokens` |
| 6 | kill switch 生效时延（3709） | Executor 直读 | ✅ | `tool_executor.py` 每次 invoke 直读；`platform/api.py:590-626` |
| 7 | 状态更新竞态丢更新（3710） | `pg_advisory_xact_lock` / 乐观锁 | ✅ | `attempts/service.py` `pg_advisory_xact_lock(hashtext(user:kp))` + SQLite 进程内锁 + 单测 |

> 附录 B（20 条）与 C（38 条）本轮只做定点复核：B **0 归档**（`docs/integrations/*` 是「存在性 + 待核」转述，非原文核验）；
> C 的 4 个已知漂移点（`llm_call_logs` 主键、`embedding_dim`、`source_block_id`、`fsrs_params`）**4 项全部仍不符**，其余沿用 Wave1 的 20 条差异。

---

## 5. 两类单列

### 5.1 文档宣称「已实现」，但无证据（或口径被夸大）

| # | 宣称出处 | 宣称内容 | 实际证据 | 判定 |
|---|---|---|---|---|
| 1 | `README` / `ci.yml` + `docs/VERIFICATION.md` §6.4 | 「CI 四/五个 job 已配置，门禁生效」 | 5 个 job 文本齐全，但 `git log` **无任何 commit**（全仓 untracked）→ **从未执行过一次**；`pg-smoke` 本机 skip | 配置 ≠ 运行 |
| 2 | 项目书 17.2（3478–3481）+ `VERIFICATION.md` 语气 | 「自动化门禁 4 条 replaces 手工对照附录」 | 实为 **2/4**：`npm license-checker` 缺；`pip-audit` 是 `|| true` 且 `requirements-pi.txt` 不存在 → 空跑 | 宣称多于证据 |
| 3 | 附录 A 表头 + `docs/licenses/README.md` §5 | 「许可证已核实/归档即可」 | 30 个包全为「已登记（原文待归档）」，`pypi/`、`npm/` **未创建**，0 份原文；`pyedmine`=UNKNOWN | 登记 ≠ 归档 |
| 4 | `docs/VERIFICATION.md` §3（16.3 #8） | 「ToolExecutor 越权拦截率 ✅（单测）」 | 单测确实覆盖 6 类拒绝；但只有 **3 个工具**、业务写操作（题目入库/attempt 写入）**仍直连 service 绕过 Executor**、无渗透用例 → 「100% 拦截率」口径被夸大 | 单测 ≠ 拦截率 |
| 5 | 项目书 13.2（3000）「全部通道必须满足 pii/异步/成本上限」 | 被当成已完成能力 | 代码齐（PII 硬闸、`next_poll_at` 状态机、`per_doc_max_credits`），但零真实通道 → `response_map` 能否抽出 `cost_credits/confidence` 从未被真实回传验证 | 无端到端证据 |
| 6 | `docs/runbooks/observability.md` §3「六条告警」 | 告警就绪 | 只有阈值与 PromQL 片段文档；**无 alerting 规则文件、无通道、无部署** | 文档 ≠ 部署 |
| 7 | `docs/runbooks/backup-restore.md` RPO/RTO | RPO≤24h / RTO≤30min | 脚本与 timer 在；文档 §5 自认「**当前未执行真实演练**」→ RTO 无实测（RPO 由 03:00 日备可推得 24h） | 目标 ≠ 验证 |
| 8 | `docs/CONTRACTS.md` 与实现 | 附录 C 字段清单 | 实测 4 项不符（`llm_call_logs` PK、`embedding_dim`、`source_block_id`、`fsrs_params` 表） | 文档漂移 |
| 9 | 项目书 15 章「V1 必须预留 10 项，成本极低」 | 十项全绿 | 8 ✅ + 2 🟡（114 工具签名只有 3 个工具遵循、115 Tools/Capabilities 两层未拆） | 基本达成，2 项留尾 |
| 10 | `docs/VERIFICATION.md` §0「容器镜像可构建 ❌」 | 自认未验 | `docker-compose.yml`/`Dockerfile` 从未构建 → 部署路径未验证（诚实标注） | 已知未验 |

> 反向低报 1 条（供 lead 纠偏）：`VERIFICATION.md` §3 说「缓存 key space 隔离未实现/未测 ❌」，实际已实现且有单测（`llm_client.py:9-10,330-336`）。

### 5.2 只有离线/测试、生产不可用

| # | 能力 | 离线/测试状态 | 生产不可用原因 | 证据 |
|---|---|---|---|---|
| 1 | 三方 KT 对比（pyBKT/csKT/PyEdmine） | `evaluation/` 框架 + 37 例测试可跑 `rule_beta/majority` | 三个 `predict()` 恒 `BackendNotReady(reason=v1_interface_only)`；`csKT/StanBKT/pykt` 0 命中；依赖未安装 | `evaluation/adapters.py:246-255`；`docs/conformance/integration-offline.md` §0 实测一致 |
| 2 | FSRS PoC | `offline/fsrs/` 14 文件 + 73 例；`--dry-run` 可跑 | 只写 `fsrs_params.json`/`calibration.csv`，**不建表不写库**；`fsrs_params` 表不存在 → 生产无从消费 | `offline/fsrs/pipeline.py:3,346` |
| 3 | 云解析全链路 | 47 例 `test_cloud_parse.py` + `http_json.py`（29 KB） | 4 通道 `enabled=false, live=false, base_url=""`，真实供应商 0 家；`pricing={}` | `defaults.json:237-337` |
| 4 | PG 专属加固（触发器/复合外键/HNSW/分区） | SQL 已写，`pg-smoke` job 已配 | 当前生产形态 SQLite（`VERIFICATION.md` §7.6 自述），002/003 在 SQLite 为 no-op；`pg-smoke` 本机 skip、GitHub 未跑 | `migrations/sql/002-005`、`003_pgvector_embedding_vec.py` |
| 5 | 向量检索 | `retrieval.py`（43 KB）+ 单测；SQLite 走 JSONB cosine | HNSW/`halfvec` 只在 PG 生效；`iterative_scan` 未设 | 13.4#23 |
| 6 | kill switch 多 worker 生效 | 单测 + 内存/Redis/DB 三级读 | 单 worker 成立；无真实 Redis 多进程验证 | 17.1#2 |
| 7 | E6 客观判分 | `projects` 模块记录 E6 证据（20 例测试） | 无编译/用例执行器，`objective` 由调用方自报 → 0.85 可自证；`attempt_events` 无 E6 事件通道（`not_supported:no_question`） | `projects/service.py:506-562`、`kernel/contracts/evidence.py:76-85` |
| 8 | 记忆三层刷新 | `memory` 模块 CRUD + 证据校验（18 例） | 无「轨迹层/摘要层/综合层」批处理，无每日/每周刷新任务 | `memory/service.py` 无批处理入口 |
| 9 | 导师长对话预算 | `budget_max_tokens` 闸门 + token 账本 | 无 tiktoken 事前裁剪/摘要压缩 → 只能事后拦 | 附录 E#5 |
| 10 | 备份/灾备 | `scripts/backup.py` + timer + `/metrics` | 只有 SQLite 快照，无 PITR；RTO 未演练 | 附录 E#2 |
| 11 | 定期巡检/成本回归/压测 | 无 | 三个脚本一个都没有 | `backend/scripts/` 7 个入口 |
| 12 | 事件总线 | 进程内 pub/sub + 单测 | 跨进程不投递（独立 worker 发布的事件 API 进程收不到） | `VERIFICATION.md` §7.12 |

---

## 6. 结论与 Top 10 仍缺

### 结论

1. **13–15 章：Wave2 是实质推进，不是纸面推进。** V1 实现率从 45% 提到 **61.2%**（63/103），缺口 54 → 40。
   最能证明这一点的四条：`WorkflowRunner`（预算①②③④⑤ 全齐、`/workflows/run|resume`）、
   生产工具注册（3 个）+ `Auditor` 结果校验、`diagnosis`（五档先验链 + 停诊规则 + 会话 API）、
   `memory`（`source_event_ids` NOT NULL + 归属校验）。
2. **16 章仍是「7 ✅ / 24 🟡 / 17 ❌ / 9 无数据」，且「可自动化」只有 3 条。** 核心不是缺代码，是缺**三个出口**：
   ① 真实通道/真实账单（16.1 全部成本、16.4 #6）；② 统计脚本（16.4 全节、16.2 七条、16.5 五条）；③ 埋点（解析耗时、纠错计时、首日反馈）。
   24 条 🟡 里 11 条「数据已在库里，只差一条 SQL/端点」——这是当前**投入产出比最高**的一块。
3. **17 章仍敞开 30 条，风险重心已从「架构」移到「外部依赖与隐私运维」。** 17.1 只剩 7 条（多为通道/账单/配置 schema 覆盖面）；
   17.2/17.4/17.5 合计 19 条，且都是「拿不到条款、没有归档、没有告警/巡检/导出」这类**非代码**工作。
4. **附录的短板集中在「归档」与「原文核验」**：A 的机制满分、归档 0 分；B 20 条全空；D 已从「6 条规则」长到 13 项，覆盖 20/31；
   E 只差 WAL-G/PITR、账单分列、tiktoken 三件。
5. **最大的元风险：整套 CI 从未运行过一次**（`git` 无 commit）。所有「门禁已配置」的结论都只在本地脚本层成立；
   `pg-smoke` 的 7 条负例在本机是 skip。**在首次 commit + 一次绿色 CI 之前，任何「门禁达标」都只能算 🟡。**

### Top 10 仍缺（按「会不会咬人」排序）

| # | 缺口 | 为什么排这里 | 关联 | 估工 |
|---|---|---|---|---|
| 1 | **云解析零真实通道 + `pricing` 空 + 无条款/账单** | 13.2 整节、16.1 七条、17.1#6/#7、17.2#1/#2、附录 A.3 全部悬空；管道写得再完整也是「成品没插电」，且**第一次真实调用就会因无定价而无法对账** | 11、12、89、13、16.1#10 | M + 商务周期 |
| 2 | **CI 从未执行 + 三条门禁缺**（pybkt 版本断言、成本回归、npm 许可证） | 所有门禁的可信度前提；`pg-smoke`/`migration-smoke` 的价值在首次运行前为 0 | 17.1#17、17.2 G3、16.4#9 | S + 一次跑通 |
| 3 | **16.1 溯源列缺 `source_block_id`，且无覆盖率/抽检/路由准确率脚本** | 三个「100%/≥95%/≥90%」指标的定义列都不存在 → 不是「没数据」而是「无法度量」 | 16.1#1/#2/#3 | M |
| 4 | **16.4 性能与成本九条**：无解析耗时字段、无预算/熔断计数、无缓存命中指标、无压测、无成本回归 | 16.4 是 9 条全红/半红；`/metrics` 只覆盖 platform 路由与 24h 聚合 | 16.4#1/#3/#4/#7/#8/#9 | L |
| 5 | **16.2 效果类七条无统计出口 + `CREDIBLE_MASS=0.90` 与「标称 95%」口径冲突** | 模型切换门槛（阶段 4 前置）无法判定；口径不先定，后面所有覆盖率数字都不可比 | 16.2#3/#4/#5/#7/#9/#12/#13 | M |
| 6 | **16.3 每周巡检缺失 + PG 加固在生产 SQLite 不生效** | 「跨 space 0 泄露」的唯一硬兜底（触发器/复合外键）在生产形态下不存在；巡检也没有 | 16.3#1/#3/#13、17.1#3 | M |
| 7 | **阶段 3 主交付不可交付**：PyEdmine/pyBKT/csKT `predict` 未实现，StanBKT/pyKT/KT² 0 命中 | 「V2 上不上深度 KT」的唯一判据；`evaluation` 框架与 37 例测试都白等模型 | 1/2/4/6/98 | L + L |
| 8 | **`fsrs_params` 表缺失 + 复习量指标缺失** | FSRS 断在「最后一米」：离线算得再好，生产也不消费；缺的「同保持率复习量」正是决策指标 | 18、97、17.3#8 | M |
| 9 | **E6 无客观判分器（`objective` 自报）** | 13.5 的 V1 替代方案是「贴输出 + 规则校验」，现在只有权重与 JSON 落库 → 0.60/0.85 可被调用方自证 | 39、102、17.4 | L |
| 10 | **隐私/运维五件套**：SSRF 校验、导出/级联清除、`gitleaks` pre-commit、`pending_confirmations.auto_expire_at`、审计分区与 parse 并发上限 | 17.4 仍敞开 6 条里 4 条源于此；17.5 仍敞开 5 条全部源于此。单条小、合计是「出事时没有闸门」 | 17.4#6/#9/#10、17.5#3/#6/#7 | M |

> 附：另有 4 条「小而硬」的欠账未进 Top 10，但都是 1 行级修复：
> `llm_call_logs` 主键补 `created_at`（16.3#27 / 15-77）、`embedding_dim` 锁列（17.1#12）、
> `iterative_scan` 设置（13.4#23）、`unstable` 进 DTO（16.2#7）。

---

### 复跑清单（本文件所有硬结论）

```bash
cd backend
.venv/Scripts/python.exe -m scripts.verify --skip-pytest      # 4 PASS / 61 表 / 15 模块
.venv/Scripts/python.exe -m scripts.check_boundaries           # 0 violations, 234 files
.venv/Scripts/python.exe -m scripts.license_check              # PASS, 22 deps
.venv/Scripts/python.exe -m alembic heads                      # 005_wave2_modules (head)
.venv/Scripts/python.exe -m pytest --collect-only -q | tail -1 # 1119 tests

# 关键事实点（0 命中即缺口）
grep -rn "source_block_id" app/                # 0 → 16.1#1 定义列缺失
grep -rn "statistical_difficulty" app/         # 0 → 13.1#5 标定目标缺失
grep -rni "ssrf" app/                          # 0 → 17.4#9
grep -rn "tiktoken" app/ offline/              # 0 → 附录 E#5
grep -rn "embedding_dim" app/ alembic/ migrations/  # 0 → 17.1#12
grep -rn "billing_ref" app/                    # 0 → 15-79
grep -rn "shared_to_space" app/ alembic/ migrations/ # 0 → 附录 D#18（已删除，达标）
grep -rn "iterative_scan" app/ alembic/        # 0 → 13.4#23
grep -n "pybkt" ../.github/workflows/ci.yml    # 0 → CI 无 pybkt 版本断言
cd .. && git log --oneline -1                  # fatal: no commits → CI 从未运行

# 新增能力落点
sed -n '58,120p' app/modules/platform/workflow.py        # 预算①④⑤ 常量
sed -n '580,620p' app/modules/platform/tool_executor.py  # 预算③ token 闸
sed -n '180,262p' app/modules/platform/tools.py          # 3 个生产工具
sed -n '78,124p' app/modules/memory/models.py            # source_event_ids NOT NULL
grep -n "PRIOR_PRIORITY" -A6 app/modules/diagnosis/contracts.py   # 五档先验链
grep -n "migration-write-scope" scripts/check_boundaries.py       # 迁移门禁
```