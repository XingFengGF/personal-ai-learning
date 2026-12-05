# `attempts` — 作答证据与认知状态

全系统唯一证据源 `attempt_events` 的**唯一写入口**，以及账号级 Beta 后验状态
`user_knowledge_states` / `user_capability_states` 的唯一维护方。

## 边界

- **做**：证据事件写入（校验 + 六档权重 + 幂等 + 更正）、Beta 后验增量与懒衰减、
  五级 `mastery_mapping`、账号级状态读接口。
- **不做**：时间安排（`planning`）、题目内容（`questions`）、展示措辞（前端）；
  不直接实现复习调度（`next_review_at` 只建列不写值）。
- 任何模块**禁止**直接 `INSERT attempt_events`；必须经 kernel
  `EvidenceEventStore`（边界门禁 `attempt-events-direct-sql` 会拦）。
- 状态表**没有** `space_id`：切换 space 不复制、不重置（账号级画像）。

## 对外服务（`startup` 注册）

| 契约 | 实现 | 用途 |
|---|---|---|
| `app.kernel.contracts.evidence.EvidenceEventStore` | `service.SqlEvidenceEventStore` | `record` / `correct` / 列表 / 单条读取 |
| `app.kernel.contracts.estimator.CognitiveStateEstimator` | `estimator.BetaCognitiveStateEstimator` | 状态增量 + 五级映射 |
| `app.modules.attempts.contracts.KnowledgeStateService` | `service.SqlKnowledgeStateService` | `get_state` / `list_states`（planning/tutor 共用） |

## 算法口径

- 先验 `Beta(m·n0, (1−m)·n0)`，`n0` 封顶 10；无先验 `Beta(1,1)`；先验不衰减。
- 只有 **E1/E4/E5** 进后验；E2 只进 `soft_evidence_weight`；E3 不进；E6 单独保留。
- 增量 `A ← A·λ + w·y`、`B ← B·λ + w·(1−y)`；读时 `λ(Δ)=2^(−Δ/H)`，`H` 取
  `scheduler.half_life_days`（默认 45）；状态只存 `A,B,as_of`。
- 区间：`Beta(α, β)` 的 `[5%,95%]` 分位（正则化不完全 Beta + 二分），
  `uncertainty = 半宽`。
- 五级映射：CONTRACTS §11 自上而下取首个命中 + 失败缓冲；阈值读
  `mastery_mapping` 配置段。`mastery_level` **只由** `map_mastery_level` 产出。

## REST（挂载于 `/api/v1/attempts`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/` | 记录作答（`client_attempt_id` 幂等） |
| POST | `/{attempt_id}/correct` | 反向更正（写 `corrects_attempt_id`，重算状态） |
| GET | `/` | 本人事件列表（admin 可看本 space） |
| GET | `/states/knowledge` | 知识点状态列表（`?knowledge_point_ids=a,b`） |
| GET | `/states/knowledge/{kp_id}` | 单点状态；无证据返回 `provisional=true` 空态 |
| GET | `/states/capability` | 能力状态（V1 空表占位） |
| POST | `/states/knowledge/{kp_id}/recompute` | admin：从事件历史重算 |
| GET | `/weights` | 六档权重 + `weight_source` 说明 |

## 扩展点

- **pyBKT / EduCDM / IRT**：实现 `CognitiveStateEstimator` 并替换 startup 注册；
  证据写入与 `attempt_events` 保持不变，`estimator_version` 记录算法版本。
- **冷启动先验**（项目书 4.4）：`StateRepository(prior_provider=...)`，回调返回
  `Prior`；返回 `None` 即回落 `Beta(1,1)`。
- **软证据（V2）**：`soft_evidence_weight` 已落库，V1 不消费。
- **E3 联动**：`attempt.recorded` 事件带 `requires_variant_retest=true`，
  由 `planning` 订阅入队。