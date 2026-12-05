# 共享内核（项目书第 7 章 1134–2043）差距分析

- 对照对象：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md` 第 7 章（7.0–7.8，行 1134–2043）。
- 核对范围：`backend/app/kernel/**`、`backend/app/adapters/**`、`backend/app/modules/{platform,tutor,ingestion}/**`；因为 7.4 / 7.5 / 7.6 的唯一实现在别的模块，额外只读核对了 `app/modules/{attempts,planning,evaluation}/**`（结论中已标出实现位置，不改这些文件）。
- 方法：逐条读实现代码取行号；本机跑门禁与相关测试作为佐证（见 §6 复现命令）。**未改任何代码**，本文是唯一写入产物。
- 判定口径：✅ 已实现（契约要点在代码里成立）/ 🟡 部分（有实现但缺关键要素，或命名/层次与书不一致）/ ❌ 缺失。不确定处标「待确认」，不猜。
- 工作量口径：S = 0.5 人日，M = 1.5 人日，L = 3 人日，XL = 8 人日（单人、含自测）。✅ 行不计工作量。
- 代码快照：2026-12-05 **08:19**（此时间点 `scripts.check_boundaries` 为 192 文件 0 违规）。仓库当时有多个实现在并行落地（`platform/workflow.py`、`platform/tools.py`、`platform/config_schema.py`、`planning/auto_schedule.py` 等在核对期间新增），本文件已按 08:19 状态复核过 7.0/7.4/7.5/7.7/7.8 五节；再往后若有新提交，相关行的「现状」需重取行号。
- 版本说明：本文件 2026-12-05 08:03 曾有一版仅 grep 的速查稿（35 行表格）。本版为逐条读码复核版，纠正了速查稿两处误判：**7.2 异步状态机并无 `FAILED_FINAL/NORMALIZING` 等状态**（`state.py:16-62`），**7.3 的第三路是 metadata 检索而非 tsvector 全文路**（`retrieval.py:329-344`）。

---

## 1. 汇总

| 小节 | 需求条数 | ✅ 已实现 | 🟡 部分 | ❌ 缺失 | V1 缺口数（🟡+❌） | 工作量（人日） |
|---|---:|---:|---:|---:|---:|---:|
| 7.0 单一实现原则与 CI 禁区 | 13 | 8 | 2 | 3 | 5 | 4.5 |
| 7.1 LLMClient | 18 | 11 | 4 | 3 | 7 | 12.5 |
| 7.2 DocumentPipeline | 14 | 4 | 7 | 3 | 10 | 23.0 |
| 7.3 RetrievalService | 10 | 5 | 2 | 3 | 5 | 8.0 |
| 7.4 EvidenceEventStore | 8 | 7 | 1 | 0 | 1 | 0.5 |
| 7.5 SchedulerKernel | 3 | 0 | 3 | 0 | 3 | 3.5 |
| 7.6 EvaluationRunner | 6 | 3 | 3 | 0 | 3 | 5.0 |
| 7.7 ConfigRegistry | 6 | 1 | 5 | 0 | 5 | 2.5 |
| 7.8 WorkflowRunner / ToolExecutor | 10 | 4 | 6 | 0 | 6 | 6.5 |
| **合计** | **88** | **43** | **33** | **12** | **45** | **66.0** |

工作量分布：S ×18（9.0）、M ×16（24.0）、L ×11（33.0）、XL ×0。

一句话结论：**7.4 已基本达标；7.1 缺的是「多进程/对账/入队」这类运行形态而非核心逻辑；7.8 在核对期间已补上 `WorkflowRunner` 与 3 个真实工具，剩余是「审批后恢复」与工具覆盖面；真正的功能缺口在 7.2（云通道占位、状态机终态、PII 还原、worker 部署）与 7.3（无 pgvector、无相似/变式题入口、无检索指标）。7.0 的 CI 门禁存在但漏了 3 类禁区。**

---

## 2. 明细表

> 行号一律指 `项目书` 章节内的行号；「现状」列的文件路径相对仓库根目录。

### 2.1 7.0 单一实现原则与 CI 禁区规则（1139–1158）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.0-01（1146） | 厂商 SDK（openai/anthropic 等）只允许出现在 `adapters/` | `backend/scripts/check_boundaries.py:224-247`（VendorSdkRule，denylist 52-65），CI 接线 `.github/workflows/ci.yml:59-60` | ✅ | — | — | — |
| 7.0-02（1147） | `requests.post(llm_endpoint)` 直连 LLM 端点视为违规 | 无对应规则（`check_boundaries.py:446-453` 现为 7 条：vendor SDK/本地 AI/跨模块/学段供应商分支/agents 写 SQL/attempt_events/迁移写作用域） | ❌ | 绕过 `LLMClient` 的第二种形态（自己拼 HTTP）无静态门禁，只能靠 Code Review | `scripts/check_boundaries.py` 增 `llm-http-direct-call`：`app/modules/` 与 `app/agents/` 内出现 `/v1/chat`、`/v1/completions`、`/v1/embeddings` 字符串字面量 + `httpx`/`requests` 调用的 AST 规则 | S |
| 7.0-03（1148） | pdfplumber/fitz/本地 OCR/本地 embedding 模型禁止 | `check_boundaries.py:248-277`（LocalAiImportRule，denylist 66-83 含 fitz/pdfplumber/torch/transformers/docling/mineru） | ✅ | 与 7.2 步骤 [0]「PyMuPDF 取字符密度」自相矛盾，见 §4 待确认-1 | — | — |
| 7.0-04（1149） | 禁止 `INSERT INTO attempt_events` 绕过 EvidenceEventStore | `check_boundaries.py:418-448`（AttemptEventsSqlRule，白名单 `app/modules/attempts/`） | ✅ | — | — | — |
| 7.0-05（1150） | 禁止 `SELECT * FROM questions WHERE ...` 绕过 RetrievalService（缺 space 过滤） | 无对应规则；`questions` 模块可直接查自己表，其他模块亦无门禁 | ❌ | 跨 space 泄露的静态防线缺失；现有 CrossModuleImportRule 只拦「导入内部模块」，拦不住 `text("select ... from questions")` | `check_boundaries.py` 增 `questions-direct-select`：非 `questions` 模块出现 `questions` 表名的 SQL 字面量即违规 | M |
| 7.0-06（1151） | 禁止 `ORDER BY embedding <=>` 绕过 RetrievalService | 无对应规则；向量排序目前也不在 SQL 里（见 7.3-03） | ❌ | 规则缺失 + 实现本身未用 pgvector，两者同时缺 | 与 7.0-05 同一条规则（`embedding`/`<=>`/`halfvec` 字面量） | S |
| 7.0-07（1152） | `if user.stage == 'college'` 类学段分支禁止 | `check_boundaries.py:322-393`（HardcodedBranchRule，stage_literals 84-95） | ✅ | 只覆盖 `==`/`!=`/`match`；`in`/字典键查表不拦（当前代码未违规） | — | — |
| 7.0-08（1153） | `if provider == 'deepseek'` 类供应商分支禁止 | 同上（provider_literals 96-110） | ✅ | 同 7.0-07 | — | — |
| 7.0-09（1154） | `app/agents/` 下出现 INSERT/UPDATE/DELETE → CI grep 零命中 | `check_boundaries.py:394-417`（AgentRawSqlRule） | ✅ | `backend/app/agents/` **目录仍不存在**（V1 编排器落在 `modules/platform/workflow.py`）→ 规则零命中=空转 | 把规则的目标目录改为可配置（`app/agents/` + `modules/platform/`），或 V1 明确声明该目录 V2 才建 | — |
| 7.0-10（1155） | 未 `pii_scrubbed=True` 不得外发 | 运行时硬断言：`modules/tutor/llm_client.py:734-763`（`enforce_pii_policy`）、`modules/ingestion/pipeline.py:633-666`；**无 CI 规则** | 🟡 | 代码层是硬拒（好），但「新增一个外发点忘了断言」无静态门禁；`external_egress` 白名单只能拦住未白名单通道 | 加 `egress-without-scrub-gate` 规则：凡 import `EgressPolicy`/调用外部 provider 的提交函数，必须同时出现 `enforce_pii_policy`/`pii_scrubbed` 断言（或用统一 `assert_egress_ready()` helper） | M |
| 7.0-11（1156） | `external_api` 工具未声明 `max_cost_per_call` 视为违规 | `kernel/contracts/config.py:70-77`（构造期 ValueError）、`modules/platform/tool_executor.py:509-519`（invoke 期硬拒） | ✅ | 双重防线；现有 3 个工具均非 `external_api`，该防线尚无实战样本 | — | — |
| 7.0-12（1157） | 缓存 key 缺 `space_id` 或 `prompt_version` 视为违规 | 运行时强制：`llm_client.py:786-817`（key = space:task:prompt_version:digest）、`modules/ingestion/retrieval.py:505-523`（显式 `raise`）；**无 CI 规则** | 🟡 | 两处缓存实现自建 key，没有共享 helper，新增缓存仍可能漏；单测有覆盖但门禁无规则 | 抽出 `kernel/cache.py::cache_key(space_id, prompt_version, ...)` 作为唯一构造器 + 规则禁止裸 `hashlib.sha256` 做业务缓存键 | S |
| 7.0-13（1139–1142） | 禁区清单进 CI，Review 直接打回 | CI 三步：pytest → `python -m scripts.check_boundaries` → compileall（`ci.yml:56-63`）；本机实测 `OK: 0 boundary violations (192 files checked)` | ✅ | 规则 7 条（比书多一条「迁移写作用域」，属 8.2 增益）；书禁区 12 条中 6 条有对应规则、2 条仅运行时断言、3 条完全没规则（见上） | 见 7.0-02/05/06/10/12 | — |

### 2.2 7.1 LLMClient — AI 调用唯一出口（1160–1385）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.1-01（1190–1229） | `chat`/`embed` 签名 + `LLMResponse` 十字段（含 provider/cost_credits/fallback_from） | `kernel/contracts/llm.py:53-102`；实现在 `modules/tutor/llm_client.py:288-616` | ✅ | `embed` 无 `cost_class` 参数（内部固定 embedding），与书签名略有出入，不影响语义 | — | — |
| 7.1-02（1182–1185） | 三条网关假设可被观测（OpenAI 兼容 / 回传 model+provider 或至少之一 / `/v1/models` 探活） | `adapters/llm_gateway.py:40-42`（三路径）、`:323-355`（model/provider 从 body 或 `x-*-provider` 头解析）、`:463-505`（probe） | ✅ | 假设成立与否只体现在解析兜底（provider 可能为 None），没有"网关未回传 provider"的显式告警/降级声明 | — | — |
| 7.1-03（1372–1376） | ConfigRegistry 初始化时调一次 `/v1/models`，校验 `space_llm_config` 全部 `model_alias`/`fallback_alias` 存在，不存在告警 | `llm_client.py:242-259` 只探活并记录模型数；别名核对只在**保存预设**时做（`modules/tutor/api.py:644-662`） | 🟡 | 启动期不批量核对已存的行 → 网关换了别名集合后，旧 space 配置要到第一次真实调用才炸（表现为 5xx 熔断，而不是启动告警） | `SqlLLMClient.startup()` 拉 `/v1/models` 后遍历 `space_llm_config` + `config.llm.model_alias/fallback_alias` 做差集并 `logger.warning`/健康端点暴露 `alias_missing[]` | M |
| 7.1-04（1239–1243） | provider 级三态熔断：连续 3 次 5xx/超时；5 分钟滑窗样本≥20 且失败率≥50%；Open 冷却 30 分钟；HalfOpen 放 1 个探测；失败再冷却 60 分钟指数退避上限 4 小时 | `modules/tutor/circuit.py:254-321`（阈值参数 262-278 与书一致）、`:322-374`（acquire/half-open 单探测）、`:391-434`（打开/退避） | ✅ | — | — | — |
| 7.1-05（1249–1250） | 熔断状态进程内 + Redis 双写，多 worker 共享，重启不清零 | `circuit.py:160-222`（RedisCircuitStore）、`:223-250`（`build_circuit_store` 探测失败回落内存并告警） | ✅ | Redis 不可用时静默降级为进程内（有 warning），多 worker 一致性随之失效，属可接受降级 | — | — |
| 7.1-06（1253–1254） | 每次状态变更写 `llm_call_logs.circuit_state` | `llm_client.py:1003-1043`（成功/失败/缓存命中都带 `circuit_state`） | ✅ | 记录的是「本次调用观察到的状态」，不是「状态机跃迁事件」；跃迁只有 logger，无独立表 | — | — |
| 7.1-07（1255–1257） | 熔断只换 provider 不改 task_type 语义；降级必须 `fallback_from` 且前端可提示 | `llm_client.py:831-865`（候选 alias + 归因）、`:442-449`（降级告警） | ✅ | — | — | — |
| 7.1-08（1245–1248） | 延迟不触发熔断，只记 `slow_call` 并告警；样本<20 只看连续失败 | `llm_client.py:986-1000`；`circuit.py:414-423`（窗口条件要求 `sample_count >= min_samples`） | ✅ | `slow_call` 只有日志，没有指标表/计数（16.4 想按 task_type 看慢调用比例需查日志） | — | — |
| 7.1-09（1324–1336） | 缓存边界表：确定性任务精确缓存、公开问答可选语义缓存、对话/解析/诊断一律禁用；语义缓存必须同 space 分片 | `llm_client.py:765-784`（`CACHE_FORBIDDEN_TASK_TYPES` 强制 NONE、SEMANTIC→EXACT 降级并注释隐私理由）、`:786-817`（key 三元组） | ✅ | 语义缓存 V1 明确不做（代码注释即决策），符合 v2.4「缓存只给确定性任务」的收紧口径 | — | — |
| 7.1-10（1326、1330） | 缓存 key 必须含 `space_id`（精确+语义） | `llm_client.py:804-817` | ✅ | — | — | — |
| 7.1-11（1326–1336 隐含） | 缓存应在多 worker 间共享（否则同一 prompt 每进程各付一次钱） | `llm_client.py:140-175`（进程内 `_LruCache`，容量 256）、`:226` | ❌ | 纯进程内 LRU：3 worker = 最多 3 份重复计费；Redis 已可用（`adapters/redis_store.py`）但没接缓存 | `kernel/cache.py` 抽象 + Redis 后端（TTL/版本前缀），key 沿用 `space:task:prompt_version:digest` | M |
| 7.1-12（1227–1228、1314–1320） | 成本字段：`cost_credits` 查不到单价记 NULL 不记 0；`config_registry.pricing` 可热更；月度聚合 `space_cost_monthly` | `modules/tutor/billing.py:151-165`（None 而非 0）、`:88-165`（pricing 查找）、`:168-270`（CostAccountant 聚合含 `unpriced_calls`）；`llm_client.py:1044-1057`（同事务写日志+聚合） | ✅ | 聚合表按 `(space, month, cost_class)` 分列，等价于书的单行多列；`space_llm_config` 无 task_type 维度，见 7.1-17 | — | — |
| 7.1-13（1304–1312、1557–1558） | 网关账单关联 ID + 每月对账（外部账单 vs `parse_tasks.cost_credits`/`llm_call_logs`，偏差>10% 告警） | 全仓无对账实现；`modules/ingestion/README.md:122` 明写「与供应商账单的对账 >10% 告警属于未做」；`llm_call_logs` 只有 `request_id`，无网关 `billing_id` | ❌ | 「失败也计费」「重复提交」两类漏钱无法发现；这是书点名的唯一手段 | 新增 `scripts/reconcile_billing.py`（读网关账单 CSV/API → 按 request_id+月度聚合比对 → 偏差>10% 落 `billing_recon` 表 + 告警），并在 7.1-03 的启动健康里暴露最近一次对账时间 | L |
| 7.1-14（1340–1348） | 网关不可达的 6 步失败处理（0 前置门禁 → 1 幂等重试一次 → 2 跨供应商别名 → 3 能力降级 → 4 非实时入队 → 5 精确缓存 → 6 友好失败） | 1：`llm_client.py:875-933`（同 `request_id` 重试一次）；2：`:831-852`；3：仅预算降级路径 `:839-846`；4：无；5：缓存是**前置命中**不是失败兜底（`:328-357`）；6：`:479-488` | 🟡 | 缺「非实时任务入队」（周报/诊断无处可延后，只能直接失败）；能力降级只能在预算超限时触发，provider 故障时若 `fallback_alias` 未配就直落友好失败 | 4：`kernel/queue.py` + `tutor` 侧 `task_queue` 表（对 task_type 白名单开放）；3：候选列表在熔断全开时按配置追加 `degrade_alias` 并强制 `fallback_from` | L |
| 7.1-15（1342） | 执行前检查必须含 kill switch | LLM 路径从不读 kill switch（`llm_client.py:288-372` 只有 space/egress/PII/预算/熔断）；kill switch 仅在 `tool_executor.py:406-431` | ❌ | 全局「只读/停写」开关关不住 AI 花费：发版/事故时仍可被业务接口烧钱 | `SqlLLMClient.chat/embed` 入口调用 `ConfigRegistry.killswitch`（复用 `kill_switch_key(GLOBAL)` + `llm.*` 语义），命中即 `503 llm_killed`；考虑把「AI 冻结」注册为第 5 级 `killswitch.all_llm` | S |
| 7.1-16（1358–1370） | embedding 走云端、批量≤100、document/query 分开计费、维度锁死、`embedding_cache(sha256)` 去重 | `llm_client.py:491-616`（批量 100，`:539`；两 purpose 分别记账 `:600-614`）；`llm.embedding.dim=1024` 仅在 `defaults.json`；**无 `embedding_cache` 表** | 🟡 | 同一份教材被两个 space 导入会重复付 embed 费（书称「省钱关键」）；维度只靠配置注释，无「改维度需迁移脚本+显式确认」的技术约束 | 建 `embedding_cache(content_hash, model, dim, vector, created_at)` + `LLMClient.embed` 前置查表；维度写入 `embedding_cache` 与 `knowledge_chunks` 并在启动比对不一致即拒绝启动 | M |
| 7.1-17（1263–1274） | `space_llm_config` 主键 `(space_id, task_type)`，含 `prompt_profile`，切模型同步切 prompt 版本 | `modules/tutor/models.py:74-87`：唯一键只有 `space_id`；无 `task_type`/`prompt_profile`；`llm_client.py:669-717` 按 space 单行读取，`prompt_version` 来自 `config.llm` | 🟡 | 无法「tutor 用 A、classify 用 B、vision 用 C」的分任务模型路由；书里学段差异的核心表结构没落地 | 迁移加 `task_type` 列 + 复合主键（Book 1273）；`_space_model_config` 按 `task_type` 取行并回退 space 默认；保留 `prompt_profile` 列 | M |
| 7.1-18（1378–1385） | 管理后台：三档预设、`max_tokens` 覆盖、本月用量成本可查；用户拿不到 Key/base_url/他人配置 | `modules/tutor/api.py:474-535`（cost/calls）、`:569-700`（models/config 读写）；`SpaceLLMConfigState` 不含任何密钥字段 | ✅ | 预设档位以 alias 形式配置（经济/均衡/高质量靠 alias 命名约定），前端固定三档由 UI 保证 | — | — |

### 2.3 7.2 DocumentPipeline — 文档解析唯一入口（1389–1573）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.2-01（1413–1436） | 三层路由决策表：L1 教育专用 / L1-b 整卷建库 / L2 中文通用 / L2-b 兜底 / **L3 人工**，全部按配置选通道 | `modules/ingestion/routing.py:50-143`（`select_route`，只认配置里的逻辑通道名）、`pipeline.py:555-604`（primary→fallback→text_passthrough 候选链） | 🟡 | ① L3 人工兜底完全缺失：无 `pending_confirmations` 交互（`grep -i confirm modules/ingestion` 零命中）；② 通道实现是占位：`adapters/parse/registry.py:26-33` 四个逻辑通道映射到占位 adapter，`text_passthrough` 是唯一真实现 | L3：`_fail_task` 里对「全部通道失败/低置信」建待确认单并回写到任务 payload；通道：`int-cloud-parse` 落地后补 `parse_providers.*` 的 live 通道 | L |
| 7.2-02（1416） | 步骤 [0] 页面级分类器：本地纯启发式（PyMuPDF 取文本层字符密度 + 图像清晰度） | 无分类器；`page_type` 只从 `doc_metadata["page_type"]` 读（`pipeline.py:1350-1356`），路由里的 `page_type` 字段（`routing.py:42`）无人填 | ❌ | 路由决策的第一层输入为空 → 扫描件/文本件无法自动分流；且该要求与 7.0 的 fitz 禁令冲突（待确认-1） | 若确认允许本地 PyMuPDF：`modules/ingestion/preclassify.py` 产出 `{page_type, text_density, sharpness}` 写 `doc_metadata`，并把 fitz 加进 7.0 denylist 的**例外目录**（仅 ingestion 预处理且不在外发路径） | L |
| 7.2-03（1437–1468） | 路由配置热更、`parse_routing` 只放逻辑通道名、供应商/密钥在 `parse_providers`、禁止业务代码出现厂商 SDK | `kernel/config/defaults.json`（`parse_routing` / `parse_providers` / `stage_profiles`）、`adapters/parse/registry.py:49-147`（装配 + `ProviderDisabled` 语义）、`adapters/parse/config.py`（HTTP 通用适配器，凭证只从配置来） | ✅ | 占位通道问题归 7.2-01 | — | — |
| 7.2-04（1476–1482） | 异步状态机：`PENDING→SUBMITTED→POLLING→SUCCEEDED→NORMALIZING→DONE`，分支 `CONFIDENCE_RETRY`、`FAILED_RETRYABLE`、任意态 24h→`FAILED_FINAL` | `modules/ingestion/state.py:16-62`：只有 `queued/submitted/polling/succeeded/failed/cancelled`；跃迁表 39-62 显式校验 | 🟡 | 缺 `NORMALIZING`/`DONE`（规范化+落库混在 `_step_poll` 的 succeeded 分支里，`pipeline.py:907-991`）；缺 `FAILED_RETRYABLE/FAILED_FINAL` 区分（全落 `failed`，只能靠 `attempt_count` 与 `error_code` 反推）；无 `CONFIDENCE_RETRY` 态（用 `payload.confidence_retry_used` 标记，`pipeline.py:872-896`） | `state.py` 补状态与跃迁；`_step_poll` 拆出 `_step_normalize`（succeeded→normalizing→done）；失败分 `failed_retryable`（可重提）与 `failed_final`（进待确认） | L |
| 7.2-05（1482） | 任意态 24h 未完成 → `FAILED_FINAL` + 进待确认队列 + 通知用户 | `pipeline.py:1029-1044`（`_sla_exceeded` → `_fail_task("sla_exceeded")`）；无待确认、无通知 | ❌ | SLA 到点只是失败，用户侧看不到「需要人工介入」，前端只能看到 failed | 同 7.2-01：`sla_exceeded` 时 `PendingConfirmationService.create(kind="parse_failed")` + 事件 `parse.failed_final` 供通知模块消费 | M |
| 7.2-06（1484–1493） | Worker 职责：API 只建任务即返回；独立 ParseWorker/PollWorker/ReconcileWorker 从队列领活；DB 为唯一真源；不支持的幂等只能人工核对 | API 侧合规：`pipeline.py:343-420`（`enqueue` 只落库，`:418` 预算预检）；worker：`worker.py:51-100`（`run_once` 扫描 due 任务）+ `:125-141`（`_loop` 常驻）+ `:144-181`（`--with-services` 单次带服务） | 🟡 | ① 三个 worker 合成一个「扫 due 任务」的 CLI，`ReconcileWorker` 没有（崩溃/丢消息只能等 SLA 到期全量失败）；② `_loop` 走 `build_runtime()`，**PII scrubber 与 `LLMClient` 均不可用**（只有 `--once --with-services` 有服务），常驻模式跑在线通道会直接失败；③ `docker-compose.yml` 只有 postgres/redis/backend，无 worker 服务 | `worker.py:125` 改为按 `--with-services` 装配同一 ModuleRegistry；新增 `--reconcile` 模式（扫超 SLA/SLA 内无推进任务）；compose 增 `worker` 服务（同一镜像，`command: python -m app.modules.ingestion.worker --interval 5 --with-services`） | L |
| 7.2-07（1495–1497） | 同一 `doc_id`+`parse_generation` 只允许一个活跃 `task_id`（部分唯一索引，排除终态） | `modules/ingestion/models.py:100-107`（`uq_parse_tasks_active_doc_gen`，`postgresql_where`/`sqlite_where` 排终态）、`pipeline.py:407-416`（IntegrityError 竞态返回既有任务） | ✅ | — | — | — |
| 7.2-08（1499–1501） | `idempotency_key = sha256(doc_id + parse_generation + channel_name)`，不含任何 LLM 输出；轮询/重提记 `attempt_no` 与 `cost_credits`；重试前先查是否已计费 | `pipeline.py:1328-1329`：`f"{source_type}:{source_id}:{parse_generation}"`，**缺 channel**；`attempt_count` 有（`:681-685`、`:755-759`）；`cost_credits` 每次轮询累加（`:788-792`） | 🟡 | 不含 channel 导致「换 fallback 通道重提」复用同一个 key（与书相反：书是要按通道区分才能各自记账/核对）；「重试前查是否已计费」未实现（只在成功后累加，失败计费靠 provider 返回值） | key 加 `channel`；重提前查询同 doc+gen 的 `cost_credits > 0` 则要求人工确认（写 `payload.requires_manual_confirm=True`） | S |
| 7.2-09（1503–1524） | `ParsedDocument` 新增 8 字段（channel_used/router_decision/page_bboxes/external_task_id/cost_credits/pii_scrubbed/parser_confidence + root_sha256） | `kernel/contracts/document.py:43-60` 全字段齐；`pipeline.py:1223-1252` 逐字段填充（含 `router_decision` 从 `payload` 回读） | ✅ | — | — | — |
| 7.2-10（1526–1539） | PII：外发前正则+NER → `[PII_i]` 占位符；映射 `pii_mapping(doc_id, token, plaintext_enc)` 存本地且明文服务端密钥加密；脱敏版只用于外发、入库用还原版；`pii_scrubbed=False` 一律拒绝外发；例外开关需管理员+审计 | `pipeline.py:633-666`（外发前 scrub + 失败即 `pii_scrubbed_required`）、`:918-932`（入库前 restore）；`modules/platform/pii.py:101-110` restore 依赖**进程内** `_plaintext_by_placeholder`；`modules/platform/models.py:271-290` `pii_mappings` **只存 entity_hash，无明文列** | 🟡 | 还原不可跨进程/重启：API 进程 scrub、worker 进程 restore 时明文表为空 → 入库保留占位符（数据污染）；书要求的 `plaintext_enc` 加密列没有；NER 未实现（`DETECTORS` 仅正则，中文姓名依赖标记） | `pii_mappings` 加 `plaintext_enc`（`APP_PII_KEY` 派生 Fernet），`RegexPiiScrubber.restore` 改查库（带 space 校验）；worker 侧构造 scrubber 后先 `flush()` 再 restore | L |
| 7.2-11（1541–1558） | 预算门禁：提交前查 `space_cost_monthly` 预估余额；超 `per_doc_max_credits` 直接拒；`warn_at` 推一次提醒；100% 按 `on_exceed`（默认降免费档）；月度对账偏差>10% 告警 | `pipeline.py:1046-1116`（预估 + 单文档上限 + 月度超限）、`:1118-1157`（`on_exceed` 实现 `degrade_to_free_tier`）、`:1158-1164`（找 free_tier 通道） | 🟡 | ① `warn_at` 只写进 payload（`:1098`）从不推送提醒；② 月度对账缺失（同 7.1-13）；③ `on_exceed=ask_user/reject` 未区分实现（都走失败） | warn_at：达阈值时经事件/通知降级为一条 `budget.warn` 审计 + 站内提醒；对账见 7.1-13；`ask_user` 走待确认单 | M |
| 7.2-12（1560–1566） | 切块 + contextualize（走 LLMClient、计 text 成本）+ 批量 embed（异步、≤100/批）+ `sha256` 去重缓存 | `modules/ingestion/chunking.py:28-74`（混合切块 + 数学块识别）、`pipeline.py:934-952`（落 chunks）；embed 只有**单块同步接口** `pipeline.py:1255-1284`（一次 1 条） | 🟡 | 无 contextualize（不做分段上下文补全，检索质量与成本口径都不符书）；embed 未进异步任务、非批量、无去重缓存（同 7.1-16） | `_step_normalize` 后置 `embed_pending` 队列任务，按 100/批调 `LLMClient.embed(DOCUMENT)`；contextualize 作为切块后处理（计入 text 预算，受 killswitch/预算门禁约束） | M |
| 7.2-13（1568–1573） | 学段适配 `ParseProfile` 由 space 配置决定（初中/高中开手写、关论文；大学 `latex_heavy` + 允许 arXiv 结构 + 更高单文档上限） | `modules/ingestion/options.py:132-151`（`stage_tag` → `stage_profiles[stage].parse_profile` → 顶层 `parse_profile`，全配置驱动）、`routing.py:134-137`（`latex_heavy` 等下发到决策） | ✅ | 配置项齐（`defaults.json:stage_profiles.middle/high/college`），但「更高 per_doc_max_credits」需 space 覆盖 `budget` 段，默认未按学段差异化 | — | — |
| 7.2-14（1424–1427） | 落库钩子 A 题库导入 / B 知识库 / C 错题拍照 / D 用户贡献 | 只实现 B：`pipeline.py:954-991`（`repo.replace_chunks` 写 `knowledge_chunks`） | ❌ | 三个业务钩子全空：解析结果无法变成题目、错题、贡献；`questions`/`pending_confirmations`/`question_contributions` 均未接线 | `pipeline._step_normalize` 后发 `document.parsed` 事件（含 `router_decision`、`page_bboxes`、`external_task_id`），由 questions/attempts 各自订阅落自己的表（保持 7.0 单一写入口语义） | L |

### 2.4 7.3 RetrievalService — 检索唯一入口（1577–1636）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.3-01（1585–1606） | 契约三方法：`search(scopes, top_k, filters, rerank)`、`find_similar_questions`、`find_variant_questions` | `kernel/contracts/retrieval.py:49-66`：ABC 只有 `search(top_k, filters)`；`find_similar_*`/`find_variant_*` 全仓 0 命中；`modules/ingestion/retrieval.py:126-137` 实现同签名 | 🟡 | 相似题/变式题两个核心业务入口不存在（导师「找同类题」只能自己写 SQL → 违反 7.0）；`scopes` 只作为 filter 传（`RetrievalFilters.scopes`），`rerank` 无参数 | 契约补三方法 + `scopes`/`rerank`；`HybridRetrievalService` 实现 similar（同知识点向量近邻）与 variant（同知识点不同情境，`difficulty_delta`），题目侧走 questions 模块 contract | L |
| 7.3-02（1610–1611） | 三路召回（向量 + 全文 tsvector/pg_trgm + 关键词）+ RRF 倒数秩融合 | `retrieval.py:193-228`（三路装配）、`:244-269`（keyword=ILIKE）、`:271-327`（vector）、`:329-344`（metadata）、`:347-396`（RRF，`rrf_k` 可配，权重可配） | ✅ | 第三路是 metadata 过滤而非 tsvector 全文；书里「全文」与「关键词」并列，这里合并成 ILIKE 一路（注释 `:253-256` 明说「可改 tsvector」） | — | — |
| 7.3-03（1612–1614） | pgvector HNSW `m=16, ef_construction=128`、查询 `hnsw.ef_search=100`、≥0.8 启 iterative scan、embedding 存 `halfvec` | 仅 V2 迁移占位：`backend/alembic/versions/003_pgvector_embedding_vec.py:13-31`（`embedding_vec halfvec(1024)` + HNSW 索引，注释明确「V1 不写、不读」）；V1 向量路是「取 50 行 + Python cosine」（`retrieval.py:311-327`） | ❌ | 无索引可用 → 数据量上去后向量路线性扫描；`halfvec` 列空置；无 `ef_search`/iterative scan 设置 | 把 `003` 从「V2 预留」提升为 V1：写入 `embedding_vec`（由 `embedding` 回填），`_vector_route` 改 `ORDER BY embedding_vec <=> $1`，保留 SQLite 的 Python cosine 作为测试后端 | M |
| 7.3-04（1615） | 空间过滤在 SQL 层，不在应用层 | `retrieval.py:398-403`（`_scope_query`，每条路都从它起手）、`:435-461`（缓存命中再校验 space） | ✅ | — | — | — |
| 7.3-05（1616） | 重入文档用 `source` 唯一键 + 事务替换 chunks，避免版本残留 | `pipeline.py:954-962`（`repo.replace_chunks` 带 `index_version`/`parse_generation`） | ✅ | — | — | — |
| 7.3-06（1617–1618） | embedding 走云端；`sha256(content)` 命中 `embedding_cache` 不重复调用 | `pipeline.py:1270`（云端 embed）；**无 `embedding_cache`**（同 7.1-16） | 🟡 | 同一教材跨 space 重复付费；检索侧 query embed 每次真调（无 query 向量缓存） | 随 7.1-16 一起做；检索侧对 `(space, query_hash, model)` 加短 TTL 缓存 | S |
| 7.3-07（1625–1628） | 语义缓存/检索缓存 key 必带 `space_id`，向量检索在同 space 分片内；单测覆盖「两 space 语义≥0.95 不同 prompt 不互命中」 | `retrieval.py:505-523`（key 含 space/index_version/prompt_version/filters，缺 space 直接 `ValueError`）、`:435-461`（复用前校验每条 chunk 的 space）；单测见 `backend/tests/modules/test_ingestion.py` | ✅ | 语义缓存 V1 不启用，故只验了「精确检索缓存」的隔离 | — | — |
| 7.3-08（1629–1633） | 候选不足不许放宽过滤（宁可返回 3 条） | `retrieval.py:398-434`：过滤只做加法（scope + filters），无任何「候选不足则去掉 space/质量等级」的分支 | ✅ | — | — | — |
| 7.3-09（1634–1636） | 每次调用记 `retrieval_metrics(space_id, route, candidate_count, rerank_calls, llm_rerank_cost)` | 无该表；只有 `SearchResult.routes` 的临时字典（`retrieval.py:186-221`），不进 DB、无 rerank 字段 | ❌ | 检索成本/召回质量无法回溯，8.5 预算与 16 验收都取不到数 | 建 `retrieval_metrics` 表（月分区，同 `llm_call_logs` 策略）+ `search_with_meta` 落一行；加 `GET /metrics/retrieval` 只读接口 | M |
| 7.3-10（1594） | `rerank: bool` + 云端 rerank 计费可见 | 无 rerank 步骤，RRF 是最终排序（`retrieval.py:347-396`） | ❌ | 书的「重排」能力缺失；云端 rerank 的成本口径（`llm_rerank_cost`）无处记 | 在 RRF 后加可选 `llm.rerank`（走 `LLMClient.chat(task_type=RERANK)`），成本进 `retrieval_metrics.llm_rerank_cost` | M |

### 2.5 7.4 EvidenceEventStore — 作答证据唯一写入口（1638–1737）

> 实现不在 `app/modules/{platform,tutor,ingestion}`，而在 `app/modules/attempts/`（契约在 `kernel/contracts/evidence.py`）。

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.4-01（1646–1663） | 三方法：`record_attempt` / `record_retest`（自动 `is_retest`+`parent_attempt_id`）/ `get_evidence_chain(user, kp)` | 实现为 `record` / `correct` / `list_events`：`modules/attempts/service.py:873`、`:955`、`:1070`；契约 `kernel/contracts/evidence.py:145-162` 只有 `record`/`correct` | 🟡 | 命名的三处偏离（重测靠调用方传 `is_retest`+`parent_attempt_id`，有校验 `evidence.py:104-113`）；**`get_evidence_chain` 按知识点取链不存在**（`list_events` 是按 space/时间分页） | 契约补 `record_retest`/`get_evidence_chain`（薄包装在 store 上），`list_events` 加 `knowledge_point_id` 过滤 | S |
| 7.4-02（1665–1673） | 五条强制校验（space 必填 / L2-L4 必须 E3 / 看解析后不得 E1/E4/E5 / retest 必带 parent / E3 自动触发复测入队） | `modules/attempts/evidence.py:84-140`（前四条 + calibrated 禁用 + duration/confidence 校验）；`service.py:624-643`（space 校验）；E3 入队 `modules/planning/module.py:102-180`（`AttemptRecordedHandler` 订阅 `attempt.recorded`，payload 带 `requires_variant_retest`；订阅点在 `:269`） | ✅ | — | — | — |
| 7.4-03（1677–1680） | 同一 `(user, kp)` 状态更新用 `pg_advisory_xact_lock(hashtext(...))` 串行化（或乐观锁），并发用例进单测 | `service.py:676-696`（PG 走 `pg_advisory_xact_lock`，SQLite 走进程内 `_KeyedLocks` `:137-163`）；`:903-914` 锁内先查幂等 | ✅ | — | — | — |
| 7.4-04（1681–1683） | `client_attempt_id` 幂等，`UNIQUE(space_id, user_id, client_attempt_id)` | `modules/attempts/models.py:79-84`（唯一约束）、`service.py:903-907`+`:934-942`（先查 + IntegrityError 兜底幂等返回） | ✅ | — | — | — |
| 7.4-05（1684–1686） | 更正不改历史行，写 `corrects_attempt_id` 反向事件，状态重算 | `service.py:955-1069`（只允许更正非更正事件、同题同人、期望结果取反） | ✅ | — | — | — |
| 7.4-06（1688–1728） | 核心字段齐（evidence_weight NOT NULL / weight_source / hint_detail / parser_confidence / soft_evidence_weight / external_task_id / estimator_version / corrects_attempt_id） | `models.py:106-151` 全字段在，含 CHECK 约束；权重由 store 按六档表填（`evidence.py:35-58` + `EVIDENCE_WEIGHTS`） | ✅ | — | — | — |
| 7.4-07（1670、1671） | `space_id` 缺失直接抛异常；`viewed_solution_before_answer=True` 不得 E1/E4/E5 | `service.py:624-643`；`evidence.py:110-122` | ✅ | — | — | — |
| 7.4-08（1673） | E3 写入后自动触发变式/延迟复测任务入队 | `modules/planning/module.py:102-180`（`AttemptRecordedHandler._create_retests` 幂等建任务，`reason="E3"`，24h 到期）；事件由 `attempts/service.py:944` 发布 | ✅ | — | — | — |

### 2.6 7.5 SchedulerKernel 与 6.2 的衔接（1739–1762）

> 实现不在本次指定目录，在 `app/modules/planning/`（契约在 `kernel/contracts/scheduler.py`）。

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.5-01（1744–1757） | `ReviewScheduler` 三抽象方法：`compute_due` / `apply_structural_boost` / `allocate_daily_batch` | `kernel/contracts/scheduler.py:64-122`：`ReviewScheduler.schedule/next_due` + 独立的 `SchedulerKernel.fixed_interval_due/prereq_gap/allocate_daily_batch`；实现 `modules/planning/scheduler.py:71-196`、`:422-511` | 🟡 | 方法名与书不一致（书 6.2 明确叫 `compute_due`/`apply_structural_boost`，见书 1000、1071、3040）；**`apply_structural_boost` 完全缺失**：`prereq_gap` 只被选题器消费（`planning/selector.py:151-161`、`:248`），复习批次分配只看 `candidate.priority`（`planning/capacity.py:83-87`） | 契约补 `compute_due`（`schedule` 的别名）+ `apply_structural_boost`；`allocate_daily_batch` 前先跑 boost（`priority -= prereq_gap` 型抑制），把结果写进候选 metadata 供下钻 | M |
| 7.5-02（1759–1762） | V1 = 固定间隔 + 先修/考试优先级叠加 + 容量账本；FSRS 仅独立 PoC，不并存 | `planning/scheduler.py:114-136`（固定间隔，读配置 `intervals_days`/`interval_scale`）、`:181-195`（容量配给）、`:196-291`（`allocate_with_report` + ledger）；FSRS 隔离在 `backend/app/offline/`+`requirements-offline.txt` | 🟡 | 「先修优先级叠加」只在选题侧（question selection），未进复习排程；其余（容量账本、FSRS 隔离）成立 | 同 7.5-01，把 prereq_gap 抑制接进 `allocate_with_report` | M |
| 7.5-03（1071、1077–1078） | `due_at` 可下钻：固定间隔步级 + 结构性 boost + 容量裁剪三要素可解释，日志字段第一版埋全 | `planning/capacity.py:83-87`（排序键含 `due`/`-priority`）；`scheduler.py:299-459` 已有考试 `exam_prep_boost_days` 与 `TimeLedger` 时间账本，但**先修抑制的 boost 分量仍无**，也无裁剪原因字段（`capacity_snapshot` 只给配额/已用/剩余） | 🟡 | 出问题只能看到「due_at 变了」，看不到哪一层改的；书把这条列为验收前提（同 7.2 的 router_decision） | `CapacityReport` 增 `boost_by_candidate`/`clipped[]`/`rule_step`，`review.scheduled` payload 带三要素 | S |

### 2.7 7.6 EvaluationRunner 与 `app/modules/evaluation` 的对应（1764–1845）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.6-01（1781–1794） | `run_benchmark(dataset, models, cold_start_splits)` + `shadow_compare(alias, candidate, window_days)`（三档全胜 + ECE 相对降 ≥15% 且绝对 ≤0.05 才放行） | `modules/evaluation/runner.py:55-144`（`OfflineEvaluationRunner.run(EvaluationRequest)`）；`modules/evaluation/contracts.py:300-315` 明确「V1 不做 shadow_compare」 | 🟡 | 接口名不同（`run` vs `run_benchmark`，参数收进 request 对象，语义等价）；影子对比整块缺失 → 16.2 的放行门槛在 V1 只能人工看离线报告 | `run_benchmark` 作为薄别名；`shadow_compare` 单独实现（读生产窗口 `attempt_events` 重放候选模型，输出 `ShadowReport`，只读不写） | M |
| 7.6-02（1766–1777） | 离线统一走 PyEdmine，pyKT 仅补充，不进请求链路 | `modules/evaluation/adapters.py:300-315`（PyEdmineAdapter）、`:83-86`（可选依赖登记）、懒加载 `OptionBackend`；进口在 `contracts.py:9` 注明「不进生产镜像」 | ✅ | `PyEdmineAdapter` 目前只到 triples 适配层，训练/推理标 V1 接口（`BackendNotReady`，`contracts.py:134-143`） | — | — |
| 7.6-03（1796–1806） | 候选清单：规则贝叶斯（基线）/ pyBKT≥1.5 / EduCDM（DINA/MIRT/NCDM/ICD/KaNCD）/ csKT / py-irt / StanBKT | `contracts.py:77-86`：`SUPPORTED_MODELS = rule_beta, majority, pybkt, py_irt, pyedmine`；无 `dina/icd/cskt/stanbkt` 独立项（EduCDM/csKT 只能借 `pyedmine` 统一底座表达） | 🟡 | StanBKT 的后验覆盖率来源缺失（书用它给 4.6 的 uncertainty 提供统计学依据）；EduCDM 具体模型无法按名选择；`majority` 是书里没有的额外基线（无害） | 在 `SUPPORTED_MODELS` 增 `dina/icd/cskt/stanbkt`，`pyedmine` 适配层做子模型路由；StanBKT 输出 `posterior_width` 回流 `user_knowledge_states.uncertainty` 的校准参照（离线脚本） | L |
| 7.6-04（1815–1824） | 报告 AUC（三档）/ ECE（相对降≥15% + 绝对≤0.05 + bootstrap 下界）/ 后验覆盖率（±8pp）/ 校准单调性（破单调即否决）/ 小样本稳定性 / **跨学段泛化（middle/high/college 分别报告）** | `modules/evaluation/metrics.py:82-115`（AUC）、`:191-235`（ECE）、`:363-424`（bootstrap）、`:236-270`（单调性）、`:276-330`（覆盖率）；`runner.py:330-368`（告警） | 🟡 | 前五项齐（含 bootstrap 区间与下界判定）；**跨学段分报告缺失**：`grep stage modules/evaluation` 零命中，报告无按学段切片维度 | `EvaluationRequest` 加 `group_by_stage`，`runner._evaluate_model` 产出 per-stage 子报告 + 汇总告警 | S |
| 7.6-05（1837–1845） | 冷启动三档 `seqEnd5` / `queNum5` / `double_cold`（采用 PyEdmine 定义） | `contracts.py:39-64`（三档 + 定义文案）、`runner.py:71-144`（每档单独跑） | ✅ | — | — | — |
| 7.6-06（1831–1835） | `torch`/`fsrs-optimizer` 只允许出现在离线脚本，不得进生产 requirements | `backend/requirements-offline.txt:17-29`（fsrs/torch 隔离说明 + 只列离线包）、`backend/requirements-eval.txt:8-9,42`（明写 torch 不进该文件）；生产 `pyproject.toml` 无 torch | ✅ | — | — | — |

### 2.8 7.7 ConfigRegistry — 配置热更新唯一入口（1847–1893）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.7-01（1849–1855） | 三层：① 配置策略软热更（V1 实现）② 算法插件化 ABC + Schema 热替换 + 灰度（V1 仅定义接口）③ 数据结构演进 Alembic + JSONB 扩展槽（V1 实现） | ① `kernel/config/registry.py:46-245` + `modules/platform/config_service.py:39-317`（DB 回填/版本/回滚/审计）；③ Alembic 迁移齐（含 `config_versions`）；② **无任何插件化 ABC**（`grep AlgorithmPlugin kernel/contracts` 零命中） | 🟡 | ②层接口连「仅定义」都没做；将来换估计算法/调度算法时没有约定好的替换点 | 在 `kernel/contracts/` 加 `AlgorithmPlugin`（`name`/`version`/`schema`/`activate`），V1 只定义不启用 | S |
| 7.7-02（1857–1865） | 六类热更项：导师 Prompt+L0–L4 阈值 / AQSE 权重 / 每日负荷 / 模型路由 / 固定间隔+`interval_scale`+`mastery_mapping`+结构性 boost 权重 / 停诊阈值+成熟期切换阈值 | `kernel/config/defaults.json` 已含：`tutor.l0_l4_thresholds`、`aqse.weights`、`capacity.*`、`llm.*`、`scheduler.intervals_days/interval_scale`、`mastery_mapping.*`、`stage_profiles.*` | 🟡 | 「结构性 boost 权重」无配置键（对应 7.5-01 缺实现）；「停诊阈值 / 成熟期切换阈值」无对应键（`grep` 关键词「停诊」与「mature」均零命中，仅有 `mastery_mapping.proficient_*` 近似） | 补 `scheduler.structural_boost.{prereq_suppression,...}` 与 `scheduler.stall_days` / `mastery_mapping.mature_*`，并在对应实现里消费 | S |
| 7.7-03（1869–1880） | `get(space_id, section, version)` + `current_version` + `publish(rollback_of=)` + `rollback(to_version)` | `registry.py:88-117`（`get` 无 `version` 参数）、`:136-140`（`get_version`）；`config_service.py:121-129`（`publish`）、`:131-144`（`rollback`，`extra_detail.rollback_of`） | 🟡 | `get(version=...)` 的历史读能力缺失（回滚只回写「最新」，无法按版本号读旧配置做 diff）；`publish` 返回的是内存 registry version，而 `config_versions.version` 是另一个自增号，两个 version 并存易混淆 | `get` 加可选 `version`；`publish` 返回 `config_versions.version` 并在文档里明确「registry_version 仅供缓存失效」 | S |
| 7.7-04（1882–1883） | publish → version+1 → 旧缓存条目自然失效 → 下一请求用新配置，无需重启 | `registry.py:148-172`（`set_override` 深合并+版本自增+listener 通知）、`:212-241`（listener 隔离异常） | ✅ | — | — | — |
| 7.7-05（1885–1887） | 多 worker 一致：每请求入口 `current_version()`，1 秒 TTL 回源 DB；版本变化最坏 1 秒生效，不需要 pub/sub | `registry.py:202-210`（TTL 到期调 `version_source`）、`:23`（`DEFAULT_TTL_SECONDS = 1.0`） | 🟡 | `version_source` 默认是 `lambda: self._version`（`:75-77`）＝恒等，**没有注入 DB 版本源**；`platform` 只做 `backfill`+listener（`config_service.py:56-90`），多进程下别的 worker 改了配置，本进程 1s TTL 也读不到 | `platform` 启动时注入 `version_source = lambda: SELECT max(version) FROM config_versions`（异步不可用则做 1s 本地缓存 + 同步探针），并把 `ConfigRegistry(version_source=...)` 接线写进 `main.create_app` | S |
| 7.7-06（1889–1893） | `spaces.settings` 用 JSON Schema 强校验，只允许预定义字段；新增配置项必须改 Schema + 迁移 | Schema 引擎已落地：`modules/platform/config_schema.py:36-411`（SectionSpec/FieldSpec + `validate_section`），并在 `config_service.py:22,165` 接入 `config_registry` 段的热更校验；但 `spaces.settings` 仍是自由 dict：`modules/identity/schemas.py:185-194`、`identity/api.py:171-186` 无任何校验 | 🟡 | 引擎有了、**目标接错**：书要求校验的 `spaces.settings`（学段/预算/PII 策略的宿主）仍未过 Schema，拼错 key 依然静默无效 | 让 `identity.update_space` 复用 `config_schema.validate_section`（或为 `spaces.settings` 建 `SETTINGS_SCHEMA`），补「非法 key → 422」用例；前端表单从同一 Schema 生成 | S |

### 2.9 7.8 WorkflowRunner / ToolExecutor（1895–2040）

| 需求（行号） | 期望 | 现状（文件:行号） | 状态 | 差距 | 建议落点 | 工作量 |
|---|---|---|---|---|---|---|
| 7.8-01（1902–1917） | `WorkflowRunner.run(workflow, ctx)` + `request_approval`：interrupt 前不准写、恢复后节点从头跑、写操作必须经确定性校验器或待确认队列 | 已有实现：`modules/platform/workflow.py:359-586`（逐步经 `ToolExecutor.invoke`、`max_steps`/wall-clock/`max_cost_credits` 三重预算、plan 指纹去重），HTTP `platform/api.py:477-500`（`POST /workflows/run`），`module.py:96-113` 注册为服务 | 🟡 | ① **审批后没有恢复执行**：遇 `awaiting_approval` 即停（`workflow.py:453-459`、`:527-537`），accept 只改票据（`api.py:295-332`），无 resume 端点；② 若用「再跑一遍」当恢复，会被 plan 指纹去重拦成 duplicate（`workflow.py:402-410`）→ 与书「恢复后节点从头跑」冲突；③ 「interrupt 前不写」靠委托 `ToolExecutor` 的审批分支保证，节点层无显式断言 | 加 `WorkflowRunner.resume(approval_ticket_id)`（按 ticket 找回 plan + 已完成节点，跳过它们继续），去重窗口对 resume 放行；节点层加「approval 未 resolve 时禁止副作用」断言 | L |
| 7.8-02（1932–1953） | `tool_policy` 表字段齐 + **两条部分唯一索引**（全局 `space_id IS NULL` 唯一、空间覆盖 `(tool_name,space_id)` 唯一） | `modules/platform/models.py:301-345`：单条 `UniqueConstraint(tool_name, space_id)`；注释（304-306）自认「用单唯一约束 + 服务层 NULL 检查替代」 | 🟡 | PG 下 NULL 互不相等 → 可为同一工具插入多条全局策略，`_resolve_policy` 取到哪条看插入顺序；服务层 NULL 检查在 `register_policy` 内存里，挡不住并发/直连 DB | 加两条部分唯一索引（`Index(..., postgresql_where=space_id.is_(None), unique=True)` 与空间版），Alembic 迁移 + 唯一冲突测试 | S |
| 7.8-03（1955–1968） | 幂等键 = `hash(workflow_id + node_id + tool_name + deterministic_target_id)`，绝不含 LLM 输出；`config_version` 移出幂等键改记 snapshot；执行前查同键且 `status='completed'` → 跳过返回原结果 | `tool_executor.py:800-830`（模板渲染 + `_safe_format` 保留未知占位符 + 散列）、`:520-524`（用策略里的模板）、`:556-575`（completed/awaiting 复用）、`:631`/`:691`（`config_version_snapshot` 记录） | 🟡 | 键的构造与审计栏位正确；但 `models.py:148` 的 `UniqueConstraint("idempotency_key")` **没有 `WHERE status='completed'` 过滤**，与书相反：失败的任务占用同一 key，重试时 `_execute` 插入撞唯一约束→被 `except` 捕获成 `tool_error`（`tool_executor.py:694-724`），**失败后无法重试** | 把唯一约束改成部分唯一索引（`postgresql_where=status=='completed'`）+ 失败行改为 `UPDATE` 或加 `attempt_no` 进键；补「失败后重试成功」用例 | M |
| 7.8-04（1970–1983） | kill switch 四级（tool/agent/space/global），存 `config_registry` 并镜像 Redis；`invoke()` 每次直读、**不经本地缓存**；长工作流每节点再查一次 | `kernel/contracts/config.py:33-52`（四级 + key 构造）；`tool_executor.py:197-421`（候选 key、Redis 预取、`is_killed` 直读合并 memory→redis→config）、`:438-465`（invoke 第一步）、`:274-344`（set + 审计）；`WorkflowRunner` 每步都调 `invoke`（`workflow.py:448`），节点级复查因此成立 | ✅ | 「AI 花费」这条路径仍不查 kill switch（见 7.1-15），属另一条链路的缺口 | — | — |
| 7.8-05（1985–1987） | `app/agents/` 下出现 `INSERT` / `UPDATE` / `DELETE` 零命中，进 CI | `check_boundaries.py:394-417`（AgentRawSqlRule）；CI `ci.yml:59-60` | ✅ | `app/agents/` 目录尚不存在，规则空转（同 7.0-09） | — | — |
| 7.8-06（1989–1991） | `external_api=TRUE` 必须声明 `max_cost_per_call`，调用前过 7.2 预算门禁；未声明直接拒绝 | 声明强制：`kernel/contracts/config.py:70-77` + `tool_executor.py:509-519`；但调用前**没有** space 月度预算检查，只把 `cost_credits` 记成 `policy.max_cost_per_call`（`:692`） | 🟡 | 「声明了上限」≠「过预算门禁」：月度预算耗尽时外部工具照样执行，`space_cost_monthly` 也不会被这笔预扣扣减 | `_execute` 前调 `CostAccountant.guard(space_id, cost_class)`（复用 7.1 的门禁），并把 `max_cost_per_call` 作为预扣写进 `space_cost_monthly`，结束后按实际结算 | S |
| 7.8-07（1993–2029） | 审计三件套：`state_snapshot_before/after`、`approval_user_id`、`approval_ticket_id`、`rollback_reason`、`idempotency_key`、`config_version_snapshot` | `models.py:176-191` 字段全在；`tool_executor.py:690`（before）、`:736-738`（after）、`:632`（ticket）、`:710`（rollback_reason）、`:691`（config snapshot） | 🟡 | `approval_user_id`（`models.py:184`）**从未写入**：`platform/api.py:295-332` 审批时不回填，`queries.py:103` 只好读到 None → 「谁批的」审计链断 | 审批 accept/reject 时按 `approval_ticket_id` 反查 `agent_tasks` 并写 `approval_user_id`；对拒批写 `rollback_reason` | S |
| 7.8-08（1938–1939） | `budget_max_calls` / `budget_max_tokens` 都要执行 | `tool_executor.py:527-548` 只执行 `budget_max_calls`（按当日 `agent_tasks` 计数）；`budget_max_tokens` 仅加载（`models.py:332`）从未检查 | 🟡 | token 预算形同虚设；且「当日调用数」用的是 `count(agent_tasks)`，包含被拒/失败行，口径偏严 | `_execute` 前用本次 call 的估算/累计 token（从 `agent_tasks.result` 或 LLM 记账取）比对 `budget_max_tokens`；计数只算 `status in (completed)` | S |
| 7.8-09（1919–1930） | ToolExecutor 是写操作唯一闸门（Agent 只提交 `{tool_name,intent,args}`，策略矩阵决定放行/拒绝/转人工） | 闸门链完整：`tool_executor.py:438-575`（killswitch→policy→role→external 成本→日预算→审批→幂等→执行）；**已有 3 个真实工具**：`platform/tools.py:47-49`（`task.create` / `retest.create` / `knowledge.node.read`），由 `module.py:87-93` 注册并配默认策略；HTTP `api.py:405-450`（`/tools`、`/tools/invoke`） | ✅ | 结构成立；短板是覆盖面——题库入库、认知状态、目标计划三类写操作尚无对应工具（书 1916–1917 要求它们必须走校验器/待确认） | 按需补 `question.create_draft` / `attempt.record` / `plan.update` 等工具（每个都调对应模块 contract），非 V1 阻塞（增强量级 M，不计入缺口人日） | — |
| 7.8-10（2031–2040） | V2 再迁 LangGraph（PG checkpointer）；V1 除 Orchestrator/Tutor/Auditor 外其余是工具函数不拆微服务 | 无微服务拆分；`modules/platform/README.md`「V2 扩展点」列出迁移前提 | ✅ | 属架构约定，无代码缺口（与 7.8-01 的「审批后恢复」是两件事） | — | — |

---

## 3. V1 明确要求但当前「没接线」的点

以下都是书里 V1 必做、而代码里存在半成品或只有入口没有消费方的地方（按影响排序）。「已接线」的部分单列在文末，避免误读成整章缺失。

1. **审批通过后不恢复执行**：`WorkflowRunner` 遇 `awaiting_approval` 即停（`platform/workflow.py:453-459`、`:527-537`），`POST /confirmations/{id}/accept` 只改票据状态（`platform/api.py:295-322`），既没有 resume 端点，重跑又会被 plan 指纹去重拦下（`workflow.py:402-410`）→ 需要人工审批的写操作永远停在半途。→ 7.8-01，L。
2. **worker 常驻没进部署，且常驻模式不带服务**：`docker-compose.yml` 只有 `postgres/redis/backend`；`worker.py:125-141` 的 `_loop` 走 `build_runtime()`，**PII scrubber 与 `LLMClient` 均不可用**，只有 `--once --with-services` 那条路径（`:144-181`）能跑在线通道。→ 7.2-06，L。
3. **PII 还原跨进程失效**：`RegexPiiScrubber.restore` 依赖进程内 `_plaintext_by_placeholder`（`platform/pii.py:101-110`），`pii_mappings` 只存 hash（`platform/models.py:271-290`）→ API 进程脱敏、worker 进程还原时会把 `[[PERSON_1]]` 直接入库。→ 7.2-10，L。
4. **预算月度对账缺席**：`space_cost_monthly` 有聚合（`tutor/billing.py:168-270`），但没有「网关账单 vs `cost_credits` 偏差>10% 告警」的对账任务，`llm_call_logs` 也无网关账单 ID（书 1304–1312、1557–1558 点名的唯一漏钱发现手段）。→ 7.1-13，L。
5. **云解析通道仍是占位**：`adapters/parse/registry.py:26-33` 四个逻辑通道映射到占位 adapter，`text_passthrough` 是唯一真实现（`adapters/parse/text_passthrough.py:31`）→ L1/L1-b/L2/L2-b 全部不可用。→ 7.2-01，L。
6. **二进制/拍照件无法外发**：`pipeline.py:624-632` 明写「外部解析需要可脱敏文本；二进制直传尚未启用」→ 错题拍照（钩子 C）实际走不通。→ 7.2-14，L。
7. **L3 人工兜底与 SLA 终态未接线**：`_sla_exceeded` 只置 `failed`（`pipeline.py:1029-1044`），不建待确认单、不发通知；全通道失败同理（`:1199-1221`）。→ 7.2-01/05，L+M。
8. **Redis 多进程能力只接了一半**：熔断双写接了（`tutor/circuit.py:160-250`）、killswitch 镜像接了（`tool_executor.py:213-241`）；但 `ConfigRegistry.version_source` 未注入 DB（`kernel/config/registry.py:75-77` 恒等默认）、LLM 缓存是进程内 LRU（`llm_client.py:140-175`）、检索缓存也是进程内（`retrieval.py:62-103`）。→ 7.1-11 + 7.7-05，M+S。
9. **embedding 全链路未接线**：`embed_chunk` 是「一次一块」的同步 HTTP 入口（`pipeline.py:1255-1284`），解析成功后不会自动 embed；无 `embedding_cache` 表（书 1365–1370 的省钱关键）。→ 7.2-12 + 7.1-16，M+S。
10. **`retrieval_metrics` 表与 rerank 未接线**：`retrieval.py` 把候选数写进返回字典就丢了，`rerank` 参数与 `llm_rerank_cost` 无处落地。→ 7.3-09/10，M+M。
11. **kill switch 不覆盖 AI 花费**：LLM 链路从不读 kill switch（`llm_client.py:288-372` 只有 space/egress/PII/预算/熔断）→ 全局停写开关关不住模型调用。→ 7.1-15，S。
12. **跨学段分报告未接线**：`evaluation` 报告无 stage 维度切片（`grep stage modules/evaluation` 零命中）。→ 7.6-04，S。
13. **写操作工具覆盖面薄**（非阻塞）：现有 3 个工具（`platform/tools.py:47-49`）只覆盖任务/复测/知识点只读，题库入库、认知状态、目标计划三类写操作尚无对应工具（书 1916–1917 要求它们必须走校验器/待确认）。→ 7.8-09（增强，不计人日）。

> 已经**接线**、不属于缺口的部分（避免与旧速查稿混淆）：熔断状态机（三态 + Redis 双写）、成本记账（NULL 不记 0 + 月度聚合）、证据幂等/并发锁/更正、E3→复测入队、配置热更+回滚+审计、kill switch 四级直读、工具闸门链、`WorkflowRunner` 三重预算与 plan 去重、`/workflows/run` 端点。

## 4. 待确认（不猜，需产品/架构确认）

1. **7.0 禁令 vs 7.2 步骤 [0] 自相矛盾**：7.0（1148）禁止 `fitz/PyMuPDF`，7.2（1416）却要求本地用 PyMuPDF 取文本层字符密度做页面分类。当前代码选择「两边都不做」（`check_boundaries.py:66-83` 的 denylist 禁 fitz，见 :68，`pipeline.py:1350` 只读 metadata）。需确认：是否给 `ingestion/preclassify.py` 开 fitz 例外，或改为「不本地分类、由云通道返回 page_type」。
2. **7.1 熔断的键粒度**：书 1236–1237 要求按 provider，解析不到 provider 才按别名聚合；并规定「若网关不能回传真实供应商标识，只能按逻辑通道/别名实施，且不得声称已实现供应商级熔断」。代码是「拿到 provider 就用 `provider:X`，否则 `alias:Y`」（`llm_client.py:867-873`），且 `_alias_provider` 是首次成功后才学习（`:931-932`）→ 冷启动阶段实际按别名熔断。需确认：对外口径（健康端点/文档）是否已按「可能退化为别名级」表述。
3. **7.2 worker 三职责合并是否可接受**：书 1484–1493 要求 ParseWorker/PollWorker/ReconcileWorker 分工；当前是单 CLI 扫描 + SLA 兜底。需确认是否允许「单 worker + SLA 兜底」作为 V1 等价实现（若允许，7.2-06 的工作量可从 L 降为 M）。
4. **7.2 `pii_mapping` 是否需要 `doc_id` 粒度**：书为 `pii_mapping(doc_id, token, plaintext_enc)`；当前按 `(space_id, entity_hash, placeholder)`（`modules/platform/models.py:276-282`），document 级无法单独清理/过期。需确认是否按文档粒度重设计。
5. **7.6 `majority` 基线**：书候选清单无此模型（`contracts.py:79`），属实现方新增。需确认是否保留（保留无害，但报告口径与书不一致）。
6. **`docs/audits/deadcode.md` 的历史结论与本文件冲突**：该审计称「事件总线 0 订阅 / 调度回写不回来」，但代码 `attempts/module.py:205`（订阅 `review.scheduled`）、`planning/module.py:269`（订阅 `attempt.recorded`）确有订阅，`planning/scheduler.py:1039` 发布 `review.scheduled`。本文件按代码判定为「成立」。需 docs 侧确认是否作废该审计条目。

---

## 5. Top 10（按「V1 可用性影响 ÷ 成本」排序）

| # | 缺口 | 小节 | 影响 | 工作量 |
|---|---|---|---|---|
| 1 | 云解析通道仅占位 + 二进制/拍照件不可外发 | 7.2-01 / 7.2-14 | 拍照错题、扫描卷导入（K12 主场景）实际不可用；三层路由只能落到 `text_passthrough` | L |
| 2 | 异步状态机缺 `NORMALIZING/DONE/FAILED_FINAL`，SLA 只置 failed | 7.2-04 / 7.2-05 | 规范化失败与「重试耗尽」无法区分；用户只看到 failed，没有 L3 人工兜底 | L |
| 3 | PII 还原跨进程失效（明文不落库） | 7.2-10 | 入库数据被占位符污染；重启后历史文本无法还原 | L |
| 4 | worker 常驻带不起服务 + compose 无 worker | 7.2-06 | 生产只能手工跑单次扫描；常驻模式跑在线通道必然失败 | L |
| 5 | 审批后不恢复执行（无 resume，重跑被 plan 去重拦） | 7.8-01 | 需要审批的写操作永久停住；interrupt 语义无法验收 | L |
| 6 | 预算月度对账缺席 + 网关账单 ID 未存 | 7.1-13 | 重复计费/失败也计费无人发现（书点名的唯一手段） | L |
| 7 | 向量路无 pgvector/HNSW/halfvec，`find_similar/variant` 缺失 | 7.3-03 / 7.3-01 | 检索退化为 ILIKE + Python cosine；相似题/变式题无入口（易诱发各模块私写 SQL，违反 7.0） | M+L |
| 8 | 缓存纯进程内 + `version_source` 未注入 | 7.1-11 / 7.7-05 | 多 worker 重复付费；多进程「1 秒内生效」的热更机制实际不成立 | M+S |
| 9 | `apply_structural_boost` 与复习侧先修抑制缺失 | 7.5-01 / 7.5-02 | 6.2 的「先修结构性调度」只在选题侧生效，复习排程仍是纯间隔；due_at 无法下钻 | M |
| 10 | kill switch 不覆盖 LLM 花费 | 7.1-15 | 发版/事故时「只读模式」仍可被业务接口烧钱 | S |

> 备选（紧随其后）：7.0 的三条 CI 禁区（`llm-http-direct` / `questions-direct-select` / 缓存 key 构造器，合计 ~2 人日）——便宜、防未来退化，建议随 Top10 一起做；以及 7.7-06 把已存在的 Schema 引擎接到 `spaces.settings`（S）。

## 6. 复现与证据

```bash
# 1) 架构禁区门禁（7.0）
cd backend && uv run python -m scripts.check_boundaries
# 实测（08:19）：OK: 0 boundary violations (192 files checked)

# 2) 相关测试（7.1/7.2/7.7/7.8 的既有覆盖）
cd backend && uv run pytest -q tests/kernel tests/modules/test_platform.py \
  tests/modules/test_ingestion.py tests/modules/test_ai_config.py
# 实测：138 passed in 64.41s（在 workflow/tools/config_schema 落地之前的快照）

# 3) 关键判定点的取证命令（括号内为 08:19 结果）
grep -rn "register_tool(" backend/app | grep -v tool_executor.py      # 1 处（module.py 调 build_tool_registrations → 3 工具）
grep -n "TOOL_.* = " backend/app/modules/platform/tools.py             # 3 个工具名
grep -rn "class WorkflowRunner" backend/app                            # 1 处（platform/workflow.py:359）
grep -rn "def resume" backend/app/modules/platform/workflow.py         # 0 命中 → 7.8-01 的恢复执行缺口
grep -rn "find_similar_questions\|find_variant_questions" backend/app  # 0 命中 → 7.3-01
grep -rn "retrieval_metrics\|embedding_cache" backend/app              # 0 命中 → 7.3-09 / 7.1-16
grep -rn "approval_user_id" backend/app                                # 仅模型+查询，无写入 → 7.8-07
grep -n "services:" -A20 docker-compose.yml                            # 无 worker 服务 → 7.2-06
grep -rn "apply_structural_boost" backend/app                          # 0 命中 → 7.5-01
```

- 本文件路径：`docs/gap/shared-kernels.md`
- 代码基线：本次只读核对，**未修改任何代码**；`scripts.check_boundaries` 与上述测试均在本机执行，仅产生 `.pytest_cache`。
- 并发说明：核对期间 `platform/{workflow,tools,config_schema}.py`、`planning/{auto_schedule,state_sync}.py` 由并行实现新增，本文件已按 08:19 状态更新 7.0/7.4/7.5/7.7/7.8 五节；若再往后有新提交，7.2/7.3 之外的行号需重取。
- 与其它差距文档的分工：多空间/账号归属看 `docs/gap/kernels-tenancy.md`；学习引擎与冷启动看 `docs/gap/learning-engine.md`；验收与运维看 `docs/gap/acceptance-ops.md`；本文件只负责第 7 章共享内核的七个单例服务。
