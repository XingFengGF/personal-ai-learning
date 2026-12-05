# AI 接入配置（网关 / Key / 模型发现）

> 范围：**只做接入配置与模型发现**，不改动 tutor 的对话、成本、熔断逻辑。
> 代码位置：`backend/app/adapters/llm_gateway.py`（`list_models()`）、
> `backend/app/modules/tutor/api.py`（`/llm/models`、`/llm/config`）、
> `frontend/src/modules/settings/`（设置页）。

## 1. 一句话结论

- **API 地址、Key、默认模型全部留空占位**，由部署者写入后端环境变量；
- Key **只在服务端**：不落库、不经 API 返回、不写日志，接口只返回 `has_api_key` 布尔值；
- 模型列表**自动从网关 `GET /v1/models` 读取**，带 60s 进程内缓存与 `force=true` 绕过；
- 不可达 / 401 / 超时**不抛 500**：返回结构化 `available=false + reason + hint`；
- 前端「设置」页可以直接选模型并保存当前 space 的配置，无需手改数据库。

## 2. 用户后续要填的环境变量（精确名称）

在仓库根目录的 `.env`（从 `.env.example` 复制）中填写，改完**重启后端**：

| 变量 | 作用 | 示例 | 是否必填 |
| --- | --- | --- | --- |
| `APP_GATEWAY_BASE_URL` | 自建网关根地址（不要带 `/v1`） | `http://127.0.0.1:8001` | 必填，否则模型发现不可用 |
| `APP_GATEWAY_API_KEY` | 网关 Key；只读环境变量 | `sk-xxxx` | 网关要求鉴权时必填 |
| `APP_GATEWAY_DEFAULT_MODEL` | 默认模型别名（设置页高亮） | `tutor_main` | 可选 |
| `APP_GATEWAY_MODELS_TTL_S` | `/v1/models` 进程内缓存秒数，`0` = 不缓存 | `60` | 可选 |

同时保留原有 `APP_GATEWAY_*` 兼容语义：`tutor` 模块仍按
`settings.gateway_base_url` / `gateway_api_key` 读取，字段名未变，默认值改为空字符串
（未配置时 tutor 调用按原「未配置 → 熔断/友好失败」路径降级，不会启动失败）。

> ⚠️ 不要在前端、数据库或镜像里放 Key。前端设置页**刻意没有** Key 输入框。

## 3. API 契约（挂在 `/api/v1/tutor`）

所有接口都需要 space 上下文（Bearer 令牌或开发头 `X-Space-Id`）。

### 3.1 `GET /llm/models?force=false`

认证用户（任意 space 成员）可读。

```json
{
  "available": true,
  "models": [{"id": "tutor_main", "owned_by": "gateway"}],
  "default_model": "tutor_main",
  "cached": false,
  "base_url_configured": true,
  "api_key_configured": true,
  "reason": null,
  "hint": null
}
```

- `force=true` 绕过 60s 进程内缓存；
- `cached=true` 表示本次命中缓存；
- **不返回 Key**；`api_key_configured` 只是布尔值；
- 网关异常时仍返回 HTTP 200：

| `reason` | 含义 |
| --- | --- |
| `gateway_not_configured` | `APP_GATEWAY_BASE_URL` 为空（未发起请求） |
| `gateway_unreachable` | DNS/连接失败（`httpx` 传输错误） |
| `gateway_timeout` | 请求超时（默认 `models_timeout_s=10s`） |
| `gateway_unauthorized` | 401/403（Key 缺失或错误） |
| `gateway_http_error` | 其它 4xx/5xx（`status_code` 只在适配器结果里） |
| `gateway_bad_payload` | 响应不是合法 JSON（OpenAI 兼容格式应为 `{"data":[...]}`） |

`default_model` = `APP_GATEWAY_DEFAULT_MODEL`；未配置时取模型列表第一项，列表为空则为 `""`。

### 3.2 `GET /llm/config`（仅 owner/admin）

```json
{
  "space_id": "…",
  "model_alias": "tutor_main",
  "fallback_alias": "tutor_lite",
  "max_tokens": 900,
  "temperature": 0.2,
  "enabled": true,
  "updated_at": "2026-12-04T12:00:00Z",
  "config_present": true,
  "base_url": "http://127.0.0.1:8001",
  "has_api_key": true,
  "default_model": "tutor_main",
  "models_available": true,
  "available_models": [{"id": "tutor_main", "owned_by": "gateway"}],
  "models_reason": null,
  "models_hint": null
}
```

- `config_present=false` 表示 `space_llm_config` 尚无该 space 的行，返回的是
  `ConfigRegistry` 的默认预设（有效值）；
- 普通成员访问返回 **403 `admin_required`**（不泄露配置内容）。

### 3.3 `PUT /llm/config`（仅 owner/admin）

请求体（`extra="forbid"`，字段范围与旧接口一致）：

```json
{
  "model_alias": "tutor_main",
  "fallback_alias": "tutor_lite",
  "max_tokens": 900,
  "temperature": 0.2,
  "enabled": true
}
```

行为：

1. 非 owner/admin → **403 `admin_required`**（在调用网关之前返回）；
2. 网关可达且有模型列表：校验 `model_alias ∈ /v1/models`，
   不在列表 → **422 `unknown_model`**，`details.available_models` 附可用列表；
3. 网关不可达（未配置也算）：**允许保存**，响应带
   `warning: "gateway_unreachable_validation_skipped"`；
   网关可达但列表为空：`warning: "gateway_no_models_validation_skipped"`；
4. 保存复用现有 `space_llm_config` 表/列，**本次没有新增表或列**；
5. 响应额外带 `base_url`、`has_api_key`、`default_model`（均只读派生），**从不含 Key**。

稳定错误码：`admin_required`(403)、`unknown_model`(422)、`gateway_unreachable`
（作为 `GET /llm/models` 的 `reason`，以及保存 warning 的语义前缀）。

## 4. 模型发现与降级行为

```
GET /v1/models ──► 200 + {"data":[{"id":...}]} ──► available=true（按网关顺序）
              ├──► 401/403 ──────────────────────► available=false, reason=gateway_unauthorized
              ├──► 超时 ─────────────────────────► available=false, reason=gateway_timeout
              ├──► 连接失败 ─────────────────────► available=false, reason=gateway_unreachable
              └──► 非 JSON ─────────────────────► available=false, reason=gateway_bad_payload
```

- 缓存：适配器实例级（进程内），TTL 来自 `GatewayConfig.models_ttl_s`（默认 60s，
  `APP_GATEWAY_MODELS_TTL_S` 覆盖），成功与失败结果都缓存，避免网关抖动时反复打；
  `force=True` 绕过并且刷新缓存。
- Key 只在 `Authorization: Bearer <key>` 请求头中出现；日志只记录异常类型/状态码。
- 网关不可达**不影响应用启动**：tutor 在 `startup` 里探活失败只打 warning。

## 5. 前端设置页（`/settings`）

模块：`frontend/src/modules/settings/`（`pnpm new:module settings --title "设置" --order 90` 生成后实现）。
导航项 order=90，`requiresAuth/requiresSpace=true`；不改 `App.tsx` / `registry.ts`。

页面四个分区：

1. **网关连接**：只读展示 `base_url`、Key 是否已配置、默认模型、「如何配置」代码块；
   **没有** Key 输入框。
2. **模型选择**：来自 `GET /llm/models`，两个按钮——「刷新模型（缓存）」与
   「重新读取（绕过缓存，force=true）」；不可用时展示原因 + hint + 去配 env 的指引；
   列表为空时展示空态；点选模型会填入下方表单。
3. **当前空间配置**：`model_alias`（有模型列表时下拉，否则自由输入）、
   `fallback_alias`、`max_tokens`、`temperature`、`enabled`；保存走 `PUT /llm/config`，
   成功/失败都有 toast，`warning` 用 info toast 说明「已跳过校验」。
   非 owner/admin 显示只读提示（GET 也是 403）。
4. **运行状态（只读）**：`has_api_key`、`base_url`、模型发现状态与安全说明。

无后端 / 未配置时：各分区展示 `ErrorState` / 警告通知 / 空态，页面不会白屏。

## 6. 验收命令

```bash
cd backend
uv run pytest tests/modules/test_ai_config.py -q
uv run python -m scripts.check_boundaries

cd ../frontend
pnpm typecheck && pnpm build
```

测试覆盖（不联网，`httpx.MockTransport` + fake adapter，共 21 个用例）：
模型成功 / 401 / 超时 / 传输错误 / 坏 JSON / 未配置；缓存命中、TTL 过期、`force` 绕过；
配置读写权限（member 403 `admin_required`、member 仍可读模型列表）；`unknown_model` 422
并附可用列表；网关不可达降级保存 + warning；响应不含 Key；默认模型透传；
空配置时 `available=false`。