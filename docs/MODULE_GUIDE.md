# 后端模块开发指南（MODULE_GUIDE）

> 面向「要往 `backend/app/modules/` 加一个新业务模块」的工程师。
> 更短的脚手架说明见 `backend/app/modules/_template/README.md`；本文补的是它没覆盖的
> 契约、迁移、配置、事件、门禁与排错。
>
> 前置阅读：`docs/DOMAIN_MAP.md`（数据归属）、`docs/CONTRACTS.md`（跨模块接口）、
> `docs/SPEC_INDEX.md`（章节 → 代码映射）。

---

## 0. 五个不可协商的约束

1. **单一实现**：LLM、解析、检索、证据写入、调度、配置、评估各只有一个实现，
   放在 `app/adapters/` 或唯一的属主模块里。业务模块**不允许**写第二份。
2. **契约先行**：模块对外只暴露 `contracts.py`；跨模块只能
   `import app.modules.<other>.contracts`。B 模块碰 A 模块的 `models`/`service`/
   `schemas`/`api` 一律被门禁拒绝。
3. **数据归属**：每张表必须先声明 `account` / `space` / `stage_public` / `global`
   四类之一，读写过滤键随之确定（项目书 8.2）。账号级表**不要**加 `space_id`。
4. **配置外置**：学段、供应商、阈值、提示词全部来自 `ConfigRegistry`，
   代码里出现 `if stage == "college"` 或 `if provider == "openai"` 即违规。
5. **写入口唯一**：`attempt_events` 只能经 `EvidenceEventStore` 写；Agent 写操作
   只能经 `ToolExecutor`。这是边界门禁的硬规则，不是建议。

---

## 1. 目录职责

一个模块的目录是**固定的七个文件 + README**，多出来的文件按职责归类，不要新建平级子系统。

| 文件 | 职责 | 允许依赖 |
|---|---|---|
| `module.py` | 导出 `module` 对象（`ModuleSpec`）：`name`/`version`/`depends_on`/`router`/`startup`/`shutdown` | kernel、本模块 |
| `api.py` | FastAPI 路由，只写相对路径；参数校验用 `schemas.py` | kernel.http、本模块 |
| `contracts.py` | **对外**的 ABC / dataclass / Enum；其他模块唯一可 import 的文件 | kernel.contracts、标准库 |
| `schemas.py` | 请求/响应 Pydantic 模型（API 边界用，不是领域模型） | pydantic |
| `models.py` | SQLAlchemy 2.0 `Mapped[...]` 表定义，继承 `Base` | kernel.db |
| `service.py` | 领域逻辑 + 持久化；通常实现 `contracts.py` 的 ABC | 本模块 models/contracts |
| `README.md` | 边界（做什么/不做什么）、对外服务表、算法口径、测试入口 | — |
| `dependencies.py`（可选） | 路由级依赖（如 `space_guard`） | kernel.http |
| `*.py` 算法文件（可选） | 纯函数（`estimator.py`、`ranking.py`、`chunking.py`） | 标准库、本模块 |

**不要**建 `utils/`、`helpers/`、`common/`：共享逻辑要么进 kernel，要么进某个属主模块的
`contracts.py`。`_template` 以 `_` 开头，注册器不会发现它——它是模板，不是模块。

### 1.1 离线算法 / 外部适配器放哪里

有三类东西**不属于普通业务模块**，各有唯一合法落点。放错位置会被门禁或评审拦下：

| 类型 | 落点 | 能做什么 | 不能做什么 |
|---|---|---|---|
| 外部协议 / 供应商 SDK | `backend/app/adapters/` | 实现 kernel 契约（`LLMClient`、`ParseProvider`、KV 等）；**只有这里**允许 import 供应商 SDK | 不写业务规则、不直接读写业务表、不把厂商名暴露给业务模块 |
| 离线算法 / 重依赖（torch 类） | `backend/offline/` | 离线批处理、参数拟合、回测；只读生产库导出；产物是 JSON / CSV | `app/**` 不得 import 它；不得被服务启动路径引用；不得写库 |
| 离线评估 API + CLI | `backend/app/modules/evaluation/` | 以模块形式提供 `GET /baselines`、`POST /run` 与 CLI；只读 `attempt_events` | 不进在线请求链路；不写库；可选后端缺依赖必须 `skipped` 而不是抛 |

落点判据：

- **要发网络请求 / 认厂商协议** → `app/adapters/`。必须能被配置开关（`enabled` / `live`）
  关掉，默认零请求；Key 只从环境变量读，不落库、不进日志。
- **要 `import torch` / `fsrs` / 训练模型** → `backend/offline/`。用 `cli.py` 作唯一入口，
  产物写临时目录或显式 `--out`，不写源码树（`offline/fsrs/out/` 只留 `.gitkeep`）。
- **只是“读生产数据算指标、给人看报告”** → `app/modules/evaluation/`。它是普通模块
  （`name = "evaluation"`，`depends_on = ()`），**不是 kernel 契约**，也不进在线链路。

**离线依赖不得进 `pyproject.toml` / `uv.lock` / 生产镜像**。可选依赖只登记在
`backend/requirements-eval.txt` 与 `backend/requirements-offline.txt`，靠
`uv sync --frozen --no-dev` 这个唯一安装入口天然隔离。新增离线依赖时必须同时：

1. 写进对应的 `requirements-*.txt`（版本约束也写在这里，代码不写死）；
2. 确认 `pyproject.toml` / `uv.lock` / `Dockerfile` 不出现包名（`torch` / `fsrs`）；
3. 跑 `uv run python -m offline.fsrs.cli --check-isolation`（AST + 依赖清单 + Dockerfile 三层扫描）。

```bash
cd backend
uv run python -m scripts.check_boundaries          # local-ai-import / vendor-sdk-outside-adapters
uv run python -m offline.fsrs.cli --check-isolation
uv run pytest tests/offline/test_fsrs_poc.py -q
```

规则对照见 §8.2：`vendor-sdk-outside-adapters` 拦“适配器外的 SDK import”，
`local-ai-import` 拦“业务模块里的 torch / fitz / pdfplumber 等本地模型依赖”。
六项集成的现状与验证命令见 [`INTEGRATIONS.md`](INTEGRATIONS.md)。

---

## 2. 十分钟加一个模块

### 2.1 生成骨架

```bash
cd backend
uv run python -m scripts.new_module review          # snake_case，等于目录名
```

脚本会创建 `app/modules/review/`，把 `__MODULE_NAME__` 替换成 `review`，并提示下一步。
它**不会覆盖**已存在的目录。

### 2.2 写 `module.py`

```python
from __future__ import annotations

from fastapi import APIRouter

from app.kernel.context import ModuleContext
from app.kernel.module import ModuleSpec
from app.modules.review.api import router as api_router
from app.modules.review.contracts import ReviewPlanner
from app.modules.review.service import SqlReviewPlanner


class ReviewModule:
    name = "review"                 # 必须与目录名一致
    version = "0.1.0"
    depends_on: tuple[str, ...] = ("identity", "attempts")   # 只能填已存在的模块
    router: APIRouter | None = api_router

    async def startup(self, ctx: ModuleContext) -> None:
        ctx.register_service(ReviewPlanner, SqlReviewPlanner(ctx.db))

    async def shutdown(self) -> None:
        return None


module = ReviewModule()
```

注册器（`app/kernel/registry.py`）会：

- 扫描 `app/modules/*`（跳过 `_` 开头），import `app.modules.review.module`；
- 校验 `name == 目录名`、`version` 非空、`depends_on` 合法、`router` 是 `APIRouter` 或 `None`；
- 拓扑排序后按序 `startup()`，关闭时逆序；
- 把路由挂到 `/api/v1/review`（`mount_prefix` 固定 `/api/v1`，返回 `prefix` 字段可查）。

### 2.3 写契约（其他模块要用的部分）

```python
# app/modules/review/contracts.py
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from uuid import UUID


class ReviewPlanner(ABC):
    """给 planning/tutor 用的复习计划查询；不暴露 ORM 模型。"""

    @abstractmethod
    async def due_between(self, user_id: UUID, start: date, end: date) -> list[UUID]:
        ...
```

原则：**返回值是 dataclass / 基本类型 / 契约里定义的 Enum**，绝不返回 SQLAlchemy 对象
（否则调用方会顺着对象摸到你的表）。

### 2.4 写表与迁移

```python
# app/modules/review/models.py
from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SpaceScopedMixin, TimestampMixin
from app.kernel.db.types import JSONB


class ReviewCard(Base, TimestampMixin, SpaceScopedMixin):
    """-- data_scope: space（读写都必须带 space_id）"""

    __tablename__ = "review_cards"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    note: Mapped[str | None] = mapped_column(String(200))
```

- 类型只用 `app.kernel.db.base` / `app.kernel.db.types` 里的：`Uuid`、`JSONB`、
  `DateTime(timezone=True)`、`TimestampMixin`、`SchemaVersionMixin`。
  `JSONB` 是 `JSON().with_variant(postgresql.JSONB(), "postgresql")`，SQLite 下自动降级。
- 表名/索引名走 `Base.metadata` 的命名约定（`pk_`/`fk_`/`uq_`/`ck_`/`ix_`），不要手写冲突名。
- 账号级表：**不加** `SpaceScopedMixin`，主键或唯一键用 `user_id`。
- 学段公共表：不加 `space_id`，过滤键是 `stage_tag`。

### 2.5 生成迁移

```bash
cd backend
export APP_DATABASE_URL="sqlite+aiosqlite:///./_mig.db"   # PowerShell: $env:...
rm -f _mig.db
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "review cards"
uv run alembic upgrade head && uv run alembic downgrade -1   # 双向都要能跑
```

生成后**必须人工审阅**：

- 只保留本次变更；把 autogenerate 顺手带出来的无关 diff 删掉；
- `JSONB` 列不要出现 `postgresql.JSONB(astext_type=Text())`（`Text` 未导入，运行会 NameError），
  统一用迁移文件顶部的 `JSONB = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")`；
- 布尔默认值用 `sa.false()`，不要 `sa.text('0')`（PG 的 boolean 不接受 `'0'`）；
- 索引带 `postgresql_where` 时同时给 `sqlite_where`，否则 SQLite 建表直接失败；
- 在 docstring 或表定义上标 `-- data_scope: account|space|stage_public|global`。

**PostgreSQL 专属对象**（触发器、复合外键、`CREATE EXTENSION`、gin/hnsw 索引）不要写进
autogenerate 产出，放进 `backend/migrations/sql/*.sql` 并由 `002_postgres_hardening` 执行；
SQLite 下该 revision 是 no-op。命名约定：PG-only 索引以 `ix_pg_` 开头，
`alembic/env.py` 的 `include_object` 会忽略它们，避免 autogenerate 反复生成 drop。

### 2.6 注册服务、写路由、写测试

```python
# api.py
from fastapi import APIRouter, Depends

from app.kernel.http.dependencies import space_guard

router = APIRouter(tags=["review"])


@router.get("/cards")
async def list_cards(ctx=Depends(space_guard)) -> list[dict]:
    return []
```

```python
# tests/modules/test_review.py
def test_module_metadata():
    from app.modules.review.module import module
    assert module.name == "review"
    assert module.depends_on == ("identity", "attempts")
```

跑门禁：

```bash
uv run pytest -q
uv run python -m scripts.check_boundaries     # 必须 0 违规、退出码 0
uv run python -m scripts.verify --skip-pytest
```

---

## 3. 服务注册与解析

`ModuleContext` 是模块能拿到的全部内核能力，字段固定：

| 字段 | 类型 | 用途 |
|---|---|---|
| `settings` | `Settings` | 进程级配置（`APP_*`） |
| `db` | `Database` | `async with db.session() as s:` |
| `config` | `ConfigRegistryProtocol` | 热更配置：`config.get(space_id, section, default)` |
| `events` | `EventBus` | 进程内 pub/sub |
| `services` | `ServiceRegistry` | 契约 → 实现 |
| `module_name` | `str` | 当前模块名（错误信息用） |

注册与获取：

```python
async def startup(self, ctx: ModuleContext) -> None:
    ctx.register_service(ReviewPlanner, SqlReviewPlanner(ctx.db))

async def some_call(self, ctx: ModuleContext):
    planner = ctx.get_service(ReviewPlanner)       # 失败抛 ServiceNotFound（带请求模块名）
```

规则：

- **一个契约只能注册一次**。重复注册抛 `ServiceAlreadyRegistered`，并在错误里说明原属主。
- 注册发生在 `startup`，所以**只有 `depends_on` 声明过的模块才能保证在 `get_service` 时已就绪**。
  想吃别人的服务，先在 `depends_on` 里写它。
- 别在模块导入期（模块级代码）调用 `get_service`——那时所有模块都还没启动。
- 测试里可以用假的实现替换：构造 `ServiceRegistry()` 后手动 `register`。

---

## 4. 跨模块协作的三条合法通道

1. **kernel 契约**：共享能力（`LLMClient`、`DocumentParser`、`RetrievalService`、
   `EvidenceEventStore`、`SchedulerKernel`、`ConfigRegistryProtocol`、`ToolExecutor`）。
   属主模块在 `startup` 注册，其他模块 `get_service`。
2. **对方的 `contracts.py`**：领域接口。调用方 import
   `app.modules.attempts.contracts.KnowledgeStateService` 是合法的；
   import `app.modules.attempts.service` 会被门禁拦下。
3. **事件总线**：一方 `publish`，另一方 `subscribe`，双方互不 import。适合
   「发生了某事，谁关心谁处理」的场景（见 §6）。

**禁止**：

- 直接 SQL 读写别人的表（除 `attempt_events` 的属主）；
- 复制一份别人的算法（例如自己实现一遍 Beta 更新）；
- 为了省事 import 别人的 `models` 只为拿一个 Enum——把 Enum 搬进 `contracts.py`。

---

## 5. 配置与学段差异

三个来源，优先级从高到低：

1. **space 覆盖**：`config_registry` 表（由 platform 的 `ConfigAdminService` 热更）；
2. **默认值**：`backend/app/kernel/config/defaults.json`；
3. 代码里的兜底（只允许「配置缺失时的安全默认」，不允许写学段/供应商分支）。

```python
scheduler = ctx.config.get(ctx.space_id, "scheduler", {}) or {}
half_life = float(scheduler.get("half_life_days", 45))
```

学段差异的标准做法：

- 默认值里放 `stage_profiles` / `stage_tag` / `mastery_mapping` 等段；
- 模块只读「已经合并好的配置」，不判断 `stage_tag` 的取值；
- 需要按学段换提示词/难度/题型时，用 `config.get(space_id, "stage_profiles")[stage]` 取，
  不写 `if stage == "..."`。门禁规则 `hardcoded-stage-provider-branch` 会把这种比较判违规。

---

## 6. 事件总线

```python
from app.kernel.events import Events

unsubscribe = ctx.events.subscribe(Events.ATTEMPT_RECORDED, self._on_attempt)
await ctx.events.publish(Events.ATTEMPT_RECORDED, {"attempt_id": str(event.attempt_id)})
```

现有事件常量（`app/kernel/events.py`）：

| 常量 | 值 | 何时发 |
|---|---|---|
| `Events.ATTEMPT_RECORDED` | `attempt.recorded` | 证据事件成功写入 |
| `Events.ATTEMPT_CORRECTED` | `attempt.corrected` | 更正事件写入并回滚状态 |
| `Events.MODULE_STARTED` / `MODULE_STOPPED` | `module.started` / `module.stopped` | 注册器生命周期 |
| `Events.CONFIG_CHANGED` | `config.changed` | 配置版本变化 |
| `Events.REVIEW_SCHEDULED` | `review.scheduled` | 复习排期生成 |

语义边界（必须知道）：

- **进程内、内存态、best-effort**：没有持久化、没有重投、没有跨进程投递。
  崩溃就丢；需要可靠性的场景（写库、扣费）不要依赖事件，直接在服务里同步做。
- **订阅者异常被隔离**：`publish` 捕获并记录每个 handler 的异常，返回值是投递尝试次数，
  不代表成功数。
- `subscribe` 返回取消订阅的回调；`shutdown` 里记得调用，否则模块热重载会重复订阅。
- 新增事件：先加到 `Events` 类，再在模块 README 里登记（谁发、谁收、payload 形状）。

---

## 7. 接新通道：LLM / 解析 / 调度器

### 7.1 新的 LLM 供应商

1. 在 `app/adapters/` 写实现（**只有这里**允许 import 供应商 SDK）；
2. 实现 `app.kernel.contracts.llm.LLMClient` 的抽象方法；
3. 供应商选择、超时、重试、熔断阈值全部进 `defaults.json` 的 `llm` 段（禁止硬编码名字）；
4. 在属主模块 `startup` 里按配置实例化并注册；
5. 业务模块只调 `ctx.get_service(LLMClient)`，不关心是谁。

注意：`check_boundaries` 的 `vendor-sdk-outside-adapters` 会拒绝 `app/adapters/` 之外的
`openai` / `anthropic` / `dashscope` 等 import；`hardcoded-stage-provider-branch` 会拒绝
供应商名的字符串比较。

### 7.2 新的文档解析通道

1. 在 `app/adapters/parse/` 实现 `ParseProvider`（`parse` / `poll` / 能力声明）；
2. 在 `parse_providers` 配置段登记 `channel → adapter`、`enabled`、成本参数；
3. 路由决策在 `parse_routing` 配置（页面类型 → 通道），**不在代码里 if/else**；
4. 通道未配置或 `enabled=false` 时不得实例化，更不得发网络请求——这是
   `ParseProviderRegistry` 的结构性保证，别绕过它直接 new。

### 7.3 新的调度器

`SchedulerKernel` 是唯一调度入口（项目书 6.2/7.5）。换算法 = 换实现，不换调用点：

- 新算法实现 `app.kernel.contracts.scheduler` 的契约，注册到同一契约上（由属主模块决定启用哪个）；
- V1 生产路径只允许 `fixed_interval`；FSRS 之类只做离线 PoC，**不得**与生产路径并存；
- 时间/间隔参数来自 `scheduler` 配置段；`next_review_at` 的写入者只能是调度器。

---

## 8. 测试与门禁

### 8.1 测试组织

| 位置 | 内容 | 谁维护 |
|---|---|---|
| `tests/kernel/**` | 内核（注册器、配置、事件、HTTP、DB、契约） | 内核组，模块作者不要改 |
| `tests/modules/test_<name>.py` | 模块单测 + 集成 | 模块作者 |
| `tests/conftest.py` | `settings` / `app` / `client` / `db` 四个夹具 | 内核组 |

夹具要点：

- `app` 用临时 SQLite 文件 + `create_all()`（不走 Alembic），每个测试独立；
- `client` 是 `TestClient`，会触发 lifespan，所以模块 `startup` 会真的跑；
- `db` 是裸 `Database`，用于服务层测试；
- `settings` 已是 `env="test"`、独立 `jwt_secret`、`cors_origins=[]`。

迁移的验证不靠这些夹具，靠 `scripts/verify.py` 与 CI 的 migration-smoke。

### 8.2 边界门禁规则（`backend/scripts/check_boundaries.py`）

| 规则 id | 拦截内容 |
|---|---|
| `vendor-sdk-outside-adapters` | `app/adapters/` 之外 import 供应商 SDK |
| `local-ai-import` | 业务模块 import `torch`/`fitz`/`pdfplumber`/`pytesseract` 等本地模型 |
| `cross-module-internal-import` | 跨模块 import 内部文件（只允许 `.contracts`） |
| `hardcoded-stage-provider-branch` | 学段/供应商字符串比较或 `match` 分支 |
| `agent-raw-sql` | `app/agents/` 出现 `INSERT/UPDATE/DELETE` 字符串 |
| `attempt-events-direct-sql` | 除 `app/modules/attempts/` 外直接写 `attempt_events` |

门禁是**静态 AST 扫描**，不是运行时检查：写 `getattr(x, "insert")` 之类绕过没有意义，
code review 会拦。判定退出码：0 违规 = 0，否则 1。

### 8.3 一条龙

```bash
cd backend
uv run python -m scripts.verify                 # pytest + 边界 + 模块加载 + 迁移 + seed
uv run python -m scripts.verify --skip-pytest   # 改单测时省时间
```

`verify.py` 用临时目录里的 SQLite，不会污染 `dev.db`；失败步骤之后标记 SKIP，退出码非 0。

---

## 9. 常见错误

| 现象 | 原因 | 处理 |
|---|---|---|
| `ServiceNotFound: 模块 x 请求的服务契约 Y 未注册` | 属主模块没启动 / 没在 `depends_on` 里声明 | 补 `depends_on`；确认属主 `startup` 真的 `register_service` |
| `ServiceAlreadyRegistered` | 两个模块注册同一契约，或 `startup` 被调两次 | 一个契约只留一个属主；测试里重建 `ServiceRegistry` |
| `ModuleLoadError: 检测到模块依赖环：a -> b -> a` | 互相 `depends_on` | 拆出共享契约到 kernel，或改成事件解耦 |
| `ModuleLoadError: name='x' 与目录名 'y' 不一致` | `module.name` 与目录名不同 | 改名，注册器以目录名为准 |
| `ModuleLoadError: 模块不能依赖自身` | `depends_on` 写了自己 | 删掉 |
| 门禁报 `cross-module-internal-import` | import 了别人的 `models/service/api/schemas` | 只 import `.contracts`；缺接口就去对方 `contracts.py` 加 ABC |
| 门禁报 `hardcoded-stage-provider-branch` | 代码里比较 `"middle"` / `"openai"` | 改成读配置段 |
| SQLite 上建表报 `no such column` / 索引语法错 | 迁移里只给了 `postgresql_where` | 同时给 `sqlite_where` |
| `alembic upgrade` 报 `DuplicateColumn` | autogenerate 重复包含了已有列 | 删掉无关 diff，重新 `downgrade -1` 再升 |
| `alembic check` 报有新操作 | 模型改了但没生成迁移 | `alembic revision --autogenerate` 后审阅 |
| PG 上 `column "xxx" is of type boolean but expression is of type text` | 迁移用了 `server_default=sa.text('0')` | 换成 `sa.false()` |
| 测试通过但生产 PG 行为不同 | SQLite 不支持复合外键/触发器/`JSONB` | 依赖数据库兜底的逻辑在 `002_postgres_hardening`，且必须有应用层等价校验 |
| `create_app()` 卡住或连库 | 误在导入期建连接 | 连接只在 `lifespan`/`Database` 首次使用时建立 |

---

## 10. 提交前清单

- [ ] `name` == 目录名，`version` 非空，`depends_on` 只填已存在模块；
- [ ] `module.py` 导出 `module` 对象，`router` 是 `APIRouter` 或 `None`；
- [ ] `contracts.py` 不含 ORM 模型，返回值是可序列化结构；
- [ ] 新表声明了 `data_scope`，账号级表没有 `space_id`；
- [ ] 迁移双向可跑（`upgrade head` + `downgrade -1`），且 `alembic check` 无漂移；
- [ ] PG 专属对象进 `migrations/sql/`，SQLite 下 no-op；
- [ ] 没有硬编码学段/供应商/阈值；
- [ ] `uv run pytest -q` 全绿；
- [ ] `uv run python -m scripts.check_boundaries` 0 违规；
- [ ] `uv run python -m scripts.verify --skip-pytest` PASS；
- [ ] 模块 `README.md` 写了「做什么 / 不做什么 / 对外服务表」。