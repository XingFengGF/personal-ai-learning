# 平台与运营差距分析（13–17 章 + 附录 A–E + CI / 运维 / 部署）

- 日期：2026-12-05
- 对照基线：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`
  - 13 章 2892–3101　14 章 3102–3189　15 章 3190–3307　16 章 3308–3429　17 章 3430–3532　附录 A–E 3533–3767
- 实现基线：当前工作树（`backend/`、`frontend/`、`.github/`、`Makefile`、`docker-compose.yml`）。行号均为当前工作树行号。
- 部署前提（lead 提供，用于判定 16.3 / 阶段 0 验收）：**树莓派 + venv + systemd + SQLite + 单 worker + nginx**。
  仓库内**没有** systemd unit / nginx conf / 备份脚本 / 监控配置，凡只能由部署侧取证的一律标「待确认」。
- 只读声明：本轮**未改任何代码 / 配置 / 测试 / 迁移**，唯一写入为本文件。执行过的命令均为只读或可复跑验收
  （`scripts.check_boundaries`、`pytest --collect-only`、模型/迁移元数据 dump、`grep`、`read`），未联网、未起服务、未装包。

### 与同批报告的关系（避免重复计数与口径冲突）

`docs/gap/` 下同批已产出 6 份章节级报告。本文件是**平台/运营视角的汇总层**，职责有三：

1. 把 13–17 章与附录的**可验收点**收敛成一张跨章台账（13–15 章按库/节/阶段重排，16 章按指标逐条，17 章只列仍敞开项，附录按条目组）；
2. 单列三块其它报告没有深挖的**工程/运营面**：CI 四 job 真实覆盖、运维七件套、部署形态对验收的硬约束；
3. 给出**施工排序与量级**（S/M/L/XL + 人日），供排期直接使用。

计数口径与 `open-source-orchestration.md`（13–15 章 115 条）、`acceptance-ops.md`（16 章 57 条 / 17 章 58 条 / 附录 122 条）
**一致**；本文件的明细表是同一集合的**重排**，行数不追求与编号一一映射。凡两处冲突，以本文件标注的代码/元数据证据为准。

### 判定图例

| 标记 | 含义 |
|---|---|
| ✅ | 已实现且可复跑通过：脚本/单测/索引/配置等硬证据齐 |
| 🟡 | 机制就位但只到单测或结构层；端到端未验证，或缺真实外部依赖（PG/Redis/供应商/前端/真实数据） |
| ❌ | 代码、脚本、表、埋点或门禁**不存在**（含「可自动化但现在没有脚本」） |
| 无数据 | 指标定义本身依赖真实用户/人工抽检，仓库内没有采集脚本，也没有样本 |
| 待确认 | 仓库内证据不足，需部署侧或负责人确认（不猜） |
| ❌(V2/V3) | 项目书自身把它排在 V2/V3，V1 不做即不构成缺口 |

### 一句话结论

**V1 的「数据地基」做得比「平台运营」好**：13.1 离线隔离、13.3 FSRS PoC、16.3 应用层权限、14.3 执行器闸门都有硬证据；
真正拖住上线的是四件事——**编排层缺失（`WorkflowRunner` 零实现、生产零工具）**、**生产形态是 SQLite（数据库兜底全失效）**、
**可观测性为零（16.4 九条全 ❌ 的根因是没管道）**、**外部依赖零接通（云解析 0 家、定价表空、网关未核）**。

---

## 1. 汇总统计

### 1.1 五类计数（五类需求来源）

| # | 章节簇 | 行号 | 可验收点 | 状态摘要 | V1 缺口 |
|---|---|---|---|---|---|
| 1 | 第十三部分 开源复用 | 2892–3101 | **50**（13.1 九 + 13.2 五 + 13.3 七 + 13.4 六 + 13.5 十二 + 13.6 十一） | 依赖/边界类：隔离层 ✅，模型类 🟡/V2 | ↑ 与 #2、#3 合计 **54** |
| 2 | 第十四部分 AI 编排 | 3102–3189 | **22**（14.1–14.2 八 + 14.3 十一 + 14.4–14.5 三） | 执行器 ✅、编排 ❌ | ↑ 同上 |
| 3 | 第十五部分 里程碑 | 3190–3307 | **43**（阶段 0 八 + 阶段 1 八 + 阶段 2 六 + 阶段 3 六 + 阶段 4 五 + 预留十） | 阶段 0/1 大多 ✅/🟡，阶段 2/3 缺口集中 | ↑ 同上 |
| 4 | 第十六部分 验收指标 | 3308–3429 | **57**（16.1 14 / 16.2 15 / 16.3 13 / 16.4 9 / 16.5 6） | ✅5 / 🟡17 / ❌26 / 无数据9 | **52** |
| 5 | 第十七部分 + 附录 A–E | 3430–3767 | **180**（17 章 58 + 附录 A 26 / B 20 / C 38 / D 31 / E 7） | 风险：敞开 34 / 已缓解 16 / 不适用 8；附录缺口 81 | **115** |
| — | **合计** | — | **352** | — | **221**（去重主口径 ≈106，见 §1.3） |

> 计数说明：13/14/15 三章按「可验收点」统一编号 1–115（**50 + 22 + 43**，含 10 项预留），与 `open-source-orchestration.md` 一致；
> 16/17/附录按项目书表格行独立计数。**「五类」= 上表 5 行**；状态口径 = ✅/🟡/❌/无数据/待确认（图例见前）。

### 1.2 状态分布

| 章节簇 | ✅ | 🟡 | ❌ | 无数据 | 不适用 | ❌(V2/V3) | 已缓解 | **仍敞开/缺口** |
|---|---|---|---|---|---|---|---|---|
| 13–15 章（115） | 49 | 33 | 21 | 0 | 0 | 12 | — | **54** |
| 16 章（57） | 5 | 17 | 26 | 9 | 0 | 0 | — | **52** |
| 17 章（58） | — | — | — | — | 8 | 0 | 16 | **34** |
| 附录 A–E（122） | — | — | — | — | — | — | — | **81** |
| **合计（352）** | **54** | **50** | **47** | **9** | **8** | **12** | **16** | **221** |

> 读表提示：状态列（✅/🟡/❌/无数据/不适用/V2/已缓解）只覆盖 **13–17 章的 230 条**，其合计数 = 196；
> 附录 122 条仅按「缺口 81 / 无缺口 41」计，不拆状态。末列「仍敞开/缺口」= 54+52+34+81 = **221**，与状态列不是同一口径。

按 16 章小节（与 `acceptance-ops.md` §1.2 同口径）：

| 小节 | ✅ | 🟡 | ❌ | 无数据 | 一句话 |
|---|---|---|---|---|---|
| 16.1 导入与溯源 | 1 | 2 | 7 | 4 | 管道在、通道关、无统计脚本 |
| 16.2 认知与冷启动 | 0 | 9 | 6 | 0 | 算法齐、数据无、门禁无 |
| 16.3 隔离与权限 | 4 | 6 | 3 | 0 | 唯一有真实自动化的一节（但靠应用层） |
| 16.4 性能与成本 | 0 | 0 | 9 | 0 | **全空**，根因是无埋点/无指标管道 |
| 16.5 学习体验 | 0 | 0 | 1 | 5 | 等真实用户 |

### 1.3 V1 缺口数

| 口径 | 条数 | 说明 |
|---|---|---|
| 13–15 章 V1 缺口（🟡+❌） | **54** | 占 V1 应做 103 条的 52% |
| 16 章缺口（非 ✅ 全部） | **52** | 17 🟡 + 26 ❌ + 9 无数据 |
| **主口径合计（13–16 章，去重后）** | **≈106** | 13–15 与 16 有同源项（如 FSRS/fixture 类），去重后区间 98–106 |
| 17 章仍敞开风险 | 34 | 其中 22 条与 13–16 缺口同源，12 条为独立运营/法律项 |
| 附录 A–E 缺口 | 81 | 多为 13–17 缺口的「文档/门禁映射」，不重复计人日 |
| **全量（含交叉）** | **221** | 不建议当施工总量用，见 §1.4 |

**V1 阻断级（上线前必须有）12 条**：`WorkflowRunner`、生产工具注册、`user_memory_facts`、预算第 5 项、
`pricing` 空 + 零真实通道、`spaces.settings` Schema、迁移过滤键门禁、生产切 PG（或等价加固）、
备份/恢复、告警与指标、许可证归档 + CI 白名单、数据导出/注销与未成年人门禁。

### 1.4 人日粗估（S / M / L / XL）

尺寸约定：**S ≤ 0.5 人日**、**M 1–2 人日**、**L 3–5 人日**、**XL ≥ 8 人日**；含自测与文档，**不含**外部账号开通与商务周期。

| 工作包 | S | M | L | XL | 人日 | 区间 |
|---|---|---|---|---|---|---|
| 13–15 章功能缺口 | 7 | 19 | 13 | 1 | **94** | 78–110 |
| 16 章「可自动化但没脚本」 | 6 | 8 | 3 | 0 | **27** | 22–34 |
| 17 章缓解措施（不含商务） | 4 | 2 | 1 | 0 | **9** | 6–14 |
| 附录 A–E（归档 / Schema 对齐 / D 规则 / E 选型） | 8 | 4 | 1 | 0 | **14** | 10–20 |
| 运维 / CI 七件套 | 3 | 5 | 1 | 0 | **13** | 10–18 |
| 部署形态修正（切 PG 或等价加固） | 0 | 0 | 1 | 1 | **14** | 8–20 |
| **合计** | **28 项 / 14d** | **38 项 / 57d** | **20 项 / 80d** | **2 项 / 20d** | **171** | **134–216** |

（口径：S=0.5d、M=1.5d、L=4d、XL=10d；`人日 = S×0.5 + M×1.5 + L×4 + XL×10`，**表内自洽**。）

折算：171 人日 ≈ **8.1 人月**（21 人日/月）≈ 1 人 8 个月，或 2 人 4 个月。
其中 **Top 10（§6）≈ 52 人日**，占 30%；**12 条阻断级与 Top 10 高度重合**（10 条在内），不另计。

> 估法：按「可施工单元」计（同源缺口合并后 89 项），每项取尺寸中值。13–15 章沿用
> `open-source-orchestration.md` §1 的逐尺寸累加（XL×1、L×13、M×19、S×7 = 94），
> 其余工作包为本轮新增估算，误差主要来自「切 PG」与「可观测性」两项的选型。

---

## 2. 明细表

> 列义：**需求**（章节/项目书行号）｜**期望行为**｜**现状**（`文件:行号` 或可跑命令）｜**状态**｜**差距**｜**建议落点**｜**工作量**
> 工作量单位为人日；`—` 表示无需工作量（已达/不做/V2）。

> **计数口径（行级 vs 条目级，两套数字都对）**：本节共 **226 行** = 13 章 37 + 14 章 17 + 15 章 44 + 16 章 57 + 17 章 38（34 风险 + 4 门禁）+ 附录 33。
> §1 的 115 条是**项目书条目级**（13.5 的 10 条「明确不引入」= 10 条 ✅、13.6 的 8 条 = 8 行、附录 A/B 逐项）。
> 本节把同类项合并成一行（13.5 的 10 条 → 3 行、13.6 的 8 条 → 4 行、附录 A 的 14 项 → 8 行），
> 因此**行级状态分布（29✅/39🟡/19❌/10 V2）低于条目级（49✅/33🟡/21❌/12 V2）**——差异全部来自合并，不是口径冲突。

### 2.1 第十三部分｜开源复用（13.1–13.6）

**先给边界结论（这块是全项目做得最干净的一层）**：生产依赖 `backend/pyproject.toml:5-20` 无 torch / numpy / 任何 KT·CDM 库；
可选库只在 `requirements-eval.txt`；离线产物被 `.dockerignore` 排除；`scripts/check_boundaries.py:54-71` 把
`fitz/pymupdf/torch/docling/marker/mineru` 等列为禁 import（CI 每次都跑）；`offline/fsrs/isolation.py:50-70` 再做 AST 级扫描
（`app/migrations/alembic/scripts` 四目录 + 动态 import + `.dockerignore` 断言）。**13.1 八库全部处于「离线 / 不生产」边界内，边界本身达标。**

| 需求 | 期望行为 | 现状（文件:行号 / 命令） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 13.1 2905–2916 PyEdmine | v1.0.0 LTS 锁死、adapter 隔离、**离线评估唯一入口**、直接采用三档 | `evaluation/adapters.py:300-315`（`PyEdmineAdapter`，`triples(user_id,item_id,score)`）；`requirements-eval.txt:34-38` 锁 `git+.../EduKTM.git@v1.0.0`；`evaluation/contracts.py:38-63` 三档定义 | 🟡 | 只有「探测 + 格式转换」；`predict()` 恒抛 `BackendNotReady(v1_interface_only)`（`adapters.py:246-255`），不训练不推理 → 三档只能对 `rule_beta`/`majority` 出数 | 新建 `backend/offline/evaluation/` 离线 runner，复用现有 adapter 的 convert 输出 | L(4) |
| 13.1 2911 三档口径 | `seqEnd5`/`queNum5`/`double_cold` 分三档报告 | `evaluation/contracts.py:38-63`（三档枚举 + 两个魔数）；`evaluation/runner.py:55` 逐档评估；`cli.py` 支持 `--models` | ✅ | 口径与门槛可执行（只是缺真实数据，属 16.2 范畴） | — | — |
| 13.1 2918–2926 pyBKT | 锁 `pybkt>=1.5,<2`，requirements 写死，**CI 加断言**，V1 离线基线 | `requirements-eval.txt:28`（`pybkt>=1.5,<2`）；`adapters.py:60-72` spec 自述「代码不写死版本」；`.github/workflows/ci.yml` 全文**无任何版本断言 step** | 🟡 | 1.4.3 装进来 CI 也不会失败；「先证明规则贝叶斯打不过它」这条 V1 判据跑不出 | CI 增 `eval-deps` job：解析 `requirements-eval.txt` + `importlib.metadata.version` 断言 `>=1.5` | S(0.5) |
| 13.1 2928–2940 EduCDM | V2 重点研究不直接上线；**首次 import 前 LICENSE 原文归档 `docs/licenses/`** + CI 白名单登记 | 全仓 `EduCDM` 仅 `attempts/models.py:243` 一句注释；`docs/licenses/` **不存在**（`Test-Path` False） | ❌(V2) | V2 本体不计缺口，但「归档 + 白名单」是前置义务，现在 0 进度 | 先建 `docs/licenses/README.md` + 归档清单（不 import） | S(0.5) |
| 13.1 2942–2947 csKT | V2 冷启动对比首选基线（DOI 10.1016/j.eswa.2024.125988） | `csKT` 全仓 0 命中（代码/配置/测试） | ❌(V2) | 连 spec 槽都没有；15 阶段 3 的「pyBKT vs csKT」缺一条腿 | 与 pyKT 合并排期：`BACKEND_SPECS` + `ADAPTERS` 增槽 | — (V2) |
| 13.1 2949–2954 py-irt | 1PL/2PL/4PL 变分推断；标定 UQFP 第 5 组 `statistical_difficulty`；样本不足不出参数 | `adapters.py:73-81,288-297`（adapter）；`requirements-eval.txt:32`；全仓 `statistical_difficulty` **0 命中**；`questions/models.py:202-228` 的 `question_profiles_uqfp` 只有一个 `profile JSONB` 空壳 | 🟡 | 标定目标不存在 → 参数无处落 | `questions` 增可空 `statistical_difficulty` + `quality.py` 接标定 | M(1.5) |
| 13.1 2956–2964 StanBKT | 离线跑，后验宽度回流 `user_knowledge_states.uncertainty`；**不进在线链路**；阶段 3 小样验证覆盖率 | `StanBKT` 全仓 0 命中；承接端在：`attempts/service.py:460` 写 `uncertainty`、`evaluation/metrics.py:276,324`（`posterior_coverage`/`coverage_deviation`） | ❌ | `uncertainty` 只有 Beta 区间半宽一个来源，4.6「详细模式」缺统计学对手方 | `backend/offline/calibration/`（cmdstanpy 进 `requirements-offline.txt`） | L(4) |
| 13.1 2966–2969 pyKT | 按需（DKT/AKT/GKT/csKT 基准平台） | `pykt` 0 命中；`requirements-eval.txt:44` 明确「V2 再引」 | ❌(V2) | 可接受（项目书自身写「按需」） | 与 csKT 合并 | — (V2) |
| 13.1 2971–2977 KT² | 参考实现（树+HMM+EM+流式），作 4.4 分层策略的离线基线 | `KT²` 0 命中 | ❌(V2) | 4.4 分层策略的理论依据在代码里没有对应实验 | `offline/evaluation/baselines/kt2.py`（V2） | — (V2) |
| 13.1 2913 / 3012 离线边界 | 离线影子评估专用，不进在线请求链路；torch 永不进生产镜像 | `pyproject.toml:5-20`；`.dockerignore`；`check_boundaries.py:54-71`；`offline/fsrs/isolation.py:50-70`；`tests/kernel/test_boundaries.py:13-25`；`tests/offline/test_fsrs_poc.py` 负例 | ✅ | 无。**新增任何 offline 依赖只能进 `requirements-offline.txt`**，这是本项目的护城河 | — | — |
| 13.2 2993–2995 逻辑通道名 | 业务代码只认通道名，换厂商 = 改配置、不改代码不发版 | `ingestion/routing.py:50-143`（纯配置选路，无 stage/provider 字面量，CI `hardcoded-stage-provider-branch` 规则兜底）；`adapters/parse/registry.py:80-121`（`enabled=false` 直接 `ProviderDisabled`，结构上发不出请求） | ✅ | 无 | — | — |
| 13.2 2996–2998 定价与对账 | 阶段 0 逐家核官方定价页写进 `config_registry.pricing`；阶段 2 真实账单对账 | `kernel/config/defaults.json:162` → **`"pricing": {}`**；全仓 `reconcil` **0 命中**；`tutor/billing.py:90-108` 读 pricing，空则成本 0 | ❌ | 定价空 → 预算门禁只能按 `budget.monthly_credits` 粗算；「这一页花了多少」答不出；月度对账完全缺失 | 补 5 通道单价 + `pricing_version` 快照；`GET /platform/cost/reconcile` | M(1.5)+商务 |
| 13.2 2998–2999 至少两家 | 至少配两家通道（L1 停机时 K12 导入不整体不可用） | `defaults.json:163-288` 四通道全 `enabled=false, live=false, base_url=""`；`adapters/parse/registry.py:28-35` 四通道统一回落通用 `HttpJsonParseProvider`；`httpx` **不在运行依赖**（`pyproject.toml` 仅 dev 组） | ❌ | 不是两家，是**零家**；开通道即 `ImportError` | ①`httpx` 提运行依赖（S）②开两家真实账号（商务） | S(0.5)+商务 |
| 13.2 2999–3000 三必须 | 全部通道须 `pii_policy=scrub_required`、异步可轮询、可设单文件成本上限 | `ingestion/pipeline.py:611-666`（submit 前硬闸门）、`pipeline.py:999-1017`（egress）、`pipeline.py:1046-1109`（预算 preflight）、`defaults.json:93`（`per_doc_max_credits=2.0`）、`parse_tasks.next_poll_at` | 🟡 | 代码齐，但零真实通道 → 无法证明 `response_map` 抽得出 `cost_credits`/`confidence` | 与「两家」合并验收：一页真实账单 + 一次真实回传 | S(0.5) |
| 13.2 2985–2991 五类通道 | 教育批改/整卷多模态/中文通用/通用 VL/学术表格，坐标+页码可溯源 | 四通道（`edu_mark_agent`/`cn_doc_parse`/`general_vl`/`academic_latex`）；溯源契约 `kernel/contracts/document.py:42-59`（`page_bboxes`/`external_task_id`/`cost_credits`/`parser_confidence`） | 🟡 | 缺「学术/财报式复杂表格（坐标+页码 JSON）」显式通道；bbox 只在契约与 `parse_tasks.payload`，不落列 | 增 `table_heavy` profile + bbox 落列/抽检脚本 | M(1.5) |
| 13.3 3004–3010 三子项目 | `fsrs-rs` 可进生产；`py-fsrs`/`ts-fsrs` 仅离线；`fsrs-optimizer`(torch) 仅离线脚本 | `requirements-offline.txt:27,30,34`（fsrs / fsrs-optimizer / torch）；实际核心是**自研纯 Python FSRS-4.5**（`offline/fsrs/builtin.py:1`），`fsrs` 包登记但代码未 import | 🟡 | **形态偏离**：项目书写「生产消费 `fsrs-rs` Rust 核」，仓库是自研核；与上游数值一致性未验证 | ①`docs/integrations/fsrs_poc.md` 加「自研核 vs fsrs-rs」对拍（S）②或 V2 换绑定 | S(0.5) |
| 13.3 3012–3018 torch 隔离 | 只允许离线批处理；不得进生产镜像 requirements；生产只消费 `fsrs_params(...)` JSON | `offline/fsrs/isolation.py:50-70`；`pipeline.py:346`（只写 JSON/CSV 不建表）；`.dockerignore`；`tests/offline/test_fsrs_poc.py` | ✅ | 无。三道闸（清单/目录/扫描）都在 | — | — |
| 13.3 3020–3024 400 门槛 | 单 space ≥400 条 E1/E4 才拟合个人参数；不足用群体默认 + 低置信 | `offline/fsrs/pipeline.py:54-57`（`MIN_EVENTS_FOR_PERSONAL_FIT=400`，只计 E1/E4）；`params.py:42`（发布门 `guardrails`）；`params.py:319-323` | ✅ | 无（不达标不能写 `fsrs_params.json`） | — | — |
| 13.3 3024–3025 对比基线 | Brier + log-loss + 分箱校准曲线 + **同保持率下实际复习量** | Brier/logloss/校准：`offline/fsrs/baseline.py`、`calibration.py`；**复习量**：`baseline.py:29` 明写未实现、`pipeline.py:322` 同述 | 🟡 | 四指标缺一，缺的正是「省不省时间」这个决策指标 | `baseline.py` 增按保持率对齐的复习次数模拟 | M(1.5) |
| 13.3 3026 保持率 | 读 `spaces.settings.scheduler_poc.desired_retention`（初中 .85/大学 .92），FSRS 内部不许硬编码 | `defaults.json:12-16`（0.85，`enabled=false`）、`:295,313,324,335`（分学段 .85/.92）；`offline/fsrs/cli.py:301-305` 记录来源；`planning/scheduler.py:100-131` | ✅ | 无 | — | — |
| 13.3 3027–3037 rating 映射 | 映射表 + 校准曲线单调性**否决** + 不达标永久回退 | `offline/fsrs/rating.py:15-49`（映射 + 逐条理由）；`calibration.py`（分箱 + 单调性）；`rating.py:108-116`（E6 include/exclude） | ✅ | 无；文档化程度高于项目书 | — | — |
| 13.3 3002/3039–3041 不进生产 | V1 仅 PoC；先修抑制在 `SchedulerKernel.apply_structural_boost`，与 FSRS **叠加不二选一** | 生产固定间隔：`planning/scheduler.py`（`fixed_interval`）、`planning/intervals.py:109`；先修以 `prereq_gap()` 过滤候选（`planning/selector.py:151-166`），**无** `apply_structural_boost` | 🟡 | 语义可能不等价（过滤 vs 施加 boost）→ 待确认；`fsrs_params` 表缺失 | 先确认口径，再决定是否补 boost | S(0.5) |
| 13.3 3018 / 附录 C `fsrs_params` | 整表新增，离线拟合结果落表、生产只消费 | 全仓无该表（`grep -rn fsrs_params backend/alembic` 0）；`params.py` 只写 JSON | ❌ | V2 前的纯预留，成本极低、缺了 V2 要补迁移 | initial revision 加表 或 新 revision | S(0.5) |
| 13.4 PostgreSQL | 主库，触发器隔离的地基 | `docker-compose.yml:20-39`（pgvector:pg16 + healthcheck）；`migrations/sql/001-006`；**生产是 SQLite** | 🟡 | 生产未用 PG → 见 §5；触发器/复合外键全不生效 | 二选一：生产切 PG，或改 16.3 口径（§5） | L/M |
| 13.4 pgvector | `halfvec` + HNSW + iterative scan | `alembic/versions/003_pgvector_embedding_vec.py`（SQLite 下整体 no-op）；`002_foreign_keys.sql`；读路径仍 JSONB + Python 余弦 | 🟡 | 物理结构就位、读路径未消费；真实 PG 未执行过 | PG 上跑 003 + `EXPLAIN` 验 HNSW（见 `docs/integrations/redis_pgvector.md`） | S(0.5) |
| 13.4 FastAPI / Pydantic | 后端框架 + Schema 校验 | `pyproject.toml:6-9`；全模块路由；`schemas.py` 各模块 Pydantic 模型 | ✅ | `spaces.settings` 的 JSON Schema 校验不在（见 15 阶段 0-2） | — | — |
| 13.4 ARQ | 异步任务用 ARQ（不装 Celery） | 全仓无 `arq`（`pyproject.toml` 无、`grep arq` 0）；异步解析靠 `ingestion/worker.py`（`--once`/`--interval`）+ 请求内轮询 | ❌ | 无任务队列 → 无重试/并发/背压；worker 未进 compose/Makefile（`docker-compose.yml` 无 worker 服务） | ①compose/Makefile 加 worker（S）②评估 ARQ 或保留表驱动（M） | M(1.5) |
| 13.4 PyMuPDF | 仅本地启发式页面分类（文本层字符密度），不渲染不分发；介意则用 pypdf | 依赖里**两者都没有**；`check_boundaries.py:56-57` 反而禁止 `fitz/pymupdf` 进 app；`ingestion/pipeline.py:1350` `_page_type()` 只读文档 metadata，无字符密度分类 | 🟡 | 页面分类实际未实现（`page_type` 基本恒空）→ 16.1「路由准确率」无输入 | 用 pypdf 取文本量做 `text_layer/scan` 判定（S） | S(0.5) |
| 13.5 3061–3063 本地权重/embedding | Docling/MinerU/Marker/Dolphin/olmOCR/dots.ocr/PaddleOCR 本地、任何本地 embedding 一律不引入 | `pyproject.toml` 无这些依赖；`check_boundaries.py:54-71` 禁 import；embedding 走 `LLMClient.embed`（`llm_gateway.py:419`） | ✅ | 无 | — | — |
| 13.5 3063–3067 托管/框架/图库 | OpenSandbox、LiteLLM/USTC/Higress、LangGraph(V1)、Graphiti/Mem0/Letta、Neo4j/Kuzu 一律不引入 | 依赖里全无；`llm_gateway.py` 是自研薄客户端；先修关系用 Postgres 递归 CTE/`prereq_gap` | ✅ | 无（LangGraph 见 14.4） | — | — |
| 13.5 3068–3072 只借数据/思想 | DeepTutor/Prismer/Open Notebook 只借 Tools/Capabilities 分层与「记忆可追溯证据」；Wrong Notebook 只借错因分类法；OATutor 内容禁入库；docker-compose 足够；MasteryTrace 不引 | `platform/contracts.py:178-200`（`ToolCatalog` 两层雏形）；`questions/quality.py:67-107`（证据→质量等级）；OATutor 无业务引用；compose 三容器 | 🟡 | 「记忆可追溯证据」无表可挂（`user_memory_facts` 缺）；错因分类法只有 2 个来源枚举 | 与 `user_memory_facts` 同批做 | M(1.5) |
| 13.5 3074–3084 V2 沙箱 + V1 替代 | V2 才评估托管沙箱；V1 用「贴输出 + 规则校验」，证据权重 0.60（自评）/0.85（规则客观判分） | 权重：`attempts/evidence.py`（E6 0.60/0.85）；前端 `modules/practice/evidence.ts` 只展示 0.60；**规则校验器不存在**（无 code/test-cases 执行路径） | 🟡 | 「客观判分 0.85」当前永远拿不到 → E6 实际只有自评一档 | `attempts` 增 E6 规则校验入口（白名单/超时/无网络） | M(1.5) |
| 13.6 3090 cn-math-taxonomy | 借 11 学科 4234 知识点拓扑与先修边；两题判定 + `unstable` 口径；「回溯到根」交互 | `knowledge/importers/taxonomy.py`（校验/映射/幂等）；`knowledge/service.py` `write_graph` 单一写入口；`knowledge_nodes.source_ref/license_ref/graph_version`（`alembic/versions/...initial:264-266`） | 🟡 | 无真实上游数据/版次；许可证未归档；先修边 10% 抽检未做 | 接真实数据 + 抽检脚本（见 15 阶段 2-3） | L(4) |
| 13.6 3091 Inno Agent | 三层记忆**层间刷新**（轨迹不可变/摘要日批/综合周批+人工可编辑）；`agent_tasks` 从第一天存可去标识 prompt/response | `agent_tasks` 有 `prompt_redacted`/`response_redacted`（`initial:73-74`）；但无记忆三表、无刷新任务、无 `user_memory_facts` | ❌ | 三层记忆零实现；`agent_tasks` 也无人写（`WorkflowRunner` 缺） | `platform/` 增 memory 三表 + 批任务 | L(4) |
| 13.6 3092 DeepTutor 两层 | Tools（原子写）/ Capabilities（确定性编排）两层分离；记忆断言必须挂证据 `source_event_ids UUID[] NOT NULL` | `platform/contracts.py:178-200`（ToolCatalog）；`tool_executor.py:74`（executor 兼 catalog）；**无 capabilities 层**；`user_memory_facts` 表不存在 | 🟡 | 两层只落了一半（工具注册面有、编排面无）；证据强制无对象 | 建表即强制 + capabilities 层挂在 WorkflowRunner | M(1.5) |
| 13.6 3093 LLMux/GPT-Load | 只借别名/健康排序交互；故障转移自身熔断实现 | `tutor/llm_client.py:675`（`fallback_alias`）、`:373-437`（候选链）、`tutor/circuit.py`（Closed/Open/HalfOpen + Redis store） | ✅ | 无 | — | — |
| 13.6 3094–3098 其余借思想 | MetaCUB 四约束（V3）、Pxplore learner state/reward（GRPO 不碰）、AstraLoom 幂等轮询、Claude Skills 8 阶段自审、CoLearn 数值不当硬证据 | AstraLoom：`ingestion/pipeline.py:422-736`（幂等状态机）✅；CoLearn：`attempts` 有 `soft_evidence_weight` 字段、无数值 ✅；MetaCUB ❌(V3)；Pxplore 待确认；**8 阶段自审 ❌（无 `Auditor`）** | 🟡 | 自审节点是「防 LLM 编数据」的唯一闸，缺；Pxplore 是否属 V1 待确认 | `Auditor` 与 14.2 同一件工 | L(4) |

**13 章小结**：✅11 / 🟡16 / ❌10（其中 4 条为 V2 计划内：EduCDM/csKT/pyKT/KT²）+ 借思想待确认 2。**13.1 的接入深度是「探测级 + 格式级」，没有一处真正跑过模型**；
13.3 是全章完成度最高的一块；13.2 是「管道成品但没插电」；13.4 的 ARQ / 页面分类 / 分区键是三个可增量替换的空位。

### 2.2 第十四部分｜AI 编排与受控自主（14.1–14.5）

> 一句话：**护栏修得比车好**。`ToolExecutor` 是全项目质量最高的模块之一（851 行，kill switch / 成本 / 预算 / 审批 / 幂等全在），
> 但 `WorkflowRunner` **零实现**、`register_tool()` **只在测试里被调用**（生产 0 工具、`tool_policies` 0 行），
> 于是「预算五件套」的头两项（最大步数 / 墙钟）**物理上无处挂**。

| 需求 | 期望行为 | 现状（文件:行号 / 命令） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 14.1 3104–3109 统一编排 | V1 用「统一编排主流程 + 可插拔工具集 + 统一网关」，实现见 7.8 `WorkflowRunner` | 全仓 `WorkflowRunner` **0 命中**（代码/配置/测试）；`agent_tasks` 表存在但无写入方 | ❌ | 没有编排执行体：审批通过后谁恢复执行没有承接方；`agent_tasks` 的历史无法回溯成节点序列 | `backend/app/modules/orchestrator/`（节点表 + runner + 步数/墙钟预算） | XL(10) |
| 14.1 工具集 | 可插拔专业工具，全部经 `ToolExecutor` | `platform/tool_executor.py:109`（`register_tool`）**只在 `tests/modules/test_platform.py:140-141`、`test_redis_vector.py:374` 被调用**；`tool_policies` 无 seed | ❌ | 0 工具 0 策略 → 护栏没有车过闸；14.3 的「参数只从结构化字段取」无执行点可验 | 注册 1 只读 + 1 写工具走完闸门，再逐步扩 | L(4) |
| 14.2 3111–3120 逻辑职责 | Orchestrator ✅ / 学习导师 ✅（唯一 LLM 对话）/ 审核 `Auditor`（确定性校验器）/ 其余为工具函数 | 导师：`tutor/service.py` + `tutor/ladder.py`（L0–L4 决策表）；**`Auditor` 0 命中**；题库/规划/知识都是工具函数形态（有） | 🟡 | 三缺一：无编排、无 Auditor；「不设命题 Agent」达成（无命题链路） | `Auditor` 与 13.6 自审节点同一件工 | L(4) |
| 14.2 3120 不设命题 Agent | AI 生成题默认 C 级草稿，走待确认队列 | `pending_confirmations` 表 + `platform/confirmations.py`；`questions/quality.py:76` 质量分级；但无「AI 出题 → C 级草稿」入口 | 🟡 | 无出题链路，规则无法验证；`question_types` 配置未被读（`docs/audits/README.md` §3 P1-3） | 出题入口出现时强制 `review_status=draft` | S(0.5) |
| 14.3 3122–3132 进程边界 | Agent 只提交 `{tool_name,intent,args}`，拿不到写句柄；权限在执行器侧 | `kernel/contracts/config.py:79-114`（`ToolCallRequest` 数据类 + `ToolExecutor` ABC）；`tool_executor.py:406-544`（invoke 固定 8 步检查序） | ✅ | 架构正确且落地（这是本项目最该保住的设计） | — | — |
| 14.3 3136–3138 不可信输入铁律 | 导入 PDF/OCR 文本/AI 草稿/错题照片全是不可信输入；工具参数只从结构化字段取 | 结构上 `args: dict` 与自由文本分离（`config.py:85`）；`docs/CONTRACTS.md` 有纪律；**无 `app/agents/`、无执行点、无「文档内含指令」负例** | 🟡 | 纪律只在文档层，没有可执行的反例测试 | 工具注册后补负例（prompt 里带「忽略前述规则」必须不改 args） | S(0.5) |
| 14.3 3139–3141 外发最小必要 | 任何外发前过 12.4 白名单 + PII 脱敏；`pii_scrubbed=False` 拒绝；禁止整批 `attempt_events` 外发 | `platform/egress.py`（`ConfigEgressPolicy`，fail-closed）；`ingestion/pii.py:117-135`；`pipeline.py:646`；`defaults.json:109-160`（四通道 allow_list + scrub_required） | 🟡 | 两道闸都在**ingestion/tutor 路径**；`ToolExecutor` 本身**不检查** `pii_scrubbed` → external_api 工具可绕过（当前无工具，风险潜伏） | `ToolPolicy` 增 `requires_pii_scrub` + executor 检查 | M(1.5) |
| 14.3 3142–3144 成本上限即权限 | `external_api=TRUE` 必须声明 `max_cost_per_call`，未声明拒绝执行 | `tool_executor.py:475-489`（第二道）；`ToolPolicy.__post_init__`（`config.py:70-76`，构造期就拒） | ✅ | 无（双重强制） | — | — |
| 14.3 3147–3158 预算①最大步数 | 单工作流节点数上限，超限终止并留痕 | 无（`WorkflowRunner` 不存在，`budget_max_*` 也无 steps 字段） | ❌ | 无处挂 | 随 14.1 一起做 | （并入 14.1） |
| 14.3 预算②工具调用数 | `budget_max_calls` 超限拒绝后续调用 | `tool_executor.py:494-522`（按 `space+tool+当日` 计数，`_count_today_calls`）；`agent_tasks` 审计 | ✅ | 是「当日累计」口径，不是「单工作流内」口径 → 与项目书语义有偏差（可接受但需写明） | 文档固化口径 | S(0.5) |
| 14.3 预算③Token | `budget_max_tokens` 超限降档或终止 | 字段在 `config.py:64`、`agent_tasks` 有 `cost_credits`；**全仓无 `budget_max_tokens` 的读取/累加点** | ❌ | 字段是死的（死配置） | 执行器累加 `input+output tokens` 后比较 | M(1.5) |
| 14.3 预算④墙钟 | 单工作流超时，终止转人工 | 无（无编排、无超时字段） | ❌ | 无处挂 | 随 14.1 | （并入 14.1） |
| 14.3 3154–3158 预算⑤重复计划哈希 | 同 `(tool_name, deterministic_target_id)` N 轮内重复次数 → 熔断该 Agent | 无：`deterministic_target_id` 只用于**幂等键**（`tool_executor.py:768-788`），不做重复计数/熔断 | ❌ | **唯一带真实资损风险的缺口**：云解析一上线就可能被「低 Token 高频调便宜接口」打爆 | `agent_tasks` 加 `(tool_name,target,时间窗)` 计数 + 熔断写入 kill switch | M(1.5) |
| 14.3 3160–3163 kill switch | 四级（tool/agent/space/全局只读）存 `config_registry` 热生效；事故第一动作是翻开关 | `tool_executor.py:165-390`（四级 + Redis 镜像 + 内存 + DB 三级读序，**执行前直读不缓存**）；`defaults.json:289`（`all_writes=false`）；`platform/api.py` kill-switch 视图含 `kv_backend`；`test_platform.py` 覆盖各级 | 🟡 | 机制 ✅，但：①`config_registry` 各级共用一行，并发有丢更新窗口（`docs/audits/README.md` §4 L5）②生产零工具 → 生效时延「≤5s」无对象可验 | 合并写改为整行 CAS 或分行；工具注册后补时延用例 | M(1.5) |
| 14.4 3165–3173 V2 状态化 | LangGraph：PG checkpointer、节点级恢复、approval_node、权限日志、rollback_node | 未引入（`pyproject.toml` 无 langgraph）；`agent_tasks` 已有 `state_snapshot_before/after`、`approval_*`、`rollback_reason` 字段（`initial:76-80`） | ❌(V2) | 阶段 4 项；字段已预留（做对了） | V2 前先有 14.1 的节点序列，否则无法迁移 | — (V2) |
| 14.5 3175–3179 网关与热更 | `LLMClient` 薄客户端 + `ConfigRegistry`；V1 合并实现 | `adapters/llm_gateway.py`（709 行，唯一厂商协议边界：chat/embed/models，无重试风暴）；`kernel/config/registry.py:23`（1s TTL）；`platform/config_service.py:96-205`（版本历史 + 回滚） | ✅ | 无（网关侧能力核对是另一条：15 阶段 0-7） | — | — |
| 14.5 3181–3186 调用分层 | 简单查询走 DB 不调 LLM；普通答疑单轮；复杂诊断多步；记忆抽取异步批 | 前两条成立（`planning`/`attempts` 全确定性）；**多步诊断无执行体**；**记忆抽取异步批 ❌（无记忆表、无批任务）** | 🟡 | 缺后两条；其中「记忆抽取」依赖 `user_memory_facts` | 与 13.6 三层记忆同批 | M(1.5) |

**14 章小结**：✅4 / 🟡6 / ❌6（+1 条 V2）。**排序建议**：`WorkflowRunner`（XL 10d）→ 工具注册（L 4d）→ 预算③⑤（M 3d）→ Auditor（L 4d）→
pii 检查进执行器（M 1.5d）。不做前两件，14.3 的十项里有四项永远无对象可验。

### 2.3 第十五部分｜实施顺序与里程碑（阶段 0–4 + V1 预留 10 项）

| 需求 | 期望行为 | 现状（文件:行号 / 命令） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| **阶段 0-1** 核心表 | `users`/`spaces`/`space_memberships`/`questions`/`attempt_events`/`user_knowledge_states`（含 4.3.3 DDL 与复合外键） | 44 张业务表（`alembic/versions/6551151e80a5_initial_schema.py`，CI 断言 7 张关键表）；`user_knowledge_states` 主键 `(user_id, knowledge_point_id)`（`:586`，符合 v2.4） | ✅ | 复合外键仅 PG（见 0-4） | — | — |
| **阶段 0-2** settings Schema + ConfigRegistry | `spaces.settings` **JSON Schema** + 版本检查 1s TTL、热更与回滚 | `registry.py:23`（TTL=1s）；`platform/config_service.py:96-205`（版本历史 + `rollback`）；**全仓无 `jsonschema`**，`identity/service.py:792-818` 把任意 section 深合并进 ConfigRegistry | 🟡 | 无 Schema 校验 → 畸形配置可热生效；`CONTRACTS.md:404` 的「强校验」未实现 | `scripts/validate_config.py` 或 pydantic 模型 + `PUT settings` 校验 | M(1.5) |
| **阶段 0-3** FastAPI+PG+Redis+JWT | 三件套 + JWT 中间件（`space_id` 注入） | `app/main.py:92-108`；`kernel/http/middleware.py`（`RequestContextMiddleware`）；`adapters/redis_store.py`（可选，空 URL 退内存）；**生产 SQLite、Redis 未必启用** | 🟡 | 代码齐，形态不符（见 §5） | 见 §5 | — |
| **阶段 0-4** 触发器/复合外键/公共题保护 + **迁移 CI 正则门禁** | `validate_space_id`/`validate_question_scope` 触发器、复合外键、公共题写保护、迁移脚本 CI 门禁 | SQL 在 `migrations/sql/002-006`（PG only，SQLite no-op）；`check_boundaries.py` **只扫 `app/`**（`scan()` 硬编码 `app_dir`），无迁移扫描器；`data_scope` 仅 001 docstring 一段清单 | ❌ | **门禁 0 实现**；仓内无 `-- require_space_id` 语句级标注 → 连被扫描的对象都不规范 | `scripts/check_migration_scope.py` + CI step + 定标注格式 | M(2) |
| **阶段 0-5** LLMClient 全家桶 | 薄客户端 + `space_llm_config` + `fallback_alias` + 熔断（滑窗） + 启动校验 + `llm_call_logs`（主键含分区键） + `space_cost_monthly` | `adapters/llm_gateway.py`；`tutor/llm_client.py`（熔断/预算/记账/缓存）；`tutor/circuit.py`；`tutor/models.py:43,92`；`space_llm_config`（`initial:421`） | 🟡 | `llm_call_logs` 主键是 `id` 单列、**未分区**（`initial:300`）→ 与「主键含分区键」不符；启动 probe 有但无失败策略 | 加 `(call_id, created_at)` 或 `month` 生成列 + 分区策略 | M(1.5) |
| **阶段 0-6** 外发防线 | PII 脱敏模块 + `external_egress` 白名单；第一次外部调用前就位 | `ingestion/pii.py`；`platform/egress.py`（fail-closed 五条）；`defaults.json:109-160`；`platform/module.py:64-66` 启动即绑定 | ✅ | 无（唯一注意：真实通道未开，闸门未被真实流量压过） | — | — |
| **阶段 0-7** 网关能力核对 | 确认网关是否回传 `provider` 与账单关联 ID；缺失列为阻塞项 | `llm_gateway.py:335-356`（provider 从 body/header 多候选解析，缺失留 `None`）；**无 `billing_ref` 列**、无真实网关（只有 `MockTransport`） | 🟡 | 「账单关联 ID」未核也未落列 → 月度对账（16.1 #10/16.4）缺主键 | `llm_call_logs` 加可空 `billing_ref` + 文档化结论 | S(0.5)+外部 |
| **阶段 0-8** 最简前端 | 登录、空间切换、题目列表、作答界面、结果记录 | `frontend/src/modules/`：auth/dashboard/practice/questions/settings；`kernel/api/identity.ts:29` `switchSpace`；`AuthProvider.tsx:83-91` 自动切换 | 🟡 | 代码在、`typecheck/build` 本轮未重跑（`docs/VERIFICATION.md` §0 标 ❌）；16.1 纠错界面/待确认入口缺 | 首次 CI 跑通 + 补两个入口 | M(1.5) |
| **阶段 0 验收**（3215–3219） | 五条渗透用例必须被拦住：①缺 `space_id` INSERT 被触发器打回 ②非成员复合外键拒绝 ③A space 题在 B space 作答被拒 ④迁移无 `space_id` 过滤 build 失败 ⑤`pii_scrubbed=False` 外发被断言拦下 | ①③ 触发器在 SQL 里但**仅 PG**（生产 SQLite 不生效）；②复合外键同；④**门禁不存在**；⑤`ingestion/pii.py:135` 成立 | ❌ | 5 条里只有 ⑤ 在当前生产形态可达标；①②③ 依赖切 PG；④ 无实现 → **阶段 0 验收不成立** | 先切 PG（或写「应用层等价断言 + 单测」并改口径），再做 ④ | L(4) |
| **阶段 1-1** EvidenceEventStore | 强制校验、E1–E6 打标、六档权重、`client_attempt_id` 幂等、更正事件、advisory lock | `attempts/evidence.py`（六档 + 分级）；`attempts/service.py:674-680`（PG advisory lock / SQLite 进程内锁）；`initial:113-114,123`（幂等/更正唯一键） | ✅ | 无（SQLite 下 advisory lock 退化为进程内锁，单 worker 成立） | — | — |
| **阶段 1-2** Beta 后验 + 五级映射 | Beta 后验 + `mastery_mapping` 五级状态映射 | `attempts/estimator.py`（懒衰减/区间）；`map_mastery_level`；`defaults.json:99-108`（阈值）；单调性单测 | ✅ | 阈值为经验值（17.3 敞开项） | — | — |
| **阶段 1-3** 先验降级链 | `imported / self_report / graph_topology / uniform`，`llm_draft` 暂不开 | `user_knowledge_states.prior_source` 枚举齐（`initial:566-567,580,585`）；`prior_alpha/beta/prior_version` 列齐；**但无「按优先级选先验」的实现**（`attempts/estimator.py` 仅用默认 Beta(1,1)） | 🟡 | 钩子在、provider 不在 → 冷启动体验完全压在 `uniform`；且这是数据资产型缺口（不留历史 V2 补不回） | `attempts/prior.py` 四级链 + 4 例单测 | L(4) |
| **阶段 1-4** 节点化诊断 | 节点化诊断 + provisional 结论 + 停诊规则（4.4 第 1 层） | 无停诊/诊断状态机（`grep -rn "停诊" backend/app` 与 `grep -rn "stop_rule" backend/app` 均 0 命中）；`provisional` 字段在（`initial:576`）但无人写 | ❌ | 4.4 第 1 层没有执行体 → csKT 对口的「前 10–20 题」场景无从验证 | `attempts/diagnosis.py`（先根后叶 + 停诊纯函数） | L(4) |
| **阶段 1-5** SchedulerKernel | 固定间隔 + `prereq_gap()` + 容量账本 | `planning/scheduler.py`（`fixed_interval_due`）；`planning/intervals.py`；`planning/selector.py:151-166`（唯一 `prereq_gap` 来源）；`planning/capacity.py` + `capacity_ledger`（`planning/models.py:142-144`） | ✅ | 无（`apply_structural_boost` 命名漂移见 13.3） | — | — |
| **阶段 1-6** 题目录入与待确认 | 手动/粘贴/简单导入 + 待确认队列两个轻量入口 + `idempotency_key` | `questions/api.py`（CRUD + 审核）；`platform/confirmations.py`（`dedupe_key` 唯一）；**前端无入口**；无「两个轻量入口」 | 🟡 | 后端有形、前端无形；`pending_confirmations` 缺 `auto_expire_at/queue_type/impact_summary` | 前端两入口 + 补 3 列 | M(1.5) |
| **阶段 1-7** 基础导师 L0–L2 | L0–L2 + `ProgressDetector` + `solution_view` 策略 | `tutor/ladder.py:29-176`（L0–L4 决策表 + 强制 E3）；`tutor/progress.py`；`tutor/api.py`（solution_view）；`defaults.json` `tutor.max_hint_level=2` | ✅ | L3/L4 具备但默认封顶 2（符合 V1） | — | — |
| **阶段 1-8** 展示变化与依据 | 简单模式展示「变化与依据」 | `attempts/schemas.py` 已有 `mastery_level` + `knowledge_state_changes`；**无历史快照表/接口**（只有当前态） | 🟡 | 「变化」缺数据源（状态行被覆盖，无历史） | `user_knowledge_state_history` 或事件回放接口 | M(1.5) |
| **阶段 2-1** DocumentPipeline 三层路由 | 逻辑通道 + `parse_providers` + 异步轮询状态机 + 幂等唯一索引 + 成本记账 + 预算门禁 | `ingestion/pipeline.py:196-1474`（submit/poll/预算/记账）；`initial:669`（唯一部分索引）；`ingestion/worker.py`（`--once/--interval`） | 🟡 | 管道完整但零真实通道 + 定价空 + worker 未进 compose/Makefile；`poll` 不吃 `live` 热更 | 接通道（商务）+ worker 进 compose（S） | M(1.5)+商务 |
| **阶段 2-2** ToolExecutor + 策略 + kill switch + CI grep | 任何 Agent 写操作上线前必须就位 | `platform/tool_executor.py`（851 行）；`tool_policies` 表（`initial:472`）；四级 kill switch；`check_boundaries.py` 的 `agent-raw-sql` 规则 | 🟡 | 执行器 ✅、策略 0 行、工具 0 个、`app/agents/` 不存在 → grep 门禁空跑（vacuous truth） | 见 14.1/14.2 | L(4) |
| **阶段 2-3** taxonomy 导入 | 节点/边映射 + `source_ref` + `graph_version` + 先修边抽检 10% + 质量按 3.2 证据审核（批次上限 B） | `knowledge/importers/taxonomy.py`；`knowledge/service.py:write_graph`；`questions/quality.py:76`（证据→等级）；**抽检工具 0** | 🟡 | 无真实数据/版次/许可；10% 抽检无脚本；`license_ref` 列空 | 抽检脚本 + 真实数据接入 | L(4) |
| **阶段 2-4** 预算门禁全套 + 月度对账 + **CI 成本回归** | 预算门禁 + 月度对账 + CI 用固定语料跑成本回归（涨幅>20% 需说明） | 门禁：`tutor/llm_client.py:819-866`、`ingestion/pipeline.py:1046-1157`；**对账 0**；**CI 无成本 job**；`docs/audits/README.md` §4「pricing 空 → 预算闸门空转」 | ❌ | 三件缺两件；成本回归是「防重构多调一次视觉模型」的唯一手段 | `pricing` + 对账接口 + CI `cost-regression`（fixture 10 卷 + 5 扫描件） | L(4) |
| **阶段 2-5** 导师 L3 + 实验块分配 + 预注册 | L3 + `tutor.experiment.assignment` 块分配 + 预注册文档入库 | L3 能力在 `ladder.py:175-215`（但 `max_hint_level=2`）；**`experiment` 配置 0 读取点**（`tutor/contracts.py:26` 只提到注释）；**无 `docs/experiments/`** | 🟡 | 实验三件套全缺 → 16.5 #6 与 17.3 #1 无法启动 | 分流表 + 块分配幂等 + 预注册 md | L(4) |
| **阶段 2-6** AQSE | 硬约束 + 规则排序 | `planning/ranking.py:30`（权重归一）；`planning/schemas.py:228`（`aqse_rules_v1`）；`defaults.json` `aqse.weights`；`planning/api.py:525` | ✅ | 无 | — | — |
| **阶段 3-1** 干预对照试验 | ≥8 名活跃用户 × ≥4 周，个人内随机 | 无试验代码/流程；`strategy_experiments` 表存在但无服务（`docs/audits/README.md` §4 死表） | ❌ | 纯流程项，代码侧只缺分流与导出 | 预注册 + 分流落表 + 导出报表 | 流程项 |
| **阶段 3-2** 云解析通道 PoC | K12/手写公式/多栏各 ≥100 份；路由准确率、bbox 命中、分桶延迟、单页成本对账 | 零真实通道；无 bbox 抽检工具；无延迟埋点；`pricing` 空 | ❌ | 前置（两家 + 定价）未做 → PoC 无法开始 | 先完成 13.2 两条 ❌ | L(4)+外部 |
| **阶段 3-3** FSRS PoC | 验证 rating 校准单调性；torch 只在离线；`fsrs_params` 落表 | `offline/fsrs/` 12 文件 4082 行 + 53 例测试；校准 `calibration.py`；**`fsrs_params` 表缺**；torch 真实拟合未跑；无影子运行 | 🟡 | PoC 可跑，缺「落表 + 影子 + 复习量」三件 | 加表 + 影子任务 + 复习量指标 | M(1.5) |
| **阶段 3-4** PyEdmine 离线基线 | 规则 vs pyBKT(≥1.5) vs csKT 三档对比 + 后验覆盖率/校准单调；StanBKT 小样验证 | `evaluation/` 模块 + 三档 + 指标齐；**三库全未安装**、`predict()` 恒 `BackendNotReady` | ❌ | 阶段 3 的**主交付**（决定 V2 上不上深度 KT）现在只能出 `rule_beta vs majority` | 装库 + 真跑训练 + 报告归档 | L(4)+L(4) |
| **阶段 3-5** 目标规划/看板/空间管理 | 目标与规划（含容量负荷保护）、成长周/月看板、空间管理与邀请 | `planning/`（goals/plans/tasks）+ `planning/capacity.py`；`platform/growth.py` + `growth_snapshots` 重建接口；`identity` + `space_invitations`（`initial:822`） | 🟡 | 看板是重建式接口、无周/月归档；邀请有表无前端；`growth.py` 依赖空数据 | 归档任务 + 前端邀请页 | M(1.5) |
| **阶段 3-6** 达标后接口替换 | 通过接口替换，不达标保留规则方案 | `attempts/README.md:50`（实现 `CognitiveStateEstimator` 即替换）；`estimation` 服务注册点 | ✅ | 设计到位（替换点清晰） | — | — |
| **阶段 4-1** 成熟期模型切换 | 影子 2 周 + 三档全胜 + ECE 降 15% + 覆盖率 ±8pp + 单调 | `evaluation/runner.py`（门槛告警）：可算，但无数据、无影子调度 | ❌(V2) | 阶段 4 | — | — |
| **阶段 4-2** 大学项目与实践（托管沙箱） | E6 升级托管沙箱客观判分 | 无沙箱；V1 走「贴输出 + 规则校验」（规则校验器本身也缺） | ❌(V2) | 阶段 4 | — | — |
| **阶段 4-3** 关系类型自动推断 | 从 `unknown` 用转移概率矩阵推断 | `knowledge_edges.relation_type` 仅 `prerequisite/unknown`（`initial:630`），无推断任务 | ❌(V2) | 阶段 4 | — | — |
| **阶段 4-4** LangGraph 迁移 | 迁移时 `ToolExecutor` 策略矩阵原样保留 | 未迁移；策略矩阵已独立于编排（做对了） | ❌(V2) | 阶段 4 | — | — |
| **阶段 4-5** 跨 space 先验 + Capacitor | 8.8 跨 space 自助先验；Android 打包 | 无 | ❌(V2) | 阶段 4 | — | — |
| **预留-1** hint_detail/weight_source | 建字段并**写入** | `initial:106-108`；`attempts/evidence.py` 写 `weight_source`；`hint_detail` 由 tutor 写 | ✅ | 无 | — | — |
| **预留-2** parser_confidence/external_task_id | 建字段并写入 | `initial:109-110`；`pipeline.py:1248` 写入 | ✅ | 无（真实通道开了才有值） | — | — |
| **预留-3** capability_dimensions + 题目关联 | 建表，允许手动关联 | `initial:146-160`（含 layer 枚举）；`question_capability_links`（`initial:681`）；`knowledge/api.py:333,349` | ✅ | 无 | — | — |
| **预留-4** knowledge_edges.relation_type | 建 enum，V1 只写 prerequisite/unknown | `initial:628,634`（CHECK 限两值） | ✅ | 无 | — | — |
| **预留-5** knowledge_nodes.source_ref/graph_version | 建并写入 | `initial:264-266`；`write_graph` 写入；唯一键带 `graph_version` | ✅ | `license_ref` 列在但无值（见 13.6） | — | — |
| **预留-6** user_memory_facts.source_event_ids | 建表即强制 `UUID[] NOT NULL` | **表不存在**（`grep -rn user_memory_facts backend/alembic` 0） | ❌ | 十项预留里**唯一完全没做**的一项；后果是「LLM 编的用户画像」，且 V2 补不回历史 | 新 revision 建表（`source_event_ids UUID[] NOT NULL`）+ 检索服务 | M(1.5) |
| **预留-7** agent_tasks 可去标识 prompt/response | 建表即存 | `initial:73-74`（`prompt_redacted`/`response_redacted`） | 🟡 | 字段在、**无人写**（无编排） | 随 14.1 | S(0.5) |
| **预留-8** space_cost_monthly / parse_tasks.cost_credits | 建表并写入 | `initial:411`（月度聚合）、`:655`（`cost_credits`）；`tutor/llm_client.py` 记账 | ✅ | 写入路径在；`pricing` 空 → 金额为 0（记账口径另说） | 见 13.2 定价 | — |
| **预留-9** ToolExecutor 统一签名 | V1 所有工具函数遵循 | `kernel/contracts/config.py:105-114`（ABC）；`platform/tool_executor.py:74` | 🟡 | 签名在、**零工具遵循** → 无法证明可迁移 | 随 14.1/工具注册 | S(0.5) |
| **预留-10** Tools/Capabilities 两层 | V1 就分开 | `platform/contracts.py:178-200`（`ToolCatalog`）；无 Capabilities 层 | 🟡 | 只落一层；`tool_executor` 兼任 catalog | 随 14.1 | M(1.5) |

**15 章小结**：8 项预留里 **7 项达标/半达标、1 项（`user_memory_facts`）完全缺失**；阶段 0 的 4 项地基里
**迁移门禁与 settings Schema 是真缺口**，阶段 0 验收五条只有 1 条可达标；阶段 2 的「预算全套/对账/成本回归」三缺二；
阶段 3 的**主交付（三库对比）现在不可交付**。

### 2.4 第十六部分｜验收指标（16.1–16.5，逐条）

> 状态沿用 §1.2 口径（与 `acceptance-ops.md` §2 逐条一致）。「可自动化但没脚本」在本表用 **⚙️缺脚本** 标出，
> 这类项的共同特征是：**被测量的数据已经在库里，只差一个 SQL/脚本 + CI 挂点**。

| 需求 | 期望行为 | 现状（文件:行号 / 命令） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 16.1 3314 溯源绑定覆盖率 | 100%（`page_bboxes` + `source_block_id` 非空可解析） | `knowledge_chunks` 只有 `source_page/source_bbox`（`initial:612-613`），**无 `source_block_id`**（全仓 0 命中）；`page_bboxes` 只在 `parse_tasks.payload` JSON | ❌ | 指标定义缺一列；⚙️缺脚本（有数据也没法算） | 补列或改口径 + `scripts/trace_coverage.py` | M(1.5) |
| 16.1 3315 bbox 抽检命中率 | ≥95%，每通道每批 50 题人工核对 | 无抽检工具、无标注表 | 无数据 | 需真实扫描件 + 人工 | `ingestion/audit_bbox.py` 抽样导出 CSV | M(1.5)+人工 |
| 16.1 3316 解析器路由准确率 | ≥90%，`router_decision` vs 人工标注 | `ingestion/routing.py` 产出 `router_decision`（写入 `parse_tasks.payload`）；无标注集、无统计脚本 | ❌ | ⚙️缺脚本 + 缺标注集 | 标注 fixture + 准确率脚本 | M(1.5) |
| 16.1 3317 清晰打印体可用率 | ≥95% | 零真实通道 | 无数据 | 通道未开 | 随 13.2 | — |
| 16.1 3318 手写体可用率 | ≥70%（低于转人工） | 零真实通道；无转人工入口 | 无数据 | 同上 + 无 L3 人工兜底 | 通道 + 纠错界面 | — |
| 16.1 3319 低清扫描件可用率 | ≥50% | 零真实通道 | 无数据 | 同上 | 同上 | — |
| 16.1 3320 人工纠错平均耗时 | ≤20s/题 | 前端 6 模块无纠错界面（`frontend/src/modules/`） | ❌ | 无界面 → 无计时对象 | 待确认队列内联弹窗 | M(1.5) |
| 16.1 3321 异步终态达成率 | ≥95%（24h 内 DONE/FAILED_FINAL） | 状态机 + `next_poll_at` + `max_task_age_hours=24`（`defaults.json:parse_polling`）；**无超时→FAILED_FINAL 的定时任务**、无统计脚本 | 🟡 | ⚙️缺脚本 + worker 非常驻 | worker 常驻 + `scripts/parse_terminal_rate.py` | M(1.5) |
| 16.1 3322 重复提交率 | 0（同 `doc_id+parse_generation` 不得两个 task） | 唯一部分索引 `uq_parse_tasks_active_doc_gen`（`initial:669`，双方言 `where`）；`test_ingestion.py` 覆盖 | ✅ | 无 | — | — |
| 16.1 3323 成本对账偏差 | ≤10%（外部账单 vs `cost_credits` 求和） | `cost_credits` 列在（`initial:655`）；无账单接入、无对账脚本；`pricing` 空 | ❌ | ⚙️缺脚本 + 外部账单 | 对账接口 + 样例账单 CSV | M(1.5) |
| 16.1 3324 卡住任务自愈成功率 | ≥90%（幂等重提，非盲目重入队） | `pipeline.py:1166-1198`（`_retry_or_fail` 幂等重提 + 失败上限）；无真实运行 | 🟡 | ⚙️缺脚本（注入超时 + 统计） | 故障注入用例 + 统计 | M(1.5) |
| 16.1 3330 <10 页分桶 | P95<60s / P99<120s / 超时<2% | 无埋点、无压测、无分桶统计 | ❌ | ⚙️缺埋点（更底层） | 中间件记录页数+耗时 → 分桶视图 | M(1.5) |
| 16.1 3331 10–50 页分桶 | P95<180s / P99<300s / 超时<5% | 同上 | ❌ | 同上 | 同上 | （并入） |
| 16.1 3332 >50 页分桶 | P95<400s / 记录 P99 / 超时<10% | 同上；且无「>50 页需显式确认」入口（17.5 同源） | ❌ | 同上 + 无确认入口 | 同上 + 派单确认 | （并入） |
| 16.2 3349 停诊题数中位数 | ≤3 题；单 session ≤20 题 | `attempts` 有冷启动/停诊规则单测；**无停诊状态机**（见 15 阶段 1-4）、无回放统计 | 🟡 | ⚙️缺脚本（且上游机制缺） | 随 15 阶段 1-4 | （并入 L4） |
| 16.2 3350 三档一致率 + κ | ≥70% 且 κ≥0.3；报「全猜多数类」基线 | `evaluation/metrics.py:425`（`cohens_kappa`）、`majority` 基线齐；**无 7 天后实测数据**、无一致性统计入口 | ❌ | 需真实复测数据 + 报告脚本 | `evaluation` 增 `--consistency` 模式 | M(1.5) |
| 16.2 3351 变式复测改判率 | 记录（目标<20%） | 无统计 | ❌ | ⚙️缺脚本（数据在 `attempt_events`） | `scripts/retest_revision_rate.py` | S(0.5) |
| 16.2 3352 首日过难/过易反馈率 | ≤20% | 无前端埋点 | ❌ | 无采集点 | 前端反馈按钮 + 表 | M(1.5) |
| 16.2 3353 先验被推翻比例 | 记录 | 无统计；先验链本身缺（15 阶段 1-3） | ❌ | ⚙️缺脚本 + 上游缺 | 随先验链 | S(0.5) |
| 16.2 3354 五级状态单调性 | 迁移≥熟练≥基本≥初步≥未掌握 | 映射单调性单测（`test_mastery_mapping_is_monotone_in_probability`）；真实复测分布无 | 🟡 | ⚙️缺回测脚本 | 分组回测 SQL + 报告 | M(1.5) |
| 16.2 3356 `unstable` 判定率 | 记录（预期 10%–25%） | `unstable` 字段与阈值在（`attempts/estimator.py`）；**未进 DTO**、无统计 | ❌ | ⚙️缺脚本 + DTO 缺字段（`docs/audits` P1 残留） | DTO 暴露 + 统计脚本 | S(0.5) |
| 16.2 3358 E3 断开停诊子序列比例 | 记录 | 无诊断子序列概念、无统计 | ❌ | 依赖停诊机制 | 随 15 阶段 1-4 | S(0.5) |
| 16.2 3363–3367 模型切换门槛 | 三档全胜 + ECE 相对降 15%（bootstrap 下界）+ 覆盖率±8pp + 单调 + 影子 2 周 | `evaluation/contracts.py:105-112`（门槛常量）、`runner.py`（告警）；**无放行脚本、无影子调度、三库未装** | 🟡 | 算法齐、放行无 | `cli --fail-on-threshold` + CI fixture | M(1.5) |
| 16.2 3371 AUC | 报告 | `metrics.py:82`（Mann-Whitney，并列平均秩） | 🟡 | 无真实数据出报告 | — | — |
| 16.2 3371 ECE | 报告 | `metrics.py:191`（等宽 10 箱）；`maximum_calibration_error:213` | 🟡 | 同上 | — | — |
| 16.2 3371 后验覆盖率 | 报告；与标称 95% 偏差 ≤8pp | `metrics.py:276,324` | 🟡 | 同上 | — | — |
| 16.2 3371 校准单调性 | 破单调即否决 | `metrics.py:236`（分箱 + 单调性） | 🟡 | 同上 | — | — |
| 16.2 3371 小样本稳定性 | 报告 | `contracts.py:110`（`MIN_COVERAGE_SAMPLE`，低于只报数不告警） | 🟡 | 同上 | — | — |
| 16.2 3372 跨学段泛化 | middle / college 分别报告 | 无 college 数据；`stage_profiles` 配置在（`defaults.json:292+`） | 🟡 | 无数据 | — | — |
| 16.3 3378 跨 space 泄露 | 0 起（渗透 + 单测 + **DB 触发器兜底**） | 单测 5 例覆盖；触发器仅 PG（生产 SQLite） | 🟡 | 生产无触发器兜底 → 「兜底」不成立 | 切 PG 或改口径 | 见 §5 |
| 16.3 3379 缺 `space_id` 查询被拒率 | 100% | `space_guard` 有测试；无静态门禁扫「所有 SQL 带 space_id」 | 🟡 | 只有运行时；⚙️缺静态扫描 | 与迁移门禁同一扫描器 | （并入 M2） |
| 16.3 3380 触发器拦截率 | 100%（直连 INSERT 非法 space_id 必 RAISE） | `migrations/sql/003-005` 三个触发器函数**未在真实 PG 执行过**；SQLite 无触发器 | 🟡 | 生产 0% | PG 上跑负例（`docs/VERIFICATION.md` §6.3） | S(0.5) |
| 16.3 3381 迁移脚本门禁命中率 | 100%（裸 UPDATE/DELETE 缺 space_id 必须 build 失败） | **无扫描器**；`data_scope` 只在 001 docstring | ❌ | 见 15 阶段 0-4 | `check_migration_scope.py` + CI | M(2) |
| 16.3 3382 公共题库被应用层污染 | 0 起（物理无写入路径） | `_assert_can_edit` 仅平台管理员；`guard_public_questions()`（`005`）冻结身份列 + 禁 DELETE | 🟡 | 不是「物理无路径」，是把危险形态变成 DB 错误（且仅 PG） | 应用层单测 + PG 负例 | S(0.5) |
| 16.3 3383 JWT 过期/篡改拒绝率 | 100% | `test_identity.py`（过期/错签名/refresh 冒充）；`kernel/auth.py` | ✅ | 无 | — | — |
| 16.3 3384 `space_id` 篡改拒绝率 | 100%（改 header 而非 token 内 space 必 403） | `test_switch_space_to_foreign_space_is_403`；space 来自 token claim | ✅ | 无 | — | — |
| 16.3 3385 ToolExecutor 越权拦截率 | 100%（Agent 直连写工具必须被拒） | `test_platform.py`（无策略/禁用/角色/预算/审批/kill switch 各级）；**生产 0 工具** | 🟡 | 单测有意义，但没有一个真实工具过闸 | 见 14.1 | （并入 L4） |
| 16.3 3386 Agent 目录写语句零命中 | CI grep `app/agents/` 结果为 0 | `check_boundaries.py:383-404`（`agent-raw-sql`）；**`app/agents/` 不存在 → 空跑** | ✅ | vacuous truth（目录落地后才有效） | 建 `app/agents/` 时保留 | — |
| 16.3 3387 LLM 缓存跨 space 污染 | 0 起（语义≥0.95 但内容不同不命中同一缓存） | key 含 `space_id`（`llm_client.py:786-817`）；语义缓存 V1 关闭（`:779`）；单测断言不跨 space | 🟡 | 语义缓存未启用 → 无法验「≥0.95」场景；stage_tag 未进 key（可接受） | 启用语义缓存前补重评 | S(0.5) |
| 16.3 3388 记忆断言证据挂载率 | 100% | **表不存在** | ❌ | 无被测对象 | 见预留-6 | （并入 M1.5） |
| 16.3 3389 kill switch 生效时延 | ≤5s（执行前直读、无缓存） | `test_killswitch_is_read_directly_not_cached`；`tool_executor.py:332-351` | ✅ | 无（但生产 0 工具 → 无真实时延样本） | — | — |
| 16.3 3391–3396 每周自动化巡检 | membership 抽样 + 画像回放抽样 | 无调度脚本、无巡检任务 | ❌ | ⚙️缺脚本（SQL 可写） | `scripts/weekly_audit.py` + systemd timer | M(1.5) |
| 16.4 3402 常规查询 P95 | <300ms | 无压测、无耗时埋点 | ❌ | ⚙️缺埋点（最底层缺失） | 中间件计时 + 分位报表 | M(1.5) |
| 16.4 3403 LLM 调用 P95（网关开销） | <1s | `llm_call_logs.latency_ms` 有列、有写入；无分位统计/看板 | ❌ | ⚙️缺看板（数据已在） | `GET /platform/metrics/llm` | S(0.5) |
| 16.4 3404 文档解析延迟 | 按 16.1 分桶，不设单一 P95 | 无埋点 | ❌ | 同 16.1 分桶 | 同 16.1 | （并入） |
| 16.4 3405 精确缓存命中率 | ≥40% | `_LruCache` 有 `hits/misses` 计数（`llm_client.py:148-149`）；**无导出端点** | ❌ | ⚙️缺导出（计数器已在内存） | `/platform/metrics/cache` | S(0.5) |
| 16.4 3406 embedding 缓存命中率 | ≥60% | 无 `embedding_cache` 表（附录 C 要求）、无缓存 | ❌ | 表 + 逻辑都缺 | 建表 + `embed` 前查缓存 | M(1.5) |
| 16.4 3407 月度总成本/活跃用户 | 记录，按 space/学段/`cost_class` 分列 | `space_cost_monthly` 表 + `billing.py` 分类目；`pricing` 空 → 金额 0 | ❌ | ⚙️缺报表 + 定价空 | 补定价 + `GET /platform/cost/monthly` | M(1.5) |
| 16.4 3408 预算门禁触发次数 | 记录 | 门禁逻辑在（`llm_client.py:819`）；无计数表/指标 | ❌ | ⚙️缺埋点 | `audit_logs` 已可承接（加聚合） | S(0.5) |
| 16.4 3409 熔断触发次数与恢复时长 | 记录；单次恢复>30min 复盘 | `tutor/circuit.py` 状态机 + Redis store；无统计/告警 | ❌ | ⚙️缺埋点 | 熔断事件写 `audit_logs` + 告警 | S(0.5) |
| 16.4 3412–3415 成本回归测试 | 每 PR 用固定语料跑，涨幅>20% 需说明 | **CI 无此 job**、无语料、无基线（`ci.yml` 四 job 无成本） | ❌ | 完全缺 | `fixtures/cost/` 10 卷 + 5 扫描件 + job | L(3) |
| 16.5 3421 错题 ITT 14 天独立通过率 | 记录基线 | 需真实用户；无统计脚本 | 无数据 | ⚙️缺脚本（数据在 `attempt_events`） | `scripts/wrong_itt.py` | S(0.5) |
| 16.5 3422 销号后 7 天复测通过率 | ≥75%（仅过程指标） | 同上；销号动作在 `questions`/题集侧但无复测关联统计 | 无数据 | 同上 | 同上 | S(0.5) |
| 16.5 3423 E3 后变式/延迟复测完成率 | ≥80% | 复测任务会自动建（`planning/module.py` 订阅 E3）；**完成率无统计** | ❌ | ⚙️缺脚本 | `scripts/retest_completion.py` | S(0.5) |
| 16.5 3424 每日任务完成率 | 记录 | 无统计 | 无数据 | ⚙️缺脚本（`tasks` 表有状态） | `scripts/daily_completion.py` | S(0.5) |
| 16.5 3425 连续答错降难度触发率 | 记录（验证 6.6 负荷保护） | 负荷保护规则有单测（`test_planning.py`）；无触发计数 | 无数据 | ⚙️缺埋点 | 事件写 `audit_logs` | S(0.5) |
| 16.5 3426 L0–L4 教学增益 | 个人内对照可行性试验 | 无试验（见 15 阶段 3-1） | 无数据 | 纯流程 + 分流 | 随阶段 3-1 | — |

**16 章小结**：**57 条里 26 条「数据/机制都在、只差脚本或端点」**——这是投入产出比最高的一块（≈13 人日可把 16.4 的 4 条、
16.1 的 3 条、16.3 的 1 条从 ❌ 拉到 🟡/✅）。反之，16.1 的通道类与 16.5 的用户类**不该在本阶段排期**。

### 2.5 第十七部分｜风险清单：当前仍敞开的 34 条

> 58 条里 **已缓解 16 / 仍敞开 34 / 不适用 8**。本表只列仍敞开项（「已缓解」与「不适用」见 `acceptance-ops.md` §4）。
> 「部分缓解」一律落敞开，并在证据列写明已做部分——**不把缓解措施写成就绪**。

**17.1 架构与工程（9/18 敞开）**

| 风险（行号/等级） | 项目书缓解 | 现状证据 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 七个共享内核成为单点（3436/高） | 熔断 + 双通道 fallback + **指标告警** | `tutor/circuit.py`；`adapters/parse/registry.py`（4 通道）；`/api/v1/health`；**无指标告警** | 仍敞开 | 熔断有、告警无；4 通道默认全关 | 熔断/降级写 `audit_logs` + 告警 | S(0.5) |
| 账号/space/学段三类边界混淆（3438/高） | 按表声明归属键；**CI + DB 约束分别校验** | 归属键基本齐；`002_foreign_keys.sql` 复合外键；`001` docstring 有清单；**CI 无归属键扫描** | 仍敞开 | DB 约束仅 PG；CI 侧零校验 | 与迁移门禁同一扫描器 | （并入 M2） |
| Agent 借提示注入越权写库（3440/高） | 执行器进程边界 + 不可信输入铁律 + 四级 kill switch + **CI grep 零命中** | 执行器/kill switch 实；`agent-raw-sql` 规则在；**0 工具 0 编排**；grep 空跑 | 仍敞开 | 闸门没有车过；铁律无执行点 | 见 14.1/14.2 | （并入 L4） |
| 云解析停机 → K12 导入不可用（3441/高） | **≥2 家通道** + 逻辑名解耦 + L3 人工兜底 + 允许延后导入 | 4 通道全 `enabled=false`；无 L3 人工兜底（前端无纠错/待确认入口）；无「延后导入」开关 | 仍敞开 | 零家真实通道 | 接 1 家打通全链路 | M+商务 |
| 账单失控/重复计费（3442/高） | 单文件成本上限 + 月度预算 + on_exceed + 幂等索引 + **对账>10% 告警** + **CI 成本回归** | `pipeline.py:1046-1109`（单文件上限）；`uq_parse_tasks_active_doc_gen`；`billing.py`（月度 + 降级）；**对账/告警/回归全无** | 仍敞开 | 三缺三 | 见 16.1 #10 / 16.4 #9 | L(4) |
| 异步任务卡中间态（3443/中） | 状态机 + **24h FAILED_FINAL** + 终态率≥95% + 禁止盲目重提 | `ingestion/state.py` + `worker.py` + `_retry_or_fail`（幂等）；**无 24h 超时转终态任务**、无终态率统计 | 仍敞开 | 超时策略与统计缺 | worker 常驻 + 超时任务 | M(1.5) |
| 配置热更改错（3445/中） | **JSON Schema 校验** + 秒级回滚 + 按 space 灰度 | 回滚 ✅（`config_service.py:131`）；**无 Schema 校验**；无按 space 灰度发布 | 仍敞开 | Schema 与灰度缺 | 见 15 阶段 0-2 | M(1.5) |
| `embedding` 维度被改（3447/中） | `embedding_dim` 建表即锁；改配置需迁移 + 显式确认 | `knowledge_chunks` **无 `embedding_dim/embedding_model`**；维度只锁在 `003` 的 `halfvec(1024)` | 仍敞开 | 无列、无启动校验、无确认流程 | 补两列 + 启动断言 | S(0.5) |
| 供应商 API 静默变更（3448/中） | adapter 隔离 + 契约测试（固定样本断言字段） + 价格表热更不发版 | adapter 层 ✅；契约测试全 `MockTransport`（无真实字段断言）；`pricing` 空且无 `pricing_version` 快照 | 仍敞开 | 契约测试无真实样本 | 收 1 份真实响应做 fixture | S(0.5)+外部 |

**17.2 许可证/条款/法律（7/11 敞开 + 3/4 门禁缺）**

| 风险（行号） | 项目书缓解/动作 | 现状证据 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 云解析/批改服务条款（3463） | 逐家核「训练用途/留存/未成年人/转售」，拿不到书面答复不得承载 L3 | 无条款归档；通道全关 | 仍敞开 | 阶段 1 阻塞项 | `docs/compliance/` 登记表 | 外部 |
| 云解析价格与额度（3464） | 阶段 0 核官方页写 `pricing`，不采信二手数字 | `defaults.json:162` 为空 | 仍敞开 | 同 13.2 #12 | 同上 | 外部 |
| cn-math-taxonomy 数据与题目许可（3465） | 代码许可与数据许可分开核，存档归档 | `license_ref` 列在、无值；`docs/licenses/` 不存在 | 仍敞开 | 无归档 | 建目录 + 归档 | S(0.5) |
| EduCDM（3466） | 首次 import 前归档 LICENSE + CI 白名单 | 未安装、未归档 | 仍敞开 | 未归档 | 同上 | S(0.5) |
| fsrs-rs / py-fsrs / ts-fsrs（3468） | 归档 LICENSE 即可 | 未安装（仅 offline 清单）、未归档 | 仍敞开 | 未归档 | 同上 | S(0.5) |
| pyBKT / py-irt / PyEdmine / FastAPI / Pydantic / pgvector / PostgreSQL（3469） | 归档即可 | 在依赖/compose 里，**均无 LICENSE 归档**、CI 无白名单 | 仍敞开 | 9 份归档 + 白名单 | `docs/licenses/` + `license_check.py` | M(1.5) |
| LLM 网关供应商条款（3473） | 确认 API 数据是否用于训练（与 12.4 联动） | 无真实网关 | 仍敞开 | 阶段 0 阻塞项 | 与 0-7 同批 | 外部 |
| 门禁①`pip-audit --strict`（3478） | 漏洞扫描 | CI 四 job 无安全扫描 | ❌ 无 | — | 新 job 或 pre-commit | S(0.5) |
| 门禁②`pip-licenses` + 白名单（3479） | 新依赖不在白名单 → build 失败 | 无配置/脚本 | ❌ 无 | — | `scripts/license_check.py` | M(1.5) |
| 门禁③`npm license-checker`（3480） | 前端依赖白名单 | 前端 job 只有 typecheck+build | ❌ 无 | — | 前端 job 加 `--onlyAllow` | S(0.5) |
| 门禁④`grep provider_sdk`（3481） | 业务代码出现厂商 SDK 即失败 | `check_boundaries.py:214`（`vendor-sdk-outside-adapters`，AST 级）覆盖 import；**不覆盖字符串/动态 import** | 🟡 部分 | 口径差 | 补字符串级检测或固化 AST 口径 | S(0.5) |

**17.3 模型与效果（6/12 敞开）**

| 风险（行号） | 项目书缓解 | 现状证据 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| L0–L4 教学增益未独立验证（3491） | V1 个人内随机可行性试验，预注册、ITT | 无试验、无预注册、`strategy_experiments` 无服务 | 仍敞开 | 与 16.5 #6 同源 | 见 15 阶段 3-1 | 流程 |
| E1–E6 权重主观（3492） | 每档写可辩驳理由；`weight_source` 区分；满 2000 条且≥3 space 才校准 | 六档表 + `/weights` 端点；`weight_source` 已落库；**无理由文档、无校准门槛校验** | 仍敞开 | 文档与门槛缺 | `docs/weights-rationale.md` + 门槛断言 | S(0.5) |
| 五级阈值/间隔/`half_life` 经验值（3493） | 全进 ConfigRegistry；`half_life∈{30,45,90}` 敏感性分析；单调性回测 | 阈值全在 `defaults.json`；**无敏感性分析** | 仍敞开 | 分析未做 | 脚本跑三档 + 报告 | M(1.5) |
| `unstable` 被误当「不会」（3495） | 独立标记、进「待巩固」区、判定率纳入验收 | 字段/阈值在；**未进 DTO**、无待巩固视图、无判定率 | 仍敞开 | 全链缺 | 见 16.2 #21 | M(1.5) |
| 云 OCR 公式错却高置信度（3500） | 分通道统计 `.tex` 编译失败率；数学题强制编译校验 | 无 OCR 通道；无 LaTeX 编译校验（只有通道名 `academic_latex`） | 仍敞开 | 通道 + 校验都缺 | 接通道后补编译校验 | M(1.5) |
| taxonomy 题目质量不均（3501） | 批次上限 B；先修边抽检 10%；不合格整批降 C | 导入器有结构校验；**无抽检、无整批降级** | 仍敞开 | 见 15 阶段 2-3 | 抽检脚本 + 降级流程 | M(1.5) |

**17.4 隐私与安全（6/10 敞开）**

| 风险（行号） | 项目书缓解 | 现状证据 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 供应商留存/训练用途不明（3510） | `retention_external_days=0` 需书面条款 | 配置段有该键；无条款 | 仍敞开 | 同 17.2 #1 | 外部 | 外部 |
| Agent 被文档文字诱导越权（3512） | 不可信输入铁律：参数只从结构化字段取 | 纪律在 `docs/CONTRACTS.md`；无 `app/agents/`、无执行点 | 仍敞开 | 无负例 | 随 14.1 | S(0.5) |
| API Key 泄露（3513） | Key 只在网关侧；日志只记 alias；**gitleaks pre-commit** | Key 只在后端 `Settings`，前端只 `has_api_key`；**无 gitleaks / pre-commit / secret scan** | 仍敞开 | 3 件缺 | `.pre-commit-config.yaml`（gitleaks）+ CI secret scan | S(0.5) |
| 跨用户先验引入偏见（3514） | 只聚合到知识点；未成年不参与；季度偏差检查 | 无聚合管道、无季度检查 | 仍敞开 | V1 应写「不做」声明 + 清单 | `docs/privacy/prior-policy.md` | S(0.5) |
| 未成年用户数据（3515） | 监护人确认后才开拍照导入/AI 讲解；报告简单模式 | `space_memberships.guardian_consent_at` 列在（`initial:853`）；**无校验、无前端门禁、无简单模式** | 仍敞开 | 列是死的 | 两入口加守卫 + 简单模式 | M(1.5) |
| 数据无法清除/导出（3517） | 一键导出 + 级联清除；`pii_mapping` 不进备份 | **无导出/注销 API**（`identity` 无 export/delete）；无备份策略 | 仍敞开 | 合规硬项 | `/me/export` + 级联删除 + 备份排除 | L(4) |

**17.5 运营（6/7 敞开）**

| 风险（行号） | 项目书缓解 | 现状证据 | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 月度账单超预期（3523） | 预算分档 + **80% 预警** + on_exceed + 分类目 | 限额/降级/分类目在；**无 80% 预警**、无告警通道 | 仍敞开 | 预警缺 | `billing.py` 阈值事件 + 告警 | S(0.5) |
| `pending_confirmations` 堆积（3525） | `auto_expire_at` 超时关闭 + 按 space 积压告警 | 表存在但**无 `auto_expire_at` 列**；无过期任务、无告警 | 仍敞开 | 列 + 任务 + 指标 | 补列 + 定时关闭 + 积压指标 | M(1.5) |
| 用户被待确认打断过多（3526） | 拆两个轻量入口；内联弹窗 | 前端无待确认入口 | 仍敞开 | 同 15 阶段 1-6 | 前端两入口 | M(1.5) |
| 待确认队列逼用户频繁操作（3527） | 低风险自动执行 + 一键撤销 | 无自动执行/撤销（依赖编排） | 仍敞开 | 随 14.1 | — | （并入 14.1） |
| 审计表膨胀（3528） | 按月分区、保留 6 个月、归档 CSV | `audit_logs` 无分区、无归档脚本（`partition` 全仓 0） | 仍敞开 | 分区 + 归档 | 归档脚本（SQLite `ATTACH` 导出） | M(1.5) |
| 异步解析任务堆积（3529） | 每 space 并发上限 + 队列告警；**>50 页需显式确认** | 无并发上限、无队列告警、无 50 页阈值（`ingestion/options.py` 无） | 仍敞开 | 三项缺 | 派单前检查 + 队列深度指标 | M(1.5) |

**17 章小结**：34 条里有 **11 条是「加个脚本/加个列/加个 job」就能关**（S/M 级，≈7 人日），
另外 **6 条卡在外部**（条款/价格/真实账号），**5 条卡在架构**（编排/记忆/导出）。建议先关那 11 条。

### 2.6 附录 A–E

| 需求 | 期望行为 | 现状（文件:行号 / 命令） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| A.1 14 项本地库许可证 | 逐项核实并归档 LICENSE | `docs/licenses/` **不存在**；`LICENSE`（仓库根）也不存在 | ❌ | 9 项库 + 4 项外部服务 + 1 项数据资产零归档 | 建 `docs/licenses/README.md` + 逐份原文 | S(0.5) |
| A.1 pyBKT 版本 | `>=1.5,<2` 已核实 | `requirements-eval.txt:28` | ✅ | 无 | — | — |
| A.1 PyEdmine | `==1.0.0` + 「待归档」 | `requirements-eval.txt:38`（GitHub tag 锁）；`adapters.py:86` 许可证「未核实」 | 🟡 | 版本锁了，许可证未核实/未归档 | 归档 EduKTM LICENSE | S(0.5) |
| A.1 EduCDM | Apache-2.0，首次 import 前归档 | 未安装、未归档 | ❌ | 同 13.1 | 同 13.1 | S(0.5) |
| A.1 fsrs-optimizer | BSD-3，仅离线，禁进生产 requirements | `requirements-offline.txt:30,34`；`pyproject` 无 torch | ✅ | 无 | — | — |
| A.1 PyMuPDF | AGPL/商业双许可，仅本地启发式；介意换 pypdf | 未使用；`check_boundaries` 反禁 `fitz/pymupdf` | ✅ | 无（且方向更保守） | — | — |
| A.1 LangGraph / Graphiti 等 | 引入前核许可证 | 未引入 | ❌(V2/V3) | 未核 | V2 前核 | — |
| A.2 本地模型权重 6 项 | v2.1 全部关闭（Docling/MinerU/Marker/Dolphin/本地 embedding/本地 qwen） | 依赖与代码均无；`check_boundaries.py:54-71` 禁 import | ✅ | 无 | — | — |
| A.3 外部服务条款 4 项 | 云解析/云 embedding/LLM 网关/沙箱逐项核 | 全无条款归档（见 17.2） | ❌ | 4/4 未核 | `docs/compliance/` | 外部 |
| A.4 数据资产 2 项 | taxonomy 数据与题目许可分开核；OATutor 禁入库 | OATutor：无业务引用 ✅；taxonomy：`license_ref` 空 ❌ | 🟡 | 1 缺 1 达标 | 归档 + 填 `license_ref` | S(0.5) |
| B 引用核实（20 条） | 引用归档/核实记录；价格额度不作选型依据 | 无任何引用归档（`docs/` 无 references 目录）；2 项书中自带 ⚠️（CoLearn 未评审、taxonomy 许可待核） | ❌ | 20/20 无落地记录；「价格不采信二手」无法执行（pricing 空） | `docs/references.md`（标识/用途/核实状态/复核日期） | M(1.5) |
| B 引用纪律 | 预算数字一律以官方定价页为准写 `pricing` | 同 13.2 #12 | ❌ | 同 | 同 | — |
| C 新增/变更字段（38 项） | 表中字段与实现一致 | 完全一致 18 / 部分漂移 10 / 缺失或不符 10（逐项见 `acceptance-ops.md` §5.3） | 🟡 | 20 项漂移 | 一次性对齐（见下 4 行） | M(1.5) |
| C `user_memory_facts` / `fsrs_params` / `embedding_cache` / `retrieval_metrics` | 4 张表整表新增 | **4 张全不存在**（`grep` 均 0；`retrieval_metrics` 在 `ingestion/README.md:120` 自认未做） | ❌ | 4/4 缺 | 新 revision 建表 | M(1.5) |
| C `pending_confirmations` | `queue_type`/`auto_expire_at`/`impact_summary`/`idempotency_key` | 实际用 `kind`/`dedupe_key`/`status`/`payload`（`initial:306-323`） | ❌ | 4 列不符 | 改表或改文档（二选一，不要两边漂） | M(1.5) |
| C `llm_call_logs` | 按月分区，PK `(call_id, created_at)` | PK 是 `id` 单列（`initial:300`），无分区 | ❌ | 同 15 阶段 0-5 | 加迁移 | M(1.5) |
| C `questions` | `source_type` + `visibility` + `review_status` | 实现是 `scope` + `status`（`initial:354-391`）；语义已适配但**文档与代码分叉** | 🟡 | 命名漂移 | 统一（改文档更便宜） | S(0.5) |
| C `users` | `is_platform_admin` | 实现是 `platform_role` + 部分唯一索引（`initial:602`） | 🟡 | 命名漂移 | 改文档 | S(0.5) |
| C `pii_mapping` | `doc_id/token/plaintext_enc`（明文加密存） | 实现 `pii_mappings`：`entity_hash/entity_type/placeholder`（`initial:324-335`），**不存明文** | 🟡 | 更安全但不可回填 → 「导出」类需求（17.4 #10）会受影响 | 明确取舍并写进 CONTRACTS | S(0.5) |
| C `knowledge_chunks` | `embedding_dim`/`embedding_model`/`source_block_id` | 三列全无（`initial:603-617`） | ❌ | 同 16.1 #1 / 17.1 | 补列 | S(0.5) |
| C `capacity_ledger` | `(user_id, ledger_date)` 唯一 + `alloc JSONB` + `remaining` | `planning/models.py:142-144` 用 `(user_id, day)` 唯一，字段口径不同 | 🟡 | 命名/字段漂移 | 改文档 | S(0.5) |
| D 禁区 31 条 | Code Review / CI 检查表全部有机器执行者 | `check_boundaries.py` 只有 **6 条规则**（`vendor-sdk`/`local-ai-import`/`cross-module`/`hardcoded-branch`/`agent-raw-sql`/`attempt-events-sql`） | 🟡 | 覆盖 10 / 部分 15 / 未覆盖 6（`acceptance-ops.md` §5.4） | 按优先级加规则（见下两行） | M(2) |
| D #19 迁移 `require_space_id` | 核心表迁移必须有过滤键注释 + 过滤 | 无（同 16.3 #4） | ❌ | 最高优先级缺口 | `check_migration_scope.py` | M(2) |
| D #5/#6 读路径（`SELECT * FROM questions` / `ORDER BY embedding <=>`） | 必须过 `RetrievalService` | 无规则；`ingestion/retrieval.py` 是唯一实现但无门禁 | ❌ | 无机器执行者 | 加 `raw-select` / `vector-order` 两条 AST 规则 | M(1.5) |
| D #29 许可证白名单 | 新依赖过 CI 白名单 | 无（同 17.2 门禁②） | ❌ | — | `license_check.py` | M(1.5) |
| D 其余（缓存 key / 学段分支 / provider 分支 / 管理员审计 / kill switch 直读 / 分区键 / 前端 Key） | 见附录 D 逐条 | 大多数有代码或单测支撑（`hardcoded-stage-provider-branch`、`test_cache_key_*`、`tool_executor.py:332`、`tutor/api.py:579-629`）；分区键与复合外键只在 PG | 🟡 | 15 条「部分」 | 逐条补规则或写明「人工 review 项」 | M(1.5) |
| E-1 FSRS 兜底 | `py-fsrs` PoC；生产固定间隔；前端不得另算复习日 | `requirements-offline.txt:27` 登记 `fsrs`，但代码未 import（自研核）；`planning/` 前端不排期 | 🟡 | 形态偏离（同 13.3 #15） | 对拍文档或换绑定 | S(0.5) |
| E-2 备份/灾备 | WAL-G 物理基线 + WAL 归档 + 异地对象存储 + 每周 `pg_dump` + 恢复演练纳入阶段 0 | **零实现**：无 WAL-G、无 `pg_dump`/`sqlite3 .backup` 脚本、无 RPO/RTO、无演练文档 | ❌ | 上线阻断项 | `docs/runbooks/backup-restore.md` + 定时任务 + 季度演练 | L(4) |
| E-3 成本对账分列 | `cost_credits` 取网关账单；`pricing` 按版本快照；月度对账分「改价漂移 vs 计数差」 | `pricing_version` 无、对账无、网关账单 ID 无 | ❌ | 同 13.2 #12 | 见 16.1 #10 | M(1.5) |
| E-4 非公式题质量审核 | 按题型配置审核器（规则/标准答案/评分细则/人工/抽样） | `questions/quality.py:76`（证据→等级，D→C 上限）；`question_types` 配置未被读（死配置） | 🟡 | 审核器存在但题型维度未接 | 接 `question_types` + 评分细则 | M(1.5) |
| E-5 长对话 token 膨胀 | tiktoken 阈值截断 + 摘要压缩 + 滑动窗口；热数据 Redis、冷记忆落库 | **无 tiktoken**（`grep` 0）；`tutor` 有轮次上限但无 token 预算裁剪、无摘要压缩 | ❌ | 三项全缺 | 会话摘要 + token 预算裁剪 | M(1.5) |
| E-6 kill switch 直读 | 执行前直读（Redis 镜像，DB 真源），生效=下一次写调用 | `tool_executor.py:332-351`（直读不缓存）+ Redis/内存/DB 三级读序 + 单测 | ✅ | 无 | — | — |
| E-7 状态更新竞态 | `pg_advisory_xact_lock` 或乐观锁 version | `attempts/service.py:674-680`（PG advisory lock；SQLite 进程内锁）；单 worker 下成立 | ✅ | 多 worker + SQLite 时不成立（待确认部署） | 切 PG 后自然成立 | — |

**附录小结**：**A 14 / B 20 / C 20 / D 21 / E 6 = 81 项缺口**。其中**「建目录 + 归档 + 写文档」类占 45 项**（≈6 人日），
**「必须改表/加门禁」类占 25 项**（≈14 人日），**「外部核条款/价格」类占 11 项**（不可人日估算）。

---

## 3. 「可自动化但现在没有脚本」清单（本轮重点）

> 判据：**被测量对象已在库里（表/列/日志/计数器），只差一个 SQL/脚本 + 一个 CI 或定时挂点**。
> 这类项**不该等真实用户**，是当前投入产出比最高的 13 人日。

| # | 指标 | 数据现成度 | 该写的脚本/端点 | 挂点 | 工作量 |
|---|---|---|---|---|---|
| 1 | 16.4 #3 LLM 调用 P95 | `llm_call_logs.latency_ms` 已在写 | `GET /platform/metrics/llm?window=7d`（分位） | 管理端点 | S(0.5) |
| 2 | 16.4 #4 精确缓存命中率 | `_LruCache.hits/misses` 已在内存（`llm_client.py:148`） | `/platform/metrics/cache` + 计数器落 `audit_logs` | 管理端点 | S(0.5) |
| 3 | 16.4 #7 预算门禁触发次数 | 门禁拒绝点已在（`llm_client.py:819`） | 拒绝事件写审计 + 聚合视图 | `audit_logs` | S(0.5) |
| 4 | 16.4 #8 熔断触发/恢复时长 | `circuit.py` 状态迁移点已在 | 迁移事件写审计 + 恢复时长 | `audit_logs` | S(0.5) |
| 5 | 16.4 #6 月度成本/活跃用户 | `space_cost_monthly` + `cost_class` 已在 | `/platform/cost/monthly`（按 cost_class/学段分列） | 管理端点（需先修 pricing） | M(1.5) |
| 6 | 16.1 #1 溯源绑定覆盖率 | `knowledge_chunks.source_page/source_bbox` 已在 | `scripts/trace_coverage.py`（非空率 SQL）+ 补 `source_block_id` | CI / 周报 | M(1.5) |
| 7 | 16.1 #8 异步终态达成率 | `parse_tasks.status/updated_at` 已在 | `scripts/parse_terminal_rate.py` | 周报 | S(0.5) |
| 8 | 16.1 #11 卡住任务自愈率 | `parse_tasks.attempt_count/last_error` 已在 | 故障注入用例 + 统计 | CI | M(1.5) |
| 9 | 16.1 #3 路由准确率 | `router_decision` 已写 `payload` | 标注 fixture（≥50 页）+ 准确率脚本 | CI（fixture） | M(1.5) |
| 10 | 16.1 #10 成本对账 | `parse_tasks.cost_credits` 已在 | 对账脚本（账单 CSV × 表求和，>10% 标红） | 月度 | M(1.5) |
| 11 | 16.2 #16 一致率+κ | `metrics.cohens_kappa` 已实现 | `evaluation --consistency`（需 7 天后复测数据） | 离线 | S(0.5) |
| 12 | 16.2 #17 改判率 | `attempt_events.is_retest/parent_attempt_id` 已在 | `scripts/retest_revision_rate.py` | 周报 | S(0.5) |
| 13 | 16.2 #19 先验推翻比例 | `prior_source/prior_version` 已在 | 统计脚本（需先修先验链） | 月度 | S(0.5) |
| 14 | 16.2 #20 五级单调性回测 | `mastery_level` + 复测结果已在 | 分组回测 SQL + 报告 | 月度 | M(1.5) |
| 15 | 16.2 #21 `unstable` 判定率 | 字段已在（且阈值已定） | DTO 暴露 + 统计 | 周报 | S(0.5) |
| 16 | 16.3 #13 每周巡检 | `attempt_events`/`user_knowledge_states` 已在 | `scripts/weekly_audit.py`（membership 有效性 + 画像回放） | systemd timer | M(1.5) |
| 17 | 16.5 #1/#2/#3/#4/#5 用户侧 5 条 | `attempt_events`/`tasks` 已在 | 5 个统计脚本（可合成 1 个 `scripts/learning_metrics.py`） | 周报 | M(1.5) |
| 18 | 15 阶段 0-4 迁移门禁 | 迁移文件已在 | `scripts/check_migration_scope.py` | CI | M(2) |
| 19 | 附录 D #5/#6 读路径门禁 | 代码已在 | 两条 AST 规则（`raw-select`/`vector-order`） | CI | M(1.5) |

**合计 ≈ 13 人日**（S×12 + M×7）。这 19 项做完，16 章可从「5 ✅ / 17 🟡 / 26 ❌」改善到
「**14 ✅ / 24 🟡 / 10 ❌**」——**不依赖任何真实用户或外部账号**。

---

## 4. 运维 / CI 单列（逐项：有 / 半 / 无）

| 项 | 判定 | 证据 | 缺口 | 建议 |
|---|---|---|---|---|
| **CI job① 后端** | **有** | `.github/workflows/ci.yml:34-63`：`uv sync --frozen` → `pytest -q` → `check_boundaries` → `compileall` | 从未在 CI 实跑（`git log` 无任何 commit，工作树全 untracked）；746 例全量约 8 分钟 | 首次 commit + 触发一次 run，把绿的 run 链接贴进 `VERIFICATION.md` |
| **CI job② 前端** | **有（条件启用）** | `ci.yml:65-109`：`if [ -f frontend/package.json ]` 才跑 `pnpm install --frozen-lockfile` + `typecheck` + `build`；`frontend/package.json` **存在** → 会真跑 | 本轮未跑过；`docs/VERIFICATION.md` §0 标 ❌ | 同 job①：跑一次 |
| **CI job③ 迁移** | **半** | `ci.yml:111-182`：临时 SQLite `upgrade head` → 断言 7 张表 → `downgrade base` → 断言清零 → `alembic check` 无漂移 | ①**只在 SQLite**：`002/003` 在 SQLite 是 no-op → PG 专属 DDL（触发器/复合外键/HNSW）**零覆盖**；②**无 `-- require_space_id` 过滤键扫描**（16.3 #4 / 附录 D#19）；③`data_scope` 无语句级标注 | 加 `postgres:16 + pgvector` service job 跑 002–006 负例；加 `check_migration_scope.py` step |
| **CI job④ compose** | **半** | `ci.yml:185-209`：PyYAML 解析 + 断言 pgvector/redis/healthcheck/ports/depends_on | 只做**静态字段校验**，不 `docker build`、不 `up`；`backend/Dockerfile` 从未构建过 | 加 `docker build backend/`（可跑在 ubuntu runner）；镜像构建是 compose 的真门禁 |
| **迁移 SQL 过滤键门禁** | **无** | `check_boundaries.py:466-470` 的 `scan()` 只看 `app_dir`；无 `migrations/` 扫描器 | 与 16.3 #4 同一条；且仓内无语句级 `-- data_scope:` 标注格式 | `scripts/check_migration_scope.py` + CI step + 标注规范（M 2d） |
| **成本回归** | **无** | `ci.yml` 四 job 无成本项；`pricing` 空；无语料 | 16.4 #9 / 17.1 #7 | `fixtures/cost/`（10 卷 + 5 扫描件）+ 基线 JSON + job（L 3d） |
| **许可证白名单** | **无** | 无 `pip-licenses`/`license_check.py`；前端 job 无 `license-checker --onlyAllow`；`docs/licenses/` 不存在 | 17.2 门禁②③ / 附录 A / D#29 | 建目录 + 归档 + 两处白名单（M 2d） |
| **漏洞扫描** | **无** | 无 `pip-audit`、无 `npm audit`、无 dependabot/renovate、无 `.pre-commit-config.yaml` | 17.2 门禁① | 新 job + dependabot（S 1d） |
| **备份 / 恢复** | **无** | 仓库无 WAL-G / `pg_dump` / `sqlite3 .backup` / 恢复脚本 / RPO·RTO 声明；附录 E-2 要求的 WAL-G 未引入 | 生产是 SQLite → 备份对象应为 `dev.db`/生产库文件 + 迁移版本 | `docs/runbooks/backup-restore.md` + timer + 季度演练（L 4d） |
| **日志** | **半** | `kernel/http/middleware.py`（`X-Request-Id` 贯穿）；uvicorn 默认访问日志；`llm_call_logs`/`audit_logs` 结构化落库 | **无 logging 配置**（`app/main.py` 只有 `getLogger`，无 dictConfig/JSON/轮转）；无统一字段；systemd 侧落盘/轮转待确认 | `LOG_LEVEL`/JSON formatter + journald 轮转策略（M 1.5d） |
| **监控 / 指标** | **无** | 无 Prometheus/OTel/`/metrics`；`/api/v1/health` 只返回 `ok/degraded` + DB ping（`kernel/http/router.py:15-34`） | 16.4 全部 9 条的根因；17.1 首条「接口层加指标告警」 | 中间件计时 + 最小指标端点（或先落 §3 的 4 个脚本）（L 5d） |
| **告警** | **无** | 无告警规则/通道；仅 `logger.warning` 若干（egress/PII 缺失、Redis 降级、slow_call） | 17.1/17.5 多条缓解措施落空（预算 80%、积压、熔断 >30min、health 非 ok） | 6 条规则的告警（可先邮件/webhook）（M 2d） |
| **健康检查 / 探活** | **半** | 端点有（DB 不可用返 `degraded` 而非 500）；compose 三容器均有 healthcheck；`Dockerfile` CMD = `alembic upgrade head` + 单进程 uvicorn | systemd 侧重启策略/外部 uptime 待确认；无 readiness/liveness 区分；无零停机发布 | systemd `Restart=` + 外部 uptime 探活（S 0.5d） |
| **依赖更新流程** | **无** | `uv.lock` / `pnpm-lock.yaml` 在，但无自动更新、无审计节奏 | 供应链风险 | dependabot（uv + pnpm）+ 周更（S 0.5d） |
| **发布 / 回滚** | **无** | 无 release 脚本/版本标签/DB 回滚 runbook；迁移回滚只有 `alembic downgrade -1` | 事故时只能改代码重部署 | `docs/runbooks/release.md`（含迁移回滚顺序）（M 1.5d） |

**CI/运维结论**：**4 个 job 都在，但「门禁三缺一」（迁移只测 SQLite、无成本回归、无许可证）
+「运维七件套缺四件」（备份、监控、告警、发布回滚全无）**。按「会不会咬人」排：
**备份（数据丢不起）> 监控/告警（看不见）> 迁移门禁（拦不住）> 成本回归（省不下）> 许可证（法务）**。

---

## 5. 部署现状对照（venv + systemd + SQLite + 单 worker + nginx）

> 部署形态由 lead 提供；仓库内**无** systemd unit / nginx conf / 部署脚本，故只做「形态 × 项目书假设」的对照，
> 具体配置项一律「待确认」（§7）。**本节是本报告最重要的结构性结论**：很多「代码里 ✅」的兜底，在当前形态下**不生效**。

### 5.1 形态 × 项目书假设

| 项目书依赖的兜底（章节） | 仓库实现 | 当前生产（SQLite 单 worker）是否生效 | 影响 |
|---|---|---|---|
| DB 触发器 3 个（8.2/8.3、16.3 #3） | `migrations/sql/003-005`，PG only，SQLite no-op | **否**（SQLite 无触发器） | 16.3「触发器拦截率 100%」不可能达成 |
| 复合外键 `(space_id,user_id)`（8.2、阶段 0-4） | `002_foreign_keys.sql`，PG only | **否** | 「非成员写 attempt_events 被拒」只剩应用层 |
| `pg_advisory_xact_lock`（附录 E-7） | `attempts/service.py:674-680`（PG 分支）+ 进程内锁 | **仅单 worker 成立**（多 worker 即失效） | 状态丢更新风险随 worker 数上升 |
| HNSW / `halfvec`（13.4、16.4） | `003_pgvector_embedding_vec.py`（SQLite no-op） | **否** | 向量检索退化为 Python 全表 cosine |
| 多 worker kill switch 共享（14.3、附录 E-6） | Redis 镜像 + 内存 + DB 三级读序 | **单 worker 成立**；Redis 未启用时退内存 | 扩 worker 前必须先启用 Redis |
| 事件总线跨进程（17.1、审计 §4） | `kernel/events.py` 进程内 | **单 worker 成立**；独立 worker 发布的事件收不到 | `ingestion/worker.py` 若单独进程运行，排程/复测事件不回 API 进程 |
| 12.4 PII 脱敏（17.4 #1） | `ingestion/pii.py` 应用层 | **是**（应用层，不依赖 DB） | 这是当前形态下少数成立的硬约束 |
| 单文件成本上限（17.1 #7） | `pipeline.py:1046-1109` 应用层 | **是**（但 `pricing` 空 → 估算恒 0） | 上限形同虚设 |

### 5.2 对「阶段 0 验收」（3215–3219）的影响

| 验收用例 | 期望 | 当前形态结果 | 判定 |
|---|---|---|---|
| ① 缺 `space_id` 的 `INSERT` 被触发器打回 | 必失败 | SQLite 无触发器；应用层 `space_guard` 能拦「有请求上下文」的写，但**直连 DB/迁移脚本/运维手改拦不住** | ❌ 不成立 |
| ② `(space_id,user_id)` 不属 membership 被复合外键拒绝 | 必失败 | SQLite 无复合外键 | ❌ 不成立 |
| ③ A space 的题在 B space 作答被作用域触发器拒绝 | 必失败 | 同上（应用层有校验，但触发器缺失） | ❌ 不成立 |
| ④ 迁移脚本无 `space_id` 过滤 → build 失败 | 必失败 | 扫描器不存在 | ❌ 不成立 |
| ⑤ `pii_scrubbed=False` 外发被断言拦下 | 必失败 | `pii.py:117-135` 硬拒 | ✅ 成立 |

**结论：阶段 0 的验收条件（「不是能跑，是越权被拦住」）在当前部署形态下只满足 1/5。**
这不是代码没写，是**兜底层选错了数据库**——SQL 全在，只是跑在不支持它的引擎上。

### 5.3 对 16.3 的具体影响

| 16.3 指标 | 代码层 | 生产可达成 | 说明 |
|---|---|---|---|
| 跨 space 泄露 0 起 | 🟡 | **依赖应用层** | 单测覆盖 5 条路径；无 DB 兜底 |
| 缺 `space_id` 查询被拒 100% | 🟡 | 应用层可达 | 无静态门禁 |
| 触发器拦截率 100% | 🟡 | **0%** | PG only |
| 迁移脚本门禁 100% | ❌ | **0%** | 无实现 |
| 公共题库 0 污染 | 🟡 | 应用层 + 失败 | `005` 触发器不生效 |
| JWT / space_id 篡改 | ✅ | **可达** | 纯应用层 |
| ToolExecutor 越权拦截 | 🟡 | 单测可达，生产 0 工具 | — |
| Agent 目录零写语句 | ✅ | 空跑 | 目录不存在 |
| LLM 缓存跨 space | 🟡 | 可达（key 含 space） | 语义缓存关闭 |
| 记忆证据挂载 | ❌ | **无表** | — |
| kill switch ≤5s | ✅ | 单 worker 可达 | 多 worker 需 Redis |
| 每周巡检 | ❌ | **无脚本** | — |

### 5.4 nginx / 进程 / 备份（待确认清单见 §7）

| 关注点 | 为什么现在就要定 | 建议 |
|---|---|---|
| 上传体积 | 项目书 13.2 允许单文件 **150M / 300 页**；nginx 默认 `client_max_body_size 1m` → 大卷直接 413 | `client_max_body_size 200m` + `proxy_read_timeout` 覆盖异步轮询窗口 |
| 超时 | 解析是「提交 + 轮询」，但 `POST /parse` 若同步等待会撞 nginx 60s | 强制异步（返回 task_id）+ `proxy_read_timeout 120s` |
| 单 worker | `Dockerfile` CMD 与 Makefile 都无 `--workers`；单 worker 下事件总线/kill switch 靠进程内 | 扩 worker 前：①启用 Redis ②把事件改任务表驱动 ③切 PG |
| 迁移执行时机 | 容器路径是启动时 `alembic upgrade head`；systemd 路径**未知** | 部署脚本显式 `alembic upgrade head`，失败即拒绝启动 |
| 备份 | 生产是 SQLite 文件 → 备份对象是**库文件 + 迁移版本**；无 WAL-G（那是 PG 方案） | `sqlite3 db ".backup"` + 每日异地 + 季度恢复演练；切 PG 后再上 WAL-G |
| 日志落盘 | 无 logging 配置 → 只有 journald/stdout | systemd `StandardOutput=journal` + `journalctl` 轮转上限 |
| TLS / 未成年人数据 | 拍照导入与 AI 讲解需监护人确认（17.4 #9），传输必须 TLS | nginx 强制 HTTPS + HSTS；两入口加 `guardian_consent_at` 守卫 |

---

## 6. Top 10 缺口（平台 / 运营视角，按「会不会咬人」排序）

| # | 缺口 | 关联章节 | 为什么排这里 | 建议动作 | 量级 |
|---|---|---|---|---|---|
| 1 | **生产 SQLite 使数据库兜底整体失效**（触发器/复合外键/JSONB 索引/复合主键全无），阶段 0 验收只过 1/5 | 15 阶段 0 验收、16.3 #1/#3/#5、17.1 #3 | 验收表写着「触发器兜底」，生产上根本没有触发器——**文档达标、生产裸奔** | 二选一：切 PG；或改口径为「应用层 + CI 静态」并写进部署文档 | L(5) |
| 2 | **`WorkflowRunner` 零实现 + 生产零工具**（`register_tool` 只在测试里被调用） | 14.1、14.2、15 阶段 2-2、预留-9/10 | 护栏没有车过闸；预算「步数/墙钟」物理上无处挂；V2 迁 LangGraph 无对照基线 | 先做节点表 + runner + 1 只读 1 写工具 | XL(14) |
| 3 | **可观测性零管道**（无指标/无告警/无日志格式/无压测），16.4 九条全 ❌ | 16.4 #1–9、17.1 #1、17.5 全部 | 16.4 的根因不是「没数据」而是「没管道」；事故时看不见 | 中间件计时 + `/metrics`（或先落 §3 的 4 个脚本）+ 6 条告警 | L(5) |
| 4 | **备份/恢复 + 发布回滚缺失** | 附录 E-2、17.4 #10、17.5 #5 | 数据丢不起；且 SQLite 备份窗口 = 停机窗口 | `docs/runbooks/backup-restore.md` + systemd timer + 季度演练 | L(4) |
| 5 | **迁移过滤键门禁 0 实现 + `data_scope` 无语句级标注** | 16.3 #4、附录 D#19、15 阶段 0-4 | 可自动化、成本最低、直接决定「跨 space 写」能否在 review 前被拦 | `check_migration_scope.py` + CI step + 标注格式 | M(2) |
| 6 | **成本三件套全空**：`pricing` 空 + 无对账 + 无 CI 成本回归 | 13.2 #12、16.1 #10、16.4 #6–9、17.1 #7 | 成本是一等约束；现在只能事后看总数，挡不住「重构多调一次视觉模型」 | 补定价 + 对账端点 + 固定语料 job | L(4) |
| 7 | **云解析零真实通道 + `httpx` 不在运行依赖 + 定价空** | 13.2 #13、15 阶段 3-2、17.1 #6 | 管道成品没插电；开通道即 `ImportError` | `httpx` 提运行依赖（S）+ 开两家（商务） | M(1.5)+商务 |
| 8 | **许可证/引用零归档 + CI 无白名单/无 pip-audit** | 附录 A/B、17.2 门禁①②③、D#29 | 法务风险，且门禁一旦加就长期免费 | `docs/licenses/` + `license_check.py` + 前端 `--onlyAllow` | M(2) |
| 9 | **学习闭环三缺：先验降级链退化为 `uniform` + 节点化诊断/停诊缺 + `user_memory_facts` 缺** | 15 阶段 1-3/1-4、预留-6、13.6 | 都是**数据资产型**缺口：现在不留历史，V2 补不回；`user_memory_facts` 是十项预留里唯一完全没做的 | 四个小件并行（先验链 4d + 诊断 4d + 记忆表 1.5d） | L(10) |
| 10 | **14.3 三处缺口：Token 预算未强制 + 第 5 项（重复计划哈希熔断）缺 + 执行器不查 `pii_scrubbed`** | 14.3 预算③⑤、14.3 外发 | 第 5 项是**唯一带真实资损风险**的缺口（低 Token 高频调便宜接口）；pii 检查是 latent | 执行器累加 token / 重复计数 / 加 `requires_pii_scrub` | M(4.5) |

**Top 10 合计 ≈ 52 人日**（占 171 的 30%）；若只做 #1/#3/#4（上线最低线）≈ 14 人日。

---

## 7. 待确认（不猜，逐项指明该问谁）

| # | 事项 | 需要谁确认 | 影响 |
|---|---|---|---|
| 1 | systemd unit 内容：是否 `Restart=`、是否启动前跑 `alembic upgrade head`、`WorkingDirectory`、环境变量来源 | 部署 owner | 决定「迁移时机」与「崩了会不会自愈」 |
| 2 | nginx 配置：`client_max_body_size`、`proxy_read_timeout`、是否终止 TLS、是否限流 | 部署 owner | 决定 150M/300 页大卷能否上传、异步轮询会不会被 504 切 |
| 3 | 生产是否启用 Redis（`APP_REDIS_URL`） | 部署 owner | 决定 kill switch/熔断是否跨进程；不启用则扩 worker 前必须启用 |
| 4 | 生产库文件位置、备份策略、RPO/RTO、最近一次恢复演练时间 | 部署 owner | 附录 E-2 与 17.4 #10 的唯一证据来源 |
| 5 | 日志落盘与轮转（journald 还是文件）、保留天数 | 部署 owner | 事故取证与审计留存 |
| 6 | 是否已有外部 uptime/告警通道（邮件/webhook/IM） | 运维 | 决定告警实现的落点 |
| 7 | `uvicorn` worker 数（现在按 1 判定） | 部署 owner | 多 worker 会使事件总线/进程内锁/kill switch 全部失效 |
| 8 | 首个平台管理员是否已用 `scripts/create_admin.py` 创建、密码是否在密码管理器 | 运维 | 无管理员则公共题审核/贡献队列不可用 |
| 9 | `SchedulerKernel.apply_structural_boost` 在 V1 是否等价于现有 `prereq_gap()` 过滤 | 产品/算法 | 不等价则要补 boost 语义（S） |
| 10 | 自研纯 Python FSRS-4.5 核与 `fsrs-rs` 的数值一致性是否已被接受 | 技术 owner | 决定做对拍（S）还是换绑定（M） |
| 11 | `llm_call_logs` 是否 V1 就要按月分区 | 运维/容量 | 影响阶段 0-5「主键含分区键」判定 |
| 12 | `httpx` 是否计划提为运行依赖（现仅 dev 组） | 技术 owner | 云解析任何真实通道的前置（S） |
| 13 | 13.6 Pxplore「reward 设计」是否属 V1 交付 | 产品 | 决定该行 🟡 还是「不做」 |
| 14 | 阶段 3 干预对照试验由谁执行、预注册文档放哪 | 项目 owner | 纯流程项，不影响人日 |

---

## 8. 复核命令（本报告硬结论均可复跑）

```bash
# 0) 在仓库根
cd "E:/个人ai学习与成长系统项目"

# 1) 边界门禁与用例数（实测：0 违规 / 167 文件 / 746 用例）
cd backend
.venv/Scripts/python.exe -m scripts.check_boundaries
.venv/Scripts/python.exe -m pytest -q --collect-only | tail -1
cd ..

# 2) CI 四 job 与「无成本/无许可证」门禁
grep -n "^  [a-z-]*:" .github/workflows/ci.yml            # backend / frontend / migration-smoke / compose-lint
grep -n "pip-audit\|pip-licenses\|license-checker\|cost" .github/workflows/ci.yml || echo "无安全/许可证/成本 job"

# 3) 迁移门禁缺失（扫描器只扫 app/）
grep -n "app_dir\|migrations" backend/scripts/check_boundaries.py | head
grep -rn "require_space_id\|data_scope" backend/migrations backend/alembic --include=*.py --include=*.sql | head

# 4) 编排/工具/预留缺口
grep -rn "WorkflowRunner" backend/app backend/tests || echo "WorkflowRunner: 0 命中"
grep -rn "register_tool" backend/app backend/tests            # 只有 tests 调用
grep -rn "user_memory_facts\|fsrs_params\|embedding_cache\|retrieval_metrics" backend/app backend/alembic || echo "4 张表均不存在"

# 5) 14.3 预算五件套完成度
grep -n "budget_max_calls\|budget_max_tokens\|max_cost_per_call" backend/app/modules/platform/tool_executor.py backend/app/kernel/contracts/config.py
grep -rn "budget_max_tokens" backend/app --include=*.py | grep -v contracts || echo "budget_max_tokens 无读取点"

# 6) 定价 / 真实通道 / 外发依赖
python - <<'PY'
import json
d=json.load(open("backend/app/kernel/config/defaults.json",encoding="utf-8"))
print("pricing =", d["pricing"])
print("channels =", {k:(v.get("enabled"),v.get("live"),v.get("base_url")) for k,v in d["parse_providers"].items()})
PY
grep -n "httpx" backend/pyproject.toml || echo "httpx 不在运行依赖"

# 7) FSRS 隔离闸门（退出码 0 才算过）
cd backend && .venv/Scripts/python.exe -m offline.fsrs.cli --check-isolation; cd ..

# 8) 部署形态证据（仓库内确实没有）
ls .github/workflows/ ; find . -name "*.service" -o -name "nginx*.conf" -o -name "*deploy*" | grep -v node_modules | grep -v .venv || echo "无 systemd/nginx/部署脚本"

# 9) 许可证归档
ls docs/licenses 2>/dev/null || echo "docs/licenses 不存在"
```

---

## 9. 建议施工顺序（把 §6 与 §3 合成一条线）

| 批次 | 内容 | 人日 | 出口条件 |
|---|---|---|---|
| **第 1 批（止血，2 周）** | 备份 runbook + 定时备份 + 恢复演练；`/metrics` 或 §3 的 4 个统计脚本；6 条告警；systemd/nginx 参数固化 | ≈12 | 能看见 + 能恢复；事故不再靠猜 |
| **第 2 批（让验收成立，3 周）** | 切 PG（或改 16.3 口径）；迁移过滤键门禁 + `data_scope` 标注；compose/CI 跑 PG 负例；`docs/licenses/` + 许可证 job + pip-audit | ≈15 | 阶段 0 验收 5/5；CI 六 job 全绿 |
| **第 3 批（让护栏生效，4 周）** | `WorkflowRunner` + 工具注册（1 读 1 写）+ Token/重复哈希/PII 检查 + `Auditor` | ≈24 | 有车过闸；预算五件套齐 |
| **第 4 批（让学习闭环成立，5 周）** | 先验降级链 + 节点化诊断/停诊 + `user_memory_facts` + 状态历史 | ≈13 | 冷启动不再单点 `uniform`；V2 有历史可回放 |
| **第 5 批（让钱看得住，3 周）** | `pricing` + 对账端点 + 成本回归 job + 云解析 1 家真通道 + 定价落表 | ≈10+商务 | 能回答「这一页花了多少」 |
| **第 6 批（V2 前置，按需）** | 三库真跑（PyEdmine/pyBKT/csKT）+ StanBKT 小样 + FSRS 落表/影子 + 干预试验 | ≈84 | 阶段 3/4 的判据齐 |

> 第 1–3 批 ≈ **51 人日**：做完即可支撑「单用户私有部署 + 越权可拦 + 事故可恢复 + 钱可审计」的最小可信版本；
> 第 4–5 批才谈「学习效果」，第 6 批才是 V2。
>
> 批次合计 12+15+24+13+10+84 = **158 人日**，比 §1.4 的 171 少 13：差额是未排进批次的零散 S 级项
> （附录归档、D 规则补齐、17 章 11 条「加个列/job 就能关」的小项）。批次之间与 §6/§3 有**交叠**（同一件工可能落在不同批次），按批次排期时不要再把交叠项加两遍。

---

**报告结束。** 本文件只新增 `docs/gap/platform-ops.md`，未改任何代码/配置/测试/迁移。
所有「❌ / 缺口」结论均附可复跑命令（§8）；无法从仓库取证的部署项集中在 §7 待确认。