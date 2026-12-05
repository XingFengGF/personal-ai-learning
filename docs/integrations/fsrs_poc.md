# FSRS 离线 PoC：映射、校准、基线与 V2 接入

> 对应项目书 **6.2.4（FSRS 升级路径，1082–1086）** 与 **13.3（FSRS 三子项目
> 许可证 / torch 隔离 / 门槛 / rating 映射，3002–3042）**。
>
> 结论先行：**V1 生产调度器不变**（固定间隔 + 先修抑制 + 容量账本），本目录
> 全部代码只做离线评估，**不写 `due_at`、不写库、不建表**。FSRS 能否进 V2，
> 取决于本文 §5 的验收口径能否在真实数据上通过。

---

## 1. 范围与硬边界

| 项 | 约定 | 证据 |
| --- | --- | --- |
| 生产调度 | 只有 `fixed_interval`；FSRS 不参与任何真实 `due_at` | `backend/app/modules/planning/scheduler.py` 未改动；`scheduler_poc.enabled` 仍 fail-closed |
| 数据方向 | 离线只**读** `attempt_events`（PostgreSQL 用 `\copy`，SQLite 用 `mode=ro`） | `backend/offline/fsrs/export.py` |
| 写库 | 一律不写；只产出 `fsrs_params.json` / `fsrs_calibration.csv` | `pipeline.py` / `params.py` |
| 重依赖 | `torch` / `fsrs` / `fsrs_optimizer` 只在 `backend/offline/**` 且**懒加载** | `optimizer.py`（`importlib`）、`tests/offline/test_fsrs_poc.py` |
| 生产镜像 | `uv sync --frozen --no-dev` 只读 `pyproject.toml` + `uv.lock`，两者都不含这些包；`.dockerignore` 排除 `offline/` 与 `requirements-*.txt`，镜像不再 COPY 离线代码/清单 | `backend/Dockerfile`、`backend/.dockerignore`、`isolation.scan_dependency_files` |
| 输出目录 | CLI 默认写系统临时目录的 `fsrs-poc-out/`，**不写源码树**；`backend/offline/fsrs/out/` 只保留 `.gitkeep` | `cli.default_out_dir()`、测试 `test_repo_out_dir_contains_only_gitkeep` |

代码结构：

```
backend/offline/fsrs/
  records.py      纯数据结构（AttemptRow / ReviewRecord / Observation），UTC 化
  rating.py       项目书 3030–3041 的 rating 映射（E1–E6 → 1–4）
  dataset.py      CSV/JSONL 载入、列别名、序列构造（排序 / 去重 / 会话合并）
  export.py       attempt_events → CSV（只读连接，绝不写库）
  builtin.py      纯 Python FSRS-4.5（17 参数状态机，无 numpy/torch）
  calibration.py  分箱校准曲线、ECE/MCE、log loss/Brier、单调性检查
  baseline.py     固定间隔基线（constant / interval_bucket，Laplace 平滑）
  optimizer.py    fsrs-optimizer 懒加载拟合 + 纯 Python 兜底拟合
  params.py       参数 JSON 结构、发布门校验、原子写
  pipeline.py     切分 → 拟合 → 校准 → 基线 → 判定 → 写 JSON/CSV
  isolation.py    AST 扫描 app/migrations/alembic/scripts（含动态导入）+ 依赖/镜像清单扫描
  cli.py          python -m offline.fsrs.cli
  out/            只放 .gitkeep；运行产物请用 --out 指到临时目录
backend/tests/offline/test_fsrs_poc.py   73 条回归测试（不依赖 fsrs/torch）
backend/requirements-offline.txt         离线 venv 专用依赖清单（生产禁用）
```

---

## 2. rating 映射表（项目书 3030–3041）

项目书原表（V1 保留方案）：

| FSRS rating | 本系统触发条件 |
| --- | --- |
| Again (1) | E1 独立答错 |
| Hard (2) | E2 提示后答对 / 耗时异常 |
| Good (3) | E1 独立答对（正常耗时） |
| Easy (4) | E4 延迟复测通过 或 E5 变式通过 |

实现补齐（`rating.decide_rating`，`reason` 与 `rating_table()` 逐字一致，并写进
参数 JSON 的 `rating_mapping`）：

| 证据 | 条件 | rating | reason |
| --- | --- | --- | --- |
| E1 | 答错 | 1 | `e1_independent_wrong` |
| E1 | 答对 + 耗时 > 用户中位数×`--slow-ratio` | 2 | `e1_independent_slow` |
| E1 | 答对 + 正常耗时 | 3 | `e1_independent_correct` |
| E1 | 答对但 `hint_level_used ∈ {L2,L3,L4}`（外部数据绕过生产校验） | 2 | `e1_but_hinted_downgraded` |
| E2 | 答对（提示后） | 2 | `e2_hint_assisted` |
| E2 | 答错 | 1 | `e2_hint_assisted_wrong` |
| E3 | 答对（引导/看解析后，**表未覆盖**） | 2 | `e3_guided_correct` |
| E3 | 答错 | 1 | `e3_guided_wrong` |
| E4 | 延迟复测通过 / 未通过 | 4 / 1 | `e4_delayed_retest_pass` / `e4_delayed_retest_fail` |
| E5 | 变式通过 / 未通过 | 4 / 1 | `e5_variant_pass` / `e5_variant_fail` |
| E6 | 默认排除；`--e6-policy=good` 时按对错 → 3/1 | — / 3 / 1 | `e6_out_of_scope` / `e6_opt_in_correct` / `e6_opt_in_wrong` |

**表没写、必须当成显式假设的部分**（任一被校准曲线否掉，就按 13.3 回退固定间隔）：

1. **E3 → Hard(2)**：项目书 4.2 明确 E3「不计入独立掌握」，所以不能进
   Good/Easy；记 Again 又会无谓压缩间隔。若校准显示 E3 桶实际通过率低于
   Again 桶，应改判 Again。
2. **任何证据答错 → Again(1)**：FSRS 的 Again 语义是「这次没回忆起来」，
   与辅助等级无关；错答一律不得升级。
3. **耗时阈值**：「异常」没有定义，取**同一用户 E1/E4/E5 答对耗时的中位数 ×2.0**；
   用户样本 <5 条用全体中位数；全体也不足 5 条则**不降级**（不拿 3 条样本
   当标准）。实际阈值与样本数写进报告。
4. **`is_retest` 本身不改 rating**，只在序列构造时按会话窗口合并，并单独统计
   条数供 V2 决定是否单独建模。
5. **E6 是 V2 证据**，不是单题回忆，默认排除，只统计条数。

非法输入**显式报错**而不是静默丢弃：未知 `evidence_type`（非 E1–E6）、
布尔/非整数/越界的 `rating` 一律抛 `RatingMappingError`。静默丢弃会让
「数据量够不够 400 条」的判断失真。

---

## 3. 序列构造口径

输入两种形态自动识别（`dataset.detect_input_kind`）：

- **attempt 形态**（首选）：`attempt_id, user_id, question_id, created_at,
  is_correct, evidence_type` 必需；`knowledge_point_id / hint_level_used /
  is_retest / duration_ms / viewed_solution_before_answer` 可选。列名大小写
  不敏感，支持 `timestamp / correct / kp / duration` 等别名。
- **review-log 形态**（外部已是 FSRS 口径）：`card_id, rating, review_time`。

构造规则：

| 规则 | 实现 |
| --- | --- |
| card 粒度 | 默认按知识点 `kp:{user_id}:{knowledge_point_id}`（生产 `user_knowledge_states` 按考点存）；缺 kp 退回 `q:{user_id}:{question_id}`，并统计条数 |
| 排序 | 全局 `(review_time, attempt_id, card_id)` 全序，再按 card 分桶；同一份输入多次运行结果完全一致（无随机、无时区漂移） |
| 去重 | 同卡 `review_time` 完全相同只留第一条（`dropped_duplicates`） |
| 会话合并 | 同卡相邻事件间隔 ≤ `--session-window`（默认 600s）视为同一次复习，只保留**首条** rating，后者的条数累加进 `merged_count`（`merged_sessions`） |
| 时间 | 一律转 UTC aware；naive 时间按 UTC 解释，外部数据必须自带偏移量 |

保留**首条**而不是「最好的一条」，是为了不把「答错 → 立刻重做答对」粉饰成
一次成功回忆。

---

## 4. 校准方法

数据源是 `builtin.replay_sequences` 的 `Observation`：对每张卡重放历史，
逐条预测「按当前参数，隔了 t 天后还能回忆的概率 R」，实际结果是该次
`rating >= 2`（非 Again）。每张卡**第一条不产生观测**（没有前序，既无预测
也无真实间隔）。

### 4.1 指标

| 指标 | 定义 | 方向 |
| --- | --- | --- |
| 校准曲线 bins | 预测值等宽分 10 箱 `[i/10,(i+1)/10)`，p=1.0 落最后一箱 | — |
| ECE | `Σ (n_b/N)·|实际通过率_b − 预测均值_b|` | 越小越好 |
| MCE | 非空箱里的最大误差 | 越小越好 |
| log loss | 二元交叉熵，概率裁剪到 `[1e-12, 1−1e-12]` | 越小越好 |
| Brier | `mean((p−y)²)` | 越小越好 |

### 4.2 两条单调性检查（含义不同，别混）

1. **校准曲线单调性**（`bin_monotonic`）：预测更高的箱，实际通过率也应更高。
   倒挂说明参数/模型在数据上是反着的。
2. **rating 档位单调性**（`rating_monotonic`）：项目书 3027 的否决条件
   「Easy 档实际通过率低于 Good 档 = 映射错误」。这里「实际通过率」取
   **该次复习之后同卡下一次复习是否通过**，不是本次 rating（本次 Again 桶
   通过率恒为 0，检查会退化成恒真）。样本 <5 的档位不参与比较，报告标
   `low_sample`。

任一不过，按 13.3 的处置是**回退固定间隔 + 结构性 boost**，不是调参硬上。

### 4.3 切分

按**卡片最后一次复习时间**排序，取最后 `--test-fraction`（默认 20%）的卡做
测试。按卡切分而不是按行切：同一张卡横跨训练/测试会泄漏状态，让 ECE/Brier
虚低。卡数 <2 时无法切分，训练/测试同集合，报告 `notes` 明确写「指标偏乐观」。

---

## 5. 与固定间隔基线的对比口径

基线要回答的不是「正确率多少」，而是**不用记忆模型、仅凭现行固定间隔策略
产生的历史数据，能把「下一次复习是否通过」预测到多准**。两个基线都在训练
切分上拟合、在测试切分上打分，与 FSRS 用**同一批观测、同一个 actual**：

| 基线 | 预测 | 角色 |
| --- | --- | --- |
| `constant` | 训练集通过率（Laplace 平滑） | 无信息下限：FSRS 连它都赢不了，说明参数/映射有问题 |
| `interval_bucket` | 训练集里实际间隔天数的同箱通过率（0–1/1–3/3–7/7–14/14–30/30–60/60+ 天） | **参考基线**：固定间隔策略自己的保持率曲线，只用间隔、不建模 S/D，是 FSRS 的直接对手 |

**两个基线都做 Laplace 平滑**：`(通过数+1)/(样本数+2)`。这不是细节——
经验通过率恰好 1.0 时，测试集只要出现一次失败，log loss 就是 `−ln(1e-12)
≈27.6` nats/条，18 条的测试集会因此被抬到 1.6，基线被人为做差，FSRS 反而
「赢麻了」。平滑后「5/5 全过」读作 0.857，报告 `fit.smoothing = 1.0` 可复算。

判定口径（项目书 13.3 / `docs/CONTRACTS.md` 的 ECE 约定）：

- **ECE 相对 `interval_bucket` 基线的降幅 ≥ 15%**：`(baseline − fsrs)/baseline`；
- **且 ECE 绝对值 ≤ 0.05**；
- 两条同时成立才算 ECE 达标。`log_loss` / `Brier` 的降幅同时打印，但它们是
  辅助证据，不作为否决条件。

机器可读结果在 JSON 的 `comparison`：

```json
"comparison": {
  "interval_bucket": {
    "log_loss": {"fsrs": 0.2761, "baseline": 0.2920, "relative_improvement": 0.0544},
    "brier":    {"fsrs": 0.0586, "baseline": 0.0697, "relative_improvement": 0.1592},
    "ece":      {"fsrs": 0.0548, "baseline": 0.0340, "relative_improvement": -0.6118}
  },
  "criteria": {
    "reference_baseline": "interval_bucket",
    "ece_relative_improvement_min": 0.15,
    "ece_absolute_max": 0.05,
    "ece_relative_ok": false,
    "ece_absolute_ok": false,
    "passes": false
  }
}
```

两句必须写进任何对外汇报的话：

1. 历史间隔是**固定间隔策略排的**，`interval_bucket` 在观测到的间隔上有信息
   优势；FSRS 若只是打平，也说明「还没证明能换」，按 13.3 不应启用。
2. **同保持率下的实际复习量（项目书 3025 的第三个指标）本 PoC 未实现**，
   需要影子运行拿到真实复习日程后才有意义，列为 V2 接入前置项。

### 5.1 判定（`evaluation.verdict`）

| verdict | 触发条件 | 处置 |
| --- | --- | --- |
| `fail` | 任一单调性倒挂（`verdict_reason=monotonicity`） | 回退固定间隔 + 结构性 boost |
| `insufficient_data` | E1/E4 观测数 < `--min-events`（默认 400，`verdict_reason=below_min_events`） | 只验流程，参数禁入生产 |
| `fail` | ECE 未达 15% / 0.05（`verdict_reason=ece_criterion`） | 回退固定间隔 |
| `pass` | 以上全部通过 | 仍需影子运行与异常回退测试 |

**门槛只数 E1/E4**（项目书 13.3「≥400 条 E1/E4」），E2/E3/E5 不计数；
外部 review-log 没有 `evidence_type` 时退回按全部观测计数，报告
`guardrails.enough_data_basis` 写明用的是哪种口径。

---

## 6. 参数 JSON 结构与发布门

`fsrs_params.json`（`schema_version = 1`，`params.validate_payload` 校验）：

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-04T13:00:00+00:00",
  "algorithm": "fsrs-4.5",
  "source": "builtin-coordinate-descent",
  "fitted": true,
  "params": [17 个浮点],
  "param_names": [17 个权重名],
  "desired_retention": {"value": 0.9, "source": "cli", "note": "..."},
  "training": {"cards": 12, "reviews": 96, "train_cards": 9, "test_cards": 3,
               "observations_train": 78, "observations_test": 12,
               "observations_e1_e4": 70, "dropped_duplicates": 0, "merged_sessions": 0},
  "fit_detail": {"reason": "...", "loss_after": 0.5},
  "evaluation": {"observations": 12, "mean_predicted": 0.9, "mean_actual": 0.83,
                 "log_loss": 0.53, "brier": 0.19, "ece": 0.04, "mce": 0.12,
                 "bins": [...], "bin_monotonic": {...}, "rating_monotonic": {...},
                 "rating_pass_rates": {...}, "mean_elapsed_days": 3.2,
                 "verdict": "insufficient_data", "verdict_reason": "below_min_events",
                 "ece_relative_improvement": 0.31},
  "baseline": {"constant": {...}, "interval_bucket": {"reference": true, ...}},
  "comparison": {...},
  "guardrails": {"min_events_for_personal_fit": 400, "reviews": 96,
                 "observations": 12, "e1_e4_observations": 70,
                 "enough_data_basis": "e1_e4_observations", "enough_data": false,
                 "dry_run": false, "writes_database": false, "note": "..."},
  "rating_mapping": [{"evidence": "E1", "condition": "wrong", "rating": 1, ...}],
  "notes": ["..."]
}
```

校验器是**发布门**（V2 导入脚本、影子运行对比、CI 都用它），除类型/范围外
还会拒绝：

- `schema_version != 1`；
- `params` 不是 17 个数、含 NaN/Inf；
- `param_names` 与 FSRS-4.5 的 17 个权重名不逐项一致（防止顺序被换）；
- `rating_mapping` 为空、`reason` 空、`rating` 不在 `{1,2,3,4,null}`；
- `evaluation` 缺 `ece/log_loss/brier/mce/bins/bin_monotonic/rating_monotonic`；
- `baseline` 缺两个基线的 `log_loss/brier`；
- `comparison.criteria` 的布尔标志缺失或非布尔。

写盘是**原子写**（同目录临时文件 + `os.replace`），不会留下半截 JSON。

---

## 7. CLI

```bash
cd backend

# 1) 从生产/SQLite 导出（只读；SQLite 用 mode=ro）
uv run python -m offline.fsrs.cli --from-sqlite dev.db --space-id <uuid> --out /tmp/fsrs-out

# 2) 用导出/外部的 CSV 跑完整 PoC（需要 fsrs-optimizer + torch）
uv run python -m offline.fsrs.cli --input attempts.csv --fit optimizer --out /tmp/fsrs-out

# 3) 缺依赖时的唯一可跑模式：不拟合、不 import torch/fsrs
uv run python -m offline.fsrs.cli --input attempts.csv --dry-run --out /tmp/fsrs-out

# 4) 只有纯 Python 兜底拟合（不碰 torch，但不是生产参数来源）
uv run python -m offline.fsrs.cli --input attempts.csv --fit builtin --out /tmp/fsrs-out

# 5) 隔离证明
uv run python -m offline.fsrs.cli --check-isolation
```

关键参数：`--card-unit {kp,question}`、`--session-window`、`--slow-ratio`、
`--e6-policy {exclude,good}`、`--test-fraction`、`--n-bins`、`--min-events`、
`--desired-retention`、`--passes`、`--no-write`、`--json`、`--quiet`。

**退出码**（便于 CI 断言）：

| 码 | 含义 |
| --- | --- |
| `0` | 跑通（**不代表**可启用 FSRS，看 `evaluation.verdict`） |
| `2` | 数据/依赖问题：缺 `fsrs-optimizer`、输入缺列、时间/rating 非法、记录 <2 条 |
| `1` | 隔离检查失败 / 未预期异常 |

缺依赖时的报错是产品行为，不是堆栈：

```
[offline-fsrs] import fsrs_optimizer 失败：No module named 'fsrs_optimizer'
缺少 fsrs-optimizer（依赖 torch）。该依赖只能装在离线环境，不得进入生产镜像：
  cd backend
  python -m venv .venv-offline
  .venv-offline/bin/python -m pip install -r requirements-offline.txt   # Windows: .venv-offline\Scripts\python -m pip install -r requirements-offline.txt
或直接装：pip install fsrs-optimizer torch
若只想验证流程（不拟合、不出生产参数）：加 --dry-run。
[offline-fsrs] 提示：加 --dry-run 可在没有 fsrs-optimizer/torch 的机器上跑通流程；或加 --fit builtin 使用纯 Python 兜底拟合。
```

`--dry-run` 的语义：**不拟合、不要求 torch/fsrs**，用 FSRS-4.5 默认参数把
映射 → 序列 → 校准 → 基线 → JSON 跑一遍；输出里 `guardrails.dry_run = true`、
`notes` 写明「不得用于生产」。

---

## 8. 隔离证明：生产镜像为什么不会装 torch

三层独立证据（任一层失效都会被另一层发现）：

1. **AST 扫描生产代码**：`backend/{app,migrations,alembic,scripts}/**/*.py`，禁止
   `import torch / fsrs / fsrs_optimizer / tensorflow / onnxruntime / offline`，
   同时扫描 `importlib.import_module("torch")` / `__import__("torch")` 这类
   **动态导入**的字面量参数（纯 grep 会被注释/日志字符串骗过，AST 不会）。
   迁移脚本也在生产镜像里（容器入口跑 `alembic upgrade head`），所以一并扫；
   `offline` 作为根模块被禁，`from offline...` 接回生产会被直接拦下。实测：
   `app/`、`migrations/`、`alembic/`、`scripts/` 四个根全部纳入扫描、0 违规
   （文件数由 CLI 实时打印；本次验收为 178 个）。
2. **依赖清单与镜像构建扫描**：`pyproject.toml` 与 `uv.lock` 中不得出现
   `torch`/`fsrs` 字样；`Dockerfile` 不得引用 `requirements-offline.txt`；
   `.dockerignore` 必须排除 `offline/` 与 `requirements-*.txt`（Dockerfile 用
   `COPY . .`，靠它才能保证镜像里没有离线代码）。
3. **离线清单存在且写法正确**：`requirements-offline.txt` 必须**按真实依赖行**
   同时声明 `fsrs` 与 `torch`（逐行解析依赖名，忽略注释/空行/pip 选项；只在
   注释里写名字不算声明），否则「隔离」会变成「其实既没装、也没写清楚」。

为什么隔离成立：

- 生产镜像的**唯一**安装入口是 `uv sync --frozen --no-dev`，它按
  `pyproject.toml` + `uv.lock` 装；`requirements-offline.txt` 不是
  dependency-group，也没被 `uv.lock` 收录，`uv sync` 永远不会读它。
- 离线依赖只能装进独立 venv（`backend/.venv-offline`），且该 venv 不进镜像。
- `backend/.dockerignore` 排除 `offline/` 与 `requirements-*.txt`：镜像不再
  COPY `offline/`（Dockerfile 的 `COPY . .` 被它过滤），也不带离线依赖清单。
- 本包 `import` 时**不触发**任何重依赖导入：`offline.fsrs.cli` 可导入且
  `sys.modules` 里不出现 `torch/fsrs/fsrs_optimizer`（有子进程测试断言）。
- 生产侧只消费**拟合结果 JSON**，V2 也是「离线脚本写、生产只读」，不需要
  optimizer 本身。

复验：

```bash
cd backend
uv run python -m offline.fsrs.cli --check-isolation   # 退出码 0 即通过
uv run python -m scripts.check_boundaries             # 架构边界（含本地 AI 依赖）
uv run pytest tests/offline/test_fsrs_poc.py -q
```

---

## 9. V2 正式接入步骤（尚未执行，属于 V2 迁移）

> 以下步骤**本 PoC 一条都没有执行**：没有建表、没有迁移、没有开关、没有影子
> 运行。按项目书要求，FSRS 进生产必须单独发布版本并完成 13.3 验收。

### 9.1 建 `fsrs_params` 表（Alembic 新 revision）

```sql
CREATE TABLE fsrs_params (
  id            UUID PRIMARY KEY,
  space_id      UUID NOT NULL REFERENCES spaces(id),
  user_id       UUID NOT NULL REFERENCES users(id),
  params        JSONB NOT NULL,          -- 完整 fsrs_params.json（schema_version=1）
  algorithm     TEXT NOT NULL DEFAULT 'fsrs-4.5',
  source        TEXT NOT NULL,           -- 必须为 fsrs-optimizer
  trained_on_count INTEGER NOT NULL,     -- 参与拟合的 E1/E4 观测数
  trained_at    TIMESTAMPTZ NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (space_id, user_id)
);
```

写入者**只能是离线导入脚本**；生产代码只读。`params` 存整个 JSON 而不是
17 个列，是为了保留 `desired_retention`、`rating_mapping`、`guardrails` 与
`evaluation`，便于回滚与审计。

### 9.2 导入脚本（新脚本，不在本 PoC 范围）

1. 读 `fsrs_params.json` → `params.validate_payload()`（发布门）；
2. 拒绝 `guardrails.dry_run = true`、`source != "fsrs-optimizer"`、
   `guardrails.enough_data = false` 的文件；
3. `INSERT ... ON CONFLICT (space_id,user_id) DO UPDATE`，同时写审计日志
   （谁、何时、哪份文件、SHA-256）；
4. 导入后立刻回读并用 `validate_payload` 再校验一次。

### 9.3 生产只读参数

- 读取点放在 planning 模块的调度器初始化：`space_id + user_id` → `params`；
  缺失/校验失败 → **fail-closed 回退固定间隔**，绝不猜默认参数。
- `desired_retention` 从 `spaces.settings.scheduler_poc.desired_retention`
  读（初中 0.85 / 大学 0.92），**不硬编码**在 FSRS 内部。
- 生产代码不得 `import offline.*`；FSRS 状态机若要进生产，需要一份不依赖
  `backend/offline` 的 kernel 级实现（或把 `builtin.py` 的纯 Python 状态机
  提升为 `app/` 内的只读算法模块），并重新过架构边界检查。

### 9.4 影子运行（必须先做）

- 打开独立开关（例如 `scheduler_poc.shadow_fsrs = true`），FSRS 只**计算**
  `due_at` 写入影子表/审计日志，**不写** `user_knowledge_states.next_review_at`；
- 真实 `due_at` 仍由固定间隔产生，`scheduler_poc.enabled` 保持 fail-closed；
- 至少跑满一个复习周期（建议 ≥4 周、≥100 张卡），比较：
  - 校准与 ECE（用本 PoC 的同一套指标与同一基线口径）；
  - rating 档位单调性；
  - **同保持率下的实际复习量**（13.3 的第三个指标，本 PoC 未实现，必须补）；
  - 异常回退：FSRS 抛错/超时/参数缺失时必须立刻回退固定间隔且不丢复习。
- 验收线：ECE 相对基线降幅 ≥15% 且绝对值 ≤0.05；复习量不高于固定间隔；
  无单调性倒挂；回退演练通过。

### 9.5 切换与回滚

- 切换是**独立发布版本**，且同一 space 只能有一个调度器写 `due_at`
  （项目书 6.2 硬约束）；不得与固定间隔并存写库。
- 回滚：关闭开关 + 删除/忽略 `fsrs_params` 行即可回到固定间隔；FSRS 路径
  必须保持「可选、lazy import、失败静默回退」。
- 与 `apply_structural_boost`（先修抑制）的叠加顺序需单独设计，本 PoC 未覆盖。

---

## 10. 许可证提醒

离线清单里的三个组件（**本机离线，未联网核对上游 LICENSE 原文**，入库前
必须逐项人工核对并把全文归档到 `docs/licenses/`，同时加入 CI 许可证白名单）：

| 组件 | 用途 | 上游声明（待核对） | 风险点 |
| --- | --- | --- | --- |
| `fsrs`（py-fsrs） | 调度/影子运行对比 | MIT | MIT 需保留版权与许可声明 |
| `fsrs-optimizer` | 参数拟合（带 torch） | BSD-3-Clause | 需保留版权声明、不得用作者名背书；注意其**传递依赖**（pandas/numpy/torch）的许可证 |
| `torch` | optimizer 运行时 | BSD-3-Clause | 体积与 CVE 面大；只允许出现在离线 venv，不得进生产镜像 |

项目书 13.3 要求「三子项目许可证归档 + CI 白名单」与「`torch` 隔离」同时
满足。本 PoC 的隔离证据见 §8；**许可证归档尚未完成**，是 V2 的前置项之一，
不在本 PoC 的可交付范围内（本机没有 `docs/licenses/` 目录）。

---

## 11. 实测输出（2026-12-04，Windows，`uv run`，Python 3.12）

```
$ cd backend && uv run pytest tests/offline/test_fsrs_poc.py -q
........................................................................ [100%]
73 passed in 3.71s

$ uv run python -m offline.fsrs.cli --help
# 退出码 0；用法与全部参数正常打印（含 --dry-run / --check-isolation）

$ uv run python -m offline.fsrs.cli --check-isolation
[offline-fsrs] 隔离检查通过：app/** 167 个文件 + migrations/** 1 个文件 +
alembic/** 4 个文件 + scripts/** 6 个文件共 178 个文件无 torch/fsrs/offline
import；pyproject/uv.lock 无 torch/fsrs；Dockerfile 未引用
requirements-offline.txt；.dockerignore 已排除 offline/ 与 requirements-*.txt；
requirements-offline.txt 按真实依赖行声明 fsrs 与 torch。
# 退出码 0

$ uv run python -m scripts.check_boundaries
OK: 0 boundary violations (167 files checked)
# 退出码 0
```

> 上面的输出是本机验收时的快照；文件数会随仓库演进，以 CLI 实际打印为准。

`--dry-run` 的极小样例（4 张卡 × 3 次复习，12 行；见 §11.1）：

```
[offline-fsrs] 输入：attempts.csv（attempt 形态，12 行）
[offline-fsrs] 序列：4 张卡 / 12 条记录（丢弃重复 0，会话合并 0，E6 排除 0）
== FSRS 离线 PoC ==
参数来源        : builtin-default（fitted=False）
卡片/复习条数   : 4 / 12
测试观测数      : 2（E1/E4 6，门槛 400）
保持率(预测/实际): 0.9184 / 0.5000
log loss        : FSRS 1.4910 | 常数基线 0.8370 (-78.1%) | 间隔分箱基线 0.8370 (-78.1%)
Brier           : FSRS 0.4505 | 常数基线 0.3125 (-44.2%) | 间隔分箱基线 0.3125 (-44.2%)
ECE / MCE       : 0.5249 / 0.9433（相对间隔基线 -110.0%；门槛 ≥+15% 且 ECE ≤0.05）
校准单调性      : FAIL（检查 2 箱）
rating 单调性   : OK（检查 0 档）
结论            : fail（monotonicity）
参数来源细节    : fit_disabled
# 退出码 0
```

**这不是 FSRS 的负面证据**：4 张卡、E1/E4 仅 6 条，远低于 400 条门槛，
用默认参数不拟合，指标本身没有解释力。它只证明流水线（映射 → 序列 → 校准
→ 基线 → 判定 → JSON）在**没有 torch/fsrs 的机器上**能跑通、能给出可读结论。

### 11.1 复现用的极小 CSV

```csv
attempt_id,user_id,question_id,knowledge_point_id,created_at,is_correct,evidence_type,hint_level_used,is_retest,duration_ms
c1-0,u1,q1,kp1,2026-01-01T09:00:00+00:00,1,E1,L0,0,9000
c1-1,u1,q1,kp1,2026-01-03T09:00:00+00:00,1,E4,L0,0,12000
c1-2,u1,q1,kp1,2026-01-10T09:00:00+00:00,0,E1,L0,0,15000
c2-0,u1,q2,kp2,2026-01-02T09:00:00+00:00,1,E1,L0,0,11000
c2-1,u1,q2,kp2,2026-01-05T09:00:00+00:00,1,E2,L1,0,30000
c2-2,u1,q2,kp2,2026-01-12T09:00:00+00:00,1,E5,L0,0,13000
c3-0,u1,q3,kp3,2026-01-04T09:00:00+00:00,1,E1,L0,0,10000
c3-1,u1,q3,kp3,2026-01-08T09:00:00+00:00,1,E1,L0,0,14000
c3-2,u1,q3,kp3,2026-01-20T09:00:00+00:00,0,E4,L0,0,16000
c4-0,u1,q4,kp4,2026-01-06T09:00:00+00:00,1,E1,L0,0,9500
c4-1,u1,q4,kp4,2026-01-09T09:00:00+00:00,1,E4,L0,0,10500
c4-2,u1,q4,kp4,2026-01-18T09:00:00+00:00,1,E4,L0,0,12500
```

```bash
cd backend
uv run python -m offline.fsrs.cli --input attempts.csv --out /tmp/fsrs-poc-out --dry-run
```

---

## 12. 未实测 / 遗留（必须如实交接）

| 项 | 状态 | 说明 |
| --- | --- | --- |
| `fsrs-optimizer` + torch 真实拟合 | **未实测** | 本机无 torch/fsrs，无法联网安装；拟合路径只有代码审阅 + 纯 Python 兜底拟合被测试覆盖 |
| PostgreSQL `\copy` 导出 | 未实测 | 本机无 PG；SQL 模板在 `export.py` docstring，字段与 `attempt_events` 对齐 |
| SQLite 只读导出 | 已测 | 单测用内存级 tmp 库验证 `mode=ro`、space 过滤、limit |
| 复习量对比（3025 第三个指标） | **未实现** | 需影子运行的真实日程，V2 前置项 |
| 影子运行 / 开关 / 异常回退演练 | **未实现** | `scheduler_poc.enabled` 仍 fail-closed，未接任何生产代码 |
| `fsrs_params` 表与迁移 | **未建** | 属于 V2 迁移；本 PoC 不建表（避免与并行迁移抢版本号） |
| 许可证归档与 CI 白名单 | **未完成** | 需联网核对上游 LICENSE 原文并归档 `docs/licenses/` |
| `requirements-offline.txt` 版本号 | 未验证 | 本机离线无法解析 PyPI；装离线 venv 时要按实际可得版本校正 |
| 生产镜像外的最坏情况 | 已覆盖 | `app/migrations/alembic/scripts` AST 扫描 + 依赖/镜像清单扫描 + `import` 不触发重依赖，均有测试 |

> 维护约定：改动 `rating.py` / `baseline.py` / `params.py` 的口径时，必须同步
> 更新本文 §2 / §5 / §6 与 `tests/offline/test_fsrs_poc.py`；`rating_table()`
> 与 `decide_rating` 共用 `RATING_REASONS`，不允许各写一份。