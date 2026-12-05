# 可观测性 Runbook（P0-14 / 项目书 16.4）

> 指标端点：`GET /api/v1/platform/metrics`（Prometheus 文本 0.0.4，无需 `prometheus_client`）。
> 实现：`backend/app/modules/platform/metrics.py`（表聚合）+ `platform/api.py` 的 `TimedRoute`（路由级计时）。

## 1. 为什么不是 `/api/v1/metrics`

根路径端点需要改 `app/main.py` / `app/kernel`（本次变更集不拥有这些文件）。因此指标挂在
**platform 模块前缀下**：`/api/v1/platform/metrics`。它仍然受 space 守卫保护，
抓取方需要带 `Authorization: Bearer <token>`（token 内含 `space_id` 且 `role=admin`）。

```yaml
# prometheus.yml 片段
scrape_configs:
  - job_name: personal-ai
    metrics_path: /api/v1/platform/metrics
    scheme: http
    static_configs:
      - targets: ["127.0.0.1:8000"]
    # 生产请用只读 admin 令牌；开发机可用 X-Space-Id / X-Role / X-User-Id 头
    authorization:
      type: Bearer
      credentials_file: /etc/prometheus/personal-ai.token
```

## 2. 指标清单

### 路由级（进程内，`TimedRoute`，只覆盖 platform 路由）

| 指标 | 类型 | 说明 |
|---|---|---|
| `platform_http_requests_total{method,route,status}` | counter | 已处理请求数；`route` 是**模块内相对模板**（`/config/{section}`、`/tools`），无租户 id |
| `platform_http_request_duration_seconds_bucket{method,route,le}` | histogram | 时延分桶：5ms/10/25/50/100/250/500ms/1/2.5/5/10s |
| `platform_http_request_duration_seconds_{count,sum}` | histogram | 计数与总耗时 |

### 数据库 / 模块

| 指标 | 类型 | 说明 |
|---|---|---|
| `platform_db_up` | gauge | 1=ping 成功，0=不可用（2s 超时） |
| `platform_db_ping_seconds` | gauge | 最近一次 ping 耗时 |
| `platform_modules_total` | gauge | 已发现模块数 |
| `platform_module_started{module}` | gauge | 每个模块是否完成 startup |

### Worker（ingestion）

| 指标 | 类型 | 说明 |
|---|---|---|
| `platform_worker_last_scan_timestamp_seconds` | gauge | `max(parse_tasks.updated_at)`，epoch 秒 |
| `platform_worker_heartbeat_age_seconds` | gauge | 距上次推进的秒数；**-1 = 从未推进** |
| `platform_parse_tasks{status}` | gauge | 解析任务当前按状态计数 |

### LLM 成本 / 错误率（最近 24h 窗口）

| 指标 | 类型 | 说明 |
|---|---|---|
| `platform_llm_calls_24h{status}` | gauge | 调用数按状态（`ok`/`error`/…） |
| `platform_llm_tokens_24h` | gauge | input+output token 合计 |
| `platform_llm_cost_credits_24h` | gauge | 已计价成本合计 |
| `platform_llm_unpriced_calls_24h` | gauge | `cost_credits IS NULL` 的调用数（未计价） |
| `platform_agent_tasks_24h{status}` | gauge | 工具调用按状态（含 `audit_failed`） |
| `platform_errors_24h{source}` | gauge | 失败数：`agent_task` / `llm_call` |
| `platform_error_ratio_24h` | gauge | 失败数 / 总执行数（无样本为 0） |
| `platform_confirmations{status}` | gauge | 待确认队列按状态（当前） |
| `platform_workflow_awaiting_approval` | gauge | 停在 `awaiting_approval`、可 resume 的步骤数 |
| `platform_backup_last_success_timestamp_seconds` | gauge | 读 `APP_BACKUP_STATE_FILE`；0=无状态文件 |
| `platform_backup_kept_files` | gauge | 保留的快照份数 |

> 窗口化指标一律带 `_24h` 前缀，**不要**对它用 `rate()`：它不是进程计数器。
> 真正的进程计数器只有 `platform_http_requests_total`。

## 3. 六条告警（16.4 口径）

```yaml
groups:
  - name: personal-ai
    rules:
      - alert: BackendDown
        expr: up{job="personal-ai"} == 0
        for: 2m
      - alert: DatabaseDown
        expr: platform_db_up == 0
        for: 1m
      - alert: WorkerStalled
        expr: platform_worker_heartbeat_age_seconds > 900 or platform_worker_heartbeat_age_seconds < 0
        for: 10m
      - alert: HighErrorRatio
        expr: platform_error_ratio_24h > 0.2
        for: 15m
      - alert: LLMUnpricedSpike
        expr: increase(platform_llm_unpriced_calls_24h[1d]) > 0 and platform_llm_unpriced_calls_24h > 0
        for: 30m
        # 说明：unpriced>0 不一定是故障（新模型未配价），但要有人看 pricing 配置
      - alert: ApprovalBacklog
        expr: platform_workflow_awaiting_approval > 0
        for: 6h
      - alert: BackupStale
        expr: time() - platform_backup_last_success_timestamp_seconds > 36 * 3600
        for: 10m
      - alert: SlowApi
        expr: histogram_quantile(0.95, sum by (le) (rate(platform_http_request_duration_seconds_bucket[5m]))) > 2
        for: 10m
```

## 4. 排查入口

| 症状 | 先看 | 再看 |
|---|---|---|
| 5xx 升高 | `platform_http_requests_total{status=~"5.."}` | `journalctl -u personal-ai-backend -n 200` |
| 工具调用静默失败 | `platform_agent_tasks_24h{status="audit_failed"}` | `GET /api/v1/platform/agent-tasks?status=audit_failed`（`output_redacted.audit` 里有规则码） |
| 成本异常 | `platform_llm_cost_credits_24h` | `GET /api/v1/platform/cost/reconcile?month=YYYY-MM` 看 `delta_credits` / `unpriced_calls` |
| 审批卡住 | `platform_workflow_awaiting_approval`、`platform_confirmations{status="pending"}` | `POST /api/v1/platform/workflows/{id}/resume` |
| 备份没跑 | `platform_backup_last_success_timestamp_seconds` | `systemctl list-timers personal-ai-backup.timer`、`journalctl -u personal-ai-backup` |

## 5. 已知边界（诚实标注）

1. 路由级计时只覆盖 **platform 子树**；全站中间件需要 `app/main.py` 增加一层中间件（本次未改）。
2. 聚合是**全局**的（不按 space 拆分），避免标签爆炸；单 space 视角用对应管理接口。
3. 指标为请求时计算（scrape 驱动），不做后台预聚合；表大时请把 scrape 间隔放到 60s。
4. `platform_*_24h` 用 `created_at >= now-24h` 现算，未建额外索引；数据量大后需补索引（运维项）。