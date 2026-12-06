# 快速开始（新开发者入口）

> 这份文档是你了解本项目的**第一站**。目标：5 分钟内让后端跑起来、15 分钟内前后端联通。
> 仓库里还有大量 `docs/audits/`、`FINAL_STATUS.md` 等**历史快照**，它们记录的是作者个人服务器在某个时间点的状态，部分结论与当前代码不符——遇到矛盾时，**以本文和代码为准**。

---

## 0. 这是什么

一个面向单个学习者的、可私有部署的 AI 学习系统。核心闭环：

```
题库 → 作答证据 → 认知状态画像(Beta 后验) → 复习排期/目标计划 → AI 导师分级干预
```

技术栈：**Python 3.12+ / FastAPI / SQLAlchemy 2 async / Alembic / Pydantic 2**（后端），**Node 20.19+ / React 18 / Vite 6 / TypeScript 5.7**（前端）。
默认 SQLite 零依赖启动；生产目标 PostgreSQL 16 + pgvector + Redis。共 **15 个后端业务模块 / 15 个前端模块**（后端还注册了一个 `example` 示例模块，`/_meta/modules` 会显示 16 个）。

---

## 1. 环境准备

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | ≥ 3.12 | 后端运行时 |
| [uv](https://docs.astral.sh/uv/) | ≥ 0.9 | Python 包管理（仓库有 `uv.lock`） |
| Node.js | ≥ 20.19 | 前端构建 |
| pnpm | ≥ 9 | 前端包管理（仓库有 `pnpm-lock.yaml`） |

Git 克隆后，第一步准备环境变量：

```bash
cp .env.example .env
```

`.env.example` 的默认值已经能跑本地开发（SQLite + dev 认证），**不需要改**。生产环境的必改项见 §5。

---

## 2. 后端启动（5 分钟）

所有命令在 `backend/` 下执行：

```bash
cd backend

# 1) 安装依赖（读 uv.lock）
uv sync

# 2) 建表 + 种子数据（Alembic head，当前约 64 张表）
uv run alembic upgrade head
uv run python -m app.modules.knowledge.seed

# 3) 启动开发服务器（热重载）
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

验证：

```bash
curl http://127.0.0.1:8000/api/v1/health          # 存活 + DB
curl http://127.0.0.1:8000/api/v1/_meta/modules   # 已加载模块清单
```

API 文档（交互）：`http://127.0.0.1:8000/docs` 和 `/redoc`。

---

## 3. 前端启动

```bash
cd frontend
pnpm install
pnpm dev
```

打开 `http://localhost:5173`。Vite 已把 `/api` 代理到 `http://127.0.0.1:8000`，所以 `.env` 里 `VITE_API_BASE_URL=/api/v1` 保持相对路径即可。

第一次使用：进入 `/register` 注册账号。默认注册后 `is_active=false`，需要管理员激活——本地开发有两条捷径：

1. 打开「开发者登录」面板（dev 构建默认开启），用开发身份头直接进；
2. 或用 `backend` 下的 bootstrap 脚本建第一个管理员：
   ```bash
   cd backend
   uv run python -m scripts.create_admin --email admin@example.com --password '<你设的密码>'
   ```
   然后用这个管理员在「管理」页激活新注册的用户。

> 注意：开发身份头（`X-User-Id`/`X-Space-Id`/`X-Role`）只在 `APP_DEV_AUTH_ENABLED=true`（默认）时有效，`APP_ENV=prod` 下会被一律拒绝。

---

## 4. 常用命令速查

仓库根有 `Makefile`，命令汇总：

| 目的 | 命令 |
|---|---|
| 装全部依赖 | `make install` |
| 后端测试 | `cd backend && uv run pytest -q` |
| 模块边界门禁（必须 0 违规） | `cd backend && uv run python -m scripts.check_boundaries` |
| 后端语法检查 | `cd backend && uv run python -m compileall -q app scripts alembic migrations` |
| 全量验收（pytest+边界+加载+迁移+seed） | `cd backend && uv run python -m scripts.verify` |
| 前端类型检查 | `cd frontend && pnpm typecheck` |
| 前端构建 | `cd frontend && pnpm build` |
| 新增后端模块 | `cd backend && uv run python -m scripts.new_module <name>` |
| 新增前端模块 | `cd frontend && pnpm new:module <name> --title "<标题>" --order <数字>` |
| Docker 起全套 | `docker compose --env-file .env up -d --build` |

---

## 5. 从 dev 到生产：必改项

本地默认配置**不适合生产**。上线前至少改这些（`.env`）：

| 配置项 | 默认（dev） | 生产必须 |
|---|---|---|
| `APP_ENV` | `dev` | `prod`（会强制校验 JWT Secret） |
| `APP_JWT_SECRET` | `dev-insecure-...` | 换成 `openssl rand -hex 32` 的随机串（≥32 字节） |
| `APP_DEV_AUTH_ENABLED` | `true` | `false`（关掉开发身份头） |
| `APP_DATABASE_URL` | SQLite `./dev.db` | PostgreSQL `postgresql+asyncpg://...` |
| `APP_GATEWAY_BASE_URL` / `APP_GATEWAY_API_KEY` | 空 | 填你自己的 LLM 网关（AI 功能才有输出） |
| `APP_CORS_ORIGINS` | localhost 两个端口 | 同源部署留空；禁止 `*`（prod 会拒绝启动） |
| `POSTGRES_PASSWORD`（compose） | `app` | 改成强密码 |

> ⚠️ 已知风险：`APP_JWT_SECRET` 目前**没有代码级强制校验**阻止你用默认的 `dev-insecure-...` 值跑 prod（`.env.example` 的注释声称会校验，但实际没有）。请务必手动替换。

---

## 6. 目录结构速览

```
.
├── backend/
│   ├── app/
│   │   ├── kernel/          # 内核：配置/注册器/DB/HTTP契约/错误信封
│   │   ├── adapters/        # 外部适配：LLM 网关/Redis/解析
│   │   └── modules/         # 15 个业务模块（每个自含 api/service/models/contracts）
│   ├── alembic/versions/    # 迁移脚本
│   ├── scripts/             # verify / boundaries / seed / create_admin 等
│   └── tests/               # pytest（约 1171 passed）
├── frontend/
│   └── src/
│       ├── kernel/          # 内核：api client/auth/模块注册器/UI 组件
│       └── modules/         # 15 个前端模块（自动发现，见 §7）
├── deploy/                  # 部署模板（systemd/nginx/脚本），含占位符说明
├── docs/                    # 本目录：快速开始/API/已知限制 + 大量历史快照
└── .env.example             # 环境变量模板
```

---

## 7. 开发约定（必读）

这套系统有严格的模块边界，违反会被门禁拦下：

- **后端模块之间只能通过 `contracts.py` 和 `ctx.get_service()` 调用**，禁止 import 其他模块的 `models`/`service`/`api` 内部实现。`cd backend && uv run python -m scripts.check_boundaries` 必须 0 违规。
- **不要直接写 `attempt_events`**，必须走 `EvidenceEventStore` 契约。
- **不要在模块里硬编码学段分支**（如 `if stage == "college"`）或供应商名；差异写进 `config/defaults.json` + space 覆盖。
- **前端新增模块**只需在 `src/modules/<id>/index.ts` 默认导出一个 `FrontendModule` 对象，注册器通过 `import.meta.glob` 自动发现，**不用改 `App.tsx`**。约定见 `docs/MODULE_GUIDE_FRONTEND.md`。

详细规约：`docs/MODULE_GUIDE.md`（后端）、`docs/MODULE_GUIDE_FRONTEND.md`（前端）、`docs/CONTRACTS.md`、`docs/DOMAIN_MAP.md`。

---

## 8. 接下来

- 要看全部 API 端点 → [`API_REFERENCE.md`](API_REFERENCE.md)
- 要知道哪些功能是"看起来完成但实际没通电" → [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md)
- 要部署到服务器 → [`DEPLOY_PI.md`](DEPLOY_PI.md) 和 [`deploy/README.md`](../deploy/README.md)（占位符替换）
- 文档总导航 → [`README.md`](README.md)
