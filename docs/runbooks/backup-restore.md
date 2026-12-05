# 备份与恢复 Runbook（P0-14 / 项目书 16.4）

> 适用对象：单机/small 部署（systemd + `deploy/systemd/personal-ai-backup.*`）。
> 目标：**RPO ≤ 24h、RTO ≤ 30min**（演练口径见 §5）。
> 本文所有命令都在服务器上、以 `personal-ai` 用户、在 `/opt/personal-ai-learning/backend` 下执行。

## 1. 备份是怎么做的

| 项 | 实现 | 位置 |
|---|---|---|
| 快照方式 | SQLite：`VACUUM INTO`（一致性快照，不停写）；老版本 SQLite 回落 `cp` 并在结果里标 `method=copy` | `backend/scripts/backup.py` |
| 生产 PG | `pg_dump -Fc`（`*.dump`），校验用 `pg_restore --list` | 同上 |
| 校验 | 打开快照跑 `PRAGMA integrity_check`（必须 `ok`）+ 文件大小 > 0 | 同上 |
| 保留 | 默认保留最新 **14 份**（两周日备），按 mtime 轮转；刚生成的那份永不被删 | `rotate()` |
| 定时 | `personal-ai-backup.timer`：每天 03:00 + 5min 随机抖动 + `Persistent=true`（停机补跑） | `deploy/systemd/` |
| 状态 | `<APP_BACKUP_DIR>/.last_backup.json`：`last_success_at_epoch` / `kept` / `size_bytes` | 供 `/metrics` 读取 |
| 指标 | `platform_backup_last_success_timestamp_seconds`、`platform_backup_kept_files` | `GET /api/v1/platform/metrics` |

安装（一次性）：

```bash
sudo install -m 0644 deploy/systemd/personal-ai-backup.service deploy/systemd/personal-ai-backup.timer \
  /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now personal-ai-backup.timer
systemctl list-timers personal-ai-backup.timer     # 记住 NEXT 时间
```

手工备份 / 查看 / 校验：

```bash
cd /opt/personal-ai-learning/backend
sudo -u personal-ai .venv/bin/python -m scripts.backup run            # 生成一份
sudo -u personal-ai .venv/bin/python -m scripts.backup run --keep 21  # 临时改保留数
sudo -u personal-ai .venv/bin/python -m scripts.backup list           # 最新在前
sudo -u personal-ai .venv/bin/python -m scripts.backup verify backups/learning-20261205T030000Z.db

# 交付增强（可选；不带这两个参数时行为与以前完全一致）
sudo -u personal-ai .venv/bin/python -m scripts.backup run --encrypt
sudo -u personal-ai .venv/bin/python -m scripts.backup run --target-dir /mnt/offsite
sudo -u personal-ai .venv/bin/python -m scripts.backup run --encrypt --target-dir /mnt/offsite
```

输出解读：`backup ok: <path>` + `method/size/integrity/kept/removed`；带 `--encrypt` 时多一行
`encrypted=<路径> (age|gpg)`，带 `--target-dir` 时每份复制各一行 `copied=<路径>`。任何失败都会
`backup failed: ...` 且 **exit 1**（systemd 记 failed，`systemctl --failed` 可见）。

## 2. 备份目录与异地

默认 `backend/backups/`（`APP_BACKUP_DIR` 可改；线上 systemd 固定为
`/opt/personal-ai-learning/backups`）。**本地备份不等于灾备**：同一块盘坏掉时，库和备份一起没。

### 2.1 `--encrypt`：产出加密副本（`.age` / `.gpg`）

```bash
# 首选 age（收件人是公钥，私钥留在离线介质/运维机上）
export APP_BACKUP_AGE_RECIPIENT='age1...'          # 与 --age-recipient 等价，二选一
sudo -u personal-ai .venv/bin/python -m scripts.backup run --encrypt

# 没有 age（或没配置收件人）时自动退回 gpg 对称加密（AES256）
export APP_BACKUP_PASSPHRASE='...'                 # 必填；口令只从环境变量读
sudo -u personal-ai .venv/bin/python -m scripts.backup run --encrypt
```

| 项 | 规则 |
|---|---|
| 工具选择 | 有 `age` 且配置了收件人 → `age -r`；否则 → `gpg --symmetric --cipher-algo AES256` |
| 口令/密钥来源 | gpg 口令读 `APP_BACKUP_PASSPHRASE`，**只经 stdin 传给 gpg**，不进程参数、不日志；age 只用到公钥 |
| 产物 | `<快照>.age` 或 `<快照>.gpg`，与快照同目录 |
| 明文 | **保留**：它是 `restore` 的读取源；密文才是可以离开主机的交付物 |
| 轮转 | 快照被轮转删除时，其 `.age`/`.gpg` 一起删除（避免每天多一份永久累积） |
| 校验 | 密文非空 + 退出码 0 才算成功；建议每月抽一份 `age -d` / `gpg -d` 解密后 `verify` |

> 口令/私钥**绝不入库**：`.gitignore` 已忽略 `*.age`，`.env` 本身也在忽略列表。
> 别把 `APP_BACKUP_PASSPHRASE` 写进 systemd unit（unit 会进仓库）；放在
> `/opt/personal-ai-learning/.env` 或独立的 `EnvironmentFile=` 里。

### 2.2 `--target-dir`：往第二个位置复制一份

```bash
# 例：外挂盘/U 盘/已挂载的异地卷
sudo -u personal-ai .venv/bin/python -m scripts.backup run --target-dir /mnt/offsite/pal-backups
```

`--target-dir` 只做「复制」，**从不删除目标目录里的旧文件**、也不改源文件；
目标目录不存在会自动建。`--encrypt --target-dir` 组合时，明文与密文各复制一份过去
（如果只允许密文出主机，请把目标目录放在受控介质上，并在同步工具侧排除 `*.db`）。
如果 `--target-dir` 与 `--backup-dir` 指向同一目录，脚本会跳过复制（幂等，不报错）。

> systemd 定时任务当前**不带**这两个参数；要启用异地，请在
> `personal-ai-backup.service` 的 `ExecStart` 追加，并在变更单里记一条。

### 2.3 仍然要做的三件事

1. 每天把目录同步到异地（对象存储/另一台机器），例如
   `rclone sync /opt/personal-ai-learning/backups remote:pal-backups/$(date +%F)`；
2. 异地保留策略与本地独立（不要只保留 14 份本地+同样的 14 份异地）；
3. 每月抽一份异地副本做一次 `verify`（解密的先解密），确认不是「几百个 8KB 空壳」。

## 3. 恢复步骤（生产，逐条照做）

```bash
# 0) 先记录现状，避免恢复后无法回退
cd /opt/personal-ai-learning/backend
sudo -u personal-ai .venv/bin/python -m scripts.backup verify backups/<选定的快照>.db
date -u +%FT%TZ      # 记在变更单里

# 1) 停写：backend + worker（只停 backend 不够，worker 会继续写）
sudo systemctl stop personal-ai-backend personal-ai-worker
sudo systemctl status personal-ai-backend personal-ai-worker --no-pager   # 确认 inactive

# 2) dry-run：脚本只校验 + 打印计划，不动文件（演练必做）
sudo -u personal-ai .venv/bin/python -m scripts.backup restore \
  --from backups/<快照>.db --to <APP_DATABASE_URL 指向的文件> --dry-run

# 3) 真正恢复（脚本会先留 <target>.pre-restore-<UTC> 安全副本）
sudo -u personal-ai .venv/bin/python -m scripts.backup restore \
  --from backups/<快照>.db --to <数据库文件> --no-dry-run

# 4) 冒烟
curl -fsS http://127.0.0.1:8000/api/v1/health            # status=ok
curl -fsS -H "Authorization: Bearer <admin-token>" \
  http://127.0.0.1:8000/api/v1/platform/metrics | grep -E 'platform_db_up|platform_backup_last_success'

# 5) 起服务
sudo systemctl start personal-ai-backend personal-ai-worker
sudo systemctl is-active personal-ai-backend personal-ai-worker
```

PostgreSQL 部署把第 3 步换成：

```bash
pg_restore --clean --if-exists --dbname="$APP_DATABASE_URL" backups/<快照>.dump
```

> `--no-dry-run` 只允许在已停写、且已确认 dry-run 计划无误的情况下使用。

## 4. 回滚一次恢复（恢复本身出错时）

```bash
sudo systemctl stop personal-ai-backend personal-ai-worker
sudo -u personal-ai .venv/bin/python -m scripts.backup restore \
  --from "<数据库文件>.pre-restore-<UTC>" --to "<数据库文件>" --no-dry-run
sudo systemctl start personal-ai-backend personal-ai-worker
```

## 5. RTO 演练（每季度一次，记录在 `docs/runbooks/backup-restore-drill.md`）

> 本项目当前未执行真实演练（见 `docs/VERIFICATION.md` 的 ⚠️ 项）；下面是**可复核**的脚本化流程，
> 演练者在自己的机器/服务器上执行并把耗时填进记录表。

| # | 步骤 | 期望 | 记录 |
|---|---|---|---|
| 1 | 用 `scripts.backup run` 生成一份基于当前库的快照 | exit 0、`integrity=ok` | 开始时间 T0 |
| 2 | 在临时目录建一个空库文件，`restore --dry-run` 打印计划 | `written=false`、6 条步骤 | T1 |
| 3 | `restore --no-dry-run` 到临时库文件 | `written=true`、目标文件可 `integrity_check` | T2 |
| 4 | 用临时库起一次只读冒烟（`APP_DATABASE_URL` 指向它，`uvicorn` 起在 18000 端口） | `/api/v1/health` 返回 `status=ok` | T3 |
| 5 | 抽样校验：`sqlite3 <临时库> "select count(*) from attempt_events"` 与生产同量级 | 行数差 ≤ 备份时点后的新增 | T4 |

**RTO = T4 - T0**，要求 ≤ 30min。失败时记录卡在哪个步骤、为什么（允许失败，不允许无记录）。

## 6. 常见问题

| 现象 | 处理 |
|---|---|
| `backup failed: 数据库文件不存在` | `APP_DATABASE_URL` 与实际文件不一致；先 `echo $APP_DATABASE_URL` 核对 |
| `integrity_check 未通过` | 快照损坏，换上一份；同时检查磁盘 `dmesg \| tail`（坏盘会连续产出坏快照） |
| `kept` 一直是 1 | 同秒内重复运行，文件名带 `-1/-2` 后缀；`list` 看是否同秒多份属正常 |
| systemd `--failed` 出现 backup | `journalctl -u personal-ai-backup -n 100`；旧快照仍在，先按 §3 恢复再查根因 |
| 恢复后 `/metrics` 显示 `platform_db_up 0` | 目标路径写错（恢复到了另一个文件）或权限不对；`ls -l` 看 owner 是否 `personal-ai` |
| `backup failed: --encrypt 需要 age 或 gpg` | 主机没装加密工具：`sudo apt install age`（首选）或 `sudo apt install gnupg`，或去掉 `--encrypt` |
| `backup failed: --encrypt 走 gpg 对称加密时需要环境变量 APP_BACKUP_PASSPHRASE` | 口令没进环境：`export APP_BACKUP_PASSPHRASE=...` 后再跑；systemd 场景写进 `EnvironmentFile`，**不要**写进 unit 文件（会入库） |
| 目标目录同名文件已存在 | `--target-dir` 按文件名覆盖（`shutil.copy2`），这是刻意的：同一 UTC 时间戳重复跑不该产生 `-1` 变体；要保留多份就换目标目录 |
| 只看到 `.db` 没看到 `.age`/`.gpg` | 检查 `--encrypt` 是否漏了；注意 `--json` 输出里 `encrypted` 字段只在启用时出现 |