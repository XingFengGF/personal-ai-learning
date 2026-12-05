# 项目书 V1 差距总账（Gap Ledger）

> **口径**：把 `docs/gap/` 下 8 份章节级报告的统计合并去重，得到一张可直接排期的总账。
> 本文**不重新判定**任何条目——凡数字、状态、证据均引自分报告；本文只做合并、去重与排序。
> - 对照基准：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`（3767 行）
> - 代码基线：2026-12-05 工作树；分报告取证时点 08:19，Wave1 交付于 09:40 前后实测
>   （**842 passed / 193 文件 / 11 模块 / 50 表 / 121 路径 / head `004_diagnosis_and_scheduling`**，见 §五），
>   Wave2 交付于 14:30 前后实测
>   （**1101 passed / 7 skipped / 234 文件 / 15 模块 / 61 表 / 162 路径 / head `005_wave2_modules`**，见 §六）
> - 合并日期：2026-12-05　｜　分报告：见 §九
> - 本次写入：新增 `docs/GAP_ANALYSIS.md`、`docs/gap/README.md`，并在根 `README.md` 加一行链接；**未改任何代码**
> - 文档同步（2026-12-05 09:45）：把 §五 从「实现中」改写为「Wave1 已落地」，并单列「已关闭 ≈45–55 条」；
>   **§一/§二/§三 的 345 条缺口、≈630 人日口径一律不动**——那是分报告 08:19 的取证口径，
>   保留以便与分报告逐条对照，不从总数里扣减（扣减规则见 §五 5.3）。本次只改文档。
> - 文档同步（2026-12-05 14:30）：新增 §六「Wave2 已落地（2026-12-05）」，单列「再关闭/部分关闭 ≈60–80 条」；
>   **345 条总数与 ≈630 人日仍不扣减**，继续双轨（Wave1 + Wave2 分别列示，累计 ≈105–135 条）；本次只改文档。

---

## 一页纸

| 指标 | 数值（区间） | 口径与来源 |
|---|---:|---|
| 项目书可核对条目 | **731**（725–731） | 按章并集：product 127 + engine 92 + 第 7/8/12 章 160 + 13–15 章 115 + 16 章 57 + 17 章 58 + 附录 122；区间来自第 7/8/12 章的 160 行 vs 154 行两套粒度 |
| 其中 V1 条目 | **690** | 剔除 V2 计划内 33、V3 1、明确不做 7 |
| V1 功能+指标条目 | **510** | ✅ **177** / 🟡 **168** / ❌ **151** / 👻 幽灵 3 / ⚠️ 待确认 2 / 无数据 9 |
| 完成率（✅ / 510） | **34.7%** | 🟡 32.9%，❌ 29.6%，其它 2.7% |
| **V1 缺口（去重主口径）** | **345 条** | 86(product)+55(engine)+86(第 7/8/12 章)+54(13–15 章)+52(16 章)+12(17 章独立项) |
| ↳ **Wave1 已关闭（2026-12-05）** | **≈45–55 条 / ≈55–70 人日** | 本轮实际交付并可复跑的部分（诊断 / 排程 / 编排 / 门禁 / 前端 6 个页面域 / 上线部署）；**不列入左侧 345 的扣减后数字**，口径与逐项见 §五 5.3 |
| ↳ **Wave2 已关闭/部分关闭（2026-12-05）** | **≈60–80 条 / ≈60–85 人日** | 二进制解析 / 待确认 / 错题销号 / 练习接调度 / AQSE 与负荷 / resume+审计+token / 指标·备份·对账 / PG 冒烟 / 许可证门禁 / 变式·检索 / assessment + 三新模块；仍**不从 345 扣减**，见 §六 6.5 |
| V1 缺口（全量含同源） | 448 条 | 再把 17 章 34 条敞开（22 条与功能缺口同源）与附录 81 条映射缺口全计 |
| **V1 缺口人日** | **≈630**（626–643；区间 560–720） | 165(product) + 140(engine) + 150–166.5(第 7/8/12 章) + 171(平台/运营/验收/附录) |
| 折算 | ≈ **30 人月** | 按 21 人日/月：1 人约 2.5 年；4 人约 7.5 个月 |
| P0 阻塞项 | **15 条** ≈ **150 人日** | 表内 15 行相加 ≈112，另含各报告标为 P0 但未单列的子项 ≈38，见 §三 |
| P1 / P2 | ≈155 / ≈85 人日 | 见 §四 |

**一句话**：后端骨架与几处最难的内核（证据/估计器/执行器闸门）已经立住，**真正的缺口是「接线」与「界面」**——
数据入口（二进制解析、PII 还原）、编排层（`WorkflowRunner` + 生产工具注册）、学习闭环的自动排程与诊断、
前端 4 个页面域（导师 / 规划 / 知识库 / 测评报告）、以及生产形态（SQLite）导致的一整层数据库兜底失效。

### 口径差异（报告间重复，必须先读）

| # | 重复/冲突 | 处理方式 |
|---|---|---|
| 1 | `kernels-tenancy.md`（160 行）与 `shared-kernels.md`（88 条）+ `tenancy-architecture.md`（66 条）**覆盖同一批章节**（第 7/8/12 章） | 缺口数两边一致（45+41 = 86 = 单份 86）；行粒度 154 vs 160，人日 150（66+84）vs 166.5，**总账取区间 150–166.5**，条目按 160 行计 |
| 2 | `open-source-orchestration.md`（115 条）与 `platform-ops.md` 的 13–15 章（115 行）是**同一集合的重排** | 只计一次（54 缺口 / 94 人日），不重复累加 |
| 3 | `acceptance-ops.md`（16/17 章 + 附录）与 `platform-ops.md` 的 16/17/附录段**同源** | 只计一次；`platform-ops` 的 352 点 / 221 缺口是「子集相加、含交叉」，**不能当施工总量** |
| 4 | `platform-ops` 自报「主口径 ≈106」= 54（13–15 章）+ 52（16 章），已去掉 13–16 章同源项 | 总账沿用该去重结果，再叠加 17 章独立 12 条 |
| 5 | `product-ui` 逐条中位数相加 242 人日，去重后 165 | 取 165（区间 160–190）；差额来自共享基座（列表/表单/图表/会话三件套）只做一次 |
| 6 | `learning-engine` 92 条含 V2 4 + 不做 1 → V1 87 条；缺口 55 | 总账用 87 / 55，不用 92 / 59 |
| 7 | `tenancy-architecture` 66 条含 3 条非 V1（≈18 人日）→ V1 缺口 41 | 总账用 41 / 84，18 人日入「非 V1 预留」 |
| 8 | 各报告尺寸单价不同（S 0.3–0.5、M 1–2、L 3–5、XL 8–15） | 人日区间取各报告自报区间并在表中标出，不跨报告统一重算 |

> 读表约定：`✅` 已实现 / `🟡` 部分 / `❌` 缺失 / `👻` 幽灵（只在文档或表结构出现）/ `⚠️` 待确认 /
> `🅿️` V2 计划内 / `⛔` 明确不做 / `无数据` 需真实用户或人工抽检。

---

## 二、按章总表

| 章节 / 部分 | 条目 | ✅ | 🟡 | ❌ | 其它 | 缺口人日 | 主要缺口 |
|---|---:|---:|---:|---:|---|---:|---|
| 2.1 六大系统（A 工作台 / B 导师 / C 题库错题 / D 测评画像 / E 目标规划 / F 知识库） | 60 | 10 | 23 | 26 | 🅿️1 | ≈94 | 导师、规划、知识库、测评四域**浏览器内零入口**；错题自动收录与销号缺失；练习页是「随机 10 题」不接调度 |
| 2.2 长期能力 | 9 | 0 | 0 | 0 | 🅿️9 | 0 | 全 V2 |
| 3.1–3.5 统一题库 / 质量等级 / UQFP / 图谱 / 三种训练模式 | 23 | 7 | 13 | 3 | — | ≈31 | UQFP 五种题型档案、能力图谱、能力训练入口 |
| 9.1 成长分析 + 第十部分 考试测评 | 22 | 0 | 3 | 18 | 🅿️1 | ≈40 | `growth.py` 返回 `not_implemented`；无 `assessment` 模块；套卷/模考/报告全缺 |
| 第十一部分 大学项目与实践 | 7 | 0 | 0 | 0 | 🅿️7 | 0 | 全 V2 |
| 明确不做清单 | 6 | — | — | — | ⛔6 | 0 | — |
| **产品/前端小计**（`product-ui.md`） | **127** | **17** | **39** | **47** | 🅿️18 ⛔6 | **≈165** | 约 7 成缺口落点是**新建/改造前端页面** |
| **第 4/5/6 部分 认知状态 · AQSE · 复习目标计划**（4.2–6.6，`learning-engine.md`） | **92** | **32** | **28** | **27** | 🅿️4 ⬜1 | **140**（120–145） | 冷启动四层只有钩子、第 1 层诊断整层缺失；作答后不自动排程；`quota` 退化；E3 变式复测不选题；6.4/6.5/6.6 只有 CRUD；5.2 六类任务共用一套权重。估计器内核是全仓最扎实一段，缺口集中在**冷启动与排程接线** |
| 第 7 章 共享内核（7.0–7.8） | 86 | 43 | 25 | 15 | 👻1 ⚠️2 | 66 | 云解析通道占位、二进制不可外抛、PII 跨进程失效、worker 未进部署、pgvector 未消费 |
| 第 8 章 多账号/空间隔离/学段适配（8.1–8.8） | 52 | 21 | 21 | 9 | 👻1 | 51 | CI 过滤键门禁不存在、发布角色 + 近重复/撤销发布缺、`mixed` 无 `active_stage_tag`、8.8 跨学段继承只有列 |
| 第 12 章 技术架构（12.1–12.4） | 22 | 10 | 5 | 6 | 👻1 | 33 | 无对象存储、pgvector 读路径未用、留存/导出/未成年人保护空 |
| **架构小计**（`kernels-tenancy.md`；旧口径 `shared-kernels.md` 66 + `tenancy-architecture.md` 84 = 150） | **160** | **74** | **51** | **30** | 👻3 ⚠️2 | **150–166.5** | 数据模型已落地，缺的是**制度层与运行形态** |
| 第 13 章 开源复用（13.1–13.6） | 50 | — | — | — | — | 37 | 深度学习 KT 三库只有接口；云解析零真实通道；FSRS 只到 PoC |
| 第 14 章 AI 编排（14.1–14.5） | 22 | — | — | — | — | 22.5 | `WorkflowRunner` 零实现、生产零工具注册、预算第 5 项（重复计划哈希熔断）缺 |
| 第 15 章 实施顺序（阶段 0–4 + 预留 10 项） | 43 | — | — | — | — | 34.5 | 阶段 0/1 的地基与闭环项（先验链、诊断、Schema、迁移门禁、账单 ID） |
| **13–15 章小计**（`open-source-orchestration.md`） | **115** | **49** | **33** | **21** | 🅿️11 V3 1 | **94**（78–110） | 编排层与工具注册是「越晚补代价越高」的第一名 |
| 第 16 章 验收指标（16.1–16.5） | 57 | 5 | 17 | 26 | 无数据9 | 27（可自动化部分） | 16.4 九条**全空**；根因是没埋点/没指标管道，不是没数据 |
| 第 17 章 风险（17.1–17.5） | 58 | — | — | — | 已缓解16 / 敞开34 / 不适用8 | 9 | 敞开项集中在架构、许可证、隐私与运营 |
| 附录 A–E（依赖/引用/字段/禁区/兜底选型） | 122 | — | — | 缺口81 | — | 14 | `docs/licenses/` 与仓库根 `LICENSE` 均不存在；`data_scope` 无语句级标注 |
| **平台/验收小计**（`acceptance-ops.md` + `platform-ops.md`） | **237** | — | — | — | — | **50** | 16 章 27 + 17 章 9 + 附录 14；再加下方运维 13 + 部署 14，与 13–15 章的 94 合计 = `platform-ops` 的 171 |
| 运维 / CI 七件套（非章节项） | — | — | — | — | — | 13 | 无 systemd unit / nginx conf / 备份脚本 / 监控；CI 四 job 无安全/许可/成本门禁 |
| 部署形态修正（非章节项） | — | — | — | — | — | 14 | 生产 SQLite → PG（或改写验收口径为「应用层 + CI」） |
| **合计** | **731**（725–731） | **177** | **168** | **151** | 👻3 ⚠️2 无数据9 | **≈630**（626–643） | — |

> ① `learning-engine.md` 的按章节明细表（第 4 部分 34 / 第 5 部分 14 / 第 6 部分 41 条）自身与本报告合计行有 ±3 的口径差
> （明细行相加 89 条 vs 合计 92 条，🟡/❌ 归属亦有 3 条差），因此总账**只取合计行 92 / 32 / 28 / 27**，
> 不复制按章节的行内数字；需要定位时看分报告 §1.1 与 §0.3 Top10。
> ② 人日列中标注 `≈` 的行（产品各段）由分报告的「缺口人日 ÷ 缺口条数」均值折算，仅用于排期比例，不应逐条引用；
> 有明确自报值的行（7/8/12 章、13–15 章、16/17/附录、运维/部署）用自报值。
> ③ 第 7/8/12 章条目取 `kernels-tenancy.md` 的 160 行（覆盖 7.0–7.8 / 8.1–8.8 / 12.1–12.4）；
> 若按 `shared-kernels.md` 88 + `tenancy-architecture.md` 66 = 154 行口径，条目总数变为 725，缺口仍为 86。
> ④ 第 12 章 V1 人日含前端 PWA 离线缓存 5 人日（归属前端）；后端排期口径合计 ≈621。
> ⑤ **本表「主要缺口」列是分报告 08:19 的取证描述，不代表当前状态**：诊断、自动排程、
> `WorkflowRunner` + 工具注册、迁移过滤键门禁、前端 6 个页面域已在 Wave1 落地；
> 二进制解析 / 待确认 / 错题销号 / 练习接调度 / AQSE·负荷 / resume·审计·token / 指标·备份·对账 /
> PG 冒烟 / 许可证门禁 / 变式·检索 / assessment 与三新模块已在 Wave2 落地。
> 现状与「部分/仍开口」项见 §五 5.2 与 §六 6.3/6.4；本表的条目数与人日**仍按原判定保留**，不从 345 里扣。

---

## 三、P0 阻塞清单（15 条，≈150 人日）

> 判据：不做就没有「1.2 的 MVP 端到端闭环」，或不做则 V1 验收指标**不可能**达成。
> 人日口径：表内 15 行相加 **≈112**；各报告自标 P0 的子集合计 ≈150（product 46 + engine 45–60 + platform 阻断级 ≈51），
> 差额 ≈38 是标为 P0 但未在本表单列的项目（测评最小闭环 12、学习周报 6、E3 变式复测 4、展示分级 2、
> 目标结案 13 等），它们分别落在 §七 的 Wave2/Wave3。**排期用 150，不要用 112。**

| # | 需求（项目书） | 现状（证据） | 落点（**加粗 = Wave1 落地状态，见 §五 5.2**） | 人日 | 验收 |
|---:|---|---|---|---:|---|
| 1 | 题目录入 / 批量导入入口（闭环第一步） | 后端 `POST /questions/`、`/import` 全在，前端**零入口**，只能 curl；题库空了产品无法自举 | `frontend/src/modules/questions/QuestionImportPage.tsx`（**已落地**，构建通过；浏览器 E2E 未做）+ `questions/api.py` | 3 | 浏览器内建 1 题 → 出现在题库列表 → 可作答；CSV 导入 10 题全成功且可溯源 |
| 2 | 导师对话页 + 证据联动（六大系统 B） | 8 个会话端点就绪（`tutor/api.py:320-446`），前端 0 行调用 → tutor 模块 100% 沉没成本；`evidence_type` 现由用户手选（`PracticePage.tsx:214-223`），污染主证据链 | `frontend/src/modules/tutor/`（**已落地** `TutorHomePage`/`TutorSessionPage`）+ `attempts` 证据由会话写入 | 12 | L0–L3 阶梯可复现；`hint_level_used`/`step_records` 由系统产生而非用户自报 |
| 3 | 目标 / 计划 / 任务页（六大系统 E） | `planning` 的 goals/plans/tasks/capacity 全有（`planning/api.py` 26 条路由），前端 0 页面 | `frontend/src/modules/planning/`（**已落地** Goals/Plans/Tasks/Planning 四页） | 6 | 建目标 → 生成计划 → 当日任务出现在工作台并可按容量批处理 |
| 4 | 错题本：自动收录 + 销号 | 无销号语义 → 9.1「错题销号率」永远算不出（16.5 全部指标的分母）；`user_question_set_items(kind=wrong)` 与 `attempt_events` **零耦合** | `questions` 订阅 `knowledge.state_changed`；`attempts` 侧发事件 | 6 | 答错自动进错题本；E4/E5 通过后自动销号；销号率可计算且有曲线 |
| 5 | 练习页接调度 | 练习是「随机 10 题」＝ MVP 的「生成下一批任务」没有消费端；`next_review_at` 全仓 4 处写、0 处读来生任务 | `frontend/src/modules/practice/` + `planning/api.py:/due`、`/selection/next` | 4 | 练习题目 = 调度给出的当日复习批（固定间隔 + 容量账本），不再是随机题 |
| 6 | 冷启动第 0 层：先验降级链 | `prior_provider` 是空钩子、`AttemptsModule.startup` 不注入 → 生产里先验恒 `Beta(1,1)`、`prior_source` 恒 `uniform` | `attempts/coldstart.py`、`attempts/module.py`、`user_prior_signals`（`diagnosis/prior.py` **已落地**） | 4 | `imported` / `self_report` / `graph_topology` / `uniform` 四档优先级有单测；首答后 `prior_source` 与公式一致 |
| 7 | 冷启动第 1 层：诊断会话最小闭环 | 第 1 层整层缺失：无诊断节点、无 ≤20 题/session 预算、无 ≤3 session 上限、无停诊规则、无三档粗分类 | `backend/app/modules/diagnosis/`（`sessions`/`stop_rules`/`selection`/`stats`，7 条路由，**已落地**） | 12 | ≤20 题/session、≤3 session、停诊条件命中即停并标 `provisional`；三档粗分类落表 |
| 8 | 作答后自动排程 | `next_review_at`/`sched_step` 只有手动 `POST /schedule/review` 才写；`attempt.recorded` → `step_after_event` 未接线 | `planning/auto_schedule.py`、`planning/state_sync.py`（**已落地**）+ `attempts` 读回 `sched_step` | 4 | 提交作答后**无需人工调用**，当日复习任务自动出现 |
| 9 | 容量账本当「时间账本」 | `raw_capacity = floor(daily_minutes×60/weighted_avg_sec×completion_factor)` 整条公式缺失，`quota` 退化为三个 cap 求和；`avg_minutes_by_type` 列存在但从不写 | `planning/capacity.py`（**已落地**）+ `capacity.daily_minutes` / `default_item_seconds` 配置段 | 4.5 | quota 按公式算出；两次相同请求返回**空批**而非同一批（幂等口径修正） |
| 10 | 编排层 `WorkflowRunner` + 生产工具注册 | `register_tool` 只在测试被调用（生产零工具）；审批通过后**不恢复执行**，重跑又被 plan 指纹去重拦下 → 需审批的写操作永久停住 | `platform/workflow.py`、`platform/tools.py`、`tool_executor.py`（`WorkflowRunner` + 3 个生产工具 **已落地**；`POST /workflows/{id}/resume` **仍缺**） | 16 | 一次需审批的写操作跑通 pause → accept → resume；预算「步数/墙钟/Token/成本/重复计划哈希」五件套生效 |
| 11 | 二进制 / 拍照件解析链路 | 四个云通道映射到占位 adapter（`adapters/parse/registry.py:26-33`）；二进制一律 `binary_source_unsupported` → 拍照错题、试卷入库、错题本三条主链路 0 可用 | `adapters/parse/*` + `ingestion/pipeline.py` 页面分类 + L1/L2 真实通道 | 10 | PDF/图片上传 → 解析 → 入库；16.1「路由准确率」有样本可算 |
| 12 | 解析失败终态进待确认队列 | `_sla_exceeded` 只把任务置 `failed`，不建待确认单、不发通知；`pending_confirmations` 唯一生产者是工具执行器 | `ingestion/pipeline.py` + `PendingConfirmationService`（8.7） | 4 | 解析失败/重试耗尽 → 生成待确认单 → 人工纠错 → 重新入库（L3 人工兜底闭合） |
| 13 | 生产库切 PG（或等价加固） | 生产是 SQLite：3 个触发器、4 条复合外键、advisory lock、pgvector 全部 no-op → 16.3「触发器兜底 100%」在当前形态**不可能达成** | `deploy/` + compose/CI 加 PG 负例；或改写 16.3 口径为「应用层 + CI 静态」 | 14 | 阶段 0 验收 5/5；16.3 五条在真实 PG 上跑通；CI 有 PG job |
| 14 | 可观测性 + 备份/恢复 | 无指标、无告警、无日志格式、无压测 → 16.4 九条全 ❌；无备份脚本、无恢复演练 | `platform` 中间件计时 + `/metrics` + `docs/runbooks/backup-restore.md` + systemd timer | 9 | 6 条告警可触发；一次恢复演练在 RTO 内完成并留记录 |
| 15 | 门禁两件套：迁移过滤键 + `spaces.settings` JSON Schema | `check_boundaries` 只扫 `app/`、迁移无 `data_scope` 语句级标注；畸形配置可热生效（parse 路由/预算/阈值裸奔） | `scripts/check_boundaries.py`（`migration-write-scope`）+ `platform/config_schema.py`（**已落地**） | 3 | 建表不含 `space_id` 的迁移 → 门禁 exit≠0 并打印文件行号；`PUT /config/parse_routing` 传非法结构 → 422 且配置不变 |
| | **合计** | | | **≈112（表内）/ ≈150（含未单列 P0 子项）** | |

---

## 四、P1 / P2

### P1：影响体验与可运营性（每条一行，≈155 人日）

| # | 事项 | 来源条目 | 人日 |
|---:|---|---|---:|
| 1 | 题库筛选 6 维 + 管理员审核页 + 版本历史（决定题库能否长大） | C-1、C-14、C-15、C-16 | 6 |
| 2 | 知识库导入 + 解析进度 + 溯源五页合一（共用 `ingestion`） | F-1、F-3、F-4、F-5、C-5…C-7 | 12 |
| 3 | 待确认队列与纠错闭环（「AI 变更/解析结果必须人工确认」的权责分离） | C-8、E-7、N-5 | 7 |
| 4 | 空间管理 / 邀请页（后端全有，纯前端） | 缺失页面 #8 | 2.5 |
| 5 | 能力画像页 + 能力测评 | D-4、D-8 | 6 |
| 6 | 证据链可信化（`hint_level_used`/`step_records`/`expected_duration_ms` 由系统产生） | B-3、B-11、J-5 | 4 |
| 7 | 图库浏览与维护（管理员维护先修关系，V2 图谱推理前置） | F-6、K-5、K-6 | 6 |
| 8 | 知识库 ↔ 图谱关联 + UQFP 补齐（决定 RAG/讲解质量） | F-7、J-2…J-6 | 8 |
| 9 | 三种训练模式入口（3.5 只实现了「能选题」） | L-1、L-2 | 5 |
| 10 | 题目题型验证器（3.2「按题型证据审核」的实体） | I-3 | 4 |
| 11 | 学段 / 学科 / 教材元数据（多学段多学科可运营） | H-2…H-4、K-1 | 4 |
| 12 | 设置页扩展到 space 策略（导师上限 / 解析策略可视化） | 3.3 #14 | 2 |
| 13 | PWA 弱网作答（IndexedDB 队列）+ 拍题入口 | 3.4 全局两条 | 8 |
| 14 | AQSE 8 维排序补齐 + 5.2 六类任务 profile + 5.1 冷却记账 | 5.1–5.2 | 18 |
| 15 | `exam_date` 表 + 6.2.1 间隔裁剪 + 6.2.3 exam 独立池 | 6.2.1/6.2.3 | 6 |
| 16 | 6.2.3 幂等批回放 + `caps` 重排 | 6.2.3 | 5 |
| 17 | 6.6 负荷保护 + 督促 + 6.3 空间用途轴 | 6.3/6.6 | 12 |
| 18 | 云解析开 1 家真通道 + 页面分类（`page_type` 现恒 None）+ 定价入配置 | 13.2、阶段 2-2 | 6 |
| 19 | 工具注册扩展到写操作 + `Auditor` 确定性校验器（防 LLM 编数据） | 14.2、7.8-09 | 5.5 |
| 20 | pgvector 读路径 + 相似题/变式题入口 + `retrieval_metrics` | 7.3-01/03/09 | 8 |
| 21 | PII 跨进程还原（明文映射落库方案）+ worker 常驻进 compose | 7.2-06/10 | 9 |
| 22 | 许可证 / 引用归档 + `pip-audit` + 许可白名单 + 附录 D 规则补齐 | 附录 A/B/D | 4 |
| 23 | 定价表 + 月度对账端点 + CI 成本回归 | 16.4、13.2-12 | 4 |
| 24 | compose / CI 的 PG 冒烟与负例（配合 P0-13） | 12.1 | 3 |

### P2：可延后 / V2 前置（每条一行，≈85 人日）

| # | 事项 | 让位理由 |
|---:|---|---|
| 1 | 干预对照实验 + 预注册文档（B-10） | 项目书自己写「可行性试验在阶段 3」，需 ≥8 名真实用户 |
| 2 | 主动介入策略扩展（B-14） | 只有「无进展」一条也能跑 |
| 3 | 相似题 / 变式题（C-11） | 可用「同知识点另一题」近似 |
| 4 | 综合应用训练 / 模拟套卷（L-3、D-5、N-7、N-10） | 依赖 assessment 成熟；N-7/N-10 是 XL |
| 5 | 月 / 学期报告与能力趋势（M-5…M-8） | 需 ≥1 个月真实数据才有意义 |
| 6 | 目标结案 / 多目标协调（E-5、E-6；6.4/6.5 快照与可重开） | 单目标用户不痛 |
| 7 | 知识库结构化抽取（F-2） | XL 且依赖解析通道，先用切片检索 |
| 8 | 5.3 难度四维分解 + 用户难度偏好 | 需更大题库与参数标定才有区分度 |
| 9 | `structural_log` 可观测性 + `avg_minutes_by_type` EMA 写入 | 容量账本第二步，先接固定 `daily_minutes` |
| 10 | 成熟期切换 / 题目参数标定 / 权重校准 / Bandit（4.4 第 3 层、4.5、5.4） | 需 ≥500 条真实独立作答或影子运行，做了也无法验收 |
| 11 | 三库真跑（PyEdmine/pyBKT/csKT）+ StanBKT 小样 + FSRS 落表 | 阶段 3 判据，V2 上不上深度 KT 的前提 |
| 12 | `shadow_compare` 影子对比、灰度与实验分块 | 项目书自标 V2；`tutor.experiment.assignment` 现无实现 |
| 13 | V2 全量（M-9 多年报告、G-1…G-9、O-1…O-7、`projects`/`project_milestones` 两表） | 项目书明示 V2+ |

> **其余 ≈240 人日**（630 − 150 − 155 − 85）为运营 / 合规 / 数据与外部依赖：
> 备份恢复演练、监控接入、systemd/nginx 参数、真实供应商开户与商务周期、
> cn-math-taxonomy 数据许可、真实用户指标采集（16.1/16.5 的「无数据」9 条）等，
> 详见 `platform-ops.md` §1.4 与各报告「待确认」章节。

---

## 五、Wave1 已落地（2026-12-05）

> 状态说明：**已落地 = 代码在仓库、路由可调用、有单测、已部署并实测通过**；与「已通过项目书验收」不是一回事。
> **本章是 Wave1（09:40）的时点快照**；Wave2（§六）已把 P0-4/5/10/12 等项关闭，
> 读「当前进度」请看 §六 6.2/6.3，本节的 P0 表只用于对照 Wave1 当时状态。
> 实测证据（2026-12-05 09:40 前后）：`pytest -q` → **842 passed**（11 个业务模块）；
> `scripts.check_boundaries` → `OK: 0 boundary violations (193 files checked)`；
> `alembic heads` → `004_diagnosis_and_scheduling`；SQLite **50 张表**；OpenAPI **121 条路径**；
> 前端 `pnpm typecheck` + `build` 通过（133 modules，JS 470.87 kB / gzip 143.49 kB）；
> 已部署到树莓派 `192.168.4.1:8084`（后端 8000，`personal-ai-worker` active）。

### 5.1 交付清单

| # | 项 | 落点（证据） | 对应缺口 | 状态 |
|---:|---|---|---|---|
| 1 | **冷启动诊断**（先验链 + 节点化诊断 + 停诊） | `backend/app/modules/diagnosis/`：`prior.py`（先验降级四档）、`stop_rules.py`、`selection.py`、`stats.py`、`service.py`；7 条路由（`/prior-signals`、`/sessions`、`/sessions/{id}`、`/sessions/{id}/next-question`、`/sessions/{id}/answer`、`/sessions/{id}/stop`、`/sessions/{id}/verdict`）；`tests/modules/test_diagnosis.py` **30 例** | P0-6、P0-7；4.4 第 0/1 层 | ✅ 已落地（单测 30；无真实会话数据） |
| 2 | **自动排程 / 时间账本 / 考试维度** | `planning/auto_schedule.py`、`planning/state_sync.py`、`planning/capacity.py`；`exam_dates` 表（004）；路由 `/schedule/from-state`、`/capacity/today`、`/capacity/allocate`、`/due`、`/selection/next`、`/exams`、`/tasks/{id}/complete`、`/tasks/{id}/postpone`（`planning/api.py` 共 **26 条**） | P0-8、P0-9；6.2.1/6.2.3 | ✅ 已落地（capacity 公式 + 幂等 `last_request_key`） |
| 3 | **编排与工具** | `platform/workflow.py`（`WorkflowRunner`：plan 去重 + 三重预算）、`platform/tools.py`（**3 个生产工具**：`task_create` / `retest_create` / `knowledge_node_read`）、`platform/tool_executor.py`（killswitch 镜像）、`POST /workflows/run` | P0-10；14.1/14.2/7.8 | 🟡 部分：**`/workflows/{id}/resume` 端点仍缺**，审批后不自动恢复 |
| 4 | **配置 Schema + 迁移过滤键门禁** | `platform/config_schema.py`；`scripts/check_boundaries.py` 的 `migration-write-scope` 规则（扫 `migrations/` 下裸 `UPDATE`/`DELETE`，`# data_scope: global` 显式豁免）；`GET/PUT /config/{section}`、`/config/versions`、`/config/rollback/{version}` | P0-15；8.2、16.3 | ✅ 已落地（门禁是**文件级启发式**，非语句级 SQL 分析） |
| 5 | **成长总览 / 报告** | `platform/growth.py` + `GET /growth/overview`、`GET /growth/report`、`/growth/snapshots` | 9.1 部分；16.5 基础 | ✅ 接口已落地（无真实数据出结论） |
| 6 | **迁移 004** | `backend/alembic/versions/004_diagnosis_and_scheduling.py`：`diagnosis_nodes` / `diagnosis_sessions` / `diagnosis_verdicts` / `user_prior_signals` / `exam_dates` 五张表 + `capacity_ledger` 三个时间账本列与幂等列；单 head | 4.4、6.2.1、6.2.3 | ✅ 已落地（SQLite 双向可跑） |
| 7 | **worker 常驻部署** | `deploy/systemd/personal-ai-worker.service`（`--interval 30`，`Restart=always`）；树莓派上已 `enable --now`，状态 active | 7.2「worker 常驻」 | ✅ 已上线（以树莓派实际账号运行，见 [`DEPLOY_PI.md`](DEPLOY_PI.md)） |
| 8 | **前端 6 个页面域** | 导师 `tutor/{TutorHomePage,TutorSessionPage}.tsx`；计划 `planning/{GoalsPage,PlansPage,TasksPage,PlanningPage}.tsx`；知识库 `library/{LibraryPage,LibrarySearchPage}.tsx`；错题本 + 导入 `questions/{WrongBookPage,QuestionImportPage,QuestionDetailPage}.tsx`；管理 `admin/AdminPage.tsx`；报告 `report/ReportPage.tsx` | P0-1/2/3、P1-1/2/4 | ✅ 已落地（typecheck/build 通过；**未做浏览器 E2E**） |

### 5.2 P0 清单状态对照（15 条）

> 只标**状态**，不改 §三 的人日与条目总数；「部分」表示有交付但验收点未全达成。

| P0 | 事项 | 状态 | 说明（未达成项） |
|---:|---|---|---|
| 1 | 题目录入 / 批量导入入口 | ✅ 已关闭 | `QuestionImportPage` + `WrongBookPage` 已落、构建通过；浏览器内点一遍仍未做 |
| 2 | 导师对话页 + 证据联动 | ✅ 已关闭（界面） | `TutorHomePage`/`TutorSessionPage` 已落；`hint_level_used` 仍由用户侧产生，待改成系统产生 |
| 3 | 目标 / 计划 / 任务页 | ✅ 已关闭 | 四页 + `planning` 26 路由；工作台聚合仍是最小实现 |
| 4 | 错题本：自动收录 + 销号 | 🟡 部分 | `WrongBookPage` 在；「答错自动进错题本 → E4/E5 通过自动销号」事件链本轮未改，销号率仍无曲线 |
| 5 | 练习页接调度 | ❌ 仍开口 | `PracticePage.tsx` 仍是随机题，**未消费** `/due` 与 `/selection/next`（本轮未改 practice 页） |
| 6 | 冷启动第 0 层：先验降级链 | ✅ 已关闭 | `diagnosis/prior.py` 四档 + 单测；生产注入路径有测试覆盖 |
| 7 | 冷启动第 1 层：诊断会话闭环 | ✅ 已关闭 | 7 条会话路由 + 停诊规则 + ≤20 题/session、≤3 session；无真实会话样本 |
| 8 | 作答后自动排程 | ✅ 已关闭 | `auto_schedule.py` + `state_sync.py` 接线，单测覆盖；真实作答端到端未跑 |
| 9 | 容量账本当时间账本 | ✅ 已关闭 | `capacity.py` 公式 + 幂等批（同请求返回空批）+ `last_batch` |
| 10 | 编排层 + 生产工具注册 | 🟡 部分 | `WorkflowRunner` + 3 工具 + 步数/墙钟/Token/成本/plan 哈希五件套；**resume 端点缺**，pause→accept→resume 不可走通 |
| 11 | 二进制 / 拍照件解析链路 | ❌ 仍开口 | 云通道仍是占位 adapter；`binary_source_unsupported` 未解除 |
| 12 | 解析失败终态进待确认队列 | ❌ 仍开口 | `pending_confirmations` 的生产者仍是工具执行器；ingestion 失败路径未接线 |
| 13 | 生产库切 PG | ❌ 仍开口 | 树莓派线上仍是 SQLite（`app.db`）；触发器/advisory lock/pgvector 在线上仍 no-op |
| 14 | 可观测性 + 备份/恢复 | 🟡 部分 | worker systemd + DB 备份锚点已有；**无 `/metrics`、无告警、无恢复演练记录** |
| 15 | 门禁两件套 | ✅ 已关闭 | `config_schema.py` + `migration-write-scope`；畸形配置返 422 有单测 |

### 5.3 本轮关闭量（诚实估算，**不从 345 里扣**）

| 类别 | 条数 | 人日 | 计入依据 |
|---|---:|---:|---|
| 已关闭（交付 + 单测 + 上线） | 约 32–35 | ≈40–50 | P0-1/2/3/6/7/8/9/15 + 迁移 004 + worker + 前端页面域 + 成长接口 |
| 部分关闭 | 约 13–20 | ≈15–20 | P0-4/10/14 与 §四 P1 中被本轮顺带做掉一半的项（如筛选/审核页、`exam_dates`、门禁） |
| **合计** | **≈45–55** | **≈55–70** | 占 345 条 ≈13%–16%，占 ≈630 人日 ≈9%–11% |

**估算口径（必须连读）**：

1. 人日 = 「写代码 + 补单测 + 跑通构建/迁移 + 在树莓派上线」的**交付工日**，不含需求澄清与返工；
2. **不代表真实数据验收**：16.1/16.2/16.4/16.5 里依赖真实语料 / 真实作答 / 真实账单的指标一条都没验；
3. 不计入本轮的项目一律按原判定留在缺口里：二进制解析、PG 真机、可观测性、错题销号事件链、practice 接调度、`resume` 端点；
4. 「文件在 ≠ 能力在」：上表每条都要求有单测或在线上跑过；只有文件没有证据的项不计入已关闭。

### 5.4 与分报告的差异（保留原口径的原因）

分报告取证时点 08:19，判定的 ❌/🟡 项里，「诊断模块」「`WorkflowRunner`」「自动排程」「`settings` Schema」
在本轮已成为可跑实现。但 §二/§三 的 **345 条 / ≈630 人日仍按分报告原判定保留**：

- 扣减需要逐条重判（含 16 章 57 条、附录 81 条的映射），本轮只做文档同步，重判属于下一轮；
- 若现在就改总数，会让「345」失去与 `docs/gap/*.md` 的可对照性，反而更难复核；
- 因此采用「总数不动 + 单列已关闭 ≈45–55 条」的双轨口径，待下一轮重跑分报告后一次性扣减。

---

## 六、Wave2 已落地（2026-12-05）

> 状态说明同 §五：**已落地 = 代码在仓库、路由可调用、有单测或构建证据**；与「已通过项目书验收」不是一回事。
> 实测证据（2026-12-05 14:30 前后，均可复跑）：`pytest -q` → **1101 passed / 7 skipped**
> （1108 collected，7 条 PG-only）；`scripts.check_boundaries` → **234 文件 / 0 违规**；
> `alembic heads` → **`005_wave2_modules`**（唯一 head）；SQLite **61 张表**；
> OpenAPI **162 条路径 / 192 个操作**；前端 `pnpm typecheck` + `build` → **168 modules**
> （JS 595.71 kB / gzip 177.61 kB）；许可证门禁 **PASS**（默认 22 个直接依赖）。
> 部署：上一版（133 modules / head 004）仍在树莓派在线；**本版（168 modules / head `005_wave2_modules` /
> 备份 timer）已构建就绪、将上线**（锚点见 [`DEPLOY_PI.md`](DEPLOY_PI.md)）。

### 6.1 交付清单

| # | 项 | 落点（证据） | 对应缺口 | 状态 |
|---:|---|---|---|---|
| 1 | **二进制解析链路** | `ingestion/{upload,page_type,storage}.py` + `pipeline.py`：PDF/PNG/JPEG ≤20 MB、对象存储、`page_type`（text/scan/photo/mixed）；`tests/modules/test_ingestion_binary.py` **15 例** | P0-11、P1-2/18 | 🟡 链路已落地；真实供应商仍 `enabled=false`/`live=false`，解析走待确认 |
| 2 | **解析失败进待确认** | `ingestion/confirmations.py`：`sla_exceeded` / `max_attempts_exceeded` / `provider_disabled` → `pending_confirmations(kind=parse_failure)`，`dedupe_key=task_id` | P0-12、8.7 | ✅ 已落地（队列 API + 幂等） |
| 3 | **错题本自动收录 / 销号 / 统计** | `questions/wrongbook.py`：订阅 `attempt.recorded`、E4/E5 通过删行并发 `wrongbook.sold`、`GET /questions/wrongbook/stats`；`test_wrongbook_sell.py` **25 例** | P0-4、P1-1 | ✅ 已落地（无真实用户曲线） |
| 4 | **练习页接调度** | `frontend/src/modules/practice/PracticePage.tsx`：到期复习 `/planning/due` → AQSE `/planning/selection/next` → 兜底；离线队列与同步 | P0-5、P1-13 | ✅ 已落地（浏览器 E2E 未做） |
| 5 | **AQSE 8 维 + 6 类 profile + 冷却** | `planning/ranking.py`（8 维可配权重，默认等价 4 维）、`planning/selector.py`（new/review/ability/exam_prep/retest/diagnosis）、冷却记账；`test_aqse.py` **20 例** | P1-14、5.1–5.2 | ✅ 已落地 |
| 6 | **负荷保护 / 再协商 / 督促** | `planning/tasks.py`：`/planning/load/status`、`/tasks/{id}/renegotiate`（3 选项）、`nudge` 事件、`goals.usage` 用途轴；`test_load.py` **18 例** | P1-17、6.3/6.6 | ✅ 已落地 |
| 7 | **Workflow resume + Auditor + token 预算** | `platform/{workflow_resume,auditor,tokens}.py`：`POST /workflows/{id}/resume` 幂等重放、6 类确定性审计规则、`budget_max_tokens`；`test_workflow.py` 22 + `test_platform_ops.py` 33 例 | P0-10、P1-19 | ✅ 已落地（工具目录仍 3 个） |
| 8 | **可观测性 + 备份/恢复 + 成本对账** | `platform/{metrics,cost}.py`、`scripts/backup.py`、`deploy/systemd/personal-ai-backup.{service,timer}`、`docs/runbooks/*` | P0-14、P1-23、16.4 | ✅ 交付；🟡 备份 timer 随本版上线后核对 |
| 9 | **PG compose + CI pg-smoke** | `docker-compose.yml`（pgvector + backup 服务）、CI `pg-smoke`（真 pg16 + 3 条负例）、`test_pg_negative.py` **7 例** | P0-13（部分）、P1-24 | 🟡 CI 已配置、本机/GitHub 未跑；线上仍 SQLite |
| 10 | **许可证门禁 + 6 条附录 D 规则** | `scripts/license_check.py` + `docs/licenses/{inventory,allowlist}`；`check_boundaries` 新增 `vendor-http-direct` / `raw-question-sql` / `embedding-order` / `cache-key-space` / `external-tool-cost` / `agents-write-sql` | P1-22、附录 A/B/D、17.2 | ✅ 已落地（可选依赖 `--include-optional` 仍红） |
| 11 | **变式题 / 相似题 / pgvector 读路径 / retrieval_metrics** | `questions/variants.py`、`ingestion/retrieval.py`（RRF 混合检索；PG 走 `embedding_vec <=>`，SQLite 回落 JSONB + 余弦）、`retrieval_metrics` 表；`test_variant_vector.py` **19 例** | P1-20、P2-3、7.3 | ✅ 本机已落地；🟡 未上真 PG |
| 12 | **assessment 三表 + 7 路由** | `app/modules/assessment/`：`assessments` / `assessment_items` / `capability_results`；创建/列表/详情/开始/作答/交卷/报告；`test_assessment.py` **30 例** | 9.1、第 10 章、P1-5 | ✅ 已落地（无真实测评数据） |
| 13 | **projects / memory / experiments 模块** | 三模块 + 005 迁移：`projects` / `project_milestones`、`user_memory_facts`、`strategy_experiments` 扩展 + `experiment_assignments`；20 / 18 / 9 例 | 12.3、2.1-B、P2-13 | ✅ 已落地（表与 API 有了，数据未接） |
| 14 | **题型验证器 / UQFP / 图谱树 / 搜索** | `questions/validators.py`（6 类题型确定性校验）、`question_profiles_uqfp` 4 新列、`/knowledge/graph/{tree,search,stats}`、边权/导入；`test_validators_graph.py` 18 例 | P1-7/8/10、3.2–3.3 | ✅ 已落地 |
| 15 | **前端新页面 / PWA / 空间策略** | `frontend/src/modules/{assessment,graph,projects}`、`settings/SpacePolicySection`、`kernel/offline/queue.ts`、`practice/{offline,photo}.ts`；构建 **168 modules** | P1-3/12/13、3.4 | ✅ 构建通过；🟡 无浏览器 E2E |

### 6.2 P0 状态对照（Wave2 后，15 条）

> 只标状态，不改 §三 的人日与条目总数。**Wave1 后 8 关 / 3 部分 / 4 开口**
> （P0-4/10/14 部分，P0-5/11/12/13 开口）；**Wave2 后再关 4 条**（P0-4、P0-5、P0-10、P0-12），
> P0-10 由部分转 ✅；剩余 3 条部分（P0-11/13/14），合计 **12 关 / 3 部分**。

| P0 | 事项 | Wave1 后 | Wave2 后 | 说明（仍未达成项） |
|---:|---|---|---|---|
| 1 | 题目录入 / 批量导入入口 | ✅ | ✅ | 浏览器内点一遍仍未做（无 E2E） |
| 2 | 导师对话页 + 证据联动 | ✅ | ✅ | `hint_level_used` 仍由用户侧产生 |
| 3 | 目标 / 计划 / 任务页 | ✅ | ✅ | 工作台聚合仍是最小实现 |
| 4 | 错题本：自动收录 + 销号 | 🟡 | **✅ 已关闭** | `wrongbook.py` 事件链 + E4/E5 销号 + 统计；无真实用户曲线 |
| 5 | 练习页接调度 | ❌ | **✅ 已关闭** | 练习页消费 `/due` + `/selection/next`；离线队列可重放 |
| 6 | 冷启动第 0 层：先验降级链 | ✅ | ✅ | 四档 + 单测 |
| 7 | 冷启动第 1 层：诊断会话闭环 | ✅ | ✅ | 7 路由 + 停诊规则；无真实会话样本 |
| 8 | 作答后自动排程 | ✅ | ✅ | 真实作答端到端未跑 |
| 9 | 容量账本当时间账本 | ✅ | ✅ | 公式 + 幂等批 |
| 10 | 编排层 + 生产工具注册 | 🟡 | **✅ 已关闭** | `resume` + `Auditor` + token 预算补齐；工具仍 3 个（目录未扩） |
| 11 | 二进制 / 拍照件解析链路 | ❌ | 🟡 部分 | 上传/存储/分类/待确认已通；**真实解析供应商仍关** |
| 12 | 解析失败终态进待确认队列 | ❌ | **✅ 已关闭** | 3 类终态 → `parse_failure` 单，幂等 |
| 13 | 生产库切 PG | ❌ | 🟡 部分 | PG compose + CI `pg-smoke` 已交付；**线上仍 SQLite，未真机切换** |
| 14 | 可观测性 + 备份/恢复 | 🟡 | 🟡 部分 | `/metrics` + 备份/恢复 + timer + runbook 已交付；**恢复演练记录与线上 timer 待核对** |
| 15 | 门禁两件套 | ✅ | ✅ | 配置 Schema + 迁移门禁；许可证门禁另立 |

### 6.3 P1 状态对照（24 条）

> 状态口径：✅ 本波已交付并有单测/构建证据；🟡 部分或依赖真实外部条件；❌ 仍开口。
> 「部分」不写成「关闭」——尤其涉及真实 PG/Redis/供应商/浏览器的验收点。

| P1 | 事项 | 状态 | 落点 / 未达成 |
|---:|---|---|---|
| 1 | 题库筛选 6 维 + 审核页 + 版本历史 | 🟡 | 版本/审核事件只读接口已有；筛选与审核页仍不完整 |
| 2 | 知识库导入 + 解析进度 + 溯源五页 | 🟡 | `library` 页 + `/ingestion/documents` 有；五页合一未做 |
| 3 | 待确认队列与纠错闭环 | ✅ | `pending_confirmations` + `parse_failure` 生产 + accept/reject |
| 4 | 空间管理 / 邀请页 | 🟡 | 后端路由全有；邀请页未做 |
| 5 | 能力画像页 + 能力测评 | ✅ | assessment 模块 + `capability_results` + 报告页 |
| 6 | 证据链可信化 | 🟡 | 练习页自动证据类型/固定提示等级；系统产生 `hint_level` 未全改 |
| 7 | 图库浏览与维护 | ✅ | `graph` 页 / 树 / 边权 / 导入 |
| 8 | 知识库 ↔ 图谱关联 + UQFP 补齐 | ✅ | `knowledge_chunk_links` + UQFP 4 列 + 验证器 |
| 9 | 三种训练模式入口 | 🟡 | 能力训练入口未独立成页 |
| 10 | 题目题型验证器 | ✅ | 6 类验证器 + `quality_evidence` |
| 11 | 学段 / 学科 / 教材元数据 | 🟡 | 配置段与 schema 有；教材元数据未接 |
| 12 | 设置页 extended space 策略 | ✅ | `/settings` 空间策略表单 |
| 13 | PWA 弱网作答 + 拍题入口 | ✅ | IndexedDB 队列 + `PhotoCapture`（≤20 MB） |
| 14 | AQSE 8 维 + 6 类 profile + 冷却 | ✅ | `ranking.py` / `selector.py` + 20 例 |
| 15 | `exam_date` 表 + 间隔裁剪 + exam 独立池 | 🟡 | `exam_dates` + `exam_proximity` 已接；独立池与裁剪未全做 |
| 16 | 6.2.3 幂等批回放 + `caps` 重排 | ✅ | Wave1 已交付（`last_request_key`） |
| 17 | 6.6 负荷保护 + 督促 + 6.3 用途轴 | ✅ | `load/status`、`renegotiate`、`nudge`、`goals.usage` |
| 18 | 云解析开 1 家真通道 + `page_type` + 定价 | 🟡 | `page_type`、定价、上传已做；**真通道仍未开** |
| 19 | 工具注册扩展写操作 + `Auditor` | 🟡 | `Auditor` + token 预算已落地；工具目录仍 3 个 |
| 20 | pgvector 读路径 + 相似/变式 + `retrieval_metrics` | ✅ | 混合检索 + PG 读路径 + 19 例；真 PG 未跑 |
| 21 | PII 跨进程还原 + worker 进 compose | 🟡 | worker 仍靠 systemd；compose 无 worker 服务；PII 跨进程映射未落库 |
| 22 | 许可证 / 引用归档 + `pip-audit` + 附录 D | ✅ | 门禁 + inventory/allowlist + 6 条规则；原文与可选依赖仍待归档 |
| 23 | 定价表 + 月度对账 + CI 成本回归 | 🟡 | 定价 + `/cost/reconcile` 已做；CI 成本回归未做 |
| 24 | compose / CI 的 PG 冒烟与负例 | ✅ | compose PG + CI `pg-smoke`；CI 未真实跑过 |

### 6.4 本轮关闭量估算（**不从 345 里扣**，双轨）

| 类别 | 条数 | 人日（粗估） | 计入依据 |
|---|---:|---:|---|
| 已关闭（交付 + 单测/构建证据） | 约 42–54 | ≈45–60 | P0-4/5/10/12、P1-3/5/7/8/10/12/13/14/17/20/22/24，以及 005 迁移、四模块、前端三类页面 |
| 部分关闭 | 约 18–26 | ≈15–25 | P0-11/13/14、P1-1/2/4/6/9/11/15/18/19/21/23 中已做一半的部分 |
| **合计** | **≈60–80** | **≈60–85** | 占 345 条 ≈17%–23%，占 ≈630 人日 ≈10%–14%；**与 Wave1 累计 ≈105–135 条 / ≈115–155 人日** |

**估算口径（必须连读）**：

1. 人日 = 「写代码 + 补单测 + 跑通构建/迁移」的**交付工日**，不含需求澄清、返工与真机联调；
2. **不代表真实数据验收**：16.1/16.2/16.4/16.5 里依赖真实语料 / 作答 / 账单 / 浏览器的指标仍未验；
3. **不计入本轮的项目**一律按原判定留在缺口里：真实云解析供应商、真 PG 切换与负例实跑、
   真实 Redis/网关、PII 跨进程还原、worker 进 compose、工具目录扩展、CI 成本回归、浏览器 E2E；
4. 「文件在 ≠ 能力在」：每条都要求有单测/构建/命令证据；`pg-smoke` 这种「配置了但没跑」的
   只按部分计，不算关闭。

### 6.5 与 Wave1/分报告的差异

- Wave1 的 842 / 193 / 11 / 50 / 121 是 09:40 的**历史实测**，保留在 §五 供对照；
  **当前基线以本章 1101 / 234 / 15 / 61 / 162 为准**。
- §一/§二/§三 的 **345 条 / ≈630 人日仍按分报告 08:19 原判定保留**；扣减需要逐条重判
  （含 16 章 57 条、附录 81 条的映射），属于下一轮重跑分报告的工作，本轮只做文档同步。
- 双轨读法：**总数看 345，进度看「已关闭累计」**（Wave1 ≈45–55 + Wave2 ≈60–80 = ≈105–135 条，
  占 30%–39%）；不要用「345 − 已关闭」当剩余量，那会重复扣减同一批条目。

---

## 七、波次路线

| 波次 | 周期 | 内容 | 出口条件（可验收） |
|---|---|---|---|
| **Wave1**（已落地 2026-12-05） | 2–3 周 | 冷启动诊断（先验链 + 诊断会话）；自动排程 / 容量账本；编排与工具（`WorkflowRunner` + 3 个生产工具）；读写接口；前端 6 个页面域（导师 / 计划 / 知识库 / 错题本+导入 / 管理 / 报告）；`spaces.settings` Schema；迁移 004；worker systemd 上线 | 单用户可走通「建题 → 作答 → 自动排程 → 导师干预 → 计划任务」；诊断 3 次 session 内出三档粗分类；审批类写操作可 pause→accept（**resume 当时未达成，Wave2 已补**） |
| **Wave2**（已落地 2026-12-05） | 2–3 周 | 二进制解析（上传/对象存储/`page_type`）；解析失败 → 待确认；错题自动收录 / E4–E5 销号 / 统计；练习页接 `/due` + `/selection/next`；AQSE 8 维 + 6 profile + 冷却；负荷保护 / 再协商 / 督促；`Workflow resume` + `Auditor` + token 预算；`/metrics` + 备份恢复 + 成本对账；PG compose + CI `pg-smoke`；许可证门禁 + 6 条附录 D 规则；变式/相似题 + pgvector 读路径 + `retrieval_metrics`；assessment + projects/memory/experiments；题型验证器 / UQFP / 图谱树 / 搜索；前端 assessment / graph / projects / 空间策略 / PWA | 单用户可「拍题 → 待确认 → 入库 → 作答 → 错题销号 → 测评报告」；16.3 有 PG 负例 job；16.4 有 `/metrics`、备份 timer 与成本对账；许可证门禁进 CI。**未达成（转入 Wave3）**：真实供应商、线上切 PG、真实 Redis/网关、浏览器 E2E、恢复演练记录 |
| **Wave3** | V1 收尾，6–10 周 | 真实数据与指标验收（16.1/16.2/16.4/16.5）；真实云解析通道与 PII 跨进程还原；worker 进 compose；工具目录扩写；CI 成本回归与恢复演练；浏览器 E2E；taxonomy 上游数据与许可证原文归档；PG 真机切换与 HNSW 回填 | 16.2/16.5 指标有真实数据可算；成本可回答「这一页花了多少」；PG 负例在真机/GitHub 全绿；一次恢复演练记录在 RTO 内；许可原文归档完成 |

关键路径：**P0-1 → P0-5 → P0-2 → P0-7 → 测评报告页**（沿用 `product-ui.md` §4.4 的关键路径口径）；
Wave1 补到「计划任务」，Wave2 把 P0-5（练习接调度）与测评报告页补齐，**这条链的代码实体已通**；
剩余工作量集中在真实数据、真实外部服务与浏览器 E2E，而不是页面/接口本身。
「考试测评驱动闭环」现在可以从「拍题 → 待确认 → 入库 → 作答 → 销号 → 测评报告」走一遍（无真实供应商时停在待确认）。

---

## 八、复核与引用

- 分报告的硬结论均可复跑，命令见各报告末章「复核命令」（`check_boundaries`、`pytest --collect-only`、
  模型/迁移元数据 dump、`grep`）。本轮合并**未新增分报告取证**；Wave1（09:40）与 Wave2（14:30）
  的实测由 lead 侧执行，命令与数字见 §五 / §六。
- 当前仓库基线（Wave2 实测，2026-12-05 14:30）：
  - `scripts.check_boundaries` → `OK: 0 boundary violations (234 files checked)`（含迁移门禁 + 6 条附录 D 规则）
  - `pytest -q` → `1101 passed, 7 skipped`（1108 collected；15 个业务模块）
  - `alembic heads` → `005_wave2_modules`（唯一 head）；SQLite **61 张表**
  - OpenAPI → **162 条路径 / 192 个操作**；前端构建 **168 modules**（JS 595.71 kB / gzip 177.61 kB）
  - `scripts/license_check` → `PASS: all licenses within allowlist`（默认 22 个直接依赖）
  - 部署：上一版仍在树莓派 `192.168.4.1:8084` / `127.0.0.1:8000` / worker active；
    **本版（168 modules / head 005 / 备份 timer）已构建就绪、将上线**
- 两处与 `docs/VERIFICATION.md` 的口径冲突以代码为准（详见 `acceptance-ops.md` §1.5）：
  `source_block_id` 全仓 0 命中（不是「有列没数据」）；001 迁移的 `data_scope` 只是文档字符串里的清单（无语句级标注）。

---

## 九、分报告与统计口径

| # | 文件 | 覆盖范围 | 条目 | ✅ | 🟡 | ❌ | V1 缺口 | 人日 | 口径要点 |
|---:|---|---|---:|---:|---:|---:|---:|---:|---|
| 1 | [`docs/gap/product-ui.md`](gap/product-ui.md) | 第 2/3/9/10/11 部分 | 127 | 17 | 39 | 47 | 86 | ≈165（160–190） | V1 103 条；逐条中位数 242，去重后 165；7 成落点在前端 |
| 2 | [`docs/gap/learning-engine.md`](gap/learning-engine.md) | 第 4/5/6 部分 | 92 | 32 | 28 | 27 | 55 | 120–145（P0 45–60） | 含 V2 4 / 不做 1；按 92 个可验收点计数 |
| 3 | [`docs/gap/shared-kernels.md`](gap/shared-kernels.md) | 第 7 章（7.0–7.8） | 88 | 43 | 33 | 12 | 45 | 66.0 | S0.5/M1.5/L3/XL8；与 #5 同覆盖 |
| 4 | [`docs/gap/tenancy-architecture.md`](gap/tenancy-architecture.md) | 第 8/12 章 | 66 | 22 | 35 | 9 | 41 | ≈84（含 18 非 V1） | 66 条含 3 条非 V1；与 #5 同覆盖 |
| 5 | [`docs/gap/kernels-tenancy.md`](gap/kernels-tenancy.md) | 第 7/8/12 章（160 行重做） | 160 | 74 | 51 | 30 | 86 | 166.5（120–207） | 另 👻3 / ⚠️2；比 #3+#4 多 6 行，缺口数一致 |
| 6 | [`docs/gap/open-source-orchestration.md`](gap/open-source-orchestration.md) | 第 13/14/15 章 | 115 | 49 | 33 | 21 | 54 | ≈94（78–110） | 含 V2 11 / V3 1；与 #7 的 13–15 章同源 |
| 7 | [`docs/gap/platform-ops.md`](gap/platform-ops.md) | 13–17 章 + 附录 + CI/运维/部署 | 352 | 54 | 50 | 47 | ≈106（主口径）/221（全量） | 171（134–216） | 汇总层；13–15 章沿用 #6，16/17/附录沿用 #8 |
| 8 | [`docs/gap/acceptance-ops.md`](gap/acceptance-ops.md) | 第 16/17 章 + 附录 A–E | 237 | 5 | 17 | 26 | 16 章 52 / 17 章 34 敞开 / 附录 81 | 见 #7（27+9+14） | 16 章另「无数据」9 条；附录按「缺口/无缺口」计 |

> 统计口径补充：
> - **条目**指「可验收点」而非「表格行」；16 章 57 条 = 表格 48 + 正文 9；17 章 58 条按风险行计。
> - **人日**为「补齐到可验收 + 自测」的净人日，含迁移与单测，**不含**前端联调环境、真实供应商开户、
>   商务周期、DBA 与合规流程；各报告尺寸单价略有差异（见 §一 口径差异 #8）。
> - **附录 81 条**属「文档 / 门禁映射」类缺口，已计入条目但不重复计人日（其工作量并入运维/CI 与许可归档）。