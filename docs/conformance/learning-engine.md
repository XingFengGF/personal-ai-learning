# 学习引擎符合性核查（项目书第 4、5、6 章：认知状态 / 冷启动 / AQSE / 复习 / 目标计划）

> **核查方式：只读。** 未修改任何源码、测试、配置、迁移或其他文档；**未启服务、未联网**。
> 仅运行了既有测试、既有门禁脚本，以及两个**仓库外**的一次性探针脚本（`%TEMP%\le_probe.py`、`%TEMP%\le_openapi.py`，只 import 纯函数 / `create_app().openapi()`，不落库、不发请求）。
>
> - **代码基准**：2026-12-05 工作树（Wave2 之后；`git` 无提交，无法 diff，故一律以当前文件内容为准）。
> - **快照时点**：后端取证 / 测试 / 探针约 **15:00–15:12**；本文件所引后端文件最后修改时间均 ≤ `2026-12-05 12:58`（`attempts/estimator.py`、`evidence.py` 为 12-04 晚间），因此后端结论不受后续改动影响。
> - **并发修改声明**：本仓库在核查期间被并行工作流修改（同一工作树、无 git 提交）。核查开始（≈15:05）时 `frontend/src` 内 `diagnosis` 命中 **0**；**15:16–15:18 有并行工作流新增了 `frontend/src/modules/diagnosis/`（8 个文件）**。凡与此相关的"无前端入口"结论已按快照时间标注，见 §0 EV-5 与 §4.2 注。本报告**未**核验该新增模块是否构建通过、是否真的挂上路由。
> - **2026-12-05 状态同步（文档同步轮）**：诊断前端已进 15:22 构建产物（`dist/assets/index-*.js` 含 `diagnosis/sessions`）；复测任务已带 `question_id`、`retest_degraded` 已有生产方；growth 快照/`top_gains`、题库分页 `total`、检索历史召回、worker `--with-services` 均已修复。详见 `docs/CONFORMANCE.md` §3 复核快照与文末"2026-12-05 状态更新"。下文相关条目的历史基线保留。
> - **项目书**：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`（3767 行），本次核对 **4.1–4.6（470–849）/ 5.1–5.4（850–923）/ 6.1–6.6（924–1133）**。
> - **条目清单**：`docs/gap/learning-engine.md` §2 明细表。**逐条重新核验，不沿用其结论**。
> - **证据优先级**：① 运行时实证（pytest / openapi / 探针数值）② 源码（文件:行）③ 测试用例名 ④ 文档自述（仅用于对比，**不作为"已实现"依据**）。
>
> - **状态**：`✅ 已实现`｜`🟡 部分实现`（能跑但缺一环/口径偏离）｜`❌ 缺失`｜`🟦 V2 计划内（不适用 V1）`｜`⬜ 明确不做（不适用）`。

---

## 0. 本次实证基线（可复跑）

| # | 命令（cwd=`backend/`） | 输出 | 用途 |
|---|---|---|---|
| EV-1 | `uv run pytest tests/modules/test_{attempts,planning,diagnosis,aqse,load}.py tests/modules/test_{event_wiring,wrongbook_sell}.py -q` | **237 passed in 260.18s**（7 个文件，230 个 `def test_`，parametrize 展开后 237 项） | 七个直接相关测试文件全绿 |
| EV-2 | `create_app().openapi()` | **162 paths / 192 operations**；`/api/v1/diagnosis/*` **7 条**、`/api/v1/planning/*` **26 条**、`/api/v1/attempts*` **7 条** | 路由真实存在，与 `GAP_ANALYSIS.md` 基线一致 |
| EV-3 | `python -m scripts.check_boundaries` | `OK: 0 boundary violations (234 files checked)` | 跨模块边界（含 `cross-module-internal-import`）未被本轮改动破坏 |
| EV-4 | 探针 `le_probe.py`（纯函数直调） | 见 §3 各表（先验链、quota、分配、eff(s)、五级映射、衰减、停诊、三档） | 关键公式**数值级**验证，不靠读代码推断 |
| EV-5 | `grep -rn "diagnosis" frontend/src`（**15:05 快照**） | **0 命中**（与 `docs/conformance/product.md` EV-4 "`/diagnosis`=0" 一致） | 当时诊断 7 路由**无前端消费者**；**15:16–15:18 已被并行工作流补齐**（`frontend/src/modules/diagnosis/`：`index.ts` 声明 `nav` + `routes`，会被 `kernel/modules/registry.ts:246-249` 的自动发现扫到）——本报告**未验证其构建与运行** |

> 说明：EV-1 会落 `backend/.pytest_cache` 与临时 SQLite（既有测试自带行为），未产生仓库业务数据变更。除此之外全部为只读。

---

## 1. 汇总

### 1.1 计数（92 条）

| 类别 | 数量 | 占 92 | 说明 |
|---|---:|---:|---|
| **✅ 已实现** | **39** | **42.4%** | 集中在 4.2 证据层、4.3 估计器、6.2.1 间隔与考试裁剪、6.2.2 先修、6.2.3 时间账本主干 |
| **🟡 部分实现** | **35** | **38.0%** | 多数是"公式对、接线缺"或"实现了另一套口径" |
| **❌ 缺失** | **13** | **14.1%** | 停诊规则（字面）、4.5/4.6、5.3 难度与干预、6.3 默认空间、6.4/6.5 目标权责与结案 |
| **🟦 V2 计划内（不适用）** | **4** | **4.3%** | 4.2 权重校准、4.4 第 3 层、5.4 影子模式、6.2.4 升级门槛 |
| **⬜ 明确不做（不适用）** | **1** | **1.1%** | 5.4 V3 Contextual Bandit |
| **合计** | **92** | 100% | — |

**实现率（两种口径，必须连读）**

| 口径 | 分母 | ✅ | 含 🟡 | 缺口 |
|---|---:|---:|---:|---:|
| 全表（含 V2/不做 5 条） | 92 | **42.4%** | 80.4% | 48 条（🟡35+❌13） |
| **V1 可验收项**（92 − 🟦4 − ⬜1） | **87** | **44.8%** | **85.1%** | **48 条（55.2%）** |

> 与源文件对账：`docs/gap/learning-engine.md` §1.1 的分节计数自身不自洽（各节行相加 = 89，状态列相加 = 90，摘要写 92），§2 明细实际 **95 行**。本报告以 §2 明细为骨架，把 3 对语义重叠项合并（`6.2.3 事务化与幂等`+`验收场景`、`6.2.3 E3 挤占`+`被动顺延`、`6.4 变更待确认`+`临时准入`）后得到 **92 条**，编号 `LE-<节>-<序>` 全文稳定可引用；合并只影响表格粒度，不改变任何判定。

### 1.2 按章节

| 章节 | 条目 | ✅ | 🟡 | ❌ | 🟦 | ⬜ | 本节结论 |
|---|---:|---:|---:|---:|---:|---:|---|
| 4.2 证据分级与权重 | 6 | 4 | 1 | 0 | 1 | 0 | 六档权重与硬拦截逐字实现；E6 仍无独立留存 |
| 4.3.1 后验与增量 | 7 | 4 | 3 | 0 | 0 | 0 | 公式/区间/幂等全对；H 未到学科级、eff_n 无消费方、无敏感性扫描 |
| 4.3.2/4.3.3 五级映射与 DDL | 6 | 5 | 1 | 0 | 0 | 0 | 阈值与失败缓冲全对；`provisional_min_independent` 未入默认配置 |
| **4.4 冷启动四层** | **12** | **2** | **8** | **1** | **1** | **0** | **第 0/2 层可用；第 1 层"有壳无核"（停诊换了规则、节点未节点化、复测不带题〔2026-12-05 已修复带题〕）；第 3 层 V2** |
| 4.5 群体校准 / 4.6 展示 | 3 | 0 | 0 | 3 | 0 | 0 | 无题目参数；展示规则仍与 4.6 相反 |
| 5.1 两阶段决策 | 7 | 3 | 4 | 0 | 0 | 0 | 硬约束 3/5 到位；学科维度**数据模型层缺失**；8 维只"有 8 个字段" |
| 5.2 任务类型策略 | 1 | 0 | 1 | 0 | 0 | 0 | 6 个 profile 只收紧筛选，不切权重 |
| 5.3 难度与干预 | 4 | 0 | 1 | 3 | 0 | 0 | 四维难度/难度档/6 步干预全缺 |
| 5.4 演进路径 | 3 | 1 | 0 | 0 | 1 | 1 | V1 边界干净，无越界 |
| 6.1 状态机与销号 | 4 | 2 | 2 | 0 | 0 | 0 | 销号主路径通了，变式销号与伴随信息仍缺 |
| 6.2.1 固定间隔 | 7 | 6 | 1 | 0 | 0 | 0 | **本轮最完整的一节**：自动排程 + 7 行更新表 + 逾期 + 考试裁剪全通 |
| 6.2.2 先修 gap | 6 | 5 | 1 | 0 | 0 | 0 | 判据/唯一权威/反向约束都对；缺"改推先修 + structural_log" |
| 6.2.3 容量账本 | 9 | 4 | 5 | 0 | 0 | 0 | 时间账本公式与幂等批落地；但多出 spec 没有的 `review` 池，"E3 可被饿死" |
| 6.2.4 FSRS | 2 | 1 | 0 | 0 | 1 | 0 | fail-closed 守得住 |
| 6.3 目标结构 | 3 | 1 | 1 | 1 | 0 | 0 | 三级结构 ✓；默认空间/子空间 ✗ |
| 6.4 目标权责 | 4 | 0 | 1 | 3 | 0 | 0 | 仍是 CRUD；待确认队列零接入 |
| 6.5 结案 | 4 | 0 | 2 | 2 | 0 | 0 | 归档=改状态位 |
| 6.6 顺延/负荷/督促 | 4 | 1 | 3 | 0 | 0 | 0 | 顺延 ✓；负荷保护换了触发条件；督促只有事件流 |
| **合计** | **92** | **39** | **35** | **13** | **4** | **1** | — |

### 1.3 与 `docs/GAP_ANALYSIS.md`（Wave2 后）对比

`GAP_ANALYSIS.md` 的口径是"345 条不扣减，另列 Wave1 ≈45–55 + Wave2 ≈60–80 = 累计 ≈105–135 条已关闭"。**本报告只核 92 条**，逐条复核结果：

| 指标 | `gap/learning-engine.md`（08:19 基线） | 本次复核（Wave2 后） | Δ |
|---|---:|---:|---:|
| 条目 | 92 | 92 | 0 |
| ✅ | 32（34.8%） | **39（42.4%）** | **+7** |
| 🟡 | 28 | **35** | +7 |
| ❌ | 27 | **13** | **−14** |
| 🟦 / ⬜ | 4 / 1 | 4 / 1 | 0 |
| V1 缺口（🟡+❌） | 55 | **48** | **−7** |

**结论：Wave2 在这 92 条上的净收益是"+7 条真关闭"，不是"60–80 条"。** ❌ 减少 14 条，但其中 7 条只是升到 🟡（有实现、差一环），真正跨过可验收门槛的只有 7 条。分节看：

| 章节 | 旧 ✅/🟡/❌ | 新 ✅/🟡/❌ | 主要变化 |
|---|---|---|---|
| 4.4 冷启动 | 0 / 3 / 8 | **2 / 8 / 1** | 先验链 0/1 层落地（+2✅）；停诊/节点/复测/三档/兜底 5 条 ❌→🟡；但**停诊规则被替换**，故留 1 条 ❌ |
| 5.1 AQSE | 2 / 2 / 2 | **3 / 4 / 0** | 冷却记账落地（❌→🟡×2）；确定性仍 ✅ |
| 6.2.1 间距 | 3 / 3 / 1 | **6 / 1 / 0** | 自动排程、pass_slow/overdue 判定、考试裁剪三条 ❌/🟡→✅ |
| 6.2.2 先修 | 4 / 1 / 0 | **5 / 1 / 0** | 唯一权威/反向约束确认为 ✅ |
| 6.2.3 容量 | 4 / 4 / 1 | **4 / 5 / 0** | quota 公式 ✅；但新发现 `review` 池挤压（新增 🟡） |
| 6.1 错题 | 2 / 1 / 1 | **2 / 2 / 0** | 销号事件链 ✅ 的一半：同题 E4/E5 通，同考点变式不通 |
| 6.6 负荷 | 1 / 1 / 2 | **1 / 3 / 0** | 负荷/再协商/督促从 ❌ 升 🟡（触发条件与动作仍偏离 spec） |
| 5.2 任务策略 | 0 / 0 / 1 | **0 / 1 / 0** | 6 profile 存在但只收紧筛选 |

> 行数口径：本节只做"旧结论 → 新结论"的对照，**不保证左右两侧条目数相同**——`5.1`（旧 6 行/现 7 行）、`6.2.2`（旧 5/现 6）、`6.2.3`（源文件自报 8 条但状态列相加为 9，现 9 条）的差异来自源文件自身的分节计数与明细行数不一致，已在附录 B 对账。

#### 1.3.1 Wave2 声明与实测的差异（本 92 条范围内）

| `GAP_ANALYSIS.md` §6 的说法 | 实测 | 差 |
|---|---|---|
| "P0-7 冷启动第 1 层诊断会话闭环 ✅ 已关闭：7 路由 + 停诊规则；无真实会话样本" | 7 路由属实；**停诊规则不是项目书 759–777 的 `S(k)` 规则**（实测 2 对/2 错/一正一负均不停诊）；"节点"是逐题行而非章节/考点簇；复测任务不带题（**2026-12-05 已修复带题**） | 只能记 **🟡（半通）**，不能关闭 |
| "P0-9 容量账本当时间账本 ✅ 已关闭：公式 + 幂等批" | 公式与 `last_request_key` 回放属实；但分配多一个 spec 外的 `review` 池（`daily_review_max`），导致 `due_recent` 拿不到 40%、`e3_retest` 可为 0 | **🟡** |
| "P1-14 AQSE 8 维 + 6 类 profile + 冷却 ✅" | 8 个分量存在但 4 个默认权重 0；spec 的"测量信息价值（不确定性）"与"认知负担/每日上限"两个目标**无对应分量**；6 profile 只收紧难度/配额/质量，**不切换权重** | **🟡** |
| "P1-15 `exam_date` + 间隔裁剪 + exam 独立池 🟡（独立池与裁剪未全做）" | **低估了自己**：`scheduler.py:214-224` 裁剪、`capacity.py:314-315,374-379` 独立池都已实现且有测试 | 应为 **✅** |
| "P1-17 负荷保护 + 督促 + 6.3 用途轴 ✅" | 用途轴（`goals.usage`）属实；负荷保护触发条件是"连续 3 天完成率 <0.6"，不是 spec 的"连续答错/耗时异常/主动反馈"，动作只有下调 `daily_minutes` | **🟡** |
| "P1-16 6.2.3 幂等批回放 ✅ Wave1 已交付" | 回放属实；但"6 个验收场景"中并发仅 SQLite 唯一约束弱保证，`deferred` 只打标不真的建顺延任务 | **🟡** |

---

## 2. 明细表（92 条）

> 列含义：**证据** = 文件:行 / 接口 / 测试名（测试名可在 `backend/tests/modules/` 直接检索）。
> `期望` 是项目书原文的可验收要点，不是本报告的主张。

### 2.1 第 4 部分 · 4.2 证据分级与权重

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-4.2-01 | 六档权重（505–521） | E1 1.00 / E5 0.95 / E4 0.90 / E6 0.85（客观）·0.60（主观）/ E2 0.40 / E3 0.20；Store 权威填充，忽略调用方权重 | `kernel/contracts/evidence.py:47-57`（表 + `E6_SUBJECTIVE_WEIGHT`）；`attempts/evidence.py:139-148,160-184`；测试 `test_weight_table_matches_project_book`、`test_weights_keep_three_decimals`；探针见 §3.3 | ✅ | — |
| LE-4.2-02 | 四口径不可互替（489–496） | `evidence_type`/`evidence_weight`/`independent_sample_count`/`mastery_level` 各列独立；权重不折算成样本数 | `attempts/models.py:177-203`（独立列）；`attempts/estimator.py:290-310`（`n_ind` 仅独立证据 +1）；`kernel/contracts/evidence.py:65-68` | ✅ | — |
| LE-4.2-03 | 进入后验的边界（489–496、563–565） | 只有 E1/E4/E5 进 Beta；E2 进辅助；E3 不进；**E6 单独保留项目证据** | `attempts/estimator.py:279-328`（E2/E3/E6 不动 A/B）；`evidence.py:174-179`（E2 写 `soft_evidence_weight`，V1 不消费）；E6 只有回放得来的 `last_objective_e6_pass_at` 内存标记（`estimator.py:317-328`） | 🟡 | E6 **无独立留存/查询面**（无表、无 endpoint），且 `objective/auto_graded` 无生产写入方 → 0.85 档实际不可达，E6 恒 0.60 |
| LE-4.2-04 | E3 与 `hint_level` 组合硬规则（497–503） | `hint_level_used ∈ {L2,L3,L4}` → 必须 E3；`viewed_solution_before_answer=TRUE` → 不得 E1/E4/E5 | `attempts/evidence.py:78-99`；`kernel/contracts/evidence.py:70-73`；测试 `test_hint_level_forces_e3`、`test_viewed_solution_forbids_independent_evidence`、`test_viewed_solution_allows_e3` | ✅ | — |
| LE-4.2-05 | 配套字段（522–531） | `evidence_weight`、`weight_source`、`hint_detail`、`parser_confidence` 第一版就建并写 | `attempts/models.py:131-151`；`evidence.py:37-40`（三位小数）、`:108-113`（V1 拒绝 `calibrated`） | ✅ | — |
| LE-4.2-06 | V2 权重校准门槛（543–545） | 某 (学科,证据类型) ≥2000 条且 ≥3 space 才可置 `calibrated` | 仅 `evidence.py:108-113` 恒拒绝；无统计脚本、无门槛检查、无分布报表 | 🟦 | V1 以"恒定拒绝"达成语义等价，不具备 V2 可运营性 |

### 2.2 第 4 部分 · 4.3.1 后验与增量

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-4.3.1-01 | 先验与封顶（567–569） | `α0=m·n0`、`β0=(1−m)n0`；`n0` 封顶 10；无先验 `Beta(1,1)`；先验不衰减 | `attempts/estimator.py:40,98-124`；`diagnosis/contracts.py:74-90`；`estimator.py:352-358`（只衰 A/B）；测试 `test_prior_caps_n0_and_falls_back_to_uniform`；探针 `prior_from_estimate(0.9,100)→α=9.0` | ✅ | — |
| LE-4.3.1-02 | 增量公式（576–587） | `A←A·λ+w·y`、`B←B·λ+w·(1−y)`、`as_of←t`，只存 A/B/as_of | `estimator.py:279-310`；`attempts/service.py:474-506`（增量）、`:508-534`（重算）；测试 `test_beta_increment_matches_formula`、`test_recompute_matches_incremental_state` | ✅ | — |
| LE-4.3.1-03 | 衰减系数与半衰期（573–574） | `λ=2^(−Δ/H)`，`H` **按学科/知识点配置**，默认 45，不由 LLM 生成 | `estimator.py:231-238`（λ）、`:461-469`（只读 `scheduler.half_life_days`，space 级）；`defaults.json:6` 全局 45 | 🟡 | 只有 space 级一个 H；`user_knowledge_states.half_life_days` 按行存但写入恒取同一 space 值，无"学科/KP→space→45"解析链 |
| LE-4.3.1-04 | 区间（584–585） | `Beta(α,β)` 的 [5%,95%] 分位，禁用近似分布 | `estimator.py:132-223`（Lentz 连分式 + 二分）；测试 `test_beta_quantiles_match_closed_form`、`test_uncertainty_decreases_with_samples`；探针 `[0.303,0.885]` | ✅ | — |
| LE-4.3.1-05 | 有效证据量（586） | `eff_n=A_now+B_now`（不含先验），**进入展示与选题** | `estimator.py:375-377` 函数存在，但**全仓 0 处调用**；`KnowledgeStateResponse` 透出的是条数 `independent_sample_count` | 🟡 | `eff_n` 无 DTO 字段、无任何消费方（"进入展示与选题"未发生） |
| LE-4.3.1-06 | 幂等与更正（565） | 同一 `client_attempt_id` 只入账一次；更正走反向事件 | `attempts/service.py:685-697,892-931,944-1056`；`models.py` 唯一约束；测试 `test_idempotent_client_attempt_id_returns_existing_event`、`test_correct_voids_original_and_rolls_state_back`、`test_correction_is_idempotent` | ✅ | — |
| LE-4.3.1-07 | 半衰期敏感性分析（573–574） | 对 {30,45,90} 扫描并报告 | `evaluation/schemas.py:116`、`contracts.py:185`、`cli.py:183` 只把 `half_life_days` 当**单值入参** | 🟡 | 无 `--sweep`、无三档对比产出、无"哪个 H 更准"的报告段 |

### 2.3 第 4 部分 · 4.3.2 五级映射 / 4.3.3 状态表

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-4.3.2-01 | 优先级 1 迁移掌握（603–605） | 熟练 + 60 天内 E5 通过（或客观 E6 通过） | `estimator.py:500-508`、`:537-559`（60 天窗）；测试 `test_mastery_mapping_transfer`；探针 `transfer` | ✅ | — |
| LE-4.3.2-02 | 优先级 2 熟练掌握（606） | `n_ind≥4` 且存在 E4 通过且 `lo≥0.60` | `estimator.py:500-509`；测试 `test_mastery_mapping_proficient` | ✅ | — |
| LE-4.3.2-03 | 优先级 3 基本掌握（607） | `n_ind≥3`、`p≥0.70`、`lo≥0.50` | `estimator.py:509-514`；测试 `test_mastery_mapping_basic` | ✅ | — |
| LE-4.3.2-04 | 优先级 4/5 初步理解与未掌握（608–609） | (n_ind≥1 且 p≥0.40) 或 有 E2/E3 记录 → 初步理解；其余未掌握 | `estimator.py:515-518`、`:313-316`；测试 `test_mastery_mapping_preliminary_by_probability_and_by_e2`、`test_mastery_mapping_unmastered` | ✅ | — |
| LE-4.3.2-05 | 失败缓冲（611–613） | 单次失败降一级（下限初步理解）；连续两次至多初步理解，`p<0.40` 落未掌握 | `estimator.py:520-534`；测试 3 条；探针 `single_fail→basic`、`double_fail→preliminary`、`double_fail_low_p→unmastered` | ✅ | 实现比字面更保守（连续两次 + p<0.4 **强制** unmastered），属合理加强，建议登记为"实现加强项" |
| LE-4.3.2-06 | 阈值配置化 + 4.3.3 DDL（615–657） | 阈值全进 `ConfigRegistry` 可热更；状态表列齐全 | `defaults.json` `mastery_mapping` 8 键；`estimator.py:413-455`；`attempts/models.py:157-237`（22 列齐，`unstable`/`provisional`/`sched_*`/`prior_*`/`estimator_version`/`schema_version` 全在） | 🟡 | ① `provisional_min_independent` 硬编码默认 2（`estimator.py:427,454`），**未进 `defaults.json`**；② `evid_a/b` 用 `Float` 而非 `NUMERIC(10,4)`；③ `canonical_concept_id` 恒 NULL（与 8.x 评审后填写一致，非本节缺口） |

### 2.4 第 4 部分 · 4.4 冷启动四层（12 条）

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-4.4-01 | 第 0 层降级链算法（692–712） | imported（正确率收缩 [0.1,0.9]、`n0=min(0.5×题量,10)`、0.45）/ self_report（m∈{0.3,0.5,0.7}、n0=2、0.30）→ graph_topology（Beta(1,1)、0.35）→ peer_aggregate（≥30、`n0=min(n/3,10)`、0.25）→ llm_draft（0.15）→ uniform | `diagnosis/prior.py:93-251`；`diagnosis/contracts.py:40-56`；测试 8 条（`test_prior_*`）；探针见 §3.1（imported 0.9/10/0.45 压制 self_report；`n=10` 的 peer 被拒；llm_draft 忽略 0.99 → m=0.5） | ✅ | 算法档位完整且数值正确；**但** `llm_draft` 缺 706 行的"进 pending_confirmations、人工确认后才落库"闸门与"每学科抽检 10 边+5 节点、错误率>20% 停用"规则（见 §4.1） |
| LE-4.4-02 | 第 0 层接线到状态写入（723–728） | 新建状态行时按降级链写 `prior_alpha/beta/source/confidence/version` | `attempts/module.py:67-89`（依赖倒置 provider）、`:173-179`（`prior_provider=_diagnosis_prior_provider(ctx)`）；`attempts/service.py:350-397`（`_new_row` + `await`）；测试 `test_attempts_first_answer_uses_imported_prior`、`test_prior_signal_service_reads_db_and_upserts` | ✅ | 钩子已插电（旧缺口 Top10-#1 关闭） |
| LE-4.4-03 | 第 0 层三条硬约束（713–721） | ① LLM 不出条件概率 ② 先验只用于候选排序、禁渲染成百分比 ③ 导入须记 `source_ref`/版本 | ① `prior.py:195-211` 强制 m=0.5；③ `knowledge/models.py:97`、`importers/taxonomy.py:17-25`；② **无消费方**：`prior_confidence` 全仓只写不读 | 🟡 | 约束②未实现：先验置信度既不进排序 tie-break，也不进展示策略 |
| LE-4.4-04 | 第 1 层 诊断节点与预算（737–743） | 诊断单元=章节/考点簇（每学科 6–10 个）；每节点 2–3 题；单 session ≤20 题；≤3 session；节点优先级=考试权重×拓扑靠前；惰性细化 | `diagnosis/models.py:94-137,140-154`（session/node 两表）；`diagnosis/service.py:576-643`（budget=min(20,配置)、max_sessions、409 冲突）；`selection.py:28,88`（`max_per_knowledge_point=3`）；测试 `test_max_sessions_limit`、`test_question_budget_cannot_exceed_twenty`、`test_active_session_is_unique_per_stage` | 🟡 | **"节点"没节点化**：`diagnosis_nodes` 是"每题一行"的作答记录，不是章节/考点簇；无 6–10 节点的聚合、无"每节点 2–3 题"下限、无节点 `exam_weight`、无拓扑序优先级 |
| LE-4.4-05 | 第 1 层 诊断选题（745–754） | `q_j=clamp(p_k−γ(d_j−0.5),0.05,0.95)`，γ=0.5 可配；取 `\|q−0.5\|` 最小；tie-break 拓扑>考试权重>题型未出现>种子；受 5.1 冷却与复测窗口约束 | `diagnosis/selection.py:36-52`（公式，探针 `p=0.7,d=0.2→0.85`、`d=0.9→0.5`、`d=None→0.7`）、`:81-127`（确定性链：\|q−0.5\| → 题型未出现 → 难度 → id）；`service.py:691-712` | 🟡 | tie-break 缺"先修拓扑靠前"与"节点考试权重"两档（模块刻意不依赖 `knowledge`，已在 `selection.py:11-14` 自述）；**未接 5.1 的冷却/复测窗口**（诊断选题不查 `attempt_events`） |
| LE-4.4-06 | 停诊规则（759–777） | 取 `S(k)`=本次 session 内 E1/E5 子序列（相邻 ≤7 天、遇 E3 断开）；末尾 2 项全对 → 停诊+1 题变式；全错 → 停诊+**更易**变式；一正一负 → 不停诊、标 `unstable`、最多再 2 题 | 实现是**另一套规则**：`diagnosis/stop_rules.py:101-147`（①题量 ②区间半宽<0.15 ③预测连击 3 ④超 10 分钟 ⑤用户停）；`models.py:48-54` 的 `STOP_REASONS` 与 spec 无交集 | ❌ | **字面规则 0 行**：无 `S(k)`、无 7 天窗口、无 E3 断开、无"末尾 2 项"判定、无"全错优先更易题"、无"一正一负最多再 2 题"。探针实测：2 连对（含预测）不停诊、2 连错不停诊、一正一负不停诊（仅 3 连击才停）。替代规则本身可跑且有 4 条单测（`test_stop_rule_*`），但**不能算 4.4 停诊条件已实现** |
| LE-4.4-07 | `unstable` 与 provisional（774–781） | `unstable` 独立标记、API 单独返回；停诊结论 `provisional=TRUE` 不阻塞；24h 变式复测后转 confirmed 或改判 | `diagnosis/service.py:438-440`（`unstable = 末尾两次不同`）、`:463-500`（写 verdict，`is_provisional=True`）、`schemas.py:95-103`（DTO 透出 `unstable`）；`attempts/service.py:454-461`（状态表也有 `unstable`） | 🟡 | ① `unstable` 定义简化（无 7 天窗、无 E3 断开）；② `is_provisional` **全仓无一处改为 False**（`grep is_provisional=False` = 0），复测完成后不会转 confirmed/改判；③ attempts 的 `KnowledgeStateView`/`KnowledgeStateResponse` 仍不透出 `unstable` |
| LE-4.4-08 | 三档粗分类输出（796–797） | 只输出"大概率会/大概率不会/说不准"+`unstable`/`provisional`，**不给百分比** | `diagnosis/stats.py:184-199`（三档 + 半宽>0.25 归"说不准"）；`models.py:44-45` CHECK；`api.py:209-223` | 🟡 | 三档存在，但 `VerdictEntryOut`（`schemas.py:95-103`）**同时返回 `mastery_estimate` 与 `uncertainty` 浮点**，直接违反 797 行"不给百分比"（并行新增的前端 `modules/diagnosis/format.ts:111-116` 已把 uncertainty 转成"证据较充分/一般"等文字，但**API 契约层的浮点仍在**） |
| LE-4.4-09 | 变式复测选题（783–794） | 4 硬（同 KP / `variant_group` 不同 / 难度差≤0.1 / 近 `c_r` 轮未出现）+ 1 软（题型优先不同） | `questions/variants.py:230-261`（`variant_for_retest`：有变式→返回首个；无→`degraded=True`）、`:380-405`（24h 已答冷却读 `attempt_events`）；路由 `POST /questions/{id}/variant-for-retest`；测试 `test_variant_for_retest_*` | 🟡 | **已修复（2026-12-05）**：`planning/tasks.py::create_retest_task` 现收 `question_id`（写入 payload），`planning/module.py:156-176` 已把 `attempt.recorded` 的 `question_id` 透传给复测任务；变式仍由调用方经 `POST /questions/{id}/variant-for-retest` 选后回填（planning 不直接调变式服务）。历史基线：① **未接进复测任务**（`planning/tasks.py:519-564` 不收 `question_id`，`planning/module.py:156-176` 不调变式服务）→ 复测带题率 **0%**；② 无 `variant_group` 概念（用人工 `question_variants` 连边替代，不同情境/载体不可判定）；③ 未校验同知识点、未校验 `\|Δd\|≤0.1`；④ 冷却按 24h 而非 `c_r` 轮；⑤ 无"题型优先不同"软规则 |
| LE-4.4-10 | 兜底与降档（789–794） | 找不到变式 → 24h 原题复测，`is_retest=TRUE`、`retest_degraded=TRUE`、`weight_source='degraded'`、E4 0.90→0.80 | `planning/tasks.py:535-564`（24h、幂等、`is_retest=True`）；`attempts/evidence.py:171-172`（degraded −0.10）；`evidence.py:101-106`（`is_retest` 必带 `parent_attempt_id`）；测试 `test_degraded_retest_weight_is_base_minus_010`、`test_retest_requires_parent_attempt` | 🟡 | **已修复（2026-12-05）**：`retest_degraded` 已写入复测任务 payload（`planning/tasks.py:174` `_retest_payload`），`attempts/service.py:118` 把它翻成 `weight_source=DEGRADED`（−0.10），降档可审计。历史基线：`retest_degraded` **全仓 0 命中**（无列、无字段）；`WeightSource.DEGRADED` **无生产写入方**（只有测试显式传）→ 折扣机制"永不触发"，降档不可审计 |
| LE-4.4-11 | 第 2 层 早期运行期（799–808） | Beta 后验主力；答错时**先查先修节点状态**，不自动推断下游遗忘 | `planning/scheduler.py:228-269`（`prereq_gap` 唯一实现）；`planning/selector.py:645-648`（选题前过滤）；测试 `test_prereq_gap_does_not_cascade_to_unrelated_nodes` | 🟡 | 无"作答后 → 查先修 → 抑制下游/提示/改推"的运行时动作（`prereq_gap` 只在选题过滤被调用，作答链路 `planning/module.py:178-211` 不调） |
| LE-4.4-12 | 第 3 层 成熟期切换（810–827） | `n_ind≥200 且 coverage≥0.6`；影子 ≥2 周；三档指标全胜；ECE 相对降≥15% 且绝对≤0.05（bootstrap 下界） | `evaluation` 有指标与 bootstrap，但**无 `knowledge_coverage`**（`grep` 仅命中 `posterior_coverage`，同名不同义）、无开关、无影子分流（`evaluation/contracts.py:307` 自述 V1 不做 `shadow_compare`） | 🟦 | V2 前须先定义 coverage 的分子分母 |

### 2.5 第 4 部分 · 4.5 群体校准 / 4.6 展示规则

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-4.5-01 | 群体校准与个人状态（834–836） | 共享经校准的**题目参数**与模型参数；个人独立状态；数据不足自动降级并展示不确定性 | 个人状态独立 ✓（`user_knowledge_states` 无 `space_id`，`attempts/models.py:157-175`）；**题目参数不存在**：`questions/models.py:125` 只有单一 `difficulty`，`question_profiles_uqfp:267-291` 只有 `difficulty_source` | ❌ | 无区分度/猜测率/标定版本/样本量，无标定流程与回写 |
| LE-4.6-01 | 分级展示（842–846） | **简单模式默认**（"目前做了 3 题，估计还不太准"）；详细模式可切换（`mastery_prob`/`uncertainty`/`sample_count`/`estimator_version`） | 前端默认即百分比+徽章：`DashboardPage.tsx:226-234`、`MasteryBar`；`grep display_mode` 全仓 0；后端无 `display` 段 | ❌ | 无模式开关、无文案模板、无 user/space 配置项；详细模式所需的 `estimator_version` 也未进 `KnowledgeStateResponse` |
| LE-4.6-02 | 禁止统计术语直出（840） | 不得直接向用户展示"置信区间""不确定性 0.73" | `DashboardPage.tsx:234`（`percent(mastery_prob)`）；`PracticePage.tsx:940`（"后验 xx.x% · 独立证据 n 条"）；`AssessmentReportPage.tsx:389`（"不确定性 0.xx"）；`attempts/api.py:140-150` 直出 `uncertainty` | ❌ | 默认界面就是统计数字，比 4.4 之前更"详细"（Wave2 新增的测评报告页也直出） |

### 2.6 第 5 部分 · 5.1 两阶段决策

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-5.1-01 | 硬约束：学段/学科/范围 + space 隔离（859） | 学段、学科、范围三者匹配，叠加 `space_id` 隔离 | `selector.py:617-623`（stage 比对）；题库可见性做 space/scope 隔离；测试 `test_aqse_excludes_stage_mismatch` | 🟡 | **学科维度在数据模型层不存在**：`QuestionCandidate`（`kernel/contracts/selector.py:13-20`）与 `QuestionInfo`（`questions/contracts.py:18-33`）都没有 `subject` 字段，`list_candidates` 也不收 subject → 同 stage 下跨学科候选可入选 |
| LE-5.1-02 | 硬约束：必要先修复用 `prereq_gap()`（860–861） | 唯一权威，不得第二套阈值 | `planning/container.py:129`（注入同一实例方法）；`selector.py:366-388,645-648`；测试 `test_aqse_calls_the_single_prereq_gap_implementation` | ✅ | — |
| LE-5.1-03 | 硬约束：质量 A/B + 难度 range（862–863） | 正式测评仅 A/B；难度落在 space `difficulty_range` | `selector.py:553-566`（formal types：exam/exam_prep/assessment/formal_assessment/retest）、`:294-317`（range 只能收窄）；测试 `test_aqse_formal_assessment_excludes_quality_c`、`test_task_profile_difficulty_only_narrows` | ✅ | — |
| LE-5.1-04 | 硬约束：时间与考试范围匹配（864） | 排除超出可用时间/不在本次考试范围的题 | 考试范围只进**排序**（`ranking.py:183-207` + `selector.py:478-497` 的 off-scope factor 0.5），不是硬过滤；无"剩余可用分钟"上限 | 🟡 | 无时间预算过滤；考试范围越界的题仍可入选（只降分） |
| LE-5.1-05 | 短时重复 + 冷却 `c_r`（865–866） | 未到复测窗口的原题不出；同题型/KP 在 `c_r` 轮内不重复 | `selector.py:421-449`（批量读 `attempt_events` 最近作答时间，只读 Core 镜像）、`:581-586,635-644`（`cooldown_days` + profile `exclude_recent_days`）；测试 `test_cooldown_days_excludes_recent_answers_and_defaults_off`、`test_cooldown_reads_attempt_events_through_the_read_only_lookup` | 🟡 | `c_r` **轮**记账仍缺：`cooldown_rounds` 默认 0，`metadata.cooldown_rounds_remaining/last_seen_rounds_ago` 仍靠调用方喂（`selector.py:390-401`）；"未到复测窗口的原题不出"没有专门判定（只靠通用 N 天窗） |
| LE-5.1-06 | 第二层：8 个排序目标 + 策略热更（868–879） | 薄弱+不确定性、测量信息价值、预期收益、遗忘风险、目标匹配、时间成本、认知负担/每日上限、训练多样性；不同任务不同策略 | `ranking.py:33-43`（8 个分量 + `DEFAULT_WEIGHTS`）、`:211-266`（加权和）；`defaults.json` `aqse.weights`；测试 `test_eight_dimensions_and_legacy_weight_share` 等 8 条 | 🟡 | 分量映射不齐：**"测量信息价值（不确定性）"与"认知负担/每日上限"无对应分量**；新增的 `prereq_readiness`/`difficulty_fit`/`novelty` 不在 spec 的 8 目标里；4 个新分量默认权重 0（"有 8 个字段"≠"8 个目标都在用"）；**策略不按任务类型切换权重**（见 LE-5.2-01） |
| LE-5.1-07 | 确定性可复现（879、905） | 同输入字节级同序 | `selector.py:690-699`（`(-score, question_id)`）、`capacity.py:290-295`（含 total tie-break）；测试 `test_ranked_output_is_byte_identical_across_calls`、`test_aqse_ordering_is_deterministic` | ✅ | — |

### 2.7 第 5 部分 · 5.2 / 5.3 / 5.4

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-5.2-01 | 六类任务各自优先项（881–890） | 知识学习→先修/理解/漏洞；能力训练→认知操作/测量价值；综合应用→多知识组合；测评→信息量/覆盖；复习→遗忘风险/不确定性；考试准备→范围/题型分布/时间效率 | `selector.py:72-109` 六个 profile；`defaults.json` `aqse.task_profiles`；测试 `test_six_task_profiles_filter_differently`、`test_task_profiles_have_six_builtin_defaults` | 🟡 | profile 只能设 `difficulty_range`/`max_per_kp`/`exclude_recent_days`/`quality_floor`（`selector.py:262-278`），**不能设各自权重或额外硬约束**；"考试准备"没有题型分布/时间效率，复习没有遗忘风险优先项 |
| LE-5.3-01 | 难度四维分解（894–895） | 知识难度 + 认知复杂度 + 操作复杂度 + 综合程度，动态预测并考虑近期稳定性 | `questions/models.py:125` 单一浮点；`grep cognitive_complexity` = 0 | ❌ | 无四维字段/组合公式/稳定性修正 |
| LE-5.3-02 | 用户可选难度档（895） | 简单/适中/挑战，手动调整后系统**暂时尊重** | `grep difficulty_preference` = 0；无接口、无字段、无过期时间 | ❌ | 完全缺失 |
| LE-5.3-03 | 能力训练暴露漏洞的 6 步流程（897–899） | 暂停→判真缺口→提示→建议切知识训练→保留进度→返回 | `tutor/api.py:394-402` 只有会话级 `pause`；`tutor/progress.py:144-242` 只判"无进展"（会话内提示升级），无任务级暂停/切换/保留/返回 | ❌ | 6 步全缺，且能力训练任务类型在 planning 里只有 `ability` 计数，无"暴露漏洞→干预"链路 |
| LE-5.3-04 | 一次偶发失误不认定（898） | 单次失败不得直接认定知识缺口 | 间接满足：`prereq_gap` 要求 `n_ind≥2`（`scheduler.py:260-263`）；映射失败缓冲（`estimator.py:520-534`）；测试 `test_prereq_gap_requires_two_independent_samples` | 🟡 | 缺"能力训练场景"的判定函数（现有两处都不是该场景） |

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-5.4-01 | V1 = 确定性硬约束 + 规则排序（905） | 权重可热更，无学习型排序 | `ranking.py:67-90`（归一化）；`selector.py` 无模型调用 | ✅ | — |
| LE-5.4-02 | V2 = 收益预测 + 影子模式（906） | Shadow Mode 分流评估 | `strategy_experiments`/`experiment_assignments` 表已建（Wave2），但无影子分流、无收益预测 | 🟦 | — |
| LE-5.4-03 | V3 = 受约束 Contextual Bandit（907–920） | 延迟反馈/动态人群/冷却/双层 + 延迟保持率奖励 | 无实现（`grep bandit` 0 命中） | ⬜ | 明确不做，且**无越界实现**（这点是好的） |

### 2.8 第 6 部分 · 6.1 状态机与销号

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-6.1-01 | 五级状态与 4.3.2 一致（928–936） | 判定规则同 `mastery_mapping`，无第二套 | `estimator.py:477-534` 唯一产出点；`attempts/service.py:442-459` 只赋值 | ✅ | — |
| LE-6.1-02 | 错题销号硬规则（938–940） | 看解析重做对只到"初步理解"；**必须**一次无提示延迟复测**或**同考点变式独立通过才移出高频错题；销号只看 E4/E5 | `questions/wrongbook.py:226-247`（订阅 `attempt.recorded`）、`:299-345`（答错自动收录，唯一约束幂等）、`:350-374`（仅 E4/E5 通过删行 + `wrongbook.sold`）；`questions/module.py:44-52`（真实订阅装配）；测试 `test_wrongbook_sell.py` 22 例 | 🟡 | 只覆盖"同题 E4/E5"一条路；**同考点变式（另一道题）不销号**（`_sell` 按 `question_id` 精确删）。"看解析重做对→初步理解"由映射保证 ✓ |
| LE-6.1-03 | 伴随信息（942） | 掌握概率/不确定性/独立次数/提示后表现/下次复测/题型情境/遗忘风险 | ①②③ 有；④ `soft_evidence_weight` 有但无聚合视图；⑤ `next_review_at` 现由自动排程写入（`attempts/module.py:135-145`）；⑥⑦ 无 | 🟡 | 缺"提示后表现"按 KP 的聚合、缺遗忘风险派生值、缺题型情境维度 |
| LE-6.1-04 | 不混成总分（944） | 掌握/能力/遗忘风险/短期表现分开建模 | 三张表分开（`attempts/models.py:157-249`）；`user_capability_states` 仍是空占位 | ✅ | 结构正确（能力估计本身属 V2） |

### 2.9 第 6 部分 · 6.2.1 固定间隔

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-6.2.1-01 | 调度单元与状态列 + 作答触发（960–961） | 单元 `(user,kp)`；`sched_step`/`next_review_at` 落库；作答后自动算下一次 | `planning/auto_schedule.py:99-166`（读状态 → 映射事件 → `fixed_interval_due` → 发布 → 建任务）；`planning/module.py:142-211`（订阅 `attempt.recorded`）；`attempts/module.py:92-157`（订阅 `review.scheduled` 回写）；测试 `test_review_event_mapping_follows_6_2_1_table`、`test_attempt_scheduler_creates_idempotent_review_task`、`test_event_wiring.py` 14 例 | ✅ | 旧 Top10-#4"作答后不自动排程"已关闭 |
| LE-6.2.1-02 | 间隔表与 `eff(s)`（963–966） | `[1,3,7,14,30,60]`、`interval_scale`（初中 0.8/大学 1.0）、`eff=max(1,round(...))` | `intervals.py:94-107`（half-up）；`defaults.json:3-5`；space 覆盖；测试 `test_fixed_interval_*` 5 条；探针 `0.8→[1,2,6,11,24,48]`、`1.0→[1,3,7,14,30,60]` | ✅ | — |
| LE-6.2.1-03 | 更新规则 7 行（968–979） | 首次/E3→0；通过(≤2×预计)→+1；通过但超时→不变；E5→+2；E2→不变；失败→−2(下限0)；逾期通过→不升级 | `intervals.py:122-148`；`auto_schedule.py:36-74`（含 `pass_slow` 由 `duration_ms > 2×expected_sec` 自动判定、`overdue_pass` 由 `now > due+eff(s)` 自动判定）；测试 `test_step_transition_table_6_2_1`；探针 `s=3`：pass→4、pass_slow→3、E5→5、E2→3、fail→1、overdue_pass→3、E3→0 | ✅ | 7 行逐行一致；"耗时≤2×预计"与"逾期"判定本轮已补 |
| LE-6.2.1-04 | 逾期不自动降级（981） | 逾期本身不降级，只有复习失败才降 | `auto_schedule.py:65-74`（逾期→`overdue_pass`，step 不变）；无任何"按逾期天数降级"的代码路径 | ✅ | — |
| LE-6.2.1-05 | 考试倒计时（982–983） | `eff(s) ← min(eff(s), max(1, floor(days_to_exam/2)))` | `planning/models.py:207-232`（`exam_dates` 表）；`scheduler.py:214-224`（裁剪 + 不超过考试日）；`tasks.py:614-712`（CRUD）；测试 `test_fixed_interval_due_clipped_to_exam_date`、`test_past_exam_date_does_not_distort_schedule`、`test_no_exam_keeps_previous_behaviour` | ✅ | 旧 Top10-#10"考试维度完全不存在"已关闭 |
| LE-6.2.1-06 | 可复现与唯一后端（954–957） | 每任务记 `scheduler_algorithm`/`version`/`schedule_reason`；前端不算 | 三列在 `planning/models.py:138-144`、`attempts/models.py:215-221`；前端无算法代码 | 🟡 | **`schedule_reason` 只在顺延/放弃时写**（`tasks.py:908,1104`）；自动生成的 review/retest 任务该列为 NULL（原因只在 `payload.source_event`）→ 6.2.3 "可观测性"要求的"规则多少"不可下钻 |
| LE-6.2.1-07 | E3 强制 24h 复测（973） | E3 后 `s=0`，24h 内必须复测 | `tasks.py:519-564`（默认 `now+24h`、同 KP 幂等）；`module.py:156-176`（`requires_variant_retest` 触发）；`attempts/service.py:809`（E3 打标）；测试 `test_create_retest_task_is_idempotent`、`test_e3_marks_variant_retest_required` | ✅ | 定时与幂等正确；**已修复（2026-12-05）：任务已带 `question_id`，`retest_degraded` 由 payload 标记驱动（见 LE-4.4-09/10）**（历史基线：见 LE-4.4-09） |

### 2.10 第 6 部分 · 6.2.2 先修感知调度

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-6.2.2-01 | 判据（994–995） | `prereq_gap(p) = (n_ind≥2) AND (mastery < prereq_floor)`，floor 默认 0.35 | `scheduler.py:228-269`（`DEFAULT_PREREQ_FLOOR=0.35`、返回 `floor−mastery` 的最差值） | ✅ | — |
| LE-6.2.2-02 | 证据不足不抑制（997–998） | `n_ind<2` 一律不判"塌了" | `scheduler.py:260-263`；测试 `test_prereq_gap_requires_two_independent_samples` | ✅ | — |
| LE-6.2.2-03 | 抑制 + 改推先修 + 记 `structural_log`（1000–1004） | 抑制 `k` 的 boost（置负）；把 `p` 的复习任务入队，`reason='prerequisite_gap'`；记结构日志 | `selector.py:645-648` 只做"排除"（等价无限负 boost） | 🟡 | 无"改推 `p` 入队"、无 `reason='prerequisite_gap'` 的任务、无 `structural_log`（`grep structural_log` = 0）；`priority_boost` 没有负数通道（`candidate_from_task` 只 `+1.0`） |
| LE-6.2.2-04 | 唯一权威（1006–1008） | 先修是否达标只由 `prereq_gap()` 判定；5.1 必须调同一函数 | `container.py:129`；测试 `test_aqse_calls_the_single_prereq_gap_implementation` | ✅ | — |
| LE-6.2.2-05 | 反向约束 + 单测（1009–1010） | 禁止自动推断全部下游遗忘，必须逐个抽样；单测必须覆盖 | `scheduler.py:242-269`（只查先修、不反向传播）；测试 `test_prereq_gap_does_not_cascade_to_unrelated_nodes` | ✅ | — |
| LE-6.2.2-06 | FSRS 换判据需另发版本（1011–1012） | 不得在 V1 混用 `stability` | `scheduler.py:157-163,206-210`（`scheduler_poc.enabled` fail-closed → `ValidationFailed`）；测试 `test_scheduler_poc_must_stay_disabled`；`offline/fsrs` 与 `app/**` 隔离 | ✅ | — |

### 2.11 第 6 部分 · 6.2.3 容量账本（9 条，含 2 处合并）

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-6.2.3-01 | `raw_capacity` 时间账本（1017–1024） | `available_minutes`→`avg_sec[c]=EMA(近30条)`→`weighted_avg_sec`(7 日占比)→`completion_factor=clamp(完成率,0.5,1)`→`raw=floor(...)`→`quota=min(raw, cap 和)` | `capacity.py:87-168`（`weighted_average_seconds`/`compute_completion_factor`/`compute_raw_capacity`/`compute_quota`）；`scheduler.py:733-803`（生产投影，读 7 日统计 + 账本 EMA + 默认 180s）、`:805-851`（`record_duration` EMA 写入，`tasks.py:854` 在完成时调）；`defaults.json` `capacity`；测试 `test_time_ledger_formula_matches_hand_calculation`、`test_capacity_quota_reads_time_ledger`、`test_time_ledger_columns_are_persisted`、`test_completion_updates_used_minutes_and_duration_ema` | ✅ | 公式落地（旧 Top10-#5 关闭）。**注**：`capacity.py:150-168` 的 `compute_quota()` **只有测试调用**，生产走 `scheduler._project_time_ledger` 的内联同公式（双实现漂移风险，见 §4.2） |
| LE-6.2.3-02 | 六类软上限（1026–1035） | overdue 50% / due_recent 40%（含逾期≤2天）/ e3_retest 15% / exam_prep 40%（仅距考≤30天）/ new `daily_new_max` / ability 填充+保底；cap 单类上限不可叠加 | `capacity.py:302-320`（比例 cap + exam 独立池）、`:210-240`（`exam_prep_ratio`，>30 天为 0）、`:323-428`（逐类分配）；测试 `test_capacity_caps_and_quota_are_never_exceeded`、`test_exam_prep_pool_is_not_squeezed_by_daily_other_max` | 🟡 | 实现**多出一个 spec 没有的 `review` 池**（`domain.py:43-50,75-82`：overdue/due_recent/e3_retest 共享 `daily_review_max=40`）。探针（quota=65、六类各 100 候选）：实测 `overdue 32 / due_recent **8** / e3_retest **0** / exam 0 / new 15 / ability 10`——`due_recent` 拿不到 40%（26），`e3_retest` 被压到 0，而 spec 的伪代码里 `remaining` 只受 quota 约束（应为 32/26/7）。另：`exam_prep_ratio` 在考前后 14 天会线性上浮至 2×（`capacity.py:226-240`，探针 days=10 → 0.5231），超出 spec 的固定 40% 口径 |
| LE-6.2.3-03 | 能力训练保底（1037–1039） | 本周 ability < `ability_min_per_week`(2) → `reserve=max(1, 10%×quota)` | `capacity.py:358-363`；`scheduler.py:681-697`（近 7 日计数）；测试 `test_ability_reserve_prevents_starvation`；探针 quota=65 → `reserve=6`，ability 实得 10 | ✅ | — |
| LE-6.2.3-04 | 分配循环与断言（1041–1053） | 逐类 `n=min(eligible,cap,remaining)`；`sum(alloc) ≤ daily_quota` | `capacity.py:390-420`；探针 `sum=65=quota`（无越界）；测试 `test_overflow_is_deferred_not_an_error`、`test_allocation_order_is_deterministic` | ✅ | — |
| LE-6.2.3-05 | E3 不突破总量 + 容量不足建顺延任务并记原因（1055）/ 被动顺延 +1 档（1062–1063） | E3 不得挤爆 quota；挤不下要**创建顺延任务并写原因**；顺延任务打 `defer_reason='capacity'`，次日优先级 +1 档 | `tasks.py:1308-1321`（deferred 只打 `defer_reason='capacity'` + `payload.deferred_by`，**不改 `due_at`、不建新任务**）；`:1365-1367`（`defer_reason=='capacity'` → `priority += 1.0`）；测试 `test_capacity_allocate_*` | 🟡 | `+1 档` 实现 ✓、E3 在 quota 内 ✓；但"创建顺延任务"仍只是"给原任务打标"（与旧报告同一偏差，未修）→ 用户看不到被顺延到哪天 |
| LE-6.2.3-06 | 事务化与幂等 + 验收 6 场景（1056–1060） | `(user,ledger_date)` 唯一；单事务 `SELECT…FOR UPDATE`；**重复请求幂等返回同一批**；6 场景可验 | `scheduler.py:336-375`（`last_request_key` 命中即 `_replay`，现在**返回同一批**而非空批）、`:652-664`（`with_for_update`）、`:886-963`（dialect upsert）、`:592-619`（request_key 指纹）；测试 `test_same_allocation_request_is_idempotent`、`test_capacity_ledger_is_unique_per_account_day`、`test_repeated_allocation_same_day_respects_ledger`、`test_temporary_daily_minutes_override` | 🟡 | 幂等回放与"临时下调时长"本轮已可验（✅ 部分）；仍欠：**并发分配**只有 SQLite 唯一约束 + 方言 upsert 的弱保证（无 PG 并发用例）；"考前模拟套卷占用"只有比例测试，无"套卷分钟折算题数"（`exam_prep` 仍按题数配额，未按 `套卷分钟 ÷ avg_sec[exam]` 折算） |
| LE-6.2.3-07 | 连续顺延 ≥3 天 → 负荷再协商 + 三选项写待确认队列（1064–1067） | 展示积压结构；三选项（提高时长/下调目标/顺延期限）；用户选择后**写入待确认队列** | `tasks.py:869-951`（顺延 + `postponed_count` + `nudge` 事件）、`:970-1131`（三选项：postpone/reduce/drop，均写 `accountability_events`）；测试 `test_load.py` 7 条 | 🟡 | ① 触发是 `postponed_count >= 3` **累计**，不是"连续 3 个自然日"；② 三选项是"顺延/减量/放弃"，与 spec 的"提高每日时长/下调目标/顺延期限"不同；③ **不写 `pending_confirmations`**（`planning` 全模块不 import 该服务），只写自己的 `accountability_events` |
| LE-6.2.3-08 | 统一调度公式（1069–1075） | `next_batch=⋃ sort_by(due_at − priority_boost)[:alloc]` | `capacity.py:290-299`（`(due, -priority, kp, question_ids)`），`-priority` 等价 `due − boost`；tie-break 全序稳定 | ✅ | — |
| LE-6.2.3-09 | 可观测性（1077–1078） | 每个 `due_at` 可下钻：步级与规则、boost 加了多少、是否被容量裁剪 | `tasks.schedule_reason`(64)、`scheduler_algorithm/version`、`payload.deferred_by`；`TimeLedger.as_dict()`（`scheduler.py:74-97`）暴露 `daily_minutes/weighted_avg_sec/completion_factor/raw/quota/cap_sum`；`last_batch` 存 `counts/quota/ability_reserve` | 🟡 | 缺结构化 `schedule_trace {step, rule, boost, capped_by}`；`schedule_reason` 只在顺延/放弃时非空（见 LE-6.2.1-06）；"被裁剪"只落到 `payload.deferred_by`，`capped_by` 无值；无结构化日志 |

### 2.12 第 6 部分 · 6.2.4 / 6.3 / 6.4 / 6.5 / 6.6

| 条目id | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| LE-6.2.4-01 | V1 不启用 FSRS（951–953、1082–1085） | 唯一生产调度器=固定间隔+`prereq_gap`+容量账本；FSRS 不得写生产 `due_at` | `scheduler.py:157-163,206-210`；`offline/fsrs` 隔离（`--check-isolation`）；测试 `test_poc_flag_blocks_production_scheduling` | ✅ | 边界守得最干净的一处 |
| LE-6.2.4-02 | 升级门槛（1084–1085） | 单调性 + 离线回测 + 影子对照 + 异常回退 + 版本化参数与迁移 | `offline/fsrs/` 有 PoC；`fsrs_params` 表未建；无影子/回退流程 | 🟦 | — |
| LE-6.3-01 | 三级目标结构（1087–1089） | 长期→阶段→短期，不强制拆三级 | `planning/domain.py:11`（`GOAL_TYPES`）；`planning/models.py:65-67`（`parent_goal_id` 自引用可空） | ✅ | — |
| LE-6.3-02 | 默认学习空间 + 子空间（1091） | 预置课程学习/目标学习/自由探索；可建自定义空间与**子空间** | `identity/models.py:81-113`：`spaces` 只有 `kind(individual/class/mixed)`，**无 purpose、无 `parent_space_id`**；`goals.usage`（`planning/models.py:61-64`）是**目标级**用途轴，不是空间级 | ❌ | 6.3 的用途轴与子空间均无落点；Wave2 的 `goals.usage` 常被误读为"空间用途"，实为两码事 |
| LE-6.3-03 | 一空间多目标（1091） | 主次、进度、期限、优先级 | `priority/target_date/status` 有（`models.py:58-60`）；**进度无字段**、无主/次语义 | 🟡 | 缺 `progress`（0–1 或里程碑）与 `is_primary` |
| LE-6.4-01 | 用户自主 + AI 草案 + 缺口建议（1095–1096） | 用户可自定目标，也可让 AI 出草案；AI 发现缺口并建议 | `planning` 只有 CRUD（`tasks.py:314-384`）；`tutor` 无目标相关能力（`grep goal` 在 tutor 0 命中） | ❌ | 无 AI 草案接口、无缺口分析 |
| LE-6.4-02 | 用户决定优先级 + 不可行时诚实指出（1097、1100–1101） | 优先级终审归用户；最高优先级不可行必须明说并给方案 | `priority` 由请求体直写（`tasks.py:329,363-364`）→"用户决定"成立；可行性分析不存在 | 🟡 | 无期限/收益/难度/依赖/资源冲突分析器 |
| LE-6.4-03 | 变更准入：重要变更进待确认队列（1099）+ 临时新增准入评估（1101） | 目标/计划/优先级/资源变更需用户确认后生效；临时目标先做准入评估 | `grep PendingConfirmation` 在 `planning/**` = **0**；`planning` 从不调用 `PendingConfirmationService`（该服务在 `platform` 已注册并有 CRUD） | ❌ | 关键联动缺失：现在改目标直接生效；无准入评估函数 |
| LE-6.4-04 | 拒绝后尊重、新证据才重提（1102） | 用户拒绝调整后不反复劝；只有新证据足够才重提 | 无"建议被拒"记录（`accountability_events.kind` 无 `rejected_*`） | ❌ | 无状态可判"是否已拒绝过"，无 `retry_after` |
| LE-6.5-01 | 目标标准（1106–1107） | 用户自定义或 AI 生成；支持考试成绩/知识掌握/能力表现/实际成果 | `goals.meta` 自由 JSON（`models.py:69-71`），无 schema/校验/类型 | 🟡 | 无 `success_criteria`（类型 + 指标 + 阈值 + 证据来源） |
| LE-6.5-02 | 三类区分（1109） | 执行进度 / 实际成果 / 目标达成验证 分开 | 三者均无实体（`goal_progress`/`goal_outcomes`/`goal_verifications` 都不存在） | ❌ | 与 6.3 的 `progress` 缺口同源 |
| LE-6.5-03 | 客观自动判定 / 主观 AI 报告 + 用户确认（1111） | 客观目标自动判；主观需 AI 评估报告 + 用户确认 | 无判定器、无报告生成、无确认流程 | ❌ | 可复用 `pending_confirmations(kind='goal_verification')`，未做 |
| LE-6.5-04 | 结案保留与可重开（1113） | 保留目标/标准/调整历史/时间投入/成果/证据/报告/确认；可重开并记录原因 | `tasks.py:383-384`：`archive_goal` 只调 `update_goal({"status":"archived"})` | 🟡 | 无结案快照、无调整历史、无 `reopen_reason` |
| LE-6.6-01 | 确定性重排（1117–1119） | 可顺延、**压缩、拆分、调整顺序、延后低优先级** | `tasks.py:869-951`（顺延两支：≤2 天→次日、>2 天→下一学习日、保留原时刻）；`:1020-1078`（`reduce` 把 `payload.target_count` 减半，下限 1） | 🟡 | 缺"拆分（1→多）"、"重排（当日再平衡）"、"延后低优先级"；`reduce` 是减题量而非缩短时长 |
| LE-6.6-02 | 三条严禁（1121） | 严禁全塞次日；严禁默默删除；严禁擅自改长期目标 | 顺延分 `next_day`/`next_study_day` 两支；无删除任务路径（只有 `status='cancelled'`，`_renegotiate_drop` 还写 `defer_reason`）；无改目标路径 | ✅ | 实现与禁令一致 |
| LE-6.6-03 | 防疲劳与负荷保护（1123–1126） | **连续答错/耗时异常/主动反馈不佳** → 降当日难度、拆小任务或建议休息，而非加量 | `tasks.py:1570-1812`（`evaluate_load`：连续 `low_streak_days=3` 天任务完成率 <0.6 → `daily_minutes` 降 10%，下限 30；连续 3 天达标回补；写 `low_completion` 事件 + 发 `planning.load_adjusted`）；`:861-867`（每次完成任务顺带评估）；测试 `test_load.py` 14 条（60→54、下限 30、恢复、幂等） | 🟡 | 触发条件换成"任务完成率"，**不是** spec 的"连续答错/耗时异常/主动反馈"；动作只有"降每日时长"，**无降难度、无拆任务、无建议休息**。`VERIFICATION.md:148` 的"连续答错降难度触发率"指标本实现**不会产生** |
| LE-6.6-04 | 督促职责（1128–1131） | 监测进度偏差、停滞原因、目标风险；提醒频率与强度可配置 | `accountability_events`（`planning/models.py`）+ `tasks.py:1134-1191`（`_record_accountability`/`list_accountability`）+ `nudge` 事件 + `GET /planning/accountability`；`load.accountability_days=7` | 🟡 | 无偏差/停滞原因/目标风险的分析器；"提醒频率与强度"只有窗口天数，无频次/强度配置、无通知通道 |

---

## 3. 重点验证

### 3.1 冷启动四层

#### 第 0 层（0 题先验）——代码级证据 + 实测

| 档位 | 规范（692–712） | 实测（探针） | 代码 |
|---|---|---|---|
| imported | 正确率收缩 [0.1,0.9]、`n0=min(0.5×题量,10)`、0.45 | `accuracy=0.95, count=500` → m=**0.9**、n0=**10**、conf=**0.45**、α=9.0/β≈1.0 | `prior.py:93-115` |
| self_report | m∈{0.3,0.5,0.7}、n0=2、0.30 | `level=high` → m=**0.7**、n0=**2**、α=1.4 | `prior.py:118-144` |
| graph_topology | 均匀 CPT → Beta(1,1)、0.35 | m=0.5、n0=2 → α=1.0/β=1.0 | `prior.py:147-165` |
| peer_aggregate | n≥30 才启用、`n0=min(n/3,10)`、0.25 | n=10 → **被拒**（回落 uniform）；n=45 → 启用 | `prior.py:168-192` |
| llm_draft | 只出图、**CPT 强制均匀**、0.15 | payload 带 `m=0.99`/`accuracy=0.99` → m **强制 0.5** | `prior.py:195-211` |
| uniform | 兜底、显式低置信 | 无信号 → α=β=1.0 | `prior.py:241-251` |
| 优先级 | imported 优先于 self_report | 两者同时存在 → 取 **imported** | `PRIOR_PRIORITY`（`contracts.py:41-47`） |

**接线（关键）**：`attempts/module.py:78-89` 的 provider → `StateRepository` 构造（`:175-179`）→ `_new_row`（`service.py:350-385`）→ `_prior_for` 支持 await（`service.py:387-397`）。`test_attempts_first_answer_uses_imported_prior` 覆盖"首答即用 imported 先验"。

**边界（仍未闭合）**：
1. `graph_topology` / `peer_aggregate` **没有任何自动产出方**——`record_signal` 的唯一调用方是 `POST /api/v1/diagnosis/prior-signals`（`api.py:129-144`）。没有"公共图谱命中→写 `graph_topology`"、"跨用户聚合→写 `peer_aggregate`"的作业。**因此生产常态仍会落到 `uniform`（0.5,1）**，除非用户手工 POST。
2. `llm_draft` 缺 706 行的 `pending_confirmations` 人工确认闸门与抽检规则；现在 API 可直接把 `llm_draft` 写库并参与先验。

#### 第 1 层（节点化诊断）——壳在、核缺

| 子要求 | 证据 | 判定 |
|---|---|---|
| 单 session ≤20 题 | `service.py:576-584`（`min(20, 配置)`）+ `next_question`/`answer` 双重 409 | ✅ |
| 初始诊断 ≤3 session | `service.py:585-609`（`count >= max_sessions` → 409 `diagnosis_session_limit_reached`）+ 同阶段只允许 1 个 active | ✅ |
| 诊断单元=章节/考点簇 6–10 个 | 无节点聚合表/字段；`diagnosis_nodes` 逐题一行 | ❌ |
| 每节点 2–3 题 | 只有"每知识点 ≤3"（`selection.py:88`），无 2 题下限、无节点维度 | ❌（口径不同） |
| 节点优先级=考试权重×拓扑 | 无 `exam_weight`、无 `topo_rank`，tie-break 里也没有 | ❌ |
| `q_j` 选题公式 | `selection.py:36-52` + 探针（0.85 / 0.5 / 0.7） | ✅ |
| 停诊 `S(k)` 规则 | `stop_rules.py` 是另一套 5 条规则；探针：2 连对/2 连错/一正一负 **均不停诊** | ❌ |
| `unstable` / `provisional` | 有，但 `unstable` 定义简化、`provisional` 永不转 confirmed | 🟡 |
| 三档输出 & 不给百分比 | 三档有，浮点也一起返回 | 🟡 |
| 变式复测 4 硬 1 软 | `variant_for_retest` 只有"有变式/没变式 + 24h 冷却" | 🟡 |
| 兜底原题 + `retest_degraded` + degraded 权重 | 24h/幂等 ✓；`retest_degraded` 无列；`DEGRADED` 无生产写入 | 🟡 |
| 惰性细化（节点级=成员考点汇总） | 无节点，故只有知识点级汇总（`_compute_verdicts` 按 KP 分组） | 🟡 |

**结论**：第 1 层现在是"**会话 + 预算 + 选题 + 三档**"的最小闭环（比 Wave1 前好很多），但**不是项目书定义的"节点化诊断"**；且**停诊逻辑与项目书写的是两套**，这是本报告唯一保留 ❌ 的 4.4 条目。

#### 第 2 层（早期运行期）——主力可用，动作缺失

- 主力后验 ✅（§3.2）。
- "答错先查先修"：只有 `prereq_gap()` 的**候选过滤**（`selector.py:645-648`）；`attempt.recorded` 链路上没有"失败→查先修→抑制下游/提示/改推先修"的动作（`planning/module.py:178-211` 只做排程与复测）。
- 反向约束（禁止推断全部下游遗忘）✅，有专门单测。

#### 第 3 层（成熟期切换）——V2，边界干净

- 触发条件需要的 `knowledge_coverage` **不存在**（`grep` 只命中 `posterior_coverage`，是校准覆盖率，语义不同）。
- `evaluation/contracts.py:307` 明确 V1 不做 `shadow_compare`；无切换开关、无影子分流。判 `🟦`，且**未发现偷偷启用的痕迹**（这是加分项）。

### 3.2 Beta 公式 / 衰减 / 五级映射

**衰减**（探针，`BetaState(evid_a=3.0, evid_b=1.5, H=45)`）：

| Δ | λ | A_now | α / β | p | 区间 | unc |
|---:|---:|---:|---|---:|---|---:|
| 0d | 1.000 | 3.000 | 4.000 / 2.500 | **0.6154** | [0.303, 0.885] | 0.291 |
| 45d | **0.500** | 1.500 | 2.500 / 1.750 | 0.5882 | [0.213, 0.913] | 0.350 |
| 90d | **0.250** | 0.750 | 1.750 / 1.375 | 0.5600 | [0.142, 0.930] | 0.394 |
| 365d | 0.003617 | 0.0109 | 1.011 / 1.005 | 0.5013 | [0.051, 0.950] | 0.449 |

`λ(Δ=H)=0.5` ✓；先验不衰减（`decayed_evidence` 只乘 A/B，`estimator.py:352-358`）✓；`test_decay_halves_evidence_after_one_half_life`、`test_prior_pseudo_counts_do_not_decay` 覆盖。

**五级映射**（探针，`map_mastery_level`）：

| 输入 | 输出 | 与 603–613 的对应 |
|---|---|---|
| n_ind=4, 有 E4 通过, 有近 60 天 E5 通过, p=0.85 | `transfer` | 优先级 1 ✓ |
| 同上但无 E5/E6 | `proficient` | 优先级 2 ✓ |
| n_ind=3, p=0.75, lo=0.55 | `basic` | 优先级 3 ✓ |
| n_ind=0, 仅 E3 | `preliminary` | 优先级 4 的"有 E2/E3 记录" ✓ |
| p=0.2, 无记录 | `unmastered` | 优先级 5 ✓ |
| `last=False`（单败） | `proficient`→`basic` | 降一级 ✓ |
| `last=False, prev=False` | `preliminary` | 至多初步理解 ✓ |
| `last=False, prev=False, p=0.30` | `unmastered` | p<0.40 落未掌握 ✓ |

另：`test_mastery_mapping_is_monotone_in_probability` 覆盖单调性（16.2 要求）。

### 3.3 六档权重与降档

| 证据 | 表值 | 实测/测试 |
|---|---:|---|
| E1 | 1.00 | ✓ `test_weight_table_matches_project_book` |
| E5 | 0.95 | ✓ |
| E4 | 0.90 | ✓ |
| E6（客观） | 0.85 | **生产不可达**：`is_objective_evidence` 要求 `step_records.objective/auto_graded == True`（`evidence.py:34,43-48`），全仓无生产写入方 |
| E6（主观） | 0.60 | ✓（默认走这档） |
| E2 | 0.40 | ✓（并写带符号 `soft_evidence_weight`） |
| E3 | 0.20 | ✓（永不进独立样本） |
| degraded | 基础 − 0.10（E4→0.80） | 函数正确，`test_degraded_retest_weight_is_base_minus_010`；**但无生产写入方** |

硬拦截：`hint_level ∈ {L2,L3,L4}` → 必须 E3（错误码 `hint_level_requires_e3`）；`viewed_solution=True` → 禁 E1/E4/E5（`viewed_solution_requires_e3`）；`is_retest=True` 必带 `parent_attempt_id`；`calibrated` 一律拒绝。四条都有单测。

### 3.4 先修 gap

- 判据：`n_ind≥2 AND mastery<prereq_floor(0.35)`，返回 `floor−mastery` 的最差值（`scheduler.py:228-269`）。
- 唯一权威：`container.py:129` 注入同一实例方法给 AQSE；测试 `test_aqse_calls_the_single_prereq_gap_implementation`；5.1 硬过滤在 `selector.py:645-648` 使用。
- 反向约束：只查先修，不向下游传播；`test_prereq_gap_does_not_cascade_to_unrelated_nodes`。
- 未达成：**"抑制 + 改推先修 + `structural_log`"** 三件事都没有；抑制用"直接排除"替代（语义上更硬），下游仍不会自动排一条 `reason='prerequisite_gap'` 的先修复习任务。

### 3.5 容量公式与幂等（实测）

```
compute_quota(daily_minutes=60, avg_sec=180, completion_factor=0.8, cap_sum=65)
  weighted_avg_sec = 180.0
  raw_capacity     = floor(60×60/180×0.8) = 16
  quota            = min(16, 65) = 16          ← 默认配置下每日只有 16 题
```

分配（quota=65 直接喂入，六类各 100 候选，无考试）：

| 类别 | 实测 | spec 期望 | 备注 |
|---|---:|---|---|
| overdue | 32 | 50%×65=32 | ✓ |
| due_recent | **8** | 40%×65=26 | ✗ 被 `review` 池余量卡住 |
| e3_retest | **0** | 15%×65=9 | ✗ 同上（**E3 可被饿死**） |
| exam_prep | 0 | 无考试→0 | ✓ |
| new | 15 | `daily_new_max=15` | ✓ |
| ability | 10 | 保底 + 余量 | ✓（reserve=6） |
| 合计 | **65** | ≤ quota | ✓ |

考试近 10 天时：`exam_prep 19`（独立池，ratio 0.5231）、`new 0`、`ability 6`，合计仍 65 ✓；`test_exam_prep_pool_is_not_squeezed_by_daily_other_max` 覆盖。

**幂等**：`request_key = sha256(day, daily_minutes, exam_date, caps, sorted(candidate_keys))`（`scheduler.py:592-619`）；命中 `last_request_key` 时用 `last_batch.allocated` 重建同一批并标 `replayed=True`（`:336-375`）→ **网络重试不会再"吞掉"任务**（旧报告 §4.3 的偏差已修）。事务：`_load_ledger_row` 带 `with_for_update`，写入走方言 upsert（`:886-963`）。

**仍欠**：多一个 spec 外 `review` 池；`exam_prep` 未按"套卷分钟 ÷ avg_sec[exam]"折算题数；并发只有弱保证。

### 3.6 考试裁剪

- `fixed_interval_due`：`days = min(eff(s), max(1, days_to_exam//2))`，且结果不晚于考试日（`scheduler.py:214-224`）。
- `nearest_exam_date`：按 `(user, space, subject)` 取最近一场（`:539-579`）；`ReviewScheduler.schedule` 缺省自动取最近考试（`:1028-1034`）。
- `exam_prep` 比例：无考试或 >30 天 → 0（`capacity.py:225-229`）；≤14 天线性上浮至 2×（`:230-240`）。
- 测试：`test_fixed_interval_due_clipped_to_exam_date`、`test_past_exam_date_does_not_distort_schedule`、`test_no_exam_keeps_previous_behaviour`、`test_exam_prep_ratio_boost_near_exam`、`test_capacity_allocate_resolves_nearest_exam`、`test_exam_crud_permissions`。

### 3.7 AQSE 8 维与 6 profile

| spec 目标（870–877） | 实现分量 | 状态 |
|---|---|---|
| 薄弱程度与掌握不确定性 | `mastery_gap=1−p` | 🟡 只有薄弱，**不含 uncertainty** |
| 测量信息价值 | — | ❌ 无分量 |
| 预期学习收益 | `difficulty_fit`（间接近似） | 🟡 语义不等价 |
| 遗忘风险 | `review_urgency`（逾期天数） | ✅（权重默认 0） |
| 目标匹配 | `exam_proximity × exam_relevance` | ✅（权重默认 0） |
| 时间成本 | `cost` | ✅ |
| 认知负担与每日上限 | — | ❌ 只有 `max_per_knowledge_point` 粗保护 |
| 训练多样性 | `diversity` | ✅（权重默认 0） |
| （实现自加）先修就绪 | `prereq_readiness` | — 不在 spec 的 8 目标内 |

- 6 个 profile：`new/review/ability/exam_prep/retest/diagnosis`（`selector.py:72-109` + `defaults.json`），但只能设 `difficulty_range/max_per_kp/exclude_recent_days/quality_floor`，**不能设权重** → "不同任务不同策略"只做到"不同任务不同筛子"。
- 确定性：`(-score, question_id)`；`test_ranked_output_is_byte_identical_across_calls`。

### 3.8 负荷降载 / 恢复（实测口径）

| 场景 | 行为 | 测试 |
|---|---|---|
| 连续 3 天完成率 <0.6 | `daily_minutes` 60 → **54**（−10%） | `test_three_low_completion_days_reduce_daily_minutes` |
| 恰好 0.6 | **不算低**（严格小于） | `test_threshold_boundary_exactly_sixty_percent_is_not_low` |
| 当日无任务 | 不降载，且中断连续序列 | `test_no_completion_data_never_reduces_the_load` |
| 连续降到底 | 下限 30 分钟 | `test_load_reduction_is_floored_at_thirty_minutes` |
| 同日重复评估 | 幂等（`reduction_already_applied`） | `test_low_completion_reduction_is_idempotent_within_the_day` |
| 连续 3 天达标 | 回补一档（−10% → 基线） | `test_three_high_completion_days_restore_the_reduced_quota` |

降载后是否真的影响 quota：`_project_time_ledger` 优先读 `row.daily_minutes`（`scheduler.py:772-780`）✓；降载事件发 `planning.load_adjusted`（`:1793-1811`），但**无订阅者**（总线允许无订阅者）。

**偏离**：触发条件与动作都不是 spec 写的（见 LE-6.6-03）。

### 3.9 错题销号与 E4 联动

```
attempt.recorded ──┬─> questions.wrongbook.on_attempt_recorded
                   │      ├─ is_correct=False → 收录 kind='wrong'（唯一约束幂等）
                   │      └─ is_correct=True  → 仅 E4/E5 才删除（同 question_id）
                   ├─> planning.AttemptRecordedHandler（排程 + E3 复测）
                   └─> attempts.ReviewScheduledHandler（回写 sched_step / next_review_at）
```

- 装配：`questions/module.py:44-52`（真实 subscribe，不是测试专用）✓
- 销号条件：`wrongbook.py:353` 只认 `E4/E5`；E1/E2/E3 答对**不销号** ✓（符合"看解析重做对只到初步理解"）
- 统计：`GET /questions/wrongbook/stats`（`wrongbook.py:395-540`），`sold/sold_rate/daily` 口径齐 ✓
- 缺：变式（另一题）销号；`wrongbook.sold` 的消费方（无订阅者，仅事件留痕）。

---

## 4. 两个单列

### 4.1 宣称已实现、实际不可用 / 半通

| # | 宣称 | 实测（反证） | 影响条目 |
|---:|---|---|---|
| 1 | "冷启动第 1 层诊断会话闭环 ✅"（`GAP_ANALYSIS.md:304`） | 停诊规则是另一套；实测 2 连对/2 连错/一正一负均不停诊；"节点"是逐题行；复测任务不带题（**2026-12-05 已修复带题**）；`provisional` 永不转 confirmed | LE-4.4-04/06/07/09/10 |
| 2 | "变式复测已落地（`variant-for-retest`）✅"（`VERIFICATION.md:87`） | 接口存在，但 `create_retest_task` 不收 `question_id`、planning 不调变式服务 → **复测带题率 0%**；`retest_degraded` 无列；`weight_source='degraded'` 无生产写入 | LE-4.4-09/10、LE-6.2.1-07 |
| 3 | "先验降级链四档 + 单测 ✅" | 四/五档公式与注入都对，但 `graph_topology`/`peer_aggregate` **无自动产出方**，`llm_draft` **无人工确认闸门** → 生产常态仍 `uniform` | LE-4.4-01/02/03 |
| 4 | "AQSE 8 维 ✅" | 有 8 个分量字段，但 spec 的"测量信息价值（不确定性）"与"认知负担/每日上限"**没有分量**；4 个新维默认权重 0；profile 不切权重 | LE-5.1-06、LE-5.2-01 |
| 5 | "容量账本当时间账本 ✅" | 公式/幂等/临时下调都对；但多出 `review` 池，`due_recent` 拿不到 40%、`e3_retest` 可为 0（探针 32/8/0/15/10） | LE-6.2.3-02/05/06 |
| 6 | "负荷保护 ✅ / `VERIFICATION.md:148` 连续答错降难度触发率" | 触发是"任务完成率<0.6 连续 3 天"，动作只有降 `daily_minutes`；**该指标本实现产生不了**（无"答错率/耗时异常"输入） | LE-6.6-03 |
| 7 | "练习页接调度 ✅" | `PracticePage` 确实消费 `/planning/due` + `/selection/next`；但 `due` 返回的 review 任务 `schedule_reason` 为 NULL、复测任务无题 → 前端拿不到"为什么今天复习这道" | LE-6.2.1-06、LE-4.4-09 |
| 8 | "4.6 展示" 从未被认领，但也没人反对 | 默认界面直出百分比/不确定性（Dashboard、Practice、AssessmentReport 三处），与 840/842 相反 | LE-4.6-01/02 |
| 9 | "错题销号 ✅" | 同题 E4/E5 ✓；同考点变式（另一题）不销号；`wrongbook.sold` 无订阅者 | LE-6.1-02 |

### 4.2 实现存在、但生产链路从不调用（只有测试/只有 API）

| # | 实现 | 调用情况 | 影响 |
|---:|---|---|---|
| 1 | `capacity.compute_quota()`（`capacity.py:150-168`） | **只有测试**（`test_planning.py:1207,1216`）；生产在 `scheduler._project_time_ledger` 内联同一公式 | 双实现，改一处忘另一处的漂移风险 |
| 2 | `FixedIntervalReviewScheduler.next_due()`（`scheduler.py:1067-1104`） | **只有测试**；`/planning/due` 走 `due_tasks`/`materialize_review_tasks` | 契约方法存在但非生产路径 |
| 3 | `estimator.effective_sample_size()`（`estimator.py:375-377`） | **0 调用**（除测试） | 4.3.1 的 `eff_n` 未"进入展示与选题" |
| 4 | `QuestionVariantService.variant_for_retest()`（`variants.py:230-261`） | 只有 `POST /questions/{id}/variant-for-retest` + 测试 | E3 复测不带题（2026-12-05 已修复：`create_retest_task` 已收 `question_id`） |
| 5 | `WeightSource.DEGRADED` 分支（`evidence.py:171-172`） | **2026-12-05 已修复**：`planning` 写 `retest_degraded`、`attempts/service.py:118` 翻成 `DEGRADED`；历史基线：无生产写入（只有测试显式传） | 降档权重现由复测任务 payload 驱动，可审计 |
| 6 | 诊断 7 条路由（**时间敏感项**） | 15:05 快照：前端 `grep diagnosis` = **0**；**15:16–15:18 并行工作流新增 `frontend/src/modules/diagnosis/`**（`index.ts` 带 `nav/routes`，`registry.ts:246-249` 自动发现），因此"无产品入口"只对 15:05 快照成立（**2026-12-05 复核**：该模块已进入 15:22 构建产物，`dist/assets/index-*.js` 可检出 `diagnosis/sessions`；本条可移出"未调用"清单） | 若该模块构建通过，则本条应从"未调用"清单移除；本报告未验证构建 |
| 7 | `prior_confidence` 列 | 只写不读 | 4.4 硬约束②"只用于候选排序"没有消费方 |
| 8 | `CapacityLedger.used_minutes` | 写入（`_add_used_minutes`）但不参与 quota 计算，只进报告 | 时间账本"已用时长"是展示值，不是约束 |
| 9 | `graph_topology_prior` / `peer_aggregate_prior` / `llm_draft_prior` | 只有纯函数测试与手工 `POST /prior-signals` | 三个档位的生产可达性≈0 |
| 10 | `unstable` 字段（`attempts/models.py:204-206`） | 状态表有列、事件快照有 `provisional`，但 `KnowledgeStateView`/`KnowledgeStateResponse` 无 `unstable` | 4.4 的 `unstable` 只在诊断 verdict DTO 可用 |

---

## 5. 结论与 Top 10 仍缺

**一句话**：Wave2 把**排程闭环**（作答→事件→间距→状态回写→任务生成）和**时间账本**真正接上了，也把**先验钩子插了电**、把**错题销号**做成了事件链——这三块是本轮最实的收益；但**第 1 层诊断的"节点化 + `S(k)` 停诊 + 变式复测带题"三件套仍是外壳**（其中"复测带题"已于 2026-12-05 修复：任务 payload 带 `question_id` + `retest_degraded`；节点化与 `S(k)` 停诊仍成立），`4.6 展示` 与 `6.4/6.5 目标权责与结案` 几乎没有动，`5.3 难度与干预` 仍为 0。因此 92 条里 **✅ 39（42.4%）/ V1 可验收 44.8%**，V1 缺口 **48 条**。

| # | 仍缺 | 章节 | 现状证据 | 状态 | 量级 |
|---:|---|---|---|---|---|
| 1 | **停诊规则按项目书重写**：`S(k)`（E1/E5、相邻≤7 天、E3/看解析断开）+ 末尾 2 项三分支 + 一正一负最多再 2 题 + 全错优先更易变式 | 4.4（759–777） | `stop_rules.py` 是另一套 5 条规则；探针 2 连对/2 连错均不停诊 | ❌ | M（2d） |
| 2 | **复测带题 + 降档可审计**：`create_retest_task` 接 `variant_for_retest`；补 `retest_degraded`；`DEGRADED` 由双信号驱动 | 4.4（783–794） | `tasks.py:519-564` 不收题；`retest_degraded` 0 命中 | 🟡 | M（2–3d） |
| 3 | **诊断节点化**：章节/考点簇 6–10 节点、每节点 2–3 题、节点 `exam_weight`×拓扑优先级、惰性细化 | 4.4（737–743） | 无节点实体，`diagnosis_nodes` 是逐题行 | 🟡 | L（5d） |
| 4 | **先验链生产化**：graph/peer 自动产出作业、`llm_draft` 进 `pending_confirmations` + 抽检、`prior_confidence` 进 tie-break | 4.4（692–721） | 只有手工 POST；无审核闸门 | 🟡 | L（4d） |
| 5 | **4.6 展示分级**：后端 `display` 段（band+hint_text，浮点仅 detailed）+ 前端默认简单模式 + 开关 | 4.6（842–846） | 三处界面直出百分比/不确定性 | ❌ | M（1–2d 后端 + 前端另计） |
| 6 | **6.4/6.5 目标权责与结案**：AI 草案、可行性/准入、重大变更进待确认、结案快照与可重开 | 6.4/6.5（1093–1113） | `planning` 零 `PendingConfirmation` 依赖；`archive_goal` 只改状态位 | ❌ | L+XL（5+8d） |
| 7 | **容量池口径修正**：去掉 spec 外的 `review` 池（或给 `e3_retest` 留不可挤占的下限）；`exam_prep` 按分钟折算；deferred 真建顺延任务 | 6.2.3（1026–1035、1055） | 探针 32/8/0/15/10；`capacity_allocate` 只打标 | 🟡 | M（2–3d） |
| 8 | **AQSE 补两个 spec 目标 + 按任务类型切权重**：不确定性/测量信息价值、认知负担与每日上限；profile 带 weights | 5.1/5.2（868–890） | `ranking.py` 无 uncertainty 分量；profile 无权重键 | 🟡 | L（4d） |
| 9 | **6.3 空间用途轴与目标进度**：`spaces.purpose` + `parent_space_id` + 预置三类；`goals.progress/is_primary` | 6.3（1087–1091） | `spaces` 只有 `kind`；`goals.usage` 是目标级 | ❌（空间轴）+ 🟡（目标进度） | M（2–3d） |
| 10 | **负荷保护动作扩展 + 督促分析**：把"答错率/耗时异常/主动反馈"接进 `evaluate_load`；产出降难度/拆任务/建议休息；督促做偏差与停滞分析 | 6.6（1123–1131） | 只有完成率→降时长；`accountability_events` 无分析器 | 🟡 | L（3–5d） |

> 若只补 Top 10 的 #1/#2/#5（停诊 + 复测带题 + 展示分级），4.4 与 4.6 可一次性从"半通/反向"变成"可验收"，约 **5–7 人日**；#3/#4 才需要真正的跨模块工作量。

---

## 6. 待确认（不敢单方面下结论）

| # | 事项 | 为什么不确定 | 建议 |
|---:|---|---|---|
| Q-1 | **停诊规则是否允许替换**？项目书 759–777 是"消除实现歧义"的硬定义，但实现选了"预算/半宽/连击/时长"另一套（`stop_rules.py:1-13` 自述为"任务书给定的五条规则"） | 若产品侧认可新规则，则 LE-4.4-06 应改为"口径变更"而非 ❌；两条规则不可同时作为验收依据 | 需产品+算法签字确认，并把结论写进 `docs/CONTRACTS.md` |
| Q-2 | **`daily_review_max` 共享池是否有意为之**（overdue+due_recent+e3 共用一个池） | spec 只给"单类 cap 不可叠加"，没定义组池；组池导致 E3 被饿死，与"E3 强制复测"精神冲突 | 建议：要么去组池，要么给 `e3_retest` 一个不可挤占下限 |
| Q-3 | **`exam_prep_ratio` 考前后上浮至 2×** 是否在验收范围内 | spec 写固定 `exam_prep_max_ratio`(0.4)，实现加了 `exam_prep_boost_days=14` 的线性上浮 | 需确认这是"实现增强"还是越界 |
| Q-4 | **E6 客观判分由谁写** `step_records.objective/auto_graded` | 无生产者 → 0.85 档不可达；沙箱/项目模块是否该写、写在哪，没有归属 | 需在 10 章/12 章定归属后再谈 4.2-03 |
| Q-5 | **`unstable` 是否必须在 attempts 侧 DTO 透出**（目前只在诊断 verdict 有） | spec 774 说"API 层单独返回"，未指定是诊断 DTO 还是知识状态 DTO | 两处都透出成本最低，建议都加 |
| Q-6 | **`provisional` 语义要不要拆枚举** | 表里一个布尔同时被"证据不足（n_ind<2）"与"诊断待复测"共用；且现在永不转 confirmed | 建议 `evidence_insufficient / diagnosis_pending / retest_pending` 三值 |
| Q-7 | **诊断"节点"的粒度是否必须按章节/考点簇** | 现实现按知识点惰性汇总；若产品接受"以知识点为节点"，则 LE-4.4-04 的 🟡 可改为"口径已确认" | 需与 `knowledge` 图谱的 `node_ids_for_stage` 对齐后再定 |

---

## 附录 A · 复核命令（全部只读）

```bash
cd backend

# 1) 相关测试（237 passed）
uv run pytest tests/modules/test_attempts.py tests/modules/test_planning.py \
  tests/modules/test_diagnosis.py tests/modules/test_aqse.py tests/modules/test_load.py \
  tests/modules/test_event_wiring.py tests/modules/test_wrongbook_sell.py -q

# 2) 路由全集（162 paths / 192 ops；诊断 7 条）
uv run python -c "from app.main import create_app; s=create_app().openapi(); print(len(s['paths']), sum(len([m for m in i if m in ('get','post','put','patch','delete')]) for i in s['paths'].values())); print(sorted(p for p in s['paths'] if 'diagnosis' in p))"

# 3) 边界门禁（234 files / 0 violations）
uv run python -m scripts.check_boundaries
```

## 附录 B · 口径对账（为什么是 92 条）

| 来源 | 计数 | 说明 |
|---|---:|---|
| `gap/learning-engine.md` §1.1 各节 "可验收点" 相加 | **89** | 与摘要的 92 不一致 |
| 同表状态列相加（✅32+🟡28+❌27+🟦4+⬜1） | **90** | 同样不自洽 |
| 同文件 §2 明细表行数 | **95** | 4.4=12、5.1=7、6.2.2=6、6.2.3=11、6.4=5 |
| **本报告** | **92** | §2 明细 95 行 − 3 处语义重叠合并 |

合并明细（只影响粒度，不改判定）：

1. `6.2.3 事务化与幂等` + `6.2.3 验收场景 6 项` → **LE-6.2.3-06**
2. `6.2.3 E3 不突破总量并建顺延任务` + `6.2.3 被动顺延 +1 档` → **LE-6.2.3-05**
3. `6.4 重要变更进待确认队列` + `6.4 临时新增目标准入评估` → **LE-6.4-03**

> 除这 3 处外，其余条目与源文件明细**一一对应**；每条的"未达成点"独立成立，不因合并而互相掩盖。