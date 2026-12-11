# 树莓派 / 单机 Linux 部署手册（V1）

> 适用范围：单台 Linux 主机（树莓派 4/5、x86 小主机均可）用 systemd 跑后端 API
> 与 ingestion 解析 worker。容器部署见根目录 `docker-compose.yml`，本文不重复。
>
> **状态（2026-12-11 已升级上线）**：PR#1 合并版（commit `fbb971f`，**192 modules** / head `017_tutor_retest_pending` / 82 表 / 17 个后端模块）已在一台树莓派（`<PI_HOST>`）上完成增量部署并通过冒烟——
> 前端 `<PI_HOST>:8084`（`index-CsHo2_o-.js` 675.01 kB）、后端 `127.0.0.1:8000`、`personal-ai-worker`（`--with-services`）均为 active；
> `/health` 200 `status=ok`、`/api/v1/_meta/modules` 17 个模块全部 loaded+started、备份 timer active，`deploy/scripts/smoke.sh` **4/4 PASS**。
> 回滚锚点见 §5/§6；核对该版本仍用 §0 的「五件套」。

## 0. 当前部署状态（实测锚点，2026-12-11）

| 项 | 当前值 | 核对命令 |
|---|---|---|
| 前端静态站点 | `http://<PI_HOST>:8084`（**本版 `192 modules` 已上线**，JS 675.01 kB / CSS 91.43 kB） | `curl -sI http://<PI_HOST>:8084` |
| 后端 API | `http://127.0.0.1:8000`（uvicorn + systemd，**只监听回环**，由 nginx 反代） | `ss -tlnp \| grep :8000` |
| worker | `personal-ai-worker.service` **active**（`--interval 30 --with-services`） | `systemctl is-active personal-ai-worker` |
| 备份 timer | `personal-ai-backup.timer`（每日 03:00 + 5min 抖动，保留 14 份；**已 active**，最近一次 SUCCESS） | `systemctl list-timers personal-ai-backup.timer --no-pager` |
| 数据库 | 线上为 SQLite `data/app.db`（**未切 PG**） | `ls -l <DEPLOY_DIR>/data/app.db` |
| 迁移 head | `017_tutor_retest_pending`（唯一 head；**82 张表**） | `.venv/bin/python -m alembic heads` |
| DB 备份锚点 | 本版升级前 `data/app.db.bak-20261211105249`；上一版 `data/app.db.bak-20261211054521` | `ls -l <DEPLOY_DIR>/data/app.db.bak-* \| tail -4` |
| 旧前端锚点 | 本版升级前 `frontend/dist.old-20261211105249`；上一版 `frontend/dist.old-20261209165500` | `ls -ld <DEPLOY_DIR>/frontend/dist.old-*` |

**当前版本五件套**（判「线上是不是这一版」就看这五行）：后端 `8000` 可 `/health` →
前端 `8084` 是 **`192 modules`** 构建产物（`index-CsHo2_o-.js`）→ worker `active` 且日志在推进 `parse_tasks` →
迁移头 **`017_tutor_retest_pending`**（82 表）→ 备份 timer 已 `active` 且 `/metrics` 有
`platform_backup_last_success_timestamp_seconds`。五项任一不符，说明线上不是本轮版本。

> 口径提醒：「已上线」只代表进程在跑、接口能通、迁移已到 head；
> **16.1/16.2/16.4/16.5 的真实数据指标仍未验收**，两者不要混为一谈。

### 0.1 系统加固（2026-12-05 夜，已生效）

| 项 | 值 | 核对命令 |
|---|---|---|
| 数据库权限 | `data/app.db` = `600`、`.env` = `600` | `ls -l data/app.db .env` |
| systemd UMask | backend / worker 均 `UMask=0077` | `grep UMask /etc/systemd/system/personal-ai-*.service` |
| 后端监听 | 仅 `127.0.0.1:8000` | `ss -tlnp \| grep :8000` |
| 登录限流 | 邮箱 5 次/15min 锁 15min；IP 20 次/15min | 连错 6 次应得 `429` + `Retry-After` |
| 注册闸门 | `auth.registration_enabled` / `require_admin_activation` | 平台配置接口或 `defaults.json` 的 `auth` 段 |
| CORS | 默认 `[]`；prod 禁 `*` | `grep APP_CORS_ORIGINS .env` |
| 部署/回滚/冒烟 | `deploy/scripts/*.sh`（Pi 上 `chmod +x`） | `bash deploy/scripts/smoke.sh` |

| 备份单元用户 | `User=<DEPLOY_USER>` / `Group=post`、`backups/` 为 `<DEPLOY_USER>:<DEPLOY_USER> 700`、unit `UMask=0077` | `systemctl cat personal-ai-backup.service \| grep User` |
| 恢复演练 | 备份 `--no-dry-run` 恢复到临时路径：`integrity=ok`、82 表、约 0.2s | `python -m scripts.backup restore --from … --to /tmp/x.db --no-dry-run` |

> **迁移必须显式指定库**：`.env` 在仓库根，而 alembic 默认读 CWD，直接在 `backend/` 下跑 `alembic upgrade head` 会新建 `backend/dev.db`。正确做法：
> ```bash
> cd <DEPLOY_DIR>/backend
> export APP_DATABASE_URL="sqlite+aiosqlite:///<DEPLOY_DIR>/data/app.db"
> .venv/bin/python -m alembic current && .venv/bin/python -m alembic upgrade head
> ```

---

## 1. 目录与账号假设

| 用途 | 路径 |
|---|---|
| 代码根 | `<DEPLOY_DIR>` |
| 后端工作目录 | `<DEPLOY_DIR>/backend` |
| Python venv | `<DEPLOY_DIR>/backend/.venv` |
| 环境变量文件 | `<DEPLOY_DIR>/.env`（`chmod 600`） |
| unit 文件 | `deploy/systemd/personal-ai-worker.service`、`deploy/systemd/personal-ai-backend.service` |

```bash
sudo useradd --system --create-home --shell /usr/sbin/nologin personal-ai
sudo mkdir -p <DEPLOY_DIR>
sudo chown -R personal-ai:personal-ai <DEPLOY_DIR>
```

## 2. 安装依赖与迁移

```bash
cd <DEPLOY_DIR>/backend
sudo -u personal-ai python3 -m venv .venv
sudo -u personal-ai .venv/bin/python -m pip install --upgrade pip
sudo -u personal-ai .venv/bin/python -m pip install -e .

# .env 由部署者提供（参考仓库根 .env.example，全部后端变量以 APP_ 开头）
install -m 600 <DEPLOY_DIR>/.env.example <DEPLOY_DIR>/.env
sudo -u personal-ai .venv/bin/python -m alembic upgrade head    # → 017_tutor_retest_pending（82 表）

# 部署前自检：架构边界（含迁移写作用域门禁 + 6 条附录 D 规则）+ 许可证门禁
sudo -u personal-ai .venv/bin/python -m scripts.check_boundaries
sudo -u personal-ai .venv/bin/python -m scripts.license_check
```

生产 `.env` 至少确认：

```dotenv
APP_ENV=prod
APP_DATABASE_URL=postgresql+asyncpg://app:app@127.0.0.1:5432/learning
APP_REDIS_URL=redis://127.0.0.1:6379/0
APP_JWT_SECRET=<openssl rand -hex 32>
APP_DEV_AUTH_ENABLED=false
```

> 上面是 **PG 目标形态**的示例。树莓派这次上线实际用的是 SQLite
> （`APP_DATABASE_URL=sqlite+aiosqlite:////opt/personal-ai-learning/data/app.db`，库文件 `data/app.db`，
> 备份名 `data/app.db.bak-20261211105249`）。切 PG 前不要删 SQLite 库；切换时按
> [`VERIFICATION.md`](VERIFICATION.md) §6.3 的 PG 加固步骤另起一次验证。
>
> 注意库**不在** `backend/app.db`：`backend/app.db` 是 0 字节的历史残留，
> 备份/迁移/回滚一律指向 `data/app.db`，否则操作的是空库。

### 2.1 备份 timer（Wave2 新增，P0-14）

> 备份脚本与 timer 在本版交付：`scripts/backup.py` + `deploy/systemd/personal-ai-backup.{service,timer}`。
> 口径：SQLite `VACUUM INTO` 一致性快照 → `PRAGMA integrity_check` → 保留最新 **14 份**（两周日备）→
> 写 `.last_backup.json` 供 `/metrics` 读取；每日 **03:00 + 5min 随机抖动**，`Persistent=true`（停机补跑）。
> 详细运维口径见 [`runbooks/backup-restore.md`](runbooks/backup-restore.md)。

```bash
cd <DEPLOY_DIR>
sudo cp deploy/systemd/personal-ai-backup.service deploy/systemd/personal-ai-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now personal-ai-backup.timer

# 立即做一次并核对
sudo systemctl start personal-ai-backup.service
systemctl status personal-ai-backup.service --no-pager
systemctl list-timers personal-ai-backup.timer --no-pager
sudo -u personal-ai backend/.venv/bin/python -m scripts.backup list
```

> 备份目录与状态文件由 unit 的 `Environment=` 固定为
> `<DEPLOY_DIR>/backend/backups`；换路径要同时改 unit 与 `.env`。
> 恢复演练用 `scripts.backup restore --from <快照> --to <目标> --dry-run` 先看计划，
> 不要在不停服务的情况下直接覆盖线上库（步骤见 runbook §5）。
> 备份失败会让 unit 记 `failed`，`systemctl --failed` 与 `/metrics` 的
> `platform_backup_last_success_timestamp_seconds` 都能发现。

## 3. 安装并启动 worker（项目书 7.2「worker 常驻」）— **已启用**

> 当前状态：树莓派上 `personal-ai-worker.service` 已 `enable --now`，`systemctl is-active` 返回
> `active`，journal 每 30s 一轮推进 `parse_tasks`。线上 unit 的 `User=` 是 `post`
> （部署机实际账号）——仓库里的参考副本仍写 `User=personal-ai`，安装时按机器账号改，
> 不要把这个一次性账号值回写进仓库。核对：

```bash
systemctl cat personal-ai-worker | grep -E '^(User|Group|ExecStart)='
systemctl is-active personal-ai-worker
```

`deploy/systemd/personal-ai-worker.service` 的执行命令是（**必须带 `--with-services`**，否则 interval 路径只 `build_runtime()`，PII 脱敏 / LLM / 待确认队列都不会装配）：

```
<DEPLOY_DIR>/backend/.venv/bin/python -m app.modules.ingestion.worker --interval 30 --with-services
```

安装步骤：

```bash
sudo cp deploy/systemd/personal-ai-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now personal-ai-worker.service

# 状态与日志
systemctl status personal-ai-worker.service --no-pager
journalctl -u personal-ai-worker.service -f
```

每轮 worker 会向 stdout 打一行 JSON（含 `round` / 处理条数）。确认“常驻在跑”：

```bash
journalctl -u personal-ai-worker.service -n 5 --no-pager
```

停止 / 重启：

```bash
sudo systemctl stop personal-ai-worker.service
sudo systemctl restart personal-ai-worker.service
```

> worker 只读数据库状态推进 `parse_tasks`，进程可随时重启；不要在同一台机器
> 起多个 worker 竞争同一批任务（V1 依靠数据库状态与幂等兜底，但没必要）。
> `--once` 用于一次性验收：`.venv/bin/python -m app.modules.ingestion.worker --once`。

## 4. 安装 API 服务 — **已启用**

> 当前状态：树莓派上 `personal-ai-backend.service` 已启用并监听 `127.0.0.1:8000`，
> `ExecStartPre` 的 `check_boundaries`（234 文件 / 0 违规）通过后才起 uvicorn。

`deploy/systemd/personal-ai-backend.service` 是参考 unit：它用 venv 内的 `uvicorn`
监听 `127.0.0.1:8000`，并在 `ExecStartPre` 跑一次 `scripts.check_boundaries`，
启动失败即拒绝上线。**迁移不在 unit 里跑**（避免多 worker 竞争 revision），
统一用第 2 节的 `alembic upgrade head`。

```bash
sudo cp deploy/systemd/personal-ai-backend.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now personal-ai-backend.service

systemctl status personal-ai-backend.service --no-pager
journalctl -u personal-ai-backend.service -f
```

若用 nginx/caddy 反代，把上游指向 `http://127.0.0.1:8000`，并保留
`X-Request-Id` 响应头（排障用）。

## 5. 升级流程（先留锚点，再升级）

每次升级前留三个锚点（本版 2026-12-11 用的是 stamp `20261211105249`）：
`data/app.db.bak-<STAMP>`（DB）、`frontend/dist.old-<STAMP>`（旧前端产物）、
`backend.bak-<STAMP>.tar.gz`（旧后端代码）。把 STAMP 记到变更记录里，回滚要用它。

> ⚠️ 实测：树莓派上的 `<DEPLOY_DIR>` **不是 git 工作区**（没有 `.git`），
> 升级走「本机打包 → scp 上传 → 远端解压」，不要照搬 `git pull`。
> 前端也**不在 Pi 上构建**（Pi 上没有 pnpm），在开发机 `pnpm run build` 后只上传 `dist`。

```bash
# ① 在树莓派上留锚点
cd /opt/personal-ai-learning
STAMP=$(date -u +%Y%m%d%H%M%S)
tar --exclude=backend/.venv --exclude=backend/backups --exclude=__pycache__ --exclude='*.pyc' \
    -czf "backend.bak-$STAMP.tar.gz" backend
cp -a frontend/dist "frontend/dist.old-$STAMP"
backend/.venv/bin/python - "data/app.db" "data/app.db.bak-$STAMP" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("VACUUM INTO ?", (sys.argv[2],)); c.close()
PY
echo "$STAMP" > /tmp/pal_upgrade_stamp
```

```bash
# ② 在开发机打包并上传（backend 必须排除 .venv / app.db / backups / __pycache__）
tar -czf backend.tar.gz -C <repo> --exclude 'backend/.venv' --exclude 'backend/app.db' \
    --exclude 'backend/backups' --exclude '*/__pycache__' backend
tar -czf dist.tar.gz -C <repo>/frontend/dist .
scp backend.tar.gz dist.tar.gz post@<PI_HOST>:/opt/personal-ai-learning/
```

```bash
# ③ 在树莓派上替换 + 迁移 + 重启 + 冒烟
cd /opt/personal-ai-learning
tar -xzf backend.tar.gz && rm -f backend.tar.gz
rm -rf frontend/dist && mkdir frontend/dist && tar -xzf dist.tar.gz -C frontend/dist && rm -f dist.tar.gz

cd backend
export APP_DATABASE_URL="sqlite+aiosqlite:////opt/personal-ai-learning/data/app.db"
.venv/bin/python -m alembic current
.venv/bin/python -m alembic upgrade head      # → 017_tutor_retest_pending（82 表）
cd ..

sudo systemctl restart personal-ai-backend.service personal-ai-worker.service
bash deploy/scripts/smoke.sh                  # 期望 4/4 PASS
```

> 替换后先确认 `frontend/dist/assets` 的哈希和开发机构建产物一致，
> 再确认 `.venv` 没被覆盖（tar 已排除，`backend/.venv/bin/python` 仍是符号链接）。

> ⚠️ **历史迁移前置**（`005` 时代）：`005` 把 `strategy_experiments.space_id` 转 NOT NULL。
> 若线上库仍是 V3 占位期一路升上来的、表里有 `space_id IS NULL` 的行，那次 `upgrade head` 会失败，
> 需先 `UPDATE strategy_experiments SET space_id = ... WHERE space_id IS NULL`。
> 线上库已到 `017`，这条只在重放老库时才有意义。

### 5.1 升级后核对清单（五件套 + 新页面/API）

先按 §0「五件套」逐条核对：`/health` → 8084 是 `192 modules` → worker `active` →
`alembic heads` = `017_tutor_retest_pending` → 备份 timer `active`。

| 类型 | 验证项 | 命令 / 期望 |
|---|---|---|
| 迁移 | 表数与 head | `alembic heads` → `017_tutor_retest_pending`；`sqlite3 data/app.db "select count(*) from sqlite_master where type='table'"` → 82 |
| 模块 | 17 个模块全加载 | `curl -s http://127.0.0.1:8000/api/v1/_meta/modules` → `loaded`/`started` 全 true |
| 新页面 | assessment / graph / projects | 浏览器打开 `/assessment`、`/graph`、`/projects`；`curl -sI http://<PI_HOST>:8084` 返回 200 |
| 空间策略 | `/settings` | 能读/存 space 策略（导师上限、解析策略），保存后刷新仍在 |
| 测评 API | `/api/v1/assessment` | `GET` 列表 200；`POST /assessment` 建卷 → `/start` → `/answer` → `/submit` → `/report` 全链路无 5xx |
| 项目/记忆/实验 | `/projects`、`/memory/facts`、`/experiments` | 各 `GET` 列表 200（需 space token） |
| 错题与练习 | `/questions/wrongbook/stats`、`/planning/due`、`/planning/selection/next` | 各 200；错题统计返回 `days` 口径 |
| 负荷保护 | `/planning/load/status`、`/planning/tasks/{id}/renegotiate` | 200；再协商返回 3 选项之一 |
| 检索/图谱 | `/knowledge/graph/tree`、`/ingestion/retrieval/search` | 200；检索写 `retrieval_metrics` |
| 编排 | `POST /platform/workflows/{id}/resume` | 对 paused workflow 幂等重放已完成步（无 paused 时返回结构化错误而非 500） |
| 观测/对账 | `/platform/metrics`、`/platform/cost/reconcile` | 指标含 `platform_http_requests_total` 与 `platform_backup_*`；对账 200 且报 `unpriced_calls` |
| 备份 | 快照与状态 | `scripts.backup list` 有当日快照；`systemctl list-timers personal-ai-backup.timer` 有下次触发 |

> 上述命令里的写操作请用**测试 space** 或管理员 token；`/platform/*` 需要 admin，
> 不要拿线上学生数据做演练。浏览器核对只算「能打开、不报错」，**不等于 E2E 验收**。

## 6. 回滚（代码 / 迁移 / 数据三层，别只回代码）

| 层 | 锚点（2026-12-11 升级，stamp `20261211105249`） |
|---|---|
| 数据（SQLite） | 升级前新建的 `data/app.db.bak-<STAMP>`；上一版 `data/app.db.bak-20261211054521` |
| 前端产物 | 升级前新建的 `frontend/dist.old-<STAMP>`；上一版 `frontend/dist.old-20261209165500`（`index-CLWH44Gj.js`） |
| 代码 | 升级前新建的 `backend.bak-<STAMP>.tar.gz`；上一版 `backend.bak-20261211054521.tar.gz` |
| 迁移 | 从 `017_tutor_retest_pending` 回退到 `016_merge_memory_cognitive`（会丢 `tutor_sessions.retest_pending` 列） |
| 备份 timer | 若本版首次安装，回滚时 `systemctl disable --now personal-ai-backup.timer`（可选，不回滚也不影响旧版运行） |

```bash
sudo systemctl stop personal-ai-backend.service personal-ai-worker.service
cd <DEPLOY_DIR>
tar -xzf "backend.bak-<STAMP>.tar.gz"                 # 代码回滚（Pi 无 git 工作区）
backend/.venv/bin/python -m alembic -c backend/alembic.ini downgrade -1   # 可选：迁移回退一步
sudo systemctl start personal-ai-backend.service personal-ai-worker.service
```

> ⚠️ 迁移 `downgrade()` 普遍有损失：`017` 会删 `tutor_sessions.retest_pending` 列；
> `005` 会**删掉 11 张新表、6 个新列**并回退 `strategy_experiments`（assessment / projects / memory /
> experiments 的业务数据、变式题、检索指标、问责事件、图谱链接都会丢）；`004` 还会删诊断四表与时间账本列。
> 只是想回到升级前可运行版本时，**优先「恢复 DB 备份 + 回前端产物 + 回代码 tar」而不是跑 `downgrade`**：

```bash
STAMP=$(cat /tmp/pal_upgrade_stamp)   # 升级时记下的锚点
sudo systemctl stop personal-ai-backend.service personal-ai-worker.service

# 数据回滚（会覆盖线上库，先把当前坏库另存）
cd <DEPLOY_DIR>
tar -xzf "backend.bak-$STAMP.tar.gz"                  # 代码回滚（Pi 无 git 工作区）
cp -a data/app.db "data/app.db.rollback-$(date +%Y%m%d%H%M)"
cp -a "data/app.db.bak-$STAMP" data/app.db
chmod 600 data/app.db

# 前端产物回滚
mv frontend/dist "frontend/dist.failed-$(date +%Y%m%d%H%M)"
cp -a "frontend/dist.old-$STAMP" frontend/dist

sudo systemctl start personal-ai-backend.service personal-ai-worker.service
```

> 回滚后按 §0 把「五件套」核对回旧版：`dist.old-20261211105249` 对应 **192 modules** / `index-CsHo2_o-.js`，
> 更早的 `dist.old-20261209165500` 是上一版产物；并确认 `/metrics` 不再报新表相关查询错误。