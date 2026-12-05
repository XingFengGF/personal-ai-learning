# 学习引擎差距分析：认知状态（第 4 部分）· AQSE（第 5 部分）· 复习/目标/计划（第 6 部分）

- 分析日期：2026-12-05
- 口径依据：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`
  —— 4.1–4.6（行 470–849）、5.1–5.4（行 850–923）、6.1–6.6（行 924–1133）、V1 硬约束（行 169–197）、第 15 章里程碑（行 3190–3307）
- 代码基线：`backend/app/modules/{attempts,planning,knowledge}/**`、`backend/app/kernel/contracts/{estimator,evidence,scheduler,selector}.py`、`backend/app/kernel/config/defaults.json`
- **只读声明**：未修改任何源码/测试/配置/迁移。为做行为核验临时写过两个脚本（`backend/_gapcheck.py`、`backend/_gapcheck2.py`），**跑完已删除**；只额外运行了既有测试 `tests/modules/test_event_wiring.py`。
- 状态图例：`✅ 已实现` / `🟡 部分实现` / `❌ 缺失` / `🟦 V2 计划内` / `⬜ 明确不做（V1 禁止或仅 PoC）` / `❓ 待确认`

---

## 0. 结论摘要（先看这一节）

**一句话**：第 4.2/4.3 的**估计器内核是全仓最扎实的一段**（六档权重、四口径、Beta 增量与懒衰减、区间、五级映射、失败缓冲都能跑且经实测正确）；但**冷启动的四层里只有"钩子"没有"内容"**，第 1 层诊断整层不存在；第 6 部分**调度规则本身写对了，却没接上"作答后自动排程"这一环**；第 5 部分 AQSE 只实现了 8 个排序目标中的 4 个、且不区分任务类型；6.4/6.5/6.6 的"目标权责—结案—负荷保护"基本只有 CRUD 骨架。

### 0.1 五类计数（按 92 个可验收点）

| 类别 | 数量 | 占比 | 说明 |
|---|---:|---:|---|
| **V1 应做 — 已实现（✅）** | **32** | 34.8% | 集中在 4.2 证据层、4.3 估计器、6.2.1 间隔算术、6.2.2 prereq_gap |
| **V1 应做 — 部分实现（🟡）** | **28** | 30.4% | 规则写对但没接线 / 缺一个关键子条件 |
| **V1 应做 — 缺失（❌）** | **27** | 29.3% | 冷启动第 1 层、展示规则、目标权责、负荷保护、考试倒计时 |
| **V2 计划内（🟦）** | **4** | 4.3% | 成熟期切换、V2 权重校准门槛、影子模式、FSRS 升级门槛 |
| **明确不做 / 仅 PoC（⬜）** | **1** | 1.1% | V3 Contextual Bandit |

### 0.2 V1 缺口数与工作量

- **V1 缺口总数 = 55**（🟡 28 + ❌ 27）；其中被认为**阻塞 1.2 的 MVP 端到端闭环**的 **P0 级 = 12 项**。
- **粗估工作量（V1 全补齐）≈ 120–145 人日（约 6–7 人月）**；只补 **P0 子集 ≈ 45–60 人日**。
- 按粒度分摊：

| 粒度 | 含义 | 条目数 | 小计人日 |
|---|---|---:|---:|
| S | ≤0.5 天（补字段/补配置键/补校验/补一个分支） | 16 | 8 |
| M | 1–2 天（单函数 + 单测 + 契约透出） | 21 | 32 |
| L | 3–5 天（跨模块接线、新表 + 迁移 + 事件） | 13 | 52 |
| XL | 8–15 天（新模块：诊断层、目标结案、负荷保护） | 5 | 48 |
| 合计 | — | **55** | **≈140** |

> 人日口径：含迁移脚本、单测、契约文档；**不含**真实数据回测与前端页面（两者另计）。估算的置信度：M 级较准（±20%），XL 级偏乐观（诊断层若要做"变式题库匹配"，还要等 `variant_group` 数据积累，见 §3.4）。

### 0.3 Top 10 缺口（按"会不会断闭环"排序）

| # | 缺口 | 章节 | 现状证据 | 状态 | 量级 |
|---|---|---|---|---|---|
| 1 | **冷启动第 0 层先验降级链根本没接线**：`prior_provider` 是空钩子，`AttemptsModule.startup` 不注入 → 生产里先验恒为 `Beta(1,1)`、`prior_source` 恒 `uniform` | 4.4 第 0 层（679–728）；15 章阶段 1-3（3227–3229） | `attempts/service.py:167-179,383-391`；`attempts/module.py:145-163`（构造时未传 `prior_provider`） | ❌ | L（3–5d） |
| 2 | **冷启动第 1 层诊断整层缺失**：无诊断节点、无 ≤20 题/session 预算、无 ≤3 session 上限、无停诊规则、无三档粗分类输出 | 4.4 第 1 层（730–797）；15 章阶段 1-4（3230） | 全仓无 `diagnosis` 模块（`app/modules/` 仅 10 个模块）；`attempts` 无 session 概念 | ❌ | XL（10–15d） |
| 3 | **变式复测选题 `find_variant_questions` 不存在**：E3 只建一条 24h 的**空复测任务**，不选题、不判 `variant_group`、无 `retest_degraded` 字段 | 4.4（783–794） | `planning/tasks.py:387-432`（只写 task，不选 question）；`questions/models.py:103-120` 无 `variant_group` 列；全仓无 `retest_degraded` | ❌ | L（4–5d，不含题库数据） |
| 4 | **作答后没有自动排程**：`next_review_at`/`sched_step` 只有手动 `POST /schedule/review` 才会写；且**没有任何代码读 `next_review_at` 去生成当日复习任务** → "生成下一批任务"这一环靠外部调用 | 1.2 MVP（185–187）；6.2.1（955–957） | `planning/scheduler.py:444-495`（只 publish）；`planning/api.py:414-437`；全仓 `next_review_at` 仅 4 处写、0 处读来生任务 | 🟡 | L（3–5d） |
| 5 | **容量账本不是"时间账本"**：`raw_capacity = floor(daily_minutes×60/weighted_avg_sec×completion_factor)` 整条公式缺失，quota 退化为三个 cap 之和 | 6.2.3（1014–1024） | `planning/scheduler.py:217-222`（quota = cap 求和）；`capacity_ledger.avg_minutes_by_type` 列存在但**从不写**；无 `capacity.daily_minutes` / `default_item_seconds` 配置段 | ❌ | L（4–5d） |
| 6 | **错题销号硬规则未落地**：没有"看过解析只到初步理解"、也没有"E4/E5 通过才出高频错题列表"的联动 | 6.1（938–944） | `questions` 有 `user_question_set_items(kind=wrong)`（`service.py:640-710`），但与 `attempt_events`/掌握状态**零耦合** | ❌ | M（2d） |
| 7 | **4.6 展示规则反着做**：默认直接展示 `mastery_prob` 百分比与五级 badge，无"简单/详细"模式开关，`estimator_version` 也没透出 | 4.6（838–846） | `frontend/src/modules/dashboard/DashboardPage.tsx:226-246`、`kernel/ui/MasteryBadge.tsx:54-64`；`attempts/contracts.py:22-38`（View 无 `estimator_version`） | ❌ | M（1–2d 后端 + 前端另计） |
| 8 | **6.4/6.5 目标权责与结案缺失**：无 AI 草案/缺口分析/可行性判断，重要变更不进待确认队列，归档只是改 `status`，没有结案快照与可重开记录 | 6.4（1093–1102）、6.5（1104–1113） | `planning/tasks.py:191-252`（纯 CRUD）、`:251-252`（archive=改 status）；`planning` 从不调用 `PendingConfirmationService` | ❌ | L（5d）+ XL（结案 8d） |
| 9 | **6.6 负荷保护与督促缺失**：只有"顺延次数≥3 返回 `needs_renegotiation` 布尔"，没有三选项、没有写队列、没有降难度/拆任务/建议休息、没有督促配置 | 6.6（1115–1131） | `planning/tasks.py:488-535`（`needs_renegotiation = postponed_count >= 3`，仅返回）；`tutor/progress.py` 只在会话内判"无进展" | ❌ | L（3–5d） |
| 10 | **考试维度完全不存在**：无 `exam_date` 实体，故 6.2.1 的 `eff(s) ← min(eff(s), max(1, floor(days/2)))` 与 6.2.3 的"距考试 ≤30 天才排 exam_prep"都无法成立 | 6.2.1（982–983）、6.2.3（1033） | 全仓 `exam` 仅命中配置键 `capacity.exam_prep_max_ratio` 与解析路由；`planning/README.md:94-95` 自认未做 | ❌ | M（2–3d，只加 exam_date 表与裁剪；套卷生成另计） |

> 第 11 名（差一点进 Top10）：**5.2/5.3 —— 任务类型策略与难度四维分解**：AQSE 只有一套权重（`aqse.weights` 4 维），六类任务共用；`questions.difficulty` 是单一浮点，无"知识难度+认知复杂度+操作复杂度+综合程度"分解，也无"简单/适中/挑战"用户档。

---

## 1. 汇总统计

### 1.1 按章节分布

| 章节 | 可验收点 | ✅ | 🟡 | ❌ | 🟦 | ⬜ | 章节结论 |
|---|---:|---:|---:|---:|---:|---:|---|
| 4.2 证据分级与权重 | 6 | 4 | 1 | 0 | 1 | 0 | 内核正确，E6 缺独立证据留存 |
| 4.3.1 后验与增量 | 7 | 4 | 3 | 0 | 0 | 0 | 公式全对；H 未细化到学科/KP，eff_n 不外露 |
| 4.3.2 五级映射 / 4.3.3 DDL | 6 | 5 | 1 | 0 | 0 | 0 | 阈值与缓冲全对；provisional 阈值未入配置 |
| **4.4 冷启动四层** | **12** | **0** | **3** | **8** | **1** | **0** | **最大的洞：只有钩子，没有内容** |
| 4.5 群体校准 / 4.6 展示 | 3 | 0 | 0 | 3 | 0 | 0 | 无题目参数表；展示规则做反 |
| 5.1 两阶段决策 | 6 | 2 | 2 | 2 | 0 | 0 | 硬约束约 60% 落地；排序 4/8 维 |
| 5.2 任务类型策略 | 1 | 0 | 0 | 1 | 0 | 0 | 一套权重打天下 |
| 5.3 难度与干预 | 4 | 0 | 1 | 3 | 0 | 0 | 只有"偶发失误不认定"的间接保护 |
| 5.4 演进路径 | 3 | 1 | 0 | 0 | 1 | 1 | 边界守得住（无 FSRS/Bandit 越界） |
| 6.1 状态机与销号 | 4 | 2 | 1 | 1 | 0 | 0 | 状态机 ✓，销号 ✗ |
| 6.2.1 固定间隔 | 7 | 3 | 3 | 1 | 0 | 0 | 算术全对，触发链断，考试倒计时缺 |
| 6.2.2 prereq_gap | 5 | 4 | 1 | 0 | 0 | 0 | 最健康的一节（唯一权威 + 反向约束有测试） |
| 6.2.3 容量账本 | 8 | 4 | 4 | 1 | 0 | 0 | 分配逻辑对，quota 公式缺，幂等口径偏 |
| 6.2.4 FSRS 升级 | 2 | 1 | 0 | 0 | 1 | 0 | fail-closed 做得好 |
| 6.3 目标结构 | 3 | 1 | 1 | 1 | 0 | 0 | 三级结构 ✓，默认空间缺 |
| 6.4 目标权责 | 4 | 0 | 1 | 3 | 0 | 0 | 几乎空白 |
| 6.5 结案 | 4 | 0 | 2 | 2 | 0 | 0 | 只有归档状态位 |
| 6.6 顺延/负荷/督促 | 4 | 1 | 1 | 2 | 0 | 0 | 顺延 ✓，其余缺 |
| **合计** | **92** | **32** | **28** | **27** | **4** | **1** | — |

### 1.2 人日估算（S/M/L/XL）

| 量级 | 判定 | 条目 | 人日 |
|---|---|---:|---:|
| S | ≤0.5d | 16 | 8 |
| M | 1–2d | 21 | 32 |
| L | 3–5d | 13 | 52 |
| XL | 8–15d | 5 | 48 |
| **合计** | — | **55** | **≈140（区间 120–145）** |

XL 五条：① 诊断层（4.4 第 1 层，含表/接口/算法/三档输出）② 变式复测选题（含题库侧 `variant_group` 回填）③ 容量时间账本（EMA + completion_factor + 降级）④ 目标权责与结案（6.4 + 6.5）⑤ 负荷保护与督促（6.6）。

---

## 2. 明细表

> 列定义同任务书：`需求（章节/行号）｜期望行为｜现状（文件:行号）｜状态｜差距｜建议落点｜工作量`。
> 行号指项目书行号；文件行号为 2026-12-05 快照。

### 2.1 第 4 部分：个人认知状态模型

#### 4.2 证据分级与权重

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 4.2 六档权重（505–521） | E1 1.00 / E5 0.95 / E4 0.90 / E6 0.85(客观)·0.60(主观) / E2 0.40 / E3 0.20，由 Store 权威填充，调用方传入的权重被忽略 | `kernel/contracts/evidence.py:47-57`（`EVIDENCE_WEIGHTS`、`E6_SUBJECTIVE_WEIGHT`）；`attempts/evidence.py:139-148`（E6 按 `step_records` 的 `objective/auto_graded` 分档）、`:160-184`（`resolve_weights` 忽略入参） | ✅ | 实测六档与降档都对（E4 degraded→0.80） | — | — |
| 4.2 四口径不可互替（489–496） | `evidence_type` / `evidence_weight` / `independent_sample_count` / `mastery_level` 各自独立，权重不得冒充样本数 | `attempts/evidence.py:1-12`（口径声明）；`estimator.py:290-310`（`n_ind` 仅对独立证据 +1，不按权重折算）；`attempts/models.py:120-151`（独立列） | ✅ | 四个口径在 DB / 估计器 / DTO 三层都是分开的 | — | — |
| 4.2 进入后验的边界（489–496、563–565） | 只有 E1/E4/E5 进 Beta；E2 进辅助表现；E3 不进；E6 单独保留项目证据 | `estimator.py:290-328`（E2/E3/E6 不动 A/B）；`evidence.py:174-179`（E2 写 `soft_evidence_weight`，V1 不消费）；E6 只有 `last_objective_e6_pass_at` 内存标记（`estimator.py:317-323`） | 🟡 | **E6 没有"单独保留"的落点**：无 `user_capability_states` 写入、无项目证据表、无查询接口；仅用于映射的 60 天窗口标记，且该标记不入库（每次靠回放重建） | E6 证据表（或复用到 `capability_dimensions` 关联）+ `GET /states/project` | M |
| 4.2 E3 与 hint_level 组合硬规则（497–503） | `hint_level_used ∈ {L2,L3,L4}` → `evidence_type` 必须为 E3（含 L4）；`viewed_solution_before_answer=TRUE` → 不得为 E1/E4/E5 | `kernel/contracts/evidence.py:70-73`；`attempts/evidence.py:78-99` | ✅ | 实测：L3+E1 → `hint_level_requires_e3`；viewed+E1 → `viewed_solution_requires_e3` | — | — |
| 4.2 配套字段（522–531） | `evidence_weight`、`weight_source'(v1_prior/calibrated/degraded)`、`hint_detail`、`parser_confidence` 第一版就建并写 | `attempts/models.py:131-137`；`evidence.py:37-40`（三位小数）、`:108-113`（V1 拒绝 `calibrated`） | ✅ | 字段齐、写入齐；`calibrated` 被显式拒绝（符合"V1 不伪装校准"） | — | — |
| 4.2 V2 权重校准门槛（543–545） | 某 (学科, 证据类型) 累计 ≥2000 条且覆盖 ≥3 space 才可置 `calibrated` | 仅 `evidence.py:108-113` 拒绝写入；**无统计脚本、无门禁检查、无 `weight_source` 分布报表** | 🟦 V2 | 门槛判断不存在（当前靠"恒定拒绝"达成，语义等价但不具备 V2 可运营性） | `evaluation` 加 `weight_calibration` 报表 + 写入前置校验 | M |

#### 4.3.1 后验定义与增量更新

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 4.3.1 先验与封顶（567–569） | `α0=m·n0, β0=(1−m)n0`；`n0` 一律封顶 10；无先验 `Beta(1,1)`；先验伪计数不衰减 | `estimator.py:40`（`PRIOR_N0_CAP=10`）、`:98-124`（n0 `min()` 封顶）、`:352-358`（`decayed_evidence` 只衰 A/B，先验不动） | ✅ | 实测 `prior_from_estimate(0.9, 100) → (9.0, 1.0)`，封顶生效 | — | — |
| 4.3.1 增量更新公式（576–587） | `A←A·λ+w·y`、`B←B·λ+w·(1−y)`、`as_of←t`；状态只存 A,B,as_of，无需回放 | `estimator.py:279-310`；`service.py:468-500`（增量写） | ✅ | 增量路径与重放路径结果一致（`recompute` 用于更正） | — | — |
| 4.3.1 衰减系数与半衰期（573–574） | `λ(Δ)=2^(−Δ/H)`，`H=half_life_days`，**按学科/知识点配置**，默认 45，不由 LLM 生成 | `estimator.py:231-238`、`:461-469`（只读 `scheduler.half_life_days`，space 级） | 🟡 | **只有 space 级一个 H**，没有"按学科/知识点"（`user_knowledge_states.half_life_days` 列按行存，但写入时永远取同一个 space 值）；`defaults.json:6` 只有全局 45 | `half_life_days` 解析顺序改为 KP → 学科 → space → 45；配置段加 `mastery_half_life.by_subject` | M |
| 4.3.1 区间（584–585） | `Beta(α,β)` 的 `[5%,95%]` 分位，不得用近似分布冒充 | `estimator.py:132-223`（Lentz 连分式 + 二分求分位） | ✅ | 实测 `n=4` 时 `[0.343,0.924]`，`Δ=365d` 时回到 `[0.051,0.950]`（向先验回归、区间变宽，符合 590 行预期） | — | — |
| 4.3.1 有效证据量（586） | `eff_n = A_now+B_now`（不含先验），进入展示与选题 | `estimator.py:375-377`（`effective_sample_size`） | 🟡 | 函数存在但**调用点只有 0 处**：DTO 里透出的是 `independent_sample_count`（条数，不是有效量），`unstable`/`eff_n` 都不在 `KnowledgeStateView` | `attempts/contracts.py:22-38` 加 `effective_n`；4.6 详细模式消费 | S |
| 4.3.1 幂等与更正（565） | 同一 `client_attempt_id` 只入账一次；更正走反向事件 | `service.py:685-697`（幂等查询）、`:892-931`（锁 + 冲突回查）、`:944-1056`（反向事件 + `recompute`） | ✅ | `UNIQUE(space_id,user_id,client_attempt_id)` + 冲突回查双保险；更正必须反向且不能更正更正 | — | — |
| 4.3.1 半衰期敏感性分析（573–574） | 对 {30,45,90} 做敏感性分析并报告 | `evaluation/contracts.py:185`、`evaluation/cli.py:183`、`schemas.py:116`（`half_life_days` 可传） | 🟡 | 参数能传，但**没有内置 {30,45,90} 扫描与对比产出**；也没有"哪个 H 更准"的报告模板 | `evaluation` 加 `--sweep-half-life 30,45,90` + 报告段落 | M |

#### 4.3.2 五级状态映射 / 4.3.3 状态表

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 4.3.2 优先级 1 迁移掌握（603–605） | 满足"熟练掌握"且 60 天内 E5 通过（或客观判分 E6 通过） | `estimator.py:500-508`；`flags_for_state`（`:537-559`）按 `transfer_window_days=60` 判窗 | ✅ | 实测 `transfer` 可产出 | — | — |
| 4.3.2 优先级 2 熟练掌握（606） | `n_ind≥4` 且存在 E4 通过 且 `lo≥0.60` | `estimator.py:500-509`（`proficient_ok` 三条件） | ✅ | 与项目书逐字一致 | — | — |
| 4.3.2 优先级 3 基本掌握（607） | `n_ind≥3` 且 `p≥0.70` 且 `lo≥0.50` | `estimator.py:509-514` | ✅ | 同上 | — | — |
| 4.3.2 优先级 4/5 初步理解与未掌握（608–609） | `(n_ind≥1 且 p≥0.40)` 或 存在 E2/E3 记录 → 初步理解；其余未掌握 | `estimator.py:515-518`；`BetaState.has_e2_or_e3`（`:276,313-316`） | ✅ | 实测"仅 E3 → preliminary"成立 | — | — |
| 4.3.2 失败缓冲（611–613） | 最近一次独立失败 → 降一级（下限初步理解）；连续两次 → 至多初步理解，且 `p<0.40` 落未掌握 | `estimator.py:520-534` | ✅ | 实测：`transfer→proficient`（单败）、`→preliminary`（双败）、`p=0.30→unmastered` | — | — |
| 4.3.2 阈值配置化 + 4.3.3 DDL（615–657） | 全部阈值进 `ConfigRegistry` 可热更；状态表列齐全 | `defaults.json:99-108`（8 键）；`estimator.py:413-455`（`MappingConfig`）；`attempts/models.py:157-237`（22 列齐：`evid_a/b`、`as_of`、`prior_alpha/beta`、`half_life_days`、`n_ind`、`last/prev_independent_result`、`mastery_level`、`unstable`、`provisional`、`sched_step`、`next_review_at`、`scheduler_algorithm/version`、`schedule_reason`、`prior_source/confidence/version`、`estimator_version`、`schema_version`） | 🟡 | ① `provisional_min_independent` 硬编码默认 2（`estimator.py:427`），**不在配置段**；② `evid_a/b` 用 `Float` 而非 `NUMERIC(10,4)`（可接受，精度差异小）；③ `canonical_concept_id` 恒 NULL（`service.py:358`，与 8.x 评审后填写一致，非本节缺口） | `defaults.json` 补 `provisional_min_independent`；`MappingConfig` 已有读取逻辑 | S |

#### 4.4 冷启动（四层）

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 4.4 第 0 层：三级降级链算法（692–712） | 优先级 0 导入成绩（正确率收缩到 [0.1,0.9]，`n0=min(0.5×题量,10)`，`prior_confidence=0.45`）/ 自评（`m∈{0.3,0.5,0.7}`、`n0=2`、0.30）→ 优先级 1 公共图谱（0.35）→ 优先级 2 跨用户聚合（样本≥30，`n0=min(n/3,10)`，0.25）→ 优先级 3 LLM 图草案（0.15）→ 兜底 uniform | 只有 `Prior` 数据类与 `prior_from_estimate()`（`estimator.py:84-124`）；**没有任何一步"选择先验来源"的代码**；`prior_source` 只在 `model/迁移` 的 CHECK 里出现 | ❌ | 降级链（含 `prior_confidence` 档位、`n0` 三套算法、`imported` 的 `[0.1,0.9]` 收缩）**完全未实现**；无自评/导入成绩的输入接口 | 新增 `attempts/coldstart.py`：`resolve_prior(user, kp) -> Prior`；输入表 `user_prior_signals`（自评、导入成绩、错题本统计） | L |
| 4.4 第 0 层：接线到状态写入（723–728） | 新建 `user_knowledge_states` 行时按降级链得 `prior_alpha/beta/source/confidence/version` | `attempts/service.py:346-381`（`_new_row` 已写全部 prior 字段，值来自 `self._prior_for`）；`:383-391`；**但** `attempts/module.py:147` 构造 `StateRepository(config=..., estimator=...)` 时**没传 `prior_provider`** | ❌ | 生产链路 `prior_provider is None` → 恒 `UNIFORM_PRIOR`：`prior_source='uniform'`、`prior_alpha=prior_beta=1.0`。**接口齐全、实现为空**，属"钩子没插电" | 同上 + `module.py` 注入 `prior_provider=coldstart.resolve_prior` | S（接线本身） |
| 4.4 第 0 层：三条硬约束（713–721） | ① LLM 永不产出条件概率数值 ② 先验只用于候选排序，禁止渲染成"掌握度 XX%" ③ 公共图谱导入必须记 `source_ref`/版本 | ① 无 LLM 先验代码，天然满足；② **无消费方**（没有任何排序用 `prior_confidence`）；③ `knowledge/models.py:97`、`importers/taxonomy.py:17-25` 的 `source_ref`/`graph_version` 已落 | 🟡 | ② 未实现（先验没接线，自然也没进排序）；③ 满足 | ② 与 4.4 第 1 层选题一起做（`tie-break: 图谱拓扑 > 考试权重`） | M |
| 4.4 第 1 层：诊断节点与题量预算（737–743） | 诊断单元=章节/考点簇（每学科 6–10 节点）；每节点 2–3 题；单 session ≤20 题；≤3 个 session；节点优先级=考试权重×拓扑靠前；惰性细化 | 无 `diagnosis` 模块、无诊断节点表、无 session 表；`knowledge` 只提供 `prerequisite_ids`/`node_ids_for_stage`（`knowledge/contracts.py:48-97`） | ❌ | 整层缺失：节点聚合规则、预算计数器、session 生命周期、惰性细化（节点级=成员考点汇总）都没有 | 新模块 `app/modules/diagnosis/`（§3.4 给出最小方案） | XL |
| 4.4 第 1 层：诊断选题（745–754） | `q_j=clamp(p_k−γ(d_j−0.5),0.05,0.95)`，`γ=0.5` 可配；取 `|q−0.5|` 最小；tie-break 链=拓扑靠前>考试权重>题型未出现>固定种子；受 5.1 冷却与复测窗口约束 | `planning/selector.py:229-285` 是**完全不同的公式**（4 维加权规则排序，`ranking.py:12-17`）；诊断用 `γ` 公式不存在 | ❌ | 诊断选题公式未实现；且 `tie-break` 现有实现是 `question_id` 字符串升序（`selector.py:285`），既非拓扑也非考试权重 | `diagnosis/selection.py` 独立实现（不要污染 AQSE 的 5.1 排序） | L |
| 4.4 第 1 层：停诊规则（759–777） | 取 `S(k)`=本次 session 内 E1/E5 子序列（相邻间隔 ≤7 天，遇 E3/看解析断开）；末尾 2 项全对/全错→停诊并排 1 题变式复测；一正一负→不停诊、标 `unstable`、最多再出 2 题 | 全仓无 `S(k)`、无 7 天窗口、无停诊状态；`tests` 里也没有"停诊"相关用例（`grep 停诊/diagnos` 命中 0） | ❌ | 停诊状态机整体缺失 | 同上（`diagnosis/stop_rule.py` 纯函数 + 单测，最容易先做完） | M |
| 4.4 第 1 层：`unstable` 与 provisional（774–781） | `unstable` 独立标记并单独 API 返回；停诊结论 `provisional=TRUE` 不阻塞出结果，24h 内变式复测后转 confirmed | `service.py:448-452`（`unstable = last ≠ prev`，无窗口/无 E3 断开）；`:445-447`、`estimator.py:425-427`（`provisional = n_ind < 2`）；`attempts/contracts.py:22-38` **View 无 `unstable`** | 🟡 | ① `unstable` 的定义被简化成"最近两次结果不同"，缺 7 天窗口与 E3 断开；② `unstable` 未进 `KnowledgeStateView`/响应 DTO（`VERIFICATION.md:308` 也记为残留）；③ `provisional` 语义是"证据不足"，不是"诊断结论待确认"，复测后不会主动改判 | `contracts.py` + `schemas.py` 透出 `unstable`；`provisional` 增加来源枚举（`evidence_insufficient`/`diagnosis_pending`） | M |
| 4.4 第 1 层：三档粗分类输出（796–797） | 只输出"大概率会 / 大概率不会 / 说不准"+ `unstable`/`provisional`，**不给百分比** | `attempts/api.py:140-150`、`schemas.py` 直接返回 `mastery_prob` 与 `uncertainty` 浮点 | ❌ | 三档分类不存在；当前 API 恰好是项目书**禁止**的"给百分比"形态 | `GET /states/diagnosis-summary`（三档 + 副标记，不含浮点） | M |
| 4.4 第 1 层：变式复测选题（783–794） | 硬规则①同知识点 ②`variant_group` 不同 ③难度差 ≤0.1 ④近 `c_r` 轮未出现；软规则⑤题型优先不同（退化时置 `degraded`） | 无 `find_variant_questions`；`questions/models.py:103-120` **无 `variant_group` 列**；`planning/tasks.py:387-432` 建任务时**不带任何 `question_id`** | ❌ | 选题函数与题库字段双缺；E3 复测任务目前是"空任务"，前端无法知道复测哪道题 | `questions` 加 `variant_group` 列 + 导入侧回填；`diagnosis/retest.py` 实现 4 硬 1 软 | L |
| 4.4 第 1 层：兜底与降档（789–794） | 找不到合规变式 → 延迟 24h 用原题复测，`is_retest=TRUE`、`retest_degraded=TRUE`、`weight_source='degraded'`、E4 0.90→0.80 | `planning/tasks.py:396-432`（24h 到期 ✓、`is_retest=True` ✓、`parent_attempt_id` 校验在 `evidence.py:101-106`）；`weight_source='degraded'` 折扣在 `evidence.py:169-172`；**`retest_degraded` 全仓不存在**；**无生产代码写入 `WeightSource.DEGRADED`** | 🟡 | 折扣机制在但**永不触发**（只有调用方显式传 `weight_source=degraded` 才生效）；缺 `retest_degraded` 列与"选原题"逻辑 | `attempts` 加 `retest_degraded` 列（`evidence.py` 校验 + `resolve_weights` 双信号驱动） | M |
| 4.4 第 2 层：早期运行期（799–808） | Beta 后验为主力；答错时**先查先修节点状态**（上游塌了不算下游不会），基础遗忘不自动推断下游遗忘 | `planning/scheduler.py:137-178` 的 `prereq_gap` 只在**选题/容量**里被调用（`selector.py:151-169`、`capacity` 未用）；**作答后无任何"先查先修"动作**，也不产出提示 | 🟡 | "答错 → 查先修 → 提示/抑制"的运行时动作缺失；只有选课时候选过滤 | `planning` 订阅 `attempt.recorded`：失败时调 `prereq_gap`，命中则产出 `prerequisite_gap` 提示 + 抑制下游任务 | M |
| 4.4 第 3 层：成熟期切换（810–827） | `n_ind≥200 且 coverage≥0.6` 触发；影子 ≥2 周；三档冷启动指标全胜；ECE 相对降 ≥15% 且绝对 ≤0.05（bootstrap 下界判定） | `evaluation` 有指标与 bootstrap，但**无切换开关、无 `knowledge_coverage` 定义与计算、无影子运行** | 🟦 V2 | 门槛逻辑与覆盖率口径均未实现（V2 前须先定义 `coverage` 的分子分母） | `evaluation` 加 `coverage` 指标；`estimator` 注册表加 `switch_guard` | L |

#### 4.5 群体校准 / 4.6 展示规则

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 4.5 群体校准与个人状态（834–836） | 共享经校准的**题目参数与模型参数**；每人独立状态；数据不足自动降级并展示不确定性 | 个人状态独立 ✓（`user_knowledge_states` 无 `space_id`）；**题目参数不存在**：`questions` 只有 `difficulty` 单值，无区分度/猜测率/标定版本；`evaluation` 只是离线指标，不回写 | ❌ | 无题目参数表与标定流程；无"校准版本"字段；降级路径也没接（因为升不上去） | 新表 `question_parameters(question_id, difficulty_b, discrimination_a, guess_c, calibration_version, sample_n)`；V1 只建表不标定 | M（建表）/XL（标定） |
| 4.6 分级展示（842–846） | **简单模式默认**（通俗表述："目前做了 3 题，估计还不太准"）；**详细模式可切换**（`mastery_prob`/`uncertainty`/`sample_count`/`estimator_version`） | 前端默认即展示百分比与 badge：`DashboardPage.tsx:226-246`、`MasteryBadge.tsx:54-64`、`index.css:1033-1043`；无模式开关、无配置项 | ❌ | 展示分级完全缺失，当前只有一个"详细模式" | 后端加 `display_mode`（user/space 配置）+ 文案模板；前端 toggle 另计 | M |
| 4.6 禁止统计术语直出（840） | 不得直接向用户展示"置信区间""不确定性 0.73" | `attempts/api.py:140-150` 直接返回 `uncertainty`；`DashboardPage.tsx:234` 显示 `mastery_prob` 百分比 | ❌ | 违反 840 行：默认界面就是统计数字 | 同上 + DTO 增加 `display` 段（`band`/`hint_text`），浮点仅在 `detailed` 下返回 | M |

### 2.2 第 5 部分：自适应选题引擎 AQSE

#### 5.1 两阶段决策

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 5.1 硬约束：学段/学科/范围 + space 隔离（859） | 学段、学科、范围三者都要匹配，并叠加 `space_id` 隔离 | `planning/selector.py:234-240`（`stage_tag` 比对）；题库侧已按 space/scope 授权；**`subject` 从未参与过滤** | 🟡 | **学科过滤缺失**（同 stage 下跨学科候选可入选）；`space` 隔离靠题库侧，selector 自身不校验（可接受但需文档说明） | `selector.py` 加 `candidate.subject` 与 `ctx.active_subject` 比对 | S |
| 5.1 硬约束：必要先修复用 `prereq_gap()`（860–861） | 唯一权威，不得维护第二套阈值 | `selector.py:151-169,248-251`；注入点 `container.py:85-89`；测试 `test_aqse_calls_the_single_prereq_gap_implementation` | ✅ | 做得对：AQSE 与复习侧共用同一函数 | — | — |
| 5.1 硬约束：质量 A/B + 难度 range（862–863） | 正式测评仅 A/B；难度落在 space `difficulty_range` | `selector.py:199-211`（formal 类型 + `allowed_grades`）、`:84-102,244`（range 只能被收窄） | ✅ | 质量按任务类型区分，难度范围取交集而非替换 | — | — |
| 5.1 硬约束：时间与考试范围匹配（864） | 排除超出可用时间/不在本次考试范围的题 | 无 `exam` 实体、无时间预算过滤；仅 `metadata.estimated_seconds` 用于打分（`selector.py:262`） | ❌ | 无考试范围概念、无"剩余可用分钟"过滤 | 依赖 Top10-#10 的 `exam_date` 表；`selector` 加 `max_seconds` 上限过滤 | M |
| 5.1 硬约束：短时重复 + 冷却 `c_r`（865–866） | 未到复测窗口的原题不出；同题型/知识点 `c_r` 轮内不重复 | `selector.py:171-182`（读 `metadata.cooldown_rounds_remaining` / `last_seen_rounds_ago`）、`:232-233`（`limits.exclude_question_ids`） | 🟡 | 冷却**依赖调用方喂 metadata**，全仓无写入方、无"轮次"记账（`c_r` 的 `cooldown_rounds` 配置默认 0，`defaults.json` 无该键）；"复测窗口"判断不存在 | `planning` 加 `question_exposure` 记账（round 序号）+ 复测窗口判定；`defaults.json` 补 `aqse.cooldown_rounds` | M |
| 5.1 第二层：8 个排序目标 + 策略热更（868–879） | 薄弱程度与不确定性、测量信息价值、预期收益、遗忘风险、目标匹配、时间成本、认知负担/每日上限、训练多样性；不同任务不同策略 | `ranking.py:12-17` 只有 4 维：`mastery_gap(0.4)/difficulty_fit(0.25)/novelty(0.15)/cost(0.2)`；权重可配且归一（`normalize_weights`） | 🟡 | **缺 4 类目标**：① 不确定性未进（`mastery_gap=1−p` 未与 `uncertainty` 结合）② 测量信息价值（应随 `uncertainty` 升高而升）③ 遗忘风险（应读 `next_review_at`）④ 目标匹配 / 认知负担 / 训练多样性（只有 `max_per_knowledge_point` 粗保护） | `ranking.py` 扩到 8 维，缺的维度先给"可解释但默认权重 0"的占位，配 `aqse.weights` 热更 | L |
| 5.1 确定性可复现（879、5.4 905） | 同输入必须字节级同一顺序 | `selector.py:285`（`(-score, question_id)` 排序）；`capacity.py:82-91`（含 total tie-break） | ✅ | 无随机源；打分权重全为常量 | — | — |

#### 5.2 任务类型策略

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 5.2 六类任务各自优先项（881–890） | 知识学习→先修/理解/漏洞；能力训练→认知操作/测量价值；综合应用→多知识组合；测评→信息量/覆盖；复习→遗忘风险/不确定性；考试准备→范围/题型分布/时间效率 | `selector.py:198-211` 只用 `task_type` 判"是否正式测评"（决定质量门槛）；**权重对六类任务完全相同** | ❌ | 无 `strategy_profiles` 配置、无按任务类型切换权重/硬约束的机制；"能力训练/综合应用/考试准备"在选题侧与"知识学习"无差别 | `aqse.task_profiles.{new,ability,exam,review,test}`：每类一份 weights + 额外硬约束；`select()` 按 `task_type` 取 profile | L |

#### 5.3 难度与教学干预

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 5.3 难度四维分解（894–895） | 难度 = 知识难度 + 认知复杂度 + 操作复杂度 + 综合程度，动态预测并考虑近期稳定性 | `questions/models.py:120` 单一 `difficulty: float` | ❌ | 无四维字段、无组合公式、无"近期稳定性"修正 | `questions` 加 4 个分量列（可空）+ 组合函数；V1 允许手工填 | M |
| 5.3 用户可选难度档（895） | 简单/适中/挑战，手动调整后系统暂时尊重 | 无接口、无字段、无配置 | ❌ | 完全缺失 | `user/space` 配置加 `difficulty_preference` + `preference_expires_at`（"暂时尊重"）+ `selector` 读它平移 range | M |
| 5.3 能力训练暴露漏洞的 6 步流程（897–899） | 暂停当前任务→结合历史判断是否真缺口（偶发失误不认定）→提示用户→建议切换知识训练→保留原任务进度→补齐后返回 | `tutor/api.py:398-402` 只有会话级 `pause`；无"切换建议"、无"保留进度再返回"、无能力训练任务概念 | ❌ | 6 步全缺 | `tutor` + `planning` 协同：`intervention` 服务产出建议事件，任务表加 `paused_for`/`resume_after` | L |
| 5.3 一次偶发失误不认定（898） | 单次失败不得直接认定知识缺口 | 间接满足：`prereq_gap` 要求 `n_ind≥2`（`scheduler.py:169-172`）；映射有失败缓冲（`estimator.py:523-533`） | 🟡 | 规则精神在，但**没有"能力训练场景下的判定函数"**（现有两处都不是该场景） | 随 6 步流程一起实现（`evidence_window≥2 且 至少一次非 E3` 判据） | S |

#### 5.4 演进路径

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 5.4 V1 = 确定性硬约束 + 规则排序（905） | 权重配置可热更，无学习型排序 | `ranking.py:29-47` + `ConfigRegistry`；`selector.py` 无模型调用 | ✅ | 符合 V1 边界；`docs/audits/deadcode.md` 的"0 订阅者"结论已过期（见 §5） | — | — |
| 5.4 V2 = 学习收益预测 + 影子模式（906） | Shadow Mode 评估 | `evaluation` 模块可离线跑规则基线 vs 可选后端，但无 A/B 影子分流 | 🟦 V2 | 影子分流与收益预测缺失 | `evaluation` + `strategy_experiments` 表（已建未用） | L |
| 5.4 V3 = 受约束 Contextual Bandit（907–920） | 延迟反馈 kernel、动态人群、冷却、双层优化；奖励=延迟保持率 | 无 | ⬜ 明确不做 | 代码里也无越界实现（这点是好的） | — | — |

### 2.3 第 6 部分：复习、目标与计划

#### 6.1 状态机与销号

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.1 五级状态与 4.3.2 一致（928–936） | 五级定义与判定规则同 `mastery_mapping` | `estimator.py:477-534` 唯一产出点（`service.py:453` 只赋值） | ✅ | 没有第二套判定 | — | — |
| 6.1 错题销号硬规则（938–940） | 看过解析重做对 → 只到"初步理解"；**必须**一次无提示延迟复测或同考点变式独立通过才移出高频错题列表；销号只看 E4/E5 | `questions/service.py:640-710`（`user_question_set_items` 纯 CRUD）；**无任何代码在 E4/E5 通过后改 `kind='wrong'` 记录** | ❌ | 销号规则未实现：既无"入列"触发（答错自动进错题集），也无"出列"触发 | `attempts` 发布 `knowledge.state_changed`；`questions` 订阅并维护 wrong 集（入列=E1/E2/E3 错，出列=E4/E5 无提示通过） | M |
| 6.1 伴随信息（942） | 记录掌握概率、不确定性、独立次数、提示后表现、下次复测、题型情境、遗忘风险 | ①②③ 有（`states` 行）；④ 只有 `soft_evidence_weight`（E2）；⑤ `next_review_at` 列有但常为空；⑥⑦ 无 | 🟡 | 缺"提示后表现"的聚合视图（按 KP 统计 E2/E3 比例）、缺"遗忘风险"派生值、缺题型情境维度 | `KnowledgeStateView` 扩字段 + `attempts` 聚合查询 | M |
| 6.1 不混成总分（944） | 掌握/能力/遗忘风险/短期表现分开建模 | `attempts/models.py` 三张表分开（知识状态/能力状态/事件）；能力表仅空占位 | ✅ | 结构正确（能力估计本身是 V2） | — | — |

#### 6.2.1 固定间隔规则

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.2.1 调度单元与状态列（960–961） | 单元=`(user,kp)`；状态存 `sched_step`/`next_review_at` | 列在（`attempts/models.py:211-214`）；写入只有 `apply_schedule`（`service.py:253-286`），触发源只有 `review.scheduled` 事件，而该事件**只由手动 API 发出**（`planning/api.py:414-437`） | 🟡 | **没有"作答 → 排程"的自动链路**：`attempt.recorded` 订阅者只处理 E3 建复测（`planning/module.py:89-139`），不算下一次复习 | `planning` 的 `AttemptRecordedHandler` 增加：按证据类型映射 `event`（E1/E4→`pass`、E5→`E5`、E2→`E2`、E3→`first_contact`、错→`fail`）并调 `review.schedule()`；需要把当前 `step` 从 `states` 读回 | L |
| 6.2.1 间隔表与 `eff(s)`（963–966） | `[1,3,7,14,30,60]`、`interval_scale`（初中 0.8/大学 1.0）、`eff(s)=max(1,round(...))` | `intervals.py:94-106`；`defaults.json:3-6`；space 覆盖 `:294,304,312` | ✅ | 实测 `scale=0.8 → [1,2,6,11,24,48]`，`scale=1.0 → [1,3,7,14,30,60]`，四舍五入为 half-up | — | — |
| 6.2.1 更新规则 7 行（968–979） | 首次/E3→`s=0`；通过(未超时)→`s+1`；通过但超时→不变；E5→`s+2`；E2→不变；失败→`s−2`(下限0)；逾期通过→不升级 | `intervals.py:122-148`（`step_after_event`） | ✅ | 实测 `s=3`：pass→4、pass_slow→3、E5→5、E2→3、fail→1、overdue_pass→3、E3/first_contact→0，与表逐行一致；但**"耗时 ≤2×预计"的判定没有实现**（`pass` vs `pass_slow` 由调用方选，无自动比较） | `step_after_event` 前加 `elapsed_ratio` 判定（`duration_ms` 已在事件里） | S |
| 6.2.1 逾期不自动降级（981） | 逾期本身不降级，只有复习失败才降 | 无自动降级代码路径（正确） | 🟡 | 但**没有逾期判定**："逾期天数 > 当前间隔且通过"的 `overdue_pass` 分支无人计算，只能由调用方传入 | 同"自动排程"改动里一并算（比较 `now` 与 `due_at` + `eff(s)`） | S |
| 6.2.1 考试倒计时（982–983） | 存在 `exam_date` 时 `eff(s) ← min(eff(s), max(1, floor(days_to_exam/2)))` | 无 `exam_date`（`planning/README.md:94-95` 自认）；`fixed_interval_due` 无该入参 | ❌ | 无考试实体、无裁剪 | `planning` 加 `exams` 表（user/space/exam_date/scope）+ `fixed_interval_due(exam_date=...)` 参数 | M |
| 6.2.1 可复现与唯一后端（954–957） | 每个任务记 `scheduler_algorithm`/`version`/`schedule_reason`；前端不算 | 三列在 `planning/models.py:130-136` 与 `attempts/models.py:215-221`；前端无算法代码 | 🟡 | 列在、写入路径有，但**默认值恒为 `fixed_interval`/`v1`**（因为自动链路没跑，`schedule_reason` 多为空）；`attempts` 侧 `schedule_reason` 只在 `apply_schedule` 时写 | 随自动排程接线后自然改善；补"重算/回滚后仍可复现"的单测 | S |
| 6.2.1 E3 强制 24h 复测（973） | E3 之后 `s=0`，24h 内必须复测 | `planning/tasks.py:396-432`（默认 `due=now+24h`，幂等）；`planning/module.py:89-139`（订阅 E3 自动入队）；测试 `test_e3_enqueues_exactly_one_retest_task` | ✅ | 任务创建与幂等都正确（但任务是"空任务"，见 4.4 变式选题缺口） | — | — |

#### 6.2.2 先修感知调度

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.2.2 判据（994–995） | `prereq_gap(p) = (n_ind≥2) AND (mastery < prereq_floor)`，`floor` 默认 0.35 | `planning/scheduler.py:137-178`（`DEFAULT_PREREQ_FLOOR=0.35`，`:160-178`） | ✅ | 返回 `floor−mastery`（最差先修），与文档一致 | — | — |
| 6.2.2 证据不足不抑制（997–998） | `n_ind<2` 一律不判"塌了" | `scheduler.py:169-172`；测试 `test_prereq_gap_requires_two_independent_samples` | ✅ | 明确 `continue` 跳过 | — | — |
| 6.2.2 抑制 + 改推先修 + 记 `structural_log`（1000–1004） | 抑制候选 `k` 的 boost（置负）；把 `p` 的复习任务入队，`reason='prerequisite_gap'`；记结构日志 | `selector.py:248-251` 只做"排除"（相当于无限负 boost）；`planning/tasks.py:676-678` 的 boost 只有 `+1.0`（容量顺延）；**无 `structural_log`、无"改推 p 入队"** | 🟡 | 抑制实现了（形式不同），但"改推先修任务入队 + 原因记录"缺失；`priority_boost` 没有负数通道 | `planning` 加 `structural_log` JSONB（在 `tasks.payload` 或独立表）+ `prerequisite_gap` 任务生成 | M |
| 6.2.2 唯一权威（1006–1008） | 先修是否达标只由 `prereq_gap()` 判定；5.1 必须调同一函数 | `container.py:85-89`（selector 注入同一实例方法）；测试 `test_aqse_calls_the_single_prereq_gap_implementation` | ✅ | 无第二套阈值 | — | — |
| 6.2.2 反向约束 + 单测（1009–1010） | 禁止自动推断全部下游遗忘，必须逐个抽样；单测必须覆盖 | `scheduler.py:151-178`（只查直接/间接先修，不反向传播）；测试 `test_prereq_gap_does_not_cascade_to_unrelated_nodes` | ✅ | 满足"单测必须覆盖"这条硬要求 | — | — |
| 6.2.2 FSRS 换判据需另发版本（1011–1012） | 不得在 V1 混用 `stability` | `scheduler.py:99-105,128-132`（`scheduler_poc.enabled` 即 fail-closed）；`offline/fsrs` 隔离 | ✅ | 越界会被拒绝（有 `ValidationFailed`） | — | — |

#### 6.2.3 容量账本

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.2.3 `raw_capacity` 公式（1017–1024） | `available_minutes`（可临时下调）→ `avg_sec[c]=EMA(近30条)` → `weighted_avg_sec`（近7日占比）→ `completion_factor=clamp(近7日完成率,0.5,1.0)` → `raw_capacity=floor(...)` → `daily_quota=min(raw, cap 和)` | `scheduler.py:217-222`：`quota = daily_new_max+daily_review_max+daily_other_max`（**没有时间维度**）；`capacity_ledger.avg_minutes_by_type` 列存在（`planning/models.py`）但**从不写**；`defaults.json:56-62` 无 `daily_minutes`/`default_item_seconds` | ❌ | 整条公式缺失；"临时下调可用时长"无处可调 | `planning/capacity.py` 加 `compute_quota()`（纯函数，输入：`daily_minutes`、`avg_sec_by_cat`、`completion_rate`）；`attempts` 提供 duration 聚合；`capacity_ledger` 写 EMA | L |
| 6.2.3 六类软上限（1026–1035） | overdue 50% / due_recent 40%（含逾期≤2天）/ e3_retest 15% / exam_prep `exam_prep_max_ratio`(0.4) / new `daily_new_max` / ability 填充+保底；**cap 是单类上限，不可叠加** | `capacity.py:94-112`（三档比例 + exam + new）、`:115-204`（按 `CATEGORY_ORDER` 逐个分配，`remaining` 递减） | 🟡 | ① 比例上限实现正确（实测 overdue=32=50%×65）；② **`exam_prep` 的 40% 实际拿不到**：与 ability 同属 `other` 组，被 `daily_other_max=10` 卡住（实测只拿到 10）；③ `exam_prep` 无"距考试≤30 天"门槛（见 4.4 考试维度） | `capacity.py` 里给 `exam_prep` 单独配额池（不与 ability 共享 `other` 上限），并加 `exam_date` 门槛 | M |
| 6.2.3 能力训练保底（1037–1039） | 本周 ability 任务数 < `ability_min_per_week`(2) → `reserve=max(1,10%×quota)` | `capacity.py:147-152`；`scheduler.py:354-370`（近 7 日计数） | ✅ | 实测 quota=65 时 `reserve=6`，ability 实得 10（保底 + 余量） | — | — |
| 6.2.3 分配循环与断言（1041–1053） | 逐类 `n=min(eligible,cap,remaining)`；`alloc["ability"]=min(eligible, reserve+remaining)`；`sum(alloc) ≤ daily_quota` | `capacity.py:154-204` | ✅ | 实测各类达 cap 时总数恰好 65，未越界；`deferred` 有完整列表 | — | — |
| 6.2.3 E3 不突破总量 + 容量不足建顺延任务并记原因（1055） | E3 复测不得挤爆 quota；挤不下要**创建顺延任务并写原因** | `planning/tasks.py:619-632`：只给被裁掉的 task 打 `defer_reason='capacity'` 和 `payload.deferred_by`，**不改 `due_at`、不建新任务** | 🟡 | 语义偏差：文档要求"创建顺延任务"，实现是"给原任务打标"（任务仍是同一个 due，用户看不到被顺延到哪天） | `capacity_allocate` 里对 deferred 任务调用 `postpone_task(reason='capacity')`（已有方法） | S |
| 6.2.3 事务化与幂等（1056–1058） | `(user_id, ledger_date)` 唯一；单事务 `SELECT … FOR UPDATE`；**重复请求幂等返回同一批任务** | `scheduler.py:340-352`（`with_for_update`）、`:372-419`（dialect upsert） | 🟡 | **实测偏差**：第一次分配 65 条后，第二次相同请求返回**全 0**（`counts` 各项皆 0），不是"同一批"。好处是不会重复消耗，坏处是网络重试会把任务"吞掉" | `capacity_ledger` 加 `last_batch_ids JSONB`（或 `capacity_allocations` 子表），命中同一 `request_key` 直接回放 | M |
| 6.2.3 验收场景 6 项（1059–1060） | 各类达 cap、并发分配、临时下调时长、E3 挤占新知识、复习积压保底、考前套卷 | 测试有 `test_capacity_caps_and_quota_are_never_exceeded`、`test_capacity_ledger_is_unique_per_account_day`；**"临时下调时长"无字段可测**、"考前套卷"无 exam 可测、并发只有 SQLite 唯一约束兜底 | 🟡 | 6 个场景里 2 个不可测（缺字段）、并发仅弱保证 | 随 quota 公式落地补齐；PG 上加并发用例 | M |
| 6.2.3 被动顺延规则（1062–1063） | 顺延任务必须打 `defer_reason='capacity'`；**次日排程优先级 +1 档** | `tasks.py:628-631`（打标）、`:676-678`（`priority += 1.0`） | ✅ | 实现与文档一致（+1 档 = 数值 +1.0） | — | — |
| 6.2.3 连续顺延 ≥3 天 → 负荷再协商（1064–1067） | 展示积压结构 + 三选项（提高时长/下调目标/顺延期限）+ **用户选择后写入待确认队列** | `tasks.py:532-535`（`needs_renegotiation = postponed_count >= 3`，只返回布尔）；无三选项文案、无队列写入 | 🟡 | 只到"提醒信号"，没有协商闭环；`postponed_count` 是累计而非"连续天数"（同一天多次顺延会误触发） | `postpone_task` 改判"连续自然日"；`planning` 调 `PendingConfirmationService.create(kind='load_renegotiation')` | M |
| 6.2.3 统一调度公式（1069–1075） | `next_batch=⋃ sort_by(due_at − priority_boost)[:alloc]` | `capacity.py:82-91`（`candidate_sort_key`：`(due, -priority, kp, question_ids)`） | ✅ | 实现即公式（`-priority` 等价 `due − boost`）；tie-break 稳定 | — | — |
| 6.2.3 可观测性（1077–1078） | 每个 `due_at` 可下钻：步级与规则、结构性 boost 加了多少、**是否被容量裁剪**；字段第一版埋全 | `tasks.schedule_reason`（64 字符）、`scheduler_algorithm/version`、`payload.deferred_by` | 🟡 | 缺"步级/规则明细分"结构化字段（`schedule_reason` 是自由字符串，实测值形如 `postponed:next_day`）；无"被裁剪"标记落到任务上（只落在内存 `outcome.deferred`）；无结构化日志 | `tasks.payload.schedule_trace`（`{step, rule, boost, capped_by}`）；容量分配时回写 `capped_by` | M |

#### 6.2.4 FSRS 升级路径

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.2.4 V1 不启用（951–953、1082–1085） | 唯一生产调度器=固定间隔+`prereq_gap`+容量账本；FSRS 不得写生产 `due_at` | `scheduler.py:99-105,128-132`（fail-closed）；`offline/fsrs/` 与 `app/**` 严格隔离（`--check-isolation` 覆盖 178 文件） | ✅ | 边界守得最干净的一处 | — | — |
| 6.2.4 升级门槛（1084–1085） | 公开集单调性 + 离线回测 + 影子对照 + 异常回退 + 版本化参数与迁移 | `offline/fsrs/` 有 PoC 与参数，`fsrs_params` 表**未建**；无影子/回退流程 | 🟦 V2 | 门槛清单只有 PoC 一半 | 阶段 3 再做 | L |

#### 6.3 目标结构

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.3 三级目标结构（1087–1089） | 长期→阶段→短期，不强制拆三级 | `planning/domain.py:11`（`GOAL_TYPES=(long,stage,short)`）；`planning/models.py:40-66`（`parent_goal_id` 自引用） | ✅ | 结构正确，允许不拆（`parent_goal_id` 可空） | — | — |
| 6.3 默认学习空间（1091） | 默认三类：课程学习 / 目标学习 / 自由探索；可自定义空间与子空间 | `identity/models.py:44`：`SPACE_KINDS=('individual','class','mixed')` —— 这是 8.x 的**空间类型轴**，与 6.3 的"用途轴"不同；无子空间（`parent_space_id`） | ❌ | 6.3 的默认空间与子空间均未实现 | `spaces` 加 `purpose(enum: course/goal/free/custom)` + `parent_space_id`；开通 space 时预置三个 | M |
| 6.3 一空间多目标（1091） | 主次、进度、期限、优先级 | `priority/target_date/status` 有（`models.py:54-56`）；**进度无字段** | 🟡 | 缺 `progress`（0–1 或里程碑）与"主/次"语义（`priority` 整数可兼作主次） | `goals` 加 `progress`/`is_primary` | S |

#### 6.4 目标权限与资源协调

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.4 用户自主 + AI 草案 + 缺口建议（1095–1096） | 用户可自定目标，也可让 AI 出草案；AI 发现缺口并建议 | `planning` 只有 CRUD（`tasks.py:191-252`）；`tutor` 无目标相关能力（`grep goal` 在 tutor 无命中） | ❌ | 无 AI 草案接口、无缺口分析 | `tutor` 加 `POST /tutor/goal-draft`（产出进待确认队列，不直接落库） | L |
| 6.4 用户决定优先级 + 不可行时诚实指出并给替代（1097、1100–1101） | 优先级终审归用户；最高优先级不可行必须明说并给方案 | `priority` 由请求体直接写入（`tasks.py:206,235-236`）——**"用户决定优先级"部分成立**；可行性分析无 | 🟡 | 无期限/收益/难度/依赖/资源冲突的分析器 | 随上一条一起（同一分析器产出"不可行理由 + 替代方案"） | M |
| 6.4 重要变更进待确认队列（1099） | 目标/计划/优先级/资源变更需用户确认后生效 | `planning` **从不** import/调用 `PendingConfirmationService`（该服务在 `platform` 已注册并有 CRUD） | ❌ | 关键联动缺失：现在改目标直接生效，违背 1099 | `planning._get_goal` 写入路径加"重大字段变更 → 建 confirmation + 暂存 diff" | L |
| 6.4 临时新增目标准入评估（1101） | 临时目标先做准入评估 | 无 | ❌ | 完全缺失 | 同上（`admission_check` 纯函数：工期 × 容量 × 现有目标冲突） | M |
| 6.4 拒绝后尊重，新证据才重新协商（1102） | 用户拒绝调整后不反复劝；只有新证据足够才重提 | 无"建议被拒"记录 | ❌ | 无状态可判"是否已拒绝过" | `pending_confirmations` 加 `rejected_reason` + `retry_after` | S |

#### 6.5 目标完成与结案

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.5 目标标准（1106–1107） | 标准可由用户自定义或 AI 生成；支持考试成绩/知识掌握/能力表现/实际成果四类 | `goals.meta` 自由 JSON（`models.py:61-63`），无 schema、无校验、无类型 | 🟡 | 无 `success_criteria` 结构（类型 + 指标 + 阈值 + 证据来源） | `goals` 加 `criteria JSONB` + JSON Schema 校验 | M |
| 6.5 三类区分（1109） | 执行进度 / 实际成果 / 目标达成验证 分开 | 无进度字段、无成果实体、无验证记录 | ❌ | 三者都不存在（与 6.3 的 `progress` 缺口同源） | `goal_progress`（进度）/`goal_outcomes`（成果与证据）/`goal_verifications`（验证与确认） | L |
| 6.5 客观自动判定 / 主观 AI 报告 + 用户确认（1111） | 客观目标自动判；主观需 AI 评估报告 + 用户确认 | 无判定器、无报告生成、无确认流程 | ❌ | 完全缺失 | 复用 `pending_confirmations(kind='goal_verification')` + `tutor` 生成报告 | L |
| 6.5 结案保留与可重开（1113） | 保留目标/标准/调整历史/时间投入/成果/证据/报告/确认；可重开并记录原因 | `archive_goal` 只把 `status` 改 `archived`（`tasks.py:251-252`） | 🟡 | 归档即"改状态"，没有结案快照、没有调整历史、重开无原因记录 | `goal_closures` 表（快照 + 报告引用 + 确认人）+ `reopen_reason` | L |

#### 6.6 未完成任务、负荷保护与督促

| 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 6.6 确定性重排（1117–1119） | 可顺延、**压缩、拆分、调整顺序、延后低优先级** | `tasks.py:488-535` 只有顺延（≤2 天→次日；>2 天→下一学习日；保留原时刻） | 🟡 | 缺压缩（缩短时长）、拆分（一task→多task）、重排（人日再平衡）、低优先级延后 | `PlanningService` 加 `reschedule_plan(day)` 纯函数（输入当日 open tasks + quota，输出新日序） | L |
| 6.6 三条严禁（1121） | 严禁全塞次日；严禁默默删除；严禁擅自改长期目标 | 顺延分两支（`next_day` / `next_study_day`）；全仓无删除任务路径（只有 `status='cancelled'`）；无改目标路径 | ✅ | 实现与禁令一致 | — | — |
| 6.6 防疲劳与负荷保护（1123–1126） | 连续答错/耗时异常/主动反馈不佳 → **降当日难度、拆小任务或建议休息**，而非加量 | `tutor/progress.py:144-242`（会话内三条"无进展"判据）——**只判不动作**；无每日负荷评估、无降难度动作、无休息建议 | ❌ | 保护动作全缺；`progress.py` 的判据也没接到任务层 | `planning` 加 `load_guard`：读当日 `used_minutes`/错答率/duration 异常 → 输出 `reduce_difficulty`/`split_task`/`rest_suggest` 事件 | L |
| 6.6 督促职责（1128–1131） | 监测进度偏差、停滞原因、目标风险；提醒频率与强度可配置 | 无督促服务、无配置项、无通知通道 | ❌ | 完全缺失 | `planning/accountability`：偏差计算 + `notify_policy(freq, intensity)` 配置 + 事件出口 | L |

---

## 3. 冷启动四层：单列现状与最小落地方案

### 3.1 当前只有这些钩子（全部是"接口有、内容空"）

| 钩子 | 位置 | 实际状态 |
|---|---|---|
| `prior_provider: Callable[[UUID, UUID], Prior \| None]` | `attempts/service.py:167-179,383-391` | **构造参数存在，但 `attempts/module.py:147` 不传** → 生产恒 `None` → 恒 `UNIFORM_PRIOR` |
| `Prior(alpha, beta, source, confidence, version)` | `attempts/estimator.py:84-95` | 数据类完整，`prior_confidence` 注明"仅展示/排序，不进公式"（与 726 行一致） |
| `prior_from_estimate(mean, n0, ...)` | `estimator.py:98-124` | 公式正确（含 `n0` 封顶 10），但**没有任何调用方**（除测试） |
| `prior_source / prior_confidence / prior_version` 列 | `attempts/models.py:223-227` + CHECK | 列与约束齐全；值恒 `uniform`/`NULL`/`NULL` |
| `provisional: bool` | `models.py:207-209`、`service.py:445-447`、`estimator.py:425-427` | 语义=`n_ind < 2`（证据不足），**不是**"诊断结论待确认"；不进 `unstable` 同一 DTO |
| `unstable: bool` | `models.py:204-206`、`service.py:448-452` | 语义=`最近两次独立结果不同`；未进 `KnowledgeStateView`（`attempts/contracts.py:22-38`） |
| `step_after_event(current_step, event)` | `planning/intervals.py:122-148` | 6.2.1 更新表已实现，但无"作答→事件名"的映射器（诊断期/早期期都用不上） |
| `create_retest_task(reason='E3')` | `planning/tasks.py:387-432` | 24h + 幂等 ✓，**但任务不带 `question_id`**（不选题） |
| `prereq_gap()` | `planning/scheduler.py:137-178` | 第 2 层"先查先修"的唯一可用零件（目前只在选题侧被调） |

### 3.2 四层分别到了哪一步

| 层 | 项目书要求 | 当前完成度 | 判定 |
|---|---|---|---|
| **第 0 层** 注册期先验 | 三级降级链 + 兜底；`prior_source` 6 值；`prior_confidence` 5 档；`n0` 三套算法且封顶 10；LLM 只出图不出概率 | **约 15%**：只做了"先验参数化 + 封顶 + 原字段落库"，**降级链 0 行代码**，接口未注入 | ❌ 未生效（生产恒 `Beta(1,1)`） |
| **第 1 层** 节点化诊断 | 诊断节点、≤20 题/≤3 session、`q_j` 选题、停诊规则、`unstable`、`provisional`、三档输出、变式复测 4 硬 1 软 + 兜底降档 | **约 10%**：`provisional`（语义不同）与 `unstable`（定义简化）两个布尔位；`create_retest_task` 的 24h 定时 | ❌ 整层缺失 |
| **第 2 层** 早期运行期 | Beta 后验主力；答错先查先修（KT² 思路），不自动推断下游遗忘 | **约 70%**：后验主力 ✓；`prereq_gap` ✓（且有反向约束单测）；缺"答错→查先修→提示/改推"的运行时动作 | 🟡 基本可用，缺动作 |
| **第 3 层** 成熟期切换 | `n_ind≥200 且 coverage≥0.6`；影子 2 周；三档指标全胜；ECE 相对降 ≥15%（bootstrap 下界） | **约 15%**：`evaluation` 有指标与 bootstrap，但无 `coverage` 定义、无开关、无影子 | 🟦 V2 |

### 3.3 缺什么：表 / 接口 / 算法

**缺表（5 张）**

| 表 | 用途 | 关键列 |
|---|---|---|
| `user_prior_signals` | 第 0 层输入（自评、导入成绩、错题本统计） | `user_id, knowledge_point_id(nullable=学科级), source(self_report/imported), raw_accuracy, item_count, exam_ref, created_at` |
| `diagnosis_sessions` | 诊断会话生命周期与预算 | `id, user_id, space_id, stage_tag, subject, status(active/finished/abandoned), planned_nodes, question_budget(≤20), questions_used, node_ids JSONB, started_at, ended_at, provisional` |
| `diagnosis_nodes` | 诊断节点（章节/考点簇）与其成员考点 | `id, stage_tag, subject, name, graph_version, member_kp_ids JSONB, exam_weight, topo_rank` |
| `diagnosis_verdicts` | 每节点三档结论 + 副标记（不改 4.3.3 主表） | `session_id, node_id, verdict(sure_likely/sure_unlikely/unsure), unstable, provisional, evidence_ids JSONB, decided_at` |
| `question_variants`（或给 `questions` 加列） | 变式分组与难度配对 | `question_id, variant_group, difficulty, question_type`（须与 `questions` 同生命周期写） |

**缺接口（4 个）**

1. `POST /api/v1/diagnosis/sessions` — 建会话（返回本次 ≤20 题的计划与节点清单）
2. `GET  /api/v1/diagnosis/sessions/{id}` — 会话进度 + 每节点三档结论（**不含百分比**）
3. `POST /api/v1/diagnosis/sessions/{id}/next` — 取下一题（走 `q_j` 公式 + 5.1 冷却/先修硬约束）
4. `POST /api/v1/diagnosis/sessions/{id}/finish` — 收尾：写 `provisional` 结论、排 24h 变式复测

另需 1 个内部契约定点：`PriorProvider`（`attempts` 侧暴露 `resolve_prior(user, kp) -> Prior`，由 `attempts/module.py` 注入）。

**缺算法（6 个纯函数，都可单测）**

| 函数 | 公式/规则 | 章节 |
|---|---|---|
| `resolve_prior(user, kp, signals) -> Prior` | 5 级降级 + `m`/`n0` 三套 + `[0.1,0.9]` 收缩 | 692–712 |
| `diagnosis_budget(nodes) -> int` | 每节点 2–3 题，总量 `min(20, 3×nodes)` | 738 |
| `pick_question(candidates, p_k, gamma) -> qid` | `q_j=clamp(p_k−γ(d_j−0.5),0.05,0.95)`；取 `|q−0.5|` 最小；tie-break 拓扑>考试权重>题型未出现>种子随机 | 745–754 |
| `stop_rule(samples_k) -> (stop, verdict, unstable)` | `S(k)` 子序列（≤7 天、E3 断开）+ 末尾 2 项三分类 | 759–777 |
| `find_variant(original, candidates, c_r) -> qid \| None` | 4 硬 + 1 软；`None` → 兜底原题 24h + `degraded` | 783–794 |
| `three_tier(verdicts) -> likely/unlikely/unsure` | 节点内已答考点汇总（惰性细化） | 741–743, 796 |

### 3.4 最小可落地方案：**新建 `diagnosis` 模块**（不是塞进 planning/attempts）

**结论：新增 `app/modules/diagnosis/`，且刻意不复用 AQSE 的排序**。理由：

1. **契约不同**：诊断要的是"信息量最大/最接近 0.5"，AQSE 第 2 层是"薄弱+难度拟合+成本"的多目标加权。共用会逼着 `ranking.py` 长出两套语义（正是 7.0 "单一实现"要防的反面：不是共用一个函数，而是共用一个不该共用的函数）。
2. **状态归属不同**：诊断结论（三档 + `unstable` + provisional 来源）是会话级临时物，**不能写进 `user_knowledge_states`**（4.3.3 的表没有会话维度，`provisional` 一个布尔承载不了"哪次会话、哪个节点"）。独立表才能满足"结论可追溯、复测后可改判"。
3. **依赖方向合法**：`diagnosis` 只依赖 `attempts`（`KnowledgeStateService` + `EvidenceEventStore`）、`knowledge`（`prerequisite_ids` / `node_ids_for_stage`）、`questions`（候选与 `variant_group`）三个**契约**，不改 DAG 主干；`attempts` 不认识 `diagnosis`（先验链通过 `prior_provider` 回调注入，依赖倒置）。
4. **可回退**：诊断层出问题时，删掉模块即回到"Beta + 固定间隔"，不影响 4.2/4.3 内核。

**最小实现（4 步，约 12–15 人日）**

| 步 | 内容 | 产出 | 人日 |
|---|---|---|---|
| ① 先验链（第 0 层，独立于 diagnosis） | `attempts/coldstart.py` + `user_prior_signals` 迁移 + `module.py` 注入 `prior_provider` | 生产 `prior_source` 从恒 `uniform` 变成有 4 档；自评/导入接口 | 3–4 |
| ② 诊断会话骨架 | `diagnosis` 模块 + 2 表（sessions / verdicts）+ 4 个接口 + `diagnosis_budget` | 能开会话、按预算出题、收尾出三档（**先不接变式**） | 4–5 |
| ③ 停诊 + unstable | `stop_rule()` 纯函数 + 单测（对 773–777 三情形逐一断言）+ DTO 透出 `unstable` | 会话可在 3 题内收敛；`unstable` 独立返回 | 2 |
| ④ 变式复测 | `questions.variant_group` 迁移 + `find_variant()` + 兜底 `retest_degraded` 列 + `degraded` 权重触发 | E3/停诊后的复测任务**带题**，降档可审计 | 3–4 |

**不建议现在做的**（会拖住 MVP）：
- 诊断节点的"考试权重"需要考试实体（6.2.1 缺口），最小方案先用 `topo_rank` 单因素，`exam_weight` 留列默认 1.0；
- 变式题库稀疏时**不要**造假数据补 `variant_group`，直接走兜底原题 + `degraded`（这正是 789–790 的设计意图）。

**验收（与 16.2 对齐，可离线跑）**

1. 停诊所需题数中位数 ≤3（构造 3 种合成会话回放）；
2. 单 session 题数 `≤20`、会话数 `≤3`（超限必须 409/降级，不能静默）；
3. 变式复测"带题率" = 100%（每个复测任务都有 `question_id`，或显式 `retest_degraded=true`）；
4. 先验降级链 5 档各有单测（含"导入成绩优先于自评"、"样本 <30 不启用 peer_aggregate"、"LLM 不得回概率"的负例）。

---

## 4. 交叉验证：不信文档，直接跑

> 方法：用仓库自带 `.venv` 跑两个一次性脚本（已删除），只 import 纯函数与 ORM 元数据，不连数据库、不发网络请求。

### 4.1 `n0` 是否真的封顶 10 ✅

```
PRIOR_N0_CAP = 10.0
prior_from_estimate(0.9, n0=100) -> alpha=9.0, beta=1.0
```
`min(n0, 10)` 生效，且 `beta = (1−0.9)×10 = 1.0`（浮点余差 1e-16）。**与 567–569 行一致**。

### 4.2 失败缓冲是否真的生效 ✅

| `last` | `prev` | `p` | 输出 |
|---|---|---|---|
| None | None | 0.85 | `transfer` |
| False | None | 0.85 | `proficient`（降一级，下限 preliminary 未触发） |
| False | False | 0.85 | `preliminary`（连续两次 → 至多初步理解） |
| False | False | 0.30 | `unmastered`（`p<0.40` 落未掌握） |

与 611–613 逐条一致。注意实现比文档**更保守**一档：文档说"若此时 p<0.40，则按上表自然落入未掌握"，实现是"连续两次失败 + p<0.40 → 强制 unmastered"（`estimator.py:529-533`，注释已声明这是刻意堵"有 E2/E3 记录就永远停在初步理解"的洞）。**属合理加强，但确实偏离字面**，建议在 CONTRACTS 里登记为"实现加强项"。

### 4.3 容量账本：两次相同请求返回的是"空批"，不是"同一批" ⚠️

```
第一次 alloc counts = {overdue:32, due_recent:8, e3_retest:0, exam_prep:0, new:15, ability:10}, total=65
第二次 alloc counts = {overdue:0, due_recent:0, ..., 全 0}, total=0
=> 重复请求是否返回同一批：False
```
- **好的一面**：不会重复消耗配额（`sum ≤ quota` 始终成立，实测 65 = 15+40+10）。
- **偏差**：1024/1056–1058 行要求"重复请求幂等返回同一批任务"。当前实现是"单调消耗"，网络重试/前端双发会让用户**看到 0 条任务**（任务已被第一次"吃掉"但可能未被展示）。
- 另测：`quota=65` 时 `overdue` 实得 32（=50%×65 ✓）；`exam_prep` 在 100 条候选下只拿到 **10**（受 `daily_other_max` 挤压），说明 1033 行"按分钟折算为题数 + 40% 比例"在当前实现里**拿不到比例额度**（`exam_prep` 与 `ability` 共享 `other` 组上限）。

### 4.4 六档权重与 E3 硬拦截 ✅

```
E1 1.00 / E5 0.95 / E4 0.90 / E6 0.60(无 objective 标记时) / E2 0.40 / E3 0.20
E4 degraded -> 0.80
L3+E1 被拦截 -> hint_level_requires_e3
viewed_solution+E1 被拦截 -> viewed_solution_requires_e3
仅 E3 后: n_ind=0, has_e2_or_e3=True, map -> preliminary
```
注意：**E6 默认走 0.60**（因为 `step_records` 无 `objective/auto_graded=True` 标记），这与"V1 无沙箱"的现实一致，但意味着**E6 目前几乎不可能拿到 0.85**——`frontend` 侧也只展示 0.60（`VERIFICATION.md:47` 提到过）。

### 4.5 事件接线确实通了（`deadcode.md` 的结论已过期）✅

```
uv run pytest tests/modules/test_event_wiring.py -q  ->  9 passed in 9.51s
```
包含：`review.scheduled` 有 1 个订阅者、E3 恰好建 1 条复测、排程回写状态、订阅者异常不影响作答。**`docs/audits/deadcode.md:25,273,496-497` 的"生产代码订阅者 0 个 / `review.scheduled` 0 订阅"结论在 2026-12-05 已不成立**（见 §5）。

### 4.6 衰减与区间宽度 ✅

| Δ | `A_now` | `p` | 区间 | `unc` |
|---:|---:|---:|---|---:|
| 0d | 3.000 | 0.667 | [0.343, 0.924] | 0.290 |
| 45d | 1.500 | 0.625 | [0.236, 0.938] | 0.351 |
| 90d | 0.750 | 0.583 | [0.153, 0.945] | 0.396 |
| 365d | 0.011 | 0.502 | [0.051, 0.950] | 0.449 |

`Δ=H` 恰好折半 ✓；久未验证时向 0.5 回归、区间单调变宽 ✓（590 行预期行为成立）。`Δ=365d` 时 `p=0.502` 而非精确 0.5，是 `Beta(1.011, 1.0)` 的正常偏斜。

---

## 5. 与既有记录的出入（线索核对结论）

| 既有记录 | 原文结论 | 实测/复核 | 判定 |
|---|---|---|---|
| `docs/audits/deadcode.md:25,273` | "生产代码订阅者 **0 个**（`app/**` 内 `subscribe(` 出现 0 次）" | `attempts/module.py:173`、`planning/module.py:173` **各 1 个订阅**；`test_event_wiring.py` 9 passed | **过期**（该审计写于订阅装配落地之前） |
| `docs/audits/deadcode.md:496-497` | "`sched_step/next_review_at/schedule_reason` 仅建行时赋值，全仓无第二次写入" | `attempts/service.py:253-286`（`apply_schedule`）会写这三个字段；`module.py:66-131` 有订阅者 | **过期**（但"无自动触发"这点仍成立，见 Top10-#4） |
| `docs/VERIFICATION.md:74` | "`attempts` 的**停诊/冷启动规则有单测**（`test_attempts.py`）" | `grep 停诊\|diagnos\|诊断` 在 `backend/tests` **命中 0**；`test_attempts.py` 只有 `provisional`/`unstable` 标志、先验封顶、权重、幂等等用例 | **夸大**：有"provisional/unstable 两个布尔位"的单测，**没有"停诊规则"的单测**（因为规则本身不存在） |
| `docs/VERIFICATION.md:79` | "五级状态单调性有专门单测" | `test_attempts.py` 确有 `test_mastery_mapping_is_monotone_in_probability` | **属实** |
| `docs/audits/deadcode.md:234-235` | `scheduler.prereq_gap_threshold` / `max_interval_days` 是死配置键 | 复核成立：全仓只命中 `defaults.json:7-8` 与 `tests/kernel/test_config.py:220-222`（后者只测合并机制） | **属实，仍未修**（顺带：`prereq_floor` 才是真实键，两套命名并存易误配） |
| `planning/README.md:94-95` | "`exam_date` 倒计时未进入 `fixed_interval_due`" | 复核成立，且范围更大：**全仓无 `exam` 实体**，`exam_prep` 类目也因此无门槛 | **属实，且低估了影响面** |
| `VERIFICATION.md:308` | "`unstable` 未进 DTO" | 复核成立（`attempts/contracts.py:22-38` 无该字段） | **属实** |

---

## 6. 建议落点与实施顺序

### P0（阻塞 MVP 闭环，约 45–60 人日）

| 序 | 事项 | 落点 | 依赖 |
|---:|---|---|---|
| 1 | 先验降级链 + `prior_provider` 注入 | `attempts/coldstart.py`、`attempts/module.py`、`user_prior_signals` | 无 |
| 2 | 自动排程：`attempt.recorded` → `step_after_event` → `review.schedule()` | `planning/module.py`、`planning/scheduler.py` | 需要读回 `states.sched_step` |
| 3 | 诊断会话最小闭环（会话/预算/停诊/三档） | 新模块 `diagnosis/` | #1、`knowledge.prerequisite_ids` |
| 4 | 变式复测带题 + `retest_degraded` | `questions.variant_group`、`diagnosis/retest.py`、`attempts` 加列 | #3 |
| 5 | 错题销号联动 | `questions` 订阅 `knowledge.state_changed` | 需要新事件 |
| 6 | 4.6 展示分级（后端 `display` 段 + 文案） | `attempts/contracts.py`、`schemas.py` | 无（前端另计） |
| 7 | 容量 `quota` 时间公式（先接 `daily_minutes` 固定值，EMA 留第二步） | `planning/capacity.py` | 需要 `attempts` duration 聚合 |

### P1（V1 增强，不阻塞 MVP，约 50–60 人日）

AQSE 8 维排序补齐 + 5.2 任务类型 profile + 5.1 冷却记账；`exam_date` 表与 6.2.1 裁剪；6.2.3 幂等批回放 + `caps` 重排（exam 独立池）；6.6 负荷保护 + 督促；6.3 空间用途轴。

### P2（V1 收尾 / V2 前必须，约 30–40 人日）

6.4 待确认队列联动 + 可行性分析；6.5 结案快照与重开；5.3 难度四维 + 难度偏好；`structural_log` 可观测性；`avg_minutes_by_type` EMA 写入。

### 不建议现在做

成熟期切换（4.4 第 3 层）、题目参数标定（4.5）、V2 权重校准、Bandit（5.4 V3）——四者都需要 ≥500 条真实独立作答或影子运行，做了也无法验收（`VERIFICATION.md:82,86` 的结论同样适用于它们）。

---

## 7. 待确认项（不敢下结论的）

| # | 事项 | 为什么不确定 | 建议问谁/怎么定 |
|---|---|---|---|
| 1 | `capacity.daily_minutes` 是否由 `spaces.settings` 承载，还是新建 `user_capacity_settings`（因为"临时下调可用时长"是**用户级**操作，而 `capacity` 配置段是 space 级） | 6.2.3 写 `space.capacity.daily_minutes`，但账本表 `capacity_ledger` 是**账号级**（`(user_id, day)` 唯一，无 `space_id`）——两个层级冲突，字面照抄会得到"space 配置、账号消费"的错位 | 需架构决策（建议：`daily_minutes` 走 space 配置默认值 + 账号级 override 表） |
| 2 | `exam_prep` 的 40% 比例与 `daily_other_max=10` 谁优先 | 实测 40%×65=26 拿不到，只拿到 10；文档说"cap 不可叠加"，但没说"组上限"概念（`CATEGORY_GROUPS` 是实现自造的） | 需产品确认"考题 / 能力训练 是否共享一个 other 池" |
| 3 | `unstable` 是否必须同时满足"7 天内、且无 E3 断开" | 4.4（761–766）的 `S(k)` 定义是给**诊断期**的；日常练习期是否复用同一窗口未写明。当前实现是无窗口的"最近两次不同" | 需在 CONTRACTS §11 明确二期口径 |
| 4 | `provisional` 是否要区分"证据不足"与"诊断待复测" | 表里只有一个布尔，语义被两种场景共用（`n_ind<2` vs 停诊结论）；文档 779–781 只定义后者 | 建议拆成枚举（`evidence_insufficient` / `diagnosis_pending` / `retest_pending`） |
| 5 | 6.3 的"默认学习空间（课程/目标/自由探索）"与 8.2 的 `spaces.kind(individual/class/mixed)` 是否同一张表的两列 | 现有实现只有 `kind`；6.3 的用途轴没有任何落点，也没说是否影响隔离语义 | 需与 space 隔离章节（8.2）一起定，避免空间模型二次分裂 |
| 6 | `variant_group` 的数据来源 | 项目书只说"不同情境/载体"，`cn-math-taxonomy` 与题库导入器都不产出该字段（`importers/mapping.py` 无对应键）；没有它就做不了 3 条硬规则 | 需定：人工标注 / 生成式变式 / 用"同知识点+不同题型"近似（近似会违反 ②硬规则） |

---

## 附：本文件覆盖对照（防漏）

| 必查条目 | 落在 |
|---|---|
| 4.2 六档权重 / 证据纳入边界 / 四口径不可互替 / E3 联动 | §2.1 前 5 行 + §4.4 |
| 4.3.1 Beta 先验·增量·衰减·区间 | §2.1 第二张表 7 行 + §4.1/§4.6 |
| 4.3.2 五级映射与失败缓冲 | §2.1 第三张表 6 行 + §4.2 |
| 4.3.3 状态表 | §2.1 第三张表末行（列齐全性逐列点名） |
| 4.4 第 0/1/2/3 层（含 `prior_source` 降级链、`n0` 封顶、≤20 题、停诊、provisional） | §2.1 第四张表 12 行 + §3 全节 |
| 4.5 群体校准 | §2.1 第五张表第 1 行 |
| 4.6 简单/详细模式 | §2.1 第五张表第 2–3 行 |
| 5.1 两阶段（硬约束清单 / 排序权重） | §2.2 第一张表 6 行 |
| 5.2 任务类型策略 | §2.2 第二张表 |
| 5.3 难度与干预 | §2.2 第三张表 4 行 |
| 5.4 演进 | §2.2 第四张表 3 行 |
| 6.1 状态机与销号硬规则 | §2.3 第一张表 4 行 |
| 6.2.1 固定间隔 / 升降 / 考试倒计时 / 逾期 | §2.3 第二张表 7 行 + §4.3 的 `eff(s)` 实测 |
| 6.2.2 `prereq_gap` | §2.3 第三张表 6 行 |
| 6.2.3 容量账本（保底 / 比例 / EMA / 事务化） | §2.3 第四张表 10 行 + §4.3 |
| 6.2.4 FSRS 禁用 | §2.3 第五张表 2 行 |
| 6.3–6.6 目标结构 / 权责 / 结案 / 顺延·负荷·督促 | §2.3 第六至第九张表（3+5+4+4 行） |
| 冷启动单列 | §3 |
| 交叉验证（抽查已实现项） | §4（6 组实测，含 `n0` 封顶与失败缓冲） |
| 不改代码 | 只读 + 两个临时脚本已删；仅运行既有测试 |