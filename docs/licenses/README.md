# 许可证归档与门禁（docs/licenses）

> 对应项目书 **13.1 A 类：认知诊断与知识追踪**、**13.3 FSRS 三子项目**、
> **17.2 许可证 / 条款 / 法律**。目标：任何直接依赖进仓库前，许可证结论可查、
> 原文可归档、CI 可拒绝。
>
> 本目录**只登记许可证事实与出处，不复制业务代码**；本机离线，不联网抓取
> LICENSE，缺失的一律标 `TODO`，不凭印象补文本、不把 `UNKNOWN` 改成"通过"。

## 1. 文件分工

| 文件 | 角色 | 谁改 |
|---|---|---|
| `allowlist.json` | 白名单（deny-by-default）+ GPL 家族显式拒绝 | 人工评审后改 |
| `inventory.json` | **唯一事实来源**：包名、版本、许可证、来源、状态、原文获取方式 | 人工登记 |
| `inventory.md` | 由 `inventory.json` 渲染的阅读版 | **不要手改**，跑 `--render-md` |
| `README.md` | 归档规则与本文件 | 人工维护 |
| `pypi/`、`npm/` | LICENSE 原文归档（当前尚未创建，见 §5 TODO） | 人工归档 |

## 2. 门禁怎么跑

```bash
cd backend

# 默认：检查 backend/pyproject.toml（含 dependency-groups）与 frontend/package.json
uv run python -m scripts.license_check
uv run python -m scripts.license_check --json      # CI 消费用的结构化报告

# 可选离线依赖（requirements-eval / requirements-offline）：生产不安装，默认不查
uv run python -m scripts.license_check --include-optional

# 改完 inventory.json 后重新生成 inventory.md（不要手改 md）
uv run python -m scripts.license_check --render-md
```

判定规则（全部离线、无网络请求）：

1. 依赖名做规范化：PyPI 按 PEP 503（`_` / `.` / `-` 等价、小写），npm 的
   `@scope/name` 只小写。
2. 在 `inventory.json` 里查不到 → `unregistered`，退出码 1。
3. 查到但许可证是 `UNKNOWN` / 空 → `unknown-license`，退出码 1（**不允许**
   为了让 CI 变绿而填一个没核对过的名字）。
4. GPL-2.0 / GPL-3.0 / AGPL-3.0 / LGPL-3.0 → `denied-license`，退出码 1。
5. 其余不在 `allowed` 里的许可证 → `not-allowed`，退出码 1。
6. 许可证比较前统一标准化：大小写、`MIT License`、`Apache License, Version 2.0`、
   `BSD 3-Clause`、`PSF-2.0` / `Python-2.0` 等别名都映射到同一个 SPDX 名称。

`--include-optional` 当前**预期是红的**：`pyedmine`（EduKTM）的许可证结论在项目书
（标 Apache-2.0）与 `docs/integrations/offline_evaluation.md`（标"未核实"）之间冲突，
按 `UNKNOWN` 处理。归档原文并人工核实前，不得把它改成任何许可证。

## 3. 新增依赖的登记流程

1. 在 `inventory.json` 的 `packages` 里加一条，至少包含：

   ```json
   {
     "name": "example",
     "version": "1.2.3（取自 uv.lock / pnpm-lock.yaml）",
     "license": "MIT（SPDX 名称；没核实就写 UNKNOWN）",
     "source": "backend/pyproject.toml",
     "scope": "backend",
     "status": "已登记（原文待归档）",
     "archive": "TODO：从哪里取原文",
     "notes": "核对依据、双许可采用哪一个、注意事项"
   }
   ```

2. 跑 `uv run python -m scripts.license_check --render-md` 重新生成 `inventory.md`。
3. 跑 `uv run python -m scripts.license_check`，应为 PASS。
4. 把 LICENSE 原文按 §4 归档；归档完成后把 `status` 改成
   `已归档（<相对路径>）` 并更新 `archive`。
5. PR 描述里写清：许可证结论来源（官网 / PyPI 元数据 / 仓库 LICENSE）、
   核对日期、是否涉及传递依赖。

版本号优先读锁文件，不手写猜：

- Python：`backend/uv.lock`（`[[package]]` 的 `name` / `version`）；可选依赖不在
  `uv.lock` 里时记录 `requirements-*.txt` 的版本约束。
- 前端：`frontend/pnpm-lock.yaml` 的 `importers` 段（`version:` 是解析后的版本）。

## 4. LICENSE 原文归档规则

```
docs/licenses/
├── allowlist.json
├── inventory.json
├── inventory.md
├── README.md
├── pypi/
│   └── fastapi/
│       ├── LICENSE          # 上游原文，不改一个字
│       └── META.md          # 版本、commit/tag、获取日期、SHA256、采用的双许可
└── npm/
    └── @types__react/       # npm 作用域用 "__" 代替 "/"，避免目录歧义
        ├── LICENSE
        └── META.md
```

要求：

- **原文不改**：不删版权头、不重排版、不加自己的注释；文件名保留上游原名
  （`LICENSE` / `LICENSE.md` / `LICENSE.txt`），重名时用 `LICENSE.upstream`。
- **可追溯**：每个包一个 `META.md`，记录包名、版本、来源 URL、获取日期、
  commit/tag（git 依赖必须固定 tag）、文件 SHA256。
- **双许可**：记录本项目采用哪一个、依据是什么（例如 `MIT OR Apache-2.0` 选 MIT）。
- **不联网**：CI 与本地门禁都不下载原文；归档是人工动作。
- **禁止"只写结论"**：`inventory.json` 里的许可证结论必须能在 `META.md` /
  上游 LICENSE 找到对应；找不到就写 `UNKNOWN` 并让门禁红着。

取原文的位置（已安装/已拉依赖时最省事）：

- Python：`backend/.venv/Lib/site-packages/<dist>-<ver>.dist-info/licenses/`
  （旧版 wheel 在 `dist-info/` 根下的 `LICENSE*`）；没有 venv 时从 sdist/wheel
  解包取，或用 `uv cache dir` 找缓存。
- 前端：`frontend/node_modules/<name>/LICENSE*`（`pnpm install` 后已存在，例如
  `react/LICENSE`、`typescript/LICENSE.txt`）。
- 可选依赖：在**独立离线 venv** 里安装后取 `*.dist-info/licenses/`，不要污染
  `backend/.venv`；`torch` 只需归档 `LICENSE` 与 `NOTICE`，不要提交 wheel。
- git 依赖（如 `pyedmine @ git+...@v1.0.0`）：`git show v1.0.0:LICENSE` 归档，
  `META.md` 记录 commit hash。

## 5. 当前状态与待人工核实

- 直接依赖 **22 个**（后端 14 / 前端 8）已全部登记，许可证均在白名单内，
  默认门禁 PASS。
- 可选依赖 **8 个**已登记；其中 **`pyedmine` 为 `UNKNOWN`**，`--include-optional`
  会失败，这是**预期状态**。
- **所有 LICENSE 原文尚未归档**（本机离线、未联网抓取）。`inventory.md` 的
  "LICENSE 原文 / 获取方式"列逐条给了 `TODO` 与获取路径；补齐后按 §3 第 4 步更新状态。
- 待人工核实清单：`pyedmine`（结论冲突）+ 其余 29 条的原文归档与版本复核。

## 6. 白名单变更策略

- 默认只允许：MIT、MIT-0、BSD-2-Clause、BSD-3-Clause、Apache-2.0、ISC、PSF。
- GPL / AGPL / LGPL 一律拒绝（私有部署 + 闭源分发模式）。
- 要加白名单，必须在 PR 里给出：许可证全文要点、对分发方式的影响、替代方案评估。
  例外记录放 `docs/licenses/exceptions/<包名>.md`，并在 `allowlist.json` 的
  `notes` 里留一句索引。
- 改 `allowlist.json` 后必须同步 `backend/tests/kernel/test_license_gate.py`
  的别名/大小写用例，否则测试会失败。