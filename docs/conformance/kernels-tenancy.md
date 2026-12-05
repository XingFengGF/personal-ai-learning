# 共享内核 / 多账号空间 / 技术架构 符合性核查（项目书第 7、8、12 章）

> 核查方式：**只读**。不改代码 / 测试 / 其他文档，不启服务，不联网；唯一写入产物是本文件。
> 核查基准：2026-12-05 工作树（`alembic heads` = `005_wave2_modules`，即 **Wave2 之后**；工作树无提交，`git log` 为空）。
> 条目清单：`docs/gap/shared-kernels.md`（88）+ `docs/gap/tenancy-architecture.md`（66）+ `docs/gap/kernels-tenancy.md`（160），**逐条重新核验，不沿用其结论**。
> 项目书：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`（3767 行）；第 7 章 1134–2043、第 8 章 2044–2614、第 12 章 2698–2891、附录 D 3661–3696。
>
> 证据分级（本文件只用前三级；第四级仅用于对比，不作为“已实现”依据）：
>
> 1. **运行时实证**：`scripts.check_boundaries`、`pytest tests/kernel`、`create_app().openapi()`、`alembic heads`、`Base.metadata` 表清单；
> 2. **源码**：`backend/app/**`、`backend/migrations/**`、`backend/alembic/**`、`deploy/**`、`docker-compose.yml`、`.github/workflows/ci.yml`（带文件:行号）；
> 3. **测试**：`backend/tests/**` 的用例与断言目标（`test_pg_negative.py` 等）；
> 4. 文档自述（`docs/GAP_ANALYSIS.md`、`docs/VERIFICATION.md`、`docs/DEPLOY_PI.md`）——只用于“与 Wave2 说法对比”。
>
> 状态：`✅ 已实现`（契约要点在代码里成立，且链路可走到）｜`🟡 部分`（骨架/等价替代在，但字段、状态、边界或链路有实质偏差）｜`❌ 缺失`（V1 应有，代码不存在或明确拒绝）｜`👻 幽灵`（只在文档/表结构出现，运行期零引用）。

---

## 0. 本次实证基线（可复跑）

| # | 命令（cwd=`backend/`，除注明外） | 输出 | 用途 |
|---|---|---|---|
| EV-1 | `.venv/Scripts/python.exe -m scripts.check_boundaries` | `OK: 0 boundary violations (234 files checked)` | 架构禁区门禁现状（Wave2 称 234 文件，一致） |
| EV-2 | `.venv/Scripts/python.exe -m pytest tests/kernel -q` | **88 passed in 28.44s** | 内核契约/配置/HTTP 基础单测全绿 |
| EV-3 | `.venv/Scripts/python.exe -m pytest --collect-only -q` | **1119 tests collected** | 测试资产存在性（与 `GAP_ANALYSIS.md:9` 的 1108 collected 已差 11 条） |
| EV-4 | `.venv/Scripts/python.exe -m alembic heads` | `005_wave2_modules (head)`（唯一 head） | 迁移链：`initial → 002 → 003 → 004 → 005` |
| EV-5 | `create_app().openapi()` | **162 paths / 192 operations / 15 modules**（evaluation, example, experiments, identity, knowledge, memory, platform, projects, questions, diagnosis, attempts, assessment, ingestion, planning, tutor） | 后端真实挂载面；与 Wave2 自述一致 |
| EV-6 | `Base.metadata` 业务表 | **60 张**（`alembic_version` 另计 → 61，与 `DEPLOY_PI.md:20` 一致） | 12.3 的 17 个数据域**已全部有表** |
| EV-7 | 未设 `PG_TEST_URL` 跑 `tests/modules/test_pg_negative.py` | **7 skipped in 0.04s**（`PG_TEST_URL` 未设置即整文件跳过） | 触发器负例只在 CI `pg-smoke` 生效，本机无 PG 证据 |
| EV-8 | `docker-compose.yml` 服务 | `postgres` / `redis` / `backend` / `backup`（tools profile） | **无 worker 服务**；worker 走 systemd |
| EV-9 | `deploy/systemd/personal-ai-worker.service:14` | `ExecStart=... -m app.modules.ingestion.worker --interval 30` | 常驻 worker **未带** `--with-services` |
| EV-10 | `grep -rn "ARQ\|arq" backend/app` / `"embedding_cache"` / `"apply_structural_boost"` / `"auto_expire_at"` / `"data_scope:"`（脚本规则） | 前四者 **0 命中**；`data_scope` 仅 `check_boundaries.py` 的文件级启发式 | 关键缺口的负向证据 |

> 复现注：EV-2 的 `pytest tests/kernel` 属任务白名单；EV-3 只做收集（不执行、不落库）。全量 `pytest` 未跑——它会创建临时 SQLite/缓存，超出“只读”白名单。

---

## 1. 汇总

### 1.1 去重口径（88 + 66 + 160 → 160）

三份清单覆盖同一批章节，粒度不同：

| 清单 | 行数 | 与 160 的关系 |
|---|---:|---|
| `shared-kernels.md`（7.0–7.8） | 88 | 粗粒度前稿（08:19 快照）；逐条并入 `K-01…K-86` |
| `tenancy-architecture.md`（8、12 章） | 66 | 粗粒度前稿；逐条并入 `T-01…T-52` / `A-01…A-22` |
| `kernels-tenancy.md`（7/8/12 章） | 160 | **最细粒度，作为去重后的规范集** |
| **去重后** | **160** | `K-01…K-86`（86）+ `T-01…T-52`（52）+ `A-01…A-22`（22） |

**溢出项**（粗粒度前稿有、160 未单列，已并入最近条目，**不增加条目数**，但在下文显式点名）：

| # | 溢出要求 | 并入 | 本次判定 |
|---|---|---|---|
| O-1 | 7.1-11 缓存须在多 worker 间共享（否则同一 prompt 每进程各付一次钱） | K-10 | 🟡 纯进程内 LRU（`llm_client.py:140-175,226`） |
| O-2 | 7.1-15 LLM 调用前必须检查 kill switch | K-02 / K-80 | 🟡 LLM 链路不读 kill switch（`grep` 仅 `tool_executor.py`） |
| O-3 | 7.1-13 网关外部账单 vs `cost_credits` 月度对账（偏差 >10% 告警） | K-11 / K-31 | 🟡 只有「账本 vs 日志」内部对账（`platform/cost.py:330`），无外部账单 ID 与告警 |
| O-4 | 8.6 管理员可重置密码（作为“不做自助重置”的替代） | T-40 | ❌ `identity/api.py:266-300` 只有 list/activate/deactivate |
| O-5 | 12.1 前端 PWA + IndexedDB 离线作答/断网重传 | （A 集无对应） | ⏭ 前端范围，本轮仅记录（`grep` 后端 0 命中） |
| O-6 | 12.1 后端 Python+FastAPI、按域高内聚 | （A 集无对应） | ✅ `app/main.py` + 15 模块（EV-5） |

### 1.2 计数（按小节）

| 小节 | 行号区间 | 条目 | ✅ | 🟡 | ❌ | 👻 | V1 缺口 |
|---|---|---:|---:|---:|---:|---:|---:|
| 7.0 单一实现与禁区门禁 | 1139–1158 | 4 | 1 | 2 | 0 | 1 | 3 |
| 7.1 LLMClient | 1160–1386 | 14 | 9 | 3 | 2 | 0 | 5 |
| 7.2 DocumentPipeline | 1389–1574 | 20 | 4 | 12 | 4 | 0 | 16 |
| 7.3 RetrievalService | 1577–1637 | 10 | 4 | 4 | 2 | 0 | 6 |
| 7.4 EvidenceEventStore | 1638–1737 | 9 | 8 | 1 | 0 | 0 | 1 |
| 7.5 SchedulerKernel | 1739–1762 | 6 | 4 | 2 | 0 | 0 | 2 |
| 7.6 EvaluationRunner | 1764–1845 | 8 | 4 | 3 | 1 | 0 | 4 |
| 7.7 ConfigRegistry | 1847–1893 | 6 | 1 | 5 | 0 | 0 | 5 |
| 7.8 WorkflowRunner/ToolExecutor | 1895–2040 | 9 | 6 | 2 | 1 | 0 | 3 |
| **第七部分小计** | **1134–2043** | **86** | **41** | **34** | **10** | **1** | **45** |
| 8.1 三种归属 | 2044–2118 | 6 | 0 | 3 | 2 | 1 | 6 |
| 8.2 隔离与纵深约束 | 2120–2218 | 8 | 4 | 4 | 0 | 0 | 4 |
| 8.3 三层题库与审核 | 2219–2394 | 12 | 4 | 6 | 2 | 0 | 8 |
| 8.4 两层图谱与 taxonomy | 2396–2453 | 5 | 2 | 2 | 1 | 0 | 3 |
| 8.5 学段下沉 JSONB | 2455–2526 | 4 | 3 | 1 | 0 | 0 | 1 |
| 8.6 轻量认证 | 2528–2551 | 6 | 4 | 2 | 0 | 0 | 2 |
| 8.7 待确认队列 | 2553–2583 | 5 | 0 | 4 | 1 | 0 | 5 |
| 8.8 账号级画像与继承 | 2587–2614 | 6 | 2 | 2 | 2 | 0 | 4 |
| **第八部分小计** | **2044–2614** | **52** | **19** | **24** | **8** | **1** | **33** |
| 12.1 技术路线 | 2700–2745 | 7 | 3 | 3 | 1 | 0 | 4 |
| 12.2 可插拔与热更新 | 2747–2767 | 3 | 1 | 2 | 0 | 0 | 2 |
| 12.3 数据域与防呆 | 2769–2818 | 3 | 2 | 1 | 0 | 0 | 1 |
| 12.4 数据治理与隐私 | 2819–2888 | 9 | 4 | 2 | 3 | 0 | 5 |
| **第十二部分小计** | **2698–2891** | **22** | **10** | **8** | **4** | **0** | **12** |
| **全篇合计** | — | **160** | **70** | **66** | **22** | **2** | **90** |

- **实现率 = 70 / 160 = 43.8%**；部分实现 41.3%；缺失 13.8%；幽灵 1.3%。
- **V1 缺口 90 条**（🟡66 + ❌22 + 👻2），占 56.3%。
- 缺口密度最高：7.2 = 80%、8.7 = 100%、8.1 = 100%、12.4 = 56%。

### 1.3 与 Wave2 说法对比

Wave2 的说法（`GAP_ANALYSIS.md` §六，2026-12-05 14:30）是：`1101 passed / 234 文件 / 61 表 / 162 路径 / head 005`；P0 由“8 关 3 部分 4 开口”推进到“**12 关 / 3 部分**”，**≈60–80 条关闭或部分关闭**；并明确“已落地 = 代码在仓库、路由可调用，**与已通过项目书验收不是一回事**”。

本次独立复核的结论分三点：

1. **可复现的硬指标全部对得上**：234 文件 0 违规、162 paths / 192 ops、15 模块、60 业务表（61 含 `alembic_version`）、head `005_wave2_modules`（EV-1/4/5/6）。Wave2 清单 15 项中 **13 项后端项有对应代码落点**（二进制链路、失败入队、错题销号、AQSE、负荷保护、resume+auditor+token、可观测性+备份+对账、PG compose+smoke 配置、许可证+6 条附录 D 规则、变式/相似题/pgvector/retrieval_metrics、assessment、projects/memory/experiments、验证器/UQFP/图谱树），不是空口；另 2 项是前端（练习页、新页面/PWA），不在本报告范围。其中第 9/11 项附“需真 PG / 需手工回填”前提（§4-1、§4-2）。
2. **但“落地”与“生效”之间有一层系统性折扣**：pgvector 列建好却无回填者、触发器只在 PG 生效而线上仍是 SQLite、常驻 worker 不带服务、Redis 默认空、多进程一致性靠进程内状态——**共 14 条“声称有但生产不生效”**（§4）。它们不改变条目计数，但改变验收结论。
3. **在 160 条口径下，实现率反而从 46.3% 降到 43.8%**：不是 Wave2 没交付，而是**此前 7 条 ✅ 经逐行复核不成立**（见下表）。这与“≈60–80 条关闭”不冲突——那是跨分报告的 P0/P1 条目口径，本表是第 7/8/12 章的验收状态口径；两者不能互相换算。

**20 行状态与两份前稿不同，逐条说明：**

| 类型 | 条目 | 前稿 → 本次 | 依据（关键证据） |
|---|---|---|---|
| 升 | K-56 | 🟡 → ✅ | 触发器/复合外键有 **CI `pg-smoke` + 负例测试**（`ci.yml:215-300`、`test_pg_negative.py`） |
| 升 | K-78 | ❌ → ✅ | `platform/workflow.py:387-529`（run + resume）、`api.py:686,704` |
| 升 | A-11 | ❌ → ✅ | 17 域表齐（`user_memory_facts`、`projects/project_milestones` 已建，EV-6） |
| 降 | K-22 | ✅ → 🟡 | `idempotency_key` 仍缺 `channel`（`pipeline.py:1495-1497`），与书 7.2-08 相反 |
| 降 | K-72 | ✅ → 🟡 | 三类演进机制的第②层“插件化接口”**不存在**（`grep AlgorithmPlugin` 0 命中） |
| 降 | K-76 | ✅ → 🟡 | 六类热更项缺「结构性 boost 权重」「停诊/成熟期阈值」（`defaults.json` 无对应键） |
| 降 | K-83 | ✅ → 🟡 | 只校验“声明了 `max_cost_per_call`”，**未过月度预算门禁**（`tool_executor.py:932` 只记账） |
| 降 | T-35 | ✅ → 🟡 | `question_types` 只写不读（全仓仅 defaults/identity 引用）；`spaces.settings` 与 `config_registry` 双源（K-77） |
| 降 | T-40 | ✅ → 🟡 | “明确不做”五项成立，但**管理员重置密码**这一替代缺失 |
| 降 | A-08 | ✅ → 🟡 | 同 K-72（②层接口空） |
| 改善 | K-24 | ❌ → 🟡 | 3 类终态写 `pending_confirmations(kind=parse_failure)`（`ingestion/confirmations.py`） |
| 改善 | K-38 | ❌ → 🟡 | 二进制可上传/入库/路由（`pipeline.py:352-380,715-720`），但 4 通道全占位 |
| 改善 | K-44 | ❌ → 🟡 | `questions/variants.py:264-356` + `GET /questions/{id}/similar`，但**不在 RetrievalService 契约** |
| 改善 | K-47 | ❌ → 🟡 | `retrieval_metrics` 表 + `GET /ingestion/retrieval/metrics`；缺 candidate_count/rerank 字段 |
| 改善 | K-75 | ❌ → 🟡 | `platform/config_schema.py` 已落地并接入 config 热更，但**未校验 `spaces.settings`** |
| 改善 | T-12 | ❌ → 🟡 | 迁移写作用域门禁进 `check_boundaries.py:869-1030`，但为文件级启发式 |
| 改善 | A-04 | ❌ → 🟡 | `ingestion/storage.py` 本地后端真实（`LocalObjectStorage:158`），S3 仅占位（`:221`） |
| 改善 | A-22 | 👻 → 🟡 | `diagnosis/prior.py:168-193` 能消费 peer 聚合，但**无聚合生成者与季度偏差巡检** |
| 定论 | K-20 | ⚠️ → 🟡 | 有分类器但按 MIME/魔数/文件名（`page_type.py:140-200`），非“PyMuPDF 文本密度+清晰度” |
| 定论 | K-71 | ⚠️ → ❌ | `grep -rn stage app/modules/evaluation` **0 命中**，跨学段报告确实不存在 |

### 1.4 三条口径修正

1. `docs/gap/kernels-tenancy.md` 的「K-22 / K-72 / K-76 / K-83 / T-35 / T-40 / A-08 = ✅」应立即改回 🟡（本表 §2 已给出证据行）。
2. `docs/gap/shared-kernels.md:31` 与 `tenancy-architecture.md:22` 的“一句话结论”已被 Wave2 推翻一半：`WorkflowRunner`、待确认队列、对象存储、PG 冒烟、`retrieval_metrics` 都已落地，这三份分报告的摘要行必须重写。
3. 三处数字应统一：测试 **1119 collected**（不是 1108）、openapi **162 paths / 192 ops**、表 **60 业务表 + `alembic_version` = 61**。

---

## 2. 明细表

> 行号指**项目书行号**；证据列的文件行号为 2026-12-05 15:0x 工作树快照。`→` 表示与现行分报告不同的判定。

### 2.1 7.0 单一实现与禁区门禁（1139–1158）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-01 | 1136–1137 | 七个能力为单例服务，模块只调不自实现 | `app/kernel/context.py:27-47`（重复注册抛 `ServiceAlreadyRegistered`）；8 个契约各仅 1 个实现类（`grep "(XXX)"` 8/8 唯一） | ✅ | — |
| K-02 | 附录 D 3661–3696 | 31 条禁区进 CI/Review | `scripts/check_boundaries.py:860-870` 共 **12 条规则**；`ci.yml:59-60` 接入 | 🟡 | 31 条中 **14 条有规则、4 条部分、13 条无规则**（pii 断言、active_stage_tag、画像 user_id、贡献/审核留痕、幂等、PoC、魔法数字、prereq_gap、mastery_level、kill switch 直读、前端 Key、settings Schema） |
| K-03 | 附录 D 3669 | `app/agents/` 下 INSERT/UPDATE/DELETE 零命中 | `app/agents/` **目录不存在**；`check_boundaries.py:797` 的 `AgentsWriteSqlRule` 永不触发 | 👻 | 规则空转；“Agent 写操作必经 ToolExecutor”无代码验证 |
| K-04 | 7.0 / 附录 D | 门禁进 CI 且阻断合并 | `ci.yml:56-84`（pytest → boundaries → license → compileall）；另有 `pg-smoke`（:215-300） | 🟡 | 无“附录 D 专项 step”，`boundaries` 通过≠附录 D 已守 |

### 2.2 7.1 LLMClient（1160–1386）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-05 | 1189–1229 | `chat`/`embed` 签名 + `LLMResponse` 十字段 | `kernel/contracts/llm.py:53-102`（字段与书逐字一致） | ✅ | — |
| K-06 | 1236–1258 | provider 级三态熔断（3 次/5min 窗口 20 样本、30min Open、HalfOpen 单探、60min→4h 退避） | `tutor/circuit.py:254-278`（阈值默认值逐项一致）、`:322-434` | ✅ | 供应商无法回传时按别名熔断，属书允许的退化（书 1236–1237 已声明） |
| K-07 | 1249–1250 | 熔断态进程内 + Redis 双写，多 worker 共享 | `circuit.py:160-250`；`llm_client.py:222-225` 注入；`docker-compose.yml:94` 配 `APP_REDIS_URL` | 🟡 | `.env.example:30` 默认空 → 本地/裸机部署重启清零（`build_circuit_store` 回落内存并告警） |
| K-08 | 1251–1252, 1348 | 全 provider Open → 不重试、友好失败 | `llm_client.py:373-410`（逐候选 `circuit_open` 跳过）、`:440-450`（告警 + 落日志） | ✅ | — |
| K-09 | 1255–1257 | 只换 provider 不改语义；降级必填 `fallback_from` | `llm_client.py:831-865`（`budget_degraded`/`provider_fallback`）；`tutor/models.py:60` | ✅ | — |
| K-10 | 1322–1336 | 缓存边界 + key 含 `space_id`/`prompt_version` | `llm_client.py:86-89`（禁缓存集）、`:765-784`（SEMANTIC→EXACT）、`:786-817`（key 三元组） | ✅ | 溢出 O-1：缓存为进程内 LRU，多 worker 各自计费 |
| K-11 | 1277–1301, 1314–1317 | `llm_call_logs` 五字段；查不到单价记 NULL 不记 0 | `tutor/models.py:40-71`；`billing.py:158-166`（`None` 而非 0）；`space_cost_monthly.unpriced_calls` | ✅ | 溢出 O-3：无网关账单 ID/外部对账 |
| K-12 | 1300–1301 | 按月分区、保留 6 月、归档 CSV | `tutor/models.py:43-49`（普通表，PK=`id`） | ❌ | 无分区键、无归档作业 |
| K-13 | 1262–1274 | `space_llm_config` PK `(space_id, task_type)` + `prompt_profile` | `tutor/models.py:74-87`（`UniqueConstraint(space_id)` 单行） | 🟡 | 无法按 task_type 分模型；无 `prompt_profile` |
| K-14 | 1182–1185, 1372–1377 | 启动探 `/v1/models` 并核对全部 alias/fallback_alias | `llm_client.py:242-259`（只探活记 `model_count`） | 🟡 | 启动期不批量核对已存配置 → 别名失效要到首次调用才炸 |
| K-15 | 1208–1214, 1358–1364 | embedding 走云端、批 ≤100、document/query 分开计费 | `llm_client.py:491-616`（`MAX_EMBEDDING_BATCH=100`、逐批熔断记账） | ✅ | — |
| K-16 | 1365–1370 | `embedding_dim` 锁死 + `embedding_cache` 去重 | 全仓 `embedding_cache` **0 命中**；`knowledge_chunks` 无 `embedding_dim` 列 | ❌ | 同一教材跨 space 重复付费；改维度无技术约束 |
| K-17 | 7.1 + 12.4 2827–2828 | `pii_scrubbed=FALSE` 一律拒发 | `llm_client.py:734-763`（`enforce_pii_policy` 硬拒） | ✅ | 检测覆盖不足见 K-30；映射持久化见 K-29 |
| K-18 | 1378–1385 | 三档预设 + `max_tokens` + 本月用量；不泄 Key/base_url | `tutor/api.py:569-700`；`SpaceLLMConfigState` 无密钥字段 | ✅ | 三档靠前端约定，后端接受任意已存在别名 |

### 2.3 7.2 DocumentPipeline（1389–1574）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-19 | 1413–1469 | 三层路由全在配置，代码无字面量分支 | `ingestion/routing.py:50-143`；`pipeline.py:700-724`（候选链 primary→fallback→text） | ✅ | 通道实现是占位（K-38） |
| K-20 | 1416 | 步骤 [0] 页面级分类器（本地文本密度 + 图像清晰度） | `ingestion/page_type.py:140-200`（MIME/魔数/文件名规则，配 `parse_page_type`） | 🟡 | 文档级而非页面级；不读文本密度/清晰度；与附录 D 禁 `fitz` 冲突仍在 |
| K-21 | 1476–1482 | 六态 + `CONFIDENCE_RETRY`/`FAILED_RETRYABLE`/`FAILED_FINAL` | `ingestion/state.py:16-62`（`queued/submitted/polling/succeeded/failed/cancelled`） | 🟡 | 无 `NORMALIZING/DONE`、无两类终态；置信度回退用 `payload` 标志 |
| K-22 | 1495–1501 | 活跃任务部分唯一索引 + `idempotency_key` 含 channel | `models.py:94-107`（部分唯一索引 ✅）；`pipeline.py:1495-1497`（`type:id:generation`，**缺 channel**） | 🟡 | 换 fallback 通道重提会复用同一 key；与书 7.2-08 相反 |
| K-23 | 1479 | 退避 5/10/20/40/60 封顶、累计 30min | `options.py:14-20`；`pipeline.py:1309-1341` | ✅ | — |
| K-24 | 1482 | 24h 未完成 → FAILED_FINAL + 待确认 + 通知 | `pipeline.py:1366-1388`（`_record_parse_failure`）；`ingestion/confirmations.py:1-40`（3 类终态 → `kind=parse_failure`，`dedupe_key=task_id`） | 🟡 | 无 `FAILED_FINAL` 态；无主动通知；**常驻 worker 模式下解析不到确认服务**（§4-3） |
| K-25 | 1484–1493 | Parse/Poll/Reconcile 三 worker；API 只建记录 | `ingestion/api.py:313,333,387,393`（`BackgroundTasks`）；`worker.py:125-141`（单循环） | 🟡 | 无 `ReconcileWorker`；`--with-services` 只在 `--once` 生效（§4-3） |
| K-26 | 1491–1492 | DB 唯一真源，worker 重启按库恢复 | `worker.py:1-15`；`parse_tasks` 状态驱动 | ✅ | — |
| K-27 | 1492–1493 | 仅外部支持幂等才自动重提，否则人工核对 | `pipeline.py:1309-1341`（失败即重排，无能力位） | 🟡 | 缺 `supports_idempotent_submit` → 重复提交/重复计费 |
| K-28 | 1505–1521 | `ParsedDocument` 八字段齐 | `kernel/contracts/document.py:43-60`；`pipeline.py:1390-1420` 填充 | ✅ | — |
| K-29 | 1526–1534 | `pii_mapping(doc_id, token, plaintext_enc)` 服务端密钥加密 | `platform/pii.py:101-110`（restore 只读进程内字典）；`platform/models.py:271-299`（无明文列） | 🟡 | 跨进程/重启还原失败 → 占位符可能入库 |
| K-30 | 1528–1530 | 姓名/学号/学校/手机/准考证号识别 | `platform/pii.py:24-45`（EMAIL/身份证/手机/带标记姓名） | 🟡 | 学号、学校、准考证号**零识别**；中文姓名依赖标记词 |
| K-31 | 1541–1558 | 预算门禁 + `warn_at` 推送 + 月度对账告警 | `pipeline.py:1189-1261`（预估/单文档上限/月度/降免费档） | 🟡 | `warn_at` 只写 payload（`:1241`）不推送；对账只有内部账本口径（O-3） |
| K-32 | 1560–1563 | 切块 + `contextualize`（走 LLMClient 计 text 成本） | `ingestion/chunking.py:28-74`（混合切块）；无 contextualize | 🟡 | 切片无上下文补全，检索质量与成本口径不符 |
| K-33 | 1422, 1564–1566 | 切块后**自动**批量 embed（≤100/批）+ 哈希去重 | `pipeline.py:1421-1452` 只有单块 `embed_chunk(ctx, chunk_id)`，由 `POST /chunks/{id}/embed` 手动触发 | ❌ | 解析成功后知识库**默认无向量**；7.3 向量路永远 `skipped: no_embeddings` |
| K-34 | 1424 钩子 A | 解析 → space 题库（最高 B，需确认） | `ingestion` 无 `questions` 类型引用；`questions/api.py:307` 仅人工 JSON 批量导入 | ❌ | 「试卷转题库」无生产链路 |
| K-35 | 1425 钩子 B | 知识库 chunks + 图谱匹配 | `pipeline.py:954-991`（`replace_chunks` ✅）；`knowledge/api.py:384` 只能**手工** `link-chunk` | 🟡 | chunk 无自动 `knowledge_point_id`，8.8/7.3 按考点检索缺锚点 |
| K-36 | 1426 钩子 C | 错题拍照 → 个人题集 + 待确认纠错 | 无 | ❌ | 「拍错题」主功能不存在 |
| K-37 | 1427 钩子 D | 贡献入口 → `question_contributions` | 无（只能先建个人题再调 `submit_contribution`） | ❌ | 「上传即进贡献队列」不存在 |
| K-38 | 1429–1435, 1463 | L1/L1-b/L2/L2-b 真能处理 PDF/图片 | `pipeline.py:715-720`（二进制不再拒收，传 `storage_uri` 给 provider）；`adapters/parse/http_json.py:231-260`（二进制可提交） | 🟡 | **4 个通道全占位**（`registry.py:26-33` + `defaults.json` 全 `enabled:false/live:false`）→ 生产必然 `provider_disabled`；二进制外发**不做 PII 脱敏**（`pipeline.py:742-760`） |

### 2.4 7.3 RetrievalService（1577–1637）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-39 | 1610–1612 | 三路召回 + RRF（权重与 k 可配） | `retrieval.py:312-344`（keyword/vector/metadata）、`:603-652`（RRF） | ✅ | 第三路是 metadata 过滤，非 tsvector 全文（语义可达） |
| K-40 | 1612–1615 | pgvector HNSW、`ef_search=100`、iterative scan、`halfvec` | `retrieval.py:339-404`（PG 优先 `embedding_vec <=>`）、`:694-758`（列/数据探测）；`003_pgvector_embedding_vec.py` | 🟡 | **无任何代码写 `embedding_vec`**（只有注释里的回填 SQL）→ 生产回落 JSONB+Python 余弦；无 `ef_search`/iterative scan |
| K-41 | 1615 | 空间过滤在 SQL 层 | `retrieval.py:654-666`（`_scope_query` 三路共用） | ✅ | — |
| K-42 | 1625–1636 | 缓存 key 必带 `space_id`，命中后同 space 校验 | `retrieval.py:832-853`（key 含 space/index_version/prompt_version/filters）、`:667-692`（`_verify_cached_scope`）；`tests/modules/test_ingestion.py:695-706`（两 space 不互命中） | ✅ | 单测覆盖“精确检索缓存”隔离；语义缓存 V1 未启用 |
| K-43 | 1629–1633 | 候选不足只减回路，绝不删 space/质量过滤 | `retrieval.py:273`（`ignored_filters` 显式）、`:1000` | ✅ | 质量等级过滤本身未实现（K-48/T-26） |
| K-44 | 1598–1605 | `find_similar_questions` / `find_variant_questions` | `questions/variants.py:264-356`（`find_similar`）、`:128-262`（变式）；`questions/api.py:649,684` | 🟡 | 能力在 **questions 模块**，不在 `RetrievalService` 契约（`kernel/contracts/retrieval.py:49-66` 仍只有 `search`）→ 与书“三方法”不合 |
| K-45 | 1592 | `scopes = knowledge_base / questions / personal_notes` | 契约有 `RetrievalScope`，实现只查 `KnowledgeChunk`（`retrieval.py:138-202`） | ❌ | 题目与个人笔记不可经检索服务召回 |
| K-46 | 1595, 1634–1636 | `rerank=True`（云端 rerank，成本计入） | 全仓 `rerank` 0 命中（仅契约注释提及） | ❌ | 无重排步骤，`llm_rerank_cost` 无落点 |
| K-47 | 1634–1636 | 每次调用记 `retrieval_metrics(space, route, candidate_count, rerank_calls, cost)` | `ingestion/models.py:231-268`；`retrieval.py:760-786`；`ingestion/api.py:427` | 🟡 | 只记 `query_hash/route/latency/result_count/cached`，**缺 candidate_count/rerank_calls/llm_rerank_cost** |
| K-48 | 8.3 2365–2395 + 附录 D | 题目检索走 `RetrievalService._question_filter` | `questions/service.py:953-981`（自建 `_visible_clause` 直查 `questions`） | 🟡 | 两套过滤逻辑并存；无 `allowed_quality_grades`；ctx 无 `active_stage_tag` |

### 2.5 7.4 EvidenceEventStore（1638–1737）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-49 | 1641–1645 | `attempt_events` 唯一写入口 | `attempts/service.py:842` 唯一构造、`:862` `record`；`check_boundaries.py:539-566` 拦其他位置；assessment/diagnosis 均经 `EvidenceEventStore.record`（`assessment/service.py:995`） | ✅ | — |
| K-50 | 1665–1674 | 五条强制校验 | `attempts/evidence.py:75-136`（含 `viewed_solution` 禁 E1/E4/E5、calibrated 禁用、时长/置信度范围） | ✅ | — |
| K-51 | 1673 | E3 后自动触发变式/延迟复测入队 | `attempts/service.py:797`（发 `attempt.recorded`）+ `planning/module.py:89-139`（订阅并建任务） | ✅ | 依赖**进程内** EventBus（`kernel/events.py:1-5` 明示不做跨进程/持久化） |
| K-52 | 1677–1680 | `(user, kp)` 状态更新串行化 | `attempts/service.py:688`（PG advisory lock + 进程内锁） | ✅ | SQLite 退化为进程内锁（单 worker 可接受） |
| K-53 | 1681–1683 | `client_attempt_id` 幂等唯一约束 | `attempts/models.py:79-84`；`service.py:693-702` | ✅ | — |
| K-54 | 1684–1686 | 更正不改历史，写反向事件 | `attempts/service.py:944`；`models.py:146` | ✅ | — |
| K-55 | 1649–1663 | 契约含 `record_attempt/record_retest/get_evidence_chain` | `kernel/contracts/evidence.py:145-163`（只 `record`/`correct`） | 🟡 | 无 `record_retest`、无按考点取链的契约方法 |
| K-56 | 1723–1727 | 复合外键 + `trg_attempt_question_scope` | `migrations/sql/002:26-31`、`003`、`004`；**CI `pg-smoke` 真 PG 负例**（`ci.yml:215-300`、`test_pg_negative.py` 7 例） | ✅ | SQLite 测试库无此约束（生产为 PG，可接受）；本机未跑（EV-7） |
| K-57 | 1714–1715, 1730–1737 | `soft_evidence_weight` 独立两列，V1 存不用 | `attempts/models.py:131-135`；`evidence.py:174-178` | ✅ | — |

### 2.6 7.5 SchedulerKernel（1739–1762）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-58 | 1741 | `ReviewScheduler` 唯一生产实现 | `planning/scheduler.py:129`（`PlanningScheduler`）、`:979`（`FixedIntervalReviewScheduler`） | ✅ | — |
| K-59 | 974–986 | 固定间隔 + `interval_scale` 全来自配置 | `scheduler.py:165-195`；`defaults.json.scheduler.intervals_days` | ✅ | — |
| K-60 | 1748–1751 | `apply_structural_boost`（先修/考试叠加） | `prereq_gap` 已实现（`scheduler.py:228-270`）；考试 boost 在 `capacity.py:214-236` | 🟡 | 契约无 `apply_structural_boost`；先修抑制只在选题/排序（`selector.py:645`），未进复习批次 |
| K-61 | 1754–1756 | 容量账本，超限顺延 | `scheduler.py:272-330`（`allocate_with_report`）；`capacity.py:plan_allocation` | ✅ | — |
| K-62 | 1759–1762 | FSRS 仅离线 PoC，不并存 | `scheduler.py:157-163,206-210`（`scheduler_poc.enabled` 即报错）；`backend/offline/fsrs/` 独立 | ✅ | — |
| K-63 | 1744–1757 | 契约形状 `compute_due/apply_structural_boost/allocate_daily_batch` | `kernel/contracts/scheduler.py:64-122`（`schedule/next_due` + `fixed_interval_due/prereq_gap`） | 🟡 | 与书逐字不一致，需在 CONTRACTS 标注“以此为准” |

### 2.7 7.6 EvaluationRunner（1764–1845）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-64 | 1766–1777 | 离线唯一入口，不进请求链路，不训练 | `evaluation/runner.py:55-144`；仅 admin/CLI 路由 | ✅ | — |
| K-65 | 1783–1789 | `run_benchmark(dataset, models, splits)` | `runner.py:71`（`run(EvaluationRequest)`，参数收进请求对象） | 🟡 | 命名/签名与书不同（能力等价） |
| K-66 | 1791–1794 | `shadow_compare(...)` + 三档全胜/ECE 门槛 | `evaluation/contracts.py:307` 明示「V1 不做」；门槛常量在（`ECE_ABS_LIMIT`） | 🟡 | 影子放行无工具支撑，16.2 只能人工看离线报告 |
| K-67 | 1788, 1837–1845 | 三档冷启动 `seqEnd5/queNum5/double_cold` | `contracts.py:39-97`；`runner.py:223-254` | ✅ | — |
| K-68 | 1815–1829 | AUC / ECE（相对 15% + 绝对 0.05 + bootstrap）/ 覆盖率 / 单调性 | `metrics.py`；`runner.py:329-366` | ✅ | — |
| K-69 | 1768–1777 | 离线统一走 PyEdmine | `evaluation/adapters.py:300-315`（`find_spec` 探针 + 懒加载） | 🟡 | 只是可选适配器，未强制；未在 CI 校验可用性 |
| K-70 | 1831–1835 | torch 只在离线脚本 | `pyproject.toml` 无 torch/fsrs；`requirements-offline.txt` 独立 | ✅ | — |
| K-71 | 1824 | 跨学段泛化：middle/high/college 分别报告 | `grep -rn stage app/modules/evaluation` **0 命中** | ❌ | 报告无 stage 维度切片（数据集也不带） |

### 2.8 7.7 ConfigRegistry（1847–1893）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-72 | 1851–1855 | ①软热更 ②插件化仅接口 ③结构演进 | ①`kernel/config/registry.py:46-245` + `platform/config_service.py`；③alembic | 🟡 | **②完全不存在**（无 `AlgorithmPlugin`/Schema 热替换/灰度接口） |
| K-73 | 1869–1883 | `get/current_version/publish/rollback`，版本+1，LRU 失效 | `registry.py:88-210`；`config_service.py:121-144`；`platform/api.py:158-235` | ✅ | `get` 无 `version=` 历史读（属 K-73 之外的增强，未单列） |
| K-74 | 1885–1887 | 多 worker：1s TTL 回源 DB/Redis | `registry.py:202-210` 有 TTL 钩子，但 `:75-77` 默认 `version_source = lambda: self._version` | 🟡 | 未注入 DB 版本源 → 多进程各看各的版本 |
| K-75 | 1889–1893 | `spaces.settings` 用 JSON Schema 强校验 | `platform/config_schema.py:385-411`（引擎在，已接 config 热更）；`identity/api.py:171-186` 直接写自由 dict | 🟡 | 引擎有了、**目标接错**：`spaces.settings` 仍未过 Schema |
| K-76 | 1857–1865 | 六类热更项 | `defaults.json` 25 段：`tutor.l0_l4_thresholds`/`aqse.weights`/`capacity.*`/`llm.*`/`scheduler.*`/`mastery_mapping.*`/`stage_profiles.*` | 🟡 | 缺「结构性 boost 权重」；缺「停诊/成熟期阈值」（`diagnosis` 段不在 defaults，`stop_rules.py:22` 为硬编码默认） |
| K-77 | 7.7 + 8.5 | 配置单一真源 | `identity/service.py:797-822`（`spaces.settings` 单向灌入 registry）；`config_service.publish` 不回写 `spaces.settings` | 🟡 | 重启后以 `spaces.settings` 为准，热更可能被静默回滚 |

### 2.9 7.8 WorkflowRunner / ToolExecutor（1895–2040）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| K-78 | 1897–1917 | `run` / `request_approval`：确定性步骤 + 人工中断 + resume | `platform/workflow.py:387-529`（run + resume）、`:606-720`（逐步经 `invoke`、三重预算）；`api.py:686,704`（`POST /workflows/run`、`/{id}/resume`）；`workflow_resume.py:141-250` | ✅ | plan 快照只在**进程内**（`workflow.py:403-426`），进程重启后 resume 需客户端重提 steps；无 `app/agents/`（K-86） |
| K-79 | 1919–1953 | `tool_policy` 策略矩阵 + 执行器侧鉴权 | `platform/models.py:301-345`；`tool_executor.py:438-575`（killswitch→policy→role→成本→日预算→审批→幂等→执行） | ✅ | 全局/空间两条部分唯一索引未拆（单条 `UniqueConstraint(tool_name,space_id)`） |
| K-80 | 1970–1983 | kill switch 四级、每次直读、Redis 镜像 | `tool_executor.py:239-431`（候选 key 合并 memory→redis→config、invoke 前 `_prefetch`）；`kernel/contracts/config.py:33-52` | ✅ | Redis 为空时跨进程镜像失效；**LLM 链路不读**（O-2） |
| K-81 | 2027–2028 | `UNIQUE(idempotency_key) WHERE status='completed'` | `platform/models.py:148`（**全表**唯一） | 🟡 | 失败/审批中的同键任务永久占键 → 与“完成后才去重”相反 |
| K-82 | 1993–2029 | 审计三件套 + `approval_user_id/ticket/rollback_reason/config_version_snapshot` | `models.py:176-191`；`tool_executor.py:647`（写 `approval_user_id`）、`:632`（ticket）、`:710`（rollback）、`:691`（config snapshot） | ✅ | 书里 requester/target/action/input_refs 等列未建（按需） |
| K-83 | 1989–1991 | `external_api=TRUE` 必须声明 `max_cost_per_call` **且过预算门禁** | `kernel/contracts/config.py:70-77`（构造期拒）；`tool_executor.py:476-486`（运行期再拦） | 🟡 | 只记账（`:932`），未调 `CostAccountant.guard` → 月度预算耗尽仍执行 |
| K-84 | 1955–1968 | 幂等键 = hash(workflow+node+tool+target)，不含 LLM 输出 | `tool_executor.py:800-830`（模板渲染 + `_safe_format`）；`config_version_snapshot` 单列 | ✅ | — |
| K-85 | 1908–1911 | 审批写 `pending_confirmations` 并挂起 | `tool_executor.py:546-615`（先建 ticket 再 `agent_tasks(status='awaiting_approval')`）；`workflow.py:473-543`（accept 后 resume） | ✅ | 依赖 K-78 的进程内 plan |
| K-86 | 2036–2040 | V1 中 Orchestrator/Tutor/Auditor 为 Agent | 无 `app/agents/`；tutor 是普通模块服务 | ❌ | Agent 编排层整体缺位 |

### 2.10 8.1 三种归属（2044–2118）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-01 | 2050–2058 | 账号级 / space 级 / 学段公共资源分离 | `questions/models.py:94-101`（`scope`）、`attempts/models.py:157-175`（无 space_id） | 🟡 | 归属模型可用，但题目用 `scope(personal)` 而非 `source_type+visibility` |
| T-02 | 2069–2076 | `is_platform_admin` + 全平台唯一 | `identity/models.py:54-61`（`platform_role='admin'` 部分唯一索引） | 🟡 | 语义等价，列名/类型与书不同 |
| T-03 | 2081 | `stage_tag CHECK IN (6 值)` | `identity/models.py:98` `String(32)` 无 CHECK；`utils.py:60-68` 只校验格式 | ❌ | 任意字符串可成学段（`foo` 也能建 space） |
| T-04 | 2083 | `spaces.invite_code TEXT UNIQUE` | 无此列；`space_invitations(token_hash,email,role,expires)`（`models.py:168-205`） | 🟡 | 更强（一次性+哈希+过期）但产品形态变化：邀请绑邮箱 |
| T-05 | 2114–2118 | mixed 每课程必须显式 `active_stage_tag`，无则禁检索/发布 | 无 `active_stage_tag` 字段（仅 `planning/selector.py:247` 一处 `getattr`）；`questions/service.py:237-269` 遇 `mixed` 抛 `stage_context_required` | ❌ | mixed space **完全不能用**公共题库（不是“不能发布”而是“不能用”） |
| T-06 | 2094 + 12.4 2876 | `guardian_consent_at` 未确认则禁拍照/AI 讲解 | 列在（`identity/models.py:145`），全仓**零读取** | 👻 | 未成年人保护形同虚设 |

### 2.11 8.2 隔离与纵深约束（2120–2218）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-07 | 2122–2130 | 每表声明归属类型（account/space/stage_public/global） | 只有 `SpaceScopedMixin`（`kernel/db/base.py:53-60`）与 docstring | 🟡 | 无机器可读 `__data_scope__`；门禁无法据此判定 |
| T-08 | 2152–2153 | space 数据复合外键 `(space_id,user_id)` | `migrations/sql/002:26-31`（attempt_events）、`:69-73`（goals） | ✅ | PG-only（生产正确） |
| T-09 | 2156–2171 | `trg_attempt_membership` | `migrations/sql/003`；CI 负例（`ci.yml:215-300`） | ✅ | 本机无 PG 未实跑（EV-7） |
| T-10 | 2178–2197 | `trg_attempt_question_scope` | `migrations/sql/004`；CI 负例 | ✅ | 同上 |
| T-11 | 2173–2175 | `user_knowledge_states` 无 space/FK 只到 users | `attempts/models.py:157-175`；`002:47-58` | ✅ | — |
| T-12 | 2200–2207 | 迁移标注 `-- data_scope:` + CI 按表检查过滤键 | `check_boundaries.py:869-1030`（迁移写语句必须有 `space_id` 或 `# data_scope: global`） | 🟡 | 文件级启发式，不是逐表过滤键；“global”注释即放行 |
| T-13 | 2209–2217 | 退出/暂停立即撤权，不级联删，不改写历史 | `identity/service.py:603-638`（只改 status）；`002` `ON DELETE RESTRICT` | 🟡 | 无 `MembershipLeft` 事件/吊销列表；`middleware` 不校验 membership（只 questions/attempts/identity 调 `ensure_member`）→ 15min token 内仍可访问 ingestion/planning/tutor/platform/knowledge |
| T-14 | 2144–2146 | owner/老师只能看本 space + 授权视图 | 无该接口（也就无从越权） | 🟡 | 产品能力缺失：老师看不到任何学习数据 |

### 2.12 8.3 三层题库与审核发布（2219–2394）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-15 | 2226–2250 | `source_type/visibility/review_status/content_json/content_hash` | `questions/models.py:94-170`（`scope/status/stem/answer/...`） | 🟡 | 无 `visibility`/`review_status`/`content_json`/`content_hash`；`status` 值集不同 |
| T-16 | 2242–2248 | DB 级 CHECK：public ⇒ `space/owner NULL AND review_status='approved'` | `models.py:157-163`（只 `scope_ownership`，不含 approved） | 🟡 | 直连库可造出 `scope='public', status='draft'` |
| T-17 | 2272–2276 | 三类可见性：public 按 stage、space 按成员、personal 仅本人 | `questions/service.py:953-981` | ✅ | — |
| T-18 | 2278–2285 | 个人错题集不复制题、无 space_id | `models.py:316-350` | ✅ | — |
| T-19 | 2287–2290 | 删除 `shared_to_space` 死字段 | 全仓 0 命中 | ✅ | — |
| T-20 | 2298–2314 | 贡献表八列（`sanitized_content/pii_scrubbed/quality_grade/duplicate_of/...`） | `models.py:344-383`（只有 `ai_preprocess` JSON） | 🟡 | 6 列缺失；PII/质量结论藏在 JSON，无法索引/审计 |
| T-21 | 2316–2325 | `action ∈ edit/approve/return/reject/withdraw/unpublish` | `models.py:409`（只 `approve/reject/edit`） | 🟡 | 退回/撤销发布无法留痕 |
| T-22 | 2342–2345 | 通过后新建独立公共题并回写 | `service.py:1543-1670`（新 `uuid4` + `parent_question_id` + 审计） | ✅ | — |
| T-23 | 2339–2341 | C 级不得发布为正式测评公共题 | `service.py:1604-1608`（`derive_quality_grade` 可返回 C，不拦） | ❌ | 低质量题可进正式测评池 |
| T-24 | 2336 | 近重复：规范化哈希 + 同 stage/知识点语义 | `service.py:1459-1500`（`duplicate_candidates: []` 恒空）；无 `content_hash` | ❌ | 公共题库重复堆积，管理员无提示 |
| T-25 | 2354–2362 | 独立发布角色 + `SECURITY DEFINER` | `migrations/sql/005:29-62`（触发器冻结身份列 + 禁删 + GUC 逃生阀）；**无角色/无 SECURITY DEFINER** | 🟡 | 权限分离未达成；GUC 是手工修数的口子 |
| T-26 | 2365–2395 | `_question_filter` 用 `active_stage_tag` + `allowed_quality_grades` + approved | `service.py:953-981`（无 grade 过滤；`review_status` 对应 `status='published'`） | 🟡 | 质量等级不参与候选过滤（3.2 分级失去用途） |

### 2.13 8.4 两层图谱与 taxonomy（2396–2453）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-27 | 2398–2401 | 公共图谱 + 空间裁剪 | `knowledge/models.py:61-204`（三表 + `graph_version`） | ✅ | — |
| T-28 | 2443–2450 | `space_graph_overrides(space_id,node_id)` PK + `is_enabled` + `custom_prereqs` | `models.py:173-204`（`(space_id,node_id,override_type)` + `payload`） | 🟡 | 语义更强但列不同；**无写 API**（只能改库） |
| T-29 | 2403–2433 | 导入 `source_ref@version`/`license_ref`/新版本=新 `graph_version`/幂等 | `knowledge/importers/taxonomy.py`；`scripts/import_taxonomy.py`；`cli.py --dry-run` | ✅ | — |
| T-30 | 2420–2433 | 四硬约束（质量最高 B、先修边抽检 10%、许可书面、不整批入题） | 无抽检工具/记录/“错误率>20% 停用”开关 | ❌ | 先修边质量无证据链 |
| T-31 | 2431–2432 | 换版本后旧状态标 `prior_version`，可回溯 | `attempts/models.py:227`；`service.py:381` 由 prior 写入 | 🟡 | 无“换图版本自动打标”的逻辑 |

### 2.14 8.5 学段差异下沉（2455–2526）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-32 | 2457 | 禁止 `if stage ==` 分支 | `check_boundaries.py:443-514`（`HardcodedBranchRule`，含 `match`） | ✅ | 词表只覆盖 8 学段 + 13 供应商字面量 |
| T-33 | 2459–2487 | 六段学段配置 | `defaults.json:370-420`（middle/high/college/vocational/adult；`mixed` 走回落） | ✅ | mixed 无独立 profile（按设计回落到默认） |
| T-34 | 2510–2526 | `parse_routing`/`budget`/`pii_policy` 三段新配置 | `defaults.json:63-107`；消费点 `routing.py`、`options.py`、`pipeline.py:762-800` | ✅ | — |
| T-35 | 2489 | 五内核按 `ConfigRegistry` 自动适配 | LLM/Scheduler/Tutor/Selector/Pipeline 均从配置取 | 🟡 | `question_types` **只写不读**（建题/选题绕开配置）；`spaces.settings` 与 registry 双源（K-77） |

### 2.15 8.6 轻量认证（2528–2551）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-36 | 2530–2533 | bcrypt + `is_active=FALSE` + access 15m/refresh 7d | `identity/security.py:84-196`；`models.py:72-77`；`.env.example:38-39` | ✅ | — |
| T-37 | 2532–2533 | JWT `{user_id,space_id,role}` + 中间件注入 | `kernel/http/middleware.py`；`kernel/http/security.py:13-30` | ✅ | 开发态 `APP_DEV_AUTH_ENABLED` 生产强制关（`settings.py:58-62`） |
| T-38 | 2535–2541 | 老师生成 `invite_code` → 学生填入；`left/suspended` 立即撤权 | `identity/service.py:465-601`；`:603-638` | 🟡 | 无 `suspended`（`active/left/removed`）；邀请绑邮箱 |
| T-39 | 2548–2551 | 切换 space 重签 token，每请求只认 token | `service.py:276-288`；`security.py:16-26` | ✅ | — |
| T-40 | 2543–2546 | 不做 SSO/OAuth/LDAP/邮箱验证/自助重置；**管理员可重置密码** | 前五项均无；`identity/api.py:266-300` 只有 list/activate/deactivate | 🟡 | 管理员重置密码缺失（O-4） |
| T-41 | 2531 | refresh 轮换与吊销 | `models.py:208-228`（`jti/replaced_by_jti/revoked_at`）；`security.py:166-192` | ✅ | — |

### 2.16 8.7 待确认队列（2553–2583）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-42 | 2557–2562 | 两个入口（导入纠错弹窗 / 计划变更页） | `platform/api.py:380-440` 单一 REST 队列 | 🟡 | 后端无入口区分字段；前端未核 |
| T-43 | 2569 | `queue_type ∈ import_fix/content_review/knowledge_conflict/plan_change` | `platform/contracts.py:35`（`question_fix/plan_change/parse_failure/other`） | 🟡 | 缺 `content_review`/`knowledge_conflict`（知识冲突仲裁无处落） |
| T-44 | 2573 | `auto_expire_at` 超时自动关闭 | `platform/models.py:94-135` 无该列，无过期作业（仅有 `expired` 状态值） | ❌ | 队列只增不减 |
| T-45 | 2574, 2582 | `idempotency_key` + `UNIQUE(...) WHERE status='pending'` | `models.py:99-105`（全状态唯一） | 🟡 | 已 resolved 的同键无法再次入队 |
| T-46 | 2572, 2578 | `reason`/`impact_summary`/`resolution` JSONB | `models.py:121-131`（只有 `resolution_note String(500)` + `payload`） | 🟡 | 计划变更“展示影响范围与替代方案”无结构化数据 |

### 2.17 8.8 账号级画像与跨学段继承（2587–2614）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| T-47 | 2595–2596 | PK `(user_id, knowledge_point_id)`，跨 space 累积 | `attempts/models.py:157-175` | ✅ | — |
| T-48 | 2602–2604 | 事件永留 `space_id/stage_tag/course_id/question_version` | 有 space/stage/version；**无 `course_id`** | 🟡 | 多课程同 space 时画像归因不足 |
| T-49 | 2599–2601 | `canonical_concept_id` 仅映射确认后填 | 列在（`models.py:175`），唯一写入是 `service.py:362` 的 `None` | ❌ | 跨学段映射数据与确认流均无 |
| T-50 | 2601 | 映射后读旧证据作先验（保留来源/版本/时间/置信度） | 无实现 | ❌ | 8.8 核心能力缺失 |
| T-51 | 2611 | 退出 space 不删画像/证据 | `002` `ON DELETE RESTRICT`；无级联删 | ✅ | — |
| T-52 | 2608–2610 | owner/teacher 只读本 space 授权视图 | 无该接口（同 T-14） | 🟡 | 无越权，也无能力 |

### 2.18 12.1 技术路线（2700–2745）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| A-01 | 2722 | PostgreSQL 主库 | `settings.py:29` 默认 SQLite；`docker-compose.yml:32-51` 有 pgvector/pg16；CI `pg-smoke` | 🟡 | 生产形态有、实际运行是 SQLite；PG 专属对象只在 CI 验 |
| A-02 | 2725 | pg_trgm 全文检索 | `migrations/sql/006:33-47`（三张 trigram GIN）；`retrieval.py:312-336` 仍 `ILIKE` + 按时间排序 | 🟡 | trigram 只做过滤，无相似度排序 |
| A-03 | 2726–2727 | Redis V1 必选：ARQ 队列/熔断态/KS 镜像/配置缓存 | `adapters/redis_store.py`；熔断与 KS 镜像已接；**无 ARQ、无配置版本缓存** | ❌ | Redis 被做成“可选增强”而非必选 |
| A-04 | 2728 | 本地/S3 兼容对象存储抽象 | `ingestion/storage.py:158`（本地真实实现）、`:221`（S3 占位）；`pipeline.py:352-380` 落盘 | 🟡 | S3 后端只校验配置；无桶/凭证实践 |
| A-05 | 2741–2745 | BackgroundTasks + DB 任务表，量大再接 ARQ | `ingestion/api.py:313,333,387,393`；`parse_tasks`；`worker.py` CLI | ✅ | 自愈需 K-25 的 reconcile 才完整 |
| A-06 | 2736–2737 | 本地零模型（无 LLM/embedding/OCR 权重/GPU） | `pyproject.toml` 无 torch/transformers/pdfplumber；`check_boundaries.py:369-395` 静态拦 | ✅ | — |
| A-07 | 2738–2739 | 外调必记账/过预算/过脱敏/留 `external_task_id` | `llm_client.py:1023,1080`；`pipeline.py` poll 成本与任务号 | ✅ | — |

### 2.19 12.2 可插拔与热更新（2747–2767）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| A-08 | 2751–2755 | 三类演进机制（①✅ ②仅接口 ③✅） | `registry.py`（①）、`config_service.py`（①③）、alembic（③） | 🟡 | ②“插件化 ABC + Schema 热替换 + 灰度”**一行都没有** |
| A-09 | 2757–2766 | 五大引擎 ABC | 4/5 有契约（`estimator/scheduler/selector/document`）；`ModelProviderGateway` 无契约（LLMClient 兼任） | 🟡 | 五引擎清单与实现 4/5 对齐 |
| A-10 | 2767 | 新模块接入/灰度不改上下游接口 | `ServiceRegistry` + contracts；`check_boundaries.py:396-440` 拦跨模块内部导入 | ✅ | — |

### 2.20 12.3 数据域与防呆（2769–2818）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| A-11 | 2773–2791 | 17 域 37 表齐备 | EV-6：**60 张业务表**；`user_memory_facts`（`memory/models.py`）、`projects/project_milestones`（`projects/models.py`）已建 | ✅ | memory 只有手工 API（无自动抽取）；projects 属 V2 提前落地 |
| A-12 | 2795–2814 | 防呆字段不可省（attempt_events/uks/chunks） | `attempts/models.py:109-154,157-237`；`ingestion/models.py:160-188` | ✅ | 仅 `knowledge_chunks.embedding_dim` 缺（K-16） |
| A-13 | 2816–2817 | 所有业务表带 `space_id`+`schema_version`+时间戳 | `kernel/db/base.py:26-60` 三 mixin | 🟡 | **60 表中 34 张无 `schema_version`**（含 `attempt_events`/`knowledge_chunks`/`agent_tasks`） |

### 2.21 12.4 数据治理与隐私（2819–2888）

| id | 行号 | 期望 | 证据 | 状态 | 未达成点 |
|---|---|---|---|---|---|
| A-14 | 2827–2828 | 外发必脱敏，`pii_scrubbed=FALSE` 拒绝 | `llm_client.py:734-763`（硬断言）；`pipeline.py:762-800`（失败即 failed） | ✅ | 二进制路径例外（§4-7）；检测覆盖见 K-30 |
| A-15 | 2829–2832 | 不整批外发明细；只单题单人最小上下文或 n≥30 聚合 | 无任何批量外发路径 | ✅ | 能力不存在即无从违规（也意味着聚合先验未落地） |
| A-16 | 2833–2834 | 每次外发留 `space_id/user_id/cost_class/pii_scrubbed/external_task_id` | `tutor/models.py:43-71`；`parse_tasks.external_task_id` | ✅ | 无“这个学生数据发给过谁”的只读视图 |
| A-17 | 2836–2853 | `external_egress` 白名单、deny_by_default、audit_every_call | `platform/egress.py:68-129`（fail-closed 五步）+ `defaults.json:233-235` | ✅ | — |
| A-18 | 2848, 2855–2857 | `retention_external_days=0` 须供应商书面条款，否则该通道不得承载个人数据 | `egress.py:194-206` 只把值写进日志 | 🟡 | 合规约束落在文档，不在系统 |
| A-19 | 2861–2866 | L3 在线 24 月归档、删空间级联、L0 KEK 加密 | 无归档/清理作业；`pii_mappings` 无加密列 | ❌ | 留存与最小化不可执行 |
| A-20 | 2870–2871 | 用户一键导出本人全部 L3 数据 | 无导出接口（`grep export` 0 命中） | ❌ | “体面底线”缺失 |
| A-21 | 2873–2880 | 未成年人三规则（监护人门控/不跨用户聚合/报告简单模式） | `guardian_consent_at` 零引用；无 `peer_aggregate` 生成；growth 无简单模式 | ❌ | 三条全未落地 |
| A-22 | 2882–2888 | 跨用户先验：知识点粒度、n≥30、季度偏差检查、两季 >15pp 停用 | `diagnosis/prior.py:168-193`（能消费并强制 n≥30）；无生成者、无季度巡检 | 🟡 | 只有“读取端”，没有“生产端”与“巡检端” |

---

## 3. 重点核验

> 对应任务指定的 7.1–7.8、8.1–8.8、12.1–12.4 重点项。每条只给结论 + 关键证据，不复述明细表。

### 3.1 7.1 熔断 / 缓存 / 成本 / 启动校验

- **熔断（✅）**：阈值与书逐项一致（`circuit.py:254-278`：3 次连续 / 300s 窗口 / `min_samples=20` / 0.5 失败率 / Open 30min / 退避 60→240min）；HalfOpen 只放 1 个探测（`:349-363`）；成功即复位（`:375-389`）。
- **缓存（✅ 语义 / 🟡 形态）**：`CACHE_FORBIDDEN_TASK_TYPES` 强制 NONE（`llm_client.py:86-89,765-784`），SEMANTIC 降级 EXACT；key 为 `space:task:prompt_version:sha256`（`:786-817`）。但存储是**进程内 LRU 256**（`:140-175,226`），3 worker = 最多 3 份重复计费。
- **成本（✅）**：`price is None → None`（`billing.py:158-166`），月度聚合按 `(space,month,cost_class)`（`space_cost_monthly`），同事务写日志+聚合；`unpriced_calls` 可解释“为什么是 NULL”。
- **启动校验（🟡）**：`startup()` 只探 `/v1/models` 并记 `model_count`（`llm_client.py:242-259`），**不核对** `space_llm_config` 里每个 alias/fallback 是否存在；别名失效要等第一次真实调用（表现为 5xx 熔断而非启动告警）。
- **kill switch 覆盖（🟡，O-2）**：LLM 链路完全不读 kill switch（`grep kill_switch` 仅命中 `contracts/config.py`、`tool_executor.py`、`defaults.json`）→ 全局停写关不住模型花费。

### 3.2 7.2 三层路由 / 异步状态机 / 二进制 / PII / 预算

- **三层路由（✅ 决策 / 🟡 通道）**：`routing.py:50-143` 只认配置里的逻辑通道名，`pipeline.py:700-724` 走 primary→fallback→`text_passthrough`；**4 个云通道 adapter 全是占位**（`registry.py:26-33` 的 `_PLACEHOLDER_ADAPTERS` + `defaults.json` 全 `enabled:false/live:false`）。
- **状态机（🟡）**：`state.py:16-62` 六态 + 显式跃迁表（非法跃迁抛错），但无 `NORMALIZING/DONE`、无 `FAILED_RETRYABLE/FAILED_FINAL`；重试与终态靠 `attempt_count` 反推。
- **SLA 终态（🟡）**：24h 超时 → `_fail_task("sla_exceeded")`（`pipeline.py:1172-1187`），随后 `_record_parse_failure` 写 `pending_confirmations(kind=parse_failure)`（`:1366-1388`）→ L3 链路**在 API 进程内成立**；但无 `FAILED_FINAL` 态、无主动通知，且 worker 进程内不生效（§4-3）。
- **二进制（🟡）**：`POST /ingestion/documents` 收 base64 → 校验 MIME/大小（`upload.py`）→ 非文本落对象存储（`pipeline.py:352-380`）→ `page_type` 分类（`page_type.py:140-200`）→ submit 时把 `storage_uri` 交给 provider（`pipeline.py:715-720`）。**但**：无 live provider，且二进制外发**不做 PII 脱敏**（`pipeline.py:742-760` 明写 `scrubbed: False`）。
- **PII（🟡）**：外发前 scrub + 失败即拒（`llm_client.py:734-763`、`pipeline.py:762-800`）；但映射明文只在进程内（`platform/pii.py:101-110`），`pii_mappings` 无 `plaintext_enc`；检测只 4 类（EMAIL/身份证/手机/带标记姓名），学号/学校/准考证号零识别。
- **预算（🟡）**：提交前查月度+单文档上限（`pipeline.py:1189-1261`），超限走 `degrade_to_free_tier`；`warn_at` 只记录不推送；月度对账只有内部账本口径。

### 3.3 7.3 混合检索 / pgvector 分支 / 缓存 key

- **三路 + RRF（✅）**：keyword（`ILIKE`）/vector/metadata 三路，RRF `k` 与权重来自配置（`retrieval.py:312-344,603-652`），tie-break 确定。
- **pgvector 分支（🟡，关键）**：代码已实现“PG + 列存在 + 有数据 → `ORDER BY embedding_vec <=> CAST(:v AS halfvec)`”（`retrieval.py:951-1000`），否则回落 JSONB+Python 余弦。**但仓库里没有 `embedding_vec` 的写入者**：`003_pgvector_embedding_vec.py:19-36` 只建空列 + HNSW，回填 SQL 写在注释里；`grep -rn embedding_vec app/` 只有读路径。→ **只要不手工回填，这条分支在生产永不触发**，等价于 `always jsonb_python`。另无 `ef_search` / iterative scan 设置。
- **缓存 key（✅）**：`_cache_key` 含 `space_id/index_version/prompt_version/query/top_k/filters`（`:832-853`），命中后 `_verify_cached_scope` 逐 chunk 复查 space（`:667-692`）→ 纵深防御成立；单测覆盖。
- **metrics（🟡）**：每次调用 best-effort 写 `retrieval_metrics`（`:760-786`），字段 = `query_hash/route/latency/result_count/cached`；书要求的 `candidate_count/rerank_calls/llm_rerank_cost` **没有**（因 rerank 未实现）。

### 3.4 7.4 证据唯一写

- **唯一写入口成立（✅）**：`attempts/service.py:842` 是 `AttemptEvent(...)` 的唯一构造点；`AttemptEventsSqlRule`（`check_boundaries.py:539-566`）静态拦其他位置的裸 SQL；`assessment/service.py:995`、`diagnosis/service.py:794` 都走 `EvidenceEventStore.record`。
- **五条校验（✅）**：`evidence.py:75-136` 逐条（space 必填、L2–L4 必须 E3、看解析后禁 E1/E4/E5、retest 必带 parent、E3 触发复测），另有 calibrated/时长/置信度范围。
- **并发/幂等（✅）**：PG `pg_advisory_xact_lock(hashtext(user:kp))` + 进程内 `_KeyedLocks`（`service.py:137-163,688`）；`UNIQUE(space_id,user_id,client_attempt_id)` + 冲突回查（`models.py:79-84`、`service.py:693-702`）。
- **契约缺口（🟡）**：契约仍只有 `record/correct`（`kernel/contracts/evidence.py:145-163`），书要求的 `record_retest`/`get_evidence_chain` 没有——重测靠调用方传 `is_retest+parent`，按考点取链只能走 REST 分页列表。
- **事件链（✅ 但进程内）**：E3 → `attempt.recorded` → planning 建复测任务（`planning/module.py:89-139`）；EventBus 明示不做跨进程/持久化（`kernel/events.py:1-5`）。

### 3.5 7.5 Scheduler

- **单实现 + FSRS 隔离（✅）**：`planning/scheduler.py:129` 唯一 `SchedulerKernel`；`:979` 唯一 `ReviewScheduler`；`scheduler_poc.enabled=true` 直接抛 `scheduler_poc_enabled`（`:206-210`）；FSRS 在 `backend/offline/` 且不进生产依赖。
- **固定间隔 + 容量账本（✅）**：`intervals_days=[1,3,7,14,30,60]`、`interval_scale=0.8` 全配置；`allocate_with_report` 有 ledger、幂等批、考试 boost 比例与时间账本（`capacity.py:214-236`、`scheduler.py:287-465`）。
- **缺 `apply_structural_boost`（🟡）**：`prereq_gap` 有（`:228-270`）且被选题器消费（`selector.py:645`），但**复习批次分配**仍只按 `due_at - priority` 排序，没有先修抑制分量；契约形状也与书不同（`schedule/next_due` vs `compute_due`）。

### 3.6 7.6 Evaluation

- **离线唯一入口（✅）**：`runner.py:55-144`，只在 admin/CLI 路由，不进请求链路，不训练。
- **指标齐（✅）**：AUC / ECE（相对降 15% + 绝对 0.05 + bootstrap 下界）/ 后验覆盖率 ±8pp / 校准单调性（破即否决）都在 `metrics.py` + `runner.py:329-366`。
- **影子对比（🟡）**：`contracts.py:307` 明写 V1 不做 `shadow_compare`，16.2 的放行门槛只能人工看离线报告。
- **跨学段分报告（❌，定论）**：`grep -rn stage app/modules/evaluation` **0 命中**；数据集、runner、报告都没有 stage 维度 → 书中 1824 的 middle/high/college 分别报告不存在。

### 3.7 7.7 Config 三层

- **①软热更（✅）**：`registry.py` 深合并 + 版本自增 + listener 隔离异常；`config_service.py` 持久化 `config_versions`（before/after、单调版本、回滚）+ 审计；`platform/api.py:158-235` 暴露读写。
- **③结构演进（✅）**：alembic 5 个 revision（单 head）；`SchemaVersionMixin`；JSONB 扩展槽。
- **②插件化（❌→计入 K-72/A-08 🟡）**：无 `AlgorithmPlugin`、无 Schema 热替换、无灰度接口；`strategy_experiments` 有表但 V3 占位（`experiments/` 模块另立）。
- **多进程一致（🟡）**：1s TTL 钩子在（`registry.py:202-210`），但 `version_source` 默认恒等（`:75-77`），`grep version_source` 在 `app/` 中**无注入点** → 多 worker 各看各的版本。
- **`spaces.settings`（🟡）**：`config_schema.py` 引擎完整（SectionSpec/FieldSpec/`validate_section`），但只接在 `config_registry` 段（`config_service.py:22,165`）；`identity.update_space` 仍写自由 dict（`identity/api.py:171-186`）。

### 3.8 7.8 Workflow / ToolExecutor / killswitch / 审计 / resume

- **编排（✅，Wave2 补）**：`platform/workflow.py:387-529` 逐步经 `ToolExecutor.invoke`，三重预算（`max_steps`/wall-clock/`max_cost_credits`），plan 指纹去重；HTTP `POST /workflows/run`（`api.py:686）。
- **resume（✅，带前提）**：`POST /workflows/{id}/resume`（`api.py:704`）+ `workflow_resume.py:141-250` 从 `agent_tasks` 重建断点；已完成步骤**重放不重执行**（`from_cache=True`），审批未通过返回 409。前提：plan 来自 `plan` 参数或**进程内** `_paused` 缓存（`workflow.py:403-426,546-570`）→ 进程重启后客户端必须重提 steps（`resume_plan_missing`）。
- **killswitch（✅）**：四级 key（`contracts/config.py:33-52`）；`invoke` 前置 `_prefetch` + `is_killed` 合并 memory→redis→config（`tool_executor.py:239-431`）；工作流每步都过 `invoke`，节点级复查成立。
- **审计（✅）**：`state_snapshot_before/after`、`approval_ticket_id`、`approval_user_id`（Wave2 起从 ticket `resolved_by` 回填，`:647`）、`rollback_reason`、`config_version_snapshot` 齐；书里 requester/target/action/input_refs 等列未建。
- **幂等（🟡）**：键构造正确（`hash(workflow+node+tool+target)`，不含 LLM 输出，`:800-830`），但 `agent_tasks` 的唯一约束是**全表**（`platform/models.py:148`）→ 失败行永久占键。
- **`app/agents/`（❌）**：目录不存在 → `agents-write-sql` 规则空转（K-03），Agent 层整体缺位（K-86）。

### 3.9 8.1–8.8 归属 / 触发器 / 三层题库 / 审核 / 图谱 / JSONB / 认证 / 待确认 / 画像

- **8.1 归属（🟡/❌×2/👻×1）**：三类归属在表结构上能表达；但 `stage_tag` 无 CHECK、`mixed` 无 `active_stage_tag`（**mixed space 直接不可用公共题库**）、`guardian_consent_at` 死列。多处 `docstring` 声明归属但无机器可读标注。
- **8.2 隔离（✅×4/🟡×4）**：两条复合外键 + 两个 attempt 触发器 + 公共题 guard 都在 PG 侧；**Wave2 新增 CI `pg-smoke`（真 pg16 + 3 条负例 + 正例对照）**，这把 08:19 版“CI 永不执行”的判断补上了——但线上仍 SQLite（`A-01`），本机也未跑（EV-7）。迁移门禁仍是文件级启发式（`check_boundaries.py:869-1030`）。
- **8.3 三层题库与审核（✅×4/🟡×6/❌×2）**：三层可见性、个人题集不复制、删除死字段、发布新副本 + `published_question_id` 都成立；但题目表与书三重分叉（无 `content_hash`/`visibility`/`review_status`）、C 级可发布、近重复恒空、无独立发布角色。
- **8.4 图谱（✅×2/🟡×2/❌×1）**：公共图谱 + `graph_version` + 幂等导入 ✅；裁剪表**无写 API**、taxonomy 抽检/错误率停用 ❌、版本回溯靠人工。
- **8.5 JSONB 下沉（✅×3/🟡×1）**：`stage_profiles` 五档 + 三段新配置 + 禁分支规则都成立；但 `question_types` 只写不读。
- **8.6 认证（✅×4/🟡×2）**：bcrypt + `is_active=FALSE` + 15m/7d + refresh 轮换 + `space_switch` 重签都成立；邀请绑邮箱、无 `suspended`、无管理员重置密码。
- **8.7 待确认（🟡×4/❌×1）**：单队列 + `dedupe_key` + 幂等；但 kind 缺两类、无 `auto_expire_at`、唯一约束非 partial、无过期清道夫。
- **8.8 画像（✅×2/🟡×2/❌×2）**：账号级唯一画像与“退出不删”成立；`canonical_concept_id` 恒 NULL、选择性继承零实现、无 `course_id`、无 space 视图。

### 3.10 12.1–12.4 存储 / 队列 / 治理

- **12.1（✅×3/🟡×3/❌×1）**：PG compose + pgvector 镜像 + `pg-smoke` 有；**主库默认仍是 SQLite**；pgvector 读路径有但未回填；pg_trgm 只做过滤；**无 ARQ**；对象存储本地真实 / S3 占位；异步任务 = BackgroundTasks + DB 任务表（✅）。
- **12.2（✅×1/🟡×2）**：契约模式与 `ServiceRegistry` 成立（`CrossModuleImportRule` 拦内部导入）；②层插件化空、五引擎 4/5。
- **12.3（✅×2/🟡×1）**：17 域 60 表齐（Wave2 补齐 memory/projects/experiments/assessment）；防呆字段齐；**34/60 表缺 `schema_version`**。
- **12.4（✅×4/🟡×2/❌×3）**：外发白名单 fail-closed、成本同账、不整批外发明细、脱敏硬断言都成立；留存/导出/未成年人三块全空；`retention_external_days=0` 只记日志；peer 聚合只有读取端。

### 3.11 专题：单一实现与契约边界（任务目标之一）

- **单一实现成立**：`kernel/contracts/` 的 7 个跨模块契约共 8 个实现类（`planning/scheduler.py` 同时实现 `SchedulerKernel` 与 `ReviewScheduler`，其余 1:1），`ServiceRegistry` 重复注册抛 `ServiceAlreadyRegistered`（`context.py:27-47`）。没有发现“两个 RetrievalService / 两个 Scheduler 实现同在一条链路上”这类分叉。
- **但契约边界被 16 处“只读表镜像”软化**：`evaluation/dataset.py:65`、`memory/models.py:60`、`planning/selector.py:115`、`platform/api.py:114`、`platform/cost.py:61,74`、`platform/growth.py:85,95,110,121`、`platform/metrics.py:79,90,104,114`、`questions/variants.py:65`、`questions/wrongbook.py:93` 都直接用 Core `Table` 读别的模块的表。理由写在注释里（“跨模块只能 import contracts”），但**规则只禁止写 `attempt_events`**（`check_boundaries.py:539-566`），读路径没有任何门禁。
- **影响**：跨模块读 schema 变更不会被门禁发现（例如给 `attempt_events` 改名/加列，16 处镜像不会报错，只在运行期炸）；`questions` 还自建题目过滤 SQL（K-48），与 `RetrievalService` 形成第二套过滤逻辑。

### 3.12 专题：数据隔离的三级验证（任务目标之一）

| 层 | 成立情况 | 证据 | 缺口 |
|---|---|---|---|
| **应用层**（请求上下文） | 部分 | `space_guard` / `require_user`（`kernel/http/security.py:13-56`）要求 `space_id`/`user_id` 非空；questions/attempts/identity 还会 `ensure_member` | 中间件**不**校验 membership（`middleware.py:30,42`）；ingestion/planning/tutor/platform/knowledge 五个模块 0 次 `ensure_member` → 退出成员在 15min token 内仍可调用（§4-11） |
| **SQL 层**（每条查询带 space） | 基本成立 | 检索三路都从 `_scope_query` 起手（`retrieval.py:654-666`）；缓存 key 含 `space_id` 且命中后逐 chunk 复验（`:667-692,832-853`）；证据写入前 `ensure_member`（`attempts/service.py:869-874`） | `questions` 自建 `_visible_clause`（`service.py:953-981`）与 RetrievalService 并存；`personal` 题不校验 space（设计选择，需产品裁决） |
| **DB 层**（约束/触发器） | 部分（PG 上成立） | 复合外键 `(space_id,user_id)→space_memberships`（`002:26-31,69-73`）；`trg_attempt_membership`（`003`）；`trg_attempt_question_scope`（`004`）；公共题 guard（`005`）；CI `pg-smoke` 负例 | ① 全部 PG-only，SQLite 上 no-op（§4-2）；② **`SpaceScopedMixin.space_id` 无指向 `spaces` 的外键**（`kernel/db/base.py:53-60`），全仓只有 3 处 `ForeignKey("spaces.id")`（都在 identity 自己表）→ `questions`/`knowledge_chunks`/`parse_tasks`/`agent_tasks`/`llm_call_logs`/`pending_confirmations`/`tool_policies`/`space_graph_overrides`/`retrieval_metrics` 等的 `space_id` 可写成任意 UUID（孤儿租户），DB 不拦；③ `space_graph_overrides.space_id` 无 FK（`knowledge/models.py:195`）；④ `user_question_set_items` 账号级无 space（按书设计，正确） |

**结论**：数据隔离在“正常业务路径 + PostgreSQL”下是成立的；**但“数据库层强隔离”只有 attempt_events / questions 两条线有兜底**，其余表的租户键靠应用层自觉，且退出撤权依赖 15 分钟 token 过期。这三点在 §4 的 #2/#11 已单列，也是 8.2 仅 4/8 ✅ 的根本原因。

---

## 4. 声称有但生产不生效

> 判定口径：代码/迁移/配置“存在”，但在**当前生产形态**（默认 `APP_DATABASE_URL=sqlite` + systemd worker + 空 Redis + 占位 provider）下**不会起作用**或**只在单进程条件成立**。

| # | 声称 | 实际 | 证据 |
|---|---|---|---|
| 1 | **pgvector 混合检索**（12.1 2723–2724 / 7.3） | 列与 HNSW 索引建了，**没有任何代码写 `embedding_vec`**；`_pgvector_ready` 要求“列存在且该 space 有向量”才走 SQL 分支 → 不手工回填就永远走 JSONB+Python 余弦（全表取 50 行） | `003_pgvector_embedding_vec.py:19-36`（回填只在注释）；`retrieval.py:694-758`；`grep -rn embedding_vec app/` 仅读路径 |
| 2 | **数据库纵深约束（触发器/复合外键）**（8.2 / 16.3） | 全部 PG-only；SQLite（默认库、`pytest`、CI 迁移冒烟）整段 no-op；线上仍 SQLite；本机 `test_pg_negative` 全部 skip | `002_postgres_hardening.py:63-71`；`.env.example:24`；`test_pg_negative.py:36-40`；EV-7 |
| 3 | **常驻 worker 推进解析**（7.2 1484–1493） | systemd 的 `ExecStart` **不带** `--with-services`；且 `--with-services` 只在 `--once` 分支被读取，`--interval` 永远走 `build_runtime()`（无 PII scrubber / 无 LLM / 无确认队列）→ worker 推的任务失败**不进待确认**、`embed_chunk` 必然 `embedding_provider_unavailable` | `deploy/systemd/personal-ai-worker.service:14`；`worker.py:125-141,205-210`；`pipeline.py:240,1453-1462` |
| 4 | **Redis 多进程能力（V1 必选）**（12.1 2726–2727） | 默认 `APP_REDIS_URL=` 空 → 熔断回落 `MemoryCircuitStore`、killswitch 镜像回落 `InMemoryKV`；只有 `docker-compose.yml` 填了 Redis。**无 ARQ、无配置版本缓存** | `settings.py:30`；`.env.example:30`；`circuit.py:223-250`；`platform/module.py:71-74` |
| 5 | **多 worker 一致性**（7.1-11 / 7.7 / 7.8） | `ConfigRegistry.version_source` 默认恒等且**无注入点**；LLM 缓存与检索缓存都是进程内 LRU；`WorkflowRunner` 的 plan 暂停缓存进程内；EventBus 进程内 → 热更、缓存、resume、E3 入队都只在单进程成立 | `registry.py:75-77,202-210`；`llm_client.py:140-175,226`；`retrieval.py:72-113`；`workflow.py:403-426`；`events.py:1-5` |
| 6 | **三层解析通道可用**（7.2 1413–1435） | 4 个逻辑通道的 adapter 模块**不在仓库**（`adapters.parse.edu/cn/vision/latex` 均不存在），`defaults.json` 全 `enabled:false/live:false` → 生产只剩 `text_passthrough`；二进制入库后必然 `provider_disabled` → 待确认 | `adapters/parse/registry.py:26-33`；`defaults.json.parse_providers` |
| 7 | **外发必脱敏**（12.4 2827–2828） | 二进制外发**不做 PII scrub**，`payload.pii.scrubbed=False`，仅靠 `external_egress` 白名单 + `allow_external_raw`；这是“拍题”链路的合规缺口 | `pipeline.py:742-760` |
| 8 | **S3 兼容对象存储**（12.1 2728） | `LocalObjectStorage` 真实可用；`S3ObjectStorage` 只校验配置（`backend="s3"` 时构造成功但无真实上传实现） | `ingestion/storage.py:158-260,316-332` |
| 9 | **`spaces.settings` 强校验**（7.7 1889–1893 / 附录 D 第 31 条） | `config_schema` 只校验 `config_registry` 段；建/改 space 仍写自由 dict → 拼错 key 静默无效 | `identity/api.py:171-186`；`config_service.py:165` |
| 10 | **迁移 data_scope 门禁**（8.2 2200–2207） | 是**文件级启发式**：文件里出现 `space_id` 或 `# data_scope: global` 即放行，不解析表归属、不检查每条 UPDATE/DELETE 的过滤键 | `check_boundaries.py:869-1030` |
| 11 | **退出/移除立即撤权**（8.2 2209–2217） | 中间件不校验 membership；只有 identity/questions/attempts 调 `ensure_member`。`ingestion/planning/tutor/platform/knowledge` 的接口在 access token（15min）有效期内对已退出成员仍开放 | `middleware.py:30,42`；`grep ensure_member` 结果（5 模块 0 次）；`security.py:13-30` |
| 12 | **跨学段继承**（8.8 2599–2601） | `canonical_concept_id` 有列，唯一写入是 `None`；无映射表、无确认入口、无继承服务 | `attempts/models.py:175`；`attempts/service.py:362` |
| 13 | **未成年人保护**（12.4 2873–2880） | `guardian_consent_at` 是死列（零读取、注册/邀请不写），无 `peer_aggregate` 生成、无报告简单模式 | `identity/models.py:145`；`grep guardian_consent_at` 仅模型 |
| 14 | **事件驱动闭环**（7.4 1673 / 8.3） | EventBus 是进程内 pub/sub（注释明确“不做跨进程/持久化”）；E3 复测入队、错题销号、`review.scheduled` 回写在重启/多进程下无补偿 | `kernel/events.py:1-5`；`planning/module.py:89-139`；`questions/wrongbook.py` |

> 补充（不单列成“不生效”，但有条件）：CI `pg-smoke` 已配置但**本机与 GitHub 均未跑**（`GAP_ANALYSIS.md:304` 自认）；`check_boundaries` 的 12 条规则中 `agents-write-sql` 因目录不存在而空转。

---

## 5. 结论

### 5.1 按章实现率

| 章节 | 条目 | ✅ | 实现率 | 一句话 |
|---|---:|---:|---:|---|
| 第七部分 共享内核 | 86 | 41 | **47.7%** | 7.4/7.5/7.8 达标；缺口集中在 7.2（80% 缺口率）与 7.3 的“最后一公里” |
| 第八部分 多账号/空间/学段 | 52 | 19 | **36.5%** | 数据模型落地、审核链能跑；缺“制度层”（校验、发布角色、过期、继承） |
| 第十二部分 技术架构/治理 | 22 | 10 | **45.5%** | 存储/异步任务/白名单在；Redis 必选、留存/导出/未成年人、插件化空 |
| **合计** | **160** | **70** | **43.8%** | 缺口 90 条（🟡66 + ❌22 + 👻2） |

> 与「Wave2 已关闭 ≈60–80 条」的口径差异见 §1.3：那是 P0/P1 条目口径，本表是第 7/8/12 章验收口径，不可互算。

### 5.2 Top 10 仍缺（按“卡闭环程度 ÷ 成本”排序）

| # | 缺口 | 条目 | 为什么仍排前面（本次新证据） | 量级 |
|---:|---|---|---|---|
| 1 | **真实解析通道（4 通道全占位）** | K-38、K-34、K-36、K-37 | 二进制链路（上传/存储/分类/待确认）已通，但 `enabled:false/live:false` + adapter 模块不存在 → “拍题→入库”仍 0 可用；钩子 A/C/D 未接线，解析产物进不了题库/错题/贡献 | L+XL |
| 2 | **pgvector 回填 + 向量写入者** | K-40、K-33、K-16 | 读路径写好了，但**没有代码写 `embedding_vec`**，也没有 `embedding_cache`，解析后不自动 embed → 混合检索在生产永远是关键词+JSONB 余弦 | M+L |
| 3 | **检索契约缺三方法** | K-44、K-45、K-46、K-47 | `find_similar` 在 questions 模块而不在 `RetrievalService`；`scopes` 只到 knowledge_chunks；无 rerank；metrics 缺 candidate/rerank 字段 → 7.3 只能算“半个入口” | L |
| 4 | **常驻 worker 带服务 + reconcile** | K-25、K-24 | systemd 的 `--interval` 路径永远 `build_runtime()`：失败不进待确认、embed 不可用；无 ReconcileWorker → 崩溃/丢事件只能等 SLA | M |
| 5 | **PII 跨进程还原** | K-29、K-30 | `pii_mappings` 无 `plaintext_enc`、`restore` 依赖进程内字典；学号/学校/准考证号不识别 → API 脱敏、worker 还原时把占位符入库 | L |
| 6 | **8.3 题目模型口径 + C 级门槛 + 近重复** | T-15、T-23、T-24、T-20 | 无 `content_hash` → 近重复恒空；C 级可直接发布进正式测评；贡献表 6 列缺失 → 质量/撤销不可审计 | L |
| 7 | **学段强约束与跨学段继承** | T-03、T-05、T-49、T-50 | `stage_tag` 无 CHECK；`mixed` 无 `active_stage_tag`（**用不了公共题库**）；`canonical_concept_id` 恒 NULL → 8.8 只剩两列 | L |
| 8 | **迁移/附录 D 门禁补齐** | K-02、T-12 | 12 条规则覆盖 14/31（另 4 条部分）；迁移门禁是文件级；`__data_scope__` 不存在 → “隔离靠人工 review” | M |
| 9 | **多进程一致性** | K-07、K-74、O-1、O-2、K-78(resume) | Redis 默认空、`version_source` 恒等、两级缓存进程内、plan 进程内 → 扩到 3 worker 时热更/缓存/恢复全部退化 | M+S |
| 10 | **治理三缺（留存/导出/未成年人）** | A-19、A-20、A-21 | 无归档作业、无 `GET /me/export`、`guardian_consent_at` 死列 → 12.4 的“体面底线”与合规红线未兑现 | L+M |

> 备选（紧随其后）：`space_graph_overrides` 写 API（T-28）、待确认 `auto_expire_at`（T-44）、`spaces.settings` 接 Schema（K-75）、`S3ObjectStorage` 真实实现（A-04）、`apply_structural_boost` 进复习批次（K-60）。

### 5.3 对文档的五条修正建议

1. `docs/gap/kernels-tenancy.md` 的 7 条 ✅ 应降 🟡：**K-22 / K-72 / K-76 / K-83 / T-35 / T-40 / A-08**（证据见 §1.3 与 §2）。
2. `docs/gap/shared-kernels.md:31` 与 `tenancy-architecture.md:22` 的“一句话结论”已被 Wave2 推翻一半（WorkflowRunner、待确认、对象存储、PG 冒烟、retrieval_metrics 都在了），需要重写摘要。
3. `docs/conformance/*` 三份报告建议统一基线数字：**1119 collected / 162 paths / 192 ops / 15 modules / 60 业务表（61 含 alembic_version）/ head 005**。
4. 对“落地”与“生效”分两列记录：凡涉及 PG 回填、Redis、真实供应商、浏览器 E2E 的条目，标“需环境验收”，不要用“已落地”直接等同 ✅。
5. `docs/gap/README.md` §1 的 160 行统计（✅74 / 🟡51 / ❌30，缺口 86）需按本表更新为 **✅70 / 🟡66 / ❌22 / 👻2，缺口 90**；`kernels-tenancy.md` 正文 §1 的 74/51/30/3/2 同理。

### 5.4 待确认（不猜）

| # | 待确认 | 影响 |
|---|---|---|
| Q-1 | **是否接受“客户端重提 steps”作为 resume 的等价实现**？（plan 快照不持久化） | 决定 K-78 是 ✅ 还是 🟡；也决定 7.8 “恢复后节点从头跑”的验收口径 |
| Q-2 | **`binary_egress` 允许未脱敏原始字节外发**是否是产品/合规已批准的例外？（当前靠 `allow_external_raw` + 白名单） | 决定 A-14 / 7.2-10 是“已实现”还是“有一个缺口” |
| Q-3 | **worker 是否应改 `--interval ... --with-services`**？现在 `main()` 在 interval 分支忽略该参数（代码缺陷 vs 有意） | 决定 K-24/K-25 在生产是否成立 |
| Q-4 | **`spaces.stage_tag` 的六值 CHECK** 是否一定加？（实现允许任意蛇形 tag） | 决定 T-03 的迁移量 |
| Q-5 | **`mixed` space 的 `active_stage_tag` 挂哪一层**（`learning_spaces` / 新 course 表 / `spaces.settings`）？ | 决定 T-05 与 8.8 的落点与迁移量；当前 mixed 完全不可用 |
| Q-6 | **`question_types` 是否应作为建题/选题白名单**？（现在只写不读） | 决定 T-35 是否需在 Wave3 接线 |
| Q-7 | **`pgvector` 回填由谁做**（发布脚本 / 迁移 / 后台任务）？`ef_search` / iterative scan 是否进 V1？ | 决定 K-40 的 ✅ 门槛 |
| Q-8 | **跨学段继承是否 V1**（12.3 未标 V2，8.8 是 v2.4 核心新增） | 决定 T-49/T-50 是否计入 V1 缺口与人日 |

---

## 6. 复现与证据索引

```bash
# 1) 架构禁区门禁（12 条规则）
cd backend && .venv/Scripts/python.exe -m scripts.check_boundaries
# → OK: 0 boundary violations (234 files checked)

# 2) 内核单测
cd backend && .venv/Scripts/python.exe -m pytest tests/kernel -q
# → 88 passed in 28.44s

# 2b) PG 触发器负例（本机无 PG → 整文件 skip；CI pg-smoke 才真跑）
cd backend && .venv/Scripts/python.exe -m pytest tests/modules/test_pg_negative.py -q
# → 7 skipped in 0.04s

# 3) 迁移头与表数
cd backend && .venv/Scripts/python.exe -m alembic heads       # → 005_wave2_modules (head)
cd backend && .venv/Scripts/python.exe -c "
import pkgutil, importlib, app.modules as m
for x in pkgutil.iter_modules(m.__path__):
    try: importlib.import_module(f'app.modules.{x.name}.models')
    except ModuleNotFoundError: pass
from app.kernel.db.base import Base
print(len(Base.metadata.tables))"                            # → 60（+alembic_version = 61）

# 4) 路由面
cd backend && .venv/Scripts/python.exe -c "from app.main import create_app; \
  s=create_app().openapi(); print(len(s['paths']), \
  sum(len([m for m in v if m in ('get','post','put','patch','delete')]) for v in s['paths'].values()))"
# → 162 192

# 5) 关键负向证据
grep -rn "embedding_cache" backend/app                     # 0
grep -rn "apply_structural_boost" backend/app              # 0
grep -rn "auto_expire_at" backend/app                      # 0
grep -rn "ARQ\|arq" backend/app                            # 0
grep -rn "embedding_vec" backend/app | grep -v retrieval.py  # 0（无写入者）
grep -rn "find_similar_questions\|find_variant_questions" backend/app  # 0（方法名不同）
grep -rn "stage" backend/app/modules/evaluation            # 0（无跨学段报告）
grep -rn "guardian_consent_at" backend/app                 # 仅模型定义
grep -rn "ensure_member" backend/app/modules/{ingestion,planning,tutor,platform,knowledge}  # 0
ls backend/app/agents                                      # 不存在
```

| 证据文件 | 用途 |
|---|---|
| [`backend/scripts/check_boundaries.py`](../../backend/scripts/check_boundaries.py) | 12 条门禁规则 + 迁移写作用域启发式 |
| [`backend/app/kernel/contracts/`](../../backend/app/kernel/contracts/) | 7 大契约（llm/evidence/retrieval/scheduler/document/estimator/selector） |
| [`backend/app/modules/tutor/{llm_client,circuit,billing}.py`](../../backend/app/modules/tutor/) | 7.1 熔断/缓存/成本 |
| [`backend/app/modules/ingestion/`](../../backend/app/modules/ingestion/) | 7.2 管道、7.3 检索、存储、确认队列、worker |
| [`backend/app/modules/platform/{workflow,workflow_resume,tool_executor,config_schema,cost,egress}.py`](../../backend/app/modules/platform/) | 7.7/7.8/12.4 |
| [`backend/app/modules/questions/`](../../backend/app/modules/questions/) | 8.3 题库/贡献/变式/错题 |
| [`backend/app/modules/identity/`](../../backend/app/modules/identity/) | 8.1/8.6 |
| [`backend/app/modules/attempts/`](../../backend/app/modules/attempts/) | 7.4 证据 / 8.8 画像 |
| [`backend/migrations/sql/002–006`](../../backend/migrations/sql/) | PG-only 复合外键/触发器/索引 |
| [`backend/alembic/versions/003_pgvector_embedding_vec.py`](../../backend/alembic/versions/003_pgvector_embedding_vec.py) | pgvector 空列 + HNSW + 回填说明 |
| [`backend/tests/modules/test_pg_negative.py`](../../backend/tests/modules/test_pg_negative.py) | 触发器负例（需 `PG_TEST_URL`） |
| [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) | `pg-smoke` job、门禁步骤 |
| [`docker-compose.yml`](../../docker-compose.yml) | postgres/redis/backend/backup（**无 worker**） |
| [`deploy/systemd/personal-ai-worker.service`](../../deploy/systemd/personal-ai-worker.service) | 常驻 worker 的真实启动参数 |

---

*本文件为本次唯一写入产物；未修改任何代码、测试、迁移或其他文档，未启动服务，未联网。*