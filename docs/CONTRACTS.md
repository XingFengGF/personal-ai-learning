# CONTRACTS — 必须逐字遵守的契约

> 来源：项目书 v2.4（3767 行）。本文是**可粘贴规格**，不是设计建议。
> 表格按原文语义转写，未改写数值/字段名；`〔行号〕` 指项目书原文件，可直接 `sed -n 'A,Bp'` 跳读。
> 原文未定义者标 **「待定：项目书未定义」**，不得自行补全。

---

## §1 7.1 `LLMClient` — AI 调用唯一出口〔1160–1388〕

### 1.1 接口契约〔1187–1216〕

```python
class LLMClient:
    """全局唯一 LLM 调用出口。禁止其他模块直连任何模型 API。"""

    def __init__(self, gateway_base_url: str, timeout: float = 60.0): ...

    async def chat(self, ctx: RequestContext, messages: list[Message], *,
                   task_type: TaskType, temperature: float | None = None,
                   max_tokens: int | None = None, json_schema: dict | None = None,
                   cache_policy: CachePolicy = CachePolicy.NONE,
                   cost_class: CostClass = CostClass.TEXT,   # text / vision / embedding
                   ) -> LLMResponse: ...

    async def embed(self, ctx: RequestContext, texts: list[str], *,
                    purpose: EmbedPurpose,               # document / query
                    ) -> list[list[float]]: ...          # 走云端 embedding API
```

`Message` / `TaskType` / `CachePolicy` / `CostClass` / `EmbedPurpose` 成员：**待定：项目书未定义**（仅出现名字与 `text|vision|embedding`、`document|query` 两组取值）。

### 1.2 `LLMResponse` 字段〔1218–1229〕

| 字段 | 类型 | 语义 |
|---|---|---|
| `content` | `str` | 返回正文 |
| `model` | `str` | **网关实际使用的模型** |
| `provider` | `str \| None` | 网关回传的实际供应商 |
| `input_tokens` / `output_tokens` | `int` | token 用量 |
| `latency_ms` | `int` | 延迟 |
| `finish_reason` | `str` | 结束原因 |
| `cached` | `bool = False` | 是否命中缓存 |
| `cost_credits` | `float \| None = None` | 本次折算成本（元）；**无价格表为 `None`，禁止记 0** |
| `fallback_from` | `str \| None = None` | 若发生降级，记录原别名 |

### 1.3 供应商级熔断状态机〔1231–1258〕

`LLMClient` 内部维护 `ProviderCircuitState`，按 **provider** 记录（从响应头或 body 解析；解析不到按别名聚合）。

| 状态 | 进入条件 | 行为 | 恢复 |
|---|---|---|---|
| **Closed** | 初始 | 正常调用 | — |
| **Open** | 连续 3 次 5xx / 超时，**或** 5 分钟滑窗内（样本 ≥ 20，按 `task_type` 分别统计）失败率 ≥ 50% | 30 分钟内不再选该 provider 对应别名，改走 `route_json` 下一顺位 | 30 分钟后转 HalfOpen |
| **HalfOpen** | 冷却期满 | 放 1 个探测请求（优先非交互式任务） | 成功 → Closed；失败 → 再冷却 **60 分钟**（指数退避，**上限 4 小时**） |

- **延迟不单独触发熔断**：按 `task_type` 设 `latency_budget_ms`，超出只记 `slow_call` 并告警；样本不足 20 时只看「连续失败」〔1245–1247〕。
- 状态**进程内 + Redis 双写**，多 worker 共享，重启不清零〔1249–1250〕。
- 全部 provider 都 Open → 不再重试，直接走 §1.6「友好失败」终态。
- 每次状态变更写 `llm_call_logs.circuit_state`——判断「网关问题还是我们问题」的唯一依据。
- **熔断只换 provider，不改 task_type 语义**：`tutor_main` → `tutor_main_alt`；不得已换弱档时 `fallback_from` 必填，前端详细模式提示「本次由备用模型回答」〔1255–1258〕。

### 1.4 缓存策略（钉死边界）〔1322–1337〕

| 任务类型 | 缓存 | 理由 |
|---|---|---|
| 知识点分类、错误类型打标、LaTeX 规范化 | ✅ **精确哈希缓存**（`temperature=0`，prompt 哈希） | 确定性任务 |
| 公开无个人信息的知识问答 | ⚠️ 语义缓存（阈值 ≥ 0.95），仅此一类可开 | 隐私风险 |
| 导师对话、答题解析、诊断报告、成长总结 | ❌ **一律禁用** | 0.90 余弦相似度会把 A 的解析回给 B |

- 任何缓存 key 必须包含 `space_id`；语义缓存的向量检索必须在**同 space 分片内**进行。
- **精确缓存 key 三元组 = `(space_id, prompt_hash, prompt_version)`**——漏 `prompt_version` 会导致改了 prompt 配置却不生效。
- 单测：构造两 space、语义相似度 ≥ 0.95 但内容不同的 prompt，断言**不命中同一条缓存**（16.3 验收项）。

### 1.5 成本口径〔1313–1321〕

- 单价表存 `config_registry.pricing`：`{"provider/model": {"in": 元/百万token, "out": 元/百万token}}`，**可热更**。
- 查不到单价 → `cost_credits = NULL`，**不许记 0**；报表把 NULL 单列「未计价」。
- 每月 1 日聚合写 `space_cost_monthly(space_id, month, text_cost, vision_cost, embed_cost, parse_cost, unpriced_calls)`〔1319〕。
- 价格表按版本快照，供应商调价**不回写**历史单次成本；网关不返回真实 provider / 账单关联 ID → 熔断只能按通道/别名实施，**不得声称已实现供应商级熔断**，列为阶段 0 阻塞项。

### 1.6 失败处理（网关整体不可达）〔1338–1357〕

| 顺序 | 处理 | 条件与约束 |
|---|---|---|
| 0 | **执行前检查**：预算、权限、PII、kill switch、provider circuit | 任一硬门禁失败即拒绝，不进入重试 |
| 1 | **同请求幂等重试一次** | 仅网络超时 / 可重试 5xx；复用原 `request_id` / 幂等键 |
| 2 | **跨供应商备用别名**（`tutor_main` → `tutor_main_alt`） | 语义能力等级应等价；记录 `fallback_from` 与实际 provider |
| 3 | **能力档降级**（`tutor_main` → `tutor_lite`） | 仅当调用方允许降级；必须标注，不伪装成主模型结果 |
| 4 | **非实时任务入队** | 周报/诊断报告可延后；实时答疑不允许无限排队 |
| 5 | **精确缓存** | 仅限同一用户/space/权限域、同一 `prompt_version`、同一数据版本的**明确可缓存任务**；缓存不得作为个人答疑/报告兜底 |
| 6 | **友好失败** | 「AI 服务暂时不可用，已记录」；不假装成功，不本地生成替代答案 |

**明确禁止**：任何「离线生成」路径、任何本地模型兜底（部署前提 3）。宁可让用户等，不给糊弄的答案。

### 1.7 启动校验：三条网关假设〔1176–1184、1372–1377〕

1. 网关接受标准 OpenAI 兼容协议，`model` 字段填**别名**。
2. 网关响应回传 `model`（实际模型）与 `provider`（实际供应商），**或至少回传其中之一**。
3. 网关提供 `/v1/models` 用于探活与别名校验。

`ConfigRegistry` 初始化时调一次 `/v1/models`，校验 `space_llm_config` 中所有 `model_alias` 与 `fallback_alias` 存在；不存在则**告警**。

### 1.8 embedding 走云端〔1358–1371〕

`LLMClient.embed` 调网关 `/v1/embeddings`，**同样受熔断与成本记账管辖**（`cost_class='embedding'`）；文档入库批量 embed **异步 + 批处理，单批 ≤ 100 条**，`document` 与 `query` 分开计费；**`embedding_dim` 建表即锁死**（改维度 = 全量重建索引 + 全量重新付费，需迁移脚本 + 显式确认）；`sha256(content)` 命中 `embedding_cache(content_hash, model, dim)` 则复用。

---

## §2 7.2 `DocumentPipeline` — 文档解析唯一入口〔1389–1576〕

### 2.1 三层路由决策表〔1413–1469〕

```text
原始文件/拍照 → [0] 页面级分类器（本地纯启发式：文本层字符密度 + 图像清晰度，非 AI）
→ [1] 读 spaces.settings.parse_routing[stage_tag] → [2] 异步提交外部 API → task_id
→ [3] 幂等轮询（指数退避）→ [4] 置信度判定，低则换 fallback 重试一次
→ [5] 归一化 DocNode（page_no + bbox + node_type + content）→ [6] 切块 → embed → [7] 落库
```

| 通道 | 适用 | 首选能力 | 回退 |
|---|---|---|---|
| **L1 教育专用** | K12 试卷 / 错题 / 作业扫描 | 切题 → 识别 → 批改 → 坐标回显一体；返回题目 ID、正误、**错误类型、知识点、解析**；支持传标准答案校准 | L2 |
| **L1-b 整卷建库** | 扫描卷转题库、擦除笔迹复用空白卷 | 文字/公式/图形/表格/**手写答案**全量识别，输出 Markdown/JSON/XML，双栏阅读顺序 | L2 |
| **L2 中文通用** | 中文扫描件、多栏论文、手写公式、跨页表格 | 印刷体与手写体公式均出标准 LaTeX，跨页表格自动合并；异步任务制 | L3 |
| **L2-b 兜底通用** | L2 失败或额度用尽 | 通用文档解析，输出带**坐标 + 页码**的 JSON | L3 |
| **L3 人工** | 置信度仍 < 阈值，或全部通道失败 | 进 `pending_confirmations`，用户内联纠错 | — |

**四类钩子**〔1455–1462〕：A space 题库导入 → `questions`（`source_type='space'`，质量等级最高 B，需确认）；B 知识库 → `knowledge_chunks` + 图谱匹配；C 个人错题拍照 → 个人题集 + 结构化题目 + 待确认纠错；D 用户贡献 → `question_contributions`。

```json
{"k12":   {"primary":"edu_mark_agent","fallback":"cn_doc_parse","min_confidence":0.75,"max_pages":100,"allow_handwriting":true},
 "exam_scan":{"primary":"cn_doc_parse","fallback":"general_vl","min_confidence":0.70,"max_pages":300},
 "college":{"primary":"cn_doc_parse","fallback":"academic_latex","min_confidence":0.70,"latex_heavy":true}}
```

`parse_routing` 只出现**逻辑通道名**（`edu_mark_agent`/`cn_doc_parse`/`general_vl`/`academic_latex`），供应商与密钥映射在 `config_registry.parse_providers`；**业务代码禁止任何厂商 SDK**。

### 2.2 异步轮询状态机〔1470–1502〕

```text
PENDING → SUBMITTED(task_id) → POLLING → SUCCEEDED → NORMALIZING → DONE
      │            │              │
      │            │              └─ 不合格 → CONFIDENCE_RETRY（换 fallback，最多 1 次）
      │            └─ 超时/失败 → 退避 5/10/20/40/60s（封顶），累计 30 分钟
      │                          → 仍失败 → FAILED_RETRYABLE → 重提（最多 2 次，同一 idempotency_key）
      └─ 提交失败 → FAILED_RETRYABLE
任意态 → 24h 未完成 → FAILED_FINAL → 进待确认队列 + 通知用户
```

| 状态 | 进入 | 退出 / 约束 |
|---|---|---|
| `PENDING` | 创建 `parse_tasks` | 提交外部 API |
| `SUBMITTED` | 拿到外部 `task_id` | 持久化 `external_task_id`，进入轮询 |
| `POLLING` | 到轮询时刻 | 成功 / 超时；退避 5/10/20/40/60s，累计 30 分钟 |
| `SUCCEEDED` / `NORMALIZING` | 结果返回 | 归一化后 → `DONE` |
| `CONFIDENCE_RETRY` | 置信度 < `min_confidence` | 换 fallback 通道，**最多 1 次** |
| `DONE` | 落库完成 | 终态 |
| `FAILED_RETRYABLE` | 提交/轮询失败 | 重提**最多 2 次、同一 `idempotency_key`** |
| `FAILED_FINAL` | 24h 未完成或重提耗尽 | 终态，进待确认队列 |

**Worker 职责**：API 只校验 + 建 `source_documents`/`parse_tasks` + 返回 `task_id`，**不得在 Web 请求线程内轮询**；`ParseWorker` 提交/持久化 `task_id`/退避轮询/规范化/写终态；`PollWorker` 扫到期 `SUBMITTED/POLLING`；`ReconcileWorker` 处理超 SLA、worker 崩溃、消息丢失。**数据库状态是唯一事实源，队列消息只是唤醒信号**〔1483–1495〕。

**三条硬规则**：

1. 同一 `doc_id` + `parse_generation` 只允许一个活跃 `task_id`：`parse_tasks` 加唯一部分索引 `WHERE status NOT IN ('DONE','FAILED_FINAL')`。
2. `idempotency_key = sha256(doc_id + parse_generation + channel_name)`，**不含任何 LLM 输出**。
3. 轮询与重提都记 `parse_tasks.attempt_no` 与 `cost_credits`；**重试前先查是否已产生计费**（部分厂商失败也计费）。外部 API 不明确支持幂等提交时，提交结果不确定必须人工核对，**不得盲目重发**。

### 2.3 `ParsedDocument` 新增字段〔1503–1525〕

```python
@dataclass
class ParsedDocument:
    doc_id: str
    source_ref: SourceRef
    parse_generation: int             # 每次重解析 +1，旧 bbox 标 stale
    nodes: list[DocNode]              # page_no / bbox / node_type / content
    root_sha256: str                  # 源文件哈希，版本比对 + embed 缓存键
    # ---- v2.1 新增 ----
    channel_used: str                 # 实际命中的逻辑通道名
    router_decision: dict             # {stage, primary, confidence, reason, page_type}
    page_bboxes: list[dict]           # [{page, x0,y0,x1,y1, source_block_id}]
    external_task_id: str | None      # 外部异步任务号，排障与对账用
    cost_credits: float | None        # 本次解析折算成本（元）
    pii_scrubbed: bool                # 是否已过脱敏
    parser_confidence: float | None   # 通道自评置信度 → attempt_events.parser_confidence
```

`router_decision` 是 16.1「溯源准确率 100%」能验收的前提——没有它，路由错了都不知道是哪一层错的。

### 2.4 PII 脱敏（硬前置）〔1526–1540〕

1. 外发前过**本地正则 + NER**：姓名 / 学号 / 学校 / 手机号 → `[PII_1]` 占位符；映射表 `pii_mapping(doc_id, token, plaintext_enc)` 存本地，`plaintext` 用服务端密钥加密，结果回填时还原〔1531–1536〕。
2. 数学内容不受影响（占位符不进公式区）；脱敏后题干**不得直接入库**——只用脱敏版调外部 API，入库用还原版。
3. `pii_scrubbed=False` 的请求**一律拒绝外发**（代码层断言，不是日志告警）。
4. 例外开关 `spaces.settings.pii_policy.allow_external_raw` 默认 `false`；置 true 需管理员操作并留审计。**内部自用也默认关**。

### 2.5 成本预算门禁〔1541–1559〕

```jsonc
// spaces.settings.budget
{ "monthly_credits": { "text": 300, "vision": 200, "embedding": 20, "parse": 100 },  // 元
  "on_exceed": "degrade_to_free_tier",   // degrade_to_free_tier | reject | ask_user
  "warn_at": 0.8,
  "per_doc_max_credits": 2.0 }           // 单文件上限，超限拒绝并提示压缩/分页
```

- 提交解析前先查 `space_cost_monthly` 预估余额；超 `per_doc_max_credits` 直接拒。
- 达 `warn_at` 推送一次提醒；达 100% 按 `on_exceed` 执行，**默认降到免费额度通道而非断服**。
- 月度对账：每月初外部账单与 `parse_tasks.cost_credits` 求和比对，**偏差 > 10% 告警**。

### 2.6 切块、embed 与学段〔1560–1576〕

混合切块 + contextualize（走 `LLMClient`，**属 text 成本**）；embed 批量 ≤ 100 条/次、异步；`sha256(content)` 命中去重缓存。学段：初中/高中 `parse_routing.k12`（开手写、关论文模式），大学 `parse_routing.college`（启 `latex_heavy`、允许更高 `per_doc_max_credits`）。

---

## §3 7.3 `RetrievalService` — 检索唯一入口〔1577–1637〕

```python
class RetrievalService:
    async def search(self, ctx, query: str, *, scopes: list[RetrievalScope],
                     top_k: int = 20, filters: RetrievalFilters | None = None,
                     rerank: bool = True) -> list[RetrievedItem]: ...
    async def find_similar_questions(self, ctx, question_id: str, *, same_knowledge: bool,
                                     exclude_recent_days: int = 7) -> list[Question]: ...
    async def find_variant_questions(self, ctx, question_id: str, *,
                                     difficulty_delta: float = 0.0) -> list[Question]: ...
```

`scopes`：`knowledge_base` / `questions` / `personal_notes`。`RetrievalFilters` / `RetrievedItem` 成员：**待定：项目书未定义**。

**实现要点**〔1608–1637〕：三路召回（向量 pgvector HNSW + 全文 pg_trgm/tsvector + 关键词）+ **RRF 倒数秩融合**；`m=16, ef_construction=128`，查询 `hnsw.ef_search=100`；pgvector ≥ 0.8 用 **iterative scan**；embedding 存 **`halfvec`**；**空间过滤在 SQL 层**；重入文档用 `source` 唯一键 + 事务替换 chunks；权限真源在 Repository（Agent 可重排候选，**不能扩大候选范围**）。

**缓存 key 规则**：任何 key 必带 `space_id`；精确键 `(space_id, prompt_hash, prompt_version)`；语义缓存向量检索在同一 space 分片内。**候选不足不许放宽过滤**——只能减少召回路数，**绝不允许**去掉 `space_id` 或质量等级。

**space 过滤（8.3 / 2365–2395，逐字转写）**：

```python
def _question_filter(query, ctx):
    # ctx.active_stage_tag 必须由当前课程/学习上下文明确提供
    if not ctx.active_stage_tag:
        raise MissingStageContext()
    return query.where(or_(
        and_(Question.source_type == 'public',
             Question.stage_tag == ctx.active_stage_tag,
             Question.review_status == 'approved',
             Question.quality_grade.in_(ctx.allowed_quality_grades)),
        and_(Question.source_type == 'space',
             Question.space_id == ctx.space_id,
             Question.stage_tag == ctx.active_stage_tag,
             or_(Question.visibility == 'space',
                 and_(Question.visibility == 'private',
                      Question.owner_user_id == ctx.user_id)))))
```

**成本可见**〔1634–1637〕：每次调用记 `retrieval_metrics(space_id, route, candidate_count, rerank_calls, llm_rerank_cost)`。

---

## §4 7.4 `EvidenceEventStore` — 作答证据唯一写入口〔1638–1738〕

```python
class EvidenceEventStore:
    async def record_attempt(self, ctx: RequestContext, event: AttemptEventInput) -> AttemptEvent: ...
    async def record_retest(self, ctx, original_attempt_id: str,
                            event: AttemptEventInput) -> AttemptEvent: ...  # 自动 is_retest=True + parent_attempt_id
    async def get_evidence_chain(self, ctx, user_id: str,
                                 knowledge_point_id: str) -> list[AttemptEvent]: ...
```

`AttemptEventInput` / `AttemptEvent` 字段：**待定：项目书未定义**；以 `attempt_events` 核心字段为准。

**强制校验清单〔1665–1674〕**

| 校验项 | 规则 |
|---|---|
| `space_id` 必填 | 缺失直接抛异常拒绝 |
| `evidence_type` 与 `hint_level_used` 一致性 | `hint_level_used ∈ {L2,L3,L4}` → `evidence_type` **必须** E3（含 L4，堵 L4+E1 绕过） |
| `viewed_solution_before_answer=True` | → `evidence_type` 不得为 E1/E4/E5 |
| `is_retest=True` | → `parent_attempt_id` 必填 |
| E3 写入后 | 自动触发变式 / 延迟复测任务入队 |

补充：E3 **永远不计入独立掌握**，与权重数值无关；`weight_source='degraded'` 时 `evidence_weight = 基础权重 − 0.10`（E4 0.90→0.80、E5 0.95→0.85）〔536–543〕。

**并发与幂等〔1675–1687〕**

- 同一 `(user_id, knowledge_point_id)` 状态更新用 `pg_advisory_xact_lock(hashtext(user_id||knowledge_point_id))` 串行化，或乐观锁 `version` 列失败重试；**该并发用例必须写进单测**。
- `client_attempt_id` 由客户端生成，`UNIQUE (space_id, user_id, client_attempt_id)` 保证同一作答只入账一次。
- 更正不改历史行：写一条 `corrects_attempt_id` 指向原事件的反向事件，状态由重算（回放 A/B 增量）得到，**不允许静默覆盖历史**。

```sql
attempt_events(
  attempt_id UUID PK, space_id UUID NOT NULL, user_id UUID NOT NULL,
  question_id UUID NOT NULL, question_version INT NOT NULL,
  evidence_type TEXT CHECK (evidence_type IN ('E1','E2','E3','E4','E5','E6')),
  hint_level_used TEXT CHECK (hint_level_used IN ('L0','L1','L2','L3','L4')),
  viewed_solution_before_answer BOOLEAN NOT NULL DEFAULT FALSE,
  is_retest BOOLEAN DEFAULT FALSE, parent_attempt_id UUID,
  is_correct BOOLEAN, duration_ms INT, step_records JSONB, error_type TEXT,
  evidence_weight NUMERIC(4,3) NOT NULL,       -- 写入时按 §10 六档表填充
  weight_source TEXT NOT NULL DEFAULT 'v1_prior'
                CHECK (weight_source IN ('v1_prior','calibrated','degraded')),
  hint_detail JSONB, parser_confidence NUMERIC(4,3),
  soft_evidence_weight NUMERIC(4,3),           -- V1 存不用，V2 消费，禁止与上列合并
  external_task_id TEXT, estimator_version TEXT,
  client_attempt_id UUID NOT NULL, corrects_attempt_id UUID,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY (space_id, user_id) REFERENCES space_memberships(space_id, user_id),
  UNIQUE (space_id, user_id, client_attempt_id)
);
CREATE INDEX ON attempt_events (space_id, user_id, question_id, created_at DESC);
-- 题目作用域由 trg_attempt_question_scope 触发器校验（8.2 / 2181–2197）
```

---

## §5 7.5 `SchedulerKernel` — 调度唯一入口〔1739–1763〕

```python
class ReviewScheduler(ABC):
    @abstractmethod
    async def compute_due(self, ctx, state: UserKnowledgeState) -> datetime: ...
    @abstractmethod
    async def apply_structural_boost(self, ctx,
                                     candidates: list[ReviewCandidate]) -> list[ReviewCandidate]: ...
    @abstractmethod
    async def allocate_daily_batch(self, ctx, candidates: list[ReviewCandidate],
                                   quota: int) -> list[ReviewCandidate]: ...
```

V1 实现 = 固定间隔 + 先修/考试优先级叠加 + 容量账本；FSRS 仅独立 PoC。升级须完成 13.3 校准验证、离线回测与影子运行验收后另行发布版本；**不得同时保留两套生产调度器**。

**固定间隔更新表（6.2.1 / 974–986）**：调度单元 `(user, knowledge_point)`；`eff(s) = max(1, round(intervals_days[s] × interval_scale))`，`intervals_days` 默认 `[1,3,7,14,30,60]`（s=0…5），`interval_scale` 初中 0.8 / 大学 1.0。

| 事件 | 步级 s | 下次到期 |
|---|---|---|
| 首次接触，或 E3 之后 | `s = 0` | `now + 1 天`（E3 强制复测须在 24h 内） |
| 复习通过（无提示正确，耗时 ≤ 2× 预计） | `s ← min(s+1, 5)` | `now + eff(s)` |
| 复习通过但耗时 > 2× 预计 | `s` 不变 | `now + eff(s)` |
| E5 变式通过 | `s ← min(s+2, 5)` | `now + eff(s)` |
| E2 提示后通过 | `s` 不变 | `now + eff(s)` |
| 复习失败 | `s ← max(s−2, 0)`，标记「待巩固」，同日不重复 | `now + eff(s)` |
| 逾期复习（逾期天数 > 当前间隔）且通过 | `s` **不升级**（视同耗时异常） | `now + eff(s)` |

逾期本身**不自动降级**；有 `exam_date` 时 `eff(s) ← min(eff(s), max(1, floor(days_to_exam / 2)))`；错题销号 = 关联知识点上一次 E4 或 E5 无提示通过。

---

## §6 7.6 `EvaluationRunner` — 离线评估唯一入口〔1764–1846〕

> V1 **不实现训练**，只提供接口、三档口径与门槛；离线全走 PyEdmine，**不进请求链路**。

```python
class EvaluationRunner:
    async def run_benchmark(self, dataset: BenchmarkDataset, models: list[str], *,
                            cold_start_splits: list[str] = ['seqEnd5', 'queNum5', 'double_cold'],
                            ) -> BenchmarkReport: ...
    async def shadow_compare(self, ctx, alias: str, candidate_model: str,
                             window_days: int = 14) -> ShadowReport: ...
```

| 冷启动档 | 含义 |
|---|---|
| `seqEnd5` | 只用每个用户前 5 次交互做预测（用户冷启动） |
| `queNum5` | 训练集中出现 ≤ 5 次的题目（题目冷启动） |
| `double_cold` | 用户与题目双冷 |

| 评估维度 | 门槛 |
|---|---|
| AUC | 三档分别报告 |
| ECE | 比规则基线**相对降低 ≥15%**，且切换后**绝对值 ≤0.05**（配 bootstrap 95% 区间，**以下界判定**） |
| 后验覆盖率 | 95% 区间实际覆盖真值比例，与标称 95% 偏差 ≤ 8 个百分点 |
| 校准单调性 | 分箱后实际通过率单调不减，**破单调即否决**，无论 AUC 多高 |
| 小样本稳定性 / 跨学段泛化 | 记录；middle / high / college 分别报告 |

**口径统一**：ECE 的 15% 是**相对降幅** `(baseline − candidate)/baseline`，另设绝对值上限 ≤0.05；后验覆盖率的 8 是**绝对百分点**。§4.4 / §7.6 / §16.2 引用「ECE 低 15%」一律按此约定。**`torch` 隔离**：`fsrs-optimizer` 只在离线批处理脚本，**不得进生产 `requirements`**。

---

## §7 7.7 `ConfigRegistry` — 配置热更新唯一入口〔1847–1894〕

| 层 | V1 | V2+ |
|---|---|---|
| ① 配置与策略软热更 | ✅ **实现** | — |
| ② 核心算法插件化（ABC + Pydantic Schema + 灰度/影子） | 仅定义接口 | 按需实现 |
| ③ 数据结构演进（Alembic + JSONB 扩展槽 + `schema_version`） | ✅ 实现 | — |

**V1 纳入热更的配置项**〔1857–1866〕：导师 System Prompt 与 L0–L4 触发阈值；AQSE 多目标排序权重；每日负荷上限规则；模型路由与 `space_llm_config`；固定间隔序列 / `interval_scale` / `mastery_mapping` 阈值 / 结构性 boost 权重（**FSRS 参数仅离线 PoC，不进生产热更**）；停诊阈值、成熟期切换阈值（按学科）。

```python
class ConfigRegistry:
    @lru_cache(maxsize=512)
    def get(self, space_id: str, section: str, version: int) -> ConfigTree: ...
    async def current_version(self, space_id: str, section: str) -> int: ...
    async def publish(self, space_id, section, patch: dict, *,
                      rollback_of: str | None = None) -> int: ...   # 返回新 version
    async def rollback(self, space_id, section, to_version: int) -> int: ...
```

- `publish` → `version += 1` → 旧 LRU 条目自然失效 → 下个请求用新配置；**无需重启，秒级回滚**。
- 多 worker 一致性：每个请求入口调 `current_version()`，带 **1 秒 TTL** 缓存并回源数据库；**不需要 pub/sub 广播**〔1885–1888〕。
- `spaces.settings` 用 **JSON Schema 强校验**，只允许预定义字段；新增配置项必须改 Schema + 迁移，**禁止前端随意 `UPDATE settings SET ...`**〔1889–1894〕。

---

## §8 7.8 `WorkflowRunner` + `ToolExecutor`〔1895–2035〕

```python
class WorkflowRunner:
    """V1 编排：确定性步骤 + 人工审批中断 + 幂等写。"""
    async def run(self, workflow: WorkflowDefinition, ctx: RequestContext) -> WorkflowResult: ...
    async def request_approval(self, ctx, action: PendingAction) -> ApprovalTicket: ...
        # 写入 pending_confirmations，挂起等待
```

- **interrupt 之前不准做任何写操作**；恢复后节点从头跑。
- 所有对题库入库、认知状态、目标计划的写操作，必须经确定性业务校验器或用户待确认队列，**Agent 不得绕过**。
- V1 不上 LangGraph：用一个 `WorkflowRunner` 类 + Python 生成器实现确定性流程。

**`ToolExecutor`**：进程边界——**权限校验在执行器侧，不在 Agent 内部**；Agent 只提交 `{tool_name, intent, args}`，永远拿不到写句柄。`invoke()` 是唯一写入口，签名**待定：项目书未定义**（原文仅出现 `ToolExecutor.invoke()`）；可用形状〔推导〕：

```python
class ToolExecutor:
    async def invoke(self, ctx: RequestContext, tool_name: str, args: dict, *,
                     intent: str | None = None) -> ToolResult: ...
```

```sql
tool_policy(
  tool_name TEXT NOT NULL,
  space_id UUID,                          -- NULL = 全局默认，非空 = 空间覆盖
  allowed_roles TEXT[] NOT NULL,          -- owner / member / agent / system
  requires_approval BOOLEAN NOT NULL DEFAULT TRUE,
  budget_max_calls INT, budget_max_tokens INT,
  idempotency_key_template TEXT NOT NULL,
  sandbox_required BOOLEAN NOT NULL DEFAULT FALSE,
  external_api BOOLEAN NOT NULL DEFAULT FALSE,   -- 是否触发外部付费 API
  max_cost_per_call NUMERIC(10,6),               -- 单次成本上限
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  id UUID PRIMARY KEY DEFAULT gen_random_uuid()
);
CREATE UNIQUE INDEX uq_tool_policy_global ON tool_policy(tool_name) WHERE space_id IS NULL;
CREATE UNIQUE INDEX uq_tool_policy_space  ON tool_policy(tool_name, space_id) WHERE space_id IS NOT NULL;
```

**幂等键**：`idempotency_key = hash(workflow_id + node_id + tool_name + deterministic_target_id)`
- `deterministic_target_id` 只含业务主键（`question_id` / `user_id` / `space_id` / `knowledge_point_id`）与动作类型，**绝不含 LLM 输出文本**。
- 执行前先查 `agent_tasks` 是否已有同幂等键且 `status='completed'` → 有则跳过并返回原结果。
- `config_version` 移出幂等键，改记 `agent_tasks.config_version_snapshot`。
- **`external_api=TRUE` 必须声明 `max_cost_per_call`**，且调用前过 7.2 预算门禁；未声明直接拒绝执行。

**kill switch 四级〔1977–1990；生效时延验收见 16.3 / 3389〕**

| 级别 | 键 | 效果 |
|---|---|---|
| 按工具 | `killswitch.tool.{tool_name}` | 该工具全拒 |
| 按 Agent | `killswitch.agent.{agent_name}` | 该 Agent 所有写工具全拒，只读可用 |
| 按空间 | `killswitch.space.{space_id}` | 该 space 所有写操作冻结 |
| 全局 | `killswitch.all_writes` | 全系统只读 |

开关存 `config_registry` 并镜像 Redis；`ToolExecutor.invoke()` **每次执行前直接读取，不经任何本地缓存**；长工作流每个节点执行前再查一次。生效延迟 = 下一次写调用；验收：翻开关后 **≤ 5 秒内**任一写调用必须被拒。

**审计三件套**〔1993–2029〕：`state_snapshot_before` / `state_snapshot_after` / `approval_user_id` + `approval_ticket_id` + `rollback_reason`；配套 `idempotency_key`、`config_version_snapshot`、`evidence`、`confidence`。

```sql
agent_tasks(
  task_id UUID PK, space_id UUID NOT NULL, user_id UUID NOT NULL, parent_task_id UUID,
  requester TEXT, target TEXT, action TEXT,
  input_refs JSONB, context_refs JSONB, permissions JSONB, budget JSONB, status TEXT,
  state_snapshot_before JSONB, state_snapshot_after JSONB,
  approval_user_id UUID, approval_ticket_id UUID, rollback_reason TEXT,
  output_ref TEXT, result JSONB, evidence JSONB, confidence NUMERIC(4,3), next_actions JSONB,
  idempotency_key TEXT NOT NULL, config_version_snapshot INT,
  created_at TIMESTAMPTZ, completed_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX uq_agent_tasks_idem ON agent_tasks(idempotency_key) WHERE status = 'completed';
```

---

## §9 4.3.3 `user_knowledge_states` 完整 DDL（可直接抄）〔620–659〕

```sql
user_knowledge_states(
  user_id             UUID NOT NULL,
  knowledge_point_id  UUID NOT NULL,   -- 学段/课程节点 ID；账号级唯一，不再绑定 space_id
  canonical_concept_id UUID,           -- 可空；仅在知识映射审核通过后填写
  -- 后验（证据部分，懒衰减；mastery_prob / uncertainty 为读时派生，不落库）
  evid_a              NUMERIC(10,4) NOT NULL DEFAULT 0,
  evid_b              NUMERIC(10,4) NOT NULL DEFAULT 0,
  as_of               TIMESTAMPTZ NOT NULL,
  prior_alpha         NUMERIC(8,4) NOT NULL DEFAULT 1,
  prior_beta          NUMERIC(8,4) NOT NULL DEFAULT 1,
  half_life_days      NUMERIC(6,2) NOT NULL,
  independent_sample_count INT NOT NULL DEFAULT 0,
  last_independent_result  BOOLEAN,
  prev_independent_result  BOOLEAN,
  mastery_level       TEXT NOT NULL CHECK (mastery_level IN
                      ('unmastered','preliminary','basic','proficient','transfer')),
  unstable            BOOLEAN NOT NULL DEFAULT FALSE,
  provisional         BOOLEAN NOT NULL DEFAULT FALSE,   -- 诊断结论待复测确认
  -- 调度（V1 固定间隔）
  sched_step          INT NOT NULL DEFAULT 0,
  next_review_at      TIMESTAMPTZ,
  scheduler_algorithm TEXT NOT NULL DEFAULT 'fixed_interval',
  scheduler_version   TEXT NOT NULL,
  schedule_reason     TEXT,
  -- 先验溯源
  prior_source        TEXT NOT NULL CHECK (prior_source IN
                      ('self_report','imported','graph_topology','peer_aggregate','llm_draft','uniform')),
  prior_confidence    NUMERIC(3,2),                      -- 仅展示 / 排序辅助，不进公式
  prior_version       TEXT,
  estimator_version   TEXT NOT NULL,
  schema_version      INT NOT NULL DEFAULT 1,
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, knowledge_point_id),
  FOREIGN KEY (user_id) REFERENCES users(user_id)
);
```

配套（4.3.1 / 561–596）：`A ← A·λ(t−as_of) + w·y`；`B ← B·λ(t−as_of) + w·(1−y)`；`as_of ← t`。
读时：`A_now = A·λ(now−as_of)`；`alpha = alpha0 + A_now`；`mastery_estimate = alpha/(alpha+beta)`；区间取 Beta 的 `[5%,95%]` 分位；`eff_n = A_now + B_now`；`λ(Δ)=2^(−Δ/H)`，`H=half_life_days` 默认 **45**（对 `{30,45,90}` 做敏感性分析）；先验 `alpha0=m·n0`、`beta0=(1−m)·n0`，`n0` **封顶 10**，先验伪计数**不衰减**。只有 E1/E4/E5 进入后验。

---

## §10 4.2 六档经验权重〔505–548〕

| 代码 | 类型 | V1 `evidence_weight` | 定档依据（可辩驳，非拟合） |
|---|---|---|---|
| **E1** | 独立作答 | **1.00** | 锚点，独立掌握的金标准 |
| **E5** | 变式/迁移 | **0.95** | 比 E1 更难、证据更稀缺，轻微折扣只因样本通常少 |
| **E4** | 延迟复测 | **0.90** | 折扣来自**记忆残留**，不完全等价于首次独立 |
| **E6** | 项目/实践 | **0.85**（沙箱或测试客观判分） / **0.60**（主观成果自评） | 客观判分可信；自评需打折 |
| **E2** | 轻提示后 | **0.40** | 属「辅助下完成」，不得计入独立掌握 |
| **E3** | 引导/讲解后 | **0.20** | 看过解析，仅证明「已接触」，强制触发变式/延迟复测 |

| 条件 | `weight_source` | 权重 |
|---|---|---|
| 正常写入（按上表） | `v1_prior` | 表中值 |
| 找不到合规变式题、延迟 24h 用原题复测（`is_retest=true, retest_degraded=true`） | `degraded` | 基础权重 − 0.10（E4 0.80 / E5 0.85） |
| 某 `(学科, 证据类型)` 累计 ≥ 2000 条且覆盖 ≥ 3 个 space 后反推 | `calibrated` | 校准值 |

**硬规则**：`hint_level_used ∈ {L2,L3,L4}` → `evidence_type` 必须 E3；`viewed_solution_before_answer=TRUE` → 不得为 E1/E4/E5；E3 永远不计入独立掌握。**禁止**把权重做成四位小数，或让 LLM 现场给每条作答打权重。

---

## §11 4.3.2 五级 `mastery_mapping` 判定阈值〔597–619〕

记号：`n_ind` = 未衰减独立证据（E1/E4/E5）条数；`p` = `mastery_estimate`；`lo` = 区间下界。**自上而下取首个命中**：

| 优先级 | 状态 | 条件（全部满足） | 枚举值 |
|---|---|---|---|
| 1 | **迁移掌握** | 满足「熟练掌握」，且 60 天内存在 E5 通过（或客观判分的 E6 通过） | `transfer` |
| 2 | **熟练掌握** | `n_ind ≥ 4`；存在 E4 通过；`lo ≥ 0.60` | `proficient` |
| 3 | **基本掌握** | `n_ind ≥ 3`；`p ≥ 0.70`；`lo ≥ 0.50` | `basic` |
| 4 | **初步理解** | （`n_ind ≥ 1` 且 `p ≥ 0.40`）或 存在 E2 / E3 作答记录 | `preliminary` |
| 5 | **未掌握** | 其余情况 | `unmastered` |

| 失败缓冲条件 | 结果 |
|---|---|
| 最近一次独立作答失败 | 在 `raw_level` 基础**降一级**（下限「初步理解」） |
| 连续两次独立作答失败 | 状态**至多「初步理解」**；若此时 `p < 0.40`，按上表自然落入「未掌握」 |

阈值是经验默认值，进 `ConfigRegistry`，由 16.2「五级状态单调性」回测校准（迁移 ≥ 熟练 ≥ 基本 ≥ 初步 ≥ 未掌握）。**错题销号（6.1）只看 E4/E5 通过，与 `mastery_level` 独立计算。**

---

## §12 8.5 `spaces.settings` JSON 结构〔2455–2527〕

```json
// 初中 space
{ "stage_tag": "middle",
  "scheduler": { "intervals_days": [1,3,7,14,30,60], "interval_scale": 0.8 },
  "scheduler_poc": { "desired_retention": 0.85 },
  "tutor": { "max_hint_level": 2, "policy": "adaptive_L0L3", "solution_view": "after_attempt" },
  "aqse": { "difficulty_range": [0.2, 0.7] },
  "question_types": ["choice","fill","simple_calc"],
  "llm": { "model_alias": "tutor_economy", "max_tokens": 800 },
  "parse_profile": "textbook",
  "capacity": { "daily_new_max": 15, "daily_review_max": 40, "daily_other_max": 10,
                "ability_min_per_week": 2, "exam_prep_max_ratio": 0.4 } }

// 大学 space
{ "stage_tag": "college",
  "scheduler": { "intervals_days": [1,3,7,14,30,60], "interval_scale": 1.0 },
  "scheduler_poc": { "desired_retention": 0.92 },
  "tutor": { "max_hint_level": 4, "policy": "adaptive_L0L3", "solution_view": "on_request" },
  "aqse": { "difficulty_range": [0.5, 0.95] },
  "question_types": ["choice","proof","essay","complex_calc"],
  "llm": { "model_alias": "tutor_quality", "max_tokens": 2000 },
  "parse_profile": "academic_latex",
  "capacity": { "daily_new_max": 8, "daily_review_max": 25, "daily_other_max": 10,
                "ability_min_per_week": 2, "exam_prep_max_ratio": 0.4 } }
```

**三个新增配置域**〔2503–2527〕：

```jsonc
{ "parse_routing": { /* 见 §2.1 逻辑通道路由 */ },
  "budget": { "monthly_credits": {"text":300,"vision":200,"embedding":20,"parse":100},
              "on_exceed": "degrade_to_free_tier", "warn_at": 0.8, "per_doc_max_credits": 2.0 },
  "pii_policy": { "allow_external_raw": false } }   // 默认关，内部自用也不开
```

学段差异落点：`LLMClient`（经济 vs 高质量通道）、`SchedulerKernel`（`interval_scale`）、`TutorAgent`（L2/`after_attempt` vs L4/`on_request`）、`QuestionSelector`（难度上界 0.7 vs 0.95）、`DocumentPipeline`（教材 vs LaTeX 通道）。模型别名 `tutor_economy` / `tutor_quality` / `embed` / `parse` 的路由在网关侧配置，本系统只认别名。

---

## §13 12.4 三条不可协商规则 + 白名单 + 留存〔2819–2891〕

1. **外发必脱敏**：任何离开本机的请求体必须先过 7.2 的 PII 脱敏，`pii_scrubbed=FALSE` 一律拒绝外发（代码断言，非日志告警）。
2. **不整批外发明细**：**禁止**把 `attempt_events` 原始明细整批送给任何外部 API 做「分析」；外部只接收**单题单人的最小上下文**（一次解析、一次讲解），或**已聚合到不可回溯个人的统计**（如某知识点群体成功率，且 n ≥ 30）。
3. **成本与数据同账**：每次外发都留 `space_id / user_id / cost_class / pii_scrubbed / external_task_id`。

```jsonc
// config_registry.external_egress（默认全关）
{ "allow_list": [
    { "channel": "llm_text",   "pii_policy": "scrub_required", "purpose": ["tutor","classify","report"] },
    { "channel": "llm_vision", "pii_policy": "scrub_required", "purpose": ["parse_fallback","handwriting"] },
    { "channel": "doc_parse",  "pii_policy": "scrub_required", "purpose": ["import","exam_scan"] },
    { "channel": "embedding",  "pii_policy": "scrub_required", "purpose": ["index"] } ],
  "deny_by_default": true,
  "retention_external_days": 0,     // 要求供应商零留存/不用于训练；0 = 必须书面确认条款
  "audit_every_call": true }
```

`deny_by_default=true`：新加任何外发通道必须先改配置，**不允许代码里偷偷加一个 `requests.post`**。`retention_external_days=0` 不是「删得快」，而是**必须拿到供应商关于留存与训练用途的书面条款**；拿不到 → 该通道不得承载含个人数据的内容。

| 级别 | 数据 | 外发 | 本地留存 | 删除 |
|---|---|---|---|---|
| **L3 敏感** | 作答明细、手写过程、错题照片、诊断与成长报告 | 仅脱敏后、仅白名单通道 | 在线 **24 个月**，之后归档 | 用户可请求清除，级联删归档 |
| **L2 内部** | 题库（含 AI 生成草稿）、知识库切片 | 可（脱敏） | 与空间同生命周期 | 删空间即级联 |
| **L1 公开** | 公开题库、公共图谱 | 可 | 永久 | 仅管理员 |
| **L0 密钥** | 网关 Key、PII 映射表明文、供应商凭证 | **永不外发** | 服务端加密，`plaintext` 仅运行时解密 | 不归档 |

- `pii_mapping.plaintext_enc` 用服务端主密钥加密（KMS 或环境变量注入的 KEK），**不进备份明文、不进日志**〔2868〕；用户可一键导出本人全部 L3 数据。
- **未成年人**：初中/高中账号需 `guardian_consent_at`，未确认不启用拍照导入与 AI 讲解；未成年人不参与 `peer_aggregate` 聚合；成长报告默认简单模式〔2873–2881〕。
- **先验偏见**：只聚合到知识点粒度，绝不引入人口属性；样本 < 30 不出先验；每季度检查，某组连续两季偏差 > 15 个百分点 → 停用该知识点 `peer_aggregate`〔2882–2891〕。

---

## §14 附录 D 调用禁区清单（CI 逐条可勾选）〔3661–3696〕

- [ ] 业务模块无 `openai.` / `anthropic.` / 任何厂商 SDK 直连（只允许 `adapters/` 目录）
- [ ] 业务模块无 `requests.post(llm_endpoint)` 绕过 `LLMClient`
- [ ] 业务模块无 `pdfplumber` / `fitz` / 本地 OCR 库 / 本地 embedding 模型调用
- [ ] 业务模块无 `INSERT INTO attempt_events`（必须过 `EvidenceEventStore`）
- [ ] 业务模块无直接 `SELECT * FROM questions`（必须过 `RetrievalService`）
- [ ] 业务模块无 `ORDER BY embedding <=>`（必须过 `RetrievalService`）
- [ ] `app/agents/` 目录 grep `"INSERT|UPDATE|DELETE"` 结果为 0（必须过 `ToolExecutor`）
- [ ] 任何 Tool 调用未声明 `max_cost_per_call` 而 `external_api=TRUE` → 拒绝
- [ ] 任何外发请求 `pii_scrubbed != TRUE` → 拒绝
- [ ] 缓存 key 含 `space_id` 与 `prompt_version`
- [ ] 无 `if user.stage == 'xxx'` 分支（学段差异走 `spaces.settings`）
- [ ] 无 `if provider == 'xxx'` 分支（供应商走配置与熔断）
- [ ] 所有查询按数据归属带 `user_id` / `space_id` / `stage_tag`（或显式声明为全局公共数据）
- [ ] 公共题检索必须带 `active_stage_tag`；禁止跨学段召回
- [ ] 个人画像查询按 `user_id`；不得要求或伪造 `space_id`
- [ ] 用户贡献题目不得直接改写为 public；必须经 `QuestionPublicationService` 与唯一管理员审核
- [ ] 管理员编辑必须写 `question_review_events`；公共发布必须有独立 `question_id`
- [ ] 删除 `shared_to_space` 死字段；个人题集可见性不得由裸 UUID 决定
- [ ] 迁移脚本对核心表有 `-- require_space_id` 注释与过滤
- [ ] 异步解析重提使用同一 `idempotency_key`，不含 LLM 输出
- [ ] `torch` 不在生产 `requirements`（仅离线脚本）
- [ ] PoC 代码未进入生产链路
- [ ] 固定间隔序列 / `interval_scale` / `mastery_mapping` 阈值只来自配置，代码无魔法数字
- [ ] 先修是否达标只调用 `SchedulerKernel.prereq_gap()`，选题侧无第二套阈值
- [ ] `mastery_level` 只由 `mastery_mapping` 函数产出，业务代码不直接写该列
- [ ] `ToolExecutor` 执行前直读 kill switch，无本地缓存
- [ ] 分区表主键含分区键；核心表复合外键 `(space_id, user_id)` 已声明
- [ ] 题目查询经 `RetrievalService` 的 `_space_filter`（含 `visibility` 条件）
- [ ] 新依赖已过 CI 许可证白名单（不只对照附录 A）
- [ ] 前端无法获取网关 API Key 与 `base_url` 明文
- [ ] `spaces.settings` 改动已更新 JSON Schema

---

## §15 契约速查（跨章节复用的 8 个数字）

| 项 | 值 | 出处 |
|---|---|---|
| access_token / refresh_token | 15min / 7d | 8.6 / 2530 |
| 幂等唯一键 | `(space_id, user_id, client_attempt_id)` | 7.4 / 1681 |
| `half_life_days` 默认 | 45（敏感性 30/45/90） | 4.3.1 / 573；17.3 / 3492 |
| `prereq_gap` 阈值 | `prereq_floor = 0.35`，`n_ind ≥ 2` | 6.2.2 / 994 |
| 间隔表 | `[1,3,7,14,30,60]`，s 上限 5 | 6.2.1 / 963 |
| 配置版本 TTL | 1 秒 | 7.7 / 1885 |
| kill switch 生效时延 | ≤ 5 秒 | 16.3 / 3389 |
| ECE 门槛 | 相对降 15% 且绝对值 ≤ 0.05 | 7.6 / 1820；16.2 / 3363 |

---

*本文完 · 覆盖项目书 2.1-B、4.2、4.3.1–4.3.3、6.2.1、7.1–7.8、8.3、8.5、12.4、附录 D。*