# `experiments` 模块（2.1-B 干预对照实验）

块分配 + 确定性分臂 + 实验生命周期。**space 级**资源：实验属于某个 space，
跨 space 一律 404（不泄露存在性）。

## 表

| 表 | 说明 |
|---|---|
| `strategy_experiments` | 实验定义与生命周期：`name`、`space_id`、`status`、`config`(JSONB)、`started_at`、`stopped_at`、`created_at/updated_at`、`schema_version` |
| `experiment_assignments` | 一次性分臂凭证：`experiment_id`、`user_id`、`block_key`、`arm`、`assigned_at`；唯一 `(experiment_id, user_id, block_key)` |

`strategy_experiments` 是 `platform` V3 占位表的扩展（原占位只有 6 列）。扩展
方式见 `models.py` 顶部说明：迁移落地时应删除 `platform` 的占位模型与
`_declare_placeholder_first()`。

## 状态机

```
draft --start--> running --stop--> stopped   （stopped 是终态，不能重启）
```

只有 `running` 接受**新**分配；已发出的凭证在实验停止后仍可读、可幂等重放。

## 分臂公式（预注册口径，必须可复现）

```
arm = ("capped_L1", "adaptive_L0L3")[sha256(f"{experiment_id}:{user_id}:{block_key}") % 2]
```

* 纯函数在 `service.deterministic_arm()`，测试独立复算同一公式；
* 写入后不可改：同一三元组重复请求返回原行（HTTP 201 → 200），无任何改写入口；
* 并发同三元组由唯一键兜底，失败方回读赢家（同一臂）。

## 路由

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/experiments` | space 内列表（`status` 可选） |
| POST | `/experiments` | 新建（`draft`；仅平台管理员 / space owner·admin） |
| GET | `/experiments/{id}` | 详情 |
| POST | `/experiments/{id}/start` | `draft → running` |
| POST | `/experiments/{id}/stop` | `running → stopped` |
| POST | `/experiments/{id}/assignments` | 申请分臂（确定性 + 一次性） |
| GET | `/experiments/{id}/assignments/me?block_key=` | 查自己的分臂 |

身份只取 `RequestContext`（Bearer 或 dev 头）；请求体不接受 `space_id` /
`user_id` / `arm`。模块自注册只读契约 `contracts.ExperimentService`，其他模块
不得绕过 HTTP 写入口。

## E6 证据限制（重要）

实验模块**不产生任何 `attempt_events`**，也不为 E6 背书：

1. 分臂记录不是学习证据事件；`attempt_events` 只允许 `attempts` 模块经
   `EvidenceEventStore` 写入（边界门禁 `attempt-events-direct-sql`），且内核
   `AttemptEventIn` 要求 `question_id`/`question_version`，实验分臂没有题目。
2. 因此 **A/B 的教学增益（E6）无法由本模块证明**：本模块只保证「同一用户在同一
   知识块上被稳定、不可改地分到同一臂」。增益结论必须来自预注册分析，需要
   ≥8 名活跃用户 × ≥4 周的**真实**数据；单测只能证明分流确定性/幂等/隔离。
3. V1 没有代码沙箱，E6 客观判分（0.85）不可得；项目成果只能走 0.60 主观自评
   （见 `projects` 模块的 `evidence.kernel_evidence_store = not_supported:no_question`）。
   在 V2 接入沙箱之前，任何跨臂对比都只能是主观口径，不能当作客观 E6 证据。
4. 本轮**没有新增 Alembic 迁移**：`strategy_experiments` 的 4 个新列与
   `experiment_assignments` 目前只在测试/开发环境的 `create_all()` 中存在。
   生产上线前必须 `alembic revision --autogenerate`（`Base.metadata` 已含权威
   定义，autogenerate 能看到这两张表）。