# 开源项目「代码可搬性」技术评估

> 审计日期 2026-12-06｜性质：**只读审计**（未改代码、未做 git 操作、未新增依赖）
>
> **要回答的问题**：这些开源项目里，有多少**代码**能真正复制进本仓库——不是「能不能用它的思路」，而是「能不能把它的某个文件 / 某个函数原样贴过来」。
>
> **分级**：
>
> | 级 | 判据 |
> |---|---|
> | **A 直接可搬** | 纯函数 / 纯数据表，**零框架依赖**，复制过来改个类型标注就能跑 |
> | **B 改后可搬** | 逻辑可提取，但要换 ORM / 换 LLM 客户端 / 去掉框架 |
> | **C 只能借思路** | 深度绑定其框架（LangGraph / Neo4j / Next.js Server Actions / 自有 store） |
> | **D 不该碰** | 引入会破坏模块边界，或命中已否决的技术栈（PG/Redis/Neo4j/torch/LangChain） |

---

## 0. 一页结论

### 0.1 分级总表

| # | 项目 | 栈 | 许可 | **主分级** | 内含 A 级片段 | 一句话 |
|---|---|---|---|---|---|---|
| 1 | HKUDS/DeepTutor | Python 3.11+ | Apache-2.0 | **B** | 1 个（`compute_mastery`） | 77 MB 的 agent 框架，能挖的只有 40 行掌握度公式 |
| 2 | demetrius-edelin/tutor | **TypeScript** Node 22 | MIT | **B** | 3 个 | 最贴「书→课」，但**没有一行 Python**；状态枚举与排序逻辑可移植 |
| 3 | Li-Evan/BloomTutor | Next.js 15 + FastAPI + **PG** | MIT | **B** | 1 个 | `course_planning.py` 是干净的 Pydantic v2；`courses.py` 311 KB 别碰 |
| 4 | SunnyBoy-y/LearnGraph | FastAPI + SQLAlchemy 2 | MIT | **B** | 1 个 | 掌握度加权公式可抄；整体是带 Docker 沙箱/Redis/PG/MinIO 的完整产品 |
| 5 | CAHLR/OATutor | React 16 + Firebase | 未能确认 | **A** | 3 个 | `BKT-brain.js` 14 行纯数学；前端 React 16 是 D |
| 6 | omnijk/dsh-learn-expert | **JavaScript** DSH 插件 | **无许可** | **A** | 3 个 | **三个纯函数文件全零依赖**，含我们缺的拓扑排序与环检测 |
| 7 | sirhanmacx/Claw-STU | Python FastAPI CLI | MIT（PyPI） | **B** | 3 个 | GitHub 已 404；EngagementSignals 可抄，onnxruntime 别装 |
| 8 | shreeya-g10/concept-dependency-learning-path | Python 3.10+ | **无许可** | **A** | 4 个 | **`graph.py` 293 行纯 Python，带 networkx 兜底** |
| 9 | princ3kr/Notebook-LM-Mini | LangGraph+Neo4j+torch | 未能确认 | **D** | 1 个（公式） | 同时命中 torch / LangChain / LangGraph / Neo4j 四个否决项 |

**计数**：**A = 3** · **B = 5** · **D = 1**。
注：C 级为 0 不代表没有 C 级代码——恰恰相反，9 个项目里 **90% 以上的文件是 C 或 D**。上表「主分级」是该项目**最值得抄的那一块**的等级。

### 0.2 一句话结论

**能整文件搬的只有 3 个纯函数文件（合计约 700 行 JS + 300 行 Python），其余加起来不到 2000 行可用代码。**

真正稀缺的不是「学习算法」——我们的 Beta 后验 + AQSE 8 维排序 + L0–L4 阶梯**已经比这 9 个项目里的任何一个都强**。

真正缺的是**一个我们完全没有的东西：概念图的拓扑排序 + 环检测 + 确定性 tie-break**。
`knowledge/service.py::prerequisite_ids` 做的是 BFS 闭包（向下游走），但**没有任何地方对整张图做拓扑排序、没有在导入时拦环、没有稳定的同层排序规则**。这三件事，`concept-dependency-learning-path` 和 `dsh-learn-expert` 各写了一份纯函数实现。

### 0.3 最值得直接搬的 3 段代码

| 排名 | 文件 | 函数 | 为什么 |
|---|---|---|---|
| 1 | `cdlp/learning_path/graph.py`（293 行） | `topological_sort` + `generic_path` + `DiGraph` 兜底 | **纯 Python + 纯 stdlib**，`try: import networkx / except: 用自带 DiGraph`，符合「不新增依赖」；`generic_path` 是「给定目标概念，返回从零开始的学习路径」的完整实现 |
| 2 | `src/core/concept-graph.js`（4.9 KB） | `detectCycle` + `topoSort` + `dependencyDepth` | Kahn 算法 + **按依赖深度、再按输入顺序的稳定排序**；`dependencyDepth` 带 memo |
| 3 | `src/tutor/queue.ts`（228 行） | `suggestedOrder(rows, prerequisites)` | 前置感知排序 + **四键优先级** `[module_position, LEVEL_RANK[level], queue_pos, id]` + **遇环降级**——这三条我们一条都没有 |

---

## 1. 本仓库的判定基线

先列清**我们已有什么**，否则每个项目都会「看起来都能抄」。

| 能力 | 位置 | 实现细节 |
|---|---|---|
| 前置闭包 BFS | `knowledge/service.py::prerequisite_ids`（L1054，循环 L1149–1186） | `visited`/`frontier` 双层推进，`DEFAULT_MAX_DEPTH=3` / `MAX_DEPTH_LIMIT=10`，走 `relation_type='prerequisite'` + `graph_version` 过滤，叠加 `space_graph_overrides` 的 `custom_prereqs` |
| 固定间隔调度 | `planning/intervals.py` | 表 `(1,3,7,14,30,60)`；`effective_interval_days` = `max(1, floor(days×scale+0.5))`；`step_after_event` 是 8 事件转移表（`pass +1`、`E5 +2`、`fail −2`） |
| 前置缺口 | `planning/scheduler.py::prereq_gap`（L364） | `gap = prereq_floor − mastery`，取最差前置；`n_ind < 2` 永不判塌陷；批量版 `prereq_gaps` |
| Beta 后验 | `diagnosis/stats.py::posterior_for`（L145）+ `attempts/estimator.py::apply_sample`（L279） | 共轭更新 + 时间衰减半衰期；`beta_cdf` 是 Lentz 连分式 |
| 掌握度五档 | `attempts/models.py::MASTERY_LEVELS`（L53） | `unmastered / preliminary / basic / proficient / transfer` |
| 选题 | `diagnosis/selection.py::predicted_probability` | `q_j = clamp(p_k − γ(d_j−0.5), 0.05, 0.95)`，选 `|q−0.5|` 最小，四层 tie-break |
| 排序 | `planning/ranking.py` | AQSE 8 维加权：`mastery_gap / difficulty_fit / novelty / cost / prereq_readiness / review_urgency / diversity / exam_proximity` |
| L0–L4 提示 | `tutor/prompts.py::LEVEL_GUIDANCE`（L29）+ `tutor/ladder.py` | 确定性阶梯：升级/降级条件、`LEVELS_REQUIRING_E3`、`max_hint_level` 配置 |
| 评分 rubric | `tutor/prompts.py::build_rubric_messages` | 二条件判定（`root_cause_match` × `path_coherent`）+ `confidence` |

**边界闸门关键规则**（`backend/scripts/check_boundaries.py`）：

| 规则 | 位置 | 效果 |
|---|---|---|
| 跨模块导入 | L425–438 | 只允许 `app.modules.<other>.contracts`，其余一律违规 |
| 供应商 SDK | L347–364 | `openai`/`anthropic`/`requests` 等**只能出现在 `app/adapters/`** |
| 网络客户端 | L82、`HTTP_CLIENT_ROOTS` | `requests/httpx/aiohttp` 同样只能进 adapters |
| LLM 端点字面量 | L63 | `v1/chat`、`chat/completions` 只能由 adapters 持有 |
| 允许的根 | L87 | `ADAPTER_ROOTS = ("app/adapters/", "app/offline/")` |

> 这四条决定了后面所有「搬进来放哪」的答案。

---

## 2. 逐项目关键发现

### 2.1 DeepTutor（B）

- 4927 文件 / 77 MB，26 个核心依赖里我们能接受的约 6 个；`mcp>=1.30` 装了没用
- **可搬**：`deeptutor/learning/mastery.py`（40 行，`compute_mastery`，零 import）= A
- **可搬**：`review_strategy.py` 的 4 套间隔模板是**纯数据**（按 `memory/concept/procedure/design` 四类知识分别给序列）= B
- **D 级**：`agent_loop.py`（85 KB）、`pipeline.py`（119 KB）、`knowledge/manager.py`（109 KB）
- ⚠️ `compute_mastery` 与我们的 Beta 后验是**两套数学**（加权频率派 vs 共轭贝叶斯），并列会让「掌握度」出现两个口径 → **只进 `evaluation/baselines.py` 当对照**

### 2.2 demetrius-edelin/tutor（B）

- **纯 TypeScript，没有一行 Python**。Node 22 + fastify + better-sqlite3（无 ORM，手写 SQL）
- **可搬**：`src/tutor/queue.ts::suggestedOrder`（L97–116）前置感知排序 = A（TS→Py 约 30 行）
- **可搬**：`src/db/schema.ts` 的 `concepts` 表设计（`status` 七态 + `review_step` + `queue_pos`，`concept_prereqs` 带 `CHECK (concept_id <> prereq_id)`）= B
- **可搬**：`src/tutor/grader.ts` 的 `GRADER_SYSTEM` prompt（0/1/2 三档）= A（文本）
- 关于「概念状态机 known/learning/mastered」：**是数据库 CHECK 约束，不是代码里的状态机类**，转移逻辑散在 `diagnosis.ts::setStatus`，**没有集中式转移表**（这点不如 dsh-learn-expert）

### 2.3 BloomTutor（B）

- Next.js 15 + FastAPI + **PostgreSQL**（`psycopg`），SQLAlchemy 2.x 但**同步 Session**
- **可搬**：`backend/app/course_planning.py`（114 行）**Pydantic v2 模型**，与我们的版本一致 = A
- **D 级**：`model_timeout()` 直接 `import httpx` + `from openai import ...` → 违反两条闸门
- **D 级**：`courses.py` 311 KB 单体巨石
- ⚠️ **「课程定位（course placement）算法」经查不存在**——对 `courses.py` 全文 grep `placement`/`def .*place`/`def assess` 无匹配。**不要按「有」来规划**

### 2.4 LearnGraph（B）

- FastAPI + SQLAlchemy 2 + Pydantic v2，**可选组里全是否决项**（minio/psycopg/pymysql/redis/pipecat/docker）
- **可搬**：`learning_state.py::rebuild_node` 的证据加权公式 = A
  - `weight = max(0.05, confidence) × (1+difficulty) × (1 − min(0.9, assistance_level))`
  - `score = Σ(score×weight) / Σweight`；`confidence = min(1, total_weight/5)`
- **唯一有价值的新东西**：`(1 − min(0.9, assistance_level))` 这个**提示折扣因子**——我们现在是「用了提示就强制 E3」的硬开关，它是软折扣
- ⚠️ 用加权平均替代 Beta 后验是**降级**（会丢时间衰减与独立样本计数）

### 2.5 OATutor（A）

- **纯 JavaScript（React 16 + CRA），无 Python 后端**；Firebase；8358 文件 / 156.8 MB（绝大部分是 node_modules）
- **可搬**：`src/models/BKT/BKT-brain.js`（**14 行**）纯数学 = A

```js
// 先算后验，再做转移
if (isCorrect) { numerator = p*(1-slip); masteryAndGuess = (1-p)*guess; }
else { numerator = p*slip; masteryAndGuess = (1-p)*(1-guess); }
pGivenObs = numerator / (numerator + masteryAndGuess);
p = pGivenObs + ((1 - pGivenObs) * probTransit);
```

- **可搬**：`helpPenaltyMode.js` 三档帮助惩罚 `Never / AnswerReveal / OnOpen` = A
- ⚠️ **不要用 BKT 替换我们的估计器**：BKT 是技能级、单参数四元组、**无不确定性**；我们的停诊规则 2「关键节点置信区间半宽 < 0.15」**依赖不确定性**，换 BKT 会让停诊失效。且 `requirements-eval.txt` 已锁 `pybkt`（同一作者），离线评估已覆盖

### 2.6 dsh-learn-expert（A，但许可排除）

- **JavaScript DSH 插件**，32 文件 / 0.3 MB，无外部 DB（存工作区文件系统），无 LLM SDK 依赖
- **可搬**：`src/core/sm2.js`（89 行）完整 SM-2 = A
- **可搬**：`src/core/concept-graph.js`（4.9 KB）`detectCycle`(Kahn) + `topoSort`(稳定) + `dependencyDepth`(memo) = **A，本次审计质量最高的片段**
- **可搬**：`src/core/state-machine.js`（1.9 KB）9 状态 + `TRANSITIONS` 表 + `transition()` = A
- ⚠️ **SM-2 与我们的调度是两套互斥设计**：我们是单 `sched_step` + 固定表；SM-2 是 `(easiness, interval, repetitions)` 三元组动态间隔。**引入 SM-2 = 推翻项目书 6.2.1 的固定间隔表**，且 FSRS 已被显式禁用，会成第三套口径 → **只作离线对照，不进生产调度**
- 🚫 **许可：无 LICENSE 文件 = 保留所有权利**。代码可读、思路可借，**不能复制文件**

### 2.7 Claw-STU（B）

- **GitHub 仓库已 404**（私有/改名/删除）；PyPI `clawstu` 4.13.2026.1 完整（197 个 `.py`）
- 依赖含 **`onnxruntime`（50–100 MB）+ `tokenizers`**，但**不是核心逻辑依赖**（本地嵌入用），不做嵌入可以不要
- **可搬**：`engagement/signals.py` 的 `EngagementSignals`（Pydantic `validate_assignment=True`）：`looks_frustrated()` = 连错 ≥2、`looks_cruising()` = A
- **可搬**：`memory/knowledge_graph.py` 的 `Triple`（frozen Pydantic：`subject/predicate/object/confidence/source_session`）+ `KGStoreProto` Protocol = A（数据模型 + 分层技巧）

### 2.8 concept-dependency-learning-path（A，但许可排除）

- Python 3.10+，**293 行 `graph.py` 纯 Python**，`try: import networkx / except: 用自带 DiGraph` 兜底
- **可搬**：`topological_sort` + `generic_path`（「给定目标概念返回从零开始的学习路径」的完整实现）+ `DiGraph` 兜底 + 环检测 = **A**
- 🚫 **许可：无 LICENSE 文件** → **只能借思路与算法，不能复制代码**

### 2.9 Notebook-LM-Mini（D）

- LangGraph + Groq + Neo4j + sentence-transformers
- **同时命中 torch / LangChain / LangGraph / Neo4j 四个否决项** → D
- 🚫 无 LICENSE

---

## 3. 算法级可直搬清单（最有价值的部分）

| 算法 | 来源 | 许可 | 能否复制文件 | 落点建议 |
|---|---|---|---|---|
| **拓扑排序 + 环检测 + 依赖深度** | concept-dep `graph.py` / dsh-learn-expert `concept-graph.js` | 无许可 | ❌ **自己按算法重写** | `knowledge/` 新增 `graph_algo.py`（纯函数，无依赖） |
| **前置感知稳定排序**（四键 + 遇环降级） | tutor `queue.ts::suggestedOrder` | MIT | ✅ 可复制 | `planning/ranking.py` 扩展 |
| **提示折扣因子** `(1 − min(0.9, assistance))` | LearnGraph `learning_state.py` | MIT | ✅ 可复制 | `attempts/estimator.py` |
| **BKT 更新公式**（14 行） | OATutor `BKT-brain.js` | 未能确认 | ⚠️ 只借公式 | `evaluation/baselines.py` |
| **SM-2 间隔**（89 行） | dsh-learn-expert `sm2.js` | 无许可 | ❌ 自己重写 | `backend/offline/` |
| **概念状态机**（9 态 + 转移表） | dsh-learn-expert `state-machine.js` | 无许可 | ❌ 自己定义 | `knowledge/` 或新模块 |
| **证据加权掌握度** | LearnGraph `rebuild_node` | MIT | ✅ 可复制 | ⚠️ 降级，不建议替换 Beta |
| **三档帮助惩罚策略** | OATutor `helpPenaltyMode.js` | 未能确认 | ⚠️ 借设计 | `tutor/ladder.py` |

**关键提醒**：MIT/Apache 的代码可以**直接复制文件**（保留声明）；**无许可的只能自己按算法重写**。好消息是——**拓扑排序、环检测、SM-2、BKT 这些都是教科书算法**，自己写比复制更安全，且不受许可约束。

---

## 4. 我们已有、别重复造

| 能力 | 已有实现 | 别被谁误导 |
|---|---|---|
| 前置闭包查询 | `knowledge/service.py::prerequisite_ids` | 缺的是**拓扑排序**，不是闭包 |
| 间隔调度 | `planning/intervals.py`（固定表 + 8 事件） | SM-2/FSRS 都是**替换**不是增强，已明确禁用 FSRS |
| 掌握度估计 | `attempts/estimator.py`（Beta + 时间衰减） | BKT / 加权平均都是**降级** |
| 选题 | `diagnosis/selection.py` + `planning/ranking.py`（AQSE 8 维） | 比这 9 个项目任何一个都强 |
| 分级提示 | `tutor/prompts.py` + `tutor/ladder.py` | OATutor 的 hint 库结构更细，但我们的阶梯有确定性升降级条件 |
| 评分 | `tutor/prompts.py::build_rubric_messages` | 二条件 + confidence，够用 |

---

## 5. 风险

1. **拓扑排序加进 `knowledge` 会不会破坏边界？** 不会——纯函数、无跨模块 import，放 `knowledge/` 内部即可。
2. **`suggestedOrder` 需要同时取 `status`（归 attempts）与 `prerequisites`（归 knowledge）** → 按边界规则只能放 `planning`，通过两个 `contracts.py` 取数。
3. **许可盲区**：现有 `license_check` 只扫依赖清单，**复制进来的代码不受检查**。若真要 vendoring，必须先建 `docs/licenses/vendored.json` + 文件头 SPDX 校验（见 `code-reuse-license.md` P0）。
4. **FSRS / SM-2 / BKT 三套间隔数学并存的风险**：项目书已明确固定间隔表，任何动态间隔方案只能进 `offline/`。
