# 「让 AI 带用户从零学一个新东西」——开源方案调研

> 调研时间 2026-12-06。两轮检索后汇总。
> **结论先行**：这类项目**有，而且不少**，共同范式是「先建概念地图 → 再校准你会什么 → 只教剩下的」。但**没有一个能直接替换本项目的骨架**——它们解决「内容生成 + 对话式授课」，我们缺的恰恰是「把一个陌生科目变成可调度、可诊断、可追溯的图谱」。
> 最省力的做法：**抄它们的数据模型，不抄代码**。

---

## 0. 一句话回答

有。最贴的三个：**[demetrius-edelin/tutor](https://github.com/demetrius-edelin/tutor)（MIT，书→课）**、**[DeepTutor](https://github.com/HKUDS/DeepTutor)（Apache-2.0，主题→课程，40k★）**、**[dsh-learn-expert](https://github.com/omnijk/dsh-learn-expert)（讲一段+问一题的授课节奏）**。它们共同的缺口恰好是我们的强项（权限、多空间、学段隔离、审计）；我们共同的缺口是它们的强项（**从材料生成概念图** 与 **授课而非答疑**）。

---

## 1. 本仓库现状：能「沿着图谱走」，不能「从零造图谱」

| 能力 | 现状 | 证据 |
|---|---|---|
| 知识点/前置边存储 | ✅ | `knowledge/models.py`：`knowledge_nodes` / `knowledge_edges`（`relation_type='prerequisite'`） |
| 前置闭包查询（BFS、防环、限深） | ✅ | `knowledge/service.py::prerequisite_ids`（1054 行起）、API `/nodes/{id}/prerequisites` |
| 图谱树 / 搜索 / 按学段过滤 | ✅ | `graph_tree`(1562)、`search_nodes`(1634)、`node_ids_for_stage`(1189) |
| 按前置缺口选题（AQSE） | ✅ | `planning/selector.py` 调 `SchedulerKernel.prereq_gap()` |
| 掌握度估计 / 诊断停诊 | ✅ | `diagnosis/service.py`（Beta 后验、`_compute_verdicts`） |
| 分级提示（L0–L4） | ✅ | `tutor/prompts.py::LEVEL_GUIDANCE` |
| **从「科目/主题」生成知识图谱** | ❌ | `knowledge/service.py` 中 `generate`/`synth` 命中 **0** |
| **文档解析后自动建图谱** | ❌ | `ingestion/**` 对 `write_graph`/`create_node` 命中 **0** |
| **图谱内容来自上游** | ❌ | 线上 `knowledge_nodes` 仅 10 行，来自 `knowledge/seed.py` 手写示例（`license_ref=internal-seed`） |
| **导师提示词按科目/学段变化** | ❌ | `tutor/prompts.py` 只按 L0–L4 组装，全文无 `subject`/`stage_tag` |
| **陌生科目的起点判定** | ⚠️ 半 | `diagnosis` 能估掌握度，但**前提是已有图谱和题**；新科目两者都没有 |
| **授课节奏（讲一段+问一题）** | ❌ | tutor 是「用户提问→按级别给提示」，本质是答疑 |

**一句话**：现在的系统是一台很好的「沿着轨道跑的车」，但没有「铺轨」能力。用户想学库里没有的科目，第一步就卡死——不是 bug，是能力缺口。

---

## 2. 候选项目（按「从零学」贴合度排序）

### 2.1 demetrius-edelin/tutor —— 最贴「把手里的书变成一门课」

- 仓库：<https://github.com/demetrius-edelin/tutor>｜**MIT**｜v0.1.1（2026-10）｜早期项目（约 16★，单人）
- 干什么：建学科（如 "SQL"）→ 喂材料 → **抽概念 → 建概念地图 → 测你已知 → 只教剩下的**，每节课带原文出处引用
- 三种材料统一抽象成 `book + chapter`：
  - **EPUB / 带标签 PDF**
  - **在线文档网址**（自动抓 `llms.txt` 找目录；没有就让小模型从首页链接推断）
  - **YouTube 视频/播放列表**（走字幕）
- 值得抄的交互：
  - 概念状态三档 `known / learning / mastered`，地图按模块分组
  - 诊断「每概念两个问题」起步；课后测按概念规模 1–5 题，**全对才标 mastered**
  - `study queue` 可改顺序、跳过、直接测
- **最大价值**：证明「材料 → 概念 → 地图」可以全自动且用户可干预。这正是我们 `ingestion` 缺的那条链。
- 局限：单机单用户、加书要敲 `npm run ingest`、无权限/多空间。

### 2.2 DeepTutor（HKUDS）—— 最贴「给个主题就带你学」

- 仓库：<https://github.com/HKUDS/DeepTutor>｜站点：<https://deeptutor.info/>｜论文 arXiv 2604.26962
- 许可：**Apache-2.0**（可商用，需保留 NOTICE）｜Python｜约 **40k★**、5k+ forks｜活跃（v1.6.x）
- 关键能力：**Course Study**（有课程上下文的连续学习）、**Mastery Path**（按掌握度推进）、**Book**（从知识库/聊天片段/一个主题生成「活书」章节）、多引擎 RAG（LlamaIndex / PageIndex / GraphRAG / LightRAG / WeKnora / Obsidian）
- 本地可跑：`pip install "deeptutor[full]"` 或 Docker，默认 `127.0.0.1:3782`
- **可借**：`主题 → 章节大纲 → 概念 → 前置关系` 这条生成链
- **不要借**：它自带整套前端工作区（Chat/Quiz/Research/Visualize/Task Board），与我们 13 个模块重复，整仓引入会打穿模块边界
- 接入建议：**只当离线生成器**，产物写成 `nodes`/`edges` JSON，走现有 `knowledge/importers` 入库

### 2.3 dsh-learn-expert —— 最贴「就长在我们这套栈上」

- 仓库：<https://github.com/omnijk/dsh-learn-expert>
- 形态：**跑在 DeepSeek Harness 里的 1v1 AI 私教插件**（与我们同一宿主）
- 流程：备课摸底（选项卡问背景/基础/目标）→ **章节路线图**（已会跳过，暴露盲区动态补节点）→ **逐节教学** → 节末总结卡并衔接下一节
- **核心节奏：每次回复 = 讲解一小段 + 一个问题**；答错不直给答案，换角度重讲
- 其他：易错点自动沉淀、SM-2 遗忘曲线召回、掌握进度折线图 + **路线图 DAG** + 学习热力图、多学习者切换与数据导出
- **最大价值**：它做的是**授课**，我们做的是**答疑**。从零学需要前者。

### 2.4 Li-Evan/Bloom（bloomtutor）—— 最贴「苏格拉底式一对一，中文优先」

- 仓库：<https://github.com/li-evan/bloomtutor>｜**MIT**｜约 290★｜中文优先
- 两个入口：Claude Code / DeepSeek Harness 的 skill，以及自托管 Web（Next.js 15 + FastAPI）
- 架构与我们惊人地像（`docs/ARCHITECTURE.md`）：
  - `app/courses.py` 课程引擎：创建、大纲、课节、划词问答、反馈、总结、统计
  - `app/knowledge*.py` + `coordinate.py`：**知识树 + 课程定位（course placement）**
  - `app/lesson_chat.py` / `teaching*.py` / `recommendations.py` / `notes.py`
  - 前端 `/learn`：courses、syllabus、lessons、**map**、next
- **最大价值**：**「课程定位」**——把新学生放到知识树的正确起点。我们 `diagnosis` 只能在有题时估掌握度，它是**先定位再开课**
- ⚠️ 注意：Web 端**无鉴权**（README 明说必须放 localhost/VPN/反代后）——这点不要学

### 2.5 SunnyBoy-y/LearnGraph —— 最贴「从一句目标长出知识图谱」

- 仓库：<https://github.com/SunnyBoy-y/LearnGraph>｜**MIT**｜Python｜约 340★｜**README 明示「早期，勿用于生产」**
- 干什么：说一句真实学习目标 → 生成**可审核、可修订、可生长**的知识路线图 → Agent 全程陪学
- 亮点：
  - **人在回路**：图谱、联网、付费操作一律要用户确认；每次对话/作答/解释/实践沉淀为**带来源的证据**
  - **节点交互式学习页**：给任一节点生成整页学习环境（教材、互动实验、闯关测评），进度可见、失败可重试、中断可续
  - **Docker 隔离沙箱**：默认断网 + 审批制出网
  - 多 Provider：OpenAI / Anthropic / Qwen / DeepSeek / Ollama
- **最大价值**：**「目标图谱 + 能力图谱」双图谱**。目标图谱=要学什么（可审核），能力图谱=由证据驱动的掌握状态。我们的 `knowledge_nodes` 只承担前者
- 风险：早期项目、2 个贡献者、无生产验证

### 2.6 OATutor（CAHLR, UC Berkeley）—— 最贴「自适应练习 + 提示脚手架」

- 仓库：<https://github.com/CAHLR/OATutor>｜内容库：`CAHLR/OATutor-Content`｜站点：<https://www.oatutor.io/>
- 许可：**MIT**（平台）＋ 内容 CC 许可（逐题核对）｜论文 CHI'23｜「首个完全开源的 ITS」
- 能力：**BKT 驱动自适应选题**、**多级 hint/scaffold 库**（不是直接给答案）、内置 A/B 实验、可纯静态部署、LTI 对接 Canvas
- **可借**：提示脚手架的**数据结构**比我们 L0–L4 更细；BKT 参数可作 `diagnosis` 的第二意见
- 注意：内容库偏代数/统计（OpenStax + 课堂大纲），中文 K12 需自建

### 2.7 Claw-STU（Stuart）—— 最贴「陌生主题的起点校准」

- 站点：<https://sirhanmacx.github.io/Claw-STU/>｜安装：`pip install clawstu && clawstu serve`
- 循环（正是我们缺的一段）：
  1. **Onboard**：只问年龄 + 主题，零登录
  2. **Calibrate**：3–5 道短诊断题，建立 **ZPD（最近发展区）** 基线
  3. **Teach**：约 10 分钟一个学习块，模态按该学生历史效果选
  4. **Check**：构造性回答（不是点选）
  5. **Adapt**：升/降难度层，回到 3
- **可借**：**「先校准再教」的顺序**。我们是「先有图谱和题才能诊断」，它是「先诊断再决定教什么」
- 局限：CLI、英文、单机

### 2.8 vesperchinn/learn-anything-skill —— 最贴「一个提示词就让 AI 开课」

- 仓库：<https://github.com/vesperchinn/learn-anything-skill>｜**MIT**｜约 26★｜Agent Skill Pack（多语言）
- 用法：告诉 Agent「学什么 + 背景 + 目标 + 每天多少时间」，它就建**领域地图**、课节、练习、测验、结课项目、来源记录，写 `START_HERE.md` / `TODAY.md`，直接开讲 Day 1
- **最大价值**：**产物是「文件」而不是「数据库记录」**。「durable learning repository」思路可当我们「导出/备份」的参考——学习资产应当可带走
- 同源变体 `d-wwei/learn-anything`（中文，含概念解剖、三步错题诊断、SM-2）。⚠️ 有些 fork **无 LICENSE**（=保留所有权利），只能读思路不能抄代码

### 2.9 concept-dependency-learning-path —— 最贴「从讲义自动建前置图」

- 仓库：<https://github.com/shreeya-g10/concept-dependency-learning-path>
- 能力：喂课程 PDF/幻灯片 → 抽概念 → 让**独立 AI 校验代理**逐条核对依赖 → 产出可解释图谱 → 按每个学生已知内容给不同路径
- **可借**：**「AI 提依赖 + 另一个 AI 校验」**。若让模型直接产边，幻觉边会污染 `prereq_gap` 判定，必须有校验环节
- 局限：研究原型

### 2.10 其他值得一提

| 项目 | 形态 | 亮点 | 许可 |
|---|---|---|---|
| [EvoWiki](https://github.com/jiaruihu984/EvoWiki) | Obsidian 插件 + 本地 PG | 目标→摸底→生成专属讲解→边学边问→复习；Windows 一键启动 | 需核对 |
| [Sarthak AI](https://pypi.org/project/sarthak/) | Python 包 | 「Spaces」掌握引擎：按背景建课程、**选能力边缘概念（ZPD）**、XP/streak/间隔复习 | 需核对 |
| [mcp-github-learning-assistant](https://pypi.org/project/mcp-github-learning-assistant/) | MCP server | 给一个 GitHub 仓库，评估难度/前置、生成学习路线图、找 good-first-issue | 需核对 |
| [Feynman AI Tutor](https://www.cake.me/portfolios/feynman-ai-tutor-web-python-streamlit) | Streamlit / JS | **费曼法闭环**：讲→你复述→找盲点→重讲，给 0–100 分 | 开源（需核对） |
| [YourWay](https://www.producthunt.com/products/yourway) | Web | AI 生成课程 + 知识图谱可视化 + 24/7 mentor + 共同学习模式 | 开源（需核对） |
| [Notebook-LM-Mini](https://github.com/princ3kr/Notebook-LM-Mini) | LangGraph+Neo4j | 教材→图谱→路径→教学→测验全链原型 | 需核对 |
| [SocraticLM](https://dl.acm.org/doi/abs/10.5555/3737916.3740637) / [KELE](https://aclanthology.org/2025.findings-emnlp.888/) | 论文 | **SocRule：5 阶段 34 策略**的苏格拉底教学框架 | 借框架不借权重 |
| [ai-engineering-from-scratch](https://github.com/rohitg00/ai-engineering-from-scratch) | 课程仓库 | 542 课/20 阶段，**MIT**；「把仓库丢给 AI Agent 自动开课」范式 | MIT |
| [AI-For-Beginners](https://github.com/microsoft/AI-For-Beginners) | 课程仓库 | 每课含目标/前置/测验/挑战，可作课程模板 schema | MIT |

---

## 3. 能力对照：我们要补的到底是什么

| 从零学需要的步骤 | 本项目 | tutor(t) | DeepTutor | OATutor | Claw-STU | Bloom | LearnGraph | dsh-learn-expert |
|---|---|---|---|---|---|---|---|---|
| 1. 用户给出主题/材料 | ⚠️ 只能导入现成图谱 | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ |
| 2. 生成章节/概念大纲 | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ |
| 3. 概念 → 前置关系图 | ❌ | ✅ | ✅ | ❌ | ⚠️ 隐式 | ✅ 知识树 | ✅ 双图谱 | ✅ DAG |
| 4. 起点校准 | ⚠️ 需已有题 | ✅ | ✅ | ✅ BKT | ✅ ZPD | ✅ 课程定位 | ✅ | ✅ 摸底 |
| 5. 按前置缺口排路径 | ✅ AQSE | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 6. 教学（分级提示） | ✅ L0–L4 | ✅ | ✅ | ✅ hint 库 | ✅ | ✅ 苏格拉底 | ✅ | ✅ **讲一段+问一题** |
| 7. 练习 + 掌握度更新 | ✅ | ✅ | ✅ | ✅ BKT | ✅ | ✅ | ✅ | ✅ SM-2 |
| 8. 可追溯/可审计 | ✅ 强项 | ✅ 原文引用 | ⚠️ | ✅ A/B | ❌ | ⚠️ | ✅ 证据链 | ✅ 热力图 |

**结论**：第 2、3 步是我们唯一的硬缺口；第 4 步需「无题也能校准」的变通；第 6 步我们做的是「答疑」不是「授课」；其余我们已有且更工程化（权限、审计、多空间、学段隔离）。

---

## 4. 建议的三档落地路径

### 档位 A：最小可用（≈5–8 人日）——「主题 → 大纲 → 人工确认 → 入库」

1. 新增 `knowledge/generators/outline.py`：输入「学段 + 科目 + 主题」，调现有网关产出 `{章节: [概念]}` JSON（**严格 schema 校验**，不合格直接拒）
2. **不自动产边**。概念入库为 `nodes`，前置边留空，由用户在管理页手工连（复用 `POST /knowledge/edges`）
3. 前端知识图谱页加「新建科目」向导：填主题 → 预览大纲 → 勾选入库

- 为什么：把最容易幻觉的一步（依赖关系）交给人确认，先跑通「内容能进来」，风险最低

### 档位 B：半自动建图（≈12–18 人日）——加双代理校验

1. 概念抽取后，让模型提出候选前置边
2. **第二个校验代理**逐条判定「是否真的必要」，只保留通过的边（借 concept-dependency 模式）
3. 落库前在管理页展示「新增/待确认/已拒绝」，owner 一键采纳
4. 入库后自动跑连通性检查（防环、防孤儿）

- 关键约束：**校验代理与生成代理必须不同 prompt、不同温度**，否则等于自己批自己

### 档位 C：无题校准（≈8–10 人日）——补 Claw-STU / Bloom 那一段

1. 新科目只有概念没有题时，`diagnosis` 无法启动（现状）
2. 加「概念自评 + 3–5 道生成式快问」冷启动通道：不追求精确掌握度，只求**给出起点层**
3. 产物写 `diagnosis` 的 `prior`，后续有真实作答再被 Beta 后验覆盖

- 做完，「从零学」闭环才成立：**没题也能起步**

---

## 5. 更省力的捷径：抄数据模型，不抄代码

看完两轮后，最划算的不是接任何一个仓库，而是：

> **抄 demetrius-edelin/tutor 的数据模型。**
> 它的「`subject → book → chapter → concept（带原文出处）→ 概念状态`」五层，比我们现在的「node + edge」多了**出处层**和**状态层**，而这正是「从零学」最需要的两样：
> - **出处**：用户随时能跳回原文，解决「AI 说的对不对」的信任问题（我们的 `source_ref` 只是字符串）
> - **状态**：`known/learning/mastered` 让「我学到哪了」成为一等公民，而不是从 attempts 反推

具体到我们的模块（都不破坏边界）：

| # | 改动 | 落点 | 估计 |
|---|---|---|---:|
| 1 | `concept_source`：node 关联 `source_document_id + 页码/章节/时间戳` | `knowledge`（ingestion 已有文档表，只差这条链） | 3 人日 |
| 2 | `concept_state`：`unknown/learning/mastered`，由 attempts 与自评共同驱动（**派生视图，不新增真相源**） | `knowledge` | 3 人日 |
| 3 | **授课模式**：与现有「答疑模式」并列，`讲一段 + 问一题` 循环，复用 L0–L4 作为「讲多细」旋钮 | `tutor` | 4 人日 |
| 4 | **解析成功后可入队建图** | `ingestion` → `knowledge` | 3 人日 |

合计 **10–14 人日**，比接 DeepTutor 整仓（跨栈、跨前端、跨鉴权）便宜一个数量级，且不引入任何新依赖。

---

## 6. 许可与合规

| 项目 | 许可 | 商用闭源服务 | 义务 |
|---|---|---|---|
| DeepTutor | Apache-2.0 | ✅ | 保留 LICENSE/NOTICE，修改文件需声明 |
| demetrius-edelin/tutor | MIT | ✅ | 保留版权声明 |
| Bloom | MIT | ✅ | 保留版权声明 |
| LearnGraph | MIT | ✅ | 保留版权声明（但早期项目，慎用） |
| OATutor（平台） | MIT | ✅ | 保留版权声明 |
| OATutor（内容库） | CC 系 | 需逐题核对 | 署名、可能禁商用，**不可整库搬** |
| dsh-learn-expert / Claw-STU / EvoWiki | 需逐个核对 | ⚠️ | 先看 LICENSE 文件 |
| SocraticLM 权重 | 多为研究许可 | ⚠️ | 建议只借 SocRule 框架 |
| ai-engineering-from-scratch / AI-For-Beginners | MIT | ✅ | 保留声明 |

**红线**：任何情况下不要把上述仓库的**内容库**（题目、讲义）直接并入我们的题库对外提供服务——内容许可与代码许可不是一回事。

---

## 7. 与「开源能力使用度审计」的呼应

`docs/audits/oss-utilization.md` 已指出：本项目宣称集成的 PyEdmine / taxonomy / pgvector 多为**半血或空转**。在补「从零学」之前，建议先把已有的做真：

1. **taxonomy 图谱数据**：线上 10 条是手写 seed，`source_ref` 却写成上游版本号。要么真导入上游，要么把 `source_ref` 改成 `internal-seed`（诚实标注）
2. **ingestion → knowledge 的建图通路**：解析完文档却没有写入图谱的代码，这是「从零学」的地基，比接任何外部项目都优先
3. **tutor 提示词与科目解耦**：现在提示词完全不知道用户在学什么科目，接再多生成能力也教不对
