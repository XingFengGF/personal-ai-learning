# 差距分析：开源复用（13 章）· AI 编排（14 章）· 实施顺序（15 章）

> **对照基准**：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`
> 第 13 章（2892–3101）、第 14 章（3102–3189）、第 15 章（3190–3307）。
>
> **实现基准**：仓库当前工作树（`backend/`、`frontend/`、`.github/`、`Makefile`、`docker-compose.yml`）。
> 取证方式：逐项 grep + 读实现文件，行号为**当前工作树**行号；凡代码里没有直接证据的一律写
> **待确认**，不臆测、不把文档自述当实现。
>
> **「0 命中 / 无实现」的口径**：指 **代码范围**（`backend/app`、`backend/offline`、`backend/alembic`、
> `backend/migrations`、`backend/scripts`、`frontend/src`、配置 json/yml/sql）内为 0。
> `docs/`、`README`、`SPEC_INDEX` 与项目书里出现该名词**不算实现**——本文件按此口径逐个复核过
> `WorkflowRunner` / `csKT` / `StanBKT` / `user_memory_facts` / `statistical_difficulty` / `pykt` /
> `Auditor` / `reconcil`（`.py` 内均为 0，仅文档提及）。
>
> **范围声明**：本文件是纯分析产物。**未修改任何代码**，本人只新增 `docs/gap/open-source-orchestration.md`。
>
> **本目录的系列文件**（同批并行产出，章节互不重叠）：`learning-engine.md`（第 4–6 部分）·
> `tenancy-architecture.md`（第 8、12 章）· `shared-kernels.md`（7.1–7.8）·
> `acceptance-ops.md`（第 16/17 章与附录）· `product-ui.md`（第 2、3、9–11 部分）·
> **本文件（第 13、14、15 章）**。跨文件的引用请以各自文件为准，本文件不替它们下结论。
>
> **状态图例**
>
> | 标记 | 含义 |
> |---|---|
> | ✅ | 已实现：代码 + 配置 + 测试可离线验证，且与项目书表述一致 |
> | 🟡 | 部分：骨架 / 接口 / 表结构在，但缺关键一环（未接线、无真实通道、无强制校验、只有注释） |
> | ❌ | 缺失：V1 应做但代码里没有 |
> | ❌(V2) | V2 计划内（15 章阶段 4 / 13.5「V2 才评估」），不计入 V1 缺口 |
> | ❌(V3) | V3 或更晚（13.6 MetaCUB 四约束等），不计入 V1 缺口 |
>
> **估算约定**（工作量列）：S≈0.5 人日、M≈1.5 人日、L≈4 人日、XL≈10 人日，
> 括号内为该口径下的中值；含自测与文档，不含跨设备联调与外部账号申请。

---

## 1. 汇总统计

| 指标 | 数值 | 说明 |
|---|---|---|
| 条目总数 | **115** | 13/14 章逐条 + 15 章阶段 0–4 交付项 + 「V1 必须预留的接口与字段」10 项（编号 1–115，无缺号无重号） |
| 其中 V1 应做 | **103** | 条目总数 − V2 计划内（11）− V3 及更晚（1） |
| 已实现 ✅ | **49** | 含 13.5「明确不引入」10 条（未引入即达标） |
| 部分 🟡 | **33** | 骨架在、缺关键一环 |
| 缺失 ❌ | **21** | V1 应做但无实现 |
| V2 计划内 ❌(V2) | **11** | 13.1 EduCDM / csKT / pyKT / KT²（4）、13.5 V2 沙箱（1）、14.4 LangGraph（1）、15 阶段 4（5） |
| V3 及更晚 ❌(V3) | **1** | 13.6 MetaCUB 四约束（V3 Bandit） |
| **V1 缺口数（🟡+❌）** | **54** | 占 V1 应做条目的 **52%** |
| **V1 缺口粗估** | **≈ 94 人日**（区间 78–110） | 逐个尺寸中值累加：XL×1、L×13、M×19、S×7；14 行标「并入 / 合并计 / 随 51 / 计入」，去重前朴素和为 104 人日。含自测与文档，**不含**外部账号开通与商务周期 |

**缺口按章节分布（V1 内；与明细表逐行一一对应）**

| 章节簇 | 条目 | 其中缺口 | 估人日 | 性质 |
|---|---|---|---|---|
| A. 13.1 八库与离线边界 | 9 | 4 | 10.0 | 依赖真实数据与重依赖，**唯一例外是 pyBKT CI 断言（S）** |
| B. 13.2 云解析选型纪律 | 5 | 4 | 4.0 | 卡在「零真实通道 + 定价空 + httpx 缺」 |
| C. 13.3 FSRS PoC | 7 | 3 | 2.0 | 完成度最高，只差复习量指标与核形态确认 |
| D. 13.4 基础设施 | 6 | 4 | 7.5 | ARQ / 页面分类 / 分区键 / settings Schema，可增量替换 |
| E. 13.5 不引入与 V1 替代 | 12 | 1 | 4.0 | E6 规则校验器 |
| F. 13.6 只借思想 | 11 | 5 | 9.5 | **记忆三层 + 记忆证据 + 自审节点** |
| G. 14.1–14.2 编排与职责 | 8 | 6 | 18.0 | **架构性**，越晚越贵（WorkflowRunner / 工具注册 / Auditor） |
| H. 14.3 护栏与预算五件套 | 11 | 6 | 4.5 | Token 未强制、第 5 项熔断缺、步数/墙钟无处挂 |
| I. 14.4–14.5 V2 与网关 | 3 | 1 | 0.0 | 网关热更已达标；仅「多步诊断/记忆异步批」无处落 |
| J. 15 阶段 0 地基 | 8 | 4 | 4.0 | settings Schema / 迁移门禁 / 日志分区键 / 账单 ID |
| K. 15 阶段 1 MVP 闭环 | 8 | 3 | 9.5 | 先验降级链 / 节点化诊断 / 变化展示 |
| L. 15 阶段 2 V1 增强 | 6 | 5 | 6.0 | 定价与对账 / 抽检 / CI 门禁 / 块分配 |
| M. 15 阶段 3 验证 | 6 | 5 | 13.5 | 三方 KT 对比是主交付，目前无法交付 |
| N. 15 阶段 4 V2 | 5 | 0 | 0.0 | 全 V2 |
| O. 预留 10 项 | 10 | 3 | 1.5 | `user_memory_facts` 缺、ToolExecutor 签名与两层分离未生效 |
| **合计** | **115** | **54** | **94.0** | — |

> 注 1：13.5 的「明确不引入」按 ✅ 计入（不引入即达标），因此条目数多、缺口数少。
> 注 2：阶段 3 第 1 项「干预对照试验」按 ❌ 计入缺口，但工作量标「流程项」→ 0 人日。
> 注 3：13.6 Pxplore（第 47 行）与阶段 1 命题 Agent（第 58 行）标「待确认」，工作量未计入上方 94 人日。

---

## 2. 明细表

### 2.1 第 13.1 节｜A 类认知诊断与知识追踪：八个算法库的接入深度

> **边界先说清**：本节八库全部属于「**离线 / 不生产**」——
> `backend/pyproject.toml:6-20` 生产依赖里没有 torch / numpy / scipy / 任何 KT·CDM 库；
> 可选库只登记在 `backend/requirements-eval.txt`（文件头自述「不参与任何生产构建」）；
> `backend/.dockerignore` 显式排除 `offline/` 与 `requirements-*.txt`；
> `backend/scripts/check_boundaries.py:54-71` 把 `fitz / torch / pytesseract / docling / mineru`
> 等列为禁 import 名单（CI 每次都跑）。**这层隔离是达标的，可以作为基线沿用。**

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 1 · 13.1 2905–2916 PyEdmine | v1.0.0 LTS 锁死、经 adapter 层隔离、作**离线评估唯一入口**、直接采用 `seqEnd5/queNum5/double_cold` 三档 | `evaluation/adapters.py:300-309`（adapter + 行格式 `triples(user_id,item_id,score)`）、`requirements-eval.txt:34-38`（GitHub tag 固定 v1.0.0）、`evaluation/contracts.py:38-63`（三档定义）、`evaluation/runner.py:55`、`evaluation/cli.py` 全链路 | 🟡 | 只有「可用性探测 + `attempt_events`→三档输入格式」；`predict()` 一律 `BackendNotReady(reason=v1_interface_only)`（`adapters.py:246-255`），**不训练不推理**，所以三档冷启动只能对 `rule_beta`/`majority` 出数，PyEdmine 那条腿跑不出真实对比 | `backend/offline/evaluation/`（新增离线 runner），复用 `evaluation/adapters.py` 的 convert 输出 | L（4） |
| 2 · 13.1 2918–2926 pyBKT | 锁 `pybkt>=1.5,<2`、requirements 写死、**CI 加断言**、定位 V1 离线基线 | `requirements-eval.txt:28`（`pybkt>=1.5,<2` ✅）、`evaluation/adapters.py:60-72`（spec + 版本说明） | 🟡 | 版本约束只写在 txt；`adapters.py:9-10` 明确「代码里不出现版本号」，而 `.github/workflows/ci.yml` 全文件**没有任何版本断言步骤** → 项目书要求的「CI 里加断言」未落地，1.4.3 装进来也不会失败 | `.github/workflows/ci.yml` 新增 `eval-deps` job（grep requirements-eval.txt + `pip index`/`importlib.metadata.version` 断言） | S（0.5） |
| 3 · 13.1 2928–2940 EduCDM | V2 重点研究，不直接上线；v1.0.1 含 ICD/KaNCD；**首次 import 前把 LICENSE 原文归档进 `docs/licenses/` 并在 CI 白名单登记** | 无实现（全仓 `EduCDM` 仅出现在 `attempts/models.py:243` 的一句注释里）；`docs/licenses/` **目录不存在**（`Test-Path` 为 False）；`docs/` 下只有 `audits/`、`integrations/` | ❌(V2) | 缺：adapter 槽位、LICENSE 归档、CI 白名单。**注**：LICENSE 归档是「首次 import 前」的前置义务，一旦 V2 要动 ICD，这条会立刻变成阻塞项 | 预留 `adapters.py:BACKEND_SPECS` 增一条（enabled=False）+ `docs/licenses/README.md` 先立目录 | —（V2） |
| 4 · 13.1 2942–2947 csKT | V2 冷启动对比基线（kernel bias + cone attention，DOI 10.1016/j.eswa.2024.125988） | 无（`csKT` 全仓 0 命中）；15 章阶段 3 第 4 项要求「pyBKT vs csKT 三档对比」 | ❌(V2) | 连 spec 槽都没有，阶段 3 的对比表缺一条腿 | 同 3，`BACKEND_SPECS` + `ADAPTERS` 增 `csKT`（源码在 pykt.org，非 PyPI） | —（V2） |
| 5 · 13.1 2949–2954 py-irt | 1PL/2PL/4PL、变分推断；**标定 UQFP 第 5 组 `statistical_difficulty`**；群体样本不足不出参数 | `evaluation/adapters.py:73-81, 288-297`（adapter，`triples` 格式）；`requirements-eval.txt:32` `py-irt>=0.4,<1` | 🟡 | 标定目标不存在：全仓 `statistical_difficulty` **0 命中**；`questions/models.py:202-228` 的 `question_profiles_uqfp` 只是一列 `profile JSONB` 空壳（"Simplified UQFP profile (V1 required groups only)"），没有五组结构，py-irt 出来的参数**无处可落** | `questions/models.py` 增 `statistical_difficulty` 列（可空）+ `questions/quality.py` 接标定结果 | M（1.5） |
| 6 · 13.1 2956–2964 StanBKT | 离线跑，把后验宽度回流成 `user_knowledge_states.uncertainty` 的**校准参照**；不进在线链路；阶段 3 第 4 项要求「小样验证后验区间覆盖率」 | 无 StanBKT（全仓 0 命中）。可承接的两头都在：`attempts/service.py:460` 写 `uncertainty`、`evaluation/metrics.py:276` `posterior_coverage` + `:324` `coverage_deviation` | ❌ | 校准参照缺失 → `uncertainty` 目前只有 Beta 区间半宽这一个来源，4.6「详细模式」的 uncertainty 没有统计学对手方；阶段 3 的「后验覆盖率达标」无法对小样 StanBKT 验证 | `backend/offline/calibration/`（Stan/HMC 需 cmdstanpy，进 requirements-offline.txt） | L（4） |
| 7 · 13.1 2966–2969 pyKT | 日常不装，试深度模型时才引入（DKT/AKT/GKT/csKT 基准平台） | 无（`pykt` 0 命中） | ❌(V2) | 无 spec 槽。可接受：项目书本身说「按需」 | 与 4 合并排期 | —（V2） |
| 8 · 13.1 2971–2977 KT² | 参考实现非库；树状知识点 + HMM 树 + EM + 流式增量；作 4.4 分层策略的**离线基线** | 无（0 命中） | ❌(V2) | 无基线实现；4.4 分层策略理论依据在代码里没有对应实验 | `backend/offline/evaluation/baselines/kt2.py`（V2） | —（V2） |
| 9 · 13.1 2913 / 3012 边界 | 「离线影子评估专用，不进在线请求链路」；torch 永不进生产镜像 | `pyproject.toml:6-20`（无 torch/numpy）、`.dockerignore`（排除 `offline/`、`requirements-*.txt`）、`scripts/check_boundaries.py:54-71`（禁 import 名单）、`tests/kernel/test_boundaries.py:13-25`（违规样本必须被发现） | ✅ | 无。**这条边界是本项目做得最好的一块，后续接真实库时要守住**：新增任何 `offline` 依赖只能进 `requirements-offline.txt` | — | — |

### 2.2 第 13.2 节｜B 类文档解析：云 API 选型纪律

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 10 · 13.2 2993–2995 | 业务代码**只认逻辑通道名**，换供应商 = 改配置、不改代码不发版 | `ingestion/routing.py:50-143`（纯配置驱动选路，无 stage/provider 字面量）、`adapters/parse/registry.py:80-121`（通道→provider 解析，`enabled=false` 直接 `ProviderDisabled`，**结构上不可能发请求**）、`kernel/config/defaults.json:63-83`（`parse_routing` 三档 profile）、`:163-288`（四个逻辑通道配置槽） | ✅ | 无。设计正确：换厂商只改 `parse_providers.<channel>.adapter/base_url/submit_path/response_map` | — | — |
| 11 · 13.2 2996–2998 | 阶段 0 逐家核官方定价页，结果写进 `config_registry.pricing`；阶段 2 做一次真实账单对账 | `kernel/config/defaults.json:162` → **`"pricing": {}`（空对象）**；全仓 `reconcil` **0 命中**（无对账逻辑/脚本/报表端点） | ❌ | 定价表空 → 预算门禁只能按 `budget.monthly_credits` 的粗粒度额度算，无法回答「这一页解析到底花了多少」；月度对账完全没有 | `defaults.json:pricing` 补五通道单价；`platform/` 增 `GET /cost/reconcile`（`space_cost_monthly` × `parse_tasks.cost_credits` × 供应商账单 CSV） | M（1.5） |
| 12 · 13.2 2998–2999 | **至少配两家**（L1 通道停机时 K12 导入不能整体不可用） | `defaults.json:163-288` 四个通道全部 `enabled=false, live=false, base_url=""`；`adapters/parse/registry.py:28-35` 的四个「厂商 adapter」全是**占位名**，统一回落 `HttpJsonParseProvider`（一个通用 HTTP 适配器 + 四个配置槽）；真实供应商 0 家 | ❌ | 不是「两家」，是「零家」；且 `httpx` **不在生产依赖**（`pyproject.toml:6-20` 无 httpx，仅 dev 组），真打开通道会 ImportError | ①`pyproject.toml` 提 `httpx` 进运行依赖（S）；②开通两家真实账号并核价（外部，非人日能解决） | S（0.5）码 + 商务 |
| 13 · 13.2 2999–3000 | 全部通道必须满足：`pii_policy=scrub_required`、异步可轮询、可设单文件成本上限 | PII：`ingestion/pipeline.py:611-666`（submit 前硬闸门 + `pii_scrubbed` 失败即 `pii_scrubbed_required`）、`ingestion/pii.py`、`defaults.json:95-98`；异步：`parse_tasks.next_poll_at`（`ingestion/models.py:130-133`）+ `ingestion/worker.py` 轮询机；成本上限：`pipeline.py:1055-1109` + `defaults.json:93 per_doc_max_credits=2.0` | 🟡 | 代码齐；但「全部通道」在零真实通道下**无法验证**（没有一次真实回传能证明 `response_map` 抽得出 `cost_credits`/`confidence`） | 与 12 合并验收：一页真实账单 + 一次真实 bbox 回传 | S（0.5，验收脚本） |
| 14 · 13.2 2985–2991 表格五类通道 | 教育批改/整卷多模态/中文通用/通用 VL 兜底/学术表格；坐标+页码 100% 溯源 | 逻辑通道上限四类（`edu_mark_agent`/`cn_doc_parse`/`general_vl`/`academic_latex`）；溯源契约在：`kernel/contracts/document.py:47-57`（`source_ref`/`page_bboxes`/`external_task_id`/`cost_credits`/`parser_confidence`） | 🟡 | 缺「学术/财报式复杂表格（坐标+页码 JSON）」这一类的显式通道；bbox 只在契约与 `parse_tasks.payload` 里存在，没有 bbox 抽检工具（16.1 要求每通道每批抽 50 题） | `defaults.json:parse_routing` 增 `table_heavy` profile + `ingestion/` 增 bbox 抽检脚本 | M（1.5） |

### 2.3 第 13.3 节｜间隔重复（FSRS，V1 仅 PoC）

> 结论：**这是 13 章里完成度最高的集成**（`backend/offline/fsrs/` 14 个文件、`tests/offline/test_fsrs_poc.py` 约 39KB）。
> 只有 3 处需要动，其余可原样保留。

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 15 · 13.3 3004–3010 | 三子项目定位：`fsrs-rs` BSD-3 可进生产镜像；`py-fsrs`/`ts-fsrs` MIT 仅离线；`fsrs-optimizer` BSD-3 依赖 torch 仅离线脚本 | `requirements-offline.txt`（`fsrs>=6.0,<7.0`、`fsrs-optimizer>=5.0,<6.0`、`torch`）；实际核心是**自研纯 Python FSRS-4.5**（`offline/fsrs/builtin.py:1`「纯 Python 实现的 FSRS-4.5（不依赖 numpy / torch / fsrs 包）」）；`fsrs_optimizer` 只做探测/拟合（`offline/fsrs/optimizer.py:113-218`） | 🟡 | **形态偏离**：项目书说生产调度消费 `fsrs-rs` Rust 核（pymupdf 式绑定），仓库用的是自己写的 17 参数 FSRS-4.5。`fsrs` 包登记了但代码没 import（只用 `fsrs_optimizer` 拟合，产出 17 权重喂给 builtin）→ 自研核与上游 `fsrs-rs` 的数值差异**未验证** | 二选一：①在 `docs/integrations/fsrs_poc.md` 固化「自研核 vs fsrs-rs」对拍（S）；②V2 换 `fsrs-rs` 绑定 | S（0.5） |
| 16 · 13.3 3012–3018 | `torch` 只允许出现在离线批处理，**不得进 FastAPI 生产镜像 requirements**；生产只消费 `fsrs_params(...)` JSON | `offline/fsrs/isolation.py`（扫描 app/migrations/alembic/scripts 禁 `offline` 导入）、`tests/offline/test_fsrs_poc.py:792-841`（`migrations/` 放一个 `import torch` 必须被抓到）、`pipeline.py:346`（「只写 JSON/CSV，不建表、不写库」）、`.dockerignore` 排除离线物 | ✅ | 无。三道闸（依赖清单隔离 / 目录隔离 / 扫描闸）都在 | — | — |
| 17 · 13.3 3020–3024 | 单 space ≥ 400 条 E1/E4 才允许拟合个人参数；不足用群体默认 + 显式低置信 | `offline/fsrs/params.py:42` `guardrails: {"min_events_for_personal_fit": 400, "reviews": 96}`；`params.py:319-323` 校验该项必须是 int | ✅ | 无。门槛写进了发布门（`validate_payload`），不达标不能写 `fsrs_params.json` | — | — |
| 18 · 13.3 3024–3025 | 对比基线是 **Brier + log-loss + 分箱校准曲线 + 同保持率下的实际复习量**，不是正确率 | Brier/log-loss/分箱校准：`offline/fsrs/baseline.py`、`calibration.py`、`offline/fsrs/builtin.py`；**复习量**：`baseline.py:29`「同保持率下的实际复习量本 PoC **没有**实现」、`pipeline.py:322` 同述 | 🟡 | 四指标缺一，且缺的正是「FSRS 到底省不省时间」这个决策指标 → 阶段 3「达标才替换」缺一个判据 | `offline/fsrs/baseline.py` 增按保持率对齐的复习次数模拟（固定间隔 vs FSRS 各跑一遍） | M（1.5） |
| 19 · 13.3 3026 | 保持率读 `spaces.settings.scheduler_poc.desired_retention`（初中 0.85 / 大学 0.92），FSRS 内部**不许硬编码** | `defaults.json:12-16`（`scheduler_poc.desired_retention=0.85`，`enabled=false`）、`:292-343`（各 stage profile，college 0.92）、`planning/scheduler.py:100-131`（`scheduler_poc.enabled` 非 false 直接抛错 fail-closed） | ✅ | 无 | — | — |
| 20 · 13.3 3027–3037 | rating 映射（Again/Hard/Good/Easy ↔ E1错/E2/E1对/E4E5）+ **校准曲线单调性否决** + 不达标永久回退固定间隔 | `offline/fsrs/rating.py:15-49`（映射表 + 每个歧义点写明判定理由，如 E3→Hard、错答一律 Again、耗时阈值=中位数×2.0）、`calibration.py`（分箱 + 单调性）、`rating.py:108-116`（E6 include/exclude 策略） | ✅ | 无。映射文档化程度高于项目书要求 | — | — |
| 21 · 13.3 3002 / 3039–3041 | V1 仅 PoC 不进生产链路；先修抑制逻辑在 `SchedulerKernel.apply_structural_boost`，与 FSRS **叠加不是二选一** | 生产调度仍是固定间隔：`planning/scheduler.py`（`fixed_interval`）、`defaults.json:9-10`；先修抑制以 `SchedulerKernel.prereq_gap()` 体现（`planning/scheduler.py:137`，被 `selector.py:151-166` 调用） | 🟡 | 功能在，但**方法名不是** `apply_structural_boost`，且 V1 是「按 prereq_gap 过滤候选」而非「对间隔施加结构性 boost」——与 6.2 的原始意图是否等价，**待确认** | 若确认要 boost 语义：`planning/intervals.py` 增 `structural_boost(gap)` 并在 `scheduler.py` 叠加 | S（0.5，先确认口径） |

### 2.4 第 13.4 节｜A 类基础设施

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 22 · 13.4 3047 | PostgreSQL 主库（触发器隔离的地基） | `pyproject.toml:14`（asyncpg）、`migrations/sql/002-005`（复合 FK + 三个触发器，PG-only）、`alembic/versions/002_postgres_hardening.py:86-99` | ✅ | 无。SQLite 下整段 no-op，PG 下才生效——设计正确 | — | — |
| 23 · 13.4 3048 | pgvector（`halfvec` + HNSW + iterative scan） | `alembic/versions/003_pgvector_embedding_vec.py`（`halfvec(1024)` 真列 + HNSW）、`ingestion/retrieval.py`（关键词/向量/元数据混合）、`defaults.json:356-366` | 🟡 | `iterative scan` 未见显式设置（`hnsw.iterative_scan`）；真实 PG 上 EXPLAIN 未验证（`docs/INTEGRATIONS.md` 自述 🟡） | `ingestion/retrieval.py` 建索引时带 `SET hnsw.iterative_scan = relaxed_order` | S（0.5） |
| 24 · 13.4 3049 | FastAPI 后端框架 | `pyproject.toml:7`、`app/main.py`、`kernel/http/*` | ✅ | 无 | — | — |
| 25 · 13.4 3050 | Pydantic（含 `spaces.settings` **JSON Schema**） | `pyproject.toml:8`、`app/modules/*/schemas.py` 全量 Pydantic v2 | 🟡 | `spaces.settings` 是**自由 JSONB**（`identity/models.py:108`），无 JSON Schema 校验、无 `jsonschema` 依赖（`jsonschema` 全仓 0 命中）；`config_service.publish` 也不校验 section 结构 → 任意 JSON 都能写进配置并热更生效 | `platform/config_service.py:_apply` 增 section schema 校验（手写校验器即可，不必引 jsonschema） | M（1.5） |
| 26 · 13.4 3051 | ARQ 异步任务（async 原生、轻），**不装 Celery** | `pyproject.toml` **无 `arq`**；异步处理是**自研 DB 轮询**：`ingestion/worker.py:1-30`（扫 `parse_tasks.next_poll_at` 到期行）+ `parse_polling` 退避配置（`defaults.json:344-350`） | ❌ | 与项目书选型不一致：没有任务队列、没有 worker 进程模型、没有重试队列；`parse_tasks` 轮询靠 `BackgroundTasks`/外部 cron 触发（`pipeline.py:5-9`）。Celery 也确实没装（这点达标） | 要么补 ARQ（新增 `arq` 依赖 + `WorkerSettings` + `Makefile` 目标），要么在 `docs/CONTRACTS.md` 立「V1 用 DB 轮询替代 ARQ」的决策记录 | L（4，补 ARQ）/ S（0.5，立决策） |
| 27 · 13.4 3052 | PyMuPDF **仅本地启发式页面分类**（取文本层字符密度），不渲染不分发；介意则换 `pypdf` | 两库都**没用**；`fitz/pymupdf` 只出现在**禁用名单**（`scripts/check_boundaries.py:56-57`、`tests/kernel/test_boundaries.py:27`）；`routing.py:58` 的 `page_type` 参数**无人计算**（只透传） | ❌ | 三层路由缺少第一层「页面分类」输入：`page_type`/`confidence` 恒为 None（`routing.py:141`）→ 16.1「解析器路由准确率 ≥90%」无数据可算，路由只能靠 `mime` + 页数 | `ingestion/` 增 `page_classifier.py`（pypdf 取字符密度，**不用 PyMuPDF**，规避 AGPL），输出回填 `RouteDecision.page_type` | M（1.5） |

### 2.5 第 13.5 节｜明确不引入（含 V2 才评估项、V1 替代方案）

> 本节多数条目「不引入即达标」，逐条核对**是否真的没引入**（含 CI 禁用名单佐证）。

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 28 · 13.5 3061 | Docling / MinerU 本地 / Marker / Dolphin / olmOCR / dots.ocr / PaddleOCR 本地**全部不引**（本地权重违反部署前提 3） | 生产依赖无（`pyproject.toml:6-20`）；`scripts/check_boundaries.py:54-71` 禁 `docling/marker/mineru/paddleocr/pytesseract/easyocr/fitz`；改走云 API（见 13.2） | ✅ | 无 | — | — |
| 29 · 13.5 3062 | 任何本地 embedding 模型（bge/gte/e5）不引，走 `LLMClient.embed` | 无本地 embedding 依赖；embed 走网关：`tutor/llm_client.py:552-609`（`embed` 同走预算/PII/记账）、`kernel/contracts/llm.py`、`defaults.json:48-52` | ✅ | 无 | — | — |
| 30 · 13.5 3063 | OpenSandbox 不引（只有 self-host，自建=运维） | 无依赖、无 compose 服务 | ✅ | 无。V2 若要买托管见第 36 行 | — | — |
| 31 · 13.5 3064 | LiteLLM Proxy / USTC Gateway / Higress **不引**（已有自有网关；USTC 为 AGPLv3） | 无依赖；网关是自研 `adapters/llm_gateway.py`（OpenAI 兼容薄客户端）+ `tutor/circuit.py` | ✅ | 无 | — | — |
| 32 · 13.5 3065 | LangGraph（V1）不引：V1 用 `WorkflowRunner` + `ToolExecutor` 够用 | `langgraph` 0 命中 ✅；**但被替代的那一半不存在**——`WorkflowRunner` 全仓 0 命中（见第 51 行） | ✅ | 无依赖这点达标；但「LangGraph 不引」的前提「V1 有自己的编排器」没满足，属第 51 行的缺口，此处不重复计数 | 见第 51 行 | — |
| 33 · 13.5 3066 | Graphiti / Mem0 / Letta 不引（V1 一张 `user_memory_facts` + pgvector 够用） | 三个库 0 命中 ✅；**但那张表也不存在**（见第 110 行） | ✅ | 无依赖达标；替代方案未落地，属预留第 6 项缺口 | 见第 110 行 | — |
| 34 · 13.5 3067 | Neo4j / Kuzu 图库不引（Postgres 递归 CTE 够） | 无依赖；先修关系用 PG 递归走查：`knowledge/service.py:1053-1117`（先修链）、`knowledge/contracts.py:59-64` | ✅ | 无 | — | — |
| 35 · 13.5 3068–3069 | DeepTutor / Prismer.AI / Open Notebook 不引；Wrong Notebook **只借分类法不引代码** | 无依赖、无 vendored 代码；错因分类见 `questions/quality.py`（`user_confirmed`/`contributor_self_report`）——**是否覆盖 `wrong_question_reasons` 分类法，待确认** | ✅ | 无代码引入；分类法覆盖度待确认 | — | — |
| 36 · 13.5 3070 | OATutor 内容库**不得抓取进生产题库**（CC BY 三本 OpenStax 改编） | 题库为空表 + 自有 fixture（`tests/fixtures/`）；`questions` 无批量灌库脚本；`source_ref` 需显式 authority_ref 才可发布（`questions/service.py:1207-1212`） | ✅ | 无 | — | — |
| 37 · 13.5 3071–3072 | Docker 编排 / K8s 不用（compose 足够）；MasteryTrace 不引（pyBKT+py-irt 已覆盖） | `docker-compose.yml`（postgres+redis+backend，CI 有 compose-lint）；无 k8s 清单；MasteryTrace 0 命中 | ✅ | 无 | — | — |
| 38 · 13.5 3074–3079 | V2 才评估托管能力：代码执行沙箱（阿里云 Agent Sandbox）/ 独立评测环境 | 无实现、无配置位 | ❌(V2) | 缺「E6 沙箱」占位配置（V2 触发时才需要） | V2 | —（V2） |
| 39 · 13.5 3081–3084 | **V1 替代方案**：E6 由用户贴代码运行输出 + 系统规则校验（编译/测试用例/边界值），证据权重 0.60（自评）/0.85（规则客观判分） | 权重已在契约里：`kernel/contracts/evidence.py:52-57`（E6=0.85、`E6_SUBJECTIVE_WEIGHT=0.60`）、`:83-84`（非客观判分回落 0.60） | 🟡 | **规则校验器不存在**：`stdout` 只出现在 CLI 编码设置（`knowledge/importers/cli.py:216`）、`rule_check` 0 命中 → 用户贴的输出无处提交、无编译/用例/边界值校验、无法把 E6 从 0.60 升到 0.85 | `modules/attempts/` 增 `e6_verifier.py`（受限语法白名单 + 测试用例执行，或先做纯静态规则）+ `POST /attempts/{id}/e6-evidence` | L（4） |

### 2.6 第 13.6 节｜只借思想不引入代码

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 40 · 13.6 3090 | cn-math-taxonomy：11 学科 4234 知识点的拓扑与先修边；**两题判定 + `unstable`**；「回溯到根」的先修追溯交互 | 导入器：`knowledge/importers/taxonomy.py`（JSON/JSONL/CSV、别名映射、版本化幂等、`source_ref`/`graph_version` 强制、缺失即报 `source_ref_missing`/`graph_version_missing`）；`unstable`：`attempts/service.py:448-452`（最近两次独立结果不一致）；回溯到根：`knowledge/service.py:1053-1117` | ✅ | 无代码引入；拓扑数据本身未接入（上游文件不在仓库，属阶段 2 第 3 项的外部依赖） | — | — |
| 41 · 13.6 3091 | Inno Agent：三层记忆的**层间刷新策略**（轨迹层不可变 / 摘要层日批 / 综合层周批且人工可编辑）；Practice Lab 输出回流为学习事件 | **无任何记忆模块**（`user_memory_facts`/`memory` 相关表与代码 0 命中）；只有 `attempt_events` 一条轨迹 | ❌ | 三层记忆、批处理刷新、人工编辑入口全缺；「Practice Lab 输出回流」也没有对应入口 | V1 只需最小骨架：`platform/models.py` 增 `user_memory_facts`（见第 110 行）+ 离线日批脚本 | L（4） |
| 42 · 13.6 3091 | 「用真实轨迹做后训练时必须先去标识化」→ `agent_tasks` **从第一天就存可去标识的 prompt/response 对** | `platform/models.py:146-205`（`agent_tasks`：`prompt_redacted`/`input_redacted`/`output_redacted`/`config_version_snapshot`/`state_snapshot_before`/`rollback_reason`）、写入点 `tool_executor.py:584-602, 645-661` | ✅ | 无。命名即承诺：只存脱敏列，没有明文 prompt/response 列 | — | — |
| 43 · 13.6 3092 | DeepTutor：**Tools（原子写操作）/ Capabilities（确定性编排）两层分离** | 无 Capabilities 层、无编排器；`platform/contracts.py:177-196` 只有 `ToolCatalog`（注册面） | ❌ | 两层里只有「工具注册面」这一半，且这个注册面**生产零注册**（见第 52 行）；缺确定性编排层 → 编排与工具混在业务 service 里 | 与第 51/52 行合并：`app/orchestration/capabilities/`（纯确定性步骤）+ `WorkflowRunner` | L（4） |
| 44 · 13.6 3092 | 记忆断言必须挂证据：`user_memory_facts.source_event_ids UUID[] NOT NULL`，无证据不许写入 | 表不存在 | ❌ | 见第 110 行（V1 预留项硬要求） | `platform/models.py` 建表 + `CHECK (cardinality(source_event_ids) > 0)` | M（1.5） |
| 45 · 13.6 3093 | LLMux / GPT-Load / OmniRoute：模型别名、健康排序故障转移的**交互设计**（实现在 7.1 熔断，不依赖这些库） | `tutor/llm_client.py:1-20`（预算门→熔断→降级链）、`:864-871`（`provider:{x}` 熔断键）、`tutor/circuit.py`（滑窗失败率）、`adapters/llm_gateway.py:list_models` 60s 缓存 | ✅ | 无库引入、交互（别名/健康排序/降级）已在客户端实现 | — | — |
| 46 · 13.6 3094 | MetaCUB：延迟反馈/动态人群/冷却约束/双层预算四约束（**V3 Bandit**） | 无实现；冷却约束的雏形在 `planning/selector.py:172` `_is_cooling` | ❌(V3) | V3 才需要，V1 不扣分 | V3 | —（V3） |
| 47 · 13.6 3095 | Pxplore：learner state schema 与 reward 设计；**GRPO 不碰** | learner state schema 已有主体（`user_knowledge_states`/`user_capability_states`）；reward 设计无对应实现（无 reward/bandit 代码） | 🟡 | 「reward 设计」是否要在 V1 落，项目书未给 V1 交付物 → 待确认；GRPO 确实没碰 ✅ | 待确认后落到 `planning/ranking.py` | 待确认 |
| 48 · 13.6 3096 | AstraLoom 5 步 paper pipeline：管道自愈思想，但在异步 API 下**必须改成幂等轮询状态机**，不能简单重提 | `ingestion/state.py`（`assert_transition` 禁止跳状态）、`ingestion/worker.py`（到期轮询、退避 `defaults.json:344-350`）、`parse_tasks` 唯一幂等键 + 活跃代唯一索引（`ingestion/models.py:94-107`） | ✅ | 无「简单重提」问题：重试走 `attempt_count`/`max_attempts`/`next_poll_at` | — | — |
| 49 · 13.6 3097 | Claude Skills 8 阶段审查流：**诊断报告生成后的自审节点**，防 LLM 编数据 | 无诊断报告生成器、无自审节点（`Auditor`/自审/grounding 全仓 0 命中） | ❌ | 与 14.2 的 `Auditor` 是同一处缺口；没有报告生成，就没有自审挂点 | 随 `Auditor` 一起做（第 55 行） | —（并入 55） |
| 50 · 13.6 3098 | CoLearn：软证据 BKT 思路；**数值结论不当硬证据** | 软证据权重已实现：`attempts/evidence.py:156-182`（`evidence_weight` 与 `soft_evidence_weight` 双轨）、`kernel/contracts/evidence.py`、API 暴露 `attempts/api.py:405-420` | ✅ | 无 | — | — |

### 2.7 第 14.1–14.2 节｜统一编排 + 逻辑职责

> **这两节是全仓最大的结构性缺口**：写护栏（`ToolExecutor`）已经修得非常扎实，但它**没有上层编排器**，
> 也没有任何**被它管理的生产工具**——护城河修好了，城是空的。

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 51 · 14.1 3104–3109（7.8） | V1「统一编排主流程 + 可插拔专业工具集 + 统一 LLM 网关」；实现见 7.8 `WorkflowRunner` | **`WorkflowRunner` 全仓 0 命中**；只有它的**数据痕迹**：`platform/models.py:157` `agent_tasks.workflow_id`、`kernel/contracts/config.py:87` `ToolCallRequest.workflow_id`、`tool_executor.py:53` 幂等模板 `{workflow_id}:{node_id}:{tool_name}:{deterministic_target_id}` | ❌ | 三样里只有「网关」在。缺：节点模型、执行顺序、每步重放、步数计数（预算第 1 项）、失败收敛。**连带**：预算「最大步数」无处可数、审批通过后的自动恢复执行没有承接方（`platform/README.md:68` 自己写着「由 WorkflowRunner 恢复时重放」，而它不存在） | `app/orchestration/runner.py`（节点=确定性步骤；`run(ctx, workflow_id)`；每节点产 `ToolCallRequest` 交给 `ToolExecutor`） | XL（10） |
| 52 · 14.1 3106–3107 | 可插拔专业工具集 | 注册面有：`platform/contracts.py:177-196`（`ToolCatalog.register_tool`）、`tool_executor.py:109`；**生产零注册**——`register_tool` 调用只出现在测试（`tests/modules/test_platform.py:140-141`、`test_redis_vector.py:374`） | ❌ | 业务写路径（题目入库、事件写入、任务完成）全部直连 module service，**绕过 ToolExecutor** → 写护栏对真实业务写操作实际不生效 | 把题库/测评/规划/知识的写操作包成工具函数并注册（每个模块 `tools.py`） | L（4） |
| 53 · 14.1 3107 | 统一 LLM 网关 | `tutor/llm_client.py`（`SqlLLMClient`：预算→熔断→降级→记账五关全在）+ `adapters/llm_gateway.py`（OpenAI 兼容薄客户端，不引 LiteLLM） | ✅ | 无 | — | — |
| 54 · 14.2 3115 | Orchestrator = `WorkflowRunner` | 见第 51 行 | ❌ | 同 51，不重复计数 | 同 51 | —（并入 51） |
| 55 · 14.2 3116 | 学习导师 = `TutorAgent`（**唯一**有 LLM 对话能力的模块） | `tutor/` 全模块：`service.py`（43KB）、`ladder.py`（L0–L4）、`progress.py`（`ProgressDetector`）、`rubric.py`、`prompts.py`、`api.py:320-446`（会话/回合/提示/解法/进度/评分）；`api.py:4-5` 显式声明「V1 tutor 无工具调用，故不经 ToolExecutor」 | ✅ | 无 | — | — |
| 56 · 14.2 3117 | 审核 = `Auditor`（**确定性校验器**） | 无（`Auditor` 0 命中）。最接近的是确定性校验散落在各 service 的 `validate_*`（如 `attempts/evidence.py:100-130`） | ❌ | 缺一个「LLM 产出 → 确定性校验 → 通过/打回」的统一节点；13.6 的 8 阶段自审也挂不上 | `app/orchestration/auditor.py`（纯函数校验：字段/数值域/引用存在性/与 `attempt_events` 对账） | L（4） |
| 57 · 14.2 3118 | 题库/命题/测评/记忆/规划/知识/责任 = **工具函数，不是 Agent** | 无 Agent（好事）：全仓无 `app/agents/`；但七个域的写操作是 module service 方法，**不是** `ToolExecutor` 工具函数 | 🟡 | 「不是 Agent」达标 ✅；「是工具函数」未达标（同第 52 行） | 同 52 | —（并入 52） |
| 58 · 14.2 3120 | V1 明确不设「命题 Agent」；AI 生成题默认 C 级草稿，走待确认队列 | 无命题 Agent ✅；AI 生成题入口：`questions/api.py:487`（contribution submit）+ 待确认队列 `platform/confirmations.py` + `questions/api.py:303`（review-queue）；**C 级草稿标记**是否有独立字段，待确认 | 🟡 | 队列与提交入口在；「AI 草稿 = C 级、必须人工确认才可进公共库」这条**策略**是否被强约束，待确认 | `questions/quality.py` 增 `generated_by_llm` → 强制 `pending` 状态 | S（0.5，先确认） |

### 2.8 第 14.3 节｜写操作护栏：进程边界 + 三条云时代护栏 + 预算五件套 + kill switch

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 59 · 14.3 3129–3132 | Agent 只提交 `{tool_name, intent, args}`，**永远拿不到写句柄**；权限校验在执行器侧 | 契约层完整：`kernel/contracts/config.py:81-91`（`ToolCallRequest` 不可变 dataclass）、`:105-115`（`ToolExecutor.invoke`）；执行器 `tool_executor.py:406-543`（8 步固定顺序） | 🟡 | 契约对，**但没有 Agent 也没有被管理的工具**（第 51/52 行）→ 这条护栏目前是「正确的空壳」；另外 `intent` 是自由文本（虽不参与授权决策，仅审计用，符合要求） | 随 51/52 一起生效 | —（并入 51/52） |
| 60 · 14.3 3125–3127 | `ToolExecutor` + `tool_policy` 表（权限校验在执行器侧，不在 Agent 内部） | `tool_policies` 表：`platform/models.py:309-350`（含 `allowed_roles`/`requires_approval`/`budget_max_calls`/`budget_max_tokens`/`sandbox_required`/`external_api`/`max_cost_per_call`/`idempotency_key_template`）；加载与匹配：`tool_executor.py:129-163`；HTTP 面：`platform/api.py:395-440` | ✅ | 无。表、加载、匹配、审计都齐 | — | — |
| 61 · 14.3 3136–3139 | 护栏①：导入 PDF / AI 草稿 / 错题照片 / OCR 文本**全部是不可信输入**；工具参数只从结构化字段取，不从自由文本解析意图 | 无工具参数解析路径（因无工具），故无「从自由文本解析意图」的实现；PII/egress 侧对待外部文本是谨慎的（`ingestion/pii.py`、`platform/pii.py`） | 🟡 | 规则未被**任何代码或 CI 规则**表达（无 `untrusted` 标注、无参数 schema 校验约定）；等第 52 行落地工具时必须先定这条，否则工具入参会变成自由文本 | `platform/contracts.py` 增 `ToolArgSchema`（每工具声明参数白名单+类型），`tool_executor` 拒绝多余/未知字段 | M（1.5） |
| 62 · 14.3 3140–3142 | 护栏②：外发最小必要——先过 12.4 白名单与 PII 脱敏；`pii_scrubbed=False` 拒绝执行；**禁止**整批外发 `attempt_events` 明细 | `platform/egress.py`（`ConfigEgressPolicy`，deny-by-default）、`platform/pii.py`（正则脱敏 + `pii_mappings` 只存 hash）、`ingestion/pipeline.py:611-666`（submit 前断言）、`tutor/llm_client.py`（chat/embed 前断言）、`llm_call_logs.pii_scrubbed` 落列（`tutor/models.py:68`）；回归 40 例 `tests/modules/test_security_egress.py` | ✅ | 无。「未注册策略 → 降级放行」的行为有显式告警（`pipeline.py:89-106`），不算缺口 | — | — |
| 63 · 14.3 3142–3146 | 护栏③：**成本上限即权限**——`external_api=TRUE` 必须声明 `max_cost_per_call`，调用前过预算门禁；未声明 → 拒绝执行 | 双层强制：契约 `__post_init__` 直接抛错（`kernel/contracts/config.py:70-77`）+ 执行器运行期拒绝（`tool_executor.py:476-486`，`error_code=max_cost_missing`） | ✅ | 无。这是全仓最「按项目书原文落地」的一条 | — | — |
| 64 · 14.3 3150 | 预算①：最大步数（单工作流节点数）→ 超限终止并留痕 | 无（没有工作流，无处计数） | ❌ | 依赖第 51 行 | `WorkflowRunner` 内 `max_nodes` + `agent_tasks` 留痕 | S（0.5，随 51） |
| 65 · 14.3 3151 | 预算②：工具调用数 `budget_max_calls` → 拒绝后续调用 | `tool_executor.py:494-518`（按「今日已调用次数」判定，超限 `budget_exceeded` + 审计） | ✅ | 无 | — | — |
| 66 · 14.3 3152 | 预算③：Token 预算 `budget_max_tokens` → 降档或终止 | 字段全链路在：`tool_policies.budget_max_tokens`（`platform/models.py:332`）、`ToolPolicy.budget_max_tokens`（`kernel/contracts/config.py:64`）、加载（`tool_executor.py:144-145`） | 🟡 | **只存不用**：`invoke()` 里没有任何 `budget_max_tokens` 判定（grep 只有声明与赋值）；LLM 侧有 `max_tokens` 但那是单次请求上限，不是工作流累计预算 | `tool_executor` 增 token 累计（`agent_tasks` 已有 `cost_credits`，需加 tokens 列） | M（1.5） |
| 67 · 14.3 3153 | 预算④：墙钟时间（单工作流超时）→ 终止转人工 | 无。只有适配器级超时（`parse_providers.*.timeout_s=30`、`llm.latency_budget_ms=8000`），不是工作流墙钟 | ❌ | 依赖第 51 行 | `WorkflowRunner` 内 deadline + 转 `pending_confirmations` | S（0.5，随 51） |
| 68 · 14.3 3154–3158 | 预算⑤（**新增**）：同一 `(tool_name, deterministic_target_id)` 在 N 轮内重复出现次数 → **熔断该 Agent** | 无。`deterministic_target_id` 只进了幂等键与审计（`tool_executor.py:777, 798`），无窗口计数、无熔断动作 | ❌ | **项目书专门论证过「省钱的是调用次数不是 Token」，这条正是防「用很少 Token 反复打爆按次计费云解析」的唯一闸门**——缺失时 13.2 一上线就有成本失控风险 | `tool_executor` 增 `(tool_name, deterministic_target_id)` 滑窗计数（Redis ZSET 或 `agent_tasks` 聚合）+ 超阈值写 `killswitch.agent.<name>` | M（1.5） |
| 69 · 14.3 3160–3163 | kill switch 四级（工具/Agent/空间/全局只读），存 `config_registry` 热生效；「事故第一动作是翻开关」 | `kernel/contracts/config.py:37-52`（四级键名）、`tool_executor.py:165-264`（每次 invoke 直读、内存镜像 + Redis 镜像 + DB 回落，读序只增不减）、`platform/api.py:358-393`（GET/POST `/killswitch`）、`defaults.json:289-291`、审计 `killswitch.changed` | ✅ | 无。**四级齐全、每次调用都直读、不缓存**——与「热生效」要求严格一致 | — | — |

### 2.9 第 14.4–14.5 节｜V2 状态化工作流 / 网关与配置热更

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 70 · 14.4 3167–3173 | V2 迁 LangGraph：PG checkpointer、节点级恢复、approval_node、敏感操作权限日志、rollback_node 记录回滚原因与影响范围 | 无（`langgraph` 0 命中）。但**前置数据结构已就位**：`agent_tasks.state_snapshot_before`/`rollback_reason`/`workflow_id`/`node_id`（`platform/models.py:146-205`） | ❌(V2) | V2 计划内；V1 已把「节点/快照/回滚原因」三列备好，迁移时不用回填——这点符合 15 章「V1 多做一点」的原则 | V2 | —（V2） |
| 71 · 14.5 3175–3179 | V1 把 `LLMClient` + `ConfigRegistry` 合并在统一 AI Gateway 客户端；V2 按需拆细 | `tutor/llm_client.py`（网关客户端 + 预算 + 熔断 + 记账）、`kernel/config/registry.py`（1s TTL 版本检查 + listener）、`platform/config_service.py:121-227`（publish/rollback + 版本落库 + 审计）、`platform/api.py:158-235`（`GET /config/versions`、`POST /config/rollback/{v}`、`GET/PUT /config/{section}`） | ✅ | 无。热更闭环（版本号→监听器→快照→回滚）完整 | — | — |
| 72 · 14.5 3181–3186 | 调用分层：简单查询/常规排期**优先走数据库与确定性规则不调 LLM**；普通答疑单轮；复杂诊断多步；记忆抽取**异步批处理** | 排期不动 LLM ✅（`planning/` 纯确定性：`scheduler.py`/`capacity.py`/`selector.py`）；答疑单轮 ✅；「复杂诊断多步」无（无编排器）；「记忆抽取异步批」无（无记忆模块） | 🟡 | 两头的「不调 LLM」做得对；「多步」与「异步批」两档没有实现载体 | 随 51（多步）与 41（记忆批） | —（并入 51/41） |

### 2.10 第 15 章｜阶段 0（地基，第 1–2 月）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 73 · 15 3197–3199 | 核心表：`users`/`spaces`/`space_memberships`/`questions`（简化 UQFP）/`attempt_events`/`user_knowledge_states`（含 4.3.3 DDL 与复合外键） | `alembic/versions/6551151e80a5_initial_schema.py`（全量建表）、`identity/models.py:52-230`、`questions/models.py:89-356`、`attempts/models.py:77-263`、`migrations/sql/002_foreign_keys.sql`（复合 FK） | ✅ | 无 | — | — |
| 74 · 15 3200–3201 | `spaces.settings` **JSON Schema** + `ConfigRegistry`（版本检查 1s TTL、热更与回滚） | ConfigRegistry：`kernel/config/registry.py:23`（`DEFAULT_TTL_SECONDS=1.0`）、`:136-207`（TTL 内的版本检查 + listener）；热更/回滚：`platform/config_service.py` + `platform/api.py:158-235`；**JSON Schema：无**（`jsonschema` 0 命中，`spaces.settings` 是自由 JSONB `identity/models.py:108`） | 🟡 | 后半个（Registry）超额达标；前半个（Settings JSON Schema）完全没做 → 配置段可被写成任意结构并立即热生效，parse/预算门禁都可能被一条畸形配置打挂 | `platform/config_service.py:_apply` 增 per-section 校验器；或 `kernel/config/schema.py` 内联 DSL | M（1.5） |
| 75 · 15 3202 | FastAPI + PostgreSQL + Redis + JWT 认证中间件（`space_id` 注入） | `kernel/http/middleware.py`、`kernel/auth.py`、`identity/security.py`（JWT + refresh 轮换）、`adapters/redis_store.py`（`build_kv` 惰性 + `InMemoryKV` 降级）、`kernel/db/database.py` | ✅ | 无。Redis 缺省降级为进程内 KV，`GET /killswitch` 回传真实 `kv_backend`（`platform/api.py:139`） | — | — |
| 76 · 15 3203–3205 | `validate_space_id`/`validate_question_scope` 触发器、复合外键、公共题写保护触发器 + **Alembic 迁移脚本 CI 正则门禁**（8.2、8.3） | 触发器：`migrations/sql/003`/`004`/`005`，由 `alembic/versions/002_postgres_hardening.py:74-99` 以 `op.execute` 重放；CI：`.github/workflows/ci.yml` 的 `migration-smoke`（upgrade→downgrade→`alembic check` 无漂移）；**「迁移脚本无 `space_id` 过滤 build 失败」的正则门禁：无**（`scripts/check_boundaries.py:434-441` 六条规则里没有迁移相关规则） | 🟡 | 触发器与外键达标；缺 15 章验收明文要求的那道 CI 正则门禁 → 未来新增表若忘带 `space_id`，CI 不会失败（只能靠人审） | `scripts/check_boundaries.py` 增 `MigrationSpaceIdRule`（扫 `migrations/**`、`alembic/versions/**` 建表语句必须含 `space_id` 或显式 `# no_space_scope: <理由>` 注释） | S（0.5） |
| 77 · 15 3206–3208 | `LLMClient` 薄客户端 + `space_llm_config` + `fallback_alias` + 熔断（滑窗失败率）+ 启动校验 + `llm_call_logs`（**主键含分区键**）+ `space_cost_monthly`——成本字段第一版就埋 | `tutor/llm_client.py:1-20`（五关）、`tutor/models.py:74-84`（`space_llm_config` + `fallback_alias`）、`tutor/circuit.py`（滑窗）、`:243-281`（启动 probe）、`tutor/models.py:40-72`（`llm_call_logs`，含 `provider`/`cost_credits`/`pii_scrubbed`/`circuit_state`）、`:89-95`（`space_cost_monthly` 主键 `(space_id, month, cost_class)`） | 🟡 | **仅一处不符**：`llm_call_logs` 主键是单列 `id UUID`（`tutor/models.py:49`），不是「含分区键」的复合主键 → 按月分区/归档路径没有预留（真到量大时改 PK 要重建表） | `alembic` 新 revision 把 PK 改 `(id, created_at)` 或加 `month` 生成列进 PK | M（1.5） |
| 78 · 15 3209–3210 | 外发防线（PII 脱敏、`external_egress` 白名单，按 12.4 原文）——**第一次外部调用前必须就位** | `platform/egress.py`、`platform/pii.py`、`defaults.json:109-161`（四通道白名单 + `deny_by_default` + `audit_every_call`）、`ingestion/pipeline.py:611-666`、`tutor/llm_client.py`（chat/embed 前） | ✅ | 无 | — | — |
| 79 · 15 3211–3212 | 网关能力核对：确认网关是否回传 `provider` 与**账单关联 ID**；缺失则列为阻塞项，熔断暂按别名聚合 | `provider`：网关响应回传并落 `llm_call_logs.provider`（`llm_client.py:415, 931`）、无 provider 时按别名聚合熔断（`:864-871`）——**与项目书「缺失则按别名聚合」的退路一致**；**账单关联 ID：无**（全仓 `billing_id` 0 命中） | 🟡 | provider 这一半做了；账单 ID 既没核对也没记为阻塞项 → 阶段 2 的月度对账（第 11 行）会缺对账键 | `docs/integrations/ai_config.md` 记「待网关确认」+ `llm_call_logs` 加 `billing_ref` 可空列 | S（0.5） |
| 80 · 15 3213 | 最简前端：登录、空间切换、题目列表、作答界面、结果记录 | `frontend/src/modules/auth/`（登录/注册/登出）、`dashboard/`（空间状态）、`questions/`（列表+详情）、`practice/`（作答 + `evidence.ts`/`judge.ts`）、`settings/`；kernel 层 `SpaceRequired`/`Nav`/`Toast`/`ErrorBoundary` | ✅ | 无 | — | — |

### 2.11 第 15 章｜阶段 1（MVP 闭环，第 3–4 月）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 81 · 15 3223–3225 | `EvidenceEventStore`：强制校验、E1–E6 打标、六档经验权重、`client_attempt_id` 幂等、更正事件、advisory lock | `attempts/evidence.py`（校验 + 六档 + `weight_source` 折扣）、`attempts/service.py:674-680`（PG `pg_advisory_xact_lock(hashtext(user:kp))`，SQLite 用进程内锁）、`attempts/api.py:198-232`（record + correct）、幂等 `client_attempt_id`；回归 `tests/modules/test_attempts*.py`（约 67KB） | ✅ | 无 | — | — |
| 82 · 15 3226 | Beta 后验 + `mastery_mapping` 五级状态映射 | `attempts/estimator.py`（Beta 后验、区间、衰减、`map_mastery_level`、失败缓冲）、`defaults.json:99-108`（映射阈值） | ✅ | 无 | — | — |
| 83 · 15 3227–3229 | 先验降级链：V1 开 `imported`/`self_report`/`graph_topology`/`uniform`，`llm_draft` 暂不开 | 枚举在：`attempts/models.py:54-59`（四个 + `llm_draft`）；`estimator.prior_from_estimate`（`estimator.py:98-124`）可接受任意 `source`；**但没有任何 prior provider 接线**：`service.py:173,383-390` 只留了可注入钩子，`attempts/module.py` 里没有注册，`grep prior_provider` 除 service 自身外 0 命中 | 🟡 | 实际行为：所有状态都拿 `UNIFORM_PRIOR`（Beta(1,1)）→ 「降级链」退化成单点；`imported`（导入先验）与 `graph_topology`（图谱均值先验）两条没有任何计算实现 | `attempts/prior.py` 实现两级 provider（①`questions.source_ref.prior` 导入值；②`knowledge` 图谱邻居均值+置信度），在 `attempts/module.py` 注册 | L（4） |
| 84 · 15 3230 | 节点化诊断 + provisional 结论 + 停诊规则（4.4 第 1 层） | provisional：`attempts/service.py:445-447`（`n_ind < provisional_min_independent`）；`kernel/contracts/estimator.py:34`；API 回传 `attempts/api.py:149,187,306`。**节点化诊断与停诊规则：无**（`停诊`/`stop_rule`/`diagnos` 全仓 0 命中） | 🟡 | 有「结论未定」标记，没有「沿着知识点树逐节点诊断、够条件就停」的流程 → 4.4 第 1 层（前 10–20 题诊断）没有执行体，这也是 csKT（第 4 行）对口的场景 | `app/orchestration/capabilities/diagnose.py`（树遍历 + 停诊条件），依赖 51 | L（4） |
| 85 · 15 3231 | `SchedulerKernel`：固定间隔 + `prereq_gap()` + 容量账本（6.2） | `planning/scheduler.py`（`prereq_gap` :137、固定间隔 fail-closed :100-131）、`planning/capacity.py`（账本 + 优先级排序）、`planning/intervals.py`（更新表）、`tests/modules/test_planning.py`（40KB，含重复请求幂等） | ✅ | 无 | — | — |
| 86 · 15 3232–3233 | 题目录入（手动/粘贴/简单导入）+ 待确认队列两个轻量入口 + `idempotency_key` | `questions/api.py:226`（`/import`，`idempotency_key`/`import_key` 见 `questions/service.py:976-978`）、`:363`（手动创建）、`:487`（提交贡献）；待确认队列：`platform/confirmations.py` + `questions/api.py:303`（review-queue）；`pending_confirmations.dedupe_key` | ✅ | 无 | — | — |
| 87 · 15 3234 | 基础导师 L0–L2 + `ProgressDetector` + `solution_view` 策略 | `tutor/ladder.py:29-33`（L0–L4 全量，L2 起强制 E3）、`tutor/progress.py`（`ProgressDetector`）、`defaults.json:17-31`（`solution_view=after_attempt`、`max_hint_level=2`） | ✅ | 无。L3/L4 也已实现，超前于阶段 1 要求 | — | — |
| 88 · 15 3235 | 展示「变化与依据」（简单模式，4.6） | 「依据」：`attempts/api.py:405-420`（`/weights` 返回六档权重 + `weight_source` 说明，供前端展示）；「变化」：`user_knowledge_states` 是**单行覆盖**（`attempts/models.py:165-`），无历史行；无 state 变更历史接口；`growth_snapshots` 是空壳（`platform/growth.py:1-25` TODO 阶段 3） | 🟡 | 能说「现在凭什么」，说不清「比上次变了什么」——4.6 简单模式的核心是后者 | `attempts` 增 `state_history`（可在 `attempt_events` 里冗余 `mastery_after`）或 `GET /states/knowledge/{id}/history` | M（1.5） |

### 2.12 第 15 章｜阶段 2（V1 增强，第 5–6 月）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 89 · 15 3243–3245 | `DocumentPipeline` 云 API 三层路由：逻辑通道名 + `parse_providers` + 异步轮询状态机 + 幂等唯一索引 + 成本记账 + 预算门禁；**前置**：逐家核定价、确认至少两家可用 | 三层路由 `ingestion/routing.py`；配置 `parse_providers`（`defaults.json:163-288`）；状态机 `ingestion/state.py` + `worker.py`；幂等 `parse_tasks` 唯一键 + 活跃代唯一索引（`models.py:94-107`）；成本 `cost_credits` 落列（`:128`）+ `pipeline.py:784-789`；预算 `_preflight_budget` + `per_doc_max_credits` | 🟡 | 管道本身**做得相当完整**；缺的全在「前置」：定价未核（第 11 行）、零真实通道（第 12 行）、`httpx` 不在运行依赖 | 见第 11/12 行 | —（计入 11/12） |
| 90 · 15 3246–3247 | `ToolExecutor` + `tool_policy` + 四级 kill switch + **CI grep 门禁**——任何 Agent 写操作上线前必须就位 | `ToolExecutor`：`platform/tool_executor.py`（852 行，8 步状态机）；`tool_policy`：表 + 加载；kill switch：四级 ✅；CI 门禁：只有 `AgentRawSqlRule`（`scripts/check_boundaries.py:381-402`）扫 `app/agents/` —— **而 `app/agents/` 不存在**，规则等于空转（真空通过） | 🟡 | 三件套在，第四件（CI 门禁）形式上有、实质为空；且没有任何生产工具受管（第 52 行） | ①`AgentRawSqlRule` 改为扫「所有非 platform 模块的写 SQL/直写 ORM」；②补「业务写操作必须经 ToolExecutor」的规则（白名单 module service） | M（1.5） |
| 91 · 15 3248–3250 | cn-math-taxonomy 导入公共图谱：节点/边映射 + `source_ref` + `graph_version` + **先修边按学科抽检 10%** + 题目质量按 3.2 证据审核（数据源批次上限 B） | 映射/版本化/溯源：`knowledge/importers/taxonomy.py`（1250+ 行，含 `--dry-run`、别名映射、缺失溯源报错、版本幂等）、`knowledge/importers/cli.py`、`scripts/import_taxonomy.py`；质量审核：`questions/quality.py` + `questions/api.py:303` | 🟡 | **抽检 10% 没有工具**（无抽样脚本、无抽检记录表）；真实上游数据未接入（仓库只有 fixture 与示例 seed，`knowledge/seed.py:38-42` 自述 `internal-seed`） | `knowledge/importers/audit.py`（按 subject 分层抽样 10% + 输出 CSV 供人工核对 + 抽检结果落表） | M（1.5） |
| 92 · 15 3251 | 预算门禁全套 + **月度对账** + **CI 成本回归** | 预算门禁：`tutor/billing.py`（`space_cost_monthly` × `config.budget`，超限降档或拒绝，`llm_client.py:359-372`）、`ingestion/pipeline.py:838-848,1055-1109` | 🟡 | 门禁全套 ✅；月度对账 ❌（`reconcil` 0 命中）；CI 成本回归 ❌（无成本断言用例） | 对账：`GET /cost/reconcile`（账单 CSV × `space_cost_monthly`）；CI：`tests/` 增「单价 × token 数 = 记账额」回归 | M（1.5） |
| 93 · 15 3252–3253 | 导师 L3 + 对照实验的**块分配**（`tutor.experiment.assignment`）+ 预注册文档入库 | L3/L4：`tutor/ladder.py:9-13`（L3 定向讲解 + 强制 E3）✅；实验：`defaults.json:27-30`（`intervention_experiment.enabled=false`、`split=within_user_random`）、表 `strategy_experiments`（`platform/models.py:254-272`）；**块分配：无**（`assignment` 0 命中）；预注册文档：`docs/` 下无 | 🟡 | 三件里只有 L3 做完；块分配（按用户/周分块，防串味）没有实现，`tutor.experiment.assignment` 这个配置键也不存在 | `tutor/experiment.py`（块分配 + 分流记录）+ `docs/experiments/pre-registration.md` | M（1.5） |
| 94 · 15 3254 | AQSE 硬约束 + 规则排序 | `planning/selector.py:104-310`（第一阶段硬过滤：难度区间、先修缺口、冷却、每知识点上限、成本参考）、`planning/ranking.py`（第二阶段权重可配 + 稳定 tie-break）、`defaults.json:32-41`；API `planning/api.py:464,525` | ✅ | 无。硬约束是「LLM 永不绕过」的确定性前置，实现与 5.1/5.2 一致 | — | — |

### 2.13 第 15 章｜阶段 3（验证与 PoC，第 7–8 月）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 95 · 15 3258 | 干预对照可行性试验（≥8 名活跃用户 × ≥4 周） | 无（流程/数据项，非代码；`strategy_experiments` 表已备） | ❌ | 需要真实用户与 4 周周期；代码侧只缺分流与统计导出（第 93 行） | 流程项，不占人日；先补 93 | 流程项 |
| 96 · 15 3259–3262 | 云解析通道 PoC：K12 扫描卷/手写公式/多栏论文各 ≥100 份，统计路由准确率、bbox 抽检命中率、分桶延迟 P50/P95/P99、单页成本并与 `pricing` 对账 | 无（零真实通道，`pricing` 空） | ❌ | 完全依赖第 11/12 行 + 27 行（页面分类） | 见 11/12/27；PoC 报表可复用 `evaluation/` 的 bootstrap/分箱工具 | L（4，脚本+报表） |
| 97 · 15 3263–3264 | FSRS PoC：验证 rating 映射校准曲线单调性；torch 只在离线脚本；**`fsrs_params` 落表** | 映射与单调性 ✅（`offline/fsrs/rating.py`、`calibration.py`）；torch 隔离 ✅（`isolation.py`）；**`fsrs_params` 表：无**（`pipeline.py:346` 明写「不建表、不写库（V2 才建表）」） | 🟡 | 表与导入脚本缺 → 「生产只消费拟合结果 JSON」这条链路断在最后一米 | `platform`/`tutor` 增 `fsrs_params(space_id, user_id, params JSONB, trained_on_count, trained_at)` + `offline/fsrs/cli.py --publish-db` | M（1.5） |
| 98 · 15 3265–3267 | PyEdmine 离线基线：规则贝叶斯 vs pyBKT(≥1.5) vs csKT **三档冷启动对比**，含后验覆盖率与校准单调性；**StanBKT 小样验证**后验区间覆盖率 | 对比**框架**齐全：`evaluation/runner.py`（三档 + ECE + 覆盖率 + 单调性 + bootstrap）、`evaluation/cli.py`；**三方模型均不可用**：pyBKT/csKT 无训练实现（`adapters.py:246-255`），StanBKT 不存在（第 6 行） | ❌ | 「三档对比」目前只能出 `rule_beta` vs `majority` 两条曲线；项目书要的是三方对比 + StanBKT 覆盖率 → 这条是阶段 3 的**主交付**，目前无法交付 | 第 1/4/6 行落地后，用 `evaluation/cli.py --models rule_beta,pybkt,csKT` 出报告 | L（4） |
| 99 · 15 3268–3269 | 目标与规划系统（含容量账本负荷保护）、成长周/月看板、空间管理与邀请机制 | 目标/规划：`planning/api.py:137-355`（goals/plans/tasks/capacity）；容量负荷保护：`planning/capacity.py`；空间与邀请：`identity/api.py:203-235`（`POST /spaces/{id}/invite`、`POST /invitations/accept`，表 `models.py:171`）；**成长周/月看板：空壳**（`platform/growth.py:22-23` `REBUILD_TODO = "TODO(阶段 3)：成长快照需要 attempts 模块的事件聚合…"`，`POST /growth/snapshots/rebuild` 只回 todo payload，见 `:71`） | 🟡 | 四件里三件完成；成长看板聚合没做（因 `platform` 不得直读 `attempt_events`，需走 `attempts` 的查询契约） | `attempts` 暴露聚合查询契约 → `platform/growth.py` 实现日/周/月聚合 + 前端 dashboard 接数 | L（4） |
| 100 · 15 3270 | 达标后通过接口替换，不达标保留规则方案 | 可插拔架构已就位：`EvaluationRunner` 抽象（`evaluation/contracts.py:304`）、`SchedulerKernel` 契约、`LLMClient` 契约；`scheduler_algorithm=scheduler_version=v1` 可切换 | ✅ | 无机制缺口；真正「替换」要等第 98 行有数 | — | — |

### 2.14 第 15 章｜阶段 4（V2 启动，数据充足后）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 101 · 15 3274–3275 | 成熟期模型切换（影子 ≥2 周、三档全胜、ECE 相对降 ≥15% bootstrap 下界、覆盖率达标、校准单调） | 判定口径已实现为常量与告警：`evaluation/contracts.py:106-111`（`ECE_ABS_LIMIT=0.05`、`ECE_RELATIVE_IMPROVEMENT=0.15`、`COVERAGE_TOLERANCE=0.08`、`MIN_COVERAGE_SAMPLE=30`）、`runner.py:341-380`（超限告警）；影子运行与切换动作无 | ❌(V2) | V2 计划内；**门槛常量已经埋好**，属于「V1 多做一点」的正面例子 | V2 | —（V2） |
| 102 · 15 3276–3277 | 大学项目与实践系统（E6 从「贴输出+规则校验」升级为**托管沙箱**客观判分） | 无（`sandbox` 仅 `ToolPolicy.sandbox_required` 一个未用的布尔） | ❌(V2) | V2；V1 的「贴输出+规则校验」见第 39 行（也未做完） | V2 | —（V2） |
| 103 · 15 3278 | 知识图谱关系类型从 `unknown` 自动推断（转移概率矩阵，8.4） | `relation_type` 仅 `prerequisite`/`unknown` 两值（`knowledge/models.py:39,54`），无推断 | ❌(V2) | V2；V1 侧字段与枚举已按「只写两值」收敛，符合预定 | V2 | —（V2） |
| 104 · 15 3279–3280 | LangGraph 迁移（如需）；`ToolExecutor` 策略矩阵**原样保留**，不随编排框架替换 | 无 LangGraph（第 70 行）；策略矩阵与编排框架解耦良好（`ToolExecutor` 只依赖 `ToolCallRequest`） | ❌(V2) | V2；解耦设计达标，迁移成本可控 | V2 | —（V2） |
| 105 · 15 3281 | 可选「跨 space 自助先验」（8.8）；Android 打包（Capacitor） | 无跨 space 先验（且 `attempts` 有 space 作用域约束，方向正确）；前端有 `manifest.webmanifest` + `sw.js`（PWA 基础），无 Capacitor | ❌(V2) | V2；PWA 基础已具备，打包是增量 | V2 | —（V2） |

### 2.15 第 15 章｜「V1 必须预留的接口与字段」10 项逐项核对

> 这是本节最该被单独盯住的部分：项目书原话「都不需要真实数据，成本极低」，
> 但**漏一项，V2 就要回头补数据**。逐项结论：**8 项达标、1 项半、1 项缺失**。

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 106 · 3292 `hint_detail`/`weight_source` | 建字段**并写入** | `attempts/models.py:132-137`（`weight_source` 带 CHECK 约束、`hint_detail JSONB`）、`attempts/schemas.py:50-78`、写入路径 `attempts/service.py:746-757`、`WEIGHT_SOURCES` 三值（`models.py:52`） | ✅ | 无 | — | — |
| 107 · 3293 `parser_confidence`/`external_task_id` | 建字段**并写入** | `attempts/models.py:137-139`（`Numeric(4,3)` + `String(128)`）、校验 `attempts/evidence.py:120-125`（[0,1] 域）、`ingestion/models.py:124,129`、接口层 `attempts/schemas.py:51-52,103-104` | ✅ | 无 | — | — |
| 108 · 3294 `capability_dimensions` + 题目—能力关联 | 建表，**允许手动关联** | `knowledge/models.py:210-286`（`capability_dimensions` 五层 + `question_capability_links`）、API `knowledge/api.py:302-370`（列表/创建/关联/删除/按题查）、状态表 `attempts/models.py:240-263`（`user_capability_states` 只建表不写，注释即约定） | ✅ | 无。手动关联入口齐（POST/PUT/DELETE） | — | — |
| 109 · 3295 `knowledge_edges.relation_type` enum | 建，V1 只写 `prerequisite`/`unknown` | `knowledge/models.py:39,54`（`RELATION_TYPES` + CHECK 约束）、`alembic/versions/6551151e80a5_initial_schema.py:634`、写入校验 `knowledge/service.py:587-592,1359-1371` | ✅ | 无 | — | — |
| 110 · 3296 `knowledge_nodes.source_ref`/`graph_version` | 建**并写入** | `knowledge/models.py:98-100`（+ 自然键含 `graph_version`、索引 `ix_knowledge_nodes_stage_version`）、边侧同（`:169-170`）、导入强制：`taxonomy.py:1076-1090`（缺失即 `source_ref_missing`/`graph_version_missing`）、查询按版本 `knowledge/service.py:905-1117` | ✅ | 无。版本化幂等 + 旧版本保留做得很完整 | — | — |
| 111 · 3297 `user_memory_facts.source_event_ids UUID[] NOT NULL` | **建表即强制**（无证据不许写入） | **表不存在**（`user_memory_facts` 全仓 0 命中；`platform/models.py` 里没有该表；迁移里也没有） | ❌ | **十项里唯一完全缺失的一项**。后果正如项目书所说：「无证据挂载的记忆断言 = LLM 编的用户画像」。连带第 33/41/44 行（记忆模块、三层刷新、证据强制）全部悬空 | `platform/models.py` 增 `user_memory_facts(space_id,user_id,claim,embedding,source_event_ids UUID[],confidence,reviewed_by,created_at)` + `CHECK cardinality>0` + alembic 一次性上；写入 API 只接受事件 ID 列表 | M（1.5） |
| 112 · 3298 `agent_tasks` 可去标识 prompt/response 对 | 建表即存 | `platform/models.py:146-205`（`prompt_redacted`/`input_redacted`/`output_redacted`/`state_snapshot_before`/`config_version_snapshot`/`approval_ticket_id`/`cost_credits`/`rollback_reason`）、写入 `tool_executor.py:584-602, 645-661` | ✅ | 无。列名即「只存脱敏」的强制约定 | — | — |
| 113 · 3299 `space_cost_monthly`/`parse_tasks.cost_credits` | 建表**并写入** | `tutor/models.py:89-95`（`space_cost_monthly` 主键 `(space_id,month,cost_class)`）、写入 `tutor/billing.py`；`ingestion/models.py:128`（`cost_credits`）+ `pipeline.py:784-789` 累加；`tool_policies.max_cost_per_call` 落到 `agent_tasks.cost_credits`（`tool_executor.py:660`） | ✅ | 无 | — | — |
| 114 · 3300 `ToolExecutor` 统一签名 | V1 **所有工具函数遵循** | 契约在（`kernel/contracts/config.py:81-115`）、实现在（`tool_executor.py:852` 行）、但**生产工具 0 个**：`register_tool` 仅测试调用；业务写操作直连 module service | 🟡 | 「签名存在但无人遵循」——十项里技术债性质最重的一项：等 V2 迁编排框架时，每个工具都要改接口 | 随第 52 行：每模块 `tools.py` 包装写操作 → 注册 → 补 `tool_policies` 种子 | L（4，与 52 合并计） |
| 115 · 3301 Tools / Capabilities 两层分离 | V1 就分开 | 只有 Tools 注册面（`platform/contracts.py:177-196`），无 Capabilities 层、无编排层 | ❌ | 两层都混在业务 service 的调用链里 → 「V2 拆不动」的风险已经形成 | 随第 43/51 行 | L（4，与 43 合并计） |

> 计数说明：上表 10 项对应 106–115 共 10 行（编号连续，含 114/115 两项「接口约定型」预留）。

---

## 3. 「V1 阶段 0/1/2 尚未交付项」清单（每项给验收方式）

> 只列 🟡/❌，按「必须先做」排序。验收方式都可离线执行（除标注「需外部」者）。

### 阶段 0（地基）

| # | 未交付项 | 验收方式（可执行） |
|---|---|---|
| 0-1 | `spaces.settings` **JSON Schema 校验**缺失（第 74 行） | ①`PUT /api/v1/platform/config/parse_routing` 传 `{"k12": "not-an-object"}` 必须 422 且配置不变；②传合法结构必须 200 且 `GET` 回读一致；③单测覆盖 defaults.json 每个 section 的合法/非法样本 |
| 0-2 | 迁移脚本 **CI 正则门禁**缺失（第 76 行） | `python -m scripts.check_boundaries` 在临时目录放一个建表不含 `space_id` 的迁移文件 → 必须 exit≠0 并打印文件名+行号；当前仓库必须 0 violation |
| 0-3 | `llm_call_logs` **主键不含分区键**（第 77 行） | `alembic upgrade head` 后 `\d llm_call_logs` 主键为 `(id, created_at)`（或含 `month` 生成列）；`alembic check` 无漂移；CI migration-smoke 通过 |
| 0-4 | 网关 **账单关联 ID** 未核对/未落列（第 79 行） | `docs/integrations/ai_config.md` 新增「网关能力核对」小节，写明 provider ✅ / billing_ref ⏳ 及阻塞结论；`llm_call_logs` 有可空 `billing_ref` 列；一次真实调用后能在 `/tutor/llm/calls` 看到该值（需外部网关，缺失时按「阻塞项」记录） |

### 阶段 1（MVP 闭环）

| # | 未交付项 | 验收方式 |
|---|---|---|
| 1-1 | **先验降级链**（`imported`/`self_report`/`graph_topology`）只有钩子没实现（第 83 行） | ①构造 `questions.source_ref.prior = {mean:0.7, n0:5}` 的题 → 新用户首答后 `user_knowledge_states.prior_source == "imported"` 且 `prior_alpha/beta` 与公式一致；②无导入先验时取图谱邻居均值 → `prior_source == "graph_topology"`；③图谱也为空 → `uniform`；④四档优先级顺序有单测（`tests/modules/test_attempts.py` 增 4 例） |
| 1-2 | **节点化诊断 + 停诊规则**不存在（第 84 行） | 给定一棵 3 层知识点树 + 6 条证据：①诊断按 `prerequisite` 先根后叶；②达到停诊条件（如 `n_ind ≥ 5` 且区间足够窄）必须停并标记结论 `provisional=false`；③未达条件必须继续并留 `provisional=true`；④停诊判定的纯函数单测（不依赖 DB） |
| 1-3 | **展示「变化与依据」**缺「变化」（第 88 行） | 同一知识点连续两次作答后：①`GET /states/knowledge/{id}/history` 返回 ≥2 条带时间戳的快照（概率、等级、`weight_source`）；②前端 dashboard/practice 能渲染「上次 → 本次」差值；③单测断言历史行不被覆盖 |

### 阶段 2（V1 增强）

| # | 未交付项 | 验收方式 |
|---|---|---|
| 2-1 | **定价表为空 + 月度对账缺失**（第 11 行） | ①`config_registry.pricing` 含五个逻辑通道单价（键名与 `parse_providers` 对齐）；②`GET /api/v1/platform/cost/reconcile?month=YYYY-MM` 返回「记账额 vs 账单额 vs 差值」三列；③导入一份样例账单 CSV，差值 >1% 时接口返回 `mismatch=true`；④单测覆盖空账单/零用量/超预算三种边界 |
| 2-2 | **两家真实供应商未开**（零真实通道，第 12 行） | ①`pyproject.toml` 含 `httpx`，`uv sync --frozen` 后 `python -c "import httpx"` 成功；②两家通道各 `enabled=true` 且 `base_url` 非空，用测试桩（`httpx.MockTransport`）跑通 submit→poll→succeeded 全链路；③`parse_tasks.cost_credits` 有非零值；④一只 `live=true` 的通道在真实账号下成功解析 1 页（需外部账号） |
| 2-3 | **页面分类缺失**（`page_type` 恒为 None，第 27 行） | ①上传纯文字 PDF 与扫描件，`route_decision.page_type` 分别为 `text_layer`/`scan`；②`router_decision.confidence` 非空；③16.1「路由准确率」可算：提供 ≥50 页人工标注 fixture，脚本输出准确率 ≥90%；④分类器不 import `fitz`（CI 边界门禁必须仍为 0 violation） |
| 2-4 | **CI grep 门禁形同空转**（`app/agents/` 不存在，第 90 行） | ①在 `app/modules/<m>/` 放一条直接 `INSERT attempt_events` 的字符串 → 门禁 exit≠0；②放一条「写 questions 表但未经 ToolExecutor」的样例（白名单模块除外）→ 门禁 exit≠0；③现有仓库 0 violation（`tests/kernel/test_boundaries.py` 保持绿） |
| 2-5 | **先修边抽检 10%** 无工具（第 91 行） | `python -m app.modules.knowledge.importers.audit --subject math --ratio 0.1` 输出 CSV（边 ID、from→to、权重、抽样理由）且条数 = 总数 ×10% ±1；把抽检结果回写一张 `graph_edge_audits` 表；单测断言分层抽样确定性（同 seed 同结果） |
| 2-6 | **月度对账 + CI 成本回归**（第 92 行） | ①CI 增「单价 × tokens = `llm_call_logs.cost_credits`」断言用例（构造 1000 in/500 out 的假响应）；②`space_cost_monthly` 与 `SUM(llm_call_logs.cost_credits)` 每月一致（单测）；③超预算路径：`budget.monthly_credits.parse=1` 时第二次解析被 `budget_exceeded` 拒绝 |
| 2-7 | **实验块分配 + 预注册文档**（第 93 行） | ①`tutor.experiment.assignment` 配置键存在并被读取；②同一用户在同一周内被稳定分到同一臂（块分配幂等，单测）；③`strategy_experiments` 落分流行；④`docs/experiments/pre-registration.md` 入库且含假设/主指标/停止规则 |
| 2-8 | **E6 规则校验器缺失**（V1 替代方案只做了权重，第 39 行） | ①`POST /attempts/{id}/e6-evidence` 接收 `{code, stdout, test_cases}`；②编译失败/用例不通过 → 证据不写、返回结构化原因；③通过 → `weight_source` 从 `E6_SUBJECTIVE_WEIGHT(0.60)` 升到 0.85 且可追溯；④禁止执行任意 shell（白名单/超时/无网络，单测覆盖恶意输入） |

---

## 4. Top 10 缺口（按「越晚补代价越高」排序）

| # | 缺口 | 为什么排这个位置 | 关联条目 | 估人日 |
|---|---|---|---|---|
| 1 | **`WorkflowRunner` 不存在**（14.1/7.8） | 预算「最大步数」「墙钟」两项**物理上无处挂**；审批通过后的恢复执行没有承接方（`platform/README.md:68` 自己写着要靠它重放）；LangGraph 迁移的对照基线也没有。越晚做，`agent_tasks` 里的历史数据越难回溯成节点序列 | 51, 54, 64, 67, 72, 104 | XL 10 |
| 2 | **生产工具零注册，写操作全部绕过 `ToolExecutor`**（14.1/预留第 9 项） | 护栏修得再好，没有一辆车从闸机过。这是「架构正确但未生效」的典型：`register_tool` 只在测试里被调用 | 52, 57, 59, 114 | L 4 |
| 3 | **`user_memory_facts` 表缺失**（15 章预留第 6 项，13.6） | 十项预留里**唯一完全没做**的一项，且项目书点明后果是「LLM 编的用户画像」。连带三层记忆、证据强制、记忆检索三块全部悬空；等 V2 补，历史轨迹无法追认 | 41, 44, 111 | M 1.5 |
| 4 | **`ToolExecutor` 预算第 5 项（重复计划哈希熔断）缺失**（14.3） | 项目书专门论证过「省钱的是调用次数不是 Token」。缺它时，13.2 云解析一上线就可能被「低 Token 高频调便宜接口」打爆——这是**唯一带真实资损风险**的缺口 | 68 | M 1.5 |
| 5 | **云解析零真实通道 + `pricing` 空 + `httpx` 不在运行依赖**（13.2） | 管道写得很完整（三层路由/幂等/成本/预算都有），但「至少两家」「定价入配置」两个前置没做，等于**成品没插电**；`httpx` 这条更是打开就 ImportError | 11, 12, 13, 89 | M 1.5 + 商务 |
| 6 | **先验降级链退化为单点 `uniform`**（阶段 1 第 3 项） | 钩子在、provider 不在。冷启动体验（4.4 第 0 层）完全依赖它，且这是**数据资产型**缺口：不留导入先验的历史，V2 无法补 | 83 | L 4 |
| 7 | **PyEdmine/pyBKT/csKT 只有接口，无法产出阶段 3 的三方对比**（13.1 + 阶段 3 第 4 项） | 阶段 3 的**主交付**就是三档冷启动对比；现在只能出 `rule_beta vs majority`。这是「V2 上不上深度 KT」的唯一判据 | 1, 2, 4, 98 | L 4（+ L 4 训练） |
| 8 | **Diagnostic（节点化诊断 + 停诊规则）缺失**（阶段 1 第 4 项） | 4.4 第 1 层「前 10–20 题分层诊断」没有执行体；csKT 对口的正是这个场景，诊断不做，深度 KT 的收益也无从验证 | 84 | L 4 |
| 9 | **`spaces.settings` 无 JSON Schema 校验**（阶段 0 第 2 项） | 地基项，越早越便宜：现在任意畸形配置都能热生效，parse 路由/预算/映射阈值全部裸奔；等接了两家真实通道再上校验，要回头清理存量配置 | 25, 74 | M 1.5 |
| 10 | **`Auditor`（确定性校验器）缺失**（14.2 + 13.6 第 8 阶段自审） | 一处缺口顶两条需求：LLM 产出没有确定性对账节点，13.6 的 8 阶段审查流也挂不上。它同时是「防 LLM 编数据」的唯一闸 | 49, 56 | L 4 |

**Top 10 合计 ≈ 43 人日**（占 V1 缺口总量 94 人日的约 46%），其余 44 项多为 S/M 的补齐型工作。
（Top 10 的「估人日」只算该条目的**主行**；括号里列出的关联行若另有独立尺寸，已在其自身行计入，不在此重复。）

---

## 5. 待确认（代码里没有直接证据，不做判断）

| # | 事项 | 需要谁确认 | 影响 |
|---|---|---|---|
| 1 | `SchedulerKernel.apply_structural_boost` 在 V1 是否等价于现有 `prereq_gap()` 过滤 | 产品/算法 owner | 若不接受，`planning/intervals.py` 需补 boost 语义（S） |
| 2 | 自研纯 Python FSRS-4.5 核与 `fsrs-rs` 的数值一致性是否已被接受（13.3 表格写的是 `fsrs-rs` 绑定） | 技术 owner | 决定是否需要做对拍或换绑定（S–M） |
| 3 | `llm_call_logs` 是否需要在 V1 就按月分区（现为单列 UUID 主键） | 运维/容量 owner | 影响阶段 0 第 5 项「主键含分区键」的判定（M） |
| 4 | 13.5「AI 生成题默认 C 级草稿」在 `questions` 侧是否有独立字段/状态强制 | 题库 owner | 决定第 58 行是 S 还是 S（确认后可能变 M） |
| 5 | 13.6 Pxplore「reward 设计」是否属于 V1 交付物 | 产品 | 若不属于，第 47 行可从 🟡 降级为「不做」 |
| 6 | 13.5 Wrong Notebook 的 `wrong_question_reasons` 分类法覆盖度是否足够（`questions/quality.py` 只有两个来源枚举） | 题库 owner | 影响错因统计口径 |
| 7 | 阶段 3 第 1 项「干预对照试验」由谁执行（纯流程项，代码侧只缺分流与导出） | 项目 owner | 影响阶段 3 排期，不影响人日 |
| 8 | `httpx` 是否计划提为运行依赖（现仅在 dev 组） | 技术 owner | 云解析任何一个真实通道打开的前置（S） |

---

## 6. 结论与建议顺序

1. **先补「架构性」两件套（Top#1 + Top#2，14 人日）**：`WorkflowRunner` + 工具注册。
   它们不是新功能，而是**让已有护栏生效**——不做，14.3 的预算五件套永远缺两项、
   14.2 的 Auditor 无处挂、V2 迁 LangGraph 无对照基线。
2. **再补「纯预留」四件（Top#3 + Top#9 + 第 88 行 + 第 97 行，约 7.5 人日）**：
   `user_memory_facts`、settings Schema、状态变化历史、`fsrs_params` 表。
   项目书原话「成本极低」，但漏了就不可回填。
3. **然后才是外部接入（Top#5）**：定价 + `httpx` + 两家通道。这簇的瓶颈在账号与商务，
   不在代码，**应与其他工作并行推进**，不要串行等待。
4. **算法库这一簇（Top#7 + Top#8）建议整体等到真实数据达标后再动**：与项目书
   「必须有真实数据后才能上线的算法」一致；现在投入训练实现，产出的报告没有统计意义。
   唯一例外是第 2 行的 **pyBKT 版本 CI 断言（S，0.5 人日）**——纯防御性，随时可做。

> **一句话**：13 章（开源复用）的执行是**克制且正确**的——该不引的都没引，边界守住了；
> 14 章的**护城河修好了但城里没人**（编排器与工具双缺）；15 章的**地基与 MVP 闭环扎实**，
> 缺的集中在「预留字段」「外部接入」「离线训练」三处，而这恰好是项目书反复强调
> 「V1 多做一点、V2 少疼很多」的地方。

---

*本文件由差距分析生成，仅新增 `docs/gap/open-source-orchestration.md`，未改动任何代码。*