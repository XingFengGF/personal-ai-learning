# 验收清单（VERIFICATION）

> 把项目书**第 16 章「验收指标」**翻译成可执行的检查项。每条都回答三个问题：
> **怎么验、现在什么状态、缺口是什么**。
>
> 状态图例：
>
> | 标记 | 含义 |
> |---|---|
> | ✅ | 已自动化：CI 或 `make verify` 里跑得到，有明确的通过/失败信号 |
> | 🟡 | 部分自动化：核心逻辑有单测，但依赖 PostgreSQL / 真实数据 / 前端才能完整验收 |
> | 📋 | 手工：有明确步骤，需要人或外部系统（真实用户、外部账单、题库样本） |
> | ❌ | 未实现：代码或数据链路还不存在，**不要**在汇报里写成"已完成" |
>
> 本文件只描述**当前仓库真实能力**。项目书里的 V2/V3 指标（BKT/IRT、HNSW 语义检索、
> 干预对照试验）一律标 ❌ 或 📋，不因为"设计了"就算通过。
>
> 注意口径：本轮已把**评估指标管线**（`evaluation` 模块，§9 第 1 项）落地，
> 所以「AUC/ECE 这类指标算不出来」不再成立；但**模型效果**仍因缺真实数据而不能验收，
> 两者不要混为一谈。
>
> **本轮基线（2026-12-05 Wave2 实测，全部可复跑）**：
> `pytest -q` → **1171 passed / 7 skipped**（1178 collected，7 条 PG-only）；15 个业务模块；
> SQLite **61 张表**；Alembic 唯一 head `005_wave2_modules`；边界门禁 **234 文件 / 0 违规**；
> OpenAPI **162 条路径 / 192 个操作**；前端 `typecheck` + `build` → **176 modules**，
> JS 621.50 kB / gzip 184.96 kB。**已部署上线树莓派**（前端 8084 / 后端 8000 / worker `--with-services` / 备份 timer），11 个页面与关键 API 验收 200/201。

---

## 0. 工程底座自检（本轮交付新增）

这些不是项目书第 16 章条目，但它们是"可部署、可迁移、可 CI"的前提，先列在这里。

| 检查项 | 验证方式（在 `backend/` 下执行） | 状态 | 当前证据 |
|---|---|---|---|
| 全量单测 | `uv run pytest -q` | ✅ | **1171 passed / 7 skipped**（2026-12-05 Wave2 实测；1178 collected，7 条 `test_pg_negative.py` 为 PG-only，无 `PG_TEST_URL` 时跳过；含 **15 个业务模块** + 内核 + `offline/**` 与 `adapters/**`；`test_assessment.py` 35 例） |
| 架构边界 | `uv run python -m scripts.check_boundaries` | ✅ | `OK: 0 boundary violations (234 files checked)`；含 6 条附录 D 规则（`vendor-http-direct` / `raw-question-sql` / `embedding-order` / `cache-key-space` / `external-tool-cost` / `agents-write-sql`） |
| 迁移过滤键门禁 | `uv run python -m scripts.check_boundaries`（含 `migration-write-scope` 规则） | ✅ | 扫 `migrations/` 下裸 `UPDATE`/`DELETE`，`# data_scope: global` 显式豁免；**文件级启发式**，不是语句级 SQL 分析 |
| 许可证门禁 | `uv run python -m scripts.license_check` | ✅ | `PASS: all licenses within allowlist`（默认检查 22 个直接依赖：后端 14 + 前端 8；可选 8 个只在 `--include-optional` 时纳入，预期仍红）；CI `backend` job 内置 gate，`pip-audit` 仅 advisory |
| 语法编译 | `uv run python -m compileall -q app scripts alembic migrations` | ✅ | 退出码 0 |
| 一条龙验收 | `uv run python -m scripts.verify` | ✅ | 5 步全 PASS（`--skip-pytest` 路径见 §6） |
| 迁移可升级（SQLite） | 临时库 `alembic upgrade head` | ✅ | **61 张表 = 60 业务表 + `alembic_version`**（head `005_wave2_modules`） |
| 迁移可回滚（SQLite） | 临时库 `alembic downgrade base` | ✅ | 回滚后仅剩 `alembic_version` |
| 迁移无漂移 | 临时库 `alembic upgrade head && alembic check` | ✅ | `No new upgrade operations detected.` |
| 种子数据幂等 | `uv run python -m app.modules.knowledge.seed` ×2 | ✅ | 节点 10 / 边 10 / 能力 5 不变 |
| compose 语法 | `python -c "import yaml; yaml.safe_load(open('docker-compose.yml'))"` | ✅ | CI `compose-lint` job（4 服务：postgres/redis/backend/backup） |
| CI YAML 语法 | 同上，对 `.github/workflows/ci.yml` | ✅ | 本机用 `uv run --with pyyaml python -c ...` 验过 |
| PostgreSQL 专属加固（触发器/复合外键/扩展） | `docker compose up` 后执行 002 / 003 迁移；CI `pg-smoke` job | 🟡 | SQL 已写（`backend/migrations/sql/`、`003_pgvector_embedding_vec` 等）；CI 已配置真 pgvector/pg16 + 3 条负例，**本机无 Docker 未实测** |
| 容器镜像可构建 | `docker build backend/` | ❌ | 本机无 Docker；Dockerfile 未构建过 |
| 前端构建 | `cd frontend && pnpm install && pnpm run typecheck && pnpm run build` | ✅ | 2026-12-05 Wave2 实测通过：**176 modules transformed**；产物 `dist/assets/index-CaI1XORl.js` **621.50 kB / gzip 184.96 kB**、`index-d70WSNKH.css` 87.73 kB |
| 事件装配回归（P0） | `uv run pytest tests/modules/test_event_wiring.py -q` | ✅ | 9 passed：两主题各 1 订阅者、E3 建 1 条复测、排程回写、订阅者异常不影响作答 200 |
| 新增只读接口 | `uv run pytest tests/modules/test_read_questions.py tests/modules/test_read_platform.py -q` | ✅ | 29 passed：questions `versions`/`review-events`、tutor `llm/calls`、platform `pii/stats`、killswitch `kv_backend` |
| 生产安全（P1） | `uv run pytest tests/modules/test_security_egress.py -q`；`uv run python -m scripts.create_admin --help` | ✅ | 40 passed：`APP_ENV=prod` 强制关闭 dev 头、`EgressPolicy` 接线、首管理员引导幂等 |
| 离线隔离闸门（扩展后） | `uv run python -m offline.fsrs.cli --check-isolation` | ✅ | 退出码 0；扫描根 `app/migrations/alembic/scripts`，**本轮按命令输出为准**；`.dockerignore` 已排除离线物 |
| 前端 P1 修复 | `cd frontend && pnpm typecheck` | ✅ | 登录 401 不再误登出、E6 只展示 0.60；typecheck/build 本轮已重跑通过（176 modules） |
| 部署（树莓派） | `systemctl status personal-ai-backend personal-ai-worker personal-ai-backup.timer`、`curl 127.0.0.1:8000/api/v1/health`、`curl 192.168.4.1:8084` | ✅ | 本版（176 modules / head 005 / 61 表 / 备份 timer）已在线并验收通过：11 页面 200、15 模块、备份 kept=5、worker --with-services；回滚锚点详见 [`DEPLOY_PI.md`](DEPLOY_PI.md) |

---

## 1. 导入与溯源（项目书 16.1）

| 指标 | 目标 | 验证方式 | 状态 | 缺口 / 说明 |
|---|---|---|---|---|
| 溯源绑定覆盖率（`page_bboxes` + `source_block_id` 非空可解析） | 100% | 批量导入固定语料后 SQL 统计非空率 | ❌ | 没有真实解析通道与语料；`knowledge_chunks.source_page/source_bbox` 只是列已建。二进制上传 / 对象存储 / `page_type` 已在 Wave2 落地，仍缺供应商与语料 |
| bbox 抽检命中率 | ≥ 95% | 每通道每批随机 50 题人工核对 | 📋 | 需人工 + 真实扫描件 |
| 解析器路由准确率 | ≥ 90% | `router_decision` 与人工标注比对 | ❌ | `parse_routing` 配置段存在、`page_type` 四分类已实现，但没有标注集与统计脚本 |
| 清晰打印体结构化可用率 | ≥ 95% | 分档统计人工抽检 | 📋 | 同上 |
| 手写体结构化可用率 | ≥ 70% | 人工抽检 | 📋 | 同上 |
| 低清扫描件可用率 | ≥ 50% | 人工抽检 | 📋 | 同上 |
| 人工纠错平均耗时 | ≤ 20s/题 | 待确认队列操作计时 | ❌ | 待确认队列 API 与 `parse_failure` 生产者已落地，**没有前端纠错界面** |
| 二进制上传与页面分类（PDF/PNG/JPEG） | 可上传、可分类 | `uv run pytest tests/modules/test_ingestion_binary.py -q`（15 例） | ✅（本机） | 20 MB 上限 + MIME 白名单 + 对象存储 + `page_type`（text/scan/photo/mixed）有单测；真实供应商仍 `enabled=false` |
| 解析失败终态进待确认队列 | 3 类终态都建单 | `uv run pytest tests/modules/test_ingestion_binary.py -q`；`GET /api/v1/ingestion/pending` | ✅（本机） | `sla_exceeded` / `max_attempts_exceeded` / `provider_disabled` → `pending_confirmations(kind=parse_failure)`，`dedupe_key=task_id` 幂等 |
| 异步任务终态达成率（24h 内 DONE/FAILED_FINAL） | ≥ 95% | `parse_tasks.status` 按时间窗统计 | 🟡 | 状态机与终态字段有单测（`test_ingestion.py`、`test_ingestion_binary.py`），但无真实 24h 运行数据 |
| 重复提交率（同 `doc_id + parse_generation` 两个 task_id） | 0 | SQL 查重复；唯一部分索引兜底 | ✅ | 唯一部分索引 `uq_parse_tasks_active_doc_gen`（SQLite/PG 双 `where`）已在 001 迁移；`test_ingestion.py` 覆盖幂等 |
| 成本对账偏差（外部账单 vs `parse_tasks.cost_credits`） | ≤ 10% | 月度对账脚本 | 🟡 | 无外部账单接入；`GET /api/v1/platform/cost/reconcile` 已能对 `space_cost_monthly` vs `llm_call_logs` 逐 `cost_class` 报差（`test_platform_ops.py`） |
| 卡住任务自愈成功率 | ≥ 90% | 注入超时后统计幂等重提成功 | 🟡 | 状态机有单测；自愈 worker 未在真实环境跑过 |
| 分桶延迟 P50/P95/P99（<10 页 / 10–50 页 / >50 页） | 见 16.1 表 | 压测 + 埋点 | ❌ | 无压测、无真实解析链路；`/metrics` 已提供 HTTP 与解析任务计数 |

---

## 2. 认知状态与冷启动（项目书 16.2）

| 指标 | 目标 | 验证方式 | 状态 | 缺口 / 说明 |
|---|---|---|---|---|
| 诊断期停诊所需题数中位数 | ≤ 3 题；单 session ≤ 20 题 | 回放诊断会话 | 🟡 | `attempts` 的停诊/冷启动规则有单测（`test_attempts.py`），无真实会话数据 |
| 三档粗分类与 7 天后实测一致率 | ≥ 70% 且 κ ≥ 0.3 | 离线评估（需 ≥ 500 条独立作答） | ❌ | 无真实数据集。`EvaluationRunner` 已以 **`app/modules/evaluation` 模块**落地（不是 kernel 契约）：CLI + `POST /api/v1/evaluation/run`，三档口径与指标已实现；缺 ≥500 条独立作答，指标无统计意义 |
| 停诊后变式复测改判率 | 记录（目标 < 20%） | 离线统计 | 🟡 | `GET /questions/{id}/variant-for-retest` + `question_variants` + E3 自动复测已落地（`test_variant_vector.py` 19 例），仍无真实会话/作答数据 |
| 首日推荐题过难/过易反馈率 | ≤ 20% | 前端埋点 + 人工反馈 | ❌ | 无埋点（练习页已接 `/due` + `/selection/next`，反馈采集仍未做） |
| 先验被后续证据推翻比例 | 记录 | 回放统计 | ❌ | 无真实数据 |
| 五级状态单调性 | 迁移 ≥ 熟练 ≥ 基本 ≥ 初步 ≥ 未掌握 | 7 天复测分组统计 | ✅（逻辑层） | `mastery_mapping` 单调性有专门单测（`test_mastery_mapping_is_monotone_in_probability`）；**真实复测数据**仍缺 → 指标本身 ❌ |
| `unstable` 判定率 | 记录（预期 10%–25%） | 统计 | ❌ | 需真实数据 |
| E3 断开停诊子序列的比例 | 记录 | 统计 | ❌ | 需真实数据 |
| 模型切换门槛（三档优于基线 + ECE 降 15% + 影子 2 周） | 门槛 | 离线评估报告 | ❌ | 门槛报告已可产出（`evaluation` 模块逐条对应 16.2），但 V1 只有规则基线；pyBKT / py-irt / PyEdmine 未安装 → `skipped`，影子 2 周未启动 |
| AUC / ECE / 后验覆盖率 / 校准单调性 | 报告 | 离线评估 | 🟡 | 指标已在 `app/modules/evaluation/metrics.py` 实现（37 个用例含手算值、bootstrap 可复现），Beta 后验与区间有闭式单测；**缺真实数据出报告** |
| 跨学段泛化（middle / college 分别报告） | 报告 | 离线评估 | ❌ | 无 college 数据 |

> 诚实结论：**16.2 的"模型评估类"指标全部依赖真实作答数据，V1 当前不具备验收条件**。
> 能自动化的是"算法实现正确性"（公式、单调性、区间、衰减），不是"模型效果"。

---

## 3. 隔离与权限（项目书 16.3）

这是当前**自动化程度最高**的一节，也是数据库加固的落点。

| 指标 | 目标 | 验证方式 | 状态 | 缺口 / 说明 |
|---|---|---|---|---|
| 跨 space 数据泄露 | 0 起 | 单测 + 渗透 + DB 触发器 | 🟡 | 单测覆盖：`test_non_member_cannot_read_space`、`test_switch_space_to_foreign_space_is_403`、`test_space_settings_are_isolated_per_space`、`test_cross_space_question_is_rejected`、`test_space_mismatch_is_rejected`；**触发器仅在 PG 生效且本机未实测** |
| 缺 `space_id` 查询被拒率 | 100% | 强制校验单测 | 🟡 | `space_guard` 有测试；没有静态门禁扫描"所有 SQL 是否带 space_id" |
| 触发器拦截率（直连 INSERT 非法 space_id 必须 RAISE） | 100% | PG 上跑 `INSERT` 负例 | 🟡 | `validate_space_id()` + `trg_attempt_membership` 已写（`migrations/sql/003_*`）；CI 新增 `pg-smoke` job（真 pgvector/pg16 + 3 条负例，`test_pg_negative.py` 7 例），**本机未执行、GitHub 上未跑过** |
| 迁移脚本门禁命中率（裸 `UPDATE`/`DELETE` 缺 `space_id` 必须 build 失败） | 100% | CI 静态扫描 | 🟡 | **已实现**：`scripts/check_boundaries.py` 的 `migration-write-scope` 随 CI `backend` job 运行；但它是**文件级启发式**（只判断文件里是否出现过滤键或 `# data_scope: global` 豁免），不做语句级 SQL 分析 → 100% 口径未完全达成 |
| 公共题库被应用层写操作污染 | 0 起 | 代码路径审查 + DB 触发器 | 🟡 | 应用层：`_assert_can_edit` 仅平台管理员可改公共题；数据库层：`guard_public_questions()` 冻结身份列 + 禁止 DELETE（`migrations/sql/005_*`）。**不是"物理无写入路径"**，只是把危险形态变成数据库错误 |
| JWT 过期/篡改拒绝率 | 100% | 单测 | ✅ | `test_identity.py`：过期、错签名、用 refresh 冒充 access 均 401 |
| `space_id` 篡改拒绝率（改 header 而非 token 内 space） | 100% | 单测 | ✅ | `test_switch_space_to_foreign_space_is_403`；space 来自 token claim，header 不参与授权 |
| `ToolExecutor` 越权拦截率 | 100% | 单测 + 渗透 | ✅（单测） | `test_platform.py`：无策略、工具禁用、角色不允许、预算超限、需审批未执行、kill switch 各级别 |
| Agent 目录写语句零命中 | 0 | CI grep | ✅ | 门禁规则 `agent-raw-sql` 已启用；`app/agents/` 目前不存在 → 规则空跑（**vacuous truth**，目录落地后才有意义） |
| LLM 缓存跨 space 污染 | 0 | 双 space 同 prompt 打同一缓存 | ❌ | 缓存键的 space 隔离未实现/未测（`llm` 配置段有缓存策略，无跨 space 反例测试） |
| 记忆断言证据挂载率（`user_memory_facts.source_event_ids` 非空） | 100% | SQL 统计 | 🟡 | Wave2 已建 `user_memory_facts` 表与 `memory` 模块（`/memory/facts`、`/sources`、`/archive`，18 例），但无真实数据可统计 |
| kill switch 生效时延（翻开关后 ≤5s 内任一写调用被拒） | ≤ 5s | 单测 + 手工 | ✅ | `test_killswitch_is_read_directly_not_cached`：执行前直读、不缓存 |
| 每周自动化巡检（membership / 画像回放抽样） | 跑起来 | 定时任务 | 🟡 | 观测底座已就位（`/metrics`、备份 timer、`docs/runbooks/observability.md`），但 membership/画像回放巡检脚本仍未实现 |

---

## 4. 系统性能与成本（项目书 16.4）

| 指标 | 目标 | 验证方式 | 状态 | 缺口 |
|---|---|---|---|---|
| 常规查询 P95 | < 300ms | 压测 | 🟡 | `GET /api/v1/platform/metrics` 已暴露 `platform_http_request_duration_seconds{method,route}` 直方图（路由级计时），但**无压测脚本、无生产采样** |
| LLM 调用 P95（网关开销） | < 1s | 网关侧指标 | 🟡 | `/metrics` 有 `platform_llm_*` 表聚合（调用量/成本/未计价数），无真实网关流量 |
| 文档解析延迟 | 分桶口径 | 压测 | ❌ | 同上 |
| 精确缓存命中率 | ≥ 40% | 运行统计 | 🟡 | 检索侧 `retrieval_metrics` 记录 `cached` 标志与路由命中；无真实流量 |
| embedding 缓存命中率 | ≥ 60% | 运行统计 | 🟡 | `retrieval_metrics` 记录向量路由/回落，无真实 embedding 通道 |
| 月度总成本 / 活跃用户 | 记录 | 账单聚合 | 🟡 | `space_cost_monthly` + 定价表 + `GET /platform/cost/reconcile` 可对账；无外部账单 |
| 预算门禁触发次数 | 记录 | 运行统计 | 🟡 | 预算门禁逻辑有单测（`test_budget_exceeded_is_rejected`），无生产统计 |
| 熔断触发次数与恢复时长 | 记录 | 运行统计 | ❌ | 熔断契约存在，生产统计未实现 |
| 成本回归测试（解析/LLM 改动涨幅 > 20% 需说明） | 每 PR | 固定语料跑成本 | ❌ | 无语料、无基线、CI 无此 job |

---

## 5. 学习体验（项目书 16.5）

| 指标 | 目标 | 验证方式 | 状态 | 缺口 |
|---|---|---|---|---|
| 错题 ITT 14 天独立通过率 | 记录基线 | 数据统计 | ❌ | 需真实用户；错题自动收录 / E4–E5 销号 / `wrongbook/stats` 已落地（25 例） |
| 错题销号后 7 天复测通过率 | ≥ 75%（过程指标） | 数据统计 | 🟡 | 销号事件 `wrongbook.sold` 与统计口径已实现，仍无真实用户数据 |
| E3 后变式/延迟复测完成率 | ≥ 80% | 数据统计 | 🟡 | E3 自动复测 + 变式题接口已落地，仍无真实用户数据 |
| 每日任务完成率 | 记录 | 数据统计 | 🟡 | 任务完成/延期/再协商接口与事件已落地，仍无真实用户数据 |
| 连续答错降难度触发率 | 记录 | 数据统计 | 🟡 | 负荷保护规则有单测（`test_planning.py`、`test_load.py` 18 例），无真实分布 |
| L0–L4 教学增益（个人内对照） | 可行性试验 | 对照试验 | ❌ | V1 只做可行性，未启动 |

> 一句话：**16.5 全部是"有真实用户之后才成立"的指标**，当前只能验规则与埋点是否存在。

---

## 6. 怎么跑（Runbook）

### 6.1 本机一条龙

```bash
cd backend
uv sync
uv run pytest -q                              # 全量单测（1171 passed / 7 skipped，以机器为准）
uv run python -m scripts.check_boundaries     # 0 违规（234 文件）
uv run python -m scripts.verify               # 5 步：pytest/边界/模块加载/迁移/seed
```

`verify.py` 的输出形状（数量为 2026-12-05 Wave2 实测；各步耗时以机器为准）：

```
$ uv run pytest -q
1171 passed, 7 skipped

$ uv run python -m scripts.verify --skip-pytest
==================================================================
个人 AI 学习与成长系统 · 后端验收
==================================================================
[SKIP] pytest          0.00s  --skip-pytest
[PASS] boundaries      <实测>  OK: 0 boundary violations (234 files checked)
[PASS] module_load     <实测>  15 个模块加载成功
[PASS] migration       <实测>  61 张表（含 alembic_version）
[PASS] seed            <实测>  knowledge seed 幂等写入成功
------------------------------------------------------------------
总计 5 步：通过 4，失败 0，跳过 1
==================================================================
结果：PASS
```

`--skip-pytest` 路径只跳过 pytest，其余 4 步照跑（改单测/改文档时用）。模块数为 **15**
（`identity` / `questions` / `knowledge` / `attempts` / `planning` / `tutor` / `ingestion` /
`platform` / `evaluation` / `example` / `diagnosis` / **`assessment`** / **`projects`** /
**`memory`** / **`experiments`**）。1101 是 2026-12-05 Wave2 的全量实测：
1178 collected − 7 条 PG-only skip（`test_pg_negative.py`，无 `PG_TEST_URL` 时跳过）。

### 6.2 迁移冒烟（不污染 `dev.db`）

```bash
cd backend
rm -f _mig.db
APP_DATABASE_URL="sqlite+aiosqlite:///./_mig.db" uv run alembic upgrade head
APP_DATABASE_URL="sqlite+aiosqlite:///./_mig.db" uv run alembic downgrade base
rm -f _mig.db
```

当前 head 是 `005_wave2_modules`（`uv run alembic heads` 实测唯一 head）。
`005` 在 `004`（诊断四表 + `exam_dates` + 时间账本列）之上新增 **11 张表 + 6 个新列**
（另把 `strategy_experiments` 扩展 4 列）：
assessment 三表（`assessments` / `assessment_items` / `capability_results`）、
projects 两表（`projects` / `project_milestones`）、`user_memory_facts`、
`experiment_assignments`、`question_variants`、`retrieval_metrics`、
`accountability_events`、`knowledge_chunk_links`，并扩展 `strategy_experiments`、
`question_profiles_uqfp`、`goals`、`capacity_ledger`。因此在 SQLite 上
`upgrade head` 会得到：**61 张表**（60 业务表 + `alembic_version`），
`downgrade base` 后仅剩 `alembic_version`。`003` 仍是 SQLite 下整体 no-op。

> **taxonomy 的版本化唯一键改在 initial revision**（`6551151e80a5`）：
> `uq_knowledge_nodes_stage_code_version`（`stage_tag, code, graph_version`）与
> `uq_knowledge_edges_triple_version`（`from, to, relation_type, graph_version`）。
> 它**不是**一个新 revision，所以 head 依次是 `001 → 002 → 003 → 004 → 005`；空库
> `alembic upgrade head` + `alembic check` 实测无漂移。**已有旧库**（在改动前建过 001）
> 不会自动补这两个约束，需要重建或手工加约束——本项目此前没有生产库。
>
> ⚠️ `005` 把 `strategy_experiments.space_id` 转 NOT NULL：**有存量 NULL 行的库**
> 升级会失败（SQLite batch 拷贝与 PG `SET NOT NULL` 都拒绝），升级前先补 `space_id`
> 或删掉 V3 占位期空行；新库/临时库没有这个问题。

> 小坑：直接跑 `uv run alembic check`（不指定 `APP_DATABASE_URL`）会用默认 URL
> 建一个空 `backend/dev.db` 并报 `Target database is not up to date`。请先用上面
> 的临时库环境变量跑 `upgrade head`，再 `alembic check`；跑完删掉临时库。

### 6.3 PostgreSQL 专属对象（在**你自己的**有 Docker 的机器上，本机不部署）

> 按用户要求：本机**不部署、不常驻运行任何服务**，不执行 `docker compose up`、
> 不装系统服务/开机自启、不创建真实 `.env`。以下命令只写给用户环境，本机全部未执行。

```bash
# 起库（pgvector 镜像已内置 vector 扩展）
docker compose --env-file .env up -d postgres redis

# 在容器里跑迁移
docker compose run --rm backend alembic upgrade head

# 负例①：非成员写 attempt_events 必须失败
 #   ERROR: attempt_events 需要 active space membership
# 负例②：公共题 DELETE 必须失败
 #   ERROR: 公共题不允许删除
# 负例③：把公共题改成 space 题必须失败
 #   ERROR: 公共题的身份/归属列只读

# 回滚
docker compose run --rm backend alembic downgrade -1
```

> ⚠️ 本机无 Docker，以上命令**未实测**（也按用户要求不在本机部署）。SQL 已用
> `alembic upgrade head --sql`（离线模式）渲染验证：语句完整、方言为 PostgreSQL、
> 包含 `CREATE EXTENSION` / 复合外键 / 三个触发器函数，以及 `003` 的
> `halfvec(1024)` 列与 `USING hnsw (... halfvec_cosine_ops)` 索引。
>
> `003_pgvector_embedding_vec` 是 V2 语义检索的**物理结构就位**（列 + HNSW 索引），
> V1 读路径仍是 JSONB `embedding` + Python 余弦；**未在真实 PG 上执行过**。
> 真机验证命令（`\d+ knowledge_chunks`、`EXPLAIN` 确认 HNSW、回填）见
> [`integrations/redis_pgvector.md`](integrations/redis_pgvector.md) §2.3。

### 6.4 CI

`.github/workflows/ci.yml` 五个 job（外加 `backend` 内的许可证门禁与 advisory `pip-audit`）：

| job | 内容 | 本机等价命令 |
|---|---|---|
| `backend` | uv sync → pytest → 边界 → 许可证门禁 → `pip-audit`（advisory）→ compileall | §6.1 |
| `frontend` | `frontend/package.json` 不存在则整体跳过；存在则 `pnpm install --frozen-lockfile` + typecheck + build | `cd frontend && pnpm ...` |
| `migration-smoke` | 临时 SQLite `upgrade head` → 断言关键表存在 → `downgrade base` → 断言清零 → `alembic check` 无漂移 | §6.2 |
| `pg-smoke` | 真 `pgvector/pg16` 服务 → `upgrade head` → 断言 revision/触发器/扩展 → 3 条负例必须被触发器拒绝 | 本机无 Docker，未跑 |
| `compose-lint` | PyYAML 解析 compose，断言 pgvector/redis/healthcheck 关键字段 | 见 §0 表格 |

---

## 7. 已知缺口与风险（必须让 lead 知道）

按"会不会咬人"排序：

1. **PG 专属加固未在真实 PG 上执行过**。`migrations/sql/002–006` 里的复合外键、三个触发器
   函数、gin 索引只在离线 `--sql` 模式下检查过语法结构，没有跑过真实连接。
   风险：`CREATE TRIGGER ... WHEN` 与 `UPDATE OF` 组合、`current_setting(..., true)` 的
   NULL 语义，需要在有 Docker 的机器上验一次（§6.3）。
2. **项目书 8.3 的 `questions` DDL 与实现不一致**。文档用
   `source_type('public'|'space') + visibility + review_status`；实现是
   `scope('public'|'space'|'personal') + status`。`validate_question_scope()`
   已按实现的列名适配，语义对齐；但**文档与代码的分叉会让后来者误判**，
   建议 lead 派单统一（改文档或改表，二选一，不要两边漂）。
3. **`user_memory_facts` / `projects` / `project_milestones` 表已建，但无真实数据**。
   Wave2 的 `005_wave2_modules` 已落这三张表与对应模块（`memory` 18 例、`projects` 20 例），
   所以「表不存在」这条已关闭；**仍未关闭的是数据与验收**：16.3 的「记忆断言证据挂载率」
   现在有被测对象，但库里没有真实断言，仍是 🟡。`strategy_experiments` 从 V3 占位表
   扩成正式表（`experiments` 模块，9 例）。
4. **迁移脚本过滤键门禁已实现，但是文件级启发式**。`scripts/check_boundaries.py` 新增
   `migration-write-scope` 规则：扫 `migrations/**/*.sql` 里裸 `UPDATE`/`DELETE`，
   缺 ownership 过滤键且无 `# data_scope: global` 豁免注释即违规（打印文件行号、exit≠0）。
   它**不做语句级 SQL 分析**（不解析 JOIN/子查询里的 space_id），所以 16.3 的
   「迁移门禁命中率 100%」仍只能算 🟡 而不是 ✅。
5. **compose 与 Dockerfile 未构建过**。本机无 Docker。镜像标签
   `ghcr.io/astral-sh/uv:0.9-python3.12-bookworm-slim`、`pgvector/pgvector:pg16`
   需联网拉取，首次部署要留出验证时间。
6. **SQLite 与 PG 的语义差异**（必须记住，不要被本地全绿骗到）：
   - SQLite 无触发器、无复合外键 → 002 在本地是 no-op，**数据完整性只靠应用层**；
   - SQLite 的 `JSON` 不能建 GIN/HNSW 索引；
   - SQLite 的 `DateTime(timezone=True)` 不存时区偏移，跨时区排序需应用层归一；
   - SQLite 的布尔默认在迁移里用 `sa.false()`（渲染 `0`），PG 渲染 `false`。
7. **Redis 已接线，但未在真实 Redis 上实测**。`app/adapters/redis_store.py` 的
   `build_kv` 已接入 `platform` 模块：URL 为空 → `InMemoryKV`（进程内、零网络请求）；
   有值 → `RedisKV` + `health()` 探测，失败只 `logger.warning` 后降级；kill-switch 增加
   `killswitch.all_writes` / `killswitch.tool.*` 等键的跨进程镜像（读序
   **Redis → 进程内存 → `config_registry`**）。
   `tests/modules/test_redis_vector.py`（28 例）覆盖降级语义；kill-switch 视图现在返回
   `kv_backend: "redis" | "memory"`（由实际注入实现判定，不再用 `redis_enabled` 误导运维）。
   但**真实 Redis 连接、多 worker 传播、连接池关闭均未实测**；项目书 17.1 的
   “Redis 不可用退化为读数据库”仍待真机验证。
8. **前端已能构建，但仍无浏览器端验收**。`frontend/` 现有 13 个页面域模块
   （新增 `assessment` / `graph` / `projects`，`settings` 扩空间策略，`practice` 加
   PWA 离线队列与拍题），`pnpm typecheck` + `pnpm build` 通过（**176 modules**，
   JS 621.50 kB / gzip 184.96 kB）。
   但**没做 E2E、没在浏览器里点过**；16.1/16.5 中依赖前端的指标（纠错耗时、首日反馈率、
   任务完成率）仍无埋点与真实数据。
9. **性能类指标仍无测量**。`/api/v1/platform/metrics` 已提供路由级耗时直方图与表聚合，
   但**没有压测脚本、没有生产采样**；16.4 仍是 🟡 为主。
10. **`app/agents/` 不存在**，所以"Agent 目录写语句零命中"当前是空跑通过。
    V1 的 ToolExecutor 在 platform 模块，Agent 编排（7.8）还没有独立目录。
11. **六项集成的“未实测”集中列在这里，避免漏报**：离线评估缺真实作答数据；
    taxonomy 已做版本化幂等与单一 `write_graph`，但仍缺上游文件、版次与许可证归档；
    FSRS 缺 torch 真实拟合、`fsrs_params` 表与影子运行；Redis / PG 未连真实服务
    （PG 负例已进 CI `pg-smoke`，但本机/GitHub 均未跑过）；
    云解析未接任何供应商（二进制上传/页面分类/对象存储/待确认已落地，供应商仍 `live=false`）；
    AI 网关未接真实实例（模型列表/401/超时只有 `MockTransport` 用例）。
    逐项验证命令与缺口见 §9、§10 与 [`INTEGRATIONS.md`](INTEGRATIONS.md)。
12. **事件总线仍是进程内实现，多 worker 不共享**。`attempts` / `planning` 各订 1 个主题
    只在**发布者所在进程**内成立：同一进程里 publish 后两个订阅者都会跑；但独立进程
    （例如单独的 ingestion worker / 未来的异步 worker）发布的事件不会传到 API 进程，
    也没有跨进程投递、重放或去重（V1 明确不做）。需要跨进程联动时，得把订阅者放进
    发布进程，或改成任务表驱动。
13. **P1/P2 残留项不逐条展开**：`question_types` 配置仍未读、`unstable` 未进 DTO、
    `canonical_concept_id` 仍写死 NULL、5 类事件未实现、`ToolExecutor` 仍只有 **3 个生产工具**
    （`task.create` / `retest.create` / `knowledge.node.read`，7.8 目录其余条目未注册；
    Wave2 已补 `POST /workflows/{id}/resume`、`Auditor` 与 token 预算）、
    ingestion worker 未进 compose（已由 systemd 在树莓派常驻，见
    [`DEPLOY_PI.md`](DEPLOY_PI.md)）；pgvector 读路径已消费（PG 走 `embedding_vec <=>`，
    SQLite 回落 JSONB）。
    逐项状态与原因见 [`audits/README.md`](audits/README.md) §3/§4。
14. **迁移 `005` 的升级前置**：`strategy_experiments.space_id` 转 NOT NULL，存量 NULL 行会
    让升级失败（SQLite batch 重建 / PG `SET NOT NULL` 都拒绝）；升级前先补 `space_id`
    或删 V3 占位期空行。临时库/新库无此问题，本机已用临时 SQLite 双向验证。
15. **许可证门禁只覆盖直接依赖，且可选依赖预期仍红**。默认门禁 22 个直接依赖通过
    （后端 14 + 前端 8）；
    `--include-optional` 会因 PyEdmine 等可选依赖许可证未核实而失败（**不要猜许可证**）；
    `pip-audit` 在 CI 里是 advisory，不阻断构建；`docs/licenses/` 里多条 LICENSE 原文仍是 `TODO`。
16. **`pg-smoke` 只在 CI 定义里存在**。它需要真实 `pgvector/pg16` 服务，本机无 Docker
    未执行；GitHub Actions 上也尚未真实跑过，所以 16.3「触发器拦截率 100%」仍不能写成 ✅。

---

## 8. 本轮新增/修改的验证资产清单

| 文件 | 作用 |
|---|---|
| `backend/alembic/versions/001` / `002` / `003_pgvector_embedding_vec.py` / `004`（诊断与排程）/ `005_wave2_modules.py` | 初始 44 表 → PG 加固 → pgvector 真列 + HNSW（后两者 SQLite no-op）→ 诊断四表 + `exam_dates` + 时间账本列 → Wave2 **11 表 + 6 列**（另扩 `strategy_experiments` 4 列；SQLite 可跑，**61 表**） |
| `backend/migrations/sql/001–006_*.sql` | 扩展、复合外键、成员/题目/公共题触发器、trigram 索引 |
| `backend/migrations/sql/down/900_rollback.sql` | 002 的逆序回滚 |
| `backend/scripts/check_boundaries.py`（`migration-write-scope` + 6 条附录 D 规则） | 架构边界 + 迁移过滤键门禁（文件级启发式）+ `vendor-http-direct` / `raw-question-sql` / `embedding-order` / `cache-key-space` / `external-tool-cost` / `agents-write-sql`，**234 文件** |
| `backend/scripts/license_check.py` + `docs/licenses/` | 离线 deny-by-default 许可证门禁 + inventory/allowlist；`--render-md` 生成清单 |
| `backend/scripts/verify.py` | 5 步一条龙验收，退出码驱动 |
| `backend/scripts/backup.py` + `deploy/systemd/personal-ai-backup.{service,timer}` | 备份 / 校验 / 轮转 / 恢复；每日 03:00 timer（保留 14 份）+ 状态文件供 `/metrics` |
| `backend/scripts/create_admin.py` | 首个平台管理员引导（幂等；`--password` / `APP_ADMIN_PASSWORD` / 交互式） |
| `backend/app/modules/diagnosis/` + `tests/modules/test_diagnosis.py` | 冷启动先验链 + 节点化诊断 + 停诊规则（7 路由，**30 例**） |
| `backend/app/modules/assessment/` + `tests/modules/test_assessment.py` | 测评三表 + 7 路由 + 自动判分/报告（**30 例**） |
| `backend/app/modules/projects/` + `tests/modules/test_projects.py` | 项目/里程碑（**20 例**） |
| `backend/app/modules/memory/` + `tests/modules/test_memory.py` | 记忆断言与证据来源（**18 例**） |
| `backend/app/modules/experiments/` + `tests/modules/test_experiments.py` | 实验生命周期 + 确定性分臂（**9 例**） |
| `backend/app/modules/planning/{auto_schedule,state_sync,capacity,ranking,selector,tasks}.py` | 自动排程 / 时间账本 / AQSE 8 维 / 6 类任务 profile / 负荷保护·再协商·督促 |
| `backend/app/modules/questions/{wrongbook,validators,variants}.py` | 错题自动收录 / E4–E5 销号 / 统计；题型验证器；变式题与相似题 |
| `backend/app/modules/ingestion/{upload,page_type,storage,retrieval,confirmations}.py` | 二进制上传（≤20 MB、PDF/PNG/JPEG）/ 页面四分类 / 对象存储 / 混合检索 + `retrieval_metrics` / 失败进待确认 |
| `backend/app/modules/platform/{workflow,workflow_resume,tools,auditor,tokens,metrics,cost}.py` | `WorkflowRunner` + resume + 3 个生产工具 + `Auditor` + token 预算 + Prometheus 文本指标 + 成本对账 |
| `backend/app/modules/platform/egress.py` + `platform/config_schema.py` | `EgressPolicy` 外发白名单闸门；`spaces.settings` JSON Schema |
| `backend/app/modules/knowledge/service.py` | `write_graph` 单一写入口 + 版本化幂等 + 图谱树/搜索 |
| `backend/app/modules/attempts/module.py`、`planning/module.py` | 事件订阅装配（`review.scheduled` 回写 / `attempt.recorded` 建复测） |
| `backend/tests/modules/test_event_wiring.py` / `test_attempts_http.py` / `test_read_questions.py` / `test_read_platform.py` / `test_security_egress.py` | 早期新增的 5 个回归文件（9 + 29 + 10 + 19 + 40 = **107 例**） |
| `backend/tests/modules/test_pg_negative.py` | PG 负例 7 例（无 `PG_TEST_URL` 时 skip，由 CI `pg-smoke` 执行） |
| `backend/app/modules/ingestion/worker.py` + `deploy/systemd/personal-ai-worker.service` | 解析轮询 worker（`--once` / `--interval`）；systemd 在树莓派常驻（active） |
| `.github/workflows/ci.yml` | backend（含许可证门禁）/ frontend / migration-smoke / pg-smoke / compose-lint |
| `docker-compose.yml` + `backend/Dockerfile` + `.dockerignore` | 四服务部署（postgres/redis/backend/backup，未实测） |
| `backend/app/modules/evaluation/` + `requirements-eval.txt` | 离线评估模块（CLI + `/run`），可选后端只探测不训练 |
| `backend/app/modules/knowledge/importers/` + `scripts/import_taxonomy.py` | taxonomy 导入器与薄入口（dry-run / mapping / 幂等） |
| `backend/offline/fsrs/` + `requirements-offline.txt` | FSRS 离线 PoC 与 torch 隔离清单 |
| `backend/app/adapters/redis_store.py` | `build_kv` 降级工厂 + kill-switch Redis 镜像 |
| `backend/app/adapters/parse/` | 配置驱动的云解析 HTTP 适配器（默认零请求） |
| `backend/app/adapters/llm_gateway.py` + `frontend/src/modules/settings/` | 模型发现 / 配置 API 与 `/settings` 页（Wave2 扩空间策略） |
| `frontend/src/modules/{assessment,graph,projects}/`、`kernel/offline/queue.ts`、`practice/{offline,photo}.ts` | assessment / graph / projects 页面、PWA 离线队列与拍题 |
| `docs/{INTEGRATIONS,DEPLOY_PI}.md` + `docs/runbooks/{backup-restore,observability}.md` | 集成总表、部署手册、备份恢复与可观测性 runbook |
| `docs/MODULE_GUIDE.md` | 加模块的完整指南与排错表 |
| `docs/VERIFICATION.md` | 本文件 |

---

## 9. 六项集成验收（本轮新增）

> 这些命令都在 `backend/` 下执行，**不需要**启动 uvicorn / Redis / PG / 任何外部供应商。
> 「状态」用本文顶部图例：✅ 已实现且离线可验、🟡 未在真实外部服务实测、
> 📋 需外部条件（真实数据 / 账号 / 许可证）、❌ 未实现。
> 每项的完整说明见 [`INTEGRATIONS.md`](INTEGRATIONS.md) 对应章节。

| # | 集成 | 验证命令（在 `backend/` 下） | 状态 | 真实缺口 |
|---|---|---|---|---|
| 1 | 离线评估（`evaluation`） | `uv run pytest tests/modules/test_evaluation.py -q`（37 例）；`uv run python -m app.modules.evaluation.cli --check-backends`；`uv run python -m app.modules.evaluation.cli --dataset tests/fixtures/eval_cold_start.json --models rule_beta,majority --out /tmp/eval-report.json` | ✅ 已实现 | 📋 需 ≥500 条真实作答才能出效果结论；pyBKT / py-irt / PyEdmine 未安装 → `skipped`；训练属 V2 |
| 2 | cn-math-taxonomy 导入 | `uv run pytest tests/modules/test_taxonomy_import.py -q`（30 例）；`uv run python -m app.modules.knowledge.importers.cli --path <file> --dry-run --stage-tag middle --subject math` | ✅ 导入器 + 版本化幂等 | 📋 无真实上游数据/版次；许可证未归档；先修边 10% 抽检未做；仓库只有手写 fixture |
| 3 | FSRS 离线 PoC | `uv run pytest tests/offline/test_fsrs_poc.py -q`（73 例）；`uv run python -m offline.fsrs.cli --check-isolation`；`uv run python -m offline.fsrs.cli --input <csv> --dry-run --out /tmp/fsrs-out` | ✅ PoC 可跑 | 🟡 `fsrs-optimizer` + torch 真实拟合、PG `\copy` 未实测；📋 `fsrs_params` 表/迁移、影子运行、复习量指标、许可证归档 |
| 4 | Redis + pgvector | `uv run pytest tests/modules/test_redis_vector.py -q`（28 例）；`uv run alembic heads`（= `005_wave2_modules`）；`uv run alembic upgrade head`（SQLite 下 003 no-op、004/005 建表） | 🟡 已接线 / 读路径已消费 | 🟡 真实 Redis 连接 / kill-switch 双写与多 worker 传播 / 连接池关闭；真实 PG 的 `\d+`、HNSW `EXPLAIN`、回填与索引体积（CI `pg-smoke` 已配置未跑） |
| 5 | 云解析适配器 | `uv run pytest tests/adapters/test_cloud_parse.py -q`（47 例，全 `MockTransport`）+ `test_ingestion_binary.py`（15 例）；检查 `parse_providers.*.enabled=false` / `live=false` 默认值 | ✅ 适配器 + 二进制上传 + 页面分类已实现（默认零请求） | 📋 未接真实供应商；`httpx` 仍在 dev 依赖组；ingestion 的 `retryable` 仍未消费；`poll` 拿不到最新配置 |
| 6 | AI 配置与模型发现 | `uv run pytest tests/modules/test_ai_config.py -q`（21 例）；`GET /api/v1/tutor/llm/models?force=true`；`GET /api/v1/tutor/llm/calls`（只读账单流水） | 🟡 接口 / 页面已实现 | 🟡 无真实网关：401/超时/模型列表/保存校验只有 MockTransport 用例；前端 `/settings` 已能构建 |

> 本轮补齐的只读接口（不属于上面 6 项，但属于同批交付）：
> `GET /api/v1/questions/{id}/versions`、`GET .../review-events`、
> `GET /api/v1/tutor/llm/calls`、`GET /api/v1/platform/pii/stats`，
> 以及 kill-switch 视图新增 `kv_backend`。回归见
> `tests/modules/test_read_questions.py`（10 例）与 `test_read_platform.py`（19 例）。

补充事实（2026-12-05 Wave2 实测，均可复跑；本文档同步只引用、已抽查）：

- `uv run pytest -q` → **1171 passed / 7 skipped**（1178 collected；15 个业务模块；
  `test_assessment.py` 35 例、`test_projects.py` 20、`test_memory.py` 18、`test_experiments.py` 9）；
- `uv run python -m scripts.check_boundaries` → `OK: 0 boundary violations (234 files checked)`，
  含 `migration-write-scope` + 6 条附录 D 规则；
- `uv run python -m scripts.verify --skip-pytest` → 4 步 PASS，**15 个模块**、**61 张表**、234 文件；
- `uv run alembic heads` → `005_wave2_modules`（唯一 head）；
- `uv run python -m scripts.license_check` → `PASS: all licenses within allowlist`（默认 22 个直接依赖）；
- `uv run python -m app.modules.evaluation.cli --check-backends` → 三个可选后端 `available=false`；
- 六项集成专项测试共 **236 条**（37 + 30 + 73 + 28 + 47 + 21，数字未变）；
- OpenAPI → **162 条路径 / 192 个操作**；
- 前端 `pnpm typecheck` + `build` → **176 modules**，JS 621.50 kB / gzip 184.96 kB，CSS 87.73 kB；
- 部署：上一版仍在树莓派 `192.168.4.1:8084` / `127.0.0.1:8000` / `personal-ai-worker` active；
  **本版（176 modules / head 005 / 备份 timer）已部署上线**，回滚锚点见 `DEPLOY_PI.md`。

---

## 10. Wave2 能力验收（2026-12-05）

> 这一节只记录**本轮新增能力的可执行验收行**；它不改变 §1–§5 中依赖真实数据的 ❌/🟡，
> 也不把「有单测」写成「已通过项目书验收」。测试数均为 `pytest --collect-only` 实测。

| # | 能力 | 验证命令（在 `backend/` 下） | 状态 | 证据 / 未达成 |
|---:|---|---|---|---|
| 1 | 二进制解析链路（PDF/PNG/JPEG → 对象存储 → `page_type`） | `uv run pytest tests/modules/test_ingestion_binary.py -q`（15 例） | ✅ 已落地 | 20 MB 上限、MIME 白名单、四类 `page_type`、对象存储；真实供应商仍 `enabled=false` |
| 2 | 解析失败 → 待确认队列 | 同 1；`GET /api/v1/ingestion/pending`；`uv run pytest tests/modules/test_platform_ops.py -q` | ✅ 已落地 | 3 类终态建 `parse_failure` 单、`dedupe_key` 幂等；前端纠错界面未做 |
| 3 | 错题自动收录 / E4–E5 销号 / 统计 | `uv run pytest tests/modules/test_wrongbook_sell.py -q`（25 例）；`GET /api/v1/questions/wrongbook/stats` | ✅ 已落地 | 订阅 `attempt.recorded`、`wrongbook.sold`、唯一约束幂等；无真实用户曲线 |
| 4 | 练习页接调度 | `cd frontend && pnpm typecheck`；`GET /api/v1/planning/due`、`POST /api/v1/planning/selection/next` | ✅ 已落地 | 练习页按「到期复习 → AQSE 新题 → 兜底」选题；无浏览器 E2E |
| 5 | AQSE 8 维 + 6 类 profile + 冷却 | `uv run pytest tests/modules/test_aqse.py -q`（20 例） | ✅ 已落地 | 8 维权重配置化、默认仍等价 4 维；6 profile（new/review/ability/exam_prep/retest/diagnosis）；冷却记账在 selector |
| 6 | 负荷保护 / 再协商 / 督促 | `uv run pytest tests/modules/test_load.py -q`（18 例）；`GET /api/v1/planning/load/status`；`POST /planning/tasks/{id}/renegotiate` | ✅ 已落地 | 三选项再协商、`nudge` 事件、`goals.usage` 空间用途轴 |
| 7 | Workflow resume + Auditor + token 预算 | `uv run pytest tests/modules/test_workflow.py tests/modules/test_platform_ops.py -q` | ✅ 已落地 | `POST /workflows/{id}/resume` 幂等重放已完成步、`Auditor` 6 类确定性规则、`budget_max_tokens`；工具目录仍 3 个 |
| 8 | 可观测性 + 备份/恢复 + 成本对账 | `GET /api/v1/platform/metrics`；`uv run python -m scripts.backup run/list/verify`；`GET /api/v1/platform/cost/reconcile`；`tests/modules/test_platform_ops.py`（33 例） | ✅ 离线可验 / 🟡 线上待核对 | Prometheus 文本指标、备份状态指标、14 份轮转、恢复 dry-run、成本逐 `cost_class` 差；备份 timer 随本版上线 |
| 9 | PG compose + CI pg-smoke | `docker compose config`（需 Docker）；CI `pg-smoke` job | 🟡 已配置未跑 | 真 pgvector/pg16 + 3 条负例；本机无 Docker、GitHub 未跑 |
| 10 | 许可证门禁 + 6 条附录 D 规则 | `uv run python -m scripts.license_check`；`uv run python -m scripts.check_boundaries` | ✅ 已落地 | 默认 22 个直接依赖通过；可选依赖 `--include-optional` 仍红；6 条规则各有用例（`test_boundaries.py` 21 例） |
| 11 | 变式题 / 相似题 / pgvector 读路径 / `retrieval_metrics` | `uv run pytest tests/modules/test_variant_vector.py -q`（19 例）；`POST /api/v1/ingestion/retrieval/search`；`GET .../retrieval/metrics` | ✅ 已落地 / 🟡 未上真 PG | 相似题确定性排序、变式题 `degraded` 兜底、RRF 混合检索、PG `embedding_vec <=>` 回落 JSONB |
| 12 | assessment 三表 + 7 路由 | `uv run pytest tests/modules/test_assessment.py -q`（30 例） | ✅ 已落地 | 创建/列表/详情/开始/作答/交卷/报告；自动判分客观题、能力结果落 `capability_results` |
| 13 | 新模块 projects / memory / experiments | `uv run pytest tests/modules/test_projects.py tests/modules/test_memory.py tests/modules/test_experiments.py -q`（20 + 18 + 9） | ✅ 已落地 | 项目/里程碑、记忆断言/来源/归档、实验生命周期 + 确定性分臂 |
| 14 | 题型验证器 / UQFP / 图谱树 / 搜索 | `uv run pytest tests/modules/test_validators_graph.py tests/modules/test_knowledge.py -q`（18 + 19 例） | ✅ 已落地 | 6 类题型验证器（数学/单选/多选/文本/归一化/人工）、UQFP 4 新列、`/knowledge/graph/{tree,search,stats}`、边权与导入 |
| 15 | 前端新页面 / PWA / 空间策略 | `cd frontend && pnpm typecheck && pnpm run build` | ✅ 构建通过 / 🟡 无 E2E | assessment / graph / projects 页面，`/settings` 空间策略，IndexedDB 离线队列，拍照上传（≤20 MB） |