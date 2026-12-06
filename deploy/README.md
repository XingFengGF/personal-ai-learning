# 部署模板：占位符说明

`deploy/` 和部分历史文档里使用了占位符，**部署前必须替换为你自己的值**。这些占位符是脱敏后的结果——原始仓库曾包含一台个人树莓派的真实内网地址、SSH 用户与密钥名，公开版本已全部替换。

## 占位符映射表

| 占位符 | 含义 | 示例替换值 | 出现在 |
|---|---|---|---|
| `<PI_HOST>` | 部署主机地址（内网 IP 或域名） | `192.0.2.10`（文档示例地址）或 `pi.local` | `docs/`、`deploy/scripts/`、nginx 配置注释 |
| `<DEPLOY_USER>` | 服务器上运行服务的系统用户 | `personalai` | systemd unit、部署脚本注释、审计文档 |
| `<SSH_KEY_NAME>` | 用于登录部署主机的 SSH 私钥文件名 | `id_ed25519` | 历史审计文档里的 SSH 命令示例 |
| `<DEPLOY_DIR>` | 项目在服务器上的根目录 | `/srv/your-app` | systemd unit、nginx 配置、部署脚本 |

## 替换方法

systemd unit 与 nginx 配置里的 `<DEPLOY_DIR>` 可以用一条命令批量替换：

```bash
# 把 <DEPLOY_DIR> 换成你的实际部署目录
DEPLOY_DIR=/srv/your-app
sed -i "s|<DEPLOY_DIR>|$DEPLOY_DIR|g" deploy/systemd/*.service deploy/nginx/*.conf
```

`<PI_HOST>` / `<DEPLOY_USER>` / `<SSH_KEY_NAME>` 主要出现在**历史文档的叙述文字**里（不是可执行配置），按需全局替换即可：

```bash
sed -i "s|<PI_HOST>|192.0.2.10|g; s|<DEPLOY_USER>|personalai|g; s|<SSH_KEY_NAME>|id_ed25519|g" docs/*.md docs/**/*.md
```

> 提示：这些占位符不影响本地开发与测试，只有真正部署到服务器时才需要替换。

## 一个重要的诚实提醒

`docs/` 下的历史审计与"已上线/已验收"文档（`FINAL_STATUS.md`、`VERIFICATION.md`、`audits/` 等）记录的是**作者个人服务器在某个历史时间点的状态**，其中部分结论与当前代码并不一致（例如模块数、迁移版本、前端产物哈希）。它们应当作为**开发过程档案**阅读，不要当作当前部署的验收依据。真正的当前状态以 `docs/QUICKSTART.md` 和代码本身为准。
