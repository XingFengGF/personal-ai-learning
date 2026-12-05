# 产品/前端符合性核查（项目书第 2、3、9.1、10、11 章）

> 核查方式：**只读**。不改代码 / 测试 / 其他文档，不启服务，不联网。
> 核查基准：2026-12-05 工作树（`frontend/dist` 构建产物时间戳 `2026-12-05 14:31`，即 Wave2 之后；**15:22 又重建过一次以纳入 `diagnosis` 模块**，见 P0-3 的状态更新）。
> 条目清单来源：`docs/gap/product-ui.md` §2 明细表（127 条），**逐条重新核验**，不沿用其结论。
> 项目书：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`（3767 行）。
>
> 证据分级（本文件只用前三级，第四级仅作参考、不单独支撑结论）：
>
> 1. **运行时实证**：`create_app().openapi()` 导出的路由表、`pytest --collect-only`、构建产物 grep；
> 2. **源码**：`backend/app/modules/**`、`frontend/src/modules/**`（带文件:行号）；
> 3. **测试**：`backend/tests/modules/test_*.py` 的用例数与断言目标；
> 4. 文档自述（`docs/GAP_ANALYSIS.md`、`docs/VERIFICATION.md`）——**仅用于对比，不作为“已实现”的依据**。
>
> 状态：`✅ 已实现`（后端 + 数据链路 + 必要入口齐全）｜`🟡 部分`（缺页面/缺接口/缺数据生产者/缺一环）｜`❌ 缺失`｜`🅿️ V2 计划内`｜`⛔ 明确不做`。

---

## 0. 本次实证基线（可复跑）

| # | 命令 | 输出 | 用途 |
|---|---|---|---|
| EV-1 | `backend/.venv/Scripts/python.exe -m pytest --collect-only -q`（cwd=`backend/`） | **1119 tests collected in 0.70s**，exit 0 | 测试存在性；参照 `GAP_ANALYSIS.md:9` 自称 “1101 passed / 1108 collected”，本次 collected 已 +11 |
| EV-2 | `create_app().openapi()` | **162 paths / 192 operations** | 后端可用路由全集；与 `GAP_ANALYSIS.md:9` 的 “162 路径” 一致 |
| EV-3 | `grep` 前端构建产物 `frontend/dist/assets/index-Bu9THdlQ.js`（595708 B） | `/assessment`=23、`/projects`=15、`/tutor`=12、`/sessions/`=8、`/platform/growth`=7、`/planning/goals`=6、`my/set`=5、`/retrieval/search`=3、`/ingestion/documents`=2、`/knowledge/graph/tree`=2、`/platform/confirmations`=2、`/planning/due`=1、`/planning/selection/next`=1、`/hint/accept`=1、`/hint/decline`=1、`/pause`=1、`/solution`=1、`/rubric`=1 | 页面/接口**真的进了 bundle**（非只写源码未构建） |
| EV-4 | 同一 bundle 的**负向 grep** | `/diagnosis`=0、`/wrongbook/stats`=0、`/variants`=0、`/similar`=0、`/validate`=0 | 这些后端能力**前端零调用** |
| EV-5 | 迁移目录 | `initial → 002 → 003 → 004 → 005_wave2_modules`（单 head） | assessment/projects/memory/experiments 的表确实有迁移 |
| EV-6 | 前端模块目录 | **13 个**：admin / assessment / auth / dashboard / graph / library / planning / practice / projects / questions / report / settings / tutor | `product-ui.md:43` “只有 5 个业务模块” 已过期 |
| EV-7 | 前端路由 | `/dashboard`、`/questions`(+`/wrongbook`,`/import`,`/:id`)、`/practice`、`/tutor`(+`/:sessionId`)、`/planning`(+`/goals`,`/plans`,`/tasks`)、`/assessment`(+`/:id`,`/:id/report`)、`/library`(+`/search`)、`/graph`、`/projects`(+`/:id`)、`/report`、`/settings`、`/admin`(+`/review`,`/spaces`) | 六大系统 + 第十部分**均有入口** |

> 说明：本报告**未执行完整 pytest 运行**（只跑 `--collect-only`）。完整套件不在“只读命令”白名单内（会落 SQLite/缓存文件），因此“运行证据”一律止于 collected 级别的存在性证明；“测试通过”属未验证项，见 §5 待确认 Q-1。

---

## 1. 汇总

### 1.1 计数（按章节）

| 章节 / 段 | 条目 | ✅ | 🟡 | ❌ | 🅿️ | ⛔ | 实现率（V1 口径） |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2.1-A 智能学习工作台（RD 219-227） | 7 | 2 | 5 | 0 | 0 | 0 | 28.6% |
| 2.1-B AI 学习导师（RD 229-324） | 14 | 7 | 7 | 0 | 0 | 0 | 50.0% |
| 2.1-C 题库与错题（RD 326-338） | 16 | 8 | 8 | 0 | 0 | 0 | 50.0% |
| 2.1-D 测评与能力画像（RD 340-345） | 8 | 1 | 6 | 0 | 1 | 0 | 14.3%（V1 7 条） |
| 2.1-E 目标与规划（RD 347-352） | 8 | 1 | 7 | 0 | 0 | 0 | 12.5% |
| 2.1-F 个人知识库（RD 354-357） | 7 | 2 | 4 | 1 | 0 | 0 | 28.6% |
| 2.2 长期能力（RD 359-362） | 9 | 1 | 0 | 0 | 8 | 0 | V2 章（G-9 提前落地） |
| 3.1 统一题库（RD 368-377） | 4 | 1 | 3 | 0 | 0 | 0 | 25.0% |
| 3.2 题目质量等级（RD 379-401） | 4 | 3 | 1 | 0 | 0 | 0 | 75.0% |
| 3.3 UQFP（RD 403-421） | 6 | 1 | 5 | 0 | 0 | 0 | 16.7% |
| 3.4 知识图谱/能力图谱（RD 423-456） | 6 | 3 | 2 | 1 | 0 | 0 | 50.0% |
| 3.5 三种训练模式（RD 458-466） | 3 | 0 | 3 | 0 | 0 | 0 | 0% |
| 9.1 成长分析（RD 2617-2643） | 12 | 3 | 4 | 4 | 1 | 0 | 27.3%（V1 11 条） |
| 第十部分 考试测评（RD 2658-2679） | 10 | 1 | 9 | 0 | 0 | 0 | 10.0% |
| 第十一部分 大学项目（RD 2683-2694） | 7 | 2 | 3 | 2 | 0 | 0 | V2 章（提前落地） |
| 明确不做（1.2 / 9.2 / 12.1 / 15 章） | 6 | 0 | 0 | 0 | 0 | 6 | — |
| **合计** | **127** | **36** | **67** | **8** | **10** | **6** | — |

**V1 口径**（剔除 🅿️10、V2 章 2.2 与第十一部分共 16 条中已核的 8 条、⛔6）：
V1 条目 **103**，✅ **33**（**32.0%**），🟡 64，❌ 6，**V1 缺口 70 条（68.0%）**。
全表口径（含 V2 章提前落地项）：✅ 36 / 127（28.3%）。

### 1.2 与 `docs/GAP_ANALYSIS.md` Wave2 说法的对比

`GAP_ANALYSIS.md` 的口径是“345 条总数不扣减，另列 Wave1 ≈45–55 + Wave2 ≈60–80 = 累计 ≈105–135 条已关闭”。按其自身口径，**产品 127 条中应有 ≈86 条缺口被关掉大部分**。逐条复核结果：

| 指标 | product-ui.md（08:19 基线） | 本次复核（14:31 基线） | Δ |
|---|---:|---:|---:|
| V1 条目 | 103 | 103 | 0 |
| ✅ | 17（16.5%） | **33（32.0%）** | **+16** |
| 🟡 | 39 | 64 | +25 |
| ❌ | 47 | **6** | **−41** |
| V1 缺口 | 86 | **70** | **−16** |

**结论：Wave2 的方向是真的，幅度是夸大的。** 结构上：❌ 从 47 降到 6（−41），✅ 从 17 升到 33（+16），🟡 从 39 升到 64（+25）。三项不是简单的一一对应——原 ❌ 里绝大多数落在 🟡（有接口/有页面但差一环），原 🟡 里也有少数升到 ✅（如 C-9 错题自动收录）。但**真正跨过“可验收”门槛的只有 16 条净增**。原因集中在三个系统性缺口（见 §3）：诊断/变式/画像三类后端能力**没有前端入口**（诊断入口已于 2026-12-05 修复，变式/画像仍缺）；真实解析通道与 LLM 网关**仍是 disable 状态**；若干“重要变更确认/低置信度纠错”业务流**仍然没有生产者**。

#### 1.2.1 夸大（文档说已落地，验收不成立）

| # | `GAP_ANALYSIS.md` 的说法 | 反证 | 影响条目 |
|---|---|---|---|
| X-1 | §六 6.1-12 “**assessment 三表 + 7 路由 ✅ 已落地**”，并据此把第 10 章 7 步闭环记为关闭 | **已于 Wave2 修复（2026-12-05）**：`assessment/service.py:186-212` 新增 `is_eligible_grade()` / `eligible_candidates()` 硬过滤 A/B，并补了 `test_formal_assessment_excludes_grade_c` 负例。历史基线：组卷**未硬过滤 C 级题**：`questions/service.py` 的 `list_candidates()` 只有 `order_by(Question.quality_grade.asc())`，无 `WHERE quality_grade IN ('A','B')`；`assessment/service.py:170-196` 的 `select_questions()` 只做 A/B 优先排序。题库小的时候 **C 级题会直接进测评**，与 RD 2673“仅 A/B 级题目”冲突 | D-5、N-7、N-10 |
| X-2 | §六 6.3 “**PWA**（离线作答队列 + 拍题）” | 拍题入口存在（`practice/PhotoCapture.tsx`），但 4 个解析通道全部 `enabled:false, live:false`（`kernel/config/defaults.json:238-336`），解析只能走 `text_passthrough`；`frontend/public/sw.js` 仍**不缓存 `/api/`**。结论：**拍完能上传，解析不出结构化题目** | C-5、C-6、N-2、F-5 |
| X-3 | §六 “**错题本自动收录 / 销号 / 统计 ✅**（销号率可算）” | 收录/销号确在后端（`questions/wrongbook.py:6-15`，22 例测试）；但 `GET /questions/wrongbook/stats` **前端 0 调用**（bundle grep `/wrongbook/stats`=0），growth 报告也不含销号率 → “9.1 的销号率算得出”只在 API 层成立，产品不可见 | C-10、M-7 |
| X-4 | §五 5.2-1 “diagnosis **✅ 已落地**（7 路由，30 例）”，P0-7 记为关闭 | **已于 Wave2 修复（2026-12-05）**：`frontend/src/modules/diagnosis/` 已接入路由，15:22 构建产物 `dist/assets/index-*.js` 含 `diagnosis/sessions`。历史基线：前端**没有诊断页面**（bundle `/diagnosis`=0，模块目录无 diagnosis）。第十部分第 3 步“初始水平诊断”对用户不可达 → P0“闭环”未关闭 | D-1、D-2、N-3、N-4 |
| X-5 | §五 5.2-5 “成长总览 / 报告 ✅ 接口已落地” | **已于 Wave2 修复（2026-12-05）**：`rebuild()` 已落真实快照（rows 由 `POST /growth/snapshots/rebuild` 产生），`top_gains` 改由前后快照对比产出。历史基线：`platform/growth.py:554-566` 的 `rebuild_shell()` **仍返回 `{"status":"not_implemented","created":0}`**；`build_overview()` 里 `"top_gains": []` 硬编码（无快照历史）。故“月/学期掌握状态迁移”“进步对比”不可能产出 | M-5、M-6、M-8、M-10 |
| X-6 | §六 6.3 “**前端 … 空间策略 ✅**” 隐含“空间管理可用” | 空间成员/邀请只在 `/admin/spaces`（需 `platform_admin`），`product-ui.md` 列的 `/spaces`、`/invite?token=` 普通用户入口仍无（`identity/invitations/accept` 有 API 无落地页） | 缺失页面 #8（非 127 条内） |
| X-7 | `GAP_ANALYSIS.md:9` “1101 passed / 1108 collected” | 本次 `--collect-only` = **1119 collected**（+11）。数字随代码漂移，文档未同步；且 collected ≠ passed，两处口径混用 | 全表 |

#### 1.2.2 漏记（实际已实现，文档未记或记在旧状态）

| # | 实际状态 | 证据 | 影响条目 |
|---|---|---|---|
| U-1 | **questions 模块的错题本/导入/详情三页**早已不只是“列表+详情” | `questions/WrongBookPage.tsx`(346 行)、`QuestionImportPage.tsx`(458 行，含**单题表单**)、`QuestionDetailPage.tsx` | C-3、C-4、C-10 |
| U-2 | **变式/相似题、UQFP profile、题型验证器、版本/审核事件** 四组端点已存在但**文档只记“变式·检索 ✅”** | openapi：`GET /questions/{id}/similar`、`/variants`、`POST /variant-for-retest`、`GET/PATCH /{id}/profile`、`POST /{id}/validate`、`GET /{id}/versions`、`/review-events`；`questions/validators.py` 5 个验证器 | C-11、C-15、I-3、J-2..J-6 |
| U-3 | **memory 模块**（`user_memory_facts`）18 例测试 + 3 路由，文档 §六 只写“projects/memory/experiments ✅ 表与 API 有了”，**未记前端为 0** | openapi `/memory/facts`；前端模块目录无 memory | 非 127 条内（2.1 无对应条目） |
| U-4 | **experiments 模块** 9 例测试、块级 `block_key` 分配、双臂 `capped_L1/adaptive_L0L3` | `experiments/models.py:116-146`；但 `docs/experiments/` **目录不存在**（`docs/` 只有 audits/gap/integrations/licenses/runbooks）→ 项目书要求的“预注册文档”仍缺 | B-10 |
| U-5 | **projects 模块** 20 例测试，第十一部分从“V2 无实体”变为“有实体” | `projects/models.py:71-158`、`projects/api.py` 11 路由、`projects/` 前端 2 页 | O-1..O-7 |
| U-6 | **Graph 页**已落地（424 行 + 节点抽屉 + 边权编辑） | `frontend/src/modules/graph/*` | F-6、K-6 |
| U-7 | **planning 的 exams / accountability / load/status / from-state / renegotiate** 5 组新端点 | openapi 对应路径 | N-1、E-4、E-5、N-9 |
| U-8 | **第十一部分 O-7（E6 证据）** 已闭环：里程碑完成写 `project_milestones.evidence` | `projects/api.py` `/milestones/{id}/complete`；`attempts/evidence.py:139-148` E6 0.85/0.60 分档 | O-7 |

---

## 2. 明细表（127 条逐条）

> 列：`条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点`。
> 缩写：`BE`=`backend/app/modules/<模块>/`；`FE`=`frontend/src/modules/<模块>/`；`API`=openapi 中实际存在的路径（前缀 `/api/v1` 省略）；`TEST`=`backend/tests/modules/*.py`（括号内为 `def test_` 计数）。
> 判定纪律：**只有页面没有对应接口调用、只有接口没有页面、只有文件没有测试**，一律不给 ✅。

### 2.1 A. 智能学习工作台（RD 219-227）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| A-1 | 2.1-A（RD 223） | 首页聚合“今日任务”卡片，可点进作答 | `FE dashboard/api.ts:7` `GET /planning/tasks/today`；`FE dashboard/DashboardPage.tsx:34,120-186`；`API GET /planning/tasks/today`；`TEST test_planning.py(70)` | ✅ | 无 |
| A-2 | 2.1-A（RD 223） | 首页显示“长期/阶段目标 + 当前计划 + 进度” | `FE planning/GoalsPage.tsx`、`PlansPage.tsx` 已存在；但 `FE dashboard/api.ts` 仅 3 个 GET（tasks/capacity/states），**不取 goals/plans**；`DashboardPage.tsx:77-117` 三个 StatCard 无目标项 | 🟡 | 目标/计划页有了，**工作台仍不聚合**；5 条信息要求只满足 1 条 |
| A-3 | 2.1-A（RD 224） | 显示“待复习 N / 今日练习剩余 M”，一键开始 | `FE practice/api.ts:107` `GET /planning/due`、`:155` `POST /planning/selection/next`；`PracticePage.tsx:56-96` 三段选题（due→AQSE→兜底）；bundle `/planning/due`=1 | 🟡 | **练习侧已接调度**，工作台仍无“待复习/剩余”计数卡 |
| A-4 | 2.1-A（RD 225） | 显示“错题 X 道待销号”“薄弱知识点 Top3” | `FE questions/WrongBookPage.tsx` 已有；`DashboardPage.tsx:218-239` 仅按 `mastery_prob` 排序显示前 8；`API GET /questions/wrongbook/stats` 前端 0 调用 | 🟡 | 无错题计数、无“薄弱点 Top3”结论式卡片 |
| A-5 | 2.1-A（RD 226） | 阶段测评入口与最近测评结果 | `FE assessment/AssessmentListPage.tsx` + `/assessment/:id/report`；`DashboardPage` 无任何测评分区 | 🟡 | 工作台无测评入口/最近成绩 |
| A-6 | 2.1-A（RD 227） | 今日建议与成长洞察 | `BE platform/growth.py:465-491` `build_suggestions()`（确定性规则）；`FE report/ReportPage.tsx` 六分区；dashboard 只有口径文案 `:243-249` | 🟡 | 洞察只在 `/report`，工作台无建议卡 |
| A-7 | 2.1-A（RD 221） | 工作台只读，不重复业务逻辑 | `DashboardPage.tsx` 仅 3 个 GET、0 写操作；空/错/加载三态齐备（`:128-148,196-216`） | ✅ | 无 |

### 2.2 B. AI 学习导师（RD 229-324）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| B-1 | 2.1-B（RD 231） | 会话页：题干+对话流+提示条+升级询问+暂停+看解析 | `FE tutor/TutorHomePage.tsx`(316)、`TutorSessionPage.tsx`(1104)；`FE tutor/api.ts:116-197` 覆盖 8 个端点；`API POST /tutor/sessions`、`GET /{id}`、`/turn`、`/hint/accept`、`/hint/decline`、`/pause`、`/solution`、`/progress`、`/rubric`；bundle `/sessions/`=8；`TEST test_tutor.py(70)` | ✅ | 无（LLM 未接时为 rule 降级，见 §3 P1-2） |
| B-2 | 2.1-B（RD 235-241） | L0–L4 只由规则决定；L4 单次、完成强制 E3 | `BE tutor/ladder.py`(325 行)；`BE tutor/contracts.py` 策略枚举；`kernel/config/defaults.json:369-412` 五学段 `max_hint_level`；`TEST test_tutor.py(70)` | ✅ | 无 |
| B-3 | 2.1-B（RD 243-250） | 三条件：同 error_type 连续两次 / 无新增步骤 / 超 2× 预计耗时 | `BE tutor/progress.py:102-133,197-233`；`FE TutorSessionPage.tsx:273-299` 已传 `duration_ms`、`expected_duration_ms`、`error_type`；**未传 `step_records`**（该文件 grep=0） | 🟡 | 条件 2（相邻两轮无新增步骤）**永不触发**；条件 3 的 `expected_duration_ms` 来自前端常量而非题目档案（J-5） |
| B-4 | 2.1-B（RD 237-252） | 升级需同意；拒绝后同题不再提示；可暂停 | `FE TutorSessionPage.tsx:334-418`（accept / decline / pause 三个 handler）；`FE tutor/api.ts:145-169`；bundle `/hint/accept`=1、`/hint/decline`=1、`/pause`=1 | ✅ | 无 |
| B-5 | 2.1-B（RD 254-263） | `solution_view` 三策略；看解析即 `viewed_solution_before_answer=true` 且该次 E3 | `BE tutor/service.py`（solution_view 判定 + 事件）；`FE tutor/api.ts:175-179`；`TutorSessionPage.tsx:421+` 看解析按钮；`BE attempts/evidence.py:90-99` 拒绝 E1/E4/E5；`TEST test_tutor.py(70)` | ✅ | 练习页仍保留手工“看过解析”勾选（`PracticePage.tsx:409,460`），与 B-11 同源问题 |
| B-6 | 2.1-B（RD 265-276） | L3 后 rubric 双条件决定“继续追问/直接讲” | `BE tutor/rubric.py:112`；`API POST /tutor/sessions/{id}/rubric`；`FE tutor/api.ts:189-197`；`TEST test_tutor.py(70)` | ✅ | 无（rubric 误判率抽检不在本次范围） |
| B-7 | 2.1-B（RD 240） | L3 完整讲解 + **同类例题**（需标来源/待验证） | `BE tutor/prompts.py:41-45` 仅提示“给出完整讲解与同类例题”；无例题结构化字段、无入库、无来源标注 | 🟡 | 例题只是自由文本，不可结构化校验/入库 |
| B-8 | 2.1-B（RD 241） | L4 仅大学/职业 space 开放，单次生效 | `kernel/config/defaults.json:387-406`：college=4、adult=4、middle=2、high=3、**vocational=2**（且带 `_note:"占位：待产品确认"`）；门禁按 `max_hint_level` 而非学段 | 🟡 | 职业学段被配成 2，与 RD 241 冲突（**待确认 Q-2**）；门禁语义绑配置不绑学段 |
| B-9 | 2.1-B（RD 278-281） | 讲解/变式标来源与待验证；掌握须独立作答认定 | `TutorSessionPage.tsx:89-90` 展示 `reply_source`/`degraded`；`BE tutor/service.py` 回合返回 `e3_required`；变式题无“待验证”标记（B-7 无实体） | 🟡 | 来源/降级可见了；“待验证变式”无处承载 |
| B-10 | 2.1-B（RD 283-324） | 知识点块配对随机分臂、写 assignment、预注册文档 | `BE experiments/models.py:55` 双臂、`:116-146` `uq_experiment_assignments_experiment_user_block`；`API GET/POST /experiments`、`/start`、`/stop`、`/assignments`、`/assignments/me`；`TEST test_experiments.py(9)` | 🟡 | **`docs/experiments/` 不存在**（预注册文档缺）；无前端；tutor 侧未见读取 assignment 决定 policy |
| B-11 | 2.1-B（RD 231-241） | 导师回合的 `hint_level_used` 进 attempt，E2/E3 由系统判定 | `FE PracticePage.tsx:407-409` `autoEvidenceType(source, viewedSolution)`（**已去掉手选证据类型**）；`:457` `hint_level_used: FIXED_HINT_LEVEL`（常量 L0）；`:460` `viewed_solution_before_answer: viewedSolution`（仍是用户勾选） | 🟡 | 证据类型已系统化，但**提示等级仍是前端常量**、解析可见性仍自报；作答未与 tutor 会话绑定 |
| B-12 | 2.1-B（RD 231） | 会话/回合/进度事件可追溯 | `BE tutor/models.py`（`tutor_sessions`/`tutor_turns`/tutor progress events）；`GET /tutor/sessions/{id}/progress`；`TEST test_tutor.py(70)` | ✅ | 无 |
| B-13 | 2.1-B（RD 278-281） | 记成本、预算、熔断、降级 | `BE tutor/billing.py`、`circuit.py`、`llm_client.py`；`API GET /tutor/llm/{cost,calls,health,models}`、`GET/PUT /tutor/llm/config`；`FE settings/api.ts` | ✅ | 网关未接真实实例属部署项（见 §3 P1-2） |
| B-14 | 2.1-B（RD 231） | “判断何时主动介入”不止“无进展”一条 | `BE tutor/progress.py` 只有 no-progress 一条触发路径；无基于掌握度/到期/情绪的介入策略表 | 🟡 | 触发源 1/N |

### 2.3 C. 题库与错题系统（RD 326-338）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| C-1 | 2.1-C（RD 330） | 按章节/知识点/能力/题型/难度/质量筛选 | `API GET /questions/` 支持 scope/stage_tag/subject/knowledge_point_id/quality_grade/status/q；`FE questions/api.ts:19-30` 只发 `q/scope/stage_tag/quality_grade`；`QuestionListPage.tsx:27,35,83-111` 只有**关键词 + 范围**两个控件 | 🟡 | 8 维里前端只暴露 2 维（api 层支持 4 维，UI 未做筛选器） |
| C-2 | 2.1-C（RD 330） | 题干、选项、解析、步骤、质量、版本 | `FE questions/QuestionDetailPage.tsx:59-61,80-88`（options/answer/solution_steps/quality/version 全展示）；`API GET /questions/{id}` | ✅ | 无 |
| C-3 | 2.1-C（RD 332） | 表单录题 | `FE questions/QuestionImportPage.tsx:46,207-260`（单题表单：题干/选项/答案/学科/学段/知识点）；`QuestionImportPage.tsx:186-205` 单题/批量两个 tab；`API POST /questions/import` | ✅ | 单题表单走的是 import 端点（等价落库），非 `POST /questions/` |
| C-4 | 2.1-C（RD 332） | 粘贴/批量导入，幂等去重，逐行报错 | `FE questions/api.ts:119-126` 信封 `{items,idempotency_key}`；`QuestionImportPage.tsx` 批量 JSON tab；`ImportResult{created,duplicate,failed,items[]}`；`TEST test_questions.py(24)` | ✅ | 无（CSV 未做，JSON/粘贴满足“简单导入”） |
| C-5 | 2.1-C（RD 332） | 手机拍照/相册上传拍题 | `FE practice/PhotoCapture.tsx`（`<input capture="environment">`）；`FE practice/photo.ts:4-9,25`（mime 白名单 jpeg/png）；`PracticePage.tsx:209,801`；`API POST /ingestion/documents` | 🟡 | 上传通，但解析通道全关 → 拍完出不了结构化题（§3 P0-1） |
| C-6 | 2.1-C（RD 332） | PDF/Word/图片/扫描试卷导入 | 后端 `ingestion/pipeline.py`(1519 行) 支持 PDF/PNG/JPEG ≤20MB，`TEST test_ingestion_binary.py(15)`；`FE library/LibraryPage.tsx:214` 前端**只放行文本类文件**；`kernel/config/defaults.json:238-336` 4 通道 `enabled:false` | 🟡 | 前端挡住 PDF/Word；真解析降级 |
| C-7 | 2.1-C（RD 338） | 分批、进度追踪、失败重试、卡住自愈 | `FE library/LibraryPage.tsx:88-103`（提交+轮询）、`:159-188`（上传即解析、失败重试）；`useParseTaskPolling.ts`；`API GET /ingestion/parse-tasks`、`POST /{id}/retry`；`ScheduleTaskOut` 含 attempt_count/next_poll_at/last_error；`TEST test_ingestion.py(26)` | ✅ | 无 |
| C-8 | 2.1-C（RD 335-338） | 低置信度 → 统一待确认 → 用户快速改 → 入库 | `BE ingestion/confirmations.py:46` `parse_failure` 入 `pending_confirmations`（幂等 dedupe=task_id）；`FE admin/AdminReviewPage` 可接受/拒绝；`API GET /ingestion/pending`、`GET/POST /platform/confirmations` | 🟡 | **`kind=question_fix` 仍无生产者**（grep 只命中白名单 `platform/contracts.py:39`、`platform/schemas.py:35`）；“解析结果→题级待确认→改字段→入库”这一段仍断 |
| C-9 | 2.1-C（RD 330） | 答错自动进错题本；可收藏/记笔记 | 事件接线完整：`attempts/service.py:944` 发布 `Events.ATTEMPT_RECORDED` → `questions/module.py:48` 订阅 → `questions/wrongbook.py:6-15` 自动收录（唯一约束兜底幂等）；`API GET/POST /questions/my/set`、`DELETE /my/set/{id}`；`FE questions/api.ts:63-88`；`TEST test_wrongbook_sell.py(22)` | ✅ | 无 |
| C-10 | 2.1-C（RD 330） | 错题列表、按知识点/时间筛、复测通过后销号 | `FE questions/WrongBookPage.tsx`（列表/备注/移除/进详情）；`BE wrongbook.py:74` `SELLING_EVIDENCE_TYPES={E4,E5}` 自动销号；`API GET /questions/wrongbook/stats`（含 sold_rate） | 🟡 | 页面**不显示销号状态**、无按知识点/时间筛选、无“去复测”入口；stats 接口前端 0 调用；E4 由练习页 `source==review` 推断，`is_retest` 恒 false（后端 `evidence.py:101` 要求 retest 必带 parent_attempt_id，故不构成真复测） |
| C-11 | 2.1-C（RD 330） | 基于知识点/错误类型给相似题与变式题 | `API GET /questions/{id}/similar`、`GET/POST /questions/{id}/variants`、`POST /{id}/variant-for-retest`；`BE questions/variants.py`(382 行)；`TEST test_variant_vector.py(19)` | 🟡 | 前端 bundle grep `/similar`=0、`/variants`=0 → **产品不可达** |
| C-12 | 2.1-C（RD 330） | 固定间隔到期队列，复习任务带原因 | `API POST /planning/schedule/review`、`GET /planning/due`、`POST /schedule/from-state`；`BE planning/auto_schedule.py`、`state_sync.py`、`scheduler.py`(1024 行)；`FE practice/api.ts:107` 消费；`TEST test_planning.py(70)` | ✅ | 无（“新题/复习题”标签在 UI 有 `practiceSourceLabel`） |
| C-13 | 3.2（RD 379-397） | 未复核 AI/低置信 OCR/争议封顶 C；无独立证据不得 B；用户确认不单独升 B | `BE questions/quality.py`(93 行) 纯函数 6 规则 + `grade_cap`；`API GET /questions/?quality_grade=`；`TEST test_questions.py(24)` | ✅ | 无 |
| C-14 | 2.1-C（RD 330） | 管理员审核队列、逐条 approve/reject、发布公共库 | `FE admin/AdminReviewPage.tsx`(624 行) + `admin/api.ts:65-99`；`API GET /questions/contributions`、`POST /contributions/{id}/review`、`GET /questions/admin/review-queue`；`TEST test_questions.py(24)` | ✅ | 无（页面走 contributions 视图，等价） |
| C-15 | 2.1-C（RD 330） | 详情页可看版本历史与审核记录 | `API GET /questions/{id}/versions`、`/review-events`；`QuestionDetailPage.tsx:88` 仅 `v{n}` 徽标 | 🟡 | 无历史视图（端点未调用） |
| C-16 | 2.1-C（RD 330） | 选知识点 → 专项练习流 | `FE practice/api.ts:32-39` 支持按 `knowledge_point_id` 取题；`:155` `/selection/next` 支持 `knowledge_point_ids`；`PracticePicker` 有 due/AQSE/兜底三段 | 🟡 | **没有“选知识点开始练”的选择器 UI**；能力维度更无入口 |

### 2.4 D. 测评与个人能力画像（RD 340-345）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| D-1 | 2.1-D（RD 342） | 控制题量的诊断会话，输出带不确定性的初始画像 | `BE diagnosis/`（`prior.py` 四档先验、`stop_rules.py:101` `evaluate()`、`selection.py`、`stats.py`，835 行 service）；`API POST /diagnosis/sessions`、`/next-question`、`/answer`、`/stop`、`/verdict`、`/prior-signals`；`TEST test_diagnosis.py(30)` | 🟡 | **前端 0 入口**（bundle `/diagnosis`=0）→ 用户无法发起诊断；**已于 Wave2 修复（2026-12-05）**：诊断模块已并入构建产物（见 P0-3） |
| D-2 | 2.1-D（RD 342） | 节点化诊断 + provisional + 停诊 | 同上；`diagnosis/stop_rules.py` 三档粗分类 + 停诊；`provisional` 贯穿 | 🟡 | 同 D-1：能力在服务层，产品无入口；**已于 Wave2 修复（2026-12-05）**：前端入口已补（见 P0-3） |
| D-3 | 2.1-D（RD 345） | 每知识点：估计值/区间/样本量/更新时间 | `API GET /attempts/states/knowledge`；`BE attempts/schemas.py:222,268` **已有 `estimator_version`**（旧缺口已补）；`DashboardPage.tsx:218-239` 掌握度条+五级徽标+独立证据条数 | ✅ | 无（模型版本已进 DTO） |
| D-4 | 2.1-D（RD 342） | 五层能力维度可测可看 | `API GET/POST /knowledge/capabilities`、`POST /capabilities/links`、`GET /questions/{id}/capabilities`；assessment 报告有 `capability_radar`；但 `GET /attempts/states/capability` 的 docstring 仍写 “**V1 仅建表占位，通常为空**”（`attempts/api.py:336-347`） | 🟡 | 能力状态无估计器、无数据、无独立页面 |
| D-5 | 2.1-D（RD 343） | 按阶段组卷、限时、仅 A/B、严格独立 | `BE assessment/service.py:77-97`（capability=10 题、mock_exam=20 题、默认 90 分钟、evidence E1/E4）、`:434-453` 学段来自 space；`FE assessment/` 三页；`TEST test_assessment.py(30)` | 🟡 | **“仅 A/B”未硬过滤**（见 §3 P0-2：`list_candidates` 只排序不筛选）；**已于 Wave2 修复（2026-12-05）**：`eligible_candidates()` 硬过滤 + 负例测试，历史基线保留；“严格独立作答”无强制入口约束 |
| D-6 | 2.1-D（RD 343） | 综合应用测评（多知识多能力组合任务） | 无对应实体；RD 343 明示 V2 | 🅿️ | V2 |
| D-7 | 2.1-D（RD 343） | 长期能力追踪（趋势与保持率） | `API POST /attempts/states/knowledge/{id}/recompute`；状态按 `as_of` 累积可回放；无趋势聚合接口 | 🟡 | 有明细无趋势；依赖 M-5/M-6 |
| D-8 | 2.1-D（RD 345） | 一页看六维画像 + 样本量 + 不确定性 | 无 `/profile` 页（前端 13 模块无 profile）；碎片承载：`DashboardPage.tsx:218-239`（知识维度）、`AssessmentReportPage.tsx`（雷达） | 🟡 | **画像页不存在**；六维中仅知识维度有真实数据 |

### 2.5 E. 学习目标与规划（RD 347-352）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| E-1 | 2.1-E（RD 349） | 目标树（parent_goal_id）、类型、期限、状态 | `API GET/POST /planning/goals`、`PATCH /{id}`、`POST /{id}/archive`；`FE planning/GoalsPage.tsx:44-87`（类型/优先级/期限/归档）；`TEST test_planning.py(70)` | 🟡 | `parent_goal_id` 只在 `FE planning/types.ts:23,37,49` 声明，**四个页面 0 处使用** → 目标树不可建、不可见 |
| E-2 | 2.1-E（RD 351） | 用户定优先级；AI 分析期限/收益/难度/冲突 | `GoalsPage.tsx:172-176` 优先级 1–5 可填/可改；`BE planning` 无任何 LLM 调用点（全仓 `LLMClient` 只在 `tutor/` 与 `ingestion/`） | 🟡 | “AI 可行性分析”为 0 |
| E-3 | 2.1-E（RD 349） | 目标拆解 → 计划 → 每日任务 | `FE planning/` 四页（Planning/Goals/Plans/Tasks）+ `api.ts:39-159` 全套 CRUD；`API /planning/{goals,plans,tasks}`；`TEST test_planning.py(70)` | 🟡 | 全手工；“AI 拆解/自动生成任务”无 |
| E-4 | 2.1-E（RD 349） | 延期后判断是否需重新协商负荷 | `FE planning/PlanningPage.tsx:111-115` 调 `postponeTask` 并读 `load_renegotiation_required` 提示；`api.ts:139-143`；`API POST /tasks/{id}/postpone`、`/tasks/{id}/renegotiate`；`TEST test_load.py(18)` | 🟡 | 延期与“需重协商”提示已通，但 `/renegotiate` 三选项**无前端调用**（bundle grep renegotiate=0） |
| E-5 | 2.1-E（RD 351） | 多目标争抢时间时给冲突提示与配额分配 | `API GET /planning/load/status`、`POST /capacity/allocate`、`GET /capacity/today`；`BE planning/capacity.py`(376 行)；`TEST test_load.py(18)` | 🟡 | 有“每日总配额”，无“多目标之间怎么分/冲突提示” |
| E-6 | 2.1-E（RD 349） | 到期评估达成度、结案留档、长期维护 | `API POST /planning/goals/{id}/archive`；`GET /planning/accountability`（督促事件）；无达成度计算/结案报告 | 🟡 | “结案”退化为归档 |
| E-7 | 2.1-E（RD 352） | 计划/目标重要变更进待确认队列 | `platform/contracts.py:39` 白名单含 `plan_change`；`API POST /platform/confirmations` 可手工建；planning 模块**从不创建**（grep `create_confirmation` 仅 `platform/api.py:401` 自身与 ingestion） | 🟡 | 队列在，业务流未接 |
| E-8 | 2.1-E（RD 347-352） | 三栏：目标树/计划/今日任务，可拖拽排期 | `FE planning/{PlanningPage,GoalsPage,PlansPage,TasksPage}.tsx` + `routes.tsx`（`/planning`、`/goals`、`/plans`、`/tasks`）；bundle `/planning/goals`=6；`TEST test_planning.py(70)` | ✅ | 无拖拽排期（非必须，交互降级为表单） |

### 2.6 F. 个人知识库（RD 354-357）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| F-1 | 2.1-F（RD 356） | 文档库：上传/列表/详情/删除/按类型筛 | `API GET/POST /ingestion/documents`、`GET /documents/{id}`；`FE library/LibraryPage.tsx:251-396`（上传/列表/状态）；**openapi 中无 `DELETE`/`PATCH /ingestion/documents/{id}`**；`LibraryPage.tsx:42` 自述“后端没有删除接口，因此这里不提供删除” | 🟡 | 不能删、不能改元数据、无按类型筛 |
| F-2 | 2.1-F（RD 356） | 提取章节/概念/公式/定理/方法/例题 | `BE ingestion/chunking.py`(110 行) 只有切块 + `chunk_type`（`latex_heavy`/`heading`/`code`）；无章节树、无概念/公式/定理实体 | ❌ | 知识库=分块文本，不是“知识”；无法与图谱关联 |
| F-3 | 2.1-F（RD 356） | 混合检索（关键词+向量+元数据，RRF） | `API POST /ingestion/retrieval/search`（返回 chunks/routes/cached）；`BE ingestion/retrieval.py`(1051 行)；`FE library/LibrarySearchPage.tsx`；`TEST test_redis_vector.py(20)`、`test_variant_vector.py(19)` | ✅ | 无（PG 真机未验，属部署项） |
| F-4 | 2.1-F（RD 356-357） | 切片可回溯原文件页码+bbox，可展示原图 | chunk 含 `source_page`/`source_bbox`（`ingestion/models.py`）；`LibrarySearchPage.tsx:21,225-231` 展示 `source_page` | 🟡 | **bbox 未渲染、无原图预览**（且无文件下载端点） |
| F-5 | 2.1-C/F（RD 338 / 354） | 上传 → 实时进度 → 结果预览 → 入库 | `FE library/LibraryPage.tsx` + `useParseTaskPolling.ts`（2s 轮询、终态停止、失败重试）；`TEST test_ingestion.py(26)` | ✅ | 无（“结果预览”退化为状态+检索） |
| F-6 | 3.4（RD 443-445） | 图谱浏览/维护：节点树、先修边、空间裁剪、统计 | `FE graph/GraphPage.tsx`(424)+`GraphTree.tsx`+`NodeDrawer.tsx`(287)+`EdgeWeightEditor.tsx`；`API GET /knowledge/graph/{tree,search,stats}`、`POST /graph/edges/{id}/weight`、`POST /graph/import`、`GET /nodes/{id}/{children,prerequisites}`；`TEST test_validators_graph.py(18)` | 🟡 | 浏览/搜索/边权有；**节点/边的增删改无 UI**，空间裁剪（K-5）无 API |
| F-7 | 2.1-F（RD 356） | 切片/文档绑定知识点节点 | `API POST /knowledge/graph/link-chunk`（幂等，同 space）在 `knowledge/api.py`；但 `ingestion/models.py` 的 chunk **无 knowledge_point 字段**（关联存 knowledge 侧）；前端 0 调用 | 🟡 | 桥有了但无入口、无回填；RAG 讲解仍无法按知识点召回 |

### 2.7 2.2 长期能力（RD 359-362）

| 条目 | 需求 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| G-1 | 多智能体动态协作 | 受控多 Agent 编排 | `platform/workflow.py`(834)+`tools.py`+`tool_executor.py`(1010)，3 个生产工具；`TEST test_workflow.py(22)`。RD 177/3285 明示 V2 | 🅿️ | V2（编排基座已在，非多 Agent） |
| G-2 | IRT/MIRT/CDM 校准版 | 深度统计模型 | `BE evaluation/` 只做离线基线；`py-irt/pyBKT` 未装；RD 3285 明示 V1 不上线 | 🅿️ | V2 |
| G-3 | 自适应选题多目标优化 | 学习收益预测 + Bandit | `planning/selector.py`(677)、`ranking.py`(221) 为 AQSE 规则；`TEST test_aqse.py(20)` | 🅿️ | V2（规则版已落地） |
| G-4 | 知识图谱深度推理 | 多跳/迁移推断 | `knowledge/models.py:39-56` 只允许 `prerequisite`/`unknown` | 🅿️ | V2 |
| G-5 | 知识库主动维护 | 自动去重/更新/过期检测 | 无 | 🅿️ | V2 |
| G-6 | 主动知识探索 | 主动发现空白并出题 | 无；V1 明示不设命题 Agent | 🅿️ | V2 |
| G-7 | 长期成长归因 | 跨周期归因 | 9.2 明示首期不做因果归因 | 🅿️ | V2/V3 |
| G-8 | 学习策略优化器 | 讲解/间隔/难度对长期保持的影响 | 9.3 明示 V3 | 🅿️ | V3 |
| G-9 | 大学项目与实践系统 | 见第十一部分 | 见 O-1..O-7；**模块已存在**（`projects/` 后端 11 路由 + 前端 2 页，`TEST test_projects.py(20)`） | ✅ | V2 条目提前落地，细节缺口见 O 组 |

### 2.8 3.1 统一题库（RD 368-377）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| H-1 | 3.1（RD 370） | 公共/空间/AI 生成题三层隔离，跨 space 不可见 | `BE questions/models.py:94-171`（`scope ∈ public/space/personal` + 归属 CheckConstraint + 复合唯一 `(id,stage_tag)`）；`GET /questions/` 默认可见域；`TEST test_questions.py(24)`、`test_read_questions.py(10)` | ✅ | 无（PG 触发器未实测，属部署项） |
| H-2 | 3.1（RD 372） | 支持 5 个学段 | `questions.stage_tag`；`defaults.json:369-412` 五学段 `stage_profiles`；但种子只有 `middle`+`math`（`knowledge/seed.py:36-38`），`vocational`/`adult` 标 `_note: 待产品确认` | 🟡 | 数据模型支持，内容只 1 学段 1 学科 |
| H-3 | 3.1（RD 373） | 支持 11+ 学科 | `questions.models.py:107` `subject` 为自由字符串；无学科枚举/学科管理/按学科统计页 | 🟡 | 无学科维度配置 |
| H-4 | 3.1（RD 374） | 地区/课标/教材版本/大纲/课件可标注可筛 | `questions` 无 `textbook_version`/`region`/`curriculum` 字段（grep=0），仅 `source_ref` 扩展槽与 `QuestionProfile.profile` JSONB | 🟡 | 无法“按人教版八上”筛题；第十部分第 2 步缺元数据支撑 |

### 2.9 3.2 题目质量等级（RD 379-401）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| I-1 | 3.2（RD 381-388） | 仅 A/B 可进高权重画像与正式测评 | `BE questions/quality.py` 6 规则 + `grade_cap`；`planning/selector.py` 质量门；`GET /questions/?quality_grade=`；`TEST test_questions.py(24)` | ✅ | 注意：**assessment 组卷未复用该门**（D-5/N-7 的 🟡 由此而来）；**已于 Wave2 修复（2026-12-05）**：组卷已复用 A/B 硬过滤（见 P0-2） |
| I-2 | 3.2（RD 396-397） | 用户确认不得单独升 B | `quality.py` 无独立证据一律 C（docstring 举例 `{user_confirmed:True} → 'C'`）；`TEST test_questions.py(24)` | ✅ | 无 |
| I-3 | 3.2（RD 390-401） | 六类题型验证器（数学/编程/选择/英语/主观/理论） | `BE questions/validators.py`(760 行)：`MathExpressionValidator`(simple_calc/complex_calc/fill)、`ChoiceValidator`、`TextExact/Normalized`(fill/short_answer)、`RubricManual`(essay/proof/open)；`resolve_validator`/`validate_question`（`:822`）；被 import 流程内联调用（`service.py:856`）+ `API POST /questions/{id}/validate`；`TEST test_validators_graph.py(18)` | 🟡 | **编程类无编译+用例验证器、英语/理论资料核对无实现**；未接 SymPy/Math-Verify（自研等价判断）；前端 0 调用（bundle `/validate`=0） |
| I-4 | 3.2（RD 385,395-396） | 低置信 OCR / 未复核 AI 草稿强制封顶 C | `quality.py` 判定顺序首条返回 C；`grade_cap` 支持来源封顶；`TEST test_questions.py(24)` | ✅ | 无 |

### 2.10 3.3 UQFP（RD 403-421）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| J-1 | 3.3-1（RD 407-408） | ID/来源/学段/学科/章节/题型/题干/答案与解析/版本 | `questions` 表字段齐全（`models.py:91-171`）；`source_ref` 承载来源；版本 `question_versions` | ✅ | “章节”以 `knowledge_point_ids` 近似（Q-3） |
| J-2 | 3.3-2（RD 409-410） | 关联知识点、先修、组合关系、超纲风险 | `QuestionProfile.knowledge_links`（组合）+ `prereq_codes`（先修，`models.py:258-296`）；`question_profiles_uqfp` 表；`API GET/PATCH /questions/{id}/profile` | 🟡 | **超纲风险无字段/无硬约束**；profile 前端 0 调用 |
| J-3 | 3.3-3（RD 411-412） | 通用认知/学科专业/子能力/主辅角色 | `knowledge/capabilities` + `question_capability_links`（`API GET/POST /capabilities`、`POST /capabilities/links`、`GET /questions/{id}/capabilities`）；`TEST test_validators_graph.py(18)` | 🟡 | 有表有 API，**无种子数据、无 UI、attempts 不算能力状态** |
| J-4 | 3.3-4（RD 413-414） | 必要步骤、认知操作、推理链、其他合理解法 | `solution_steps` 列表有；`QuestionProfile.profile` JSONB 可扩展；无认知操作/推理链/多解结构字段 | 🟡 | 4 项里 1 项结构化 |
| J-5 | 3.3-5（RD 415-416） | 预设难度、**统计校准难度**、认知复杂度、适用训练模式、预计耗时、测量可信度 | `questions.difficulty` + `QuestionProfile.difficulty_source`/`validated_by`；无校准难度/认知复杂度/每题预计耗时/测量可信度 | 🟡 | 6 项里 2 项；**“预计耗时”缺失**→ B-3 条件 3 只能用前端常量 |
| J-6 | 3.3-6（RD 417-418） | 等级、标签来源、置信度、审核状态、验证记录、版本、异常标记 | 有 `quality_grade`/`status`/`version`/`source`/`validated_by` + `question_versions`/`question_review_events`；无标签来源枚举、无异常标记 | 🟡 | 7 项里 5 项 |

### 2.11 3.4 知识图谱与能力图谱（RD 423-456）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-1 | 3.4（RD 427） | 节点七类（概念/定理/公式/技能/方法/案例/章节） | `BE knowledge/models.py:64-120` **无 `node_type` 列**（全仓 `node_type` 只出现在 parse/chunking 的文档节点，非知识图谱）；仅 `meta` JSONB 可塞任意键；种子 10 节点（`seed.py:45+`） | ❌ | 七类**未建模、未校验**；无法按类型筛/渲染 |
| K-2 | 3.4（RD 447-456） | 只允许 `prerequisite`/`unknown` | `knowledge/models.py:41,56,133-140` `RELATION_TYPES` + CheckConstraint；`TEST test_validators_graph.py(18)` | ✅ | 无 |
| K-3 | 3.4（RD 432-439） | 能力图谱五层 | `CapabilityDimension` + `layer` 字段 + `GET /knowledge/capabilities?layer=`；`TEST test_knowledge.py(19)` | ✅ | 结构成立；层内无数据（见 D-4） |
| K-4 | 3.4（RD 440） | 表现证据八维（正确率/用时/步骤/错误类型/策略/迁移/稳定性/独立） | `attempt_events` 有 `is_correct`/`duration_ms`/`step_records`/`error_type`/`is_retest`/`evidence_type`（可映射 6 项）；`unstable` 已计算并落列（`attempts/service.py:454-461`） | 🟡 | `unstable` **未进 `/states/knowledge` DTO**；策略与迁移无独立建模 |
| K-5 | 3.4（RD 444-445） | 公共图谱 + 空间裁剪表 | `knowledge/models.py:175-187` `SpaceGraphOverride`（唯一三键）；`knowledge/service.py:862-868` 查询时应用 `OVERRIDE_REMOVE`/`ADD` | 🟡 | **无 overrides CRUD 端点、无 UI** → 空间管理员无法裁剪 |
| K-6 | 3.4（RD 423-445） | 图谱浏览/编辑页面 | `FE graph/` 5 组件（GraphPage 424 行、NodeDrawer 287 行）；bundle `/knowledge/graph/tree`=2；`API /knowledge/graph/{tree,search,stats}` | ✅ | 编辑面仅“边权重”，节点/边 CRUD 未做（K-5 同源） |

### 2.12 3.5 三种训练模式（RD 458-466）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| L-1 | 3.5-1（RD 460） | 知识训练：按学科/章节/知识点巩固（V1 核心） | 后端可按 `subject`/`knowledge_point_id`/`stage_tag` 选题（`GET /questions/`、`POST /selection/next`）；`FE practice/api.ts:32-39` 已消费知识点维度 | 🟡 | **无“训练模式选择器”**；学科/章节入口缺（`subject` 前端未暴露） |
| L-2 | 3.5-2（RD 461-466） | 能力训练：以已掌握知识为载体，按认知操作/推理链/情境复杂度调难度 | `planning/selector.py:69-96` 有 `ability` task profile；`assessment` 有 `capability` 卷型；无认知操作字段（J-4）、无难度调制逻辑 | 🟡 | 有注册位，无载体；“不得超纲伪装能力难度”无代码承载 |
| L-3 | 3.5-3（RD 463-464） | 综合应用训练：多知识多能力组合（V1 模拟套卷起步） | `assessment` `mock_exam`：20 题、限时 90 分钟、多知识点轮转覆盖（`select_questions` 的 `group_ids` 轮转）、交卷判分 | 🟡 | 套卷有；“多能力组合任务”无实体（能力维度空壳） |

### 2.13 9.1 成长分析（RD 2617-2643）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| M-1 | 9.1（RD 2623） | 日/周：任务完成数、学习时长 | `BE platform/growth.py:419-464` `build_overview()`（evidence/tasks/used_minutes/streak）；`API GET /platform/growth/{overview,report}`；`FE report/ReportPage.tsx`；`TEST test_growth.py(12)` | ✅ | 无 |
| M-2 | 9.1（RD 2624） | 独立 vs 辅助作答分开统计 | `growth.py:240-263` `_evidence()` 按 `evidence_type` 分组返回 `by_type`（E1..E6），**数据层可分离**；`ReportPage.tsx:91` 只取 `evidence` 计数，未给“独立/辅助”两组口径 | 🟡 | 有原料，报告未出分离结论 |
| M-3 | 9.1（RD 2625） | 复习完成率与到期积压 | `growth.py:319-362` `_tasks()` 只统计 `planned/done/avg_minutes`；无 review 类型拆分、无到期数/积压曲线 | ❌ | 未实现 |
| M-4 | 9.1（RD 2626） | 当前高频薄弱点及依据 | `growth.py:264-317` `_mastery()` 以 `WEAK_MASTERY_THRESHOLD` + `WEAK_MIN_INDEPENDENT≥2` 产出 `weak_points`；`ReportPage.tsx:94` 展示 | ✅ | 无（依据=掌握概率+独立样本数） |
| M-5 | 9.1（RD 2630） | 掌握状态分布迁移矩阵 | **已于 Wave2 修复（2026-12-05）**（见 §3 P0-5）。历史基线：`growth.py:554-566` `rebuild_shell()` 仍返回 `not_implemented`，`created=0`；`list_snapshots()` 因此恒空；无迁移计算 | ❌ | 无 |
| M-6 | 9.1（RD 2631） | 能力维度变化趋势 | 能力状态为空壳（D-4） | ❌ | 依赖 D-4 |
| M-7 | 9.1（RD 2632） | 独立完成率与错题销号率 | 独立完成率可从 `by_type` 推出；销号率只在 `questions/wrongbook.py:188,509` 的 `GET /questions/wrongbook/stats`，**未进 growth 报告**、前端 0 调用 | 🟡 | 两个比率都没进报告页 |
| M-8 | 9.1（RD 2633） | 学习效率（单位时间掌握增量）与目标达成进度 | `overview` 有 `used_minutes`/`avg_minutes`；无掌握增量、无目标达成度（E-6） | ❌ | 无 |
| M-9 | 9.1（RD 2635-2639） | 年/多年：长期轨迹、保持率、跨学科迁移 | 无；RD 2619 明示“有 12 个月数据再说” | 🅿️ | V2+ |
| M-10 | 9.1（RD 2643） | 显式区分真实进展/波动/样本不足，不得把噪声说成进步 | 弱点是阈值+样本量双条件；`provisional`/`uncertainty` 在 DTO；但报告**无“样本不足/波动”标注位**，`top_gains` 恒空（无“真实进展”判断）；**已于 Wave2 修复（2026-12-05）**：`top_gains` 由快照对比产出（见 P0-5），报告侧标注位另计 | 🟡 | 硬要求未落地为报告语义 |
| M-11 | 9.1（RD 2643） | 每个结论可下钻到作答证据 | 下钻 API 就绪（`GET /attempts?knowledge_point_id=&question_id=&is_retest=`）；`FE report/api.ts` 只有 3 个 growth 调用，**无 attempts 调用** | 🟡 | 无下钻抽屉 |
| M-12 | 9.1（RD 2621-2633） | 日/周/月报告页 | `FE report/ReportPage.tsx`(360) + `routes.tsx`（`/report`）；周期切换 day/week/month；六分区 + snapshots | ✅ | 无（snapshots 恒空是 M-5） |

### 2.14 第十部分 考试与测评驱动入口（RD 2658-2679）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| N-1 | 第十部分-1（RD 2665） | 创建考试目标（目标分数/等级、考试日期、每日可用时间） | `API GET/POST /planning/exams`、`DELETE /exams/{id}`；`planning.models.ExamDate:206-228`（`space,user,subject,exam_date`）；`FE planning/api.ts:168-179`、`PlanningPage.tsx` 倒计时 | 🟡 | **无“目标分数/等级”字段、无“每日可用时间”按目标配置**（`capacity.daily_minutes` 是账本维度） |
| N-2 | 第十部分-2（RD 2666-2667） | 导入考试范围/教材/真题/错题 + 待确认校验 | `FE library/LibraryPage`（上传+解析）；`ingestion/confirmations.py` `parse_failure` 入队；`FE admin/AdminReviewPage` 确认 | 🟡 | 解析通道全关；题级待确认（question_fix）无生产者 |
| N-3 | 第十部分-3（RD 2668） | 初始水平诊断（控题量 + 不确定性） | `diagnosis` 6 路由 + `stop_rules` + `prior` 四档；`TEST test_diagnosis.py(30)` | 🟡 | **无前端**，第 3 步用户不可达；**已于 Wave2 修复（2026-12-05）**：`frontend/src/modules/diagnosis/` 已接入（见 P0-3） |
| N-4 | 第十部分-4（RD 2669） | 薄弱点诊断报告：已证实 vs 样本不足 | `GET /diagnosis/sessions/{id}/verdict`（三档粗分类；`diagnosis/stats.py`）；assessment `weak_points`；`growth` `weak_points`（阈值+样本量） | 🟡 | 无“已证实/样本不足”分组报告页 |
| N-5 | 第十部分-5（RD 2670） | AI 制定训练与复习计划（用户确认负荷） | 容量分配是确定性规则（`planning/capacity.py`）；无 LLM 计划生成；`plan_change` 待确认无生产者（E-7） | 🟡 | “AI 制定”= 不存在的 LLM 调用 |
| N-6 | 第十部分-6（RD 2671-2672） | 知识训练+变式+错题复习+导师渐进，四形态混排 | `practice` 接 `/due` + `/selection/next`（`PracticePage.tsx:56-96`）；tutor 页可用；错题复习走 due；**变式训练未接**（C-11 无 UI） | 🟡 | 四形态里变式缺；“混排”由 AQSE 规则近似 |
| N-7 | 第十部分-7（RD 2673） | 阶段测评与模拟考试（仅 A/B，严格独立） | 同 D-5；`FE assessment` 三页可跑（创建→start→逐题→交卷→报告） | 🟡 | **仅 A/B 未硬过滤**（§3 P0-2）；**已于 Wave2 修复（2026-12-05）**：见 D-5，`eligible_candidates()` 已在组卷前硬过滤；独立作答无强制约束 |
| N-8 | 第十部分-8（RD 2674） | 测评后更新认知状态与错题销号 | `attempts` 证据链 + Beta 后验（`estimator.py`）；`wrongbook.py:74` E4/E5 通过自动删行发 `wrongbook.sold`；`TEST test_wrongbook_sell.py(22)`、`test_attempts.py(56)` | ✅ | 无（销号状态无 UI 展示属 C-10） |
| N-9 | 第十部分-9（RD 2675） | 按最新状态重排任务，重要调整需确认 | `API POST /planning/schedule/from-state`、`/tasks/{id}/renegotiate`、`POST /capacity/allocate`；`TEST test_planning.py(70)` | 🟡 | 重排有；“重要调整需确认”无确认流（E-7） |
| N-10 | 第十部分（RD 2677-2679） | 报告八项：得分率/覆盖度/题型表现/能力映射/错误归因/时间分配/稳定性/测量置信度 | `assessment/schemas.py:142-159` `AssessmentReportOut`：`total_score/max_score/accuracy`（得分率）、`knowledge_changes[]`（覆盖度原料）、`capability_radar[]`（能力映射）、`weak_points[]`、`provisional`+`uncertainty`（置信度）；`FE assessment/AssessmentReportPage.tsx`(380) | 🟡 | **缺：题型表现聚合、错误类型归因、时间分配统计、表现稳定性**（逐题 `duration_ms` 有但无聚合）；`pending_review_count` 未做归因 |

### 2.15 第十一部分 大学项目与实践（RD 2683-2694，V2）

| 条目 | 需求（行号） | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| O-1 | RD 2689 项目规划与技术路线 | 项目实体 + 技术路线 | `projects/models.py:71-116`（`title/description/status/project_type/github_url/started_at/completed_at/project_metadata`）；`API GET/POST /projects`；`FE projects/ProjectsPage.tsx`(371)；`TEST test_projects.py(20)` | 🟡 | **无结构化“技术路线”字段**（仅自由 `project_metadata`） |
| O-2 | RD 2689 里程碑与任务拆解 | 里程碑 + 任务 | `projects/models.py:118-158`（`status/target_date/completed_at/evidence/order_index`）；`API /projects/{id}/milestones` 全套；`FE ProjectDetailPage.tsx`(809) | ✅ | 无 |
| O-3 | RD 2689 项目知识图谱关联 | 项目 ↔ 知识点 | 无：`projects` 模块无任何 knowledge 引用（grep=0）；无关联表/API | ❌ | 未实现 |
| O-4 | RD 2690 AI 项目导师（不代写整包） | 架构评审与思路引导 | `tutor` 可复用（college `max_hint_level=4`），但**无项目上下文提示词/无项目会话入口**（projects 无 LLM 调用点） | ❌ | 未实现（仅“可复用骨架”推论） |
| O-5 | RD 2690 实践过程记录与成果管理 | 过程/成果 | 里程碑 `evidence` JSONB + `github_url`；无过程日志/成果文件管理 | 🟡 | 成果只到“证据 JSON” |
| O-6 | RD 2690 综合能力评估与项目复盘 | 复盘与能力评估 | `API GET /projects/{id}/summary`（进度/完成数/E6 计数/下一里程碑）；无复盘表单/能力评估 | 🟡 | “复盘”未实现 |
| O-7 | RD 2694 E6 证据接入能力画像 | E6 独立标注，不折算笔试分 | `projects/api.py` 里程碑完成写 `evidence`；`attempts/evidence.py:139-148` E6 客观 0.85/主观 0.60；`FE practice/evidence.ts` 六档权重；`TEST test_projects.py(20)` | ✅ | 无（E6 记账通道完整） |

### 2.16 明确不做（⛔）

| 条目 | 出处 | 明确不做的事 | 代码现状 | 状态 |
|---|---|---|---|---|
| P-1 | 9.2（RD 2645-2647） | 反事实/因果归因 | 无因果推断代码 | ⛔ |
| P-2 | 1.2（RD 177） | 健康感知、生活管理 | 无相关模块 | ⛔ |
| P-3 | 部署前提 3（RD 25-32） | 本地部署任何 AI 模型 | `offline/` 隔离门禁 + `TEST test_fsrs_poc.py(53)` 断言生产 import 干净 | ⛔ |
| P-4 | 1.2（RD 171-172, 21-22） | SaaS 级多租户基础设施 | 单库多 schema + `space_id` | ⛔ |
| P-5 | 15 章（RD 3285-3286） | pyBKT/EduCDM/IRT/Bandit/FSRS 个人参数上线 | 仅在 `evaluation`/`offline`；`py-irt` 未进生产依赖 | ⛔ |
| P-6 | 12.1（RD 2732-2735） | 自研 LLM 网关 / Key 管理 | 仅 `tutor/llm_client.py` 薄客户端 + `space_llm_config` | ⛔ |

---

## 3. 宣称已实现但实际不可用（P0 / P1）

> 判据：`GAP_ANALYSIS.md` §五/§六 记为“✅ 已落地”，但按项目书验收标准**用户拿不到结果**或**语义与规格冲突**。每条给反证。

### P0（阻塞 V1 端到端闭环）

| # | 宣称 | 反证 | 影响条目 |
|---|---|---|---|
| **P0-1** | “二进制解析链路 ✅、拍题 ✅、待确认 ✅”（`GAP_ANALYSIS.md` §六 6.1-1/2、6.3） | `kernel/config/defaults.json:238-336` 四个 `parse_providers.*` 全部 `"enabled": false, "live": false`；`LibraryPage.tsx:214` 前端还额外只放行 txt/md/csv/json/yaml/tex/log。→ **拍一张数学题照片，上传成功、解析任务能建、最后只能 `text_passthrough` 降级或失败进 `parse_failure` 待确认**；“拍题→待确认→入库”链路不通 | C-5、C-6、N-2、F-5 |
| **P0-2** | “assessment 三表 + 7 路由 ✅ 已落地”（§六 6.1-12），并据此把第 10 章 7 步闭环算关闭 | **已于 Wave2 修复（2026-12-05）**：`assessment/service.py` 用 `eligible_candidates()` 在组卷前硬过滤 A/B（含负例测试 `test_formal_assessment_excludes_grade_c`）。历史基线：`questions/service.py::list_candidates()` 的 SQL 只有 `order_by(Question.quality_grade.asc())`，**没有** `where(quality_grade.in_(('A','B')))`；`assessment/service.py:170-196` 又是“排序优先”。→ **题库小的时候 C 级题会直接进正式测评**，违反 RD 2673“仅 A/B 级题目”的硬约束。且测试本身也只锁定了“优先”：`tests/modules/test_assessment.py:482` `test_selection_prefers_grade_a` 断言的是排序偏好，**没有任何“C 级必须被排除”的负例**——即测试与需求口径不一致 | D-5、N-7、I-1 的边界 |
| **P0-3** | “diagnosis ✅ 已落地（7 路由 / 30 例），P0-7 关闭”（§五 5.2-1） | **已于 Wave2 修复（2026-12-05）**：`frontend/src/modules/diagnosis/` 已存在并进构建产物（`diagnosis/sessions` 可在 bundle 检出）。历史基线：前端 13 个模块**没有 diagnosis**；构建产物 grep `/diagnosis`=**0**。→ 第十部分第 3 步“初始水平诊断”、第 4 步“薄弱点诊断报告”**用户不可达**；三档粗分类只存在于 API | D-1、D-2、N-3、N-4 |
| **P0-4** | “错题本自动收录/销号/统计 ✅，销号率可算”（§六 6.1-3） | 收录/销号确在（`wrongbook.py:6-15`）；但 ①`GET /questions/wrongbook/stats` 前端 0 调用（bundle=0）；②`WrongBookPage` 无销号状态/无筛选/无复测入口；③练习页把 `source==review` 直接标 E4 但 `is_retest` 恒 false，`parent_attempt_id` 缺失（后端 `evidence.py:101` 只在 `is_retest=True` 时才要求父事件）→ **销号发生了，产品看不出来，也不是“复测”链路** | C-10、M-7、N-8 |
| **P0-5** | “成长总览/报告 ✅ 接口已落地”（§五 5.2-5），§六未再提 | **已于 Wave2 修复（2026-12-05）**：`rebuild()` 写真实快照行，`GET /growth/snapshots` 可读回；`top_gains` 由 `previous_snapshot` + `compute_top_gains` 产出。历史基线：`growth.py:554-566` `rebuild_shell()` 仍 `status:"not_implemented", created:0`；`build_overview()` 的 `top_gains` 硬编码 `[]`。→ **月/学期掌握迁移（M-5）、进步对比（M-10）、能力趋势（M-6）不可能产出**，报告页的风险提示掩盖了“永远空”的事实 | M-5、M-6、M-8、M-10 |
| **P0-6** | “AI 制定训练与复习计划”（第十部分第 5 步）隐含可用 | 全仓 LLM 调用点只有 `tutor/` 与 `ingestion/`（`grep LLMClient` 结果）；`planning` 无任何 LLM import。容量分配是确定性规则。→ 第 5 步**没有 AI**，也没有 `plan_change` 确认生产者（`grep create_confirmation` 仅 platform 自身与 ingestion） | N-5、E-2、E-3、E-7 |

### P1（严重削弱价值，不阻塞闭环）

| # | 宣称 | 反证 | 影响条目 |
|---|---|---|---|
| **P1-1** | “变式/相似题 ✅ 已落地”（§六 6.1-11） | 后端 3 组端点 + 19 例测试确在；**前端 bundle grep `/similar`=0、`/variants`=0**。→ 产品上学生永远看不到“相似题/变式题”，L3 例题也只是自由文本（B-7） | C-11、B-7、N-6 |
| **P1-2** | “前端 assessment/tutor ✅” 隐含 AI 能力可用 | `tutor/llm_client.py`(1139 行) 已备，但网关实例未接（部署项）；无 `LLMClient` 注册时服务退化为规则 + `degraded=true`。→ 导师页能开，但**“AI 导师”在裸部署下只是规则回复**；UI 有 `degraded` 标记兜底（`TutorSessionPage.tsx:89-90`） | B-1、B-9、B-13 |
| **P1-3** | “能力维度/画像”隐含可看（§六 6.1-14 “UQFP/图谱 ✅”） | `attempts/api.py:336-347` 的 `/states/capability` docstring 自认“**V1 仅建表占位，通常为空**”；无 `/profile` 页（前端 0 命中）。→ 六维画像只有知识一维有数 | D-4、D-8、J-3、M-6 |
| **P1-4** | “错题/题目纠错闭环”（C-8 记为 Wave2 已关） | 只有 `kind=parse_failure`；`question_fix` 在全仓只有白名单声明（`platform/contracts.py:39`、`platform/schemas.py:35`），**零创建点**。→ “低置信度题→人工改字段→入库”仍不存在 | C-8、N-2 |
| **P1-5** | “知识库 ✅/图谱 ✅” 隐含关联闭环 | `POST /knowledge/graph/link-chunk` 存在但无 UI、无回填；`ingestion/models.py` 的 chunk **无 knowledge_point 字段**。→ RAG 讲解无法按知识点召回，知识库与题库仍是两个孤岛 | F-7、F-4 |
| **P1-6** | “空间裁剪 ✅”（K-5 记 🟡，但 §六未列） | 表 + 查询应用在（`service.py:862-868`），**无任何 overrides CRUD 端点**（openapi 无 `/knowledge/graph/overrides`）。→ 只能改库 | K-5、F-6 |
| **P1-7** | “题干预览”（admin 页注释自认） | `admin/api.ts:42-44` 注释写明 `stem_preview` “当前恒为空”；贡献审核页只能看到 `source_question_id`。→ **审核员在看不见题干的情况下 approve/reject** | C-14 的可用性（不影响其 ✅ 判定，但影响验收） |

---

## 4. 已实现且有运行证据的关键闭环（10 条）

> 只列“命令能跑出证据 + 代码链路闭合”的。命令均在本机 `backend/` 或仓库根执行，只读。

| # | 闭环 | 命令 / 输出 | 代码证据 |
|---|---|---|---|
| 1 | **应用可构建、路由挂载完整** | `python -c "from app.main import create_app; create_app().openapi()"` → `TOTAL_PATHS=162  TOTAL_OPS=192` | `app/main.py:92-93`（`include_router` + `registry.mount`） |
| 2 | **测试资产存在性** | `python -m pytest --collect-only -q` → `1119 tests collected in 0.70s`，exit 0 | 45 个 `test_*.py`（47 个 .py 含 conftest/`__init__`）；`test_attempts(56)`/`test_planning(70)`/`test_tutor(70)`/`test_platform_ops(41)`/`test_security_egress(40)` |
| 3 | **作答→错题收录→E4/E5 销号** | `test_wrongbook_sell.py` 收集到 **22** 个用例；`openapi` 含 `GET /questions/wrongbook/stats` | 事件链：`attempts/service.py:944` 发布 → `questions/module.py:48` 订阅 → `questions/wrongbook.py:6-15,74`（E4/E5 通过即删行发 `wrongbook.sold`） |
| 4 | **练习页接调度（due → AQSE → 兜底）** | bundle grep：`/planning/due`=1、`/planning/selection/next`=1 | `FE practice/api.ts:107,155`；`PracticePage.tsx:56-96` |
| 5 | **导师 L0–L4 会话闭环** | bundle grep：`/sessions/`=8、`/hint/accept`=1、`/hint/decline`=1、`/pause`=1、`/solution`=1、`/rubric`=1；测试 70 例 | `FE tutor/api.ts:116-197`；`BE tutor/ladder.py`+`progress.py`+`rubric.py` |
| 6 | **测评端到端（建卷→作答→交卷→报告）** | `openapi` 7 条：`GET/POST /assessment/`、`GET /{id}`、`POST /{id}/start`、`/answer`、`/submit`、`GET /{id}/report`；bundle `/assessment`=23；测试 30 例 | `FE assessment/api.ts:151-216`；`BE assessment/service.py:77-97` |
| 7 | **成长报告（日/周/月 + 六分区 + 建议）** | `openapi`：`GET /platform/growth/{overview,report,snapshots}`；bundle `/platform/growth`=7；测试 12 例 | `growth.py:419-517`；`FE report/ReportPage.tsx` |
| 8 | **文档接入与解析进度轮询** | bundle `/ingestion/documents`=2、`/retrieval/search`=3；`test_ingestion(26)`+`test_ingestion_binary(15)` | `FE library/LibraryPage.tsx:88-188`；`useParseTaskPolling.ts` |
| 9 | **项目管理 + 里程碑 E6 证据** | bundle `/projects`=15；`openapi` 11 条 `/projects*`；测试 20 例 | `projects/api.py`；`projects/models.py:118-158`；`attempts/evidence.py:139-148` |
| 10 | **图谱树/搜索/边权（含权限门）** | bundle `/knowledge/graph/tree`=2；`openapi` `/knowledge/graph/{tree,search,stats}`、`/edges/{id}/weight`；测试 18 例 | `FE graph/api.ts:113-177`；`knowledge/api.py` |

> **未纳入**：`pytest` 全量运行（`1119` 全绿未验证）、`pnpm build`（本次只检查既有产物）、任何需要起服务的 E2E。三者都超出“只读”白名单，见 §5 Q-1。

---

## 5. 结论

### 5.1 按章节实现率（V1 口径）

| 章节 | V1 条目 | ✅ | 实现率 | 一句话 |
|---|---:|---:|---:|---|
| 第二部分 2.1 六大系统 | 59 | 21 | **35.6%** | 导师/题库/规划三域的**页面已补齐**；工作台聚合、测评画像仍是“有页无链” |
| 第三部分 3.1–3.5 | 23 | 8 | **34.8%** | 质量等级与图谱关系最扎实；UQFP 六组只有 J-1 一组 ✅，其余 5 组只落地部分字段；训练模式 0 条 ✅ |
| 9.1 成长分析 | 11 | 3 | **27.3%** | 日/周报告真能出数；月/学期迁移、效率、销号率仍空 |
| 第十部分 考试测评 | 10 | 1 | **10.0%** | **最弱**：9 步主路径只有“第 8 步更新状态与销号”算闭环 |
| 第十一部分 大学项目（V2） | 7 | 2 | 28.6% | 项目/里程碑/E6 有实体；图谱关联与 AI 导师为零 |
| **V1 合计** | **103** | **33** | **32.0%** | 缺口 70 条（🟡64 + ❌6） |

补充口径：全表 127 条中 ✅ 36（28.3%）、🟡 67、❌ 8、🅿️ 10、⛔ 6。

### 5.2 Top 10 仍缺（按“卡闭环程度”排序）

| # | 缺口 | 条目 | 为什么仍然排前面（新证据） | 量级 |
|---:|---|---|---|---|
| 1 | **真实解析通道（拍题/PDF/Word 全部降级）** | C-5、C-6、N-2、F-5 | 4 个 provider `enabled:false`；前端还把非文本文件挡在门外。“拍题入库”是第十部分第 2 步，也是 C 组 4 条的天花板 | L |
| 2 | **测评“仅 A/B”硬约束 + 报告四缺项** | D-5、N-7、N-10 | `list_candidates` 无 quality 过滤；报告缺题型表现/错误归因/时间分配/稳定性。当前测评可被 C 级题污染，结论不可用于验收（**已于 Wave2 修复（2026-12-05）**：`eligible_candidates()` 硬过滤 + 负例测试；见 P0-2） | M |
| 3 | **诊断/薄弱点报告无前端** | D-1、D-2、N-3、N-4 | 后端 30 例测试白写：`/diagnosis` 在 bundle 中为 0 命中（**已于 Wave2 修复（2026-12-05）**：诊断模块已进构建产物，见 P0-3） | L |
| 4 | **个人能力画像页 + 能力状态估计** | D-8、D-4、M-6 | 无 `/profile`；`/states/capability` 自认空壳；六维画像只有 1 维有数 | L |
| 5 | **AI 计划生成 + 计划变更确认** | N-5、E-2、E-3、E-7 | planning 无 LLM 调用点；`plan_change` 无生产者。第十部分第 5/9 步永久停在“手工填表” | L |
| 6 | **错题销号的产品面** | C-10、M-7 | 销号率 API 有、前端 0 调用；错题页无销号态/无筛选/无复测入口；E4 非真复测（`is_retest=false`） | M |
| 7 | **变式/相似题的入口** | C-11、B-7、N-6 | 3 组端点 + 19 例测试，前端 0 命中；“四形态混排”缺一变式 | M |
| 8 | **月/学期迁移与进步对比** | M-5、M-6、M-8、M-10 | `rebuild_shell` 仍 `not_implemented`，`top_gains` 恒空 → 9.1 的“月/学期”整段不可交付（**已于 Wave2 修复（2026-12-05）**：`rebuild()` + 快照对比已接，见 P0-5） | M |
| 9 | **待确认队列的业务生产者（题级）** | C-8、N-2、E-7 | `question_fix`/`plan_change` 均无创建点；只有 `parse_failure`。项目书反复强调的“AI 变更必须人工确认”机制只兑现 1/3 | M |
| 10 | **UQFP 补齐（认知操作/推理链/预计耗时/超纲风险）+ 节点七类** | J-2、J-4、J-5、K-1 | `expected_duration_ms` 缺失直接让 ProgressDetector 条件 3 用前端常量（B-3）；`node_type` 字段根本不存在（K-1 由 🟡 下调为 ❌） | M |

### 5.3 与文档口径的三条修正建议

1. `GAP_ANALYSIS.md` 应把“已关闭 ≈60–80 条”改为**可核验的逐条清单**：本报告 §2 可直接作为底表（36 ✅ / 67 🟡 / 8 ❌）。
2. `product-ui.md` 摘要（`17/39/47`）已过期两个基线，建议在该文件头部加“本表为 08:19 快照”的显式警示，避免被当作当前状态。
3. 三个口径需要统一：`pytest --collect-only` = **1119**（不是 1108），openapi = **162 paths / 192 ops**，前端模块 = **13**。文档三处数字都要跟着改。

### 5.4 待确认（不猜）

| # | 待确认 | 为什么影响判定 |
|---|---|---|
| Q-1 | **测试是否全绿未验证**：本次只做 `--collect-only`（1119 collected）。是否需要执行全量 `pytest`（会写临时 SQLite/缓存）？ | 若全绿，§4 的 10 条可从“存在性证据”升级为“通过证据”；若有 skip/fail，部分 ✅ 需下调 |
| Q-2 | `vocational` 学段 `max_hint_level=2`（`defaults.json:397-406` 带 `_note:"占位：待产品确认"`）——职业学段是否**有意不开放 L4**？ | 决定 B-8 是 🟡 还是 ✅ |
| Q-3 | `questions` 的“章节”是否**确定**以 `knowledge_point_ids` 表达、不再单独建章节字段？ | 决定 J-1 保持 ✅ 还是降 🟡；也决定 H-4 的字段方案 |
| Q-4 | “错题销号”的验收口径：E4/E5 一次通过即销号，还是需连续 N 次？当前实现是**一次通过即删行**（`wrongbook.py:74`） | 决定 C-10/N-8 是否需要状态机改造 |
| Q-5 | 测评组卷的“仅 A/B”是**硬过滤**还是“优先但不保证”（当前实现）？若为硬过滤，C 池不足时是否允许降级并标注？ | 决定 D-5/N-7 从 🟡 升 ✅ 的前置条件 |
| Q-6 | `docs/experiments/` 预注册文档是否随 B-10 一起补？ | 决定 B-10 是否仍需 🟡 |
| Q-7 | 是否需要“空间管理/邀请”的普通用户入口（`/invite?token=` 落地页）？当前只有 admin 页 | 不属 127 条，但影响多账号验收 |

---

*本文件为唯一产出物；未修改任何代码、测试或其他文档。*