# 云文档解析适配器（7.2）接入指南

> 范围：`backend/app/adapters/parse/` 的云解析 HTTP 适配器、`config_registry.parse_providers`
> 配置段、以及本机离线验证方式。
>
> 不涉及：三层路由决策（`app/modules/ingestion/routing.py`）、PII 脱敏实现（`pii.py`）、
> 预算门禁（`budget_policy`）、异步状态机（`pipeline.py`）。这些是**上游**，本适配器只是
> 「把一份已脱敏文本发出去，再按任务号问结果」。

---

## 1. 定位与边界

| 问题 | 答案 |
|:--|:--|
| 业务代码认识厂商吗？ | 不认识。业务只认逻辑通道名（`edu_mark_agent` / `cn_doc_parse` / `general_vl` / `academic_latex`），映射在配置里 |
| 换供应商要改代码吗？ | 不用。改 `parse_providers` + 环境变量即可，见第 6 节 |
| 可以绕过 PII 脱敏直发吗？ | **不能**。外发通道的文本由 pipeline 在 `submit` 之前过 `PiiGate.scrub`，适配器拿到的 `ParseSource.text` 已是脱敏文本；二进制（`text is None`）一律拒绝 |
| 默认会联网吗？ | 不会。`enabled=false` 连适配器都不构建；`enabled=true` 但 `live=false` 抛 `ProviderDisabled("not_live")`，**零请求** |
| 会重试吗？ | 适配器内部**不重试、不 sleep**。只用 `retryable` 标记告诉上层「再试可能有用」 |

三条结构性保证（不是口头承诺，而是代码路径上不存在）：

1. `enabled=false` → `ParseProviderRegistry.resolve()` 在构造适配器之前就抛 `ProviderDisabled`，
   网络层根本没有实例。
2. 缺 `base_url` → `ProviderHttpConfig.from_conf()` 抛 `ProviderDisabled("missing_endpoint")`。
3. `live=false` → `submit` / `poll` 第一行 `_require_live()` 抛 `ProviderDisabled("not_live")`。

---

## 2. 先跑测试（不联网、不起服务）

```bash
cd backend
uv run pytest tests/adapters/test_cloud_parse.py -q
```

这些测试全部用 `httpx.MockTransport`：不建 socket、不解析 DNS、不需要任何 Key、不改进程环境变量
（测试传入 `environ=` 映射），也不启动 uvicorn。链路验证方式见第 8 节。

---

## 3. 配置 schema

位置：`backend/app/kernel/config/defaults.json` → `parse_providers.<channel>`（也支持
`spaces.settings.parse_providers` 覆盖，热更，1 秒 TTL）。

| 字段 | 类型 | 默认 | 说明 |
|:--|:--|:--|:--|
| `adapter` | string | 必填 | 适配器模块路径；四个默认通道映射到 `adapters.parse.{edu,cn,vision,latex}`，与旧占位实现兼容 |
| `enabled` | bool | `false` | `false` 时通道不可用（pipeline 走 fallback / 本地文本通道） |
| `live` | bool | `false` | 真实外发开关。`false` 时**绝不发请求**，抛 `not_live` |
| `base_url` | string | `""` | 形如 `https://host/v1`，必须 `http(s)://` 开头；空值 = 通道不可用 |
| `api_key_env` | string | `""` | **环境变量名**，不是 Key 本身。Key 值只在发请求时从环境读取 |
| `auth_scheme` | string | `bearer` | `bearer` / `header` / `query` / `none` |
| `auth_header_name` | string | `Authorization` | `bearer`/`header` 用的 header 名 |
| `auth_query_param` | string | `api_key` | `query` 用的查询参数名 |
| `submit_path` | string | `/tasks` | 拼接 `base_url`；也可以直接写绝对 URL |
| `poll_path` | string | `/tasks/{external_task_id}` | **必须**包含 `{external_task_id}` 占位符 |
| `submit_method` / `poll_method` | string | `POST` / `GET` | 少数厂商要求 PUT 或 GET |
| `timeout_s` | number | `30` | 单请求超时，钳制在 0.1–600 秒 |
| `max_polls` | int | `20` | 适配器侧非终态轮询上限；`<=0` 表示不设上限（pipeline 的 `parse_polling.max_attempts` 仍然生效） |
| `submit_body_template` | object | `{"content":"{content}","mime":"{mime}"}` | 请求体模板，见第 4 节 |
| `response_map` | object | 见第 5 节 | 响应字段的 JSONPath / 点号路径 |
| `status_map` | object | `{}` | 覆盖内置状态同义词表，见第 5.3 节 |
| `headers`（可选） | object | `{}` | 额外静态请求头（如厂商要求的 `X-Model`）。**不要**把 Key 写这里 |
| `estimated_credits` / `estimated_credits_per_page` | number | `0` | 仅用于提交前的预算估算，不参与真实计费 |

`defaults.json` 里四个通道已经补好空字段模板（`base_url: ""`、`live: false`、`enabled: false`），
**没有任何真实厂商域名或 Key**。填充示例：

```jsonc
"cn_doc_parse": {
  "adapter": "adapters.parse.cn",
  "enabled": true,          // 允许路由选中
  "live": false,            // 先保持 false：配置正确后再单独打开
  "base_url": "https://<vendor-host>/<api-version>",
  "api_key_env": "CN_DOC_PARSE_API_KEY",
  "auth_scheme": "bearer",
  "auth_header_name": "Authorization",
  "submit_path": "/jobs",
  "poll_path": "/jobs/{external_task_id}",
  "timeout_s": 30,
  "max_polls": 12,
  "submit_body_template": {
    "content": "{content}",
    "mime": "{mime}",
    "callback": null
  },
  "response_map": {
    "external_id": "$.data.job_id",
    "status": "$.data.state",
    "content": "$.data.result.markdown",
    "confidence": "$.data.result.score",
    "cost_credits": "$.data.usage.credits",
    "error": "$.data.error.message"
  },
  "status_map": {"queueing": "queued", "ocr_running": "polling", "ok": "succeeded"}
}
```

---

## 4. 鉴权：Key 只从环境变量读

| `auth_scheme` | 实际请求 | 说明 |
|:--|:--|:--|
| `bearer` | `Authorization: Bearer <key>` | 默认 |
| `header` | `<auth_header_name>: <key>` | 原样发送，如 `X-API-Key: <key>` |
| `query` | `?<auth_query_param>=<key>` | 兼容只收 query 的厂商；**风险见下** |
| `none` | 不添加任何凭据 | 内网网关自行鉴权；仍会校验 `enabled`/`live`/`base_url` |

```bash
# 只在本机 shell / 部署环境里设置，绝不写进 defaults.json、镜像、日志或仓库
export CN_DOC_PARSE_API_KEY=...        # Linux/macOS
$env:CN_DOC_PARSE_API_KEY = "..."      # Windows PowerShell
```

Key 缺失时的错误是可读的、且**不含配置值**：

```
云解析通道 'cn_doc_parse': 环境变量 CN_DOC_PARSE_API_KEY 未设置或为空；不会发送请求
```

> **`query` 方案的安全提示**：Key 会出现在 URL 里，而 `httpx` 默认在 INFO 级别记录完整请求行。
> 适配器因此注册了一个 `logging.Filter`（`_SecretRedactingFilter`），在记录进入 handler 之前把
> 已配置的 Key 替换为 `***`，覆盖 `httpx` / `httpcore*` logger。生产环境**仍建议**优先
> `bearer`/`header`，并避免打开 `httpcore` 的 DEBUG 跟踪。

---

## 5. 请求/响应/状态

### 5.1 请求体模板

`submit_body_template` 的字符串值里可用占位符：

| 占位符 | 来源 | 备注 |
|:--|:--|:--|
| `{content}` | 已脱敏文本 `ParseSource.text` | 语义上不可绕过 PII 前置 |
| `{mime}` | `ParseSource.mime` | 如 `application/pdf` |
| `{file_url}` | `ParseSource.uri` | 对象存储签名 URL；为空时**拒绝发送**而不是发空串 |
| `{source_id}` `{source_type}` `{name}` `{sha256}` `{size_bytes}` `{page_count}` `{channel}` | 来源元数据 | 便于厂商侧对账 |

规则：

* 若字符串**整体**就是一个占位符（如 `"pages": "{page_count}"`），保留原始类型（数字仍是数字）；
* 嵌入在文本中间时按字符串替换；
* 未知占位符（如 `{unknown}`）**原样保留**——厂商 body 里合法的大括号不会被误删；
* 模板引用了本次来源没有的字段（例如 `{file_url}` 但来源只有文本）→ `ProviderConfigError("template_missing_value")`，
  **不发送请求**。

### 5.2 响应映射 `response_map`

只支持一个很小的 JSONPath 子集：`$.a.b`、`a.b`、`$.a[0].b`、`$.a[-1]`。缺失路径返回 `None`，
不会崩。默认值：

```json
{
  "external_id": "$.task_id",
  "status": "$.status",
  "content": "$.content",
  "confidence": "$.confidence",
  "cost_credits": "$.cost_credits",
  "error": "$.error",
  "nodes": "$.nodes",
  "page_count": "$.page_count"
}
```

* `external_id`：`submit` 的返回值。缺失 → `ProviderProtocolError("submit_without_external_id")`，
  **非重试**（避免重复提交导致重复计费）。
* `content`：`succeeded` 时取值。字符串 → 包成单个 `{"node_type":"text","content":...}` 节点；
  数组 → 逐项转成 pipeline 节点（`page_no` / `source_page` / `source_bbox` / `metadata`）。
  若厂商直接给 `nodes` 数组，用 `nodes` 路径更准确。
* `confidence` / `cost_credits`：回传到 `ParsePollResult.confidence` / `.cost_credits`
  （`external_task_id` 同时写入 `payload["external_task_id"]`，供排障与对账）。
* `error`：只取文本（dict 时尝试 `message`/`msg`/`detail`/`error`/`code`/`reason`），
  截断 200 字符并脱敏后再存进结果，**不落原始响应体**。

### 5.3 状态映射（供应商词 → 内部 6 态 → 内核 4 态）

内核契约（`ParseProvider.poll`）只有四态：`pending` / `succeeded` / `failed` / `cancelled`
（`app.adapters.parse.base.ParsePollStatus`）。适配器内部先归一成更细的六态，再折叠：

| 内部归一（6 态） | 含义 | 报给内核 |
|:--|:--|:--|
| `queued` | 已入队、未开始 | `pending` |
| `submitted` | 已接收、等待处理 | `pending` |
| `polling` | 处理中 / **未知状态** | `pending` |
| `succeeded` | 成功 | `succeeded` |
| `failed` | 失败 | `failed` |
| `cancelled` | 取消 | `cancelled` |

归一后的值还会写进 `payload["normalized_status"]`，供应商原词写进 `payload["provider_status"]`。
内置同义词（节选）：`pending/created/queued → queued`，`accepted/submitted → submitted`，
`running/processing/parsing/in_progress/waiting → polling`，`done/success/finished/completed/ok → succeeded`，
`error/failure/exception/timeout/expired → failed`，`canceled/aborted/revoked → cancelled`。

**未知状态**不报错：归一为 `polling` 并按外部任务号计数。

* 连续未知次数 > `max_polls` → `failed`，错误码 `unknown_status_budget_exceeded`
  （提示把新词登记到 `status_map`）；
* 非终态轮询总次数 > `max_polls` → `failed`，错误码 `max_polls_exceeded`。

这防止厂商悄悄改名导致任务永远轮询、永远计费。

### 5.4 错误与重试矩阵

| 情况 | 异常 | `retryable` | 备注 |
|:--|:--|:--|:--|
| `enabled=false` / 缺 `base_url` / `live=false` / 二进制来源 | `ProviderDisabled` | — | 通道级跳过，不发请求 |
| Key 缺失 / `api_key_env` 未配置 | `ProviderAuthError` | `false` | 文案只含环境变量名 |
| 401 / 403 | `ProviderHTTPError(code=provider_unauthorized)` | `false` | 换 Key 之前重试无意义 |
| 404 | `ProviderHTTPError(code=provider_not_found)` | `false` | 路径或任务号错误 |
| 400/422 等 4xx | `ProviderHTTPError(code=provider_client_error)` | `false` | **不重试** |
| 429 | `ProviderHTTPError(code=provider_rate_limited)` | `true` | 4xx 里唯一的例外：限流应退避重试 |
| 5xx | `ProviderHTTPError(code=provider_server_error)` | `true` | |
| 超时 | `ProviderTimeout` | `true` | 文案含 `timeout_s`，不含 URL |
| 网络/连接错误 | `ProviderTransportError` | `true` | 只含异常类名，不含 URL（query 鉴权会泄漏 Key） |
| 2xx 但不是 JSON / 不是 object | `ProviderProtocolError` | `false` | |
| 2xx 但缺 `external_id` | `ProviderProtocolError("submit_without_external_id")` | `false` | 防止重复计费 |
| 模板引用缺失字段 | `ProviderConfigError("template_missing_value")` | `false` | 发请求之前就失败 |

所有异常都不携带：Key、请求 URL、来源正文、供应商响应正文。`httpx` 原始异常**不链式抛出**
（`raise ... from None`），因为它的消息里可能带 URL。

---

## 6. 接一家新供应商（清单式步骤）

1. **读条款**：先过第 7 节的核对清单，条款没过之前 `live` 一律保持 `false`。
2. **拿文档**：确认 ①提交接口（方法、路径、body 字段）②轮询接口（路径里任务号怎么放）
   ③鉴权方式 ④状态词表 ⑤计费口径 ⑥回调/幂等能力。
3. **配通道**：编辑 `parse_providers.<逻辑通道>`，填 `base_url` / `submit_path` / `poll_path` /
   `submit_body_template` / `response_map` / `status_map`。**`live` 仍然是 `false`**。
4. **设 Key 环境变量**：`api_key_env` 写变量名，变量值放部署环境的 secret 里，不进仓库。
5. **离线验证**：按第 8 节写一条 `MockTransport` 用例，用**抓包得到的真实响应样例**（脱敏后）
   断言 `response_map` 与状态词都能命中；`uv run pytest tests/adapters -q` 必须全绿。
   ```bash
   uv run pytest tests/adapters/test_cloud_parse.py -q
   ```
6. **单通道灰度**：先把 `enabled: true` + `live: false` 上线，确认路由会选中该通道且行为是
   `provider_disabled`（即「配置正确但未放行外发」）；再只对一个测试 space 打开
   `live: true`（`spaces.settings.parse_providers.<channel>.live`），用一个**不含真实学生信息**的
   样本文档跑一次真实调用，核对：
   - 返回的 `external_task_id` 能在厂商控制台对上；
   - `cost_credits` 与厂商账单量级一致；
   - `parser_confidence` 落在 `parse_routing.min_confidence` 附近；
   - 日志里**没有** Key、没有正文。
7. **打开开关**：确认无误后再把 `live: true` 写进默认配置 / 目标 space。回滚只需 `live: false`
   （或 `enabled: false`），下一次调用即生效，无需发版。

### 抓包验证步骤（本机不联网也能做配置验证）

真实抓包（需要出网许可时）：

```bash
# 1) 用厂商文档的 curl 打出一次提交，保存请求与响应
curl -sS -X POST "$BASE/jobs" \
  -H "Authorization: Bearer $CN_DOC_PARSE_API_KEY" \
  -H 'content-type: application/json' \
  -d '{"content":"# 测试","mime":"text/markdown"}' | tee submit.json

# 2) 轮询
curl -sS "$BASE/jobs/<task_id>" -H "Authorization: Bearer $CN_DOC_PARSE_API_KEY" | tee poll.json
```

然后用**脱敏后的** `submit.json` / `poll.json` 写 MockTransport 用例（第 8 节），
断言 `response_map` 路径、状态词、`cost_credits` 都能解析。这样 CI 里既验证了映射，
又不产生任何真实调用与费用。

不想抓包也可以直接拿文档里的示例响应：把示例贴进测试的 `httpx.Response(json=...)` 即可。

---

## 7. 条款 / 定价 / 数据出域核对清单

打开 `live` 之前逐项打勾（对应项目书 7.2、A.3 与 14.3）：

**合规**

- [ ] API 数据**是否用于训练**（明确书面答复，不接受「默认不会」）
- [ ] 留存期：请求体/结果留存多久，能否配置为 0 或最短
- [ ] 未成年人条款：K12 数据是否允许处理，是否需要监护人同意路径
- [ ] 转售/再分发限制：解析结果能否入库、能否给终端用户展示
- [ ] 数据出域地域：是否出境、是否可指定区域节点
- [ ] 删除机制：能否按文档/任务号删除，删除是否可验证

**工程**

- [ ] 异步可轮询（有稳定 `status` 与任务号），轮询是否计费
- [ ] 单文件页数/大小上限（对照 `parse_routing.max_pages`）
- [ ] 幂等提交能力（有则允许自动重提；无则失败必须人工核对，**禁止盲目重发**）
- [ ] 失败是否仍计费（决定 `attempts` 与预算策略）
- [ ] 错误码表：哪些 4xx 属于「可修正后重试」

**成本**

- [ ] 官方实时定价页截图存档日期，写进 `config_registry.pricing`
- [ ] 免费额度规则（每日/每月、是否自动降级）
- [ ] 单页/单文件估算单价 → 填 `estimated_credits_per_page`，让预算门禁能提前拦截
- [ ] 月度对账口径（账单按页、按 token 还是按任务）

**上线前最后一关**

- [ ] `pii_policy.scrub_required = true`（外发通道强制），`allow_external_raw = false`
- [ ] `external_egress.allow_list` 中存在 `doc_parse` 通道且 `pii_policy=scrub_required`
- [ ] 该通道 `live=true` 只在目标 space 生效，默认配置仍为 `false`

---

## 8. 本机不部署、不联网的测试方式

适配器把 HTTP 客户端做成了注入点，因此「新供应商 = 配置」这句话可以在纯内存里验证：

```python
import httpx
from app.adapters.parse.http_json import HttpJsonParseProvider
from app.adapters.parse.base import ParseSource

conf = {...}                      # 与 defaults.json 同结构
transport = httpx.MockTransport(handler)   # handler(request) -> httpx.Response
provider = HttpJsonParseProvider(
    "cn_doc_parse",
    conf,
    transport=transport,
    environ={"CN_DOC_PARSE_API_KEY": "test-key"},   # 不改进程环境
)
```

要点：

* **不联网**：`MockTransport` 直接返回构造好的 `httpx.Response`，不解析 DNS、不建 socket。
* **不读真实 Key**：`environ=` 注入映射，测试结束无需清理 `os.environ`。
* **不起服务**：不需要 uvicorn / TestClient，也不碰数据库。
* **可断言零请求**：在 handler 里 `calls.append(request)`，断言 `calls == []` 就能证明
  `enabled=false` / `live=false` / 缺 `base_url` / 二进制来源 / 模板缺字段这些路径**一个包都没发**。
* **可断言日志脱敏**：`caplog` + `capsys` 断言 Key 与正文都不出现在日志/标准输出里
  （含 `httpx` 自己那行 `HTTP Request: ...`）。

已覆盖的 47 条用例（`backend/tests/adapters/test_cloud_parse.py`）：

```
enabled=false / live=false / 缺 base_url / 非法 base_url / 非法 poll_path  → 零请求
submit：方法、URL、bearer/header/query 三种鉴权、body 模板、file_url、类型保持
poll：成功 / 失败 / 取消 / 未知 / 4xx / 401 / 5xx / 超时 / Retry-After
max_polls 收敛 failed、未知状态预算收敛 failed
response_map 自定义路径（含 [0] 下标）、成本与置信度透传、page_count 推导
Key 缺失可读错误、Key 不进 repr(config)、日志与异常不含 Key/正文
AsyncClient 注入（asyncio.run 驱动）、registry 不构建 disabled 通道
```

---

## 9. 故障排查

| 现象 | 错误码 / 原因 | 处理 |
|:--|:--|:--|
| 任务直接失败 `provider_disabled` | `not_configured` / `disabled` / `missing_endpoint` / `not_live` | 看 `parse_tasks.payload.channel_skipped`，逐项补配置或打开 `live` |
| `api_key_missing` | 环境变量没设或为空 | 在部署环境设置 `api_key_env` 指向的变量；不要写进配置 |
| `submit_without_external_id` | `response_map.external_id` 路径不对 | 用抓包样例核对路径层级与数组下标 |
| `provider_bad_json` | 供应商返回 HTML/空体（可能是网关页） | 核对 `base_url` 与 `submit_path`，看厂商状态页 |
| 一直 `pending` | 状态词没被识别 | 看 `payload["provider_status"]` 原词，加入 `status_map` |
| `unknown_status_budget_exceeded` | 同上，已超过 `max_polls` | 同上；修好后重试任务 |
| `max_polls_exceeded` | 供应商处理过慢 | 提高 `max_polls`（同时调整 `parse_polling`）或换通道 |
| `template_missing_value` | 模板引用了 `{file_url}` 但没 uri | 改成传 `{content}`，或打开对象存储签名 URL 支持 |
| `http_client_unavailable` | 运行环境没装 `httpx` | 见第 10 节遗留 1 |

---

## 10. 已知遗留（需要 lead 派单，本次未改业务模块）

1. **`httpx` 目前只在 dev 依赖组**（`backend/pyproject.toml` 的 `[dependency-groups].dev`）。
   生产镜像如果没装 `httpx`，`live=true` 的通道会得到可读的 `http_client_unavailable`，
   而不是崩溃——但要做真实外发，必须把 `httpx` 提到运行依赖。改动 `pyproject.toml` 超出本次范围。
2. **pipeline 只按「是否 `retryable`」重试**：`app/modules/ingestion/pipeline.py` 的
   `_retry_or_fail` 对任何非 `ProviderDisabled` 异常都会重试，没有读 `exc.retryable`。
   因此 4xx 在适配器层已标记 `retryable=False`，但 pipeline 仍会用掉 `max_attempts`。
   建议后续在 `_retry_or_fail` 里加 `getattr(exc, "retryable", True)` 判断（ingestion 归 lead 派单）。
3. **`poll` 拿不到最新配置**：`ParseProvider.poll(external_task_id)` 协议没有 `channel_conf` 参数，
   所以 `live` 热更只对下一次 `submit` 生效；`enabled=false` 仍能立刻阻断（registry 每次解析都会查配置）。
   如果要求秒级外发熔断，需要在 `poll` 里也传入配置（改协议，属业务侧改动）。
4. **二进制/对象存储直传未实现**：仍然只支持已脱敏文本。`{file_url}` 只是把已有 `uri` 透传，
   不负责上传或签名。项目书里的「文档直传」需要单独的存储适配器与出域审查。
5. **`response_map` 不支持 JSONPath 过滤/通配**（`$..items`、`[?(@.x)]`）：当前厂商响应结构都是
   固定路径；出现动态结构时按「同层第一个数组」约定补 `nodes` 路径即可。
6. **多页节点合并**：`content` 是单个 Markdown 字符串时只生成 1 个节点（`page_no=1`），
   页级溯源依赖厂商返回带 `page_no` 的数组。若目标是 100% bbox 溯源（7.2 的验收点），
   必须选 `nodes`/`content` 为数组形态的接口。