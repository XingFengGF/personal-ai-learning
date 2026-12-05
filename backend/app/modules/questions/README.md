# `questions` — 题库 / 个人题集 / 贡献审核

对应项目书 3.1–3.3、8.3（2219–2395、379–421）与 `docs/DOMAIN_MAP.md` §2。
只维护题目内容与审核链路；**不做**检索（`RetrievalService`）、判分/作答
（`attempts`）、用户学习记录（错题/收藏/笔记归账号，按 `user_id` 存）。

## 表（`models.py`）

| 表 | 作用 | 关键约束 |
|---|---|---|
| `questions` | 唯一内容表：public / space / personal 三类 | `CHECK(scope=public ⇒ space_id NULL)`、`CHECK(scope=space ⇒ space_id NOT NULL)`、`CHECK(scope=personal ⇒ owner_user_id NOT NULL)`；`UNIQUE(id, stage_tag)` |
| `question_versions` | 每次内容变更的快照 | `UNIQUE(question_id, version)` |
| `question_profiles_uqfp` | 精简 UQFP（基础/知识/测量/质量四组） | `UNIQUE(question_id)` |
| `user_question_set_items` | 错题 / 收藏 / 笔记 | **无 `space_id`**；`UNIQUE(user_id, question_id, kind)` |
| `question_contributions` | 个人题 → 公共题的贡献单 | `UNIQUE(contributor_user_id, source_question_id)` |
| `question_review_events` | 审核审计（approve / reject / edit） | 管理员每次动作必写 |
| `question_variants` | 有向变式关系：source → variant（同概念/换数字/迁移） | `UNIQUE(source_question_id, variant_question_id)`；`variant_type ∈ (same_concept,new_numbers,transfer)` |

## 对外契约（`contracts.py`，签名固定）

```python
QuestionInfo(question_id, version, stage_tag, scope, space_id, owner_user_id,
             quality_grade, question_type, difficulty, knowledge_point_ids,
             stem, answer, solution_steps)

class QuestionBankService(ABC):
    async def get_question(ctx, question_id) -> QuestionInfo
    async def get_question_for_attempt(ctx, question_id) -> QuestionInfo
    async def list_candidates(ctx, *, stage_tag, knowledge_point_ids=(), limit=200)
```

- **可见性**：`public`（stage 匹配 + `status='published'`）/ `space`（本 space +
  stage 匹配）/ `personal`（仅 owner，同 space 他人也 404）。
- **跨 space**：`get_question` 与 `get_question_for_attempt` 都抛
  `Forbidden(code="question_out_of_scope")`；attempt 作用域最严，任何不可见
  都拒绝。
- 学段来自 `identity.get_space(...).stage_tag`，失败时回退
  `ConfigRegistry.get(space_id, "stage_tag")`（默认 `middle`）；**没有任何
  `if stage == "..."` 分支**。

## REST（挂载 `/api/v1/questions`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | `scope/stage_tag/subject/knowledge_point_id/quality_grade/status/q/limit/offset`；默认 public(当前 stage)+本 space+本人 personal |
| POST | `/` | 创建 personal / space；`public` 需 platform admin（直接置 published） |
| GET | `/{id}` | 按可见性读取 |
| PATCH | `/{id}` | 作者或 admin；`version+1` 并写 `question_versions` |
| DELETE | `/{id}` | 软删 `status='archived'`（题集条目不删） |
| POST | `/{id}/submit` | 本人 personal 题 → contribution(pending) + `ai_preprocess`（`source="rules"`，不调 LLM） |
| GET | `/contributions?status=` | admin 审核列表 |
| POST | `/contributions/{id}/review` | `{action: approve/reject/edit, edits, reason, independent_evidence, quality_evidence}`；approve=复制新 public 题（新 id，`parent_question_id` 指向来源） |
| POST | `/import` | 单题 / 数组 / `{items, idempotency_key}`；单条失败不中断整批；每条自动跑题型验证器并把结论写进 `source_ref.quality_evidence` |
| GET/POST | `/my/set` | 个人题集（账号级，忽略 space） |
| DELETE | `/my/set/{item_id}` | 仅本人条目 |
| GET | `/admin/review-queue` | 等价 `contributions?status=pending` |
| POST | `/{id}/validate` | admin / space owner·teacher：按题型跑验证器，返回 `{passed, validator, details, evidence_grade_cap}`（只读，不写库） |
| GET | `/{id}/profile` | UQFP 档案（结构化字段 + 六组 JSON），与题目可见性一致 |
| PATCH | `/{id}/profile` | 作者或 admin：更新 `knowledge_links / prereq_codes / difficulty_source / validated_by`（不产生内容版本） |
| POST | `/{id}/variants` | admin / 本 space owner·teacher：关联一道可见题作为变式（重复 409） |
| GET | `/{id}/variants` | 只返回调用者可见的变式（跨 space 关系不泄漏） |
| GET | `/{id}/similar` | 同知识点 + 同题型 + `|Δdifficulty| ≤ tolerance`；确定性排序；`cooldown_hours` 内已作答题剔除 |
| POST | `/{id}/variant-for-retest` | E3 复测：返回可用变式；无变式时 `variant_question=null, degraded=true` |

## 相似题 / 变式题（`variants.py`）

- **变式**是有向关系（`source → variant`），`variant_type` 见上表；两侧都必须对
  调用者可见，绝不把跨 space 的题「关联」进来。
- **相似题**排序键固定为 `(-共享知识点数, |难度差|, 质量等级 A<B<C, question_id)`，
  与扫描顺序无关；`difficulty` 为空的原题不做难度过滤。
- **冷却**只读镜像 `attempt_events`（`space_id + user_id + created_at`，SELECT only），
  默认 24h；`questions` 仍然不是 `attempt_events` 的写入口。
- 无变式/变式都在冷却期 → `degraded=true` + `null`，不造假题。

## 题型验证器（`validators.py`，P1-10 / 3.2「按题型证据审核」）

注册式验证器：`Validator` 协议 + `register_validator()`，`resolve_validator()` 按
`question_type` 与答案形状选择实现；`POST /{id}/validate` 可显式指定验证器。

| 验证器 | 适用 | 判定 |
|---|---|---|
| `math_expression` | `simple_calc` / `complex_calc` / 数字型 `fill` | 纯 Python `ast` 安全求值（`+ - * / **`、括号、一元符号），`Fraction` 精确比较；`1/2 ≡ 0.5`、`2*(3+4) ≡ 14`；`**` 指数 ≤ 64 |
| `choice_single` | `choice`（单答案） | 选项标签/文本唯一、选项数值不等价（歧义）、答案在选项内、**多解即失败** |
| `choice_multiple` | `choice`（多答案） | 同上，允许 1..n 个答案；重复答案失败 |
| `text_exact` | 文本填空 | 仅去首尾空白后完全一致 |
| `text_normalized` | 文本填空 | NFKC（全/半角）+ casefold + 空白折叠后比较 |
| `rubric_manual` | `essay` / `proof` | **不可自动通过**：`passed=false, details.requires_human=true`，交人工 |

- 答案取值：`answer.value / expression / expr / answer / text`；参照值：
  `answer.expected / reference / target / solution / correct`，回退到最后一个
  `solution_steps[*].result / value / expression / answer`。缺参照 → 不能自动通过。
- 证据：通过 = 独立证据（`rule_validated=true`，支撑 **B**）；未通过 =
  `quality_evidence.grade_cap="C"`，调用方自报的 `rule_validated/authority_ref`
  不能把它抬回 B/A。导入时结论落 `source_ref.quality_evidence` 与 UQFP
  `quality.validation`。

## 质量等级（`quality.py::derive_quality_grade` 纯函数）

- 只有用户/贡献者确认 → **C**（用户确认不得单独构成 B）；
- `rule_validated` / `solver_verified` / 非空 `authority_ref` → 最高 **B**；
- 再叠加管理员显式 `independent_evidence` / `admin_verified` → **A**；
- `unreviewed_ai` / `low_confidence_ocr` / `disputed` 一律 **C**；
- `grade_cap`（如数据源批次封顶 B）最后封顶。
- 创建时非管理员提交的 A 级标记会被剥离（`_creation_evidence`）；PATCH 的
  `quality_evidence` 与 review 的等级同样受此约束。
- 发布硬门槛：`ai_preprocess.pii_scrubbed=True`，否则 422 `pii_not_scrubbed`。

## 扩展点 / 已知限制（V1）

- 列表的 `knowledge_point_id` 过滤与导入幂等键匹配在应用层完成（JSONB 列表
  跨 SQLite/PostgreSQL 无统一操作符）；数据量大时改 GIN 索引 + 关联表。
- `list_questions` 扫描上限 `_SCAN_CAP=1000`（过滤后分页）。
- 并发重复提交/审核依赖唯一约束与"重复审批幂等返回"，未做 advisory lock；
  V1 单管理员场景可接受。
- UQFP `question_profiles_uqfp` 除六组 `profile` JSON 外，另有结构化列
  `knowledge_links`（关联知识点 id）、`prereq_codes`（先修 code）、
  `difficulty_source`、`validated_by`，经 `PATCH /{id}/profile` 维护；
  本次新增列/表**未生成 Alembic revision**（部署前需补迁移）。