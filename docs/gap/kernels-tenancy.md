# 共享内核 / 多账号空间 / 技术架构 —— 项目书 vs 实现 差距分析

> 对照范围：项目书 v2.4 **第七部分（7.0–7.8，行 1134–2043）**、**第八部分（8.1–8.8，行 2044–2614）**、**第十二部分（12.1–12.4，行 2698–2891）**，附录 D 调用禁区清单（行 3661–3696）。
> 代码范围：`backend/app/kernel/**`、`backend/app/modules/{platform,tutor,ingestion,identity,questions,knowledge}/**`、`backend/app/adapters/**`、`backend/migrations/**`、`backend/alembic/**`、`backend/scripts/**`、`.github/workflows/**`。
> 既有记录：`docs/CONTRACTS.md`、`docs/audits/{deadcode,backend-core,integrations-runtime}.md` 仅作线索；**本文所有结论均以当前代码为准**，与审计文档冲突处在 §8.1 逐条标注（审计已过期 2 处）。
> 生成时间：2026-12-05。本文件不改动任何代码。

---

## 0. 统计口径

| 记号 | 含义 |
|---|---|
| ✅ | 已实现且与项目书语义一致（含「实现更严格」的情况） |
| 🟡 | 部分实现：有骨架/有等价替代，但字段、状态、边界或链路有实质偏差 |
| ❌ | 缺失：V1 范围内应有，代码中不存在或明确拒绝执行 |
| 👻 | 幽灵：只在项目书/文档/表结构出现，运行期零引用或永不写入 |
| ⚠️ | 待确认：项目书自相矛盾，或需要产品/合规决策才能判定 |
| ⏭ | V1 之外（项目书自己标注 V2/V3），不计入 V1 缺口 |

工作量口径：`S ≤ 0.5 人日`、`M 1–2 人日`、`L 3–5 人日`、`XL ≥ 8 人日`（含联调与测试，不含前端）。

---

## 1. 汇总统计

**明细行总数 160 行**（K-01…K-86、T-01…T-52、A-01…A-22），逐行按代码核对。

| 类别 | 计数 | 占比 |
|---|---:|---:|
| ✅ 已实现且语义一致 | **74** | 46.3% |
| 🟡 部分实现（骨架在、边界/字段/链路有实质偏差） | **51** | 31.9% |
| ❌ 缺失（V1 应有，代码不存在或明确拒绝） | **30** | 18.8% |
| 👻 幽灵（只在文档/表结构出现，运行期零引用） | **3** | 1.9% |
| ⚠️ 待确认（项目书自相矛盾，需裁定） | **2** | 1.3% |
| **合计** | **160** | 100% |

- **V1 缺口数 = 86**（🟡51 + ❌30 + 👻3 + ⚠️2），占 53.8%。
- **V1 之外（⏭，不计入缺口）**：2 个数据域表（`projects/project_milestones` 标 V2、`strategy_experiments` 标 V3，见 §4.1）+ 7.8 的 LangGraph 迁移等 V2 条款。
- 按严重度折算到工作量：**XL 3 项 / L 15 项 / M 39 项 / S 36 项**。

### 1.0 工作量与人日

| 工作量 | 项数 | 单价（人日） | 小计 |
|---|---:|---:|---:|
| S | 36 | 0.5 | 18.0 |
| M | 39 | 1.5 | 58.5 |
| L | 15 | 4.0 | 60.0 |
| XL | 3 | 10.0 | 30.0 |
| **合计** | **93**（其余 67 行为 ✅ 且无需后续工作） | — | **≈166.5 人日** |

> 区间估算：**120–207 人日**（S 0.3–0.5、M 1–2、L 3–5、XL 8–12）。
> 不含：前端改造、供应商合同/留存条款谈判、cn-math-taxonomy 数据许可书面确认、真实 PG 环境的 DBA 工作量。

### 1.1 按章节的缺口分布

| 章节 | 明细行 | ✅ | 🟡 | ❌ | 👻 | ⚠️ | **缺口** | 关键结论 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 7.0 单一实现与禁区门禁 | 4 | 1 | 2 | 0 | 1 | 0 | **3** | 单例架构成立；门禁只覆盖 6/29，`app/agents/` 规则空转 |
| 7.1 LLMClient | 14 | 9 | 3 | 2 | 0 | 0 | **5** | 熔断/缓存/PII/成本最扎实；缺 embedding 缓存与日志分区 |
| 7.2 DocumentPipeline | 20 | 5 | 8 | 6 | 0 | 1 | **15** | **全篇最大缺口**：二进制不可解析、4 个钩子缺 3 个、失败不进队列 |
| 7.3 RetrievalService | 10 | 4 | 2 | 4 | 0 | 0 | **6** | 三路+RRF 有；无题目检索/相似题/rerank/metrics |
| 7.4 EvidenceEventStore | 9 | 7 | 2 | 0 | 0 | 0 | **2** | 防呆校验与并发幂等最完整，只差契约方法 |
| 7.5 SchedulerKernel | 6 | 4 | 2 | 0 | 0 | 0 | **2** | 单实现 + FSRS 隔离达标；缺 boost 方法 |
| 7.6 EvaluationRunner | 8 | 4 | 3 | 0 | 0 | 1 | **4** | 指标齐全；`shadow_compare` 明确不做 |
| 7.7 ConfigRegistry | 6 | 3 | 2 | 1 | 0 | 0 | **3** | 热更/回滚在；缺 JSON Schema、多 worker 版本源 |
| 7.8 WorkflowRunner + ToolExecutor | 9 | 6 | 1 | 2 | 0 | 0 | **3** | 闸门强、编排无 |
| **第七部分小计** | **86** | **43** | **25** | **15** | **1** | **2** | **43** | |
| 8.1 三种归属 | 6 | 0 | 3 | 2 | 1 | 0 | **6** | 学段无 CHECK、mixed 不可用、监护人确认是死列 |
| 8.2 隔离与纵深约束 | 8 | 4 | 3 | 1 | 0 | 0 | **4** | 触发器/复合外键都在（PG 下）；迁移 CI 门禁不存在 |
| 8.3 三层题库与审核 | 12 | 4 | 6 | 2 | 0 | 0 | **8** | 发布链路对；字段、C 级门槛、近重复、发布角色缺 |
| 8.4 两层图谱与 taxonomy | 5 | 2 | 2 | 1 | 0 | 0 | **3** | 图谱与导入可用；抽检与版本回溯无证据链 |
| 8.5 学段差异下沉 JSONB | 4 | 4 | 0 | 0 | 0 | 0 | **0** | 本节最完整 |
| 8.6 认证/邀请/切换 | 6 | 5 | 1 | 0 | 0 | 0 | **1** | 邀请形态与项目书不同；无 suspended |
| 8.7 待确认队列 | 5 | 0 | 4 | 1 | 0 | 0 | **5** | 单队列、无过期、类型不全 |
| 8.8 账号级画像与继承 | 6 | 2 | 2 | 2 | 0 | 0 | **4** | 账号级画像对；跨学段继承为空 |
| **第八部分小计** | **52** | **21** | **21** | **9** | **1** | **0** | **31** | |
| 12.1 技术路线 | 7 | 3 | 2 | 2 | 0 | 0 | **4** | 无 Redis 必选落地、无对象存储 |
| 12.2 可插拔与热更新 | 3 | 2 | 1 | 0 | 0 | 0 | **1** | 五引擎 4/5 有契约 |
| 12.3 逻辑数据域与防呆 | 3 | 1 | 1 | 1 | 0 | 0 | **2** | 缺 `user_memory_facts` |
| 12.4 数据治理 | 9 | 4 | 1 | 3 | 1 | 0 | **5** | 脱敏/白名单强；留存/导出/未成年人空 |
| **第十二部分小计** | **22** | **10** | **5** | **6** | **1** | **0** | **12** | |
| **全篇合计** | **160** | **74** | **51** | **30** | **3** | **2** | **86** | |

### 1.2 V1 缺口总量与人日

- **V1 缺口总计 86 项**：XL 3 / L 15 / M 39 / S 36（另有 7 项估算标在 ✅ 行上，属「已达标但有后续增强」，例如 K-51 的事件补偿、K-80 的 Redis 镜像）。
- **粗估 166.5 人日**（区间 120–207），其中：
  - 三个 XL（二进制解析链路、WorkflowRunner/agents、对象存储+检索二阶段）合计约 30 人日，但依赖关系决定它们必须**串行**，实际日历工期 ≥ 3 周；
  - 7.2 + 7.3 两个「数据入口」合计约 55 人日（≈ 总数的三分之一），与「先解锁主链路」的修复顺序一致（§8.3）。
- **每章缺口密度**：7.2 = 75%、8.7 = 100%、8.1 = 100%、12.4 = 56%，是四个最该先开专题的章节。

> 说明：人日为**后端 + 迁移 + 测试**的粗估，不含前端与采购/合规流程（如供应商留存条款、cn-math-taxonomy 数据许可书面确认）。真正压在关键路径上的是 §2 的 Top 10。

---

## 2. Top 10 缺口（按「阻断 V1 验收」排序）

| # | 缺口 | 违反条款 | 影响（可验收口径） | 工作量 |
|---|---|---|---|---|
| 1 | **二进制资料（PDF/试卷扫描/错题照片）根本无法解析**：外部通道只接受可脱敏文本，二进制一律 `binary_source_unsupported` / `binary_egress_unsupported` 失败 | 7.2〔1413–1435〕、12.1〔2728〕 | 「拍照拍题 / 试卷入库 / 错题本」三条主链路 0 可用；16.1 溯源验收无法开始 | XL |
| 2 | **DocumentPipeline 四个钩子只落地 1 个**：钩子 A（space 题库）、C（个人错题）、D（贡献）全缺，B 只到 chunks、无图谱匹配 | 7.2〔1424–1427〕 | 解析产物进不了题库，`questions` 与 `ingestion` 之间没有生产链路；8.3 贡献流只能手工建题 | L |
| 3 | **RetrievalService 只覆盖 `knowledge_chunks`**：无题目检索、无 `personal_notes`、无相似题/变式题、无 rerank、无 `retrieval_metrics` | 7.3〔1585–1636〕、8.3〔2365–2395〕 | 「变式题找同考点不同情境题」「相似题」不存在；16.3 检索成本无法度量 | L |
| 4 | **WorkflowRunner 与 `app/agents/` 完全不存在** | 7.8〔1895–1918〕、附录 D 第 7 条 | 7.8 只剩 ToolExecutor 一个闸门，没有编排/审批中断；CI 的 `app/agents/` 禁写 SQL 规则**空转通过** | XL |
| 5 | **解析失败终态不进待确认队列**：SLA 超时/重试耗尽只把任务置 `failed`，无 `pending_confirmations`、无通知 | 7.2〔1482〕、8.7 | 用户永远看不到「解析失败请人工纠错」，L3 人工通道断链 | M |
| 6 | **PII 明文映射只在进程内存**：`pii_mappings` 只存 hash，`restore()` 依赖 `_plaintext_by_placeholder`，且只识别 EMAIL/身份证/手机/姓名 | 7.2〔1530–1534〕、12.4〔2868–2869〕 | 重启或换 worker 后占位符还原失败 → `[[PHONE_1]]` 直接进 `knowledge_chunks`；学号/学校/准考证号外泄 | L |
| 7 | **无对象存储抽象 + 迁移 CI 无 `data_scope` 门禁 + 附录 D 未进 CI** | 12.1〔2728〕、8.2〔2200–2207〕、附录 D | 原始文件只有 `storage_uri` 字符串；「隔离键门禁」只有文档约定，无法自动拦截错误迁移 | L |
| 8 | **Redis / 任务队列 / 多 worker 全部未落地**（当前 SQLite 单进程 + BackgroundTasks + 进程内 EventBus） | 12.1〔2726、2741–2745〕 | 熔断态重启清零、kill switch 无跨进程镜像、E3 复测入队与 `attempt.recorded` 同进程（进程重启即丢） | L |
| 9 | **8.3 题目模型与审核链偏差**：`questions` 无 `source_type/visibility/review_status/content_hash`；`question_contributions` 缺 `pii_scrubbed/duplicate_of/quality_grade`；审核只有 approve/reject/edit；C 级可发布；近重复检测恒空 | 8.3〔2226–2356〕 | 「公共题只能经唯一管理员审核发布」缺少数据库级闭环；C 级题可能被用于正式测评 | L |
| 10 | **学段与跨学段继承**：`spaces.stage_tag` 无六值 CHECK；`mixed` 无 `active_stage_tag`（该学段下公共题检索直接抛错）；`canonical_concept_id` 永远 NULL | 8.1〔2081、2114–2118〕、8.8〔2599–2604〕 | mixed space 无法用公共题库；8.8 的「选择性继承」只有列没有逻辑 | M |

---

## 3. 运维 / 部署差距（单列）

### 3.1 当前实际部署形态（有据）

| 项 | 现状 | 证据 |
|---|---|---|
| 主库 | **SQLite 文件** `sqlite+aiosqlite:///./dev.db` | `.env.example:24`；`backend/app/kernel/config/settings.py`（`database_url` 默认） |
| 进程模型 | 单 uvicorn 进程、无 `--workers`、无独立 worker 常驻 | `Makefile:83-84`（`uvicorn app.main:app --reload`）；`docker-compose.yml` 只有 `backend` 一个应用容器 |
| 异步任务 | FastAPI `BackgroundTasks` + `parse_tasks` 表；`worker.py` 为**手工 CLI**（`--once/--interval`），compose 未编排 | `ingestion/api.py:271,345`；`ingestion/worker.py:211-226`；`docker-compose.yml:19-117` |
| Redis | 默认空（`APP_REDIS_URL=`）→ `InMemoryKV`、熔断态进程内 | `.env.example:30`；`adapters/redis_store.py`（`build_kv` 降级）；`tutor/circuit.py:240-250` |
| 事件总线 | 进程内 `EventBus`（E3 复测、状态更新订阅全在同进程） | `kernel/events.py`；`planning/module.py:163-177` |
| 对象/文件存储 | 无抽象层：只有 `source_documents.storage_uri` 字符串 + 文本内容塞 `metadata["text"]` | `ingestion/models.py:66`；`ingestion/pipeline.py:284-291` |
| 定时作业 | 无调度器（月度成本聚合、周报、SLA 巡检、留存归档均无常驻触发） | 全仓无 APScheduler/cron/ARQ worker 注册 |
| 迁移 | Alembic 3 个 revision，CI 做 SQLite upgrade/downgrade + `alembic check` 漂移检测 | `alembic/versions/*`；`.github/workflows/ci.yml:111-182` |
| PostgreSQL 专属对象 | 002/003/004/005/006 在 SQLite 下**整段 no-op**，从未在真实 PG 上执行过 | `backend/migrations/README.md:38-53`（自认「本机没有 Docker，未在真实 PostgreSQL 上执行过」） |

### 3.2 与 12.1 的差异

| 12.1 要求 | 差距 | 判定 |
|---|---|---|
| PostgreSQL 主库〔2722〕 | 默认 SQLite；PG 路径的触发器/复合外键/分区从未在真库验证 | 🟡 结构已写、未验证 |
| pgvector `halfvec` + HNSW `m=16/ef_construction=128`〔2723–2724〕 | V1 向量检索是 JSONB + Python 余弦全表扫描；`embedding_vec` 列与 HNSW 索引只在 alembic 003 里建了空壳 | 🟡 有意延期，但**7.3 的「HNSW/iterative scan」验收项当前不可达** |
| pg_trgm 全文检索〔2725〕 | 建了 3 个 trigram 索引（`006_indexes.sql:34-47`），但检索用 `ILIKE` 且按 `created_at` 排序，**不做相似度排序**，索引只起过滤作用 | 🟡 |
| Redis（V1 必选）：ARQ + 熔断态 + kill switch 镜像 + 配置版本缓存〔2726–2727〕 | 四项中只有「熔断态 + ks 镜像」有可选实现；**ARQ 不存在，配置版本缓存不存在**（`ConfigRegistry` 版本源默认是进程内自增） | ❌ |
| 对象存储（本地/S3 兼容抽象）〔2728〕 | 无 | ❌ |
| 异步任务：BackgroundTasks + DB 任务表，量大后接 ARQ〔2741–2745〕 | 前半达标（DB 是唯一事实源），ARQ 未接 | ✅ / ⏭ |

### 3.3 V1 可接受的临时方案（建议写进验收豁免）

1. **SQLite 单机**：只要 `-- data_scope` 门禁与触发器在 PG 上跑通一次即可；SQLite 路径继续作为测试/演示库，但验收时需注明「隔离由应用层保证」。
2. **单 worker + BackgroundTasks**：解析量 < 50 份/日时可接受；前提是把 §3.4 的「worker 常驻」补上，否则「HTTP 提交后无人推进」。
3. **进程内事件总线**：E3 → 复测入队可接受，但必须补一条**补偿扫描**（见 3.4 第 4 条），否则事件丢失后无自愈。
4. **无 Redis**：熔断态重启清零、kill switch 跨进程不生效可接受，条件是**单实例部署且文档明示**（当前 `circuit.py:17-21` 已注明，属诚实标注）。
5. **JSONB 向量 + Python 余弦**：知识库 < 5 万 chunk 时可接受；超过即必须切 pgvector（`003_pgvector_embedding_vec.py` 的回填 SQL 已备好）。

### 3.4 必须补的项（V1 上线前，最小集合）

| # | 必须补 | 理由 | 落点 | 量 |
|---|---|---|---|---|
| 1 | **worker 常驻进程**（compose 增加 `worker` 服务或 systemd unit，`--with-services --interval 5`） | 现在只有人跑 CLI，生产没有东西推进 `parse_tasks` | `docker-compose.yml` 新增 `worker` 服务；`ingestion/worker.py` 增加健康/心跳 | S |
| 2 | **迁移 CI 门禁**：核心表 UPDATE/DELETE 必须带 `space_id`/`user_id`，迁移脚本必须写 `-- data_scope: account\|space\|stage_public\|global`，由脚本解析并校验 | 8.2〔2200–2207〕明确要求，现在只有 `migrations/README.md` 的一句约定 | `backend/scripts/check_migrations.py` + `ci.yml` 新 step | M |
| 3 | **对象存储抽象**（`StorageBackend`：`LocalFS` / `S3`）+ 上传即落盘、解析只读 URI | 7.2 二进制链路与 12.4「原文件保留/导出」都以它为前提 | `app/adapters/storage/` + `source_documents.storage_uri` 语义化 | L |
| 4 | **补偿扫描（reconcile）**：`polling → age > SLA` 的任务转入 `pending_confirmations` 并置终态；事件丢失时由此兜底 | 7.2〔1482、1489–1490〕要求 `ReconcileWorker`，且弥补进程内事件总线 | `ingestion/worker.py` 新增 `--reconcile` 或独立脚本 | M |
| 5 | **附录 D 逐条 CI 检查**（至少：`app/agents/` 写 SQL、`questions` 直查、缓存 key、`pii_scrubbed`、kill switch 直读、`torch` 不在生产依赖、迁移 data_scope） | 7.0〔1141–1158〕+ 附录 D 共 29 项，现只覆盖 6 项 | `scripts/check_boundaries.py` 扩规则 + `ci.yml` | M |
| 6 | **PG 真库冒烟**（compose + `pgvector/pgvector:pg16` 跑一次 upgrade head，跑负例：非成员写事件、删公共题） | 002–006 从未在真库执行，触发器是否可编译未知 | `ci.yml`（service container）或 `docs/VERIFICATION.md` 手工记录 | M |

---

## 4. 数据模型核查

### 4.1 12.3 十七个数据域 → 实际表

| # | 12.3 数据域 | 项目书要求的表 | 代码中的表（`__tablename__`） | 状态 |
|---|---|---|---|---|
| 1 | 用户与空间 | `users` `spaces` `space_memberships` | 同名 ✔（+ `space_invitations` `refresh_tokens`） | ✅ |
| 2 | 学习空间 | `learning_spaces` | `learning_spaces` ✔ | ✅ |
| 3 | 目标与计划 | `goals` `plans` `tasks` `capacity_ledger` | 四表同名 ✔；`capacity_ledger` 账号级（`planning/models.py:139`）与「账号日账本」一致 | ✅ |
| 4 | 题库与特征 | `questions` `user_question_set_items` `question_contributions` `question_review_events` `question_profiles_uqfp` `question_versions` | 六表同名 ✔（字段偏差见 4.2） | 🟡 |
| 5 | 知识图谱 | `knowledge_nodes` `knowledge_edges` `space_graph_overrides` | 三表同名 ✔ | ✅ |
| 6 | 能力图谱 | `capability_dimensions` `question_capability_links` | 同名 ✔ | ✅ |
| 7 | 作答与学习事件 | `attempt_events` | 同名 ✔ | ✅ |
| 8 | 个人认知状态 | `user_knowledge_states` `user_capability_states` | 同名 ✔（后者 V1 空表） | ✅ |
| 9 | 个人知识库 | `source_documents` `knowledge_chunks` | 同名 ✔（+ `pii_scrub_logs`） | ✅ |
| 10 | AI 记忆 | `user_memory_facts` | **不存在**（全仓 0 命中） | ❌ 缺表 |
| 11 | Agent 任务/审计/成本 | `agent_tasks` `llm_call_logs` `parse_tasks` `space_cost_monthly` | 四表同名 ✔ | ✅ |
| 12 | 成长分析快照 | `growth_snapshots` | 同名 ✔，但 `rebuild` 恒 `not_implemented`（`platform/growth.py:63-73`） | 🟡 |
| 13 | 学习策略实验 | `strategy_experiments`（V3） | 同名 ✔（占位） | ⏭ |
| 14 | 项目与实践 | `projects` `project_milestones`（V2） | **不存在** | ⏭（V2） |
| 15 | 待确认队列 | `pending_confirmations` | 同名 ✔（字段不全，见 8.7） | 🟡 |
| 16 | LLM 配置 | `space_llm_config` | 同名 ✔（主键/维度不符，见 K-13） | 🟡 |
| 17 | 配置中心 | `config_registry` `config_versions` | 同名 ✔（+ `tool_policies` `audit_logs` `pii_mappings`） | ✅ |

### 4.2 只存在于文档/表格的「幽灵表」与幽灵字段

| 幽灵项 | 出现在 | 代码事实 | 后果 |
|---|---|---|---|
| `user_memory_facts` | 12.3 第 10 域〔2784〕 | 0 命中 | 8.x 无 AI 记忆；「Agent 记住学习者」能力不存在 |
| `projects` / `project_milestones` | 12.3 第 14 域〔2788〕 | 0 命中 | V2 项目制学习无表（项目书标注 V2，可接受） |
| `retrieval_metrics` | 7.3〔1634–1636〕 | 0 命中；`ingestion/README.md:120` 自认「检索成本暂由调用方」 | 检索成本无法归因 |
| `embedding_cache` | 7.1〔1369〕、7.2〔1565〕 | 0 命中 | 同一教材重复导入重复付费（项目书称「省钱关键」） |
| `knowledge_chunks.embedding_dim` | 7.1〔1366–1367〕 | 无此列（`ingestion/models.py:149-188`） | 向量维度「建表即锁死」无载体 |
| `spaces.invite_code` | 8.1〔2083〕 | 无此列；改用 `space_invitations.token_hash` | 语义可达，但「邀请码」产品形态变了（🟡） |
| `pii_mapping(doc_id, token, plaintext_enc)` | 7.2〔1531–1532〕、12.4〔2868〕 | 实现为 `pii_mappings(entity_hash, placeholder)`，**无 plaintext_enc** | 跨进程还原失败（见 K-29） |
| `space_memberships.guardian_consent_at` | 8.1〔2094〕、12.4〔2876〕 | 列存在（`identity/models.py:145`），零读取 | 未成年人保护三规则全部失效（A-21） |
| `user_knowledge_states.canonical_concept_id` | 8.8〔2599〕 | 列存在，写入恒 `None`（`docs/audits/README.md:92` 亦确认） | 跨学段继承无入口（T-49） |
| `questions.content_hash` | 8.3〔2237〕 | 无此列 | 近重复/精确去重无键（T-24） |
| `questions.source_type / visibility / review_status / content_json` | 8.3〔2228–2241〕 | 实现用 `scope / status / stem+answer+solution_steps…`（`questions/models.py:86-170`） | 与项目书 DDL 不可逐字对齐；`004`/`005` 触发器按实现列名改写 |
| `agent_tasks.requester/target/action/input_refs/context_refs/permissions/budget/evidence/confidence/next_actions/output_ref` | 7.8〔1996–2029〕 | 实现只有 `intent/tool_name/input_redacted/output_redacted/prompt_redacted/response_redacted/result/…` | 审计三件套在，其余字段缺失（🟡） |

### 4.3 8.3 `questions` 字段与审核链路差异（逐列）

| 项目书字段〔2226–2250〕 | 实现列（`questions/models.py`） | 状态 |
|---|---|---|
| `source_type IN ('public','space')` | `scope IN ('public','space','personal')` | 🟡 多出个人题一类（合理，但口径不同） |
| `stage_tag` + 五值 CHECK | `stage_tag String(32)`，无 CHECK | ❌ |
| `space_id`（public 必须 NULL） | 有列；CHECK 只写 `scope<>'public' OR space_id IS NULL` | ✅ |
| `visibility IN ('space','private')` | 无；私有用 `scope='personal'` | 🟡 |
| `owner_user_id` + `private 必填` 约束 | 有列 + `scope='personal' → owner_user_id NOT NULL` CHECK | ✅ |
| `quality_grade IN ('A','B','C')` | 有列 + CHECK | ✅ |
| `review_status IN ('draft','pending','approved','rejected','withdrawn')` | `status IN ('draft','pending','published','rejected','archived')` | 🟡 命名与值域不同（无 withdrawn） |
| `content_json JSONB` | 拆成 `stem/options/answer/solution_steps/error_taxonomy/knowledge_point_ids` | 🟡 更结构化，但项目书 DDL 与前端契约需同步改口径 |
| `content_hash NOT NULL` | 无 | ❌ |
| `source_ref JSONB` / `schema_version` | 有 | ✅ |
| `UNIQUE (question_id, stage_tag)` | `UniqueConstraint("id","stage_tag")` | ✅ |
| `idx_public_questions_stage`（partial，approved） | 仅有 `ix_questions_stage_quality`（非 partial） | 🟡 |
| `user_question_set_items` PK `(user_id,question_id,set_kind)`；`set_kind ∈ favorite/wrong_book/note` | PK 为 `id`；`UniqueConstraint(user_id,question_id,kind)`；`kind ∈ wrong/favorite/note` | 🟡 `wrong` vs `wrong_book` 值不一致 |
| 删除 `shared_to_space` | 已无此列 | ✅ |
| `question_contributions(sanitized_content,pii_scrubbed,quality_grade,duplicate_of,status 五态,reviewed_by,reviewed_at,review_note)` | 只有 `target_stage_tag/status 三态/submit_note/ai_preprocess/published_question_id` | 🟡 6 列缺失 |
| `question_review_events(action IN edit/approve/return/reject/withdraw/unpublish)` | CHECK 只允许 `approve/reject/edit` | 🟡 |
| 发布 → 新建公共题独立 `question_id`，回写 `published_question_id` | 已实现（`questions/service.py:1336-1375`：新 `uuid4()` + `parent_question_id`） | ✅ |
| `pii_scrubbed=TRUE` 才能跨账号发布 | 已实现（`_review_approve:1303-1309` 校验 `ai_preprocess.pii_scrubbed`） | ✅ |
| C 级不得发布为正式测评公共题 | **无校验**：`derive_quality_grade` 可返回 C，`_review_approve` 不拦 | ❌ |
| 近重复检测（哈希 + 同 stage/知识点语义） | `_preprocess_contribution` 中 `duplicate_candidates: []` 恒空（`service.py:1222`） | ❌ |
| 独立发布角色 + `SECURITY DEFINER` 函数 | 只有 `005` 触发器 + `app.allow_public_question_admin` GUC 逃生阀 | 🟡 |
| 公共题写入门禁（服务层） | `_assert_can_edit` 仅平台管理员（`service.py:860-877`） | ✅ |

---

## 5. 明细表 · 第七部分（共享内核）

### 5.1 7.0 单一实现与禁区门禁〔1139–1158〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-01 | 7.0〔1136–1137〕 | 七个能力为单例服务，模块只调不自行实现 | `kernel/context.py:27-47`（重复注册抛 `ServiceAlreadyRegistered`）；各 `module.py` 注册契约 | ✅ | — | — | — |
| K-02 | 附录 D〔3661–3696〕 | 29 条禁区进 Code Review/CI，零命中 | `scripts/check_boundaries.py:434-441` 共 6 条规则（vendor SDK / 本地 AI / 跨模块内部导入 / 学段供应商分支 / agents 写 SQL / 直写 attempt_events） | 🟡 | 覆盖 6/29；缺：questions 直查、`ORDER BY embedding <=>`、缓存 key、`pii_scrubbed` 断言、`max_cost_per_call`、kill switch 直读、迁移 data_scope、torch、PoC 进链路、魔法数字、mastery_level 唯一产出 | `scripts/check_boundaries.py` 扩规则 | M |
| K-03 | 附录 D 第 7 条〔3669〕 | `app/agents/` 下 grep INSERT/UPDATE/DELETE 零命中 | **无 `app/agents/` 目录**，`AgentRawSqlRule`（`check_boundaries.py:381-403`）永不触发 | 👻 | 规则空转；「Agent 写操作必经 ToolExecutor」没有被任何代码验证过 | 与 K-78 一起处理（先有 agents，门禁才有意义） | S |
| K-04 | 7.0 + 附录 D | 门禁进 CI 且阻断合并 | `.github/workflows/ci.yml:56-63` 只跑 pytest + boundaries + compileall | 🟡 | 无附录 D 专项 job；`boundaries` 通过即代表「禁区已守」是过度声明 | `ci.yml` 新增附录 D step | S |

### 5.2 7.1 LLMClient〔1160–1386〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-05 | 7.1〔1189–1229〕 | `chat/embed` 签名 + `LLMResponse` 11 字段（含 `provider/cost_credits/fallback_from`） | `kernel/contracts/llm.py:46-93` 字段完全一致 | ✅ | — | — | — |
| K-06 | 7.1〔1236–1258〕 | 供应商级熔断：连 3 次失败或 5 分钟窗口（样本≥20、失败率≥50%）→ Open 30 分钟 → HalfOpen 探 1 次 → 失败 60 分钟起指数退避到 4h | `tutor/circuit.py:254-434` 阈值/状态机逐条一致；`states()` 供 `/llm/health` | ✅ | — | — | — |
| K-07 | 7.1〔1249–1250〕 | 熔断态进程内 + Redis 双写，重启不清零 | `circuit.py:160-250`（有 `RedisCircuitStore` + `build_circuit_store`），但默认 `APP_REDIS_URL=''` → `MemoryCircuitStore` | 🟡 | 默认部署重启清零；多 worker 不共享（当前单 worker，风险被掩盖） | 部署侧补 Redis（§3.4） | S |
| K-08 | 7.1〔1251–1252、1348〕 | 全部 provider Open → 不重试，友好失败 | `tutor/llm_client.py:452-488`（`llm_unavailable` + 落 `llm_call_logs`） | ✅ | — | — | — |
| K-09 | 7.1〔1255–1257〕 | 只换 provider 不改语义；降级必填 `fallback_from` 并在前端提示 | `llm_client.py:854-865`（`budget_degraded` / `provider_fallback`）；`_candidates:831-852` | ✅ | — | — | — |
| K-10 | 7.1〔1322–1336〕 | 确定性任务精确缓存；导师/解析/报告禁缓存；key 三元组含 `space_id + prompt_hash + prompt_version`；语义缓存同 space 分片 | `llm_client.py:86-89`（禁缓存集）、`765-784`（SEMANTIC→EXACT 降级）、`786-817`（key 形如 `space:task:prompt_version:sha256`） | ✅ | 语义缓存 V1 禁用（隐私评审前置），项目书允许 | — | — |
| K-11 | 7.1〔1277–1301、1314–1317〕 | `llm_call_logs` 含 provider/cost_class/circuit_state/fallback_from/pii_scrubbed；查不到单价记 NULL 不记 0 | `tutor/models.py:40-71` 字段齐全；`billing.py:151-160`（`price is None → None`）；`space_cost_monthly.unpriced_calls` | ✅ | — | — | — |
| K-12 | 7.1〔1300–1301〕 | 按月分区、保留 6 个月、老数据归档 CSV | `llm_call_logs` 普通表，PK 为 `id`（`tutor/models.py:43-49`） | ❌ | 无分区键、无归档作业；数据量上来后单表膨胀 | `alembic` 新 revision（PG 分区）+ 归档脚本 | M |
| K-13 | 7.1〔1262–1274〕 | `space_llm_config` PK `(space_id, task_type)`，含 `prompt_profile/updated_by` | `tutor/models.py:74-87`：**每 space 单行**，只有 `model_alias/fallback_alias/max_tokens/temperature/enabled` | 🟡 | 无法按 `task_type`（tutor/classify/vision/report/embed）分别配模型；无 `prompt_profile` | 迁移改复合主键 | M |
| K-14 | 7.1〔1182–1185、1372–1377〕 | 启动时探 `/v1/models` 并**校验 `space_llm_config` 里每个 alias/fallback_alias 存在**，缺失告警 | `llm_client.py:242-259` 只探活并记录 `model_count`；别名校验只在保存预设时做（`tutor/api.py:644`） | 🟡 | 启动期「配置指向不存在的别名」不会告警 | `llm_client.startup` 交叉校验 | S |
| K-15 | 7.1〔1208–1214、1358–1364〕 | `embed` 走云端、批 ≤100、`cost_class='embedding'`、document/query 分开计费 | `llm_client.py:490-616`（`MAX_EMBEDDING_BATCH=100`、逐批熔断与记账） | ✅ | — | — | — |
| K-16 | 7.1〔1365–1370〕 | `embedding_dim` 建表即写入并锁死；`embedding_cache(content_hash, model, dim)` 复用已 embed 内容 | 全仓 0 命中（无缓存表、无维度列） | ❌ | 同一教材被两个 space 导入要付两次 embed 费；改维度无保护 | 新表 + `knowledge_chunks.embedding_dim` | M |
| K-17 | 7.1 + 12.4〔2827–2828〕 | `pii_scrubbed=FALSE` 一律拒绝外发（代码断言） | `llm_client.py:734-763`（`apply_scrubber` + `enforce_pii_policy`）；`platform/pii.py:66-99` | ✅ | 检测覆盖面不足见 K-30 | — | — |
| K-18 | 7.1〔1378–1385〕 | 用户可改模型别名（3 档预设）与 `max_tokens`、看本月用量；**不可见网关 Key/base_url/他人配置** | `tutor/api.py:600-700`（preset 读写 + `list_models` 校验 + health）；`SpaceLLMConfigState` 不含 Key | ✅ | 「三档预设」靠前端，后端接受任意已存在的别名（可接受） | — | — |

### 5.3 7.2 DocumentPipeline〔1389–1574〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-19 | 7.2〔1413–1469〕 | 路由决策在配置（`parse_routing[stage]`），只出现逻辑通道名 | `ingestion/routing.py:50-143`（requested_profile → parse_profile → stage → declared_default → first，无字面量分支） | ✅ | — | — | — |
| K-20 | 7.2〔1416〕 | `[0]` 页面级分类器：本地纯启发式（PyMuPDF 取文本层字符密度 + 图像清晰度） | 无此步骤 | ⚠️ | 项目书要求用 PyMuPDF，附录 D 又禁 `fitz/pdfplumber`；两者自相矛盾，需先裁定「允许 adapters/ 内使用纯解析库」 | 立项裁定 | S |
| K-21 | 7.2〔1476–1482〕 | 状态机 `PENDING→SUBMITTED→POLLING→SUCCEEDED→NORMALIZING→DONE`，含 `CONFIDENCE_RETRY / FAILED_RETRYABLE / FAILED_FINAL` | `ingestion/state.py:16-62`：`queued/submitted/polling/succeeded/failed/cancelled` 五态；置信度回退用 `payload.confidence_retry_used` 标志（`pipeline.py:866-905`） | 🟡 | 无 NORMALIZING/DONE 区分（规范化与落库同事务，语义可接受）；**无 FAILED_RETRYABLE/FAILED_FINAL 区分**，重试与终态靠 `attempt_count` 推断 | `state.py` 补两态 | S |
| K-22 | 7.2〔1495–1501〕 | 同一 `doc_id+parse_generation` 只允许一个活跃 task（部分唯一索引）；`idempotency_key = sha256(doc_id+generation+channel)`，不含 LLM 输出 | `ingestion/models.py:94-107`（`uq_parse_tasks_active_doc_gen` partial unique + `uq_parse_tasks_idempotency_key`）；`pipeline.py:369-416` 冲突即复用 | ✅ | — | — | — |
| K-23 | 7.2〔1479〕 | 指数退避 5/10/20/40/60 封顶，累计 30 分钟 | `options.py:14-20`（`backoff_seconds=[5,10,20,40,60]`、`max_total_seconds=1800`）；`pipeline.py:796-830` | ✅ | — | — | — |
| K-24 | 7.2〔1482〕 | 任意态 24h 未完成 → `FAILED_FINAL` + 进待确认队列 + 通知用户 | `pipeline.py:1029-1044`：只 `_fail_task(code="sla_exceeded")`，无 `pending_confirmations`、无通知 | ❌ | L3「人工兜底」通道断链；用户端表现为「一直失败但没人管」 | `pipeline._fail_task` 注入 `PendingConfirmationService` | M |
| K-25 | 7.2〔1484–1493〕 | ParseWorker / PollWorker / ReconcileWorker 三职责；HTTP 只建记录立即返回 | `ingestion/api.py:271,345`（BackgroundTasks）；`worker.py:51-141`（单一 `run_once` 轮询推进） | 🟡 | 提交与轮询合并在一个 `process_task`；**无 ReconcileWorker**（超 SLA 靠下次 process 时检查） | `worker.py` 增 `--reconcile` | M |
| K-26 | 7.2〔1491–1492〕 | 数据库是唯一事实源，worker 重启按库恢复 | `worker.py:1-15`（无状态）；`pipeline.process_task` 全部从行状态驱动 | ✅ | — | — | — |
| K-27 | 7.2〔1492–1493〕 | 仅当外部 API 明确支持幂等提交才自动重提；否则人工核对 | `pipeline.py:708-718`（提交失败即 `_retry_or_fail` 重提，无能力位判断） | 🟡 | 「不支持幂等的厂商」会被重复提交 → 重复计费 | 通道配置加 `supports_idempotent_submit` | S |
| K-28 | 7.2〔1505–1521〕 | `ParsedDocument` 含 generation/nodes/root_sha256/channel_used/router_decision/page_bboxes/external_task_id/cost_credits/pii_scrubbed/parser_confidence | `kernel/contracts/document.py:42-59` 字段齐全 | ✅ | — | — | — |
| K-29 | 7.2〔1526–1534〕 | PII 映射 `pii_mapping(doc_id,token,plaintext_enc)` 服务端密钥加密落库，结果回填时还原；脱敏版不得直接入库 | `platform/pii.py:101-110`（`restore` 只读进程内 `_plaintext_by_placeholder`）；`platform/models.py:271-299`（表无明文列，只有 `entity_hash`） | 🟡 | 换进程/重启后 `restore` 静默返回原文 → **占位符可能被写进 `knowledge_chunks`**；文档与代码不一致 | 新增 `plaintext_enc`（KMS/KEK）+ 解密还原 | L |
| K-30 | 7.2〔1528–1530〕 | 姓名/学号/学校/手机号/准考证号 → `[PII_n]` | `platform/pii.py:36-41`：EMAIL / 18 位身份证 / 手机 / 带标记姓名 | 🟡 | **学号、学校、准考证号零识别**；中文姓名只在「姓名：」等标记后识别 | 扩 DETECTORS + 单测语料 | M |
| K-31 | 7.2〔1541–1558〕 | 提交前查预算：`per_doc_max_credits` 超限拒、月度超额按 `on_exceed`、`warn_at` 推送、月初对账偏差 >10% 告警 | `pipeline.py:1046-1156`（预估、per_doc、monthly、`degrade_to_free_tier` 重路由）；`warn_at` 只记进 payload，未推送；无对账脚本 | 🟡 | 缺「80% 提醒」与「月度对账」两件事 | `platform` 定时作业 + `space_cost_monthly` 比对 | M |
| K-32 | 7.2〔1560–1563〕 | 切块 + `contextualize`（走 LLMClient，计入 text 成本） | `ingestion/chunking.py` 有混合切块；**无 contextualize**；`chunk_policy` 只有 `max_chars/overlap_chars` | 🟡 | 切片脱离上下文，检索质量与项目书预期有差 | `chunking.py` 增 contextualize 开关 | M |
| K-33 | 7.2〔1422、1564–1566〕 | 切块后**自动** embed（批量 ≤100，异步任务内），`sha256` 命中缓存则不重复调用 | `pipeline.py:1255-1290` 只有 `embed_chunk(ctx, chunk_id)` 单块方法，由 `ingestion/api.py:385-397` 手动触发 | ❌ | 解析完成后知识库**默认没有向量**，7.3 向量路永远 `skipped: no_embeddings` | 管道 success 分支批量 embed + K-16 | L |
| K-34 | 7.2〔1424〕钩子 A | space 题库导入 → `questions(source_type='space')`，质量最高 B，需确认后可用 | `ingestion` 无任何 `questions` 引用（跨模块只允许 contracts） | ❌ | 「试卷转题库」不存在 | 事件 `parse.terminal` + `questions` 订阅（见 K-35 事件缺失） | L |
| K-35 | 7.2〔1425〕钩子 B | 知识库 → `knowledge_chunks` + 图谱匹配 | `repo.replace_chunks`（`pipeline.py:955-962`）✔；**无图谱匹配**（未调用 knowledge 契约） | 🟡 | chunk 无 `knowledge_point_id`，后续 8.8 画像与 7.3 按考点检索都缺锚点 | `pipeline` 调 `KnowledgeGraphService` 标注 | M |
| K-36 | 7.2〔1426〕钩子 C | 个人错题拍照 → 个人题集 + 结构化题目 + 待确认纠错 | 无（且二进制外发被拒，见 K-38） | ❌ | 「拍错题」主功能不存在 | 钩子 C + `user_question_set_items` + `pending_confirmations` | L |
| K-37 | 7.2〔1427〕钩子 D | 用户主动贡献 → `question_contributions` 等唯一管理员审核 | 无（贡献入口只能手工建个人题后调 `submit_contribution`） | ❌ | 「上传即进贡献队列」不存在 | 同 K-34 事件机制 | M |
| K-38 | 7.2〔1429–1435、1463〕 | L1/L1-b/L2/L2-b 通道能真正处理 PDF/图片（切题、手写、公式、坐标回显） | `pipeline.py:584-586`（外部 + 无文本 → `binary_source_unsupported`）、`624-632`（`binary_egress_unsupported`） | ❌ | **V1 最致命缺口**：所有扫描件/照片路径 100% 失败 | 对象存储 + 二进制脱敏 + 二进制提交 | XL |

### 5.4 7.3 RetrievalService〔1577–1637〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-39 | 7.3〔1610–1612〕 | 三路召回（向量 + 全文 + 关键词）+ RRF 融合，权重与 k 可配 | `ingestion/retrieval.py:244-344`（keyword/vector/metadata 三路）、`346-394`（RRF，`rrf_k`/`route_weights` 来自配置） | ✅ | metadata 路替代「全文/关键词」双路，语义等价 | — | — |
| K-40 | 7.3〔1612–1615〕 | pgvector HNSW（m=16/ef_construction=128）、`ef_search=100`、iterative scan、`halfvec` | `retrieval.py:271-327`：取 `vector_limit` 行后在 Python 算余弦；`alembic/versions/003_pgvector_embedding_vec.py` 只建了空列 + HNSW（V2） | 🟡 | 全表扫描、无索引、无 iterative scan；`embedding` 为 JSONB | 切 `embedding_vec` + SQL `ORDER BY <=>` | L |
| K-41 | 7.3〔1615〕 | 空间过滤在 SQL 层 | `retrieval.py:397-401` `_scope_query`，三路都从它开始 | ✅ | — | — | — |
| K-42 | 7.3〔1625–1636〕 | 缓存 key 必带 `space_id`（+ prompt_version），命中的向量必须同 space 分片 | `retrieval.py:505-523`（key 含 space/index_version/prompt_version/query/top_k/filters）、`160-184`（命中后 `_verify_cached_scope` 二次校验，失败丢弃） | ✅ | 单测覆盖（`tests/modules/test_ingestion.py:695-710`） | — | — |
| K-43 | 7.3〔1629–1633〕 | 候选不足只能减召回路数，绝不删 `space_id`/质量过滤 | 无放宽路径；`routes.ignored_filters` 显式记录被忽略的过滤器（`retrieval.py:558-566`） | ✅ | 质量等级过滤本身未实现（见 K-48） | — | — |
| K-44 | 7.3〔1598–1605〕 | `find_similar_questions` / `find_variant_questions` | 全仓 0 命中 | ❌ | 「相似题/变式题」在 4 个业务场景里被点名，一个都没有 | `retrieval.py` + questions 契约 | L |
| K-45 | 7.3〔1592〕 | `scopes = knowledge_base / questions / personal_notes` | 契约有 `RetrievalScope`（`kernel/contracts/retrieval.py:18-21`），实现只查 `KnowledgeChunk`；scopes 仅进元数据 | ❌ | 题目与个人笔记不可检索 | 按 scope 分派 SQL | L |
| K-46 | 7.3〔1595、1634–1636〕 | `rerank=True`（可云端 rerank，成本计入） | 无 rerank；`rerank` 参数在契约里也不存在 | ❌ | 召回质量与成本归因都缺 | 契约加 rerank + metrics | M |
| K-47 | 7.3〔1634–1636〕 | 每次调用记 `retrieval_metrics(space_id, route, candidate_count, rerank_calls, llm_rerank_cost)` | 0 命中；`ingestion/README.md:120` 自认「接入云端 rerank 时补表」 | ❌ | 16.3「检索成本可见」无法验收 | 新表 + `search_with_meta` 落库 | M |
| K-48 | 8.3〔2365–2395〕+ 附录 D〔3667、3690〕 | 题目检索走 `RetrievalService._question_filter`（`active_stage_tag`、`allowed_quality_grades`、public/space/private 三支） | `questions/service.py:835-858` 自建 `_visible_clause` 直查 `questions`，语义接近但**不经 RetrievalService**；无 `allowed_quality_grades` | 🟡 | 两套过滤逻辑并存，未来易漂移；`ctx.active_stage_tag` 字段不存在 | 统一到 RetrievalService | M |

### 5.5 7.4 EvidenceEventStore〔1638–1737〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-49 | 7.4〔1641–1645〕 | `attempt_events` 唯一写入口，禁止模块直接 INSERT | `attempts/service.py:862` 唯一 `record`；`check_boundaries.py:405-431` 静态拦截其他位置的直写 SQL | ✅ | — | — | — |
| K-50 | 7.4〔1665–1674〕 | 5 条强制校验（space 必填 / L2–L4→E3 / 看解析后不得 E1E4E5 / retest 必带 parent / E3 后入队） | `attempts/evidence.py:75-136`（逐条，含 `calibrated` 禁用、时长/置信度范围） | ✅ | — | — | — |
| K-51 | 7.4〔1673〕 | E3 写入后自动触发变式/延迟复测任务入队 | `attempts/service.py:797-798` 发 `attempt.recorded` + `requires_variant_retest`；`planning/module.py:89-139` 订阅并 `create_retest_task` | ✅ | 依赖进程内事件总线（重启/丢事件无补偿） | 见 §3.4 第 4 条 | S |
| K-52 | 7.4〔1677–1680〕 | 同一 `(user, knowledge_point)` 状态更新串行化（advisory lock 或乐观锁） | `attempts/service.py:680` `pg_advisory_xact_lock(hashtext(:key))` + 进程内锁 | ✅ | SQLite 下退化为进程内锁（单 worker 可接受） | — | — |
| K-53 | 7.4〔1681–1683〕 | `UNIQUE (space_id,user_id,client_attempt_id)` 保证只入账一次 | `attempts/models.py:79-84` | ✅ | — | — | — |
| K-54 | 7.4〔1684–1686〕 | 更正不改历史，写 `corrects_attempt_id` 反向事件并重算 | `attempts/service.py:944`；`corrects_attempt_id` 列（`models.py:146`） | ✅ | — | — | — |
| K-55 | 7.4〔1649–1663〕 | 契约含 `record_attempt / record_retest / get_evidence_chain` | `kernel/contracts/evidence.py:145-163` 只有 `record / correct` | 🟡 | 无 `record_retest` 便利方法（调用方自行置 `is_retest+parent`）；无按考点取证据链的契约方法（有 REST 列表接口） | 契约补齐两方法 | S |
| K-56 | 7.4〔1723–1727〕 | 复合外键 `(space_id,user_id) → space_memberships` + `trg_attempt_question_scope` | `migrations/sql/002:19-31`、`003`（`validate_space_id`）、`004`（`validate_question_scope`，按实现列名改写） | 🟡 | 仅 PG 生效；`create_all`（SQLite）路径无这些约束（`attempts/models.py:11-21` 已注明） | 见 §3.4 第 6 条 | S |
| K-57 | 7.4〔1714–1715、1730–1737〕 | `soft_evidence_weight` 与 `evidence_weight` 独立两列，V1 存不用 | `attempts/models.py:131-135`；E2 自动填带符号软证据（`evidence.py:174-178`） | ✅ | — | — | — |

### 5.6 7.5 SchedulerKernel〔1739–1762〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-58 | 7.5〔1741〕 | `ReviewScheduler` 唯一生产实现 | `planning/scheduler.py:71` `PlanningScheduler`；`module.py:157-159` 注册两次契约 | ✅ | — | — | — |
| K-59 | 7.5 + 6.2〔974–986〕 | 固定间隔序列 + `interval_scale` 全来自配置，无魔法数字 | `planning/intervals.py` + `scheduler.py:93-134`；`defaults.json` stage_profiles | ✅ | — | — | — |
| K-60 | 7.5〔1748–1751〕 | `apply_structural_boost`（先修/考试优先级叠加） | `prereq_gap` 已实现（`scheduler.py:137-178`，`n_ind<2` 不算崩塌）；**无 `apply_structural_boost` 方法**，boost 通过 `ReviewCandidate.priority` 由排序器处理 | 🟡 | 契约方法缺失；「考试临近压缩间隔」的 `exam_date` 逻辑未见实现 | `scheduler.py` 补 boost | M |
| K-61 | 7.5〔1754–1756〕 | `allocate_daily_batch` 容量账本，超限顺延而非报错 | `planning/capacity.py` + `scheduler.py:181-200`（`allocate_with_report`） | ✅ | — | — | — |
| K-62 | 7.5〔1759–1762〕 | FSRS 仅离线 PoC，V1 不得两套调度并存 | `scheduler.py:99-132`：`scheduler_poc.enabled=true` 直接抛错；`backend/offline/fsrs/` 独立 | ✅ | — | — | — |
| K-63 | 7.5〔1744–1757〕 | 契约形状：`compute_due / apply_structural_boost / allocate_daily_batch(quota)` | `kernel/contracts/scheduler.py:64-122`：`schedule / next_due` + `fixed_interval_due / prereq_gap / allocate_daily_batch(capacity)` | 🟡 | 形状重构（更可测），但与项目书逐字不一致，需在 CONTRACTS 标注为准 | 文档口径统一 | S |

### 5.7 7.6 EvaluationRunner〔1764–1845〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-64 | 7.6〔1766–1777〕 | 离线评估唯一入口，不进请求链路，不训练 | `evaluation/runner.py:55-141`；模块只挂 admin/CLI 路由 | ✅ | — | — | — |
| K-65 | 7.6〔1783–1789〕 | `run_benchmark(dataset, models, cold_start_splits)` | 实现为 `run(EvaluationRequest)`（`runner.py:71`），数据集/模型/分档从 request 取 | 🟡 | 契约命名与签名不同（能力等价） | CONTRACTS 标注等价映射 | S |
| K-66 | 7.6〔1791–1794〕 | `shadow_compare(ctx, alias, candidate, window_days)` → `ShadowReport`（三档全胜 + ECE 相对降 ≥15% 且 ≤0.05） | `evaluation/contracts.py:307` 明确「V1 不做 shadow_compare」；门槛常量已有（`ECE_ABS_LIMIT` 等） | 🟡 | 影子运行验收（16.2）无工具支撑 | 补 `shadow_compare` | L |
| K-67 | 7.6〔1788、1837–1845〕 | 三档冷启动 `seqEnd5 / queNum5 / double_cold` | `evaluation/contracts.py:39-97`（枚举 + `seq_cold_length=5`/`item_cold_max=5`）；`runner.py:223-254` 分档打分 | ✅ | — | — | — |
| K-68 | 7.6〔1815–1829、1791–1793〕 | AUC / ECE（相对降 15% + 绝对 ≤0.05 + bootstrap 下界）/ 后验覆盖率（±8pp）/ 校准单调性（破即否决） | `evaluation/metrics.py`；`runner.py:329-366` 生成告警 | ✅ | — | — | — |
| K-69 | 7.6〔1768–1777〕 | 离线统一走 PyEdmine（26 KT + 7 CDM…） | `evaluation/adapters.py:300-315` 仅 `find_spec` 探针 + 懒加载；未在 CI/生产校验可用性 | 🟡 | 「统一底座」目前只是可选适配器，未强制 | 文档说明 + CI 探针 | S |
| K-70 | 7.6〔1831–1835〕 | `torch` 只在离线脚本，不进生产 requirements | `backend/pyproject.toml` 无 torch/fsrs；`backend/offline/fsrs/` 独立 | ✅ | — | — | — |
| K-71 | 7.6〔1824〕 | 跨学段泛化：middle/high/college 分别报告 | 未见按 `stage_tag` 分组出报告 | ⚠️ | 数据集需带 stage 维度，当前未确认（未在本文断言缺失） | 待确认后补 | M |

### 5.8 7.7 ConfigRegistry〔1847–1893〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-72 | 7.7〔1851–1855〕 | 三层机制：①软热更 ✅ ②插件化仅接口 ③结构演进 ✅ | `kernel/config/registry.py`（①③）+ `platform/config_service.py`（持久化/版本）+ `alembic` | ✅ | — | — | — |
| K-73 | 7.7〔1869–1883〕 | `get/current_version/publish/rollback`；publish 版本 +1，LRU 自然失效，秒级回滚 | `registry.py:88-210`；`config_service.py:121-144`（`config_versions` 存 before/after）；`platform/api.py:158-235` | ✅ | — | — | — |
| K-74 | 7.7〔1885–1887〕 | 多 worker 一致：版本读取 1 秒 TTL 回源（Redis/DB），最坏 1 秒换新 | `registry.py:202-210` 有 TTL 与 `version_source` 钩子，但默认 `version_source = lambda: self._version`（进程内自增） | 🟡 | 多 worker 时各进程版本互不可见；单 worker 下无影响 | `version_source` 接 `max(config_versions.version)` | S |
| K-75 | 7.7〔1889–1893〕 | `spaces.settings` 用 JSON Schema 强校验，只允许预定义字段；新增项必须改 Schema + 迁移 | 全仓无 `jsonschema`；`config_service._apply` 只校验「是 dict」（`config_service.py:158-159`）；`defaults.json` 有 22 段但无 schema 文件 | ❌ | 「前端随意 UPDATE settings」无法拦截（当前无该接口，靠 API 白名单保住） | 新增 `config/schema.json` + 校验 | M |
| K-76 | 7.7〔1857–1865〕 | V1 热更项：导师 prompt + L0–L4 阈值 / AQSE 权重 / 负荷上限 / 模型路由 / 间隔与映射阈值 / 停诊与成熟期阈值 | `defaults.json` 22 段（`tutor/aqse/capacity/scheduler/llm/mastery_mapping/stage_profiles/...`）；消费者分散在 tutor/planning/ingestion | ✅ | — | — | — |
| K-77 | 7.7 + 8.5 | 配置单一真源，无「两处都能改」 | `spaces.settings` 在启动与建/改 space 时灌入 `ConfigRegistry`（`identity/service.py:692-722、793-822`），而 `ConfigService.publish` 只写 `config_registry`，**不回写 `spaces.settings`** | 🟡 | 同一 space 的 `scheduler` 段可能两处不一致；重启后以 `spaces.settings` 覆盖为准，热更结果可能被静默回滚 | 统一写入路径（publish 同步 `spaces.settings`） | M |

### 5.9 7.8 WorkflowRunner + ToolExecutor〔1895–2035〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| K-78 | 7.8〔1897–1917〕 | `WorkflowRunner.run / request_approval`：确定性步骤 + 人工中断 + 「interrupt 前不写」 | 全仓 0 命中（无 `WorkflowRunner`、无 `WorkflowDefinition`） | ❌ | 7.8 只剩闸门没有编排；「Agent 不得绕过校验器」无进程边界承载 | 新增 `app/kernel/workflow.py` + `app/agents/` | XL |
| K-79 | 7.8〔1919–1953〕 | `tool_policy` 策略矩阵 + 执行器侧鉴权（放行/拒绝/转人工） | `platform/tool_executor.py:406-543` 检查顺序固定；`platform/models.py:301-345`（`tool_policies`，`space_id NULL=全局`） | ✅ | 唯一索引用一条 `UniqueConstraint(tool_name, space_id)` 近似两个 partial index（SQLite 限制，已注明） | — | — |
| K-80 | 7.8〔1970–1983〕 | kill switch 四级、每次执行前直读、不经本地缓存、Redis 镜像 | `tool_executor.py:164-403`（四级 + Redis/内存/DB 三源）、`415-431`（invoke 前 `_prefetch` + `is_killed`） | ✅ | Redis 可选；无 Redis 时跨进程失效（单 worker 可接受） | 见 §3.4 | S |
| K-81 | 7.8〔2027–2028〕 | `CREATE UNIQUE INDEX ... ON agent_tasks(idempotency_key) WHERE status='completed'` | `platform/models.py:147-151`：**全表**唯一约束 | 🟡 | 失败/审批中的同键任务会**永久占住幂等键**，无法重试；与「完成后才去重」语义相反 | 改 partial unique（PG）+ 服务层兜底 | M |
| K-82 | 7.8〔1993–2029〕 | 审计三件套 + `approval_user_id/approval_ticket_id/rollback_reason` + `config_version_snapshot` | `platform/models.py:176-190`；写入在 `tool_executor.py:642-708` | ✅ | `requester/target/action/input_refs/context_refs/permissions/budget/evidence/confidence/next_actions` 未建列 | 迁移补列（按需） | M |
| K-83 | 7.8〔1989–1991〕 | `external_api=TRUE` 必须声明 `max_cost_per_call` 且过 7.2 预算门禁，否则拒绝 | `kernel/contracts/config.py:70-76`（构造即报错）+ `tool_executor.py:476-486`（运行期再拦） | ✅ | 与 LLM 预算门禁联动（调用前查 `space_cost_monthly`）尚未实现 | `tool_executor` 调 `billing.guard` | M |
| K-84 | 7.8〔1955–1968〕 | 幂等键 = hash(workflow_id+node_id+tool_name+deterministic_target_id)，不含 LLM 输出，`config_version` 移出 | `tool_executor.py:768-798`（模板渲染 + `_safe_format`，未知占位符保留）；`config_version_snapshot` 单独记 | ✅ | — | — | — |
| K-85 | 7.8〔1908–1911〕 | 审批写 `pending_confirmations` 并挂起；恢复后节点从头跑 | `tool_executor.py:546-615`（先建 ticket 再写 `agent_tasks(status='awaiting_approval')`） | ✅ | 「恢复后从头跑」依赖 K-78（编排不存在） | 与 K-78 合并 | S |
| K-86 | 7.8〔2036–2040〕 | V1 中 Orchestrator / Tutor / Auditor 为 Agent，其余为工具函数 | 无 `app/agents/`；tutor 是普通模块服务，不是 Agent | ❌ | 「Agent 编排」这一层整体缺位 | 与 K-78 一起 | XL |

---

## 6. 明细表 · 第八部分（多账号 / 空间 / 学段）

### 6.1 8.1 三种归属〔2046–2118〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-01 | 8.1〔2050–2058〕 | 账号级 / space 级 / 学段公共资源三种归属分离 | `users/spaces/space_memberships` + `attempt_events`（space+user）+ `user_knowledge_states`（无 space）+ `questions.scope` | 🟡 | 归属模型可用，但题目用 `scope(personal)` 而非 `source_type+visibility`，与项目书 DDL 不同源 | 见 T-15 | M |
| T-02 | 8.1〔2069、2074–2076、2099〕 | `is_platform_admin` 布尔 + 全平台唯一（partial unique index） | `identity/models.py:54-61`：`platform_role='admin'` + partial unique index | 🟡 | 语义等价（还能扩展 role），但列名/类型与项目书不同 | 文档标注 | S |
| T-03 | 8.1〔2081〕 | `stage_tag CHECK IN ('middle','high','college','vocational','adult','mixed')` | `identity/models.py:98` `String(32)` 无 CHECK；`utils.py:60-68` 只校验「蛇形小写」 | ❌ | 任意字符串都能成为学段（`foo` 也能建 space），学段隔离失去强约束 | 加 CHECK + 迁移 | S |
| T-04 | 8.1〔2083〕 | `spaces.invite_code TEXT UNIQUE` | 无该列；用 `space_invitations(token_hash, email, role, expires_at)`（`identity/models.py:168-205`） | 🟡 | 更强（一次性 + 哈希 + 过期），但项目书 8.6 的「老师生成邀请码 → 学生填入」需要邮箱，产品形态变化 | 产品确认 | S |
| T-05 | 8.1〔2114–2118〕 | `mixed` space 每个课程上下文必须显式 `active_stage_tag`，无则不得检索/发布公共题 | 无 `active_stage_tag` 字段（`LearningSpace` 只有 name/subject/settings）；`questions/service.py:241-255` 遇到 `mixed` 直接抛 `stage_context_required` | ❌ | mixed space 完全无法使用公共题库（不是「不能发布」，是「不能用」） | `RequestContext.active_stage_tag` + 课程表字段 | M |
| T-06 | 8.1〔2094〕+ 12.4〔2876〕 | `guardian_consent_at` 未确认则不启用拍照导入与 AI 讲解 | 列存在（`identity/models.py:145-147`），**零读取**；注册/邀请都不写该列 | 👻 | 未成年人保护形同虚设 | 邀请/注册写入 + tutor/ingestion 门禁 | M |

### 6.2 8.2 隔离与纵深约束〔2120–2218〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-07 | 8.2〔2122–2130〕 | 每张表声明归属类型（account/space/stage_public/global） | 部分体现（`SpaceScopedMixin` vs 无 space 的账号表），无声明性标注 | 🟡 | 迁移门禁无法自动判定（见 T-12） | 表注释 + `data_scope` 注解 | S |
| T-08 | 8.2〔2152–2153〕 | space 场景数据复合外键 `(space_id,user_id) → space_memberships` | `migrations/sql/002:62-73` 只给 `goals`（列名用实现的 `user_id`，已注明） | ✅ | `plans/tasks` 靠 goal 传递（可接受） | — | — |
| T-09 | 8.2〔2156–2171〕 | `trg_attempt_membership`：写事件必须有 active membership | `migrations/sql/003`（`validate_space_id` + BEFORE INSERT） | ✅ | 仅 PG 生效 | §3.4-6 | — |
| T-10 | 8.2〔2178–2197〕 | `trg_attempt_question_scope`：题目必须在 user/stage/space 上下文可见 | `migrations/sql/004`（按实现列名改写，public/space/personal 三支，`stage_tag IS NOT NULL`） | ✅ | 仅 PG 生效 | §3.4-6 | — |
| T-11 | 8.2〔2173–2175〕 | `user_knowledge_states` 不再有 space_id/membership FK，只 FK `users` | `attempts/models.py:157-175`（无 space_id）；`002:47-58` FK → users | ✅ | — | — | — |
| T-12 | 8.2〔2200–2207〕 | 迁移 CI 门禁：标注 `-- data_scope:`，按表归属检查过滤键，禁止「一律必须带 space_id」 | 仅 `alembic/versions/6551151e80a5_initial_schema.py:21` 的注释提到，无任何检查脚本 | ❌ | 8.2 的「门禁」目前是纯文档 | `scripts/check_migrations.py` + CI | M |
| T-13 | 8.2〔2209–2217〕 | 退出/暂停立即撤权；不级联删个人数据；历史事件不改写 | `identity/service.py:603-638`（改 `status`）；`002` 外键 `ON DELETE RESTRICT`；无级联删 | 🟡 | 无 `MembershipLeft` 事件（`docs/audits/deadcode.md:300` 亦确认），下游缓存/会话不会即时失效 | 事件 + token 吊销列表 | S |
| T-14 | 8.2〔2144–2146〕 | owner/老师只能看「本 space + 用户授权」的学习视图，不自动获画像 | 无该视图接口（也就无从越权） | 🟡 | 产品能力缺失：老师看不到任何学习数据 | 新增 space 视图（按 space 聚合，不带 cross-space） | M |

### 6.3 8.3 三层题库与审核发布〔2219–2394〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-15 | 8.3〔2226–2250〕 | `questions` 用 `source_type/visibility/review_status/content_json/content_hash` | `questions/models.py:86-170`：`scope/status/stem/answer/...` | 🟡 | 见 §4.3 逐列；`004/005` 触发器已按实现改写 | 一次性口径统一（择一） | L |
| T-16 | 8.3〔2242–2248〕 | 数据库级 CHECK：public ⇒ `space_id IS NULL AND owner IS NULL AND review_status='approved'` | `models.py:158-163` 只有 `scope_ownership`（不含 approved）；`status='published'` 由服务层写 | 🟡 | 直连数据库可造出 `scope='public', status='draft'` 的怪行 | 加 CHECK（含 status） | S |
| T-17 | 8.3〔2272–2276〕 | 三类可见性：public 按 stage、space 按成员、personal 仅本人 | `questions/service.py:811-858`（`_visibility`/`_visible_clause`） | ✅ | — | — | — |
| T-18 | 8.3〔2278–2285〕 | 个人错题集不复制题目、无 space_id、切换 space 不丢 | `models.py:231-267`（无 space_id；`UniqueConstraint(user,question,kind)`） | ✅ | — | — | — |
| T-19 | 8.3〔2287–2290〕 | 删除 `shared_to_space` 死字段 | 已无此列 | ✅ | — | — | — |
| T-20 | 8.3〔2298–2314〕 | `question_contributions` 含 `sanitized_content/pii_scrubbed/quality_grade/duplicate_of/status 五态/reviewed_by/reviewed_at/review_note` | `models.py:270-309`：只有 `target_stage_tag/status 三态/submit_note/ai_preprocess/published_question_id` | 🟡 | PII 与质量结论藏在 `ai_preprocess` JSON 里，无法索引/审计；无 `duplicate_of` | 迁移补列 | M |
| T-21 | 8.3〔2316–2325〕 | `question_review_events.action IN (edit/approve/return/reject/withdraw/unpublish)` | `models.py:333-337` 只允许 `approve/reject/edit` | 🟡 | 「退回修改」「撤销发布」无法留痕（当前用 reject 顶替） | 扩枚举 + 服务分支 | S |
| T-22 | 8.3〔2342–2345〕 | 审核通过新建独立公共题（`space_id=NULL/owner=NULL/stage=target`），回写 `published_question_id`；不得把个人题直接改 public | `questions/service.py:1336-1407`（新 `uuid4` + `parent_question_id` + `source='contribution'`） | ✅ | — | — | — |
| T-23 | 8.3〔2339–2341〕 | C 级不得发布为「可用于正式测评」的公共题 | 无校验：`derive_quality_grade` 可返回 C，`_review_approve` 不拦；selector 也不按 grade 过滤（见 T-26） | ❌ | 低质量题可进入正式测评池 | 发布前 gate + selector 过滤 | S |
| T-24 | 8.3〔2336〕 | 近重复：规范化哈希精确匹配 + 同 stage/知识点语义近重复，命中只提示管理员 | `questions/service.py:1222`（`duplicate_candidates: []` 恒空）；无 `content_hash` 列 | ❌ | 公共题库会重复堆积；管理员无提示 | 内容哈希 + 相似检索 | M |
| T-25 | 8.3〔2354–2362〕 | 独立 `question_publication_role` + `SECURITY DEFINER` 函数，普通应用角色无 public 行写权限 | `migrations/sql/005`：触发器冻结身份列 + 禁删 + GUC 逃生阀；**无角色、无 SECURITY DEFINER 函数** | 🟡 | 与应用角色隔离的目标未达成（触发器是兜底，不是权限分离） | PG role + 函数 | M |
| T-26 | 8.3〔2365–2395〕 | `_question_filter` 用 `ctx.active_stage_tag` + `allowed_quality_grades` + `review_status='approved'` | `service.py:835-858` 无 `allowed_quality_grades`；`review_status` 对应 `status='published'` | 🟡 | 质量等级未参与候选过滤（3.2 的分级失去用途） | 加 grade 过滤 | S |

### 6.4 8.4 两层图谱与 cn-math-taxonomy〔2396–2453〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-27 | 8.4〔2398–2401〕 | 公共图谱 `knowledge_nodes/edges` + 空间裁剪 `space_graph_overrides` | `knowledge/models.py:61-204`（三表 + `graph_version` 自然键） | ✅ | — | — | — |
| T-28 | 8.4〔2443–2450〕 | `space_graph_overrides(space_id,node_id)` PK + `is_enabled` + `custom_prereqs` | `models.py:173-204`：PK `(space_id,node_id,override_type)` + `payload`，`override_type ∈ add/remove/reorder` | 🟡 | 语义更强（增/删/重排），但与项目书列不同；`custom_prereqs` 语义藏在 `payload` | 文档映射 | S |
| T-29 | 8.4〔2403–2433〕 | 导入 cn-math-taxonomy：`source_ref='...@vYYYY.MM.DD'`、`license_ref`、新版本 = 新 `graph_version`、幂等 | `knowledge/importers/taxonomy.py`（provenance 从 meta/CLI 透传；upsert 键含 `graph_version`）；`cli.py` 支持 `--dry-run/--mapping` | ✅ | 导入能力完备（抽检与许可为流程问题，见 T-30） | — | — |
| T-30 | 8.4〔2420–2433〕 | 四条硬约束：质量最高 B、先修边按学科抽检 10%（错误率>20% 不启用）、版本与许可书面存档、不得整批入公共题 | 无抽检工具、无抽检记录、无「错误率>20% 停用」开关；导入只写图谱不写题目（题目约束天然满足） | ❌ | 「先修边质量」无证据链，4.4 的 BN 先验可能建立在错边上 | 抽检脚本 + `graph_import_audits` 表 | M |
| T-31 | 8.4〔2431–2432〕 | 换版本后旧状态标 `prior_version`，可回溯 | 有 `graph_version` 列；`user_knowledge_states.prior_version` 存在但无「换版本时打标」的逻辑 | 🟡 | 回溯靠人工比对，无自动化 | 迁移脚本/任务 | S |

### 6.5 8.5 学段差异下沉〔2455–2526〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-32 | 8.5〔2457〕 | 禁止 `if stage == 'college'` 分支 | `scripts/check_boundaries.py:310-378`（`HardcodedBranchRule`，含 match 语句） | ✅ | 只查 8 个学段字面量 + 13 个供应商字面量 | 扩词表 | S |
| T-33 | 8.5〔2459–2487〕 | 六段学段配置（scheduler/tutor/aqse/question_types/llm/parse_profile/capacity） | `kernel/config/defaults.json` 的 `stage_profiles`（middle/high/college 等） | ✅ | — | — | — |
| T-34 | 8.5〔2510–2526〕 | v2.1 三段新配置：`parse_routing` / `budget` / `pii_policy` | `defaults.json` 三段齐备，消费者：`routing.py`、`options.py:123-181`、`pipeline.py:633-666` | ✅ | — | — | — |
| T-35 | 8.5〔2489〕 | 各内核通过 `ConfigRegistry.get(space_id, section)` 自动适配 | 五个内核均从配置取（LLMClient `_section`、Scheduler、Tutor、Selector、Pipeline） | ✅ | 与 K-77 的双源一致性联动 | — | — |

### 6.6 8.6 轻量认证〔2528–2551〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-36 | 8.6〔2530–2533〕 | 注册 bcrypt + `is_active=FALSE` 待管理员激活；access 15m + refresh 7d | `identity/security.py:84-196`（`TokenManager`）；`models.py:72-77`（`is_active` 默认 False）；`.env.example:38-39` | ✅ | 密码强度额外校验（≥ 字节数）属加强 | — | — |
| T-37 | 8.6〔2532–2533〕 | JWT `{user_id, space_id, role}`，中间件注入 `RequestContext` | `kernel/http/middleware.py` + `kernel/http/security.py:13-30`（`space_guard` 只认 ctx） | ✅ | 开发态另有 `APP_DEV_AUTH_ENABLED` 头（生产默认关，`.env.example:41`） | — | — |
| T-38 | 8.6〔2535–2541〕 | 老师生成 `invite_code` → 学生填入 → 建 membership；`left/suspended` 立即撤权 | `identity/service.py:465-601`（邀请 token + 接受 + 角色校验），`603-638`（移除） | 🟡 | 无 `suspended` 状态（`status ∈ active/left/removed`）；邀请绑邮箱而非「码」 | 状态枚举补齐 | S |
| T-39 | 8.6〔2548–2551〕 | 切换 space 刷 token；后端每请求只认 token 里的 space | `identity/service.py:276-288`（`switch_space` 重发 token）；`kernel/http/security.py:16-26` | ✅ | — | — | — |
| T-40 | 8.6〔2543–2546〕 | 明确不做：SSO/OAuth/LDAP/邮箱验证/自助重置 | 均未实现 | ✅ | — | — | — |
| T-41 | 8.6〔2531〕 | refresh 轮换与吊销（防止重放） | `models.py:208-228`（`jti/replaced_by_jti/revoked_at`）；`security.py:166-192` | ✅ | — | — | — |

### 6.7 8.7 待确认队列两个入口〔2553–2583〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-42 | 8.7〔2557–2562〕 | 两个入口：导入纠错弹窗（轻量内联）/ 计划变更确认页（独立页面） | 单一 REST 队列 + 单一前端列表；无「入口」区分（`platform/api.py:237-311`） | 🟡 | 前端无法按入口分流；「不打断主流程」的产品要求无承载 | `queue_type` 派生入口字段 + 前端 | M |
| T-43 | 8.7〔2569〕 | `queue_type IN ('import_fix','content_review','knowledge_conflict','plan_change')` | `platform/contracts.py:35`：`('question_fix','plan_change','other')` | 🟡 | 缺 `content_review` / `knowledge_conflict` 两类（知识冲突仲裁无处落） | 扩枚举 + 迁移 | S |
| T-44 | 8.7〔2573〕 | `auto_expire_at` 超时自动关闭，防堆积 | `platform/models.py:94-136` **无该列**，也无过期作业 | ❌ | 队列只增不减，用户端会积累大量僵尸条目 | 加列 + worker 定时关闭 | M |
| T-45 | 8.7〔2574、2582〕 | `idempotency_key` + `UNIQUE(space_id, idempotency_key) WHERE status='pending'` | `models.py:98-105`：`UniqueConstraint(space_id,user_id,kind,dedupe_key)`（不分状态） | 🟡 | 已 resolved 的同键无法再次入队（例如同一题二次纠错） | 改 partial unique | S |
| T-46 | 8.7〔2572、2578〕 | `reason` / `impact_summary` / `resolution` JSONB | 只有 `resolution_note String(500)`；`reason/impact_summary` 无 | 🟡 | 计划变更「展示影响范围与替代方案」无数据 | 迁移补三列 | S |

### 6.8 8.8 账号级画像与跨学段继承〔2587–2613〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| T-47 | 8.8〔2595–2596〕 | `user_knowledge_states` PK `(user_id, knowledge_point_id)`，跨 space 累积 | `attempts/models.py:157-175`（双列 PK，无 space_id） | ✅ | — | — | — |
| T-48 | 8.8〔2602–2604〕 | `attempt_events` 永远保留 `space_id/stage_tag/course_id/question_version` | 有 `space_id/stage_tag/question_version`；**无 `course_id`** | 🟡 | 课程维度无法回溯（多课程同 space 时画像归因不足） | 加 `course_id`（可空） | S |
| T-49 | 8.8〔2599–2601〕 | `canonical_concept_id` 仅在映射确认后填写；映射前不得复制掌握状态 | 列在，写入恒 `None`（`docs/audits/README.md:92` 亦确认） | ❌ | 跨学段继承完全未实现 | 概念映射表 + 后台确认流 | L |
| T-50 | 8.8〔2601〕 | 映射后可读相关概念证据作先验，必须保留来源/映射版本/证据时间/置信度，且不覆盖新节点独立证据 | 无实现 | ❌ | 8.8 的核心能力缺失 | 与 T-49 同批 | L |
| T-51 | 8.8〔2611〕 | 退出 space 不删画像与证据，仅撤权 | 无 membership 级联删除；`002` FK `ON DELETE RESTRICT` | ✅ | — | — | — |
| T-52 | 8.8〔2608–2610〕 | owner/teacher 只读本 space 授权视图，不得默认读账号级跨学段画像 | 无该接口（与 T-14 同源） | 🟡 | 无越权，但也无产品能力 | 与 T-14 合并 | M |

---

## 7. 明细表 · 第十二部分（技术架构与数据治理）

### 7.1 12.1 技术路线〔2700–2745〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| A-01 | 12.1〔2722〕 | PostgreSQL 主库（业务/状态机/版本/审计） | `docker-compose.yml:20-39`（pgvector/pg16）；默认 `.env.example:24` 为 SQLite | 🟡 | 生产形态已有，实际运行是 SQLite；PG 专属对象未经真库验证 | §3.4-6 | M |
| A-02 | 12.1〔2725〕 | pg_trgm 全文检索 | `migrations/sql/006:34-47`（三张 trigram GIN）；检索用 ILIKE 且按时间排序（`retrieval.py:257-269`） | 🟡 | 无相似度排序/相关度权重，trigram 只做过滤 | 改 `similarity()` 排序 | M |
| A-03 | 12.1〔2726–2727〕 | Redis（V1 必选）：ARQ 队列、熔断态、kill switch 镜像、配置版本缓存 | `adapters/redis_store.py`（KV 抽象）；熔断与 ks 镜像有实现；**无 ARQ、无配置版本缓存** | ❌ | 12.1 把 Redis 定为「V1 必选」，实现把它做成「可选增强」 | 接 ARQ + 版本缓存 | L |
| A-04 | 12.1〔2728〕 | 本地/S3 兼容对象存储抽象，保留原始 PDF/图片 | 无；只有 `storage_uri` 字符串，文本内容塞 `metadata["text"]`（`pipeline.py:284-291`） | ❌ | 二进制链路（K-38）、导出（A-20）、留存（A-19）都缺地基 | `app/adapters/storage/` | L |
| A-05 | 12.1〔2741–2745〕 | V1 用 BackgroundTasks + DB 任务表（断点恢复/自愈），量大再接 ARQ | `ingestion/api.py:271,345`；`parse_tasks` 状态机；`worker.py` CLI；无 ARQ | ✅ | 「自愈」需 K-25 的 reconcile 才完整 | 见 §3.4-4 | M |
| A-06 | 12.1〔2736–2737〕 | 本地不部署任何模型（无 LLM/embedding/OCR 权重/GPU） | 依赖树无 torch/transformers/pdfplumber（`pyproject.toml`）；`check_boundaries.py:54-71` 静态拦截 | ✅ | — | — | — |
| A-07 | 12.1〔2738–2739〕 | 所有外部调用：记成本、过预算、过脱敏、留 `external_task_id` | `llm_client.py:1003-1104`（记账）；`pipeline.py:788-793`（poll 成本与外部任务号） | ✅ | — | — | — |

### 7.2 12.2 可插拔与热更新〔2747–2767〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| A-08 | 12.2〔2751–2755〕 | 三类演进机制（①✅ ②仅接口 ③✅） | `kernel/config/registry.py`（①）、`config_service.py`（①③）、`alembic`（③）；② 在 7.7 表格中标注「仅定义接口」 | ✅ | — | — | — |
| A-09 | 12.2〔2757–2766〕 | 五大引擎 ABC：`CognitiveStateEstimator / ReviewScheduler / QuestionSelector / DocumentParser / ModelProviderGateway` | 前四个有契约（`kernel/contracts/{estimator,scheduler,selector,document}.py`）；**`ModelProviderGateway` 无契约**（`LLMClient` 兼任薄客户端） | 🟡 | 五大引擎清单与实现 4/5 对齐；网关抽象并入 LLMClient（可接受但需文档化） | 契约注释 | S |
| A-10 | 12.2〔2767〕 | 新模块接入/灰度不改上下游接口 | `ServiceRegistry` + `contracts` 模式；`check_boundaries.py:262-306` 禁止跨模块内部导入 | ✅ | — | — | — |

### 7.3 12.3 逻辑数据域与防呆字段〔2769–2818〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| A-11 | 12.3〔2773–2791〕 | 17 域 44 表齐备 | 实有 44 表（见 §4.1），缺 `user_memory_facts`（V1 要求）+ `projects/project_milestones`（V2） | ❌ | V1 范围内的 AI 记忆域缺失 | 建表 + 契约 | M |
| A-12 | 12.3〔2795–2814〕 | 防呆字段不可省略（attempt_events 15 项 / uks 全套 / chunks 7 项） | `attempts/models.py:109-154`、`157-237`；`ingestion/models.py:163-188`（含 `chunk_type/source_page/source_bbox/owner_acl/index_version`） | ✅ | 仅 `knowledge_chunks.embedding_dim` 缺（K-16） | — | — |
| A-13 | 12.3〔2816–2817〕 | 所有业务表带 `space_id` + `schema_version` + 时间戳 | `kernel/db/base.py:26-60` 三个 mixin；`tool_policies/audit_logs/llm_call_logs` 等缺 `schema_version` | 🟡 | 「所有业务表」未完全做到；账号表按设计无 space_id（正确） | 逐表补 mixin | S |

### 7.4 12.4 数据治理与隐私〔2819–2888〕

| ID | 需求（章节/行号） | 期望行为 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|---|
| A-14 | 12.4〔2827–2828〕 | 外发必脱敏，`pii_scrubbed=FALSE` 拒绝（代码断言） | `llm_client.py:755-758`（硬断言）；`pipeline.py:636-666`（PII 失败即 task failed）；`platform/pii.py` | ✅ | 检测覆盖不足见 K-30，映射持久化见 K-29 | — | — |
| A-15 | 12.4〔2829–2832〕 | 禁止整批外发 `attempt_events` 明细；只允许单题单人最小上下文或 n≥30 聚合 | 无任何批量外发路径；`peer_aggregate` 未实现 | ✅ | 能力不存在即无从违规（也意味着 4.5 聚合先验未落地） | — | — |
| A-16 | 12.4〔2833–2834〕 | 每次外发留 `space_id/user_id/cost_class/pii_scrubbed/external_task_id` | `tutor/models.py:40-71`（`llm_call_logs` 五字段齐）；`pipeline` 任务 `payload.pii` + `external_task_id` | ✅ | — | — | — |
| A-17 | 12.4〔2836–2853〕 | `external_egress` 白名单、`deny_by_default=true`、新通道必须先改配置 | `platform/egress.py:68-129`（fail-closed 五步）；`llm_client.py:629-647`、`pipeline.py:994-1016` 双点校验 | ✅ | 未注册时「告警后放行」（`llm_client.py:100-110`、`pipeline.py:93-107`）只在单测路径出现，生产由 `platform.startup` 绑定（`platform/module.py:60-66`） | — | — |
| A-18 | 12.4〔2848、2855–2857〕 | `retention_external_days=0` 必须拿到供应商书面条款，否则该通道不得承载个人数据 | `egress.py:194-206` 仅把值写进日志，无「未确认则禁用」的开关 | 🟡 | 合规约束落在文档，不在系统 | 加 `vendor_terms_confirmed` 布尔闸门 | S |
| A-19 | 12.4〔2861–2866〕 | 数据分级留存：L3 在线 24 个月后归档；删空间级联；L0 加密不归档 | 无归档/清理作业；`pii_mappings` 无加密列（K-29） | ❌ | 留存与最小化无法执行 | 归档脚本 + 密钥加密 | L |
| A-20 | 12.4〔2870–2871〕 | 用户可一键导出本人全部 L3 数据（JSON + 原文件） | 无导出接口 | ❌ | 「体面底线」缺失；也影响迁移能力 | 导出 API + 对象存储 | M |
| A-21 | 12.4〔2873–2880〕 | 未成年人三规则：监护人确认后才开拍照/讲解；不作跨用户聚合；成长报告默认简单模式 | `guardian_consent_at` 零引用（T-06）；`peer_aggregate` 无生成代码（A-22）；`growth` 是空壳 | ❌ | 三条全部未落地（分别落在 T-06 / A-22 / A-11 的缺口上） | 门禁 + 模式开关 | M |
| A-22 | 12.4〔2882–2888〕 | 跨用户先验：只到知识点粒度、样本<30 不出、每季度偏差检查、连续两季 >15pp 停用 | `prior_source` 枚举里有 `peer_aggregate`（`attempts/models.py:54-61`），但**无任何生成/检查代码** | 👻 | 8.8/4.5 的聚合先验只有枚举值 | 聚合任务 + 检查作业 | L |

---

## 8. 附注

### 8.1 本报告与既有审计的冲突（以代码为准）

| 既有结论 | 位置 | 核对结果 |
|---|---|---|
| 「E3 复测闭环不存在，`requires_variant_retest` 全仓仅 1 个引用」 | `docs/audits/deadcode.md:296`、`backend-core.md:229` | **已过期**：`planning/module.py:89-139` 已订阅 `attempt.recorded` 并调 `create_retest_task`，`module.py:163-177` 完成装配。本文记为 ✅（K-51） |
| 「`external_egress` 零代码引用」 | `deadcode.md:540` P1-2 | **已过期**：`platform/egress.py` 全量实现并在 tutor/ingestion 两处生效（A-17） |
| 「`canonical_concept_id` 永远 NULL」 | `deadcode.md` / `audits/README.md:92` | **仍然成立**（T-49） |

### 8.2 未核实项（本文不下断言）

1. **K-71 跨学段分别报告**：未逐行核对 `evaluation/dataset.py` 是否携带 `stage_tag` 分组。
2. **7.7 热更项中的「停诊阈值/成熟期切换阈值」**：`defaults.json` 有 `mastery_mapping`，但未确认停诊逻辑（4.4）是否消费同一段配置。
3. **前端侧两个待确认入口**（8.7）：本文只核对后端队列能力，未核对 `frontend/` 是否有两个独立入口页面。
4. **真实 PostgreSQL 上的触发器可执行性**：仓库自认未在真库跑过（`migrations/README.md:38-53`），本文按 SQL 语义判定为「已实现待验证」。

### 8.3 建议的修复顺序（与 §2 一致）

1. **先解锁主链路**：A-04 对象存储 → K-38 二进制解析 → K-34/36/37 钩子 → K-24 失败进队列。这条链不通常，7.2 与 8.3 的验收都无法开始。
2. **再补检索**：K-33 自动 embed → K-16 embedding 缓存 → K-40 pgvector → K-44/45 题目与相似题检索 → K-47 metrics。
3. **然后加治理**：T-12 迁移门禁、K-02 附录 D 扩规则、K-75 JSON Schema、T-44 队列过期。
4. **编排最后做**（K-78/K-86）：在 ToolExecutor 与待确认队列稳定之后再引入 `app/agents/`，否则会重复返工。