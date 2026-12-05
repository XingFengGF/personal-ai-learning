# `platform` — 平台治理

> 项目书 1847–2035（7.7–7.8）、2553–2586（8.7）、2747–2818（12.2–12.3）；契约见
> `docs/CONTRACTS.md` §7 / §8 / §13，实现清单见 `docs/DOMAIN_MAP.md` §8。

一句话：**配置热更唯一入口 + 待确认队列 + 写操作唯一闸门 + 审计/kill switch + 成长快照**。
本模块不实现业务规则，只做门禁与审计；权限校验在**执行器侧**，Agent 只提交
`{tool_name, intent, args}`。

## 目录

| 文件 | 内容 |
|---|---|
| `contracts.py` | 跨模块契约：`ScrubResult` / `PiiScrubber` / `PendingConfirmationService` / `AuditService` / `ConfigAdminService` / `ToolCatalog` |
| `models.py` | 9 张表：`config_registry`、`config_versions`、`pending_confirmations`、`agent_tasks`、`audit_logs`、`growth_snapshots`、`strategy_experiments`（V3 占位）、`pii_mappings`、`tool_policies` |
| `config_service.py` | 内核 `ConfigRegistry` 的 DB 适配：startup 回填、listener 记版本、热更 / 回滚 |
| `tool_executor.py` | `ToolExecutor` 实现（策略 → 预算 → 审批 → 幂等 → 执行）+ 四级 kill switch + 工具注册表 |
| `tools.py` | V1 真实工具：`task.create` / `retest.create` / `knowledge.node.read`（handler 内经 `ctx.get_service` 懒解析，只 import 对方 `contracts`） |
| `workflow.py` | `WorkflowRunner`：静态计划逐步走 `ToolExecutor.invoke`；步数 / 墙钟 / 成本预算 + 10 分钟重复 plan 熔断 + **resume 断点续跑** + 每步确定性审计 |
| `workflow_resume.py` | 从 `agent_tasks` 重建 workflow 断点（哪些步完成、哪步停在 `awaiting_approval`、审批单是否 accepted） |
| `auditor.py` | `Auditor`：确定性结果校验器（非空 / 类型 / 必填键 / 数值范围 / handler 提供的引用存在性），失败码 `audit_failed` |
| `tokens.py` | token 用量聚合（从 `agent_tasks` 当日行里解析 usage 信封），供 `budget_max_tokens` 门禁使用 |
| `metrics.py` | Prometheus 文本导出（无第三方依赖）：路由计时、DB ping、worker 心跳、LLM 计数/成本、错误率、审批积压、备份新鲜度 |
| `cost.py` | 月度成本对账：`space_cost_monthly` vs `llm_call_logs` 聚合 + 未计价调用 + pricing 重算 |
| `config_schema.py` | 内置 `SECTION_SCHEMAS`（scheduler/tutor/aqse/capacity/budget/external_egress），发布前校验类型/范围/必填，错误带字段路径 |
| `pii.py` | `RegexPiiScrubber`：手机号 / 身份证 / 邮箱 / 中文姓名（带标记）→ 稳定占位符；映射只落哈希 |
| `confirmations.py` | 待确认队列（同 `dedupe_key` 只建一条） |
| `audit.py` | 审计写入（失败不阻断业务） |
| `growth.py` / `queries.py` | 成长快照空壳、审计 / agent_tasks 分页查询 |
| `api.py` | `/api/v1/platform` 路由；管理端点要求 `ctx.role == "admin"` |

## 注册到 `ctx` 的服务

```python
ctx.register_service(ToolExecutor, executor)            # kernel ABC
ctx.register_service(ToolCatalog, executor)             # 工具函数注册（其他模块用）
ctx.register_service(PiiScrubber, scrubber)             # 外发前必须调用
ctx.register_service(PendingConfirmationService, svc)
ctx.register_service(AuditService, audit)
ctx.register_service(ConfigAdminService, config_service)
ctx.register_service(WorkflowRunner, workflow_runner)   # 7.8 编排器
ctx.register_service(Auditor, auditor)                  # 14.2 确定性结果校验
```

`ConfigRegistry` 实例**不被替换**：只在 `startup` 回填 + 挂 listener。

## ToolExecutor 状态机（固定顺序）

1. kill switch：`tool` → `agent` → `space` → `global`，任一 `True` →
   `allowed=False, error_code="killswitch"`；每次 `invoke` 直读（内存镜像 + `config.get`，不缓存）。
2. `tool_policies` 是否存在 → 3. `enabled` → 4. 角色（`admin` 视为 `owner` 超集）→
5. `external_api` 必须有 `max_cost_per_call` → 6. 当日 `budget_max_calls` →
7. 当日 `budget_max_tokens`（从 `agent_tasks` 聚合，超限 `budget_tokens_exceeded`）→
8. 审批（`requires_approval`：不执行，返回 `approval_ticket_id` + `agent_tasks.status=awaiting_approval`；
   **若该幂等键的历史任务停在 `awaiting_approval` 且审批单已 `accepted`，则直接解锁执行**）→
9. 幂等键（`idempotency_key_template` 渲染后 SHA-256；completed 重复 → `from_cache=True`）→
10. 执行 + 确定性审计 + 写 `agent_tasks` + `audit_logs`（输入/输出先脱敏）；
    审计不通过 → `agent_tasks.status=audit_failed`、`error_code="audit_failed"`、拒绝返回结果。

## 数据与边界

- 时间统一 UTC；错误统一用 `app.kernel.errors`。
- 无 `stage` / `provider` 字面量分支（`scripts.check_boundaries` 0 违规）。
- `strategy_experiments` 仅建表（V3）；`growth_snapshots` 重建接口返回
  `status="not_implemented"`，真实聚合依赖 `attempts` 模块事件（禁止直读）。

## WorkflowRunner（V1 极简编排）

`POST /api/v1/platform/workflows/run`（admin）接收静态计划
`{workflow_id, steps[{tool_name,intent,args,deterministic_target_id}], max_steps, max_wall_clock_s, max_cost_credits}`：

- 每步构造 `ToolCallRequest` 交给 `ToolExecutor.invoke`（`agent_name=workflow_runner`，`node_id=step-N`），
  平台不直接调用任何业务 service；
- 预算：`max_steps≤10`（超出 → `budget_max_steps`）、墙钟 `≤120s`（→ `budget_wall_clock`）、
  累计声明成本（→ `budget_cost`），均先检查后执行，未跑的步骤标 `skipped`；
- 同一 `space_id` 下 10 分钟内重复的 plan 哈希 → `duplicate_plan`（进程内窗口，V2 可迁 Redis/DB）；
- 工具拒绝 / 异常 / 需审批 / 审计失败分别返回 `denied` / `error` / `awaiting_approval` /
  `audit_failed`，并终止后续步骤；
- 响应含整体 `status`、`error_code`、`elapsed_ms` 与每步 `status` + `duration_ms`。

### 断点续跑（P0-10）

`POST /api/v1/platform/workflows/{workflow_id}/resume`（admin）：

* **断点来源**：`agent_tasks` 里该 `workflow_id` 的行（`status=awaiting_approval` 即断点，
  `completed` 即已完成）；**plan 来源**：请求体 `steps`（可选，重启后必填）或
  runner 的进程内暂停缓存（`peek_paused_plan`）。
* **审批门禁**：每个待恢复步骤的 `approval_ticket_id` 必须在 `pending_confirmations`
  里是 `accepted` 且同 space；`accepted` 后 executor 才解锁执行（`tool.approval_granted` 审计）。
* **幂等**：已完成步骤从 `agent_tasks` 重放（`from_cache=True`），不重复执行；跑完后再
  resume → `409 nothing_to_resume`，不做任何写。
* **409 阶梯**：`nothing_to_resume` / `approval_pending` / `resume_plan_missing` /
  `resume_plan_mismatch`；非 admin → `403 admin_required`。
* **自动恢复**：`POST /confirmations/{id}/accept` 命中 workflow 断点时按
  `workflow.auto_resume_on_approval`（默认 true）触发 resume；失败只记日志，不影响审批本身。
  每个需审批步骤各有自己的审批单，恢复会停在**下一个**需审批步骤。

## 可观测性 / 成本 / 备份（P0-14、P1-23）

- `GET /api/v1/platform/metrics`：Prometheus 文本（admin + space）；走模块内
  `TimedRoute` 路由级计时（全站中间件需改 `app/main.py`，本次未越界）。
  指标清单见 `docs/runbooks/observability.md`。
- `GET /api/v1/platform/cost/reconcile?month=YYYY-MM`：台账 vs 调用日志偏差 +
  `unpriced_calls`；`pricing` 未配置时如实返回 `pricing_configured=false`。
- `backend/scripts/backup.py` + `deploy/systemd/personal-ai-backup.{service,timer}`：
  `VACUUM INTO` 快照 / `integrity_check` 校验 / 保留 14 份 / 状态文件喂 `/metrics`；
  恢复默认 dry-run。步骤见 `docs/runbooks/backup-restore.md`。

## 测试

```bash
cd backend
uv run pytest tests/modules/test_platform_ops.py tests/modules/test_platform.py \
  tests/modules/test_workflow.py -q
uv run pytest tests/modules/test_pg_negative.py -q      # 需 PG_TEST_URL，本地自动 skip
uv run python -m scripts.check_boundaries
```

## V2 扩展点

- kill switch 的跨进程镜像已接线（V1 即支持可选 Redis：`build_kv` 探测失败时
  回落到 `InMemoryKV`，见 `module.py` / `tool_executor.py`）；V2 可加
  `kv_backend: "redis" | "memory"` 之类的可观测字段，避免 `redis_enabled=True`
  被误读成「跨进程镜像在工作」。
- **workflow plan 持久化**：V1 的断点在 `agent_tasks` 里，但*计划本身*不在库里——
  进程重启后显式 resume 需要客户端重发 `steps`（`409 resume_plan_missing`）。
  V2 可以加 `workflow_runs(workflow_id, plan_json, status)` 表 + Redis 的
  approval_node/checkpointer，让恢复完全服务端化（需一个新迁移）。
- `ToolPolicy` 的 DB 写入 API（V1 由启动加载 + `register_policy` 注入）。
- 成长快照的日/周/月聚合（依赖 `attempts` 的 `EvidenceEventStore` 查询）。
- 指标的全站中间件化：把 `TimedRoute` 的计时上移到 `app/main.py` 的 middleware，
  才能覆盖非 platform 路由（本次遵循「不改 main/kernel」的边界）。