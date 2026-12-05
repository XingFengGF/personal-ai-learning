# identity — 用户与空间

`identity` 维持三类归属键的「主体」：账号（`users`）、空间（`spaces`）、成员关系
（`space_memberships`），并签发只含 `{user_id, space_id, role}` 的轻量 JWT。
不做 SSO / OAuth / 邮箱验证 / 自助重置 / 多租户。

实现依据：`docs/DOMAIN_MAP.md` §1（项目书 2044–2218、2528–2552、2587–2614、
2873–2881）、`docs/CONTRACTS.md` §12 / §13。

## 目录

| 文件 | 作用 |
|---|---|
| `contracts.py` | **对外唯一入口**：`UserInfo` / `SpaceInfo` / `MembershipInfo` / `IdentityService`（签名固定，禁止改） |
| `models.py` | `users`、`spaces`、`space_memberships`、`learning_spaces`，以及契约要求的扩展表 `space_invitations`、`refresh_tokens` |
| `service.py` | `SqlIdentityService`（实现 `IdentityService` + auth/space/invite/admin 用例） |
| `security.py` | bcrypt 口令哈希 + PyJWT 签发（不实现第二个 TokenDecoder） |
| `dependencies.py` | `current_identity`、`require_space_role(...)`、`require_platform_admin` |
| `schemas.py` | HTTP 请求/响应模型（响应永不含 `password_hash`） |
| `api.py` | `/api/v1/identity/**` 路由 |
| `utils.py` | 时间/邮箱/摘要/深合并等纯函数 |
| `module.py` | 模块描述符：注册服务 + 启动期配置同步 |

## 跨模块用法

```python
from app.modules.identity.contracts import IdentityService

identity = ctx.get_service(IdentityService)
membership = await identity.ensure_member(ctx, space_id, roles=("owner", "teacher"))
space = await identity.get_space(ctx, ctx.space_id)
```

`ensure_member` 的语义：`space_id=None` 取 `ctx.space_id`；非 active 成员抛
`Forbidden("not_a_member")`；`roles` 非空且不匹配抛
`Forbidden("role_forbidden")`。

## 启动期配置同步

`startup()` 把每个 space 的 `settings` **逐 section** 写入
`ctx.config_registry.set_override(space_id, section, value)`：

* dict 段深合并（如 `scheduler.interval_scale` 覆盖后其余默认值保留）；
* 标量/列表段整体替换（`stage_tag` / `question_types` / `parse_profile`），
  因此 `config.get(space_id, "question_types")` 能拿到空间值；
* 只显式跳过 `_` 前缀的内部占位键（如 `stage_profiles` 里的 `_note`），
  不按值类型丢用户配置；
* 历史行缺 `stage_tag` 时由 `spaces.stage_tag` 列值补齐，保证
  `config.get(space_id, "stage_tag")` 与空间列一致。

创建/更新 space 走同一套同步逻辑；学段差异一律读 `stage_profiles` 配置，
代码里没有 `if stage_tag == ...`；`defaults.json` 新增学段自动生效。

## Token 设计

* **access**：`{user_id, space_id, role, type:"access", jti, iat, exp}`，15 分钟；
* **refresh**：`{user_id, space_id:null, role:"member", type:"refresh", jti, iat, exp}`，
  7 天，服务端在 `refresh_tokens` 落 jti；每次 refresh **轮换**，旧 jti 立即吊销
  （重放 401 `invalid_refresh_token`）；
* refresh 令牌刻意**不带 space_id**：内核 `JWTTokenDecoder` 只校验 `exp`、不校验
  `type`，若 refresh 带 space 就能被当作 7 天有效的 Bearer access 直接访问其它
  模块；真实 space/role 存在 `refresh_tokens` 行，`refresh()` 时重新校验成员资格
  后写入新的 access。identity 自己的路由还会再用
  `app.state.token_decoder` 检查一次 `type`（`invalid_token_type`）。

## 权限边界

* `/api/v1/identity/**` 在内核 `EXEMPT_PREFIXES` 里（登录/注册/refresh/me/建
  space/admin 在“还没有 space”时必须可用），模块内部用
  `ensure_member` / `require_space_role` 自行校验；
* 其它业务模块路由仍由内核中间件强制要求 token 里的 `space_id`；
* 退出成员只把 `space_memberships.status` 改成 `left/removed`，**不删除**任何
  账号个人数据（8.2 / 2209–2218）。