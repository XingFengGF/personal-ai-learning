# DOMAIN_MAP — 8 个模块的实现清单（V1 基线）

> 来源：`项目书/个人AI学习与成长系统_项目书_v2.4_账号级画像与学段公共题库修订版.md`（3767 行）。
> 本文只做提炼，不新增需求。凡项目书未定义的表列 / 方法，一律标 **「待定：项目书未定义」**。
> 行号指项目书原文件行号，可直接 `sed -n 'A,Bp'` 跳读。
> 接口签名凡是项目书原文给出的，标 **〔原文〕**；由章节推导的，标 **〔推导〕**；只给名字未给签名的，标 **〔名〕**。

---

## 0. 全局约定（所有模块共用）

### 0.1 三种归属键（8.1 / 2044–2119、8.2 / 2120–2218）

| 数据类型 | 主归属键 | 访问规则 | 项目书 |
|---|---|---|---|
| 账号个人数据（画像、作答、错题集、收藏、笔记） | `user_id` | 本人可访问；同 space 其他人**不得**自动读取 | 8.2 表 / 2124 |
| space 场景数据（课程配置、目标、计划、任务、空间知识库） | `space_id` | 必须 active membership + 角色权限 | 8.2 表 / 2125 |
| space 内作答上下文 | `space_id + user_id` | 事件保留发生时的 space；写入时校验当时 membership | 8.2 表 / 2126 |
| 学段公共题目 | `stage_tag` | 只允许匹配当前课程上下文 `active_stage_tag` | 8.2 表 / 2127 |
| 公共图谱 | 学科 / `graph_version` | 只读共享；space 通过裁剪表子集化 | 8.2 表 / 2128 |

**迁移脚本必须标注** `-- data_scope: account|space|stage_public|global`，CI 按归属检查过滤键；禁止「一律必须带 space_id」的错误门禁（8.2 / 2199–2208）。

### 0.2 共享内核的注册约定（7.0 / 1139–1158、12.2 / 2747–2768）

七个能力是**单例服务**，注册进 `ctx`，其他模块**只准调用，不准自行实现**：
`LLMClient`、`DocumentPipeline`、`RetrievalService`、`EvidenceEventStore`、`ReviewScheduler`、`ConfigRegistry`、`WorkflowRunner`(+`ToolExecutor`)；`EvaluationRunner` 仅离线。

- 模块「拥有」某个内核只是**行政归属**（谁维护表与迁移），不是调用关系。
- 内核**不得**反向调用业务模块；业务模块 → 内核的单向调用不受模块间 DAG 约束。
- 违反即架构违规，见附录 D / 3661–3696。

### 0.3 RequestContext（全模块统一入参）〔推导：字段来源分散〕

```python
@dataclass(frozen=True)
class RequestContext:
    user_id: str
    space_id: str                      # 8.6：后端每个请求只认 token 里的 space_id
    role: Literal["owner", "member"]   # JWT payload / 2531
    active_stage_tag: Literal["middle","high","college","vocational","adult"] | None  # 2366
    allowed_quality_grades: list[str]  # 2378 正式测评仅 A/B
    task_type: str | None              # 1190 LLM 调用任务类型
    agent_task_id: str | None          # 1265 llm_call_logs 需要
```
其余字段待定：项目书未定义统一的 `RequestContext` 定义，只在不同章节零散引用上述字段。

### 0.4 12.3 关键防呆字段（不可省略，2769–2818）

- `attempt_events`：`space_id`、`user_id`、`evidence_type`(E1–E6)、`hint_level_used`(L0–L4)、`viewed_solution_before_answer`、`duration_ms`、`is_retest`、`parent_attempt_id`、`evidence_weight`、`weight_source`、`soft_evidence_weight`、`question_version`、`estimator_version`、`client_attempt_id`、`corrects_attempt_id`、`external_task_id`
- `user_knowledge_states`：完整 DDL 见 4.3.3 / 620–659；`mastery_prob` / `uncertainty` **读时派生，不落库**
- `knowledge_chunks`：`space_id`、`parse_generation`、`index_version`、`chunk_type`（含 `latex_heavy`）、`source_page`、`source_bbox`、`owner_acl`（预留）
- **所有业务表**：归属键 + `schema_version` + `created_at` / `updated_at`

---

## 1. `identity` — 用户与空间

**项目书行号**：2044–2218（8.1、8.2）、2528–2552（8.6）、2587–2614（8.8）、2873–2881（未成年人）

### 1.1 职责与边界

- 一句话：维持三类归属键的「主体」——账号、space、成员关系，并签发只含 `{user_id, space_id, role}` 的轻量 JWT。
- **不做**：SSO / OAuth / LDAP、邮箱验证、自助密码重置（仅管理员重置）、细粒度「谁看了谁的题」审计（2543–2547）；不做 SaaS 多租户、不按学段拆管理员。

### 1.2 对外契约（注册到 `ctx`）

```python
class IdentityService(ABC):                      # 〔推导〕8.6 只给流程，未给 ABC
    async def register(self, email: str, password: str) -> User: ...      # bcrypt；is_active=FALSE，管理员手动激活
    async def login(self, email: str, password: str) -> TokenPair: ...    # access 15min + refresh 7d
    async def refresh(self, refresh_token: str) -> TokenPair: ...
    async def switch_space(self, ctx: RequestContext, space_id: str) -> TokenPair: ...  # 前端换 space 刷新 token
    async def create_invite(self, ctx: RequestContext) -> str: ...        # 生成 spaces.invite_code
    async def join_by_invite(self, user_id: str, invite_code: str) -> Membership: ...
    async def assert_active_membership(self, space_id: str, user_id: str) -> None: ...  # 触发器同名语义（8.2）
    def decode_token(self, token: str) -> RequestContext: ...             # 中间件：从 JWT 提取 → 注入 ctx
```

JWT payload 固定为 `{ user_id, space_id, role }`（2531）；**每个请求只认 token 内的 `space_id`**，不查数据库默认 space（2548–2552）。

### 1.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `users` | `user_id` PK、`email` UNIQUE、`password_hash`、`display_name`、`is_active` DEFAULT FALSE、`is_platform_admin` DEFAULT FALSE、`created_at` | account | `CREATE UNIQUE INDEX uq_single_platform_admin ON users(is_platform_admin) WHERE is_platform_admin = TRUE`（2074–2076，全平台最多一个管理员） |
| `spaces` | `space_id` PK、`space_name`、`stage_tag ∈ {middle,high,college,vocational,adult,mixed}`、`owner_id`、`invite_code` UNIQUE、`settings JSONB`、`created_at` | space | `settings` 走 JSON Schema 强校验（7.7 / 1889） |
| `space_memberships` | `(space_id, user_id)` PK、`role ∈ {owner,member}`、`joined_at`、`status ∈ {active,suspended,left}` DEFAULT active、`guardian_consent_at` | space | 复合外键被 `goals` 等引用（8.2 / 2151） |
| `learning_spaces` | **待定：项目书未定义列**（仅 12.3 数据域 #2 列出表名 / 2776） | space | — |

### 1.4 业务规则与不变量

1. **8.1 三种归属边界**：账号级 / space 级 / 学段公共资源三分，禁止把三者都挂 `space_id`（2046–2058）。
2. **8.1 `mixed` space**：`stage_tag='mixed'` 不代表存在混合公共题库；每个课程上下文必须显式 `active_stage_tag`，**没有明确学段时不得检索或发布到公共题库**（2114–2118）。
3. **8.1 管理员唯一**：`is_platform_admin` 全平台唯一，跨学段统一审核；发布时由题目自身 `stage_tag` 决定进入哪个公共池（2085–2102）。
4. **8.2 membership 是协作边界，不是画像边界**：退出后立即撤销 space 读写/邀请/协作权限；`status='left'` 后个人画像、错题、作答历史仍归本人，**不得级联删除**（2209–2218）。
5. **8.2 写入时校验**：`attempt_events` 写入必须是 active membership（`trg_attempt_membership`，2155–2172）；space 场景数据用复合外键 `(space_id, owner_user_id) → space_memberships`（2150–2154）。
6. **8.6 注册待激活**：注册即 `is_active=FALSE`，管理员手动激活（2529–2532）。
7. **8.6 邀请**：老师生成 `invite_code` → 学生填入 → 建 membership；老师**不**自动获得学生账号级完整画像、其他 space 记录、个人错题集读取权（2535–2542）。
8. **12.4 未成年人**：初中/高中账号需 `guardian_consent_at`；未确认不启用拍照导入与 AI 讲解（2873–2877）。
9. **8.8 权限边界**：用户本人拥有完整画像；space owner / teacher 只能读当前 space 被授权的课程表现视图（2606–2613）。

### 1.5 V1 落地深度 vs V2 预留

| 项 | V1 必须 | V2 预留 |
|---|---|---|
| 认证 | access 15min / refresh 7d、JWT 三字段、中间件注入 | — |
| 触发器与复合外键 | `trg_attempt_membership`、`(space_id,user_id)` 复合外键（阶段 0 阻塞项） | — |
| `is_platform_admin` + 唯一索引 | 建 | — |
| `guardian_consent_at` | 建字段 | 报告默认简单模式联动（4.6） |
| `learning_spaces` | 仅按 12.3 建表占位 | 子空间/自定义空间细化（6.3） |
| SSO / 邮箱验证 / 自助重置 | **不做** | 不计划 |

---

## 2. `questions` — 题库与审核

**项目书行号**：366–421（3.1–3.3）、2219–2395（8.3）、379–402（质量 A/B/C）

### 2.1 职责与边界

- 一句话：维护**单表 `questions`**（public / space 两类来源、三类资源）与版本 / UQFP / 个人题集 / 贡献审核链路。
- **不做**：不做检索（走 `RetrievalService`，8.3 / 2365）；不做判分与作答（走 `attempts`）；不存用户学习记录（错题、作答、画像永远归账号，8.3 / 2278–2291）。

### 2.2 对外契约（注册到 `ctx`）

```python
class QuestionRepository(ABC):                          # 〔推导〕
    async def get(self, ctx: RequestContext, question_id: str) -> Question: ...
    async def create_private(self, ctx: RequestContext, content: dict) -> Question: ...   # source_type='space', visibility='private'
    async def list_visible(self, ctx: RequestContext, *, stage_tag: str) -> list[Question]: ...  # 过滤规则见 2365–2395

class QuestionContributionService(ABC):                 # 〔推导〕
    async def submit(self, ctx, source_question_id: str, target_stage_tag: str) -> Contribution: ...
    async def preprocess(self, contribution_id: str) -> PreprocessResult: ...  # 隐私清理/完整性/评级/近重复

class QuestionPublicationService(ABC):                  # 〔名〕2348–2364；签名待定
    async def approve_and_publish(self, admin_ctx: RequestContext, contribution_id: str) -> str: ...  # 返回新建 public question_id
    async def unpublish(self, admin_ctx: RequestContext, public_question_id: str, reason: str) -> None: ...
```

### 2.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `questions` | `question_id` PK、`source_type ∈ {public,space}`、`stage_tag ∈ {middle,high,college,vocational,adult}`、`space_id`、`visibility ∈ {space,private}`、`owner_user_id`、`quality_grade ∈ {A,B,C}`、`review_status ∈ {draft,pending,approved,rejected,withdrawn}`、`content_json`、`content_hash`、`source_ref JSONB`、`schema_version`、`created_at`、`updated_at` | public→学段；space→space | `CHECK`：public ⇒ `space_id IS NULL AND visibility='space' AND owner_user_id IS NULL AND review_status='approved'`；space ⇒ `space_id IS NOT NULL`；`visibility='private' ⇒ owner_user_id NOT NULL`；`UNIQUE(question_id, stage_tag)`；`idx_public_questions_stage(stage_tag, quality_grade) WHERE source_type='public' AND review_status='approved'`；`idx_space_questions_scope(space_id, stage_tag, visibility)`（2223–2268） |
| `user_question_set_items` | `(user_id, question_id, set_kind)` PK、`set_kind ∈ {favorite,wrong_book,note}`、`note`、`first_added_at`、`last_updated_at` | **account** | 主键即唯一约束；**已删除 `shared_to_space`**（2278–2291、3660） |
| `question_versions` | **待定：项目书未定义列**（仅 12.3 / 2778 列名）；语义为题目多版本，`attempt_events.question_version` 引用它 | 随题目 | — |
| `question_profiles_uqfp` | **待定：列未定义**；字段组见 3.3 / 403–421 六组：基础信息、知识结构、能力结构、解题特征、训练与测量、质量与验证 | 随题目 | 版本化 JSON 扩展槽 |
| `question_contributions` | `contribution_id` PK、`source_question_id`、`contributor_user_id`、`target_stage_tag`、`sanitized_content JSONB`、`pii_scrubbed`、`quality_grade`、`duplicate_of`、`status ∈ {pending,approved,returned,rejected,withdrawn}`、`submitted_at`、`reviewed_by`、`reviewed_at`、`review_note`、`published_question_id` | account→stage_public | `pii_scrubbed=TRUE` 是跨账号发布硬门槛（2334–2337） |
| `question_review_events` | `review_event_id` PK、`contribution_id`、`admin_user_id`、`action ∈ {edit,approve,return,reject,withdraw,unpublish}`、`before_json`、`after_json`、`reason`、`created_at` | 审计 | 管理员每次编辑必写（2340–2343） |

### 2.4 业务规则与不变量

1. **3.1 单表三资源**：公共题 `source_type='public'` + `stage_tag`；space 题 `visibility='space'`；个人私有题 `visibility='private'` + `owner_user_id` 必填（2270–2277）。
2. **8.3 公共题写入隔离**：普通业务服务**不得**直接写 `source_type='public'`；只有 `QuestionPublicationService` 用专用 DB 角色（`question_publication_role`）通过 `SECURITY DEFINER` 函数发布，`trg_public_question_guard` 只允许该角色写（2348–2364）。
3. **8.3 审核通过 = 复制**：创建**新** `questions` 记录（public、`space_id=NULL`、`owner_user_id=NULL`、`stage_tag=target_stage_tag`），回写 `published_question_id`；**不得把个人原题直接改成 public**（2334–2345）。
4. **8.3 个人记录不转移**：发布后个人错题集、作答、笔记、画像不转移不合并不公开；撤销发布只改公共题状态（2344–2345）。
5. **3.2 质量等级**：A = 来源明确且答案经独立验证；B = 资料依据与逻辑检查较充分；C = 证据或验证不足，仅低风险辅助练习或待审核队列（379–401）。
6. **3.2 用户确认不得单独构成 B**：必须有至少一项独立证据（权威来源对照或规则校验）（398–402）。
7. **3.2 按题型证据审核，不按学科封顶**：表达式等价（Math-Verify / SymPy）只是数学/物理的一类验证器（381–397）。
8. **8.4 数据源批次上限 B**：cn-math-taxonomy 题目质量最高 B，禁止给 A；抽检不过整批降 C（2420–2427）。
9. **近重复**：先规范化哈希精确匹配，再按同学段 + 知识点 + 语义相似度检测；命中只提示管理员合并/拒绝，不自动覆盖（2324–2328）。
10. **8.3 检索契约**：公共题按 `stage_tag` 隔离、space 题按 space 隔离、私有题按 user 隔离；**候选不足不得删条件凑数**（2365–2395）。

### 2.5 V1 深度 vs V2 预留

| 项 | V1 必须 | V2 |
|---|---|---|
| `questions` 单表 + 四约束 | 建（阶段 0，简化 UQFP） | — |
| 质量等级 + `review_status` | 写入并作为检索过滤条件 | 按题型验证器扩展 |
| `question_versions` / `question_profiles_uqfp` | **建表**，UQFP 只填 V1 必填组（基础信息、知识结构核心点、质量与验证） | 能力结构、解题特征、统计校准难度 |
| 贡献 + 审核 + 发布 | `question_contributions` / `question_review_events` / `QuestionPublicationService`（阶段 2） | 审核队列自动化 |
| `user_question_set_items` | 建（`shared_to_space` 已删） | — |
| AI 生成题 | 默认 C 级草稿进待确认队列，**V1 不设命题 Agent**（14.2 / 3117） | — |

---

## 3. `knowledge` — 知识图谱与能力图谱

**项目书行号**：423–457（3.4）、2396–2454（8.4）、432–457（能力五层）

### 3.1 职责与边界

- 一句话：维护「公共客观拓扑 + 空间裁剪」两层知识图谱与五层能力维度定义，为调度/选题提供确定性先修关系。
- **不做**：不做先修是否达标的判定（唯一权威是 `SchedulerKernel.prereq_gap()`，6.2.2 / 1000–1006）；不做能力估计（`user_capability_states` 归 `attempts`）；不引入图数据库（13.5，递归 CTE 足够）。

### 3.2 对外契约（注册到 `ctx`）

```python
class KnowledgeGraphService(ABC):                    # 〔推导〕
    async def prereqs(self, node_id: str) -> list[KnowledgeEdge]: ...        # 只返回 relation_type='prerequisite'
    async def subgraph(self, space_id: str) -> Subgraph: ...                 # 公共图谱 + space_graph_overrides 裁剪
    async def nodes_for_stage(self, stage_tag: str) -> list[KnowledgeNode]: ...

class CapabilityService(ABC):                        # 〔推导〕
    async def dimensions(self, layer: int) -> list[CapabilityDimension]: ...  # 五层，见 432–445
    async def link_question(self, question_id: str, dim_id: str, role: str) -> None: ...  # V1 允许手动关联（15 / 3294）
```

### 3.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `knowledge_nodes` | **待定：项目书未定义完整列**；必含 `node_id`、`source_ref`、`license_ref`、`graph_version`（8.4 规则 3 / 2440–2444） | 学科 / 公共 | 记 `source_ref='cn-math-taxonomy@vYYYY.MM.DD'` |
| `knowledge_edges` | **待定：列未定义**；必含 `relation_type` enum（V1 仅 `prerequisite` / `unknown`） | 学科 / 公共 | 3.4 / 448–456 |
| `space_graph_overrides` | `(space_id, node_id)` PK、`is_enabled` DEFAULT TRUE、`custom_prereqs JSONB` | space | DDL 见 2444–2450 |
| `capability_dimensions` | **待定：项目书未定义列**（整表新增，V1 建表，3269+3449）；语义为五层维度 | 全局 | 每层可挂维度；V1 手动关联 |
| `question_capability_links` | **待定：项目书未定义列**；语义 `(question_id, dimension_id, role)` | 随题目 | V1 允许手动关联（3294） |

### 3.4 业务规则与不变量

1. **3.4 两图不做固定一对一映射**：同一题可涉及多知识点与多能力（430–457）。
2. **3.4 关系类型 V1 收敛**：`knowledge_edges.relation_type` 建 enum，**V1 只允许写 `prerequisite` 与 `unknown`**；相关/对比/推导/冲突一律不落库（448–456）。
3. **3.4 V2 升级路径**：积累 ≥ 5000 条作答后，用转移概率矩阵（先错 A 再错 B 的条件概率）从 `unknown` 推断，人工抽检确认后才可升 `prerequisite`（456）。
4. **8.4 两层结构**：公共图谱全 space 共享 + `space_graph_overrides` 只做可见子图与可选先修覆盖；维护成本不随 space 增长（2396–2454）。
5. **8.4 导入四条硬约束**：① 质量最高 B；② 先修边按学科抽检 10%，错误率 > 20% 则该学科图谱不启用、退回均匀先验；③ 必记 `source_ref` / `license_ref` / `graph_version`；④ 数据许可证单独核并存档（2420–2450）。
6. **8.4 换版本 = 新 `graph_version`**：旧状态不失效但标 `prior_version`，可回溯（2442–2444）。
7. **6.2.2 先修抑制的唯一实现**在 `SchedulerKernel`，本模块只提供边（987–1013）。

### 3.5 V1 深度 vs V2 预留

| 项 | V1 必须 | V2 |
|---|---|---|
| `knowledge_nodes` / `knowledge_edges` | 建表；写入 `source_ref`/`graph_version`/`license_ref`；只写两种关系 | 从 `unknown` 推断关系类型 |
| `space_graph_overrides` | 建表（8.4 明确「不因为已有现成图谱就跳过裁剪表」） | — |
| `capability_dimensions` + `question_capability_links` | **建表并允许手动关联**（15 章预留项） | 能力多维估计 |
| 图谱推理 | 不实现（1.2：仅骨架 + PoC） | 深度推理 |

---

## 4. `attempts` — 作答证据与认知状态

**项目书行号**：470–849（第 4 章）、1638–1738（7.4）、2779–2782（12.3 数据域 7/8）

### 4.1 职责与边界

- 一句话：全系统唯一证据源 `attempt_events` 的唯一写入口，以及账号级 Beta 后验状态 `user_knowledge_states` / `user_capability_states` 的唯一更新方。
- **不做**：不做时间安排（`planning`）、不做题目内容（`questions`）、不做展示措辞（4.6 归前端）；**任何模块禁止直接 `INSERT attempt_events`**（7.0 / 1146、附录 D）。

### 4.2 对外契约（注册到 `ctx`）

```python
class EvidenceEventStore(ABC):                     # 〔原文〕7.4 / 1646–1664
    async def record_attempt(self, ctx: RequestContext, event: AttemptEventInput) -> AttemptEvent: ...
    async def record_retest(self, ctx, original_attempt_id: str, event: AttemptEventInput) -> AttemptEvent: ...
        # 自动置 is_retest=True, parent_attempt_id
    async def get_evidence_chain(self, ctx, user_id: str, knowledge_point_id: str) -> list[AttemptEvent]: ...

class CognitiveStateEstimator(ABC):                 # 〔名〕12.2 / 2736；签名待定
    async def update(self, ctx, event: AttemptEvent) -> UserKnowledgeState: ...   # 4.3.1 增量
    async def read(self, ctx, user_id: str, knowledge_point_id: str, *, now: datetime) -> StateView: ...
        # 读时懒衰减，返回 mastery_estimate / [lo,hi] / eff_n；mastery_prob 不落库
    def map_mastery_level(self, state: StateView, *, cfg: MasteryMappingCfg) -> str: ...  # 4.3.2 纯函数
```

### 4.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `attempt_events` | `attempt_id` PK、`space_id`、`user_id`、`question_id`、`question_version`、`stage_tag`、`evidence_type`、`hint_level_used`、`viewed_solution_before_answer`、`is_retest`、`parent_attempt_id`、`is_correct`、`duration_ms`、`step_records JSONB`、`error_type`、`evidence_weight NUMERIC(4,3) NOT NULL`、`weight_source`、`hint_detail JSONB`、`parser_confidence`、`soft_evidence_weight`、`external_task_id`、`estimator_version`、`client_attempt_id`、`corrects_attempt_id`、`created_at` | **space + user**（事件保留发生时的 space） | `FOREIGN KEY (space_id, user_id) REFERENCES space_memberships`；`UNIQUE(space_id, user_id, client_attempt_id)`；`INDEX(space_id, user_id, question_id, created_at DESC)`；触发器 `trg_attempt_membership` + `trg_attempt_question_scope`（1688–1738、2155–2197） |
| `user_knowledge_states` | 完整 DDL 见 4.3.3 / 620–659；核心：`(user_id, knowledge_point_id)` PK、`canonical_concept_id`、`evid_a`、`evid_b`、`as_of`、`prior_alpha/beta`、`half_life_days`、`independent_sample_count`、`last/prev_independent_result`、`mastery_level`、`unstable`、`provisional`、`sched_step`、`next_review_at`、`scheduler_algorithm`、`scheduler_version`、`schedule_reason`、`prior_source`、`prior_confidence`、`prior_version`、`estimator_version`、`schema_version`、`updated_at` | **account**（不含 `space_id`） | PK 即唯一；FK 仅 `user_id → users`；**不得有 membership 复合外键**（8.2 / 2174） |
| `user_capability_states` | **待定：项目书未定义列**（12.3 / 2782 仅表名，账号级） | **account** | — |

### 4.4 业务规则与不变量

1. **4.2 六档权重**：E1=1.00、E5=0.95、E4=0.90、E6=0.85/0.60、E2=0.40、E3=0.20；写入时由 Store 按表填充 `evidence_weight`（505–543，详见 CONTRACTS §10）。
2. **4.2 硬规则**：`hint_level_used ∈ {L2,L3,L4}` → `evidence_type` **必须** E3；`viewed_solution_before_answer=TRUE` → 不得为 E1/E4/E5；E3 永远不计入独立掌握（536–543）。
3. **4.2 四口径不可互替**：`evidence_type`（情境）/ `evidence_weight`（经验折扣）/ `independent_sample_count`（独立条数）/ `mastery_level`（规则映射）；权重相加不得冒充独立样本数（521–526）。
4. **4.3.1 只有 E1/E4/E5 进 Beta 后验**；E2 进辅助统计、E3 不进、E6 单独保留（561–566）。
5. **4.3.1 先验**：`alpha0 = m·n0`、`beta0 = (1−m)·n0`，`n0` 封顶 10；无可用先验 `Beta(1,1)`；先验伪计数**不衰减**（568–572）。
6. **4.3.1 增量与衰减**：`λ(Δ)=2^(−Δ/H)`，`H=half_life_days` 默认 **45**；状态只存 `A,B,as_of`，读时懒衰减，**无需回放历史**（574–596）。
7. **4.3.1 区间**：`[5%,95%]` Beta 分位数；久未验证时后验向先验回归、区间变宽是预期行为（592–594）。
8. **4.3.2 五级映射自上而下取首个命中**；失败缓冲：最近一次独立失败降一级（下限初步理解），连续两次至多初步理解，`p<0.40` 落未掌握（597–619，确定性表见 CONTRACTS §11）。
9. **4.3.2 `mastery_level` 只由 `mastery_mapping` 产出**，业务代码不得直接写该列（附录 D / 3681）。
10. **7.4 幂等与更正**：`client_attempt_id` 由客户端生成，`UNIQUE(space_id,user_id,client_attempt_id)`；更正 = 写反向事件 `corrects_attempt_id`，**不改历史行**，状态由重算得到（1675–1687）。
11. **7.4 并发**：同一 `(user_id, knowledge_point_id)` 更新用 `pg_advisory_xact_lock(hashtext(user_id||knowledge_point_id))`，或乐观锁 `version` 重试；该用例必须写进单测（1679–1681）。
12. **7.4 E3 联动**：E3 写入后自动触发变式/延迟复测任务入队（1665–1674）。
13. **4.3 账号级不复制**：切换 space 不复制、不重置状态；`attempt_events.space_id` 仅作来源，不作画像分区键（8.2 / 2132–2146）。
14. **4.4 冷启动**：`prior_source ∈ {self_report,imported,graph_topology,peer_aggregate,llm_draft,uniform}`；`prior_confidence` 只用于展示与候选排序，**不进公式**（679–833）。
15. **4.6 展示**：禁止直接展示「置信区间/不确定性 0.73」；默认简单模式，可切详细模式（838–849）。

### 4.5 V1 深度 vs V2 预留

| 项 | V1 必须 | V2 预留 |
|---|---|---|
| `attempt_events` 全部防呆字段 | 建 + 写入（含 `hint_detail`、`parser_confidence`、`soft_evidence_weight`） | `soft_evidence_weight` 开始消费（CoLearn 软证据） |
| Beta 后验 + 五级映射 + `provisional` / `unstable` | 生产级（MVP 阻塞项） | — |
| `weight_source='calibrated'` | 只写 `v1_prior` / `degraded`；校准门槛 ≥2000 条且 ≥3 space（545–548） | 校准 |
| `user_capability_states` | 建表占位（账号级） | 能力多维估计（pyBKT/EduCDM/IRT，660–671） |
| `canonical_concept_id` | 建字段，**映射审核通过后才填**（8.8 / 2600） | 跨学段选择性继承 |
| E6 项目证据 | 字段支持（`evidence_type='E6'`） | 沙箱客观判分 |

---

## 5. `planning` — 目标、计划与调度

**项目书行号**：850–923（第 5 章 AQSE）、924–1133（第 6 章）、1739–1763（7.5）

### 5.1 职责与边界

- 一句话：唯一的生产复习调度器（固定间隔 + `prereq_gap()` + 容量账本）+ 目标/计划/任务 + AQSE 两阶段选题。
- **不做**：不做 FSRS 生产调度（V1 仅离线 PoC，6.2.4 / 1082）；不做状态估计（`attempts`）；不做 LLM 讲解（`tutor`）。

### 5.2 对外契约（注册到 `ctx`）

```python
class ReviewScheduler(ABC):                        # 〔原文〕7.5 / 1744–1762
    @abstractmethod
    async def compute_due(self, ctx, state: UserKnowledgeState) -> datetime: ...
    @abstractmethod
    async def apply_structural_boost(self, ctx, candidates: list[ReviewCandidate]) -> list[ReviewCandidate]: ...
    @abstractmethod
    async def allocate_daily_batch(self, ctx, candidates: list[ReviewCandidate], quota: int) -> list[ReviewCandidate]: ...

    # 6.2.2 唯一权威判据（5.1 硬约束必须调用同一函数）
    def prereq_gap(self, p: StateView, *, prereq_floor: float = 0.35) -> bool: ...

class QuestionSelector(ABC):                       # 〔名〕12.2 / 2737；签名待定
    async def next_batch(self, ctx, *, task_type: str, n: int) -> list[Question]: ...
    # 两阶段：硬约束（5.1 / 857–867）→ 规则排序（5.1 / 868–880）

class CapacityLedger(ABC):                         # 〔推导〕6.2.3 / 1014–1081
    async def allocate(self, ctx, ledger_date: date) -> Allocation: ...   # 事务 + SELECT … FOR UPDATE，幂等
```

### 5.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `goals` | **待定：项目书未定义列**；必有 `space_id`、`owner_user_id` | space | 复合外键 `(space_id, owner_user_id) → space_memberships`（2150–2154） |
| `plans` | **待定：列未定义** | space | 更新/删除必须带 `space_id`（8.2 / 2196） |
| `tasks` | **待定：列未定义**；必有 `due_at`、`defer_reason`、`scheduler_algorithm`、`scheduler_version`、`schedule_reason`（6.2 / 951、6.2.3 / 1060） | space | 同上 |
| `capacity_ledger` | `(user_id, ledger_date)` **唯一**、`alloc JSONB`、`remaining`（附录 C / 3648；6.2.3 / 1056–1058） | **account（账号日账本）** | 唯一键保证多 space 不重复分配每日负荷；分配在单事务内 `SELECT … FOR UPDATE` |
| `fsrs_params` | `space_id`、`user_id`、`params`、`trained_on_count`、`trained_at`（13.3 / 3018；附录 C / 3640） | 离线结果 | **仅离线脚本写，生产只读** |

### 5.4 业务规则与不变量

1. **6.2 V1 只有一个生产调度器**：固定间隔 + `prereq_gap()` + 容量账本；FSRS **不得写生产 `due_at`**（946–957、1082–1085）。
2. **6.2 复习日期唯一**由后端 `SchedulerKernel` 计算，前端不实现第二套（953–955）。
3. **6.2.1 间隔表**：`intervals_days` 默认 `[1,3,7,14,30,60]`（s=0…5）；`interval_scale` 初中 0.8 / 大学 1.0；`eff(s)=max(1, round(intervals_days[s] × interval_scale))`（967–972）。
4. **6.2.1 更新规则**（详见 CONTRACTS / 6.2.1 表）：首次或 E3 后 s=0、+1 天；通过 s←min(s+1,5)；耗时 > 2× 预计 s 不变；E5 通过 s←min(s+2,5)；E2 通过 s 不变；失败 s←max(s−2,0) 且同日不重复；逾期复习通过**不升级**。逾期本身不自动降级（974–986）。
5. **6.2.1 考试倒计时**：有 `exam_date` 时 `eff(s) ← min(eff(s), max(1, floor(days_to_exam/2)))`（984）。
6. **6.2.2 `prereq_gap(p)`**：`n_ind(p) ≥ 2 AND mastery_estimate(p) < prereq_floor`（默认 0.35）；`n_ind < 2` 一律不判塌（991–996）。
7. **6.2.2 抑制动作**：`priority_boost` 置负、改推先修任务入队、`reason='prerequisite_gap'`、记 `structural_log`（998–1004）。
8. **6.2.2 反向约束**：基础节点判「遗忘」时**禁止**自动推断全部下游遗忘，必须逐个抽样验证；单测必须覆盖（1008–1013）。
9. **6.2.3 容量公式**：`available_minutes` → `avg_sec[c]`（近 30 条 EMA，默认 180s）→ `weighted_avg_sec`（近 7 日占比）→ `completion_factor=clamp(近7日完成率,0.5,1.0)`（无历史 0.8）→ `raw_capacity=floor(available_minutes×60/weighted_avg_sec×completion_factor)` → `daily_quota=min(raw_capacity, daily_new_max+daily_review_max+daily_other_max)`（1017–1029）。
10. **6.2.3 六类软上限**：overdue 50%×quota、due_recent 40%、e3_retest 15%、exam_prep `exam_prep_max_ratio`（默认 0.4，仅 `exam_date` 且 ≤30 天）、new `daily_new_max`、ability 填充 + 保底（1031–1046）；`assert sum(alloc) ≤ daily_quota`。
11. **6.2.3 能力保底**：本周 ability 任务 < `ability_min_per_week`（默认 2）→ 预留 `max(1, 10%×quota)`（1048–1050）。
12. **6.2.3 顺延**：`defer_reason='capacity'`，次日**优先级 +1 档**（不是堆队尾）；连续被动顺延 ≥3 天 → 触发负荷再协商，用户选择写入待确认队列；**严禁默默删除任务**、**严禁全部欠账塞进第二天**（1059–1066）。
13. **6.2.3 统一排序**：`next_batch = ⋃_cat sort_by(due_at − priority_boost)[:alloc[cat]]`（1068–1076）。
14. **5.1 硬约束（LLM 不可绕过）**：学段/学科/范围 + space 隔离、必要先修（复用 `prereq_gap()`）、质量（正式测评仅 A/B）、`difficulty_range`、时间范围、避免短时重复、冷却 `c_r` 轮（857–867）。
15. **5.2 任务类型策略各自一套**：知识学习/能力训练/综合应用/测评/复习/考试准备不得用同一固定加权公式（881–891）。
16. **5.3 能力训练暴露知识漏洞**：暂停 → 历史证据判断（一次偶发不算）→ 提示 → 建议切换 → 保留进度 → 补齐后返回（892–900）。
17. **6.1 销号硬规则**：看过解析重做对只推进到「初步理解」；**必须经至少一次无提示延迟复测或同考点变式独立通过**才移出高频错题列表（928–945）。
18. **6.4 权责分离**：用户决定优先级；重要目标/计划/优先级/资源变更进待确认队列（1087–1103）。
19. **6.6 负荷保护**：连续答错/耗时异常/主动反馈状态差 → 优先降难度、拆任务、建议休息，而非加量（1123–1127）。

### 5.5 V1 深度 vs V2 预留

| 项 | V1 必须 | V2 |
|---|---|---|
| 固定间隔 + `prereq_gap()` + 容量账本 | 生产级（MVP 阻塞项） | — |
| `capacity_ledger` 账号日账本 | 建表 + 事务化幂等分配 | — |
| AQSE | 硬约束 + 规则排序（V1 增强项） | 学习收益预测 + 影子模式；V3 Bandit 四约束（909–923） |
| FSRS | 仅离线 PoC，不写 `due_at`；`fsrs_params` 落表 | 通过 13.3 门槛后另发版本 |
| `goals`/`plans`/`tasks` | 建表 + 基础闭环（阶段 3 完善） | 多目标资源协调深化 |

---

## 6. `tutor` — AI 导师与 LLM 客户端

**项目书行号**：229–325（2.1-B）、1160–1388（7.1）、3104–3121（14.1–14.2）、3175–3189（14.5）

### 6.1 职责与边界

- 一句话：`LLMClient` 是 AI 调用唯一出口（薄客户端 → 自有网关），`TutorAgent` 是唯一有 LLM 对话能力的模块，负责 L0–L4 确定性升降级。
- **不做**：不自研网关、不做 Key 管理、不做供应商路由（1170–1174）；不做检索（`RetrievalService`）、不做写库（`ToolExecutor`）、不本地部署任何模型。

### 6.2 对外契约（注册到 `ctx`）

```python
class LLMClient:                                   # 〔原文〕7.1 / 1189–1216
    def __init__(self, gateway_base_url: str, timeout: float = 60.0): ...
    async def chat(self, ctx: RequestContext, messages: list[Message], *,
                   task_type: TaskType, temperature: float | None = None,
                   max_tokens: int | None = None, json_schema: dict | None = None,
                   cache_policy: CachePolicy = CachePolicy.NONE,
                   cost_class: CostClass = CostClass.TEXT) -> LLMResponse: ...
    async def embed(self, ctx: RequestContext, texts: list[str], *,
                    purpose: EmbedPurpose) -> list[list[float]]: ...

class TutorAgent:                                  # 〔推导〕2.1-B
    async def respond(self, ctx, question_id: str, *, attempt_id: str | None) -> TutorTurn: ...
    async def propose_escalation(self, ctx, attempt_id: str) -> EscalationDecision: ...

class ProgressDetector:                            # 〔推导〕2.1-B；判定不调用 LLM
    def detect(self, *, step_records: list[Step], error_type: str | None,
               duration_ms: int, expected_ms: int, cfg: dict) -> bool: ...
```

### 6.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `space_llm_config` | `(space_id, task_type)` PK、`model_alias`、`fallback_alias`、`max_tokens`、`temperature`、`prompt_profile`、`updated_by`、`updated_at` | space | DDL 见 1259–1275 |
| `llm_call_logs` | `call_id`、`space_id`、`user_id`、`agent_task_id`、`task_type`、`cost_class ∈ {text,vision,embedding}`、`model_alias`、`model_actual`、`provider`、`prompt_version`、`input_tokens`、`output_tokens`、`cost_credits`、`circuit_state`、`fallback_from`、`latency_ms`、`status`、`error_code`、`retry_count`、`cached`、`pii_scrubbed`、`created_at` | space | `PRIMARY KEY (call_id, created_at)`（分区表必须含分区键）；`PARTITION BY RANGE (created_at)` 按月、保留 6 个月（1278–1311） |
| `space_cost_monthly` | `space_id`、`month`、`text_cost`、`vision_cost`、`embed_cost`、`parse_cost`、`unpriced_calls` | space | 每月 1 日聚合写入（1315–1317） |
| `tutor.experiment.assignment` | 块 → 臂映射，写入后不可改（2.1-B / 300–302）。**待定：项目书未给独立表**，按 8.5 应落 `spaces.settings.tutor` | space | — |

### 6.4 业务规则与不变量

1. **7.1 唯一出口**：业务模块出现 `openai.` / `anthropic.` / 厂商 SDK / `requests.post(llm_endpoint)` 即架构违规（1145–1158）。
2. **7.1 三条网关假设**（写进启动校验）：① 标准 OpenAI 兼容协议、`model` 填别名；② 响应回传 `model` 与 `provider`（至少其一）；③ 提供 `/v1/models` 探活（1176–1184、1372–1377）。
3. **7.1 供应商级熔断**：Closed / Open / HalfOpen 三态；连续 3 次 5xx 或 5 分钟滑窗（样本 ≥20，按 task_type 分别统计）失败率 ≥50% → Open 30 分钟；恢复探测失败再冷却 60 分钟、指数退避上限 4 小时；状态进程内 + Redis 双写，重启不清零（1231–1258，表见 CONTRACTS §1.3）。
4. **7.1 延迟不触发熔断**：只记 `slow_call` 并告警（1245–1247）。
5. **7.1 不许静默换弱模型**：`tutor_main` 熔断走 `tutor_main_alt`；必须换弱档时 `fallback_from` 必填、前端详细模式提示（1255–1258）。
6. **7.1 缓存边界**：确定性任务精确哈希缓存（temperature=0）；导师对话/答题解析/诊断报告/成长总结**一律禁用**；任何缓存 key 必须含 `space_id`，精确键三元组 `(space_id, prompt_hash, prompt_version)`（1322–1337）。
7. **7.1 失败处理 0–6 级**：见 CONTRACTS §1.6；核心是「执行前门禁 → 同请求幂等重试一次 → 跨供应商 → 能力降档 → 非实时入队 → 精确缓存（仅确定性任务）→ 友好失败」（1338–1357）；**禁止**任何离线生成/本地模型兜底（1355–1357）。
8. **7.1 成本**：`cost_credits` 查不到单价时 **NULL，不许记 0**；价格表 `config_registry.pricing` 可热更、按版本快照，调价不回写历史（1313–1319）。
9. **7.1 embedding 走云端**：批量 ≤100 条/次、异步、`document`/`query` 分开计费；`embedding_dim` 建表即锁死（1358–1371）。
10. **7.1 管理后台**：前端选模型只给 3 档预设（经济/均衡/高质量）；不暴露网关 Key 与 base_url 明文、不暴露其他 space 配置（1378–1388）。
11. **2.1-B L0 默认起点**；升级需触发「无进展」且（用户同意或已开自动提示）；连续 2 次无进展触发一次升级（233–262）。
12. **2.1-B「无进展」三条确定性判据**：① 连续两次错误且 `error_type` 相同；② 相邻两轮 `step_records` 无新增有效步骤；③ 单题耗时 > 2× 预计耗时且无提交；阈值在 `tutor.progress` 配置（256–262）。
13. **2.1-B `solution_view` 与 `max_hint_level` 分离**：`on_request` / `after_attempt` / `after_hint_ladder`；初中默认 `after_attempt`、大学默认 `on_request`；查看解析即 `viewed_solution_before_answer=true`，该次作答为 E3 并触发变式/延迟复测（264–282）。
14. **2.1-B 清晰理解双条件**：能准确识别问题根源 + 能连贯说明解决路径；由 LLM 输出 `{root_cause_match, path_coherent, confidence}`，低于阈值视为未满足；作用域仅是「升 L3 后先追问还是直接讲解」，不是禁止用户看解析的锁（283–300）。
15. **2.1-B L3 完成后强制标 E3**；**L4 仅大学/职业 space 开放**、用户主动申请、单次生效、该次强制 E3（233–252）。
16. **14.2 V1 不设命题 Agent**，AI 生成题默认 C 级草稿进待确认队列（3117）。
17. **14.5 调用分层**：简单查询与常规排期优先走数据库与确定性规则，不调 LLM；记忆抽取走异步批处理（3181–3189）。

### 6.5 V1 深度 vs V2 预留

| 项 | V1 必须 | V2 |
|---|---|---|
| `LLMClient` + `space_llm_config` + `fallback_alias` + 熔断 + 启动校验 + `llm_call_logs` + `space_cost_monthly` | 阶段 0 建齐，成本字段第一版就埋（3206–3208） | — |
| 导师能力 | L0–L2 + `ProgressDetector` + `solution_view`（MVP）；L3 + 对照实验块分配（阶段 2） | L4 全面开放、多 Agent |
| `tutor.experiment.assignment` | 阶段 2 写入、不可改；预注册文档入库 | 可行性试验 → 扩大验证 |
| 语义缓存 | **不开**（仅公开无个人信息问答可开） | 视隐私结论 |

---

## 7. `ingestion` — 文档解析与检索

**项目书行号**：1389–1637（7.2–7.3）、2365–2395（8.3 检索规则）、2455–2527（8.5 解析路由）、2825–2858（12.4）

### 7.1 职责与边界

- 一句话：`DocumentPipeline` 是「原始资料层 → 结构化知识层」唯一映射器（云 API 三层路由 + 异步轮询状态机），`RetrievalService` 是带 space 过滤的混合检索唯一入口。
- **不做**：不本地解析（无 pdfplumber/fitz/本地 OCR/本地 embedding）；不在 Web 请求线程内轮询外部 API；不直接把提取物写成 public 题；不自行扩大检索候选范围。

### 7.2 对外契约（注册到 `ctx`）

```python
class DocumentParser(ABC):                          # 〔名〕12.2 / 2739；7.2 未给方法签名
    async def submit(self, ctx, doc_id: str, *, parse_generation: int) -> str: ...     # 返回 task_id
    async def poll(self, task_id: str) -> ParseStatus: ...
    async def normalize(self, raw: dict) -> ParsedDocument: ...

class RetrievalService:                             # 〔原文〕7.3 / 1585–1606
    async def search(self, ctx, query: str, *, scopes: list[RetrievalScope],
                     top_k: int = 20, filters: RetrievalFilters | None = None,
                     rerank: bool = True) -> list[RetrievedItem]: ...
    async def find_similar_questions(self, ctx, question_id: str, *,
                                     same_knowledge: bool,
                                     exclude_recent_days: int = 7) -> list[Question]: ...
    async def find_variant_questions(self, ctx, question_id: str, *,
                                     difficulty_delta: float = 0.0) -> list[Question]: ...
```

### 7.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `parse_tasks` | `task_id`、`doc_id`、`parse_generation`、`channel`、`status`、`attempt_no`、`cost_credits`、`idempotency_key` | space | **唯一部分索引** `WHERE status NOT IN ('DONE','FAILED_FINAL')` on `(doc_id, parse_generation)`；`idempotency_key = sha256(doc_id+parse_generation+channel_name)`（1478–1495、附录 C / 3634） |
| `source_documents` | **待定：项目书未定义列**；语义为原始资料 + `root_sha256` + `parse_generation` | space | 重入文档用 `source` 唯一键 + 事务替换 chunks（1632–1633） |
| `knowledge_chunks` | `space_id`、`parse_generation`、`index_version`、`chunk_type`（含 `latex_heavy`）、`source_page`、`source_bbox`、`owner_acl`、`embedding_dim`、`embedding_model` | space | 12.3 / 2812–2815、附录 C / 3631 |
| `pii_mapping` | `doc_id`、`token`、`plaintext_enc` | space | 明文用服务端密钥加密，不进备份明文、不进日志（1531–1536、2868） |
| `embedding_cache` | `content_hash`、`model`、`dim`、`vector` | 全局 | 同一教材多 space 只付一次（1368–1371） |
| `retrieval_metrics` | `space_id`、`route`、`candidate_count`、`rerank_calls`、`llm_rerank_cost` | space | 7.3 / 1634–1637 |

### 7.4 业务规则与不变量

1. **7.2 路由在配置不在代码**：`parse_routing` 只出现逻辑通道名（`edu_mark_agent`/`cn_doc_parse`/`general_vl`/`academic_latex`），供应商映射在 `config_registry.parse_providers`（1413–1469）。
2. **7.2 三段式异步**：API 只校验 + 建记录 + 返回 `task_id`；`ParseWorker` 提交/轮询/规范化；`PollWorker` 扫到期任务；`ReconcileWorker` 处理超 SLA 与丢消息（1483–1491）。
3. **7.2 同一 `doc_id + parse_generation` 只允许一个活跃 `task_id`**（部分唯一索引兜底）（1478–1482）。
4. **7.2 幂等键不含任何 LLM 输出**（1486–1487）。
5. **7.2 重试前先查是否已计费**；轮询与重提都记 `attempt_no` 与 `cost_credits`（1494–1495）。
6. **7.2 终态收敛**：任意态 24h 未完成 → `FAILED_FINAL` → 进待确认队列 + 通知用户；`CONFIDENCE_RETRY` 最多 1 次；`FAILED_RETRYABLE` 重提最多 2 次且同一 `idempotency_key`（1470–1502）。
7. **7.2 PII 硬前置**：外发前本地正则 + NER 脱敏（姓名/学号/学校/手机号 → `[PII_n]`）；`pii_scrubbed=False` **代码断言拒绝**；脱敏版只用于调外部 API，入库用还原版（1526–1540）。
8. **7.2 例外开关** `spaces.settings.pii_policy.allow_external_raw` 默认 `false`，内部自用也默认关（1538–1540）。
9. **7.2 预算门禁**：提交前查 `space_cost_monthly` 预估余额；超 `per_doc_max_credits` 直接拒；`warn_at` 提醒一次；`on_exceed` 执行；月度对账偏差 >10% 告警（1541–1559）。
10. **7.3 三路召回 + RRF**；HNSW `m=16, ef_construction=128`、查询 `hnsw.ef_search=100`；`halfvec` 存向量；pgvector ≥0.8 用 iterative scan（1608–1637）。
11. **7.3 空间过滤在 SQL 层**，不在应用层；权限真源在 Repository（1626–1630）。
12. **7.3 候选不足不许放宽过滤**：只能减少召回路数，**绝不允许**去掉 `space_id` 或质量等级（1624–1628）。
13. **7.3 缓存 key 必带 `space_id`**；向量检索在同 space 分片内；单测覆盖「两 space 语义 ≥0.95 的不同 prompt 不互相命中」（1619–1623）。
14. **8.5 学段适配**：初中/高中用 `parse_routing.k12` 开手写通道关论文模式；大学用 `parse_routing.college` 启 `latex_heavy`（1568–1576）。
15. **12.4 外发白名单 `deny_by_default=true`**：新增通道必须改配置，不允许代码里偷偷 `requests.post`（2836–2858）。

### 7.5 V1 深度 vs V2 预留

| 项 | V1 必须 | V2 |
|---|---|---|
| 云解析三层路由 + 状态机 + `parse_tasks` + 幂等索引 + 预算门禁 | 阶段 2（V1 增强项，**不阻塞 MVP**） | 加通道改配置 |
| `ParsedDocument` 新增 7 字段 | 建并写入（`router_decision` 是 16.1 溯源验收前提） | — |
| PII 脱敏 + `external_egress` | **第一次外部调用前必须就位**（阶段 0） | — |
| `RetrievalService` | 阶段 1 起可用；检索规则按 8.3 | 云端 rerank 扩展 |
| `knowledge_chunks.owner_acl` | 建字段但不用 | 细粒度 ACL |

---

## 8. `platform` — 平台治理

**项目书行号**：1847–2035（7.7–7.8）、2553–2586（8.7）、2747–2818（12.2–12.3）、3104–3189（14.x）、3616–3660（附录 C）

### 8.1 职责与边界

- 一句话：配置热更唯一入口（`ConfigRegistry`）、待确认队列、Agent 编排与写操作唯一闸门（`WorkflowRunner` + `ToolExecutor`）、审计与 kill switch、成长快照。
- **不做**：不实现业务规则（只做门禁与审计）；V1 不做多 Agent、不引入 LangGraph（1897–1912、13.5）。
- **进程边界铁律**：权限校验在**执行器侧**，不在 Agent 内部；Agent 只提交 `{tool_name, intent, args}`，永远拿不到写句柄（1919–1926、3122–3130）。

### 8.2 对外契约（注册到 `ctx`）

```python
class ConfigRegistry:                               # 〔原文〕7.7 / 1869–1887
    @lru_cache(maxsize=512)
    def get(self, space_id: str, section: str, version: int) -> ConfigTree: ...
    async def current_version(self, space_id: str, section: str) -> int: ...
    async def publish(self, space_id, section, patch: dict, *,
                      rollback_of: str | None = None) -> int: ...
    async def rollback(self, space_id, section, to_version: int) -> int: ...

class WorkflowRunner:                               # 〔原文〕7.8 / 1902–1910
    async def run(self, workflow: WorkflowDefinition, ctx: RequestContext) -> WorkflowResult: ...
    async def request_approval(self, ctx, action: PendingAction) -> ApprovalTicket: ...

class ToolExecutor:                                 # 〔名〕7.8 只给 invoke() 名字
    async def invoke(self, ctx: RequestContext, tool_name: str, args: dict, *,
                     intent: str | None = None) -> ToolResult: ...   # 〔推导〕签名

class PendingConfirmationService(ABC):              # 〔推导〕8.7 / 2553–2586
    async def enqueue(self, ctx, *, queue_type: str, payload: dict,
                      idempotency_key: str, impact_summary: dict | None = None) -> str: ...
    async def resolve(self, ctx, confirmation_id: str, resolution: dict) -> None: ...
```

### 8.3 数据表

| 表 | 关键列 | 归属 | 约束/索引 |
|---|---|---|---|
| `config_registry` | **待定：项目书未定义列**；语义为「space + section + version → 配置树」，含 `pricing` / `parse_providers` / `external_egress` 三段配置域（2499–2527） | space / global | 1 秒 TTL 版本检查（1885–1888） |
| `config_versions` | **待定：列未定义**；语义为版本快照与回滚记录（含 `rollback_of`、prompt 文件 SHA-256） | space / global | — |
| `pending_confirmations` | `confirmation_id` PK、`space_id`、`user_id`、`queue_type ∈ {import_fix,content_review,knowledge_conflict,plan_change}`、`payload JSONB`、`reason`、`impact_summary JSONB`、`auto_expire_at`、`idempotency_key`、`status`、`resolved_by`、`resolved_at`、`resolution JSONB`、`created_at` | space | `INDEX(space_id, user_id, status, auto_expire_at)`；`UNIQUE(space_id, idempotency_key) WHERE status='pending'`（2564–2586） |
| `agent_tasks` | `task_id` PK、`space_id`、`user_id`、`parent_task_id`、`requester`、`target`、`action`、`input_refs`、`context_refs`、`permissions`、`budget`、`status`、`state_snapshot_before/after`、`approval_user_id`、`approval_ticket_id`、`rollback_reason`、`output_ref`、`result`、`evidence`、`confidence`、`next_actions`、`idempotency_key`、`config_version_snapshot`、`created_at`、`completed_at` | space | `UNIQUE(idempotency_key) WHERE status='completed'`（1995–2029） |
| `tool_policy` | `id` PK、`tool_name`、`space_id`（NULL=全局默认）、`allowed_roles TEXT[]`、`requires_approval` DEFAULT TRUE、`budget_max_calls`、`budget_max_tokens`、`idempotency_key_template`、`sandbox_required`、`external_api`、`max_cost_per_call`、`enabled` | space/global | 两个部分唯一索引：`uq_tool_policy_global(tool_name) WHERE space_id IS NULL`、`uq_tool_policy_space(tool_name, space_id) WHERE space_id IS NOT NULL`（1933–1958） |
| `growth_snapshots` | **待定：项目书未定义列**（12.3 / 2786 仅表名） | space? account? 待定 | — |
| `user_memory_facts` | **待定：列未定义**；必须 `source_event_ids UUID[] NOT NULL`（3297、3638） | account | 无证据不许写入（16.3 验收 100%） |
| `strategy_experiments` | **待定：列未定义**（V3，12.3 / 2787） | — | V3 |

### 8.4 业务规则与不变量

1. **7.7 三层机制**：① 配置与策略软热更（V1 实现）；② 核心算法插件化（V1 只定义接口）；③ 数据结构演进（Alembic + JSONB 扩展槽 + `schema_version`，V1 实现）（1849–1856）。
2. **7.7 V1 热更项**：导师 System Prompt 与 L0–L4 阈值、AQSE 排序权重、每日负荷上限规则、模型路由与 `space_llm_config`、固定间隔序列 / `interval_scale` / `mastery_mapping` 阈值 / 结构性 boost 权重、停诊阈值与成熟期切换阈值（按学科）（1857–1866）。
3. **7.7 生效机制**：`publish` → `version += 1` → 旧 LRU 失效 → 下个请求用新配置；`current_version()` 带 **1 秒 TTL**，不需要 pub/sub（1885–1888）。
4. **7.7 Schema**：`spaces.settings` JSON Schema 强校验，只允许预定义字段；新增配置项必须改 Schema + 迁移，**禁止前端随意 `UPDATE settings`**（1889–1894）。
5. **7.8 审批与幂等**：interrupt 之前不做任何写操作，恢复后节点从头跑；所有题库入库/认知状态/目标计划的写必须经确定性校验器或待确认队列（1913–1918）。
6. **7.8 幂等键**：`hash(workflow_id + node_id + tool_name + deterministic_target_id)`；`deterministic_target_id` 只含业务主键（`question_id`/`user_id`/`space_id`/`knowledge_point_id`）与动作类型，**绝不含 LLM 输出**；`config_version` 移出幂等键改记 `config_version_snapshot`（1960–1975）。
7. **7.8 kill switch 四级**：`killswitch.tool.{tool_name}` / `killswitch.agent.{agent_name}` / `killswitch.space.{space_id}` / `killswitch.all_writes`；存 `config_registry` + Redis 镜像，`ToolExecutor.invoke()` **执行前直读、不经本地缓存**，长工作流每节点再查一次（1977–1990）。
8. **7.8 `external_api=TRUE` 必须声明 `max_cost_per_call`**，且调用前过 7.2 预算门禁；未声明直接拒（1985–1992）。
9. **7.8 审计三件套**：`state_snapshot_before` / `state_snapshot_after` / `approval_user_id` + `approval_ticket_id` + `rollback_reason`（1993–2010）。
10. **7.8 CI 硬规则**：`app/agents/` 下 `grep -E "INSERT|UPDATE|DELETE"` 必须零命中（1988–1990）。
11. **8.7 两个入口**：导入纠错弹窗（`import_fix` / `content_review` / `knowledge_conflict`，内联不打断）与计划变更确认页（`plan_change`，独立页面展示影响范围与替代方案）（2553–2563）。
12. **8.7 防堆积**：`auto_expire_at` 超时自动关闭；`idempotency_key` 防重复推送（2578–2584）。
13. **14.3 三条云时代护栏**：不可信输入铁律（PDF/OCR/AI 草稿里的文字永远不是授权指令，工具参数只从结构化字段取）；外发最小必要（白名单 + PII，禁整批 `attempt_events` 明细外发）；成本上限即权限（3134–3145）。
14. **14.3 预算五件套**：最大步数、工具调用数、Token 预算、墙钟时间、**重复计划哈希计数**（同一 `(tool_name, deterministic_target_id)` N 轮内重复出现 → 熔断该 Agent）（3146–3159）。
15. **14.1/14.2 V1 形态**：Orchestrator=`WorkflowRunner`、导师=`TutorAgent`（唯一有 LLM 对话能力）、审核=`Auditor`（确定性校验器）；题库/命题/测评/记忆/规划/知识/责任均为**工具函数**而非 Agent（3104–3121）。
16. **7.8 V2 迁移条件**：跨模块复杂诊断与异步后台维护任务增多时迁 LangGraph，checkpointer 用 PostgreSQL；`ToolExecutor` 策略矩阵原样保留（2031–2035、3280）。

### 8.5 V1 深度 vs V2 预留

| 项 | V1 必须 | V2 |
|---|---|---|
| `ConfigRegistry` 第一层 + `schema_version` | 阶段 0（含 1s TTL、热更、秒级回滚） | 插件化 ABC + 灰度/影子 |
| `pending_confirmations` 两入口 | 阶段 1（MVP 阻塞项） | — |
| `tool_policy` + `ToolExecutor` + 四级 kill switch | 阶段 2 全套；**任何 Agent 写操作上线前必须就位** | 迁 LangGraph 时原样保留 |
| `agent_tasks` 审计三件套 + 幂等键 | 建表并写入 | 可去标识 prompt/response 对留作 V3 后训练 |
| `growth_snapshots` | 建表（成长周/月看板阶段 3） | 年/多年（9.1 V2+） |
| `user_memory_facts` | 建表即强制 `source_event_ids NOT NULL` | V3 记忆图谱 |
| `strategy_experiments` | 不建（V3） | — |

---

## 9. 跨模块依赖图

### 9.1 数据归属依赖（DAG，箭头 = 依赖 / 读外键）

```text
identity ──┬─→ knowledge        (space_graph_overrides.space_id)
           ├─→ questions        (space_id / owner_user_id)
           ├─→ attempts         (space_memberships 复合外键 + 触发器)
           ├─→ planning         (goals.owner_user_id 复合外键)
           ├─→ tutor            (space_llm_config.space_id)
           ├─→ ingestion        (knowledge_chunks.space_id)
           └─→ platform         (agent_tasks.space_id / user_id)

knowledge ──→ questions        (knowledge_point 关联、question_capability_links)
questions ──→ attempts         (question_id + question_version + stage_tag)
attempts  ──→ planning         (user_knowledge_states 只读)
planning  ──→ （无出边）
```

无环校验：拓扑序 `identity → knowledge → questions → attempts → planning`；`tutor` 与 `ingestion` 只消费上述结果并调内核；`platform` 只消费标识与写审计，不被任何模块反向依赖。

### 9.2 内核调用层（所有业务模块 → 内核，单向）

```text
identity/questions/knowledge/attempts/planning/tutor/ingestion/platform
        │  ctx.get(...)
        ▼
LLMClient · DocumentPipeline · RetrievalService · EvidenceEventStore
ReviewScheduler · ConfigRegistry · WorkflowRunner/ToolExecutor · (EvaluationRunner 仅离线)
        │
        ▼
adapters/（厂商 SDK 唯一允许出现处）· PostgreSQL / pgvector / Redis
```

**硬约束**（7.0 / 1139–1158）：内核不得调用业务模块；内核之间只允许 `→ ConfigRegistry` 与 `→ LLMClient.embed` 两条边，禁止其它互相调用。

### 9.3 只能走事件总线的交互

| 事件 | 产生方 | 消费方 | 项目书 |
|---|---|---|---|
| `AttemptRecorded` | `EvidenceEventStore` | `attempts`（状态增量更新） | 7.4 / 1675–1681 |
| `StateUpdated` | `attempts` | `planning`（重算 `next_review_at`、`sched_step`） | 6.2 / 946–957 |
| `E3Recorded` | `EvidenceEventStore` | `planning`（变式/延迟复测任务入队，24h 内） | 7.4 / 1665–1674、4.4 / 795 |
| `QuestionPublished` | `questions` | `ingestion`（索引/embedding 刷新）；**不触达个人题集** | 8.3 / 2334–2345 |
| `ParseTerminal`（DONE / FAILED_FINAL） | `ingestion` | `questions`（草稿）、`platform`（待确认队列） | 7.2 / 1470–1502 |
| `BudgetExceeded` / `CircuitOpened` | `tutor`、`ingestion` | `platform`（降级/告警/审计） | 7.1 / 1231–1258、7.2 / 1541–1559 |
| `MembershipLeft` | `identity` | 全部 space 数据消费方（缓存失效、访问撤销） | 8.2 / 2209–2218 |

**禁止**：`questions` 直写 `attempt_events`；`ingestion` 直写 public 题；任何模块直写 `user_knowledge_states`；Agent 绕过 `ToolExecutor` 写库（附录 D）。

---

*本文完 · 覆盖项目书 1.2、2.1-B/C/D/E/F、3.1–3.5、4.1–4.6、5.1–5.4、6.1–6.6、7.0–7.8、8.1–8.8、12.1–12.4、13.3、14.1–14.5、15、附录 C/D。*