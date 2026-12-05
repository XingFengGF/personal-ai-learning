# 产品/前端差距分析：第二部分（2.1 六大系统、2.2 长期能力）、第三部分（3.1–3.5）、第九部分（9.1）、第十部分、第十一部分

> 分析对象：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`
> 版本：v2.4（3767 行）
> 代码基线：当前工作区（`backend/`、`frontend/`），**未做任何代码修改**
> 分析日期：2026-12-05
> 方法：逐条读项目书原文行段 → 自己核对后端路由与服务实现 → 自己核对前端模块/页面/请求调用点 → 与 `docs/VERIFICATION.md`、`docs/DOMAIN_MAP.md` 交叉校验（只当线索，结论以代码为准）

> **摘要（30 秒版）**
> - 共核对 **127** 个可验收功能点：V1 条目 **103**（✅ 17 / 🟡 39 / ❌ 47），V2 计划内 **18**，明确不做 **6**。
> - **V1 缺口 86 条**（🟡+❌）；逐条工作量中位数相加 **≈ 242 人日**，去重后 **≈ 165 人日**。
> - 一句话：**后端骨架基本齐全，前端只有 5 个模块 / 8 个路由**，六大系统里 4 个（导师、测评、目标规划、知识库）浏览器内零入口。
> - Top 10 缺口见 [1.4](#14-top-10-缺口先修这十个)；优先级与顺序见第 4 章。

---

## 0. 口径与证据

### 0.1 状态标记

| 标记 | 含义 |
|---|---|
| ✅ | 该功能点按验收标准**已可用**：后端实现 + 数据链路完整，且（若需界面）前端有真实入口 |
| 🟡 | **部分实现**：后端已有能力但前端无入口；或只覆盖需求的一部分（例如只有字段没有产线、只有队列没有生产者） |
| ❌ | **缺失**：代码里没有该能力的实现，或只有表/占位符 |
| 🅿️ | **V2 计划内**（项目书明示 V2 / 或 1.2 归入"仅骨架 + PoC / V2"） |
| ⛔ | **明确不做**（项目书明示禁止、不属首期业务范围、或部署前提排除） |

### 0.2 汇总口径

- **V1 应做** = ✅ 条目数；**V1 部分** = 🟡；**V1 缺失** = ❌。三者之和 = V1 条目总数。
- **V1 缺口条目数 = 🟡 + ❌**（✅ 不算缺口）。
- 工作量刻度：**S ≤ 0.5 天 / M 1–2 天 / L 3–5 天 / XL > 5 天**。工作量指"补齐到可验收 + 自测"的净人日，不含联调环境搭建。

### 0.3 路径缩写

- `BE` = `backend/app/modules/<模块>/`（如 `BE tutor/api.py:320` = `backend/app/modules/tutor/api.py:320`）
- `FE` = `frontend/src/`（如 `FE modules/dashboard/DashboardPage.tsx:34`）
- `RD` = 项目书行号（如 `RD 219-227` = 第 219–227 行）

### 0.4 前置事实（影响多条判定，先声明）

1. **前端只有 5 个业务模块 + 1 个模板**：`auth` / `dashboard` / `questions` / `practice` / `settings`（`FE kernel/modules/registry.ts:246-249` 用 `import.meta.glob` 自动发现；`FE App.tsx:57-85` 由 registry 生成路由树）。**导师、目标规划、知识库、测评、报告、审核、空间管理全部没有页面**。
2. **后端模块比前端页面多得多**：`identity` / `attempts` / `questions` / `knowledge` / `planning` / `tutor` / `ingestion` / `platform` / `evaluation` 九个业务模块共 **104 条 OpenAPI 路径**（`docs/audits/frontend.md:131`）。前端只调用了其中 **15 个端点**（`docs/audits/frontend.md:153-176`，本轮复核一致）。
3. 所以本报告里绝大多数 🟡 的形态都是同一句话：**"后端有、前端没有入口"**。这类缺口的工作量主要在设计+前端，不在后端。
4. 已核实**不存在**的抽象：`assessment`/`exam` 测评模块、`user_memory_facts` 表、`projects`/`project_milestones` 表、`tutor.experiment.assignment` 块分配、IndexedDB 弱网作答队列、相机拍题入口（`docs/VERIFICATION.md:265-267` + 本轮 grep 复核）。
5. `stage_profiles` 已按学段写入默认 `settings`（`BE identity/service.py:751-790`）：`middle` 的 `tutor.max_hint_level=2`、`high` 3、`college` 4 + `solution_view=on_request`、`vocational` 2、`adult` 4。→ 项目书"L4 仅大学/职业开放"在**默认配置层**基本成立，但 `vocational` 被配成 2（与"职业开放 L4"不一致，**待确认**是否产品有意）。

---

## 1. 汇总统计

### 1.1 按章节计数

| 章节 | 需求条目 | ✅ V1 应做（已达标） | 🟡 V1 部分 | ❌ V1 缺失 | 🅿️ V2 计划内 | ⛔ 明确不做 |
|---|---:|---:|---:|---:|---:|---:|
| 2.1-A 智能学习工作台（RD 219-227） | 7 | 2 | 0 | 5 | 0 | 0 |
| 2.1-B AI 学习导师（RD 229-324） | 14 | 5 | 6 | 3 | 0 | 0 |
| 2.1-C 题库与错题（RD 326-338） | 16 | 2 | 5 | 9 | 0 | 0 |
| 2.1-D 测评与能力画像（RD 340-345） | 8 | 1 | 2 | 4 | 1 | 0 |
| 2.1-E 目标与规划（RD 347-352） | 8 | 0 | 7 | 1 | 0 | 0 |
| 2.1-F 个人知识库（RD 354-357） | 7 | 0 | 3 | 4 | 0 | 0 |
| 2.2 长期能力（RD 359-362） | 9 | 0 | 0 | 0 | 9 | 0 |
| 3.1 统一题库（RD 368-377） | 4 | 1 | 3 | 0 | 0 | 0 |
| 3.2 题目质量等级（RD 379-401） | 4 | 3 | 1 | 0 | 0 | 0 |
| 3.3 UQFP（RD 403-421） | 6 | 1 | 5 | 0 | 0 | 0 |
| 3.4 知识图谱/能力图谱（RD 423-456） | 6 | 2 | 3 | 1 | 0 | 0 |
| 3.5 三种训练模式（RD 458-466） | 3 | 0 | 1 | 2 | 0 | 0 |
| 9.1 成长分析（RD 2617-2643） | 12 | 0 | 0 | 11 | 1 | 0 |
| 第十部分 考试测评（RD 2658-2679） | 10 | 0 | 3 | 7 | 0 | 0 |
| 第十一部分 大学项目（RD 2683-2694） | 7 | 0 | 0 | 0 | 7 | 0 |
| 明确不做清单（1.2 / 9.2 / 12.1 / 15 章） | 6 | 0 | 0 | 0 | 0 | 6 |
| **合计** | **127** | **17** | **39** | **47** | **18** | **6** |

### 1.2 关键数字

- **V1 条目总数 103**，其中 ✅ 17 / 🟡 39 / ❌ 47。
- **V1 缺口条目数 = 86**（🟡 39 + ❌ 47）。
- 缺口落点分布：**约 7 成（60 条上下）要新建或改造前端页面/入口**，其余是后端补链（自动收录、销号、待确认生产者、聚合服务、验证器）与配置/数据补齐。
- 工作量分布（缺口 86 条逐条中位数）：**XL 9 条 ≈ 58.5 天，L 28 条 ≈ 112 天，M 47 条 ≈ 70.5 天，S 2 条 ≈ 1 天 → 合计 ≈ 242 人日**。
  - 扣掉共享基座（列表/表单/图表/会话三件套各自只做一次）重复计入部分，**工程化估算 ≈ 160–190 人日**（1 人约 8–9 个月，2 人约 4 个月）。
  - 其中 **前端页面类 ≈ 150 人日**（占比约 60%）；纯后端补链 ≈ 60 人日；数据/配置 ≈ 30 人日。

### 1.3 一句话结论

> **后端把"六大系统的骨架"基本造完了，但前端只把其中"练习 + 题库列表 + 今日任务"这一条最窄的路径接到了界面上。** 103 条 V1 条目里只有 17 条（16%）完整可用（✅），39 条是"后端有、前端无入口"（🟡），47 条完全没有实现（❌）。六大系统里 4 个（导师、测评、目标规划、知识库）在浏览器里**没有任何入口**；第十部分的 10 个可验收点里 7 个是 ❌；9.1 的成长分析只有一张空表和 `status: not_implemented` 的重建接口。V1 的真实形态是"能作答、能看知识点掌握度"，离"考试测评驱动的完整闭环"还差 4 个页面域（导师 / 规划 / 知识库 / 测评报告）和 2 个后端能力域（assessment、growth analytics）。

### 1.4 Top 10 缺口（先修这十个）

> 排序依据：是否卡住 1.2 的 MVP 端到端闭环 > 是否是六大系统/第十部分的核心交互 > 规模。

| # | 缺口 | 明细条目 | 为什么排前面（证据） | 人日 |
|---:|---|---|---|---:|
| 1 | **导师对话页 + 证据联动** | B-1、B-4、B-5、B-9、B-11 | 六大系统 B 是"V1 核心交互"；后端 8 个会话端点已就绪（`BE tutor/api.py:320-446`），前端 0 行调用 → 整个 tutor 模块零用户价值；且证据等级现由用户手选（`PracticePage.tsx:214-223`），污染主证据链 | 14 |
| 2 | **测评/诊断与测评报告** | D-1、N-3、N-4、N-7、N-10 | 第十部分自称"V1 首期优先闭环"，但 10 个验收点 7 个 ❌；没有 assessment 模块，诊断/模考/报告全无 | 18 |
| 3 | **目标/计划/任务页** | E-8、A-2、E-1/E-3/E-4 | 六大系统 E 是"V1 核心闭环"；后端 goals/plans/tasks/capacity 全有（`BE planning/api.py:137-370`），前端 0 页面 | 7 |
| 4 | **错题本（自动收录 + 销号）** | C-9、C-10、N-8 | 闭环"错题→复测→销号"缺失；销号语义不存在导致 9.1 的"错题销号率"永远算不出（16.5 全部指标的分母） | 7 |
| 5 | **成长分析/学习报告（日/周/月）** | M-1、M-2、M-4、M-10、M-12 | `BE platform/growth.py:63-73` 直接返回 `not_implemented`；9.1 的 11 个 ❌ 全在这条链上 | 9 |
| 6 | **题目录入/批量导入页** | C-3、C-4 | MVP 闭环第一步"题目录入"无入口（`POST /questions/`、`/import` 都在但只能 curl）；题库空了产品无法自举 | 3 |
| 7 | **导入纠错闭环（解析→待确认→入库）** | C-8 | `pending_confirmations` 唯一生产者是工具执行器（`BE platform/tool_executor.py:571`），解析结果从不进队列 → "低置信度人工确认"这条项目书反复强调的机制落空 | 6 |
| 8 | **知识库导入 + 解析进度页** | F-5、C-5、C-6、C-7 | `BE ingestion/api.py:209-352` 上传/解析/重试/进度全有，前端 0 页面；PWA 也无相机入口 | 12 |
| 9 | **管理员审核页** | C-14、C-15 | 公共题库增长链路（贡献→审核→发布）后端完整（`BE questions/api.py:274-443`），前端无页面 → 题库只能靠脚本灌 | 2 |
| 10 | **空间管理/邀请页 + space 策略设置** | 缺失页面 #8、#14 | 后端 identity 空间/成员/邀请全有（`BE identity/api.py:126-255`）；且导师 `max_hint_level`/`solution_view` 只能改库（`BE platform/api.py:188-231` 需 admin，无 UI） | 4.5 |
| | **合计** | **33 条** | | **≈ 82.5** |

---

## 2. 明细表（核心）

> 列说明：`需求（章节/行号）｜期望行为｜现状｜状态｜差距｜建议落点｜工作量`。
> "建议落点"里的"新增 `xxx` 模块"指 `frontend/src/modules/xxx/`（前端）或 `backend/app/modules/xxx/`（后端），与现有模块同级、由 registry / FastAPI include_router 自动挂载。

### 2.1 A. 智能学习工作台（RD 219-227）

> 原文要求："**仅作只读信息聚合与动作触发入口，不重复实现任何业务逻辑**"，聚合 5 类信息。

| # | 需求（章节/行） | 期望行为 | 现状（文件:行/接口/页面） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| A-1 | 2.1-A（RD 223）今日任务 | 首页聚合"今日任务"卡片，可点进作答 | `FE modules/dashboard/DashboardPage.tsx:34,150-186` → `GET /planning/tasks/today`；`BE planning/api.py:241` | ✅ | 无（已完成最小闭环） | 保持；补"下一题"调度入口（见 A-3） | 0 |
| A-2 | 2.1-A（RD 223）目标与计划 | 首页显示"长期/阶段目标 + 当前计划 + 进度" | 后端有 `GET /planning/goals`、`/plans`（`BE planning/api.py:137,183`）；**前端 0 调用**（grep `goals` / `plans` 无命中） | ❌ | 无目标/计划 UI，也没有"今日任务属于哪个目标"的归属展示；用户的"目标"在产品里不可见 | 改 `modules/dashboard`（加目标卡） + 新增 `modules/planning` 页（见 E-8） | M（1–2d） |
| A-3 | 2.1-A（RD 224）待完成练习与待复习 | 显示"待复习 N 条 / 今日练习剩余 M 题"，一键开始 | 后端 `GET /planning/due`（`BE planning/api.py:441`）、`POST /planning/selection/next`（`:464`）、`GET /planning/capacity/today`（`:316`）；前端只用 capacity（`DashboardPage.tsx:36`），**不调 due / selection** | ❌ | 复习队列在界面上不存在；练习页是"最近 10 题随便挑"（`FE modules/practice/PracticePage.tsx:56-58`），不接调度 | 改 `modules/dashboard` + `modules/practice`（接 `/planning/due` 与 `/selection/next`） | M（1–2d） |
| A-4 | 2.1-A（RD 225）错题与薄弱点提醒 | 显示"错题 X 道待销号""薄弱知识点 Top3" | 后端有 `GET /questions/my/set?kind=wrong`（`BE questions/api.py:322`）与知识点状态（`BE attempts/api.py:268`）；前端 dashboard **只显示掌握度排序，不显示错题集** | ❌ | 无错题提醒、无"薄弱点"筛选逻辑（前端只用 mastery_prob 排序取前 8，`DashboardPage.tsx:45-47,220`） | 改 `modules/dashboard` + 新增 `modules/wrongbook`（C-10） | M（1–2d） |
| A-5 | 2.1-A（RD 226）学习进度与阶段测评 | 显示阶段测评入口与最近测评结果 | 无测评能力（见第十部分）、无测评 API | ❌ | 依赖 N-3/N-7 的 assessment 模块；前端连"阶段"概念都没有 | 依赖新增 `modules/assessment` | L（3–5d） |
| A-6 | 2.1-A（RD 227）AI 学习建议与成长洞察 | 首页给"今天建议先做什么/最近哪里在下滑" | 后端 `GET /platform/growth/snapshots` 永远空（`BE platform/growth.py:1-7,63-73` 明确 `not_implemented`）；无建议生成能力 | ❌ | 无成长快照、无建议生成；dashboard 只有"口径说明"文案（`DashboardPage.tsx:243-249`） | 依赖 M-12（成长聚合）+ 建议规则 | L（3–5d） |
| A-7 | 2.1-A（RD 221）只读聚合、不重复业务 | 工作台只做展示与跳转 | `DashboardPage.tsx` 只读 3 个 GET，无写操作；空/错/加载三态齐备（`:128-148,196-216`） | ✅ | 无 | 保持 | 0 |

### 2.2 B. AI 学习导师（RD 229-324）

> 后端是本项目最完整的模块（会话、回合、L0–L4 纯函数状态机、ProgressDetector、rubric、solution_view、成本/熔断）。**问题只有一个但很致命：没有对话页。**

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| B-1 | 2.1-B（RD 231）导师交互主界面 | 会话页：题干+对话流+提示条+升级询问+暂停/拒绝+查看解析 | 后端 8 个端点齐备：`POST /tutor/sessions`、`/turn`、`/hint/accept`、`/hint/decline`、`/pause`、`/solution`、`/progress`、`/rubric`（`BE tutor/api.py:320-446`）；**前端 0 行调用**（`grep tutor` 只命中 settings 的 `/tutor/llm/*`） | ❌ | 六大系统里"唯一核心交互"在浏览器完全不存在，用户无法与导师对话 | 新增 `FE modules/tutor`（路由 `/tutor`、`/tutor/:sessionId`） | XL（>5d） |
| B-2 | 2.1-B（RD 235-241）L0–L4 确定性升降级 | 等级只由规则决定，L4 单次、完成后强制 E3 | `BE tutor/ladder.py:108-355` 纯函数实现完整（含"不跳级"`ladder.py:248-250`、L4 单次 `:225-246`）；默认等级/上限来自 `config defaults.json` → `stage_profiles`（`BE identity/service.py:751-790`） | ✅ | 无（算法层完备，有单测） | 保持；把 `max_hint_level` 暴露到 space 设置页（见 3.4 节） | 0 |
| B-3 | 2.1-B（RD 243-250）"无进展"三条件确定性判定 | 连续 2 次同 error_type / 无新增步骤 / 超 2× 预计耗时 → 记一次无进展 | `BE tutor/progress.py:144` `ProgressDetector`，阈值来自 `tutor.progress` 配置；`TurnInput` 带 `step_records/error_type/duration_ms`（`BE tutor/contracts.py:105-113`） | ✅ | 无；前端从未传 `step_records`/`expected_duration_ms`（`FE modules/practice/PracticePage.tsx:281-291` 只传最小字段），导致**条件 2/3 实际永不触发** | 改 `modules/tutor`：作答时把步骤与预计耗时一起上报 | M（1–2d） |
| B-4 | 2.1-B（RD 237-252）升级前询问、用户拒绝、随时暂停、同题不再弹 | 升级需同意；拒绝后同题不再提示；可暂停自动干预 | 后端 `POST hint/accept`、`hint/decline`（declined 后 `ladder.py:124-131` 恒 STAY）、`/pause`；`TutorSessionView` 有 `paused/hint_offered/hint_declined` | 🟡 | 全部是后端能力，**没有任何 UI 触发**；用户无法行使"拒绝/暂停"这两个项目书强调的自主权 | 新增 `modules/tutor`（询问条 + 暂停开关） | M（1–2d） |
| B-5 | 2.1-B（RD 254-263）`solution_view` 三策略 + 看解析即置 E3 | `on_request/after_attempt/after_hint_ladder`；查看即 `viewed_solution_before_answer=true` 且该次 E3 | `BE tutor/service.py:828-830` 策略判定、`:787-816` 置 `viewed_solution_before_answer=True` + 落 `tutor.solution_viewed` 事件；`BE attempts/evidence.py:90` 拒绝 E1/E4/E5 | 🟡 | 策略机完备，但前端**没有"查看解析"按钮**；练习页只有一个人工勾选框（`PracticePage.tsx:509-517`），等于让用户自己声明，绕过了 `after_attempt` 的强制语义 | `modules/tutor` + `modules/practice` 复用同一 `POST /solution` | M（1–2d） |
| B-6 | 2.1-B（RD 265-276）"清晰理解"双条件 rubric | L3 后由 rubric 决定"继续追问还是直接讲"，低置信视为未满足 | `BE tutor/rubric.py:112` `RubricEvaluator` + `POST /sessions/{id}/rubric`（`BE tutor/api.py:446`）；结构化 `{root_cause_match,path_coherent,confidence}`（`contracts.py:135-143`） | ✅ | 无（rubric 误判率抽检未做，属 16 章验收项，不在本报告范围） | 保持 | 0 |
| B-7 | 2.1-B（RD 240）L3 针对性教学 + 同类例题 | L3 给完整讲解 + 同类例题（且例题需标来源/待验证） | `BE tutor/prompts.py:41-45` 有 L3 指令；无"例题"结构（只有自由文本 reply）；无变式题生成接口 | 🟡 | 讲解有了，"同类例题"不可结构化、不可入库、无来源标注，无法做 3.2 的质量定级 | `modules/tutor`（例题结构化 schema）+ 可选 `POST /tutor/variants` | L（3–5d） |
| B-8 | 2.1-B（RD 241）L4 仅大学/职业 space 开放 | 仅 college/vocational 默认开到 4，单次生效 | 默认配置：college/adult=4、middle=2、high=3、**vocational=2**（`config/defaults.json` `stage_profiles`）；门禁 `BE tutor/api.py`+`service.py:663-713`（`max_hint_level<4` → 403 `l4_not_enabled_for_space`） | 🟡 | 门禁代码完备，但它绑在 `max_hint_level` 上而不是 space 学段；`vocational=2` 与"职业开放 L4"矛盾（**待确认**）；前端无入口 | 改 `config` 默认 + `modules/tutor` UI | M（1–2d） |
| B-9 | 2.1-B（RD 278-281）防代写与防幻觉护栏 | 讲解/变式必须标来源与待验证状态；掌握须经独立作答/变式/延迟复测认定 | 回合返回 `reply_source`（rule/llm）、`degraded`、`e3_required`（`BE tutor/contracts.py:116-131`）；prompt 明确"不得声称已掌握"（`prompts.py:55`） | 🟡 | 有 `reply_source` 字段但**前端无处展示**；变式题没有"待验证"标记（因为 B-7 没结构化例题） | `modules/tutor`（消息气泡标来源/降级） | M（1–2d） |
| B-10 | 2.1-B（RD 283-324）干预对照实验 | 知识点块配对随机分臂、写 `tutor.experiment.assignment`、预注册文档 | 只有策略枚举 `capped_L1/adaptive_L0L3`（`BE tutor/contracts.py:25-30`）与配置开关 `intervention_experiment.enabled=false`（`config/defaults.json`）；**无块分配、无 assignment 落库、无 `docs/experiments/tutor_ladder_v1.md`**；`strategy_experiments` 表在 platform（`BE platform/models.py:254`，V3 占位） | ❌ | 实验设计（本项目最"学术"的一段）完全没落地；L0–L4 增益仍是未验证假设 | 新增 `BE experiment`（或扩 tutor）+ `docs/experiments/` | XL（>5d） |
| B-11 | 2.1-B（RD 231-241）导师与作答证据联动 | 导师回合的 `hint_level_used` 应进入 `attempt_events`，让 E2/E3 由系统判定而非用户自报 | 练习页让用户**手选**证据类型与提示等级（`FE modules/practice/PracticePage.tsx:214-223`，下拉 `EVIDENCE_OPTIONS`/`HINT_OPTIONS`）；只做了"L2+⇒E3""看过解析⇒非 E1/E4/E5"的**前端预纠正**（`:231-241`） | ❌ | 数据可信度问题：用户可以把"看了提示"的作答自己标成 E1，直接污染 Beta 后验主证据链 | `modules/tutor` 产生 hint_level，`modules/practice` 只传 `session_id` | M（1–2d） |
| B-12 | 2.1-B（RD 231）会话/回合/进度事件可追溯 | 每次升级询问、拒绝、看解析都记事件 | `BE tutor/models.py:110-164`（`tutor_sessions`/`tutor_turns`/`tutor_progress_events`）；事件常量 `EVENT_SOLUTION_VIEWED`（`service.py:72`） | ✅ | 无 | 保持 | 0 |
| B-13 | 2.1-B（RD 278-281）成本与降级 | 记成本、过预算、熔断、降级 | `BE tutor/billing.py`、`circuit.py`、`llm_client.py`；`GET /tutor/llm/cost`、`/calls`、`/health`（`BE tutor/api.py:474,499,697`） | ✅ | 无（但网关未接真实实例，见 `docs/VERIFICATION.md:299-300`，属集成验收，不属产品缺口） | 保持；成本页可并入 settings | 0 |
| B-14 | 2.1-B（RD 231）"判断何时主动介入" | 除"无进展"外，还能基于薄弱点/久未复习等主动发起 | 只有"无进展"一条触发路径（`progress.py`）；无基于掌握度/到期/情绪等的主动介入策略 | 🟡 | 主动介入只实现了 1/N 触发源；产品上等于"你不卡住它就不说话" | `modules/tutor`（介入策略表）+ config | L（3–5d） |

### 2.3 C. 题库与错题系统（RD 326-338）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| C-1 | 2.1-C（RD 330）搜索筛选分类 | 按章节/知识点/能力/题型/难度/质量筛选 | 后端全支持：`GET /questions/` 带 `scope/stage_tag/subject/knowledge_point_id/quality_grade/status/q`（`BE questions/api.py:189-222`）；前端只发 `q` + `scope`（`FE modules/questions/QuestionListPage.tsx:31-40`，下拉只有 4 个范围选项 `:84-97`） | 🟡 | 8 个筛选维度前端只用 2 个；"按知识点/能力练习"在界面上无法操作 | 改 `modules/questions`（筛选器组件） | M（1–2d） |
| C-2 | 2.1-C（RD 330）题目详情 | 题干、选项、解析、步骤、质量、版本 | `FE modules/questions/QuestionDetailPage.tsx:59-62`（options/answer/solution_steps 全展示）；`GET /questions/{id}`（`BE api.py:447`） | ✅ | 无 | 保持 | 0 |
| C-3 | 2.1-C（RD 332）手动录入题目 | 表单录题（题干/选项/答案/解析/知识点/难度/质量证据） | 后端 `POST /questions/`（`BE questions/api.py:363`，201）；**无录入页**（前端只有列表/详情/练习/设置 4 个页面） | ❌ | **MVP 阻塞项"题目录入"没有入口**，只能靠 curl/脚本灌题；题库为空时产品不可自举 | 新增 `FE modules/authoring`（`/authoring/questions/new`） | M（1–2d） |
| C-4 | 2.1-C（RD 332）粘贴/批量简单导入 | 粘贴文本或 JSON 批量导入，幂等去重，逐行报错不整批失败 | 后端 `POST /questions/import`（`BE questions/api.py:226-251`，支持单条/批量/幂等键，`created/duplicate/failed` 逐条结果）；前端 0 调用 | ❌ | 无导入页；"历史错题本导入"也没有 | 并入 `modules/authoring` | M（1–2d） |
| C-5 | 2.1-C（RD 332）手机拍照/相册导入 | PWA 调相机拍照上传拍题 | `FE public/sw.js` 仅静态缓存（`:36-41` 明确不缓存 `/api/`）；**无 `<input capture>` / getUserMedia / 相册选择**（`grep` 无命中）；`POST /ingestion/documents` 支持 base64（`BE ingestion/api.py:209-231`） | ❌ | 无拍题入口；PWA 装了也只是"能离线打开壳" | `modules/ingestion`（上传组件，先用 `<input type=file capture>`） | L（3–5d） |
| C-6 | 2.1-C（RD 332）PDF/Word/图片/扫描试卷导入 | 上传文件 → 建 document → 提交解析 | 后端齐备：`POST /ingestion/documents`、`POST /documents/{id}/parse`(202)、`GET /parse-tasks`、`POST /parse-tasks/{id}/retry`（`BE ingestion/api.py:209,263,309,338`）；**四个解析通道 `enabled:false`**（`config/defaults.json` `parse_providers`），即"能建任务但真解析会降级/失败" | ❌ | 无上传 UI；且无真实解析供应商（属集成缺口，`docs/VERIFICATION.md:299`） | `modules/ingestion`（先接 `text_passthrough` 通道验证链路） | L（3–5d） |
| C-7 | 2.1-C（RD 338）批量导入分批、进度追踪、失败重试、卡住自愈 | 进度页显示每 doc 的 state、attempt_count、last_error，可重试 | 后端 `ParseTaskOut` 已暴露 `status/attempt_count/max_attempts/cost_credits/parser_confidence/next_poll_at/last_error`（`BE ingestion/api.py:150-167`）+ `worker.py` 自愈重跑 | ❌ | 无进度页；用户提交后完全看不到解析去哪了 | `modules/ingestion`（任务列表 + 轮询） | M（1–2d） |
| C-8 | 2.1-C（RD 335-338）导入纠错闭环 | 低置信度 → **统一待确认队列** → 用户快速改 → 入库 | `pending_confirmations` 表与 API 齐全（`BE platform/api.py:237-310`，kind ∈ `question_fix/plan_change/other`，`BE platform/contracts.py:35`），但**唯一生产者是 `tool_executor.py:571`**；解析结果从不产生 confirmation（`grep confirmation` 在 ingestion 无命中） | ❌ | 闭环缺"解析→待确认"这一段；人工纠错平均耗时（≤20s/题，16.1）无法达成 | `BE ingestion` 产出 confirmation + 新增 `FE modules/inbox`（`/inbox`） | XL（>5d） |
| C-9 | 2.1-C（RD 330）错题记录 | 答错自动进错题本；可收藏/记笔记 | 个人题集齐备：`GET/POST/DELETE /questions/my/set`（`BE questions/api.py:322-359`），`kind ∈ wrong/favorite/note`（`BE questions/models.py:43`）；但**没有任何自动收录**（attempts 写入口不调 questions，`BE attempts/service.py` 只 import `QuestionBankService` 做题目校验） | 🟡 | 错题本只能手工一条条加，实际等于没有错题本 | `BE attempts` → 发布事件 → `questions` 自动 `kind=wrong` | M（1–2d） |
| C-10 | 2.1-C（RD 330）错题本页面（含销号） | 错题列表、按知识点/时间筛、复测通过后销号 | 无页面；无销号语义（只有 `DELETE /my/set/{id}` 物理删除）；`is_retest` 恒为 false（前端从不传，`PracticePage.tsx:281-291`）→ 后端 E4 路径触发不了 | ❌ | 错题生命周期（收录→复测→销号）整条缺失，9.1 的"错题销号率"也因此无从统计 | 新增 `FE modules/wrongbook` + `BE questions` 销号状态 | L（3–5d） |
| C-11 | 2.1-C（RD 330）相似题/变式题 | 基于知识点/错误类型给相似题与变式题 | 无相似题接口；无变式题生成接口；E3/E5 只靠 `planning` 建"变式/延迟复测"任务（`BE planning/tasks.py:422`）但不选具体变式题 | ❌ | 只有"复查任务"，没有"变式题"这个实体 | `BE questions`（相似题检索，pgvector/知识点）+ `modules/practice` | L（3–5d） |
| C-12 | 2.1-C（RD 330）间隔复习 | 固定间隔到期队列，复习任务带原因 | 后端 `POST /planning/schedule/review`（`BE planning/api.py:414`）、`GET /planning/due`（`:441`）、`SchedulerKernel` 固定间隔 + `prereq_gap`（`BE planning/scheduler.py:114,137`） | 🟡 | 复习引擎完整，**前端无任何复习入口**；练习页也不区分"新题/复习题" | `modules/practice` + `modules/dashboard` | M（1–2d） |
| C-13 | 3.2（RD 379-397）质量等级判定与可用范围 | 未复核 AI/低置信 OCR/争议题封顶 C；无独立证据不得 B；用户确认不得单独升 B | `BE questions/quality.py:76-121` 纯函数实现全部 6 条规则（含 `grade_cap`）；A/B 才能进正式测评由 selector 把关（`BE planning/selector.py:9`） | ✅ | 无（本轮逐条核对规则与文档一致） | 保持 | 0 |
| C-14 | 2.1-C（RD 330）题目质量审核 | 管理员审核队列、逐条 approve/reject、发布到公共题库 | 后端齐备：`GET /questions/admin/review-queue`（`BE api.py:303`）、`POST /contributions/{id}/review`（`:274`）、`GET /{id}/review-events`（`:403`）、`GET /{id}/versions`（`:378`）；**前端无页面** | ❌ | 审核只有 curl 能操作；公共题库无法通过产品流程增长 | 新增 `FE modules/admin`（`/admin/review`） | M（1–2d） |
| C-15 | 2.1-C（RD 330）题目版本与审核事件展示 | 详情页可看版本历史与审核记录（管理员） | 后端 `versions`/`review-events` 有；前端详情页只有 `v{n}` 徽标（`QuestionDetailPage.tsx:88`） | 🟡 | 无历史视图 | `modules/questions` 详情加折叠面板 | S（≤0.5d） |
| C-16 | 2.1-C（RD 330）按章节/知识点/能力练习 | 选知识点 → 专项练习流 | 后端 `knowledge_point_id` 过滤 + `/selection/next` 支持 `knowledge_point_ids`（`BE planning/api.py:478`）；前端练习入口只有"最近 10 题"和手输 UUID（`PracticePage.tsx:56-113`） | 🟡 | 没有"选知识点开始练"的入口，专项训练不可达 | `modules/practice`（选题器） | M（1–2d） |

### 2.4 D. 测评与个人能力画像（RD 340-345）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| D-1 | 2.1-D（RD 342）初始水平诊断 | 控制题量的诊断会话，输出**带不确定性**的初始画像 | **无 assessment/exam 模块**（grep `exam` / `assessment` 仅命中成本类目与选择器质量门）；无诊断会话、无停诊规则、无组卷；`attempts` 只有 `provisional` 标记（`BE attempts/estimator.py:640-646`） | ❌ | 全缺：题量控制、终止条件、初始画像报告都没有；"冷启动"只有先验降级链，没有诊断流程 | 新增 `BE assessment`（会话/组卷/停诊/报告） | XL（>5d） |
| D-2 | 2.1-D（RD 342）知识掌握测评 | 节点化诊断，给出 provisional 结论与停诊 | 状态估计与五级映射完备（`BE attempts/estimator.py:568-660`，DDL 在 4.3.3）；`provisional` 有；**停诊规则无**（grep `stop` / `停诊` 在 app 内 0 命中） | 🟡 | "测评"退化为"零散作答累积"，没有一次可控的测前/测后对比 | `BE assessment` + 复用 `attempts` 状态 | L（3–5d） |
| D-3 | 2.1-D（RD 345）知识维度画像展示 | 每知识点：估计值、置信度区间、样本量、更新时间 | 接口 `GET /attempts/states/knowledge` 返回 `mastery_prob/uncertainty/independent_sample_count/as_of/provisional`（`BE attempts/contracts.py:22-38`）；页面展示掌握度条 + 五级徽标 + 证据条数（`FE modules/dashboard/DashboardPage.tsx:218-239`） | ✅ | 缺"模型版本"字段（`estimator_version` 不在此 DTO 里，`KnowledgeStateView` 无该字段） | 契约加 `estimator_version`（可选） | S（≤0.5d） |
| D-4 | 2.1-D（RD 342）专项能力测评（V1 基础） | 五层能力维度（知识/技能/通用认知/学科专业/综合应用）可测可看 | `capability_dimensions` + `question_capability_links` 表与 API 齐备（`BE knowledge/api.py:302-384`）；`GET /attempts/states/capability` 明确"V1 仅建表占位，通常为空"（`BE attempts/api.py:336-347`） | ❌ | 能力维度既无题目关联数据、也无估计器、更无页面；能力画像为空壳 | `BE attempts`（能力估计）+ `modules/profile` 页 | L（3–5d） |
| D-5 | 2.1-D（RD 343）阶段测评与考试模拟 | 按阶段组卷、限时/不限时、仅 A/B 题、严格独立作答 | 无组卷、无测评会话、无"仅 A/B"入口；selector 的 `quality_grade` 门只在选择器内部（`BE planning/selector.py:9,185+`） | ❌ | 第十部分第 7 步完全缺失 | `BE assessment` | XL（>5d） |
| D-6 | 2.1-D（RD 343）综合应用测评 | 多知识多能力组合任务 | 无 | 🅿️ | V2（RD 343 明示） | V2 `BE assessment` 扩展 | — |
| D-7 | 2.1-D（RD 343）长期能力追踪（持续） | 长期趋势与保持率 | 状态表按 `as_of` 累积，可回放历史（`attempts` 事件重放，`BE attempts/api.py:316` 重算）；无趋势聚合 | 🟡 | 有明细无趋势；跨周期保持率算不出来（9.1 年/多年也是这个前提） | 依赖 M-12 | M（1–2d） |
| D-8 | 2.1-D（RD 345）个人能力画像页 | 一页看六维画像 + 证据样本量 + 不确定性 | 无页面（dashboard 只展示知识点掌握度切片） | ❌ | 产品上"画像"这一核心价值（六条核心价值之 1）不可见 | 新增 `FE modules/profile`（`/profile`） | L（3–5d） |

### 2.5 E. 学习目标与规划系统（RD 347-352）

> 后端 `planning` 是除 tutor 外最完整的模块（goals/plans/tasks/capacity/due/schedule/selection），**但没有一个页面**。

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| E-1 | 2.1-E（RD 349）长期/阶段/短期目标 | 目标树（`parent_goal_id`）、类型、期限、状态 | 后端 `GET/POST/PATCH /goals` + `archive`（`BE planning/api.py:137-179`），`GoalOut` 含 `goal_type/priority/target_date/parent_goal_id/meta`（`:77-93`） | 🟡 | 能力全在，前端 0 调用；用户无法建目标 | 新增 `FE modules/planning`（`/planning/goals`） | M（1–2d） |
| E-2 | 2.1-E（RD 351）用户决定优先级；AI 分析可行性 | 优先级由用户设定；AI 给期限/收益/难度/冲突分析 | `priority` 字段 + PATCH 可改；**无任何 AI 可行性分析**（无 LLM 调用点、无分析接口） | 🟡 | 只实现了"用户决定优先级"这半句，AI 那半句没有 | `BE planning`（分析服务，走 tutor 的 LLMClient）+ UI | M（1–2d） |
| E-3 | 2.1-E（RD 349）目标拆解 → 计划 → 每日任务 | 目标拆成阶段计划，计划生成每日任务 | 手动 CRUD 齐备（plans `:183-226`、tasks `:229-312`），`plan_id/goal_id` 关联校验（`BE planning/tasks.py:149-173`）；**无 AI 拆解、无自动生成任务** | 🟡 | 全部靠用户手填；"AI 制定计划"（第十部分第 5 步）没有 | `BE planning`（拆解服务）+ `modules/planning` | L（3–5d） |
| E-4 | 2.1-E（RD 349）任务延期与重规划 | 延期后判断是否需重新协商负荷 | `POST /tasks/{id}/postpone` 返回 `postponed_count` 与 `load_renegotiation_required`（`BE planning/api.py:296-312`） | 🟡 | 后端有"需重协商"信号，但前端无任何入口与提示 | `modules/planning`（任务卡 + 延期确认弹窗） | M（1–2d） |
| E-5 | 2.1-E（RD 351）多目标资源协调 | 多目标争抢时间时给冲突提示与配额分配 | 容量账本按 `daily_new/review/other` 与 `exam_prep_max_ratio` 分配（`BE planning/capacity.py:94-140`、`scheduler.py:181-290`）；**无跨目标的冲突分析** | 🟡 | 有"每日总配额"，没有"多个目标之间怎么分" | `BE planning`（冲突检测）+ UI | L（3–5d） |
| E-6 | 2.1-E（RD 349）目标验证、结案与维护 | 目标到期评估达成度、结案留档、长期维护 | 只有 `archive`（`BE planning/api.py:171`）+ status 字段；无达成度评估、无结案报告 | 🟡 | "结案"退化为"归档" | `BE planning` + `modules/planning` | M（1–2d） |
| E-7 | 2.1-E（RD 352）重要变更进待确认队列 | 计划/目标重要变更需用户确认 | `pending_confirmations` 支持 `kind=plan_change`（`BE platform/contracts.py:35`）、`POST /confirmations` 可建（`BE platform/api.py:255`）；**planning 从不创建**（唯一生产者是工具执行器） | 🟡 | 队列机制有，"计划变更确认"这条业务流没接 | `BE planning` 产出 confirmation + `modules/inbox` | S（≤0.5d） |
| E-8 | 2.1-E（RD 347-352）目标/计划/任务页面 | 三栏：目标树 / 计划 / 今日任务；可拖拽排期 | **不存在**。`registry` 只有 5 个模块，nav 只有 今日任务/题库/练习/设置（`FE modules/*/index.ts` 的 `nav.order` 10/20/30/90） | ❌ | 六大系统之一（V1 核心闭环"计划"环节）整块缺 UI | 新增 `FE modules/planning`（`/planning`，含 goals/plans/tasks 三视图） | L（3–5d） |

### 2.6 F. 个人知识库（RD 354-357）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| F-1 | 2.1-F（RD 356）管理教材/PDF/PPT/笔记等 | 文档库：上传、列表、详情、删除、按类型筛 | 后端 `POST/GET /ingestion/documents`、`GET /documents/{id}`（`BE ingestion/api.py:209-260`）；**无 update/delete**；前端无页面 | 🟡 | 只能创建和读，不能删/改元数据；无 UI | 新增 `FE modules/knowledge` + `BE ingestion` 补 DELETE/PATCH | M（1–2d） |
| F-2 | 2.1-F（RD 356）提取章节/概念/公式/定理/方法/例题 | 解析后结构化出章节树与概念/公式实体 | 只有 `knowledge_chunks`（切片+`chunk_type` 含 `latex_heavy`，`BE ingestion/chunking.py`）；**无章节树、无概念/公式/定理/例题实体抽取** | ❌ | 知识库=分块文本，不是"知识"；无法关联图谱 | `BE ingestion`（结构化抽取）+ `knowledge` 落节点 | XL（>5d） |
| F-3 | 2.1-F（RD 356）检索 | 混合检索（关键词+向量+元数据，RRF） | `POST /ingestion/retrieval/search` 带 `routes/cached/score/bbox`（`BE ingestion/api.py:355-382`）；`BE ingestion/retrieval.py` 实现 RRF | 🟡 | 能力完备，前端无检索框；用户看不到知识库 | `modules/knowledge`（搜索面板） | M（1–2d） |
| F-4 | 2.1-F（RD 356-357）溯源：原始资料/版本/来源/页码+bbox | 每个切片可回溯到原文件页码与 bbox，可展示原图 | `knowledge_chunks` 有 `source_page/source_bbox/parse_generation/index_version`（`BE ingestion/models.py`、RD 2812-2814）；解析结果保留 `page_bboxes` 概念 | 🟡 | 字段有、无 UI 展示，也没有原图预览（缺文件服务端点） | `modules/knowledge`（溯源浮层）+ `BE ingestion` 原文下载 | M（1–2d） |
| F-5 | 2.1-C/F（RD 338 / 354）知识库导入与解析进度页 | 上传 → 实时进度 → 结果预览 → 入库 | 后端能力见 C-6/C-7；**无页面** | ❌ | 与 C-5/C-6/C-7 同一缺口，从知识库视角看是"完全不可用" | 新增 `FE modules/ingestion`（复用给题库导入） | L（3–5d） |
| F-6 | 3.4（RD 443-445）知识图谱浏览/维护页 | 节点树、先修边、空间裁剪、图谱统计 | 后端 `GET/POST/PATCH/DELETE /knowledge/nodes`、`/edges`、`POST /graph/import`、`GET /graph/stats`、`GET /agents?`（`BE knowledge/api.py:104-296`）；**无页面**；`space_graph_overrides` 表存在（`BE knowledge/models.py:173`）但**无 API** | ❌ | 图谱只在 DB 里；管理员无法在界面上维护先修关系 | 新增 `FE modules/graph` + `BE knowledge` 补 overrides 端点 | L（3–5d） |
| F-7 | 2.1-F（RD 356）知识库关联知识图谱 | 切片/文档绑定知识点节点 | `knowledge_chunks` **无 knowledge_point 字段**（对比 RD 2812-2814 的字段清单）；无关联 API | ❌ | 知识库与图谱/题库是两个孤岛，"RAG 讲解"没有桥 | `BE ingestion` 加 `knowledge_point_ids` + 回填 | L（3–5d） |

### 2.7 2.2 长期能力（RD 359-362）

| # | 需求 | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| G-1 | 多智能体动态协作 | 受控多 Agent 编排 | `app/agents/` 目录不存在（`docs/VERIFICATION.md:294`）；`ToolExecutor` 在 platform 且零工具零策略（`:309`） | 🅿️ | V2（1.2 亦列为 V2） | V2 | — |
| G-2 | IRT/MIRT/CDM 校准版 | 深度统计模型 | `evaluation` 模块只做离线三档基线（`BE evaluation/api.py`），`py-irt/pyBKT` 未安装（`docs/VERIFICATION.md:270`）；RD 3285 明示 V1 不上线 | 🅿️ | V2 | V2 | — |
| G-3 | 自适应选题多目标优化 | 学习收益预测 + Bandit | 现为 AQSE 规则排序（`BE planning/selector.py:48`、`BE planning/ranking.py:78`）；RD 3285 明示 Bandit V1 不上线 | 🅿️ | V2 | V2 | — |
| G-4 | 知识图谱深度推理 | 多跳推理/迁移推断 | 只有 `prerequisite/unknown` 两类边（`BE knowledge/models.py:39`），无推理 | 🅿️ | V2（3.4 也明示 V2 才自动推断关系） | V2 | — |
| G-5 | 知识库主动维护 | 自动去重/更新/过期检测 | 无 | 🅿️ | V2 | V2 | — |
| G-6 | 主动知识探索 | 主动发现知识空白并出题 | 无；V1 明示"不设命题 Agent"（`BE questions/quality.py:26-27`） | 🅿️ | V2 | V2 | — |
| G-7 | 长期成长归因 | 跨周期归因 | 9.2 明示"首期不做因果归因承诺" | 🅿️ | V2/V3 | V2 | — |
| G-8 | 学习策略优化器 | 比较讲解/间隔/难度对长期保持的影响 | 9.3 明示 V3 远期实验项 | 🅿️ | V3 | V3 | — |
| G-9 | 大学项目与实践系统 | 见第十一部分 | 见 O-1..O-7 | 🅿️ | V2 | V2 | — |

### 2.8 第三部分 3.1–3.5

#### 3.1 统一题库（RD 368-377）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| H-1 | 3.1（RD 370）公共/空间/AI 生成题统一管理 | 三层隔离（公共/空间/个人），跨 space 不可见 | `questions.scope ∈ public/space/personal` + 归属 CheckConstraint（`BE questions/models.py:94-160`）；列表默认"公共(当前学段)+本 space+本人"（`BE questions/api.py:203`） | ✅ | 无（PG 触发器未实测，属部署验收） | 保持 | 0 |
| H-2 | 3.1（RD 372）支持 5 个学段 | 初/高/大学/职业/成人 | `stage_tag` 字段 + `stage_profiles` 5 个学段配置（`config/defaults.json`）；实际只有 `middle` 有种子数据（`BE knowledge/seed.py` 10 节点示例） | 🟡 | 数据模型支持，内容只有 1 个学段 1 门课的示例；`vocational/adult` 标 `_note: 待产品确认` | 内容运营（非代码） | M（1–2d） |
| H-3 | 3.1（RD 373）支持 11+ 学科 | 语文/数学/英语/…/计算机/工程 | `subject` 是自由字符串（`BE questions/models.py:102`），无学科枚举/学科管理 | 🟡 | 无学科维度配置（无科目列表、无按学科统计），`question_types` 配置甚至未被读取（`docs/VERIFICATION.md:307`） | `BE platform` 配置 + `modules/admin` | M（1–2d） |
| H-4 | 3.1（RD 374）地区/课标/教材版本/大纲/课件 | 题目可标注教材版本、课标、地区 | 只有 `source_ref` JSONB 扩展槽（`BE questions/models.py:131`）；无结构化字段、无筛选 | 🟡 | 无法"按人教版八年级上册"筛题；第十部分第 2 步"导入考试范围"缺元数据支撑 | `BE questions` 加 `textbook_version/region/curriculum` | M（1–2d） |

#### 3.2 题目质量等级（RD 379-401）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| I-1 | 3.2（RD 381-388）A/B/C 定义与可用范围 | 仅 A/B 可进高权重画像与正式测评 | `derive_quality_grade`（`BE questions/quality.py:76-121`）+ selector 质量门（`BE planning/selector.py:9`）；列表可按 `quality_grade` 筛（`BE questions/api.py:197`） | ✅ | 无 | 保持 | 0 |
| I-2 | 3.2（RD 396-397）用户确认不得单独升 B | `user_confirmed` 单证 → 最高 C | `quality.py:89-95`（无独立证据一律 C），docstring 举例 `derive_quality_grade({"user_confirmed": True}) == 'C'` | ✅ | 无 | 保持 | 0 |
| I-3 | 3.2（RD 390-401）按题型分验证 | 数学（表达式等价/推导）、编程（编译+用例）、选择（多解排查）、英语（词典/语境）、主观（rubric+人工）、理论（资料核对） | 只有**通用证据标记**（`rule_validated/solver_verified/authority_ref`），无任何题型验证器实现；无 Math-Verify/SymPy 接入 | 🟡 | "按题型证据审核"只有骨架，六类验证器 0 实现 | `BE questions/validators/` + CI 用例 | L（3–5d） |
| I-4 | 3.2（RD 385,395-396）低置信 OCR / 未复核 AI 草稿封顶 C | 强制 C，不可被覆盖 | `quality.py:89-90` 判定顺序第一条即返回 C；`grade_cap` 支持来源封顶（taxonomy 批次上限 B） | ✅ | 无 | 保持 | 0 |

#### 3.3 UQFP 统一题目特征档案（RD 403-421）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| J-1 | 3.3-1（RD 407-408）基础信息必填 | ID/来源/学段/学科/章节/题型/题干/答案与解析/版本 | `questions` 表字段齐全（`BE questions/models.py:91-137`）；`error_taxonomy` 也在 | ✅ | "章节"用 `knowledge_point_ids` 近似，无独立章节字段（可接受） | 保持 | 0 |
| J-2 | 3.3-2（RD 409-410）知识结构 | 关联知识点、先修、组合关系、超纲风险 | `knowledge_point_ids` + 图谱先修边（`BE knowledge/models.py:123-171`）；**组合关系、超纲风险无** | 🟡 | 4 项里 2 项有；"超纲"在练习侧没有硬约束（selector 只看难度区间，`selector.py:185+`） | `BE questions` + `planning/selector` | M（1–2d） |
| J-3 | 3.3-3（RD 411-412）能力结构（V1 预留） | 通用认知/学科专业/子能力/主辅角色 | `capability_dimensions` 五层 + `question_capability_links` 手动关联 API（`BE knowledge/api.py:302-384`） | 🟡 | 表+API 有，但既无种子数据也无 UI，且 `attempts` 不算能力状态 | `modules/graph` 或 `modules/profile` 管理入口 | M（1–2d） |
| J-4 | 3.3-4（RD 413-414）解题特征 | 必要步骤、认知操作、推理链、其他合理解法 | 只有 `solution_steps`（列表）；无认知操作/推理链/多解字段 | 🟡 | 4 项里 1 项 | `BE questions`（UQFP JSON 扩展） | M（1–2d） |
| J-5 | 3.3-5（RD 415-416）训练与测量 | 预设难度、**统计校准难度（含标定批次/模型版本）**、认知复杂度、适用训练模式、预计耗时、测量可信度 | 只有 `difficulty` 一个 float（`models.py:120`）；无校准难度、无认知复杂度、无预计耗时（B-3 的条件 3 因此无法触发）、无测量可信度 | 🟡 | 6 项里 1 项；**"预计耗时"的缺失直接让 ProgressDetector 条件 3 失效** | `BE questions` + `attempts`/`tutor` 消费 | M（1–2d） |
| J-6 | 3.3-6（RD 417-418）质量与验证 | 等级、标签来源、置信度、审核状态、验证记录、版本、异常标记 | 有 `quality_grade/status/version/source` + `question_versions`/`question_review_events`；无"标签来源(人工/规则/AI)"独立字段、无 `parser_confidence`、无异常标记 | 🟡 | 7 项里 4 项 | `BE questions` 补字段 + 回填 | M（1–2d） |

#### 3.4 知识图谱与能力图谱（RD 423-456）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-1 | 3.4（RD 427）节点七类 | 概念/定理/公式/技能/方法/案例/章节 | `KnowledgeNode` 表存在（`BE knowledge/models.py:61-120`），节点类型由 `node_type` 承载；种子只有 10 个示例节点（`BE knowledge/seed.py:45`） | 🟡 | 七类是否都有枚举值**待确认**（本轮未逐字核对 `node_type` 取值域）；实际数据为示例级 | `BE knowledge` 校验 + 种子扩充 | M（1–2d） |
| K-2 | 3.4（RD 447-456）V1 关系类型收敛 | 只允许 `prerequisite`/`unknown` | `RELATION_TYPES = ("prerequisite","unknown")` + CheckConstraint（`BE knowledge/models.py:39,54,135`） | ✅ | 无（与 RD 450-451 完全一致） | 保持 | 0 |
| K-3 | 3.4（RD 432-439）能力图谱五层 | 知识/技能/通用认知/学科专业/综合应用 | `CapabilityDimension` + `layer` 字段 + `GET /knowledge/capabilities?layer=`（`BE knowledge/api.py:302-320`）；种子 5 个能力维度（`docs/VERIFICATION.md` 种子幂等用例） | ✅ | 五层结构成立；层内无数据（见 D-4） | 保持 | 0 |
| K-4 | 3.4（RD 440）表现证据八维 | 正确率/用时/步骤/错误类型/策略/迁移/稳定性/独立完成 | `attempt_events` 有 `is_correct/duration_ms/step_records/error_type/is_retest/evidence_type`（可映射 6 项）；**策略、稳定性(`unstable` 未进 DTO)、迁移**无独立建模（`docs/VERIFICATION.md:307`） | 🟡 | 8 项里 5–6 项可推；`unstable` 有字段但不暴露 | `BE attempts` 契约补 `unstable` | M（1–2d） |
| K-5 | 3.4（RD 444-445）学段隔离：公共图谱 + 空间裁剪表 | 公共图谱共享，space 可裁剪 | `space_graph_overrides` 表存在（`BE knowledge/models.py:173`），**但 `knowledge/api.py` 无任何 overrides 端点**；`GET /nodes` 是否应用裁剪**待确认** | 🟡 | 表有、API 无、裁剪语义未验证 | `BE knowledge` 补 overrides CRUD + 查询应用 | M（1–2d） |
| K-6 | 3.4（RD 423-445）图谱可视化 | 图谱浏览/编辑页面 | 无页面（同 F-6） | ❌ | 图谱能力对用户/管理员完全不可见 | 新增 `FE modules/graph` | L（3–5d） |

#### 3.5 三种训练模式（RD 458-466）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| L-1 | 3.5-1（RD 460）知识训练 | 按学科/章节/知识点巩固（V1 核心） | 后端可按 `subject/knowledge_point_id/stage_tag` 选题（`BE questions/api.py:193-199`、`BE planning/api.py:478`）；前端只有"最近 10 题/手输 UUID" | 🟡 | 训练模式在 UI 上无法选择；"章节"维度没有入口 | `modules/practice`（模式选择器） | M（1–2d） |
| L-2 | 3.5-2（RD 461-466）能力训练 | 以已掌握知识为载体，按认知操作/推理链/情境复杂度调难度 | 无能力训练模式；无认知操作字段（J-4）；无难度调制逻辑；AQSE 只有 mastery_gap/difficulty_fit/novelty/cost 四项权重（`config/defaults.json` `aqse`） | ❌ | 能力训练 = 0 实现；且"不能用超纲知识伪装能力难度"这条硬约束没有代码承载 | `BE assessment`/`planning` + UI | L（3–5d） |
| L-3 | 3.5-3（RD 463-464）综合应用训练 | 多知识多能力组合任务（V1 模拟套卷起步） | 无套卷、无组合任务 | ❌ | 完全缺失 | `BE assessment`（套卷） | L（3–5d） |

### 2.9 第九部分 9.1 成长分析（RD 2617-2643）

> **整节只有一张空表。** `BE platform/growth.py:21` 定义 `PERIOD_TYPES=("day","week","month")`，`rebuild_shell()` 直接返回 `{"status":"not_implemented","created":0,"todo":"..."}`（`:63-73`）。没有任何聚合代码、没有任何页面。

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| M-1 | 9.1（RD 2623）日/周：完成情况与时间投入 | 每日/周：任务完成数、学习时长 | 原始数据齐备（`tasks.status`、`attempt_events.duration_ms`、`capacity_ledger.used_minutes`）；无聚合、无接口、无页面 | ❌ | 9.1 最小颗粒完全缺失 | 新增 `BE growth`（聚合）+ `FE modules/growth` | M（1–2d） |
| M-2 | 9.1（RD 2624）独立 vs 辅助作答分开 | 报告必须把 E1/E4/E5 与 E2/E3/E6 分开统计 | `evidence_type` 字段有（`BE attempts/models.py:122` 附近），`GET /attempts?` 可筛但无统计 | ❌ | 项目书强调的"分离口径"没有产出 | `BE growth` + 报告页 | M（1–2d） |
| M-3 | 9.1（RD 2625）复习完成率与到期积压 | 到期数/完成数/积压曲线 | `/planning/due` + `schedule_review` 有原始数据；无统计 | ❌ | 无 | `BE growth` | M（1–2d） |
| M-4 | 9.1（RD 2626）当前高频薄弱点 | Top-N 薄弱知识点及依据 | 状态表可排序（前端 dashboard 已按 `mastery_prob` 排序，`DashboardPage.tsx:45-47`），但**不是"薄弱点报告"**（无失败率/无近期下滑/无证据挂载） | ❌ | 只有排序展示，无诊断结论 | `BE growth` + dashboard 卡 | M（1–2d） |
| M-5 | 9.1（RD 2630）月/学期：掌握状态分布迁移 | 未掌握→熟练/迁移的迁移矩阵 | 无迁移计算；`growth_snapshots` 目标结构有 `payload` JSONB（`BE platform/models.py:231`）但无写入 | ❌ | 无 | `BE growth` | M（1–2d） |
| M-6 | 9.1（RD 2631）能力维度变化趋势 | 五层能力趋势线 | 能力状态为空（D-4） | ❌ | 依赖 D-4 | `BE growth` | M（1–2d） |
| M-7 | 9.1（RD 2632）独立完成率与错题销号率 | 两个比率及趋势 | 独立完成率可算（缺统计）；销号语义不存在（C-10） | ❌ | 依赖 C-10 | `BE growth` | M（1–2d） |
| M-8 | 9.1（RD 2633）学习效率与目标达成进度 | 单位时间掌握增量、目标达成度 | 依赖 E-6（目标达成度不存在）+ M-5 | ❌ | 无 | `BE growth` | M（1–2d） |
| M-9 | 9.1（RD 2635-2639）年/多年 | 长期轨迹、跨周期保持率、跨学科迁移 | 无 | 🅿️ | V2+（RD 2619 明示"年度等有 12 个月数据再说"） | V2 | — |
| M-10 | 9.1（RD 2643）硬要求：区分真实进展/波动/样本不足 | 报告显式标注"样本不足/不确定性"，不得把噪声说成进步 | 无报告；`uncertainty`/`provisional` 字段是唯一可用素材 | ❌ | 硬要求 0 实现；当前 dashboard 反而把"无证据知识点"计入平均掌握度（`DashboardPage.tsx:115` 的提示语虽标注，但数值仍混合） | `BE growth`（不确定性规则）+ 报告 UI | L（3–5d） |
| M-11 | 9.1（RD 2643）硬要求：结论可下钻到作答证据 | 每个结论点开能看到具体 attempt 列表 | 下钻 API 已就绪：`GET /attempts?knowledge_point_id=&question_id=&is_retest=`（`BE attempts/api.py:234-260`）；无报告可下钻 | ❌ | 数据基础有，产品形态无 | `FE modules/growth`（下钻抽屉） | M（1–2d） |
| M-12 | 9.1（RD 2621-2633）学习报告页（日/周/月） | 日/周/月三类报告页 | 无页面；`GET /platform/growth/snapshots` 永远返回 `[]` | ❌ | 9.1 的交付载体不存在 | 新增 `FE modules/growth`（`/growth`） | L（3–5d） |

### 2.10 第十部分 考试与测评驱动入口（RD 2658-2679）

> 端到端主路径 9 步 + 报告 8 项。**10 个条目里只有 3 个 🟡，7 个 ❌**；其中"测评"相关的 6 条依赖同一个不存在的 `assessment` 模块。

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| N-1 | 第十部分-1（RD 2665）创建考试/课程目标 | 目标分数或等级、考试日期、每日可用时间 | `goals` 有 `goal_type/target_date/priority/metadata`（`BE planning/api.py:77-93`），可存考试目标；**无"目标分数/等级/每日时间"结构化字段与表单**；`capacity` 的每日配额是全局设置非目标维度 | ❌ | 能存一个模糊的 goal，不能存"考到 600 分、6 月 7 日、每天 90 分钟" | `BE planning`（exam_goal 结构化）+ `modules/planning` | M（1–2d） |
| N-2 | 第十部分-2（RD 2666-2667）导入考试范围/教材/真题/历史错题 | 文档解析 + 待确认弹窗快速校验 | 同 C-5/C-6/C-8：上传与解析有 API 无页面，待确认队列无生产者 | ❌ | 第 2 步端到端不可用 | `modules/ingestion` + `modules/inbox` | L（3–5d） |
| N-3 | 第十部分-3（RD 2668）初始水平诊断（控题量 + 不确定性） | 少量题定位起点，给带不确定性的画像 | 同 D-1：无诊断会话、无停诊、无题量控制 | ❌ | 第 3 步完全缺失 | `BE assessment` | XL（>5d） |
| N-4 | 第十部分-4（RD 2669）薄弱点诊断报告（已证实 vs 样本不足） | 明确区分"已证实薄弱"与"样本不足待测" | 只有 `provisional` 标记（`BE attempts/estimator.py:640-646`）；无报告、无"已证实/待测"的分组输出 | ❌ | 报告不存在；`provisional_min_independent=2` 这条规则在界面上不可见 | `BE assessment` + `modules/growth` | L（3–5d） |
| N-5 | 第十部分-5（RD 2670）AI 制定训练与复习计划（用户确认负荷） | AI 出计划，用户确认优先级与每日负荷 | 容量分配是确定性规则（`BE planning/capacity.py`），不是 AI；无计划生成服务；`plan_change` 待确认无生产者（E-7） | ❌ | 第 5 步缺失（"AI 制定"= 无） | `BE planning`（LLM 计划生成）+ `modules/inbox` | L（3–5d） |
| N-6 | 第十部分-6（RD 2671-2672）日常闭环：知识训练+变式+错题复习+导师渐进引导 | 四种训练形态按调度混排 | 只有"随便练一道"（`PracticePage.tsx:56`）；E3 会触发"变式/延迟复测"任务（`BE planning/module.py:89-140`）但任务没有类型化练习流；导师无 UI | 🟡 | 闭环只剩"作答"这一环；四形态混排的调度在界面上不可见 | `modules/practice` 接 `/planning/due` + `/selection/next` | L（3–5d） |
| N-7 | 第十部分-7（RD 2673）阶段测评与模拟考试（仅 A/B） | 组卷、限时、独立作答强约束 | 无测评模型；无"仅 A/B"可配置入口；"独立作答证据"靠用户手选（B-11） | ❌ | 第 7 步完全缺失 | `BE assessment` | XL（>5d） |
| N-8 | 第十部分-8（RD 2674）更新认知状态与错题销号 | 测评后更新状态、错题销号 | 状态更新链路完整（`BE attempts/service.py` + Beta 后验）；**销号不存在**（C-10） | 🟡 | 一半有 | `BE questions/attempts`（销号状态机） | M（1–2d） |
| N-9 | 第十部分-9（RD 2675）动态重排下一阶段计划（用户确认） | 按最新状态重排任务，重要调整需确认 | `postpone` + `load_renegotiation_required`（`BE planning/api.py:296-312`）、容量重分配（`:342`）；**无"按新状态自动重排"逻辑**，无确认流 | 🟡 | 有零件没装配 | `BE planning` + `modules/inbox` | L（3–5d） |
| N-10 | 第十部分（RD 2677-2679）测评报告八项内容 | 得分率/覆盖度/题型表现/能力映射/错误归因/时间分配/稳定性/测量置信度 | 八项都无产出接口与页面；可复用素材：`attempt_events`（时间/对错/错误类型）、`knowledge_states`（不确定性） | ❌ | 报告不存在 | `BE assessment/report` + `modules/growth` | XL（>5d） |

### 2.11 第十一部分 大学项目与实践系统（RD 2683-2694，V2）

| # | 需求（章节/行） | 期望行为 | 现状 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| O-1 | 第十一部分（RD 2689）项目规划与技术路线 | 项目实体 + 技术路线 | `projects` 表**不存在**（`docs/VERIFICATION.md:265`；RD 2788 列为 V2） | 🅿️ | V2 | V2 `BE projects` | — |
| O-2 | 第十一部分（RD 2689）里程碑与任务拆解 | 里程碑 + 任务 | `project_milestones` 表不存在 | 🅿️ | V2 | V2 | — |
| O-3 | 第十一部分（RD 2689）项目知识图谱关联 | 项目 ↔ 知识点 | 无 | 🅿️ | V2 | V2 | — |
| O-4 | 第十一部分（RD 2690）AI 项目导师（不代写整包作业） | 架构评审与思路引导 | `tutor` 可复用（L4 门禁 `max_hint_level≥4` 已对 college/adult 开放）；无项目上下文提示词 | 🅿️ | V2（可复用 tutor 骨架，成本低） | V2 | — |
| O-5 | 第十一部分（RD 2690）实践过程记录与成果管理 | 过程/成果 | 无 | 🅿️ | V2 | V2 | — |
| O-6 | 第十一部分（RD 2690）综合能力评估与项目复盘 | 复盘与能力评估 | 无 | 🅿️ | V2 | V2 | — |
| O-7 | 第十一部分（RD 2694）E6 证据接入能力画像 | E6 独立标注，不折算笔试分数 | `E6` 证据类型与六档权重已实现（`FE modules/practice/evidence.ts:15-43`、`BE attempts/evidence.py`），客观 0.85 / 主观 0.60 分档有明确规则；但无项目实体承载 | 🅿️ | 记账通道有，业务实体无（V2 补齐） | V2 | — |

### 2.12 明确不做（⛔）

| # | 出处 | 明确不做的事 | 代码现状（未做=正确） |
|---|---|---|---|
| P-1 | 9.2（RD 2645-2647） | 反事实分析与因果归因（V3 远期，建议永久搁置） | 无任何因果推断代码 |
| P-2 | 1.2（RD 177） | 健康感知、生活管理 | 无相关模块 |
| P-3 | 部署前提 3（RD 25-32） | 本地部署任何 AI 模型（LLM/embedding/OCR/视觉/GPU） | `docs/VERIFICATION.md` 离线隔离门禁 ✅（`offline` 隔离检查） |
| P-4 | 1.2（RD 171-172, RD 21-22） | SaaS 级多租户基础设施 | 单库多 schema + `space_id` 隔离 |
| P-5 | 15 章（RD 3285-3286） | pyBKT / EduCDM / IRT / Bandit / FSRS 个人参数上线 | 只在 `evaluation` 离线模块与 `offline/` 脚本；V1 不写生产链路 ✅ |
| P-6 | 12.1（RD 2732-2735） | 自研 LLM 网关 / Key 管理 | 只有 `LLMClient` 薄客户端 + `space_llm_config` ✅ |

---

## 3. 前端差距（专章）

### 3.1 现有页面清单（实测，共 8 个路由）

| 路由 | 文件 | 功能 | 后端调用 |
|---|---|---|---|
| `/login` | `FE modules/auth/LoginPage.tsx` | 登录（含开发者登录） | `POST /identity/auth/login` |
| `/register` | `FE modules/auth/RegisterPage.tsx` | 注册 | `POST /identity/auth/register` |
| `/logout` | `FE modules/auth/LogoutPage.tsx` | 登出 | 无 |
| `/dashboard` | `FE modules/dashboard/DashboardPage.tsx` | 今日任务 + 配额 + 知识点掌握度 | `GET /planning/tasks/today`、`/capacity/today`、`/attempts/states/knowledge` |
| `/questions` | `FE modules/questions/QuestionListPage.tsx` | 题库列表（关键词 + 范围） | `GET /questions/` |
| `/questions/:questionId` | `FE modules/questions/QuestionDetailPage.tsx` | 题目详情 | `GET /questions/{id}` |
| `/practice` | `FE modules/practice/PracticePage.tsx` | 选题 + 作答 + 证据提交 | `GET /questions/`、`GET /questions/{id}`、`POST /attempts`、`GET /attempts/states/knowledge` |
| `/settings` | `FE modules/settings/SettingsPage.tsx` | AI 接入配置（模型/别名/温度） | `GET/PUT /tutor/llm/config`、`GET /tutor/llm/models` |

> 另有 `*` 404（`FE kernel/ui/NotFoundPage.tsx`）、`SpaceRequired`（无 space 时兜底）、`Layout`（侧栏 + 空间切换下拉）。**侧栏导航只有 4 项**：今日任务/题库/练习/设置（`nav.order` = 10/20/30/90）。

### 3.2 六大系统 × 页面矩阵

| 页面域 | 工作台 | 导师 | 题库/错题 | 测评/画像 | 目标规划 | 知识库 | 现状 |
|---|:--:|:--:|:--:|:--:|:--:|:--:|---|
| 工作台聚合页 | ✅ | — | — | — | — | — | `/dashboard`（缺目标/待复习/错题/建议） |
| 导师对话页 | — | ❌ | — | — | — | — | 无 |
| 题库列表/详情 | — | — | ✅ | — | — | — | `/questions`（缺 6 个筛选维度、缺加入错题本） |
| 题目录入/导入页 | — | — | ❌ | — | — | — | 无（MVP 阻塞项） |
| 导入进度/待确认纠错页 | — | — | ❌ | — | — | ❌ | 无（两个域共用） |
| 错题本页 | — | — | ❌ | — | — | — | 无 |
| 管理员审核页 | — | — | ❌ | — | — | — | 无 |
| 测评/诊断页 | — | — | — | ❌ | — | — | 无 |
| 测评报告页 | — | — | — | ❌ | — | — | 无 |
| 能力画像页 | — | — | — | ❌ | — | — | 无 |
| 目标/计划/任务页 | — | — | — | — | ❌ | — | 无 |
| 知识库文档/检索页 | — | — | — | — | — | ❌ | 无 |
| 知识图谱页 | — | — | — | — | — | ❌ | 无 |
| 学习报告（日/周/月）页 | ❌ | — | — | ❌ | — | — | 无 |
| 空间管理/邀请页 | — | — | — | — | ❌(空间) | — | 无（只有切换下拉） |
| 设置页 | — | ✅(LLM) | — | — | — | — | `/settings`（仅 AI 配置，无 space 策略设置） |
| 认证页 | — | — | — | — | — | — | `/login`、`/register` |

**覆盖率**：六大系统共需要 15 类页面（上表去掉"设置页/认证页"两行非六大系统项），当前只有 **1 类完整**（题库列表/详情）、**1 类部分完整**（工作台聚合页，5 条信息要求只覆盖 1 条）。完整率 ≈ **1/15 ≈ 7%**，含部分为 **2/15 ≈ 13%**。

### 3.3 缺失页面逐项：路由 / 所需接口 / 后端是否已有

> "后端"列：**有** = 现成端点可直连；**部分** = 端点有但缺关键能力（生产者/字段/语义）；**缺** = 需要新建模块。

| # | 页面 | 建议路由 | 所需接口 | 后端 | 备注 |
|---|---|---|---|---|---|
| 1 | 导师对话 | `/tutor`、`/tutor/:sessionId` | `POST /tutor/sessions`、`GET/POST /sessions/{id}`、`/turn`、`/hint/accept`、`/hint/decline`、`/pause`、`/solution`、`/progress`、`/rubric` | **有**（`BE tutor/api.py:320-446`） | 前端 0 行，纯新建页面即可闭环 L0–L3 |
| 2 | 目标/计划/任务 | `/planning/goals`、`/planning/plans`、`/planning/tasks` | `/planning/goals`(GET/POST/PATCH/archive)、`/plans`、`/tasks`、`/tasks/today`、`/tasks/{id}/complete`、`/postpone`、`/capacity/today` | **有**（`BE planning/api.py:137-370`） | 唯一缺口是"AI 拆解/可行性"（E-2/E-3） |
| 3 | 知识库导入 | `/knowledge/import` | `POST /ingestion/documents`、`GET /documents`、`POST /documents/{id}/parse` | **有**（`BE ingestion/api.py:209-296`） | 真实解析通道全是 `enabled:false` |
| 4 | 解析进度 | `/knowledge/tasks`、`/knowledge/tasks/:id` | `GET /ingestion/parse-tasks`、`/parse-tasks/{id}`、`POST /parse-tasks/{id}/retry` | **有**（`:299-352`） | 轮询即可，无需 WebSocket |
| 5 | 待确认纠错 | `/inbox`、`/inbox/:id` | `GET /platform/confirmations`、`POST /confirmations`、`/accept`、`/reject` | **部分**（`BE platform/api.py:237-310`） | 队列有，"解析→待确认"生产者缺（C-8） |
| 6 | 错题本 | `/wrongbook` | `GET /questions/my/set?kind=wrong`、`POST/DELETE /my/set`、`GET /attempts?knowledge_point_id=` | **部分**（`BE questions/api.py:322-359`） | 缺自动收录与销号语义 |
| 7 | 管理员审核 | `/admin/review` | `GET /questions/admin/review-queue`、`POST /contributions/{id}/review`、`GET /{id}/review-events`、`GET /{id}/versions` | **有**（`BE questions/api.py:274-443`） | 需 `platform_admin` 角色门（后端已有 `is_admin` 校验） |
| 8 | 空间管理/邀请 | `/spaces`、`/spaces/:id/members` | `GET /identity/spaces`、`GET/PATCH /spaces/{id}`、`GET /members`、`POST /invite`、`POST /invitations/accept`、`DELETE /members/{uid}` | **有**（`BE identity/api.py:126-255`） | 邀请 token 的落地页（`/invite?token=`）需一并做 |
| 9 | 测评/诊断 | `/assessment/diagnose`、`/assessment/:id` | 无 | **缺** | 需新建 `BE assessment`：组卷、会话、停诊、判分 |
| 10 | 测评报告 | `/assessment/:id/report` | 无 | **缺** | 同上；可复用 `GET /attempts` 做证据下钻 |
| 11 | 能力画像 | `/profile` | `GET /attempts/states/knowledge`、`/states/capability`、`GET /knowledge/capabilities`、`GET /attempts/weights` | **部分**（`BE attempts/api.py:268,336,405`） | 能力状态为空壳（D-4） |
| 12 | 学习报告（日/周/月） | `/growth`、`/growth/week`、`/growth/month` | `GET /platform/growth/snapshots`、`POST /growth/snapshots/rebuild` | **缺**（返回 `not_implemented`） | 需新建聚合（M-1..M-8） |
| 13 | 知识图谱 | `/graph` | `GET /knowledge/nodes`、`GET /knowledge/edges`、`POST /graph/import`、`GET /graph/stats`、`POST /knowledge/capabilities`、`/capabilities/links` | **有**（`BE knowledge/api.py:104-384`） | 缺 `space_graph_overrides` API（K-5） |
| 14 | 设置（space 策略） | 扩展 `/settings` | `GET/PUT /platform/config/{section}`（`tutor`/`capacity`/`aqse`/`mastery_mapping`） | **有**（`BE platform/api.py:188-231`，需 admin） | 现设置页只接 `/tutor/llm/*`；导师上限/解析策略只能改库 |

### 3.4 现有页面的能力缺口（不是"缺页面"，是"页面不够用"）

| 页面 | 缺口 | 证据 | 影响 |
|---|---|---|---|
| `DashboardPage` | 只有任务/配额/掌握度三类卡片；无目标、无待复习、无错题、无建议、无阶段测评 | `DashboardPage.tsx:34-37`（只 3 个请求） | 六大系统 A 的 5 条信息要求只满足 1 条 |
| `DashboardPage` | 平均掌握度把"无证据知识点"混进分母 | `:49-52` 注释自认"含无证据知识点"；`:115` | 与 9.1 硬要求（区分样本不足）冲突 |
| `QuestionListPage` | 只支持关键词 + 范围；无学科/学段/知识点/题型/质量/难度筛选；无"加入错题本/收藏"；无导入入口；无空库引导到录入页 | `:31-40`、`:84-97`；`:137` 文案"可以先用后端导入接口"（说明产品自己知道没入口） | 题库不可运营，公共题库无法增长 |
| `QuestionDetailPage` | 只读；无"加入错题本"、无"发起导师会话"、无我的作答历史、无版本历史 | `QuestionDetailPage.tsx:59-62,88` | 用户看到一个知识点标签但无法行动 |
| `PracticePage` | ①选题器只取"最近 10 题"（`listPracticeQuestions(10)`），不接调度/复习/知识点；②证据类型与提示等级**由用户手选**（`:214-223`）；③`is_retest` 恒 false → E4 路径不可达；④`judge.ts` 只做文本比对，主观题靠自评；⑤不传 `step_records`/`expected_duration_ms`（`:281-291`）→ ProgressDetector 条件 2/3 失效 | 见左 | 证据链可信度与"测评驱动"都受影响 |
| `SettingsPage` | 只有 LLM 配置（`getAiConfig:110`、`listModels:115`、`saveAiConfig:159`）；无 `tutor`/`capacity`/`aqse`/`mastery_mapping` 段；无 space 成员/邀请 | `FE modules/settings/SettingsPage.tsx:110-159` | 产品策略（导师上限、解析策略、容量）只能改数据库 |
| `Layout` | 空间切换是下拉（`:88-103`），无"创建空间/成员/邀请/退出"入口 | `Layout.tsx:46-57,88-103` | 多空间用户无法自助管理 |
| 全局 | 无 IndexedDB 弱网作答缓存与断网重传（RD 2708 明示 V1 要求）；`localStorage` 只存 token（`FE kernel/api/session.ts:29`） | `grep indexedDB` 0 命中；`public/sw.js:36-41` 明确不缓存 `/api/` | 手机弱网场景直接失败，PWA 价值折半 |
| 全局 | 无相机/相册入口 | grep `capture` 与 `getUserMedia` 均 0 命中 | 2.1-C 的"手机拍照拍题"完全缺 |

---

## 4. 优先级建议

### 4.1 P0：阻塞闭环（不做就没有"V1 端到端闭环"）

> 判据：1.2 的 MVP 端到端闭环（RD 185-187）+ 第十部分主路径 1–9 步里"没有替代路径"的环节。

| 序 | 缺口 | 条目 | 为什么阻塞 | 人日 |
|---|---|---|---|---:|
| 1 | **题目录入/导入页** | C-3、C-4 | 闭环第一步"题目录入"无入口，题库空了产品无法自举（现在只能 curl） | 3 |
| 2 | **导师对话页** | B-1（含 B-4/B-5/B-9 一并落地） | 六大系统 B 是"V1 核心交互"，且是唯一 LLM 出口；没有它，tutor 模块 100% 沉没成本 | 10 |
| 3 | **目标/计划/任务页** | E-8（含 A-2、E-1/E-3/E-4） | 六大系统 E 是"V1 核心闭环"；"计划→每日任务"这条链现在断在 UI | 5 |
| 4 | **错题本（含自动收录 + 销号）** | C-9、C-10、N-8（销号部分） | 闭环的"错题→复测→销号"是 16.5 全部指标的分母；没有它 9.1 的销号率永远算不出 | 6 |
| 5 | **练习页接调度** | A-3、C-12、C-16、N-6 | 现在练习是"随机 10 题"，等于 MVP 的"生成下一批任务（固定间隔 + 容量账本）"没有消费端 | 4 |
| 6 | **测评/诊断最小闭环** | D-1、N-3、N-4（+ A-5） | 第十部分是"V1 首期优先闭环"；没有诊断=没有起点画像 | 12 |
| 7 | **学习报告（周报最小版）** | M-1、M-2、M-12、A-6 | 闭环最后一步"展示变化与依据"；现在只有单题作答前后的掌握度变化 | 6 |

**P0 小计 ≈ 46 人日**（若把第 6 项压到"诊断+薄弱点报告"最小版，可降到 ≈ 38）。

### 4.2 P1：影响体验（能用但难用，或产品价值无法体现）

| 序 | 缺口 | 条目 | 说明 | 人日 |
|---|---|---|---|---:|
| 8 | 题库筛选与运营能力 | C-1、C-14、C-15、C-16 | 6 个筛选维度 + 审核页 + 版本历史；决定题库能否长大 | 6 |
| 9 | 知识库导入 + 解析进度 + 溯源 | F-1、F-3、F-4、F-5、C-5、C-6、C-7 | 五个页面能力合一（共用 ingestion 模块） | 12 |
| 10 | 待确认队列与纠错闭环 | C-8、E-7、N-5 | "AI 变更/解析结果必须人工确认"是项目书反复强调的权责分离机制 | 7 |
| 11 | 空间管理/邀请页 | 新页面 #8 | 后端全有，纯前端；多用户场景必需 | 2.5 |
| 12 | 能力画像页 + 能力测评 | D-4、D-8 | "理解用户/诊断问题"两条核心价值的展示面 | 6 |
| 13 | 证据链可信化 | B-3、B-11、J-5 | 让 `hint_level_used`/`step_records`/`expected_duration_ms` 由系统产生而不是用户自报 | 4 |
| 14 | 图库浏览与维护 | F-6、K-5、K-6 | 管理员维护先修关系；也是 V2 图谱推理的前置 | 6 |
| 15 | 知识库↔图谱关联 | F-7、J-2、J-3、J-4、J-6 | UQFP 补齐 + 桥接，决定 RAG/讲解质量 | 8 |
| 16 | 训练模式（知识训练入口 + 能力训练起步） | L-1、L-2 | 3.5 的三种模式只实现了"能选题" | 5 |
| 17 | 题目题型验证器 | I-3 | 3.2 "按题型证据审核"的实体 | 4 |
| 18 | 学段/学科/教材元数据 | H-2、H-3、H-4、K-1 | 多学段多学科真正可运营 | 4 |
| 19 | 设置页扩展到 space 策略 | 3.3 #14 | 导师上限/解析策略可视化 | 2 |
| 20 | PWA 弱网作答（IndexedDB 队列）+ 拍题 | 3.4 全局两条 | 12.1 明示 V1 要求；移动端体验分水岭 | 8 |

**P1 小计 ≈ 74 人日**。

### 4.3 P2：可延后（不阻塞 V1 验收，但会削弱"完整骨架"的说服力）

| 缺口 | 条目 | 理由 |
|---|---|---|
| 干预对照实验 | B-10 | 项目书自己写"可行性试验在阶段 3"，且需 ≥8 名用户；先能把 L0–L3 用起来再说 |
| 主动介入策略扩展 | B-14 | 只有"无进展"一条也能跑 |
| 相似题/变式题 | C-11 | 可用"同知识点另一题"近似 |
| 综合应用训练/模拟套卷 | L-3、D-5、N-7、N-10 | 依赖 assessment 成熟；N-7/N-10 是 XL，建议 P0 的诊断先跑通再扩 |
| 月/学期报告与能力趋势 | M-5..M-8 | 需要 ≥1 个月真实数据才有意义 |
| 目标结案/多目标协调 | E-5、E-6 | 单目标用户不痛 |
| 知识库结构化抽取 | F-2 | XL 且依赖解析通道；先用切片检索 |
| 年/多年、V2 全部 | M-9、G-1..G-9、O-1..O-7 | 项目书明示 V2+ |

**P2 小计 ≈ 40–50 人日**（不含 V2）。

### 4.4 推荐实现顺序（含依赖）

```
第 1 波（2–3 周，打通"能用"）
  ① 题目录入/导入页 (C-3,C-4)         ← 无依赖，最小成本换自举能力
  ② 目标/计划/任务页 (E-8,A-2)        ← 依赖 ①的目标树（可并行）
  ③ 练习页接 /planning/due + /selection/next (A-3,C-12,C-16)
  ④ 错题自动收录 + 错题本页 + 销号 (C-9,C-10,N-8)

第 2 波（3–4 周，打通"AI"）
  ⑤ 导师对话页 (B-1) + 证据联动 (B-11) + 提示上限配置入口
  ⑥ 练习页改为"会话驱动证据"（去掉用户手选 evidence_type）
  ⑦ 待确认队列页 (C-8 的一半：先接 plan_change / 手工创建)

第 3 波（4–6 周，打通"测评"）
  ⑧ BE assessment 最小版：诊断会话 + 停诊 + 薄弱点报告 (D-1,N-3,N-4)
  ⑨ 测评报告页 + 证据下钻 (N-10 子集, M-11)
  ⑩ BE growth 周报聚合 + 报告页 + 工作台洞察卡 (M-1,M-2,M-12,A-6)

第 4 波（并行，3–5 周，运营面）
  ⑪ 题库筛选 + 管理员审核页 (C-1,C-14,C-15)
  ⑫ 知识库导入 + 进度页 + 溯源 (F-1,F-3,F-4,F-5,C-5..C-7)
  ⑬ 空间管理/邀请页
  ⑭ 能力画像页 + UQFP 补齐 (D-4,D-8,J-*)

第 5 波（V1 收尾）
  ⑮ 能力训练/模拟套卷、题型验证器、图谱页、PWA 弱网与拍题
```

**关键路径**：① → ③ → ⑤ → ⑧ → ⑨ → ⑩。这条链走通 ≈ **40 人日 / 单人可以 2 个月交付**，走通后 V1 的"考试测评驱动闭环"才算有实体。

### 4.5 人日汇总

| 分组 | 建议行数 | 覆盖缺口条目 | 人日 |
|---|---:|---:|---:|
| P0 阻塞闭环 | 7（含合并） | ≈ 22 | ≈ 46 |
| P1 影响体验 | 13 | ≈ 33 | ≈ 74 |
| P2 可延后 | 8 | ≈ 17 | ≈ 45 |
| 未单列（3.1/3.2/3.3/3.4/3.5 的字段与规则类：H-2..H-4、I-3、J-2..J-6、K-1/K-4/K-5、L-1/L-2） | — | 14 | 随对应页面顺带完成，已含在上述条目里 |
| **合计** | **28** | **86** | **≈ 165**（与 1.2 节的 160–190 区间一致；逐条中位数相加为 242，差额来自共享基座去重） |

---

## 5. 待确认项（不猜，留档）

| # | 待确认 | 为什么重要 |
|---|---|---|
| Q-1 | `vocational`（职业）`tutor.max_hint_level=2`，与 RD 241 "L4 仅大学/职业 space 开放"矛盾——是产品有意（职业不放 L4）还是配置遗漏？ | 直接影响 B-8 的判定（现记 🟡） |
| Q-2 | `knowledge_nodes.node_type` 是否真的枚举了七类（概念/定理/公式/技能/方法/案例/章节）？ | 影响 K-1（现记 🟡） |
| Q-3 | `GET /knowledge/nodes` 是否应用 `space_graph_overrides` 裁剪？（表在、API 无） | 影响 K-5（现记 🟡） |
| Q-4 | `questions` 的"章节"是否就以 `knowledge_point_ids` 表达，不再单独建章节字段？ | 影响 J-1（现记 ✅）与 3.1 的教材版本方案 |
| Q-5 | "错题销号"的产品定义：复测通过即销号？还是需连续 N 次 E4 通过？ | 影响 C-10/N-8 的状态机设计 |
| Q-6 | 测评模块是否确定新建 `assessment` 还是扩 `attempts`？ | 影响 D-1/N-3/N-7 的落点与工作量（XL 估算基于"新建模块"） |
| Q-7 | 前端是否有既定设计稿/组件库？（现为手写 CSS + kernel UI 原子件） | 影响所有前端页面的工作量估算（当前按"复用现有 `.card/.btn/.badge` 风格"估） |

---

## 6. 附录：本次核对用到的关键证据

| 结论 | 证据位置 |
|---|---|
| 前端只有 5 个模块 | `FE kernel/modules/registry.ts:246-249`；`frontend/src/modules/` 目录 |
| 导航只有 4 项 | 各 `FE modules/*/index.ts` 的 `nav.order`（10/20/30/90） |
| 前端只调 15 个端点 | `docs/audits/frontend.md:153-176`（本轮 grep 复核一致） |
| 导师 8 个会话端点存在 | `BE tutor/api.py:320-446` |
| L0–L4 纯函数状态机 | `BE tutor/ladder.py:108-355` |
| ProgressDetector 三条件 | `BE tutor/progress.py:144`；`BE tutor/contracts.py:105-113` |
| rubric 双条件 | `BE tutor/rubric.py:112`；`BE tutor/contracts.py:135-143` |
| solution_view 三策略 + E3 | `BE tutor/service.py:787-830`；`BE attempts/evidence.py:90` |
| 规划全套端点 | `BE planning/api.py:137-370,414-521` |
| 容量账本 / prereq_gap | `BE planning/capacity.py:115`；`BE planning/scheduler.py:137` |
| 题目质量分级规则 | `BE questions/quality.py:76-121` |
| 个人题集（错题/收藏/笔记） | `BE questions/models.py:43`；`BE questions/api.py:322-359` |
| 管理员审核链 | `BE questions/api.py:274-443` |
| 导入/解析端点 | `BE ingestion/api.py:209-405` |
| 解析通道全关 | `config/defaults.json` → `parse_providers.*.enabled=false` |
| 待确认队列无生产者（除工具） | `BE platform/confirmations.py:29`；唯一 `create` 调用在 `BE platform/tool_executor.py:571` |
| 成长快照是空壳 | `BE platform/growth.py:21-25,63-73` |
| 能力状态空壳 | `BE attempts/api.py:336-347`（docstring 自认） |
| 无停诊规则 | grep `stop` / `停诊` 在 `backend/app` 0 命中 |
| 无 assessment/exam 模块 | `backend/app/modules/` 目录；grep `exam` / `assessment` 只命中成本类目与选择器质量门 |
| 无 IndexedDB / 相机 | `backend`/`frontend` grep 0 命中；`public/sw.js:36-41` |
| PWA 只缓存静态 | `frontend/public/sw.js:43-83` |
| space 设置按学段播种 | `BE identity/service.py:751-790`；`config/defaults.json` → `stage_profiles` |
| 跨模块依赖合规（反例已排除） | `BE attempts/service.py:86` 按契约 import `QuestionBankService`，未直读 `questions` 表 |
| 表不存在 | `projects`/`project_milestones`/`user_memory_facts`（`docs/VERIFICATION.md:265`） |