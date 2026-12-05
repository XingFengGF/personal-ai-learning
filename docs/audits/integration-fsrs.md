# 集成审计：FSRS 离线 PoC 的离线性与生产隔离

- 审计日期：2026-12-04
- 审计对象：`backend/offline/fsrs/**`（14 个 `.py`，`__version__ = "0.1.0-poc"`）与 `backend/tests/offline/test_fsrs_poc.py`（67 个用例）
- 审计问题：**FSRS 是否真的只在离线跑通，生产是否完全不引用它；`scheduler_poc.enabled=true` 时会发生什么**
- **只读声明**：未修改任何源码 / 测试 / 配置，未部署、未联网、未装包（`fsrs-optimizer` / `torch` 全程未安装，见 §4.4）。唯一写入的仓库文件是本报告 `docs/audits/integration-fsrs.md`。
- 中间产物（极小 CSV、PoC 输出目录、命令日志）全部写在 `%TEMP%\fsrs-audit\`，不落仓库；`backend/offline/fsrs/out/` 仍只有 `.gitkeep`（测试 `test_fsrs_poc.py:565` 断言通过）。
- 执行环境：`E:\个人ai学习与成长系统项目\backend`，全部命令用 `uv run`（Python 3.12.10，仓库自带 `.venv`）。

---

## 0. 结论摘要（先看这一节）

| 审计项 | 判定 | 依据 |
|---|---|---|
| 离线 PoC 能否离线跑通 | **✅ 能**（`--dry-run` 退出码 0；`--fit builtin` 亦退出码 0） | §3.1 / §3.3 / §3.5 |
| 真实 FSRS 拟合是否可验证 | **❌ 本机不可验证**（缺 `fsrs-optimizer` / `torch`，默认 `--fit optimizer` 退出码 2，属设计内 fail-closed） | §3.5 |
| `app/**` 是否 import `torch` / `fsrs` | **✅ 0 处**（AST 扫 164 个文件，违规 0，语法错误 0） | §4.1 |
| `app/**` 是否 import `offline` 包 | **✅ 0 处**（精确 grep：`^\s*(from\|import)\s+offline`、`offline.fsrs` 均空） | §4.2 |
| 生产依赖是否含 `torch` / `fsrs` | **✅ 不含**（`pyproject.toml` / `uv.lock` 0 命中；运行时 `find_spec('torch') = None`） | §4.3 / §4.4 |
| 生产镜像是否引用离线清单 | **✅ 否**（`Dockerfile` 无 `requirements-offline`） | §4.5 |
| 运行时是否加载离线依赖 | **✅ 否**（`from app.main import app` 后 `sys.modules` 中被禁根模块为空） | §4.6 |
| `scheduler_poc.enabled=true` | **✅ fail-closed**：`fixed_interval_due` 直接抛 `ValidationFailed("scheduler_poc_enabled")`，不算 `due_at` | §5 |
| offline 测试套件 | **🟡 66 passed / 1 failed**，唯一失败是**仓库杂物**（并发产生的 `backend/*.db`，非 FSRS 缺陷） | §3.6 |

**一句话结论**：**✅ 离线可跑且生产隔离成立**。隔离有 4 条互相独立的硬证据（AST 扫描 164 文件 0 违规、精确 grep 0 引用、依赖清单 0 命中、`app.main` 运行期 0 加载），并且 `scheduler_poc.enabled=true` 是显式抛错而非静默双跑。三条限定：① 本机缺 `torch`/`fsrs-optimizer`，「真拟合」路径没有实际跑过（只验证了"没有它也能跑"）；② `--fit builtin` 在 8 条样本上因 `min_reviews=50` 退回默认参数，PoC 的"拟合收益"未被验证；③ 任务给的 `grep "offline" app` 期望为空**不成立**（10 处命中，但全部是 `evaluation` 模块的 `OfflineEvaluationRunner` 与注释文本，不是 `offline` 包引用），需以 AST + 精确 grep 为准。

---

## 1. 调用链（cli → pipeline → rating / calibration / baseline）

所有行号基于审计时的文件内容。

### 1.1 入口与参数（`offline/fsrs/cli.py`）

| 位置 | 作用 |
|---|---|
| `cli.py:52-54` | 退出码约定：`0` 跑通、`2` 数据/依赖问题、`1` 隔离失败或未预期异常 |
| `cli.py:69` `build_parser()` | 参数表：`--input` / `--from-sqlite` / `--out` / `--dry-run` / `--fit` / `--check-isolation` / `--min-events` |
| `cli.py:238` `_print_isolation()` | `--check-isolation` 分支，调用 `isolation.isolation_report(_backend_root())` |
| `cli.py:253` `main()` | 总入口；`256` 先处理隔离检查，`259` 未给 `--out` 时落到系统临时目录（不写源码树） |
| `cli.py:185` `_load()` | 输入路由：`--from-sqlite`（`193`）或 CSV/JSONL（`218`），按 `detect_input_kind` 自动识别两种形态 |
| `cli.py:279` | 记录太少（< 2 条复习）→ 退出码 2，不去算指标 |
| `cli.py:287` `run_poc(...)` | 交给 pipeline，`dry_run` / `fit` / `desired_retention` 原样透传 |

### 1.2 输入 → 序列（`dataset.py` + `rating.py`）

```
cli._load (cli.py:185)
├─ dataset.detect_input_kind (dataset.py:309)          按表头判定 attempt / review-log
├─ dataset.load_attempts (dataset.py:216)              列别名归一 + 布尔/时间解析
└─ dataset.build_sequences (dataset.py:394)
   ├─ rating.slow_profile_for (rating.py:154)          用户耗时中位数 → 慢答阈值（2.0×）
   ├─ rating.map_attempts (rating.py:262)              逐条映射，统计 excluded_e6 / slow_downgraded
   │  └─ rating.decide_rating (rating.py:209)          E1–E6 → rating 1–4（E6=exclude 时返回 None，rating.py:230-232）
   └─ dataset._finalize (dataset.py:348)               全序排序 → 同卡去重 → 600s 会话合并
```

- 卡片粒度：`dataset.card_id_for` → `kp:{user_id}:{kp}`，缺 kp 退回 `q:{user_id}:{question_id}`（`dataset.py:336-345`），与生产 `user_knowledge_states` 按考点存储对齐。
- 会话合并保留**首条**（`dataset.py:377-382`），刻意不把"答错后立刻重做答对"粉饰成成功回忆。

### 1.3 评估与判定（`pipeline.py`，全部不落库）

| 位置 | 作用 |
|---|---|
| `pipeline.py:200` `run_poc()` | 编排入口；`220` `dry_run` 强制 `fit_mode="none"`（**不 import torch/fsrs**） |
| `pipeline.py:221` → `split_sequences` (`85`) | **按卡**切训练/测试（`99` 用卡片最后一次复习时间排序），避免同卡历史泄漏导致 ECE/Brier 虚低 |
| `pipeline.py:226` → `optimizer.fit` (`optimizer.py:350`) | `none`→默认参数（`368-374`）；`builtin`→`fit_builtin` (`278`)；`optimizer`→`fit_with_fsrs_optimizer` (`205`)；`auto`→先 optimizer 失败再回落 |
| `pipeline.py:229-230` → `builtin.replay_sequences` (`builtin.py:242`) | 纯 Python FSRS-4.5 重放，产出 `Observation`；**无 numpy / torch** |
| `pipeline.py:234` → `calibration.summarize` (`calibration.py:291`) | 一次算齐 `log_loss`(100) / `brier`(113) / `ece`(154) / `mce`(163) / `bin_monotonicity`(170) / 分箱(122) |
| `pipeline.py:235-239` → `calibration.rating_pass_pairs` (`210`) / `rating_monotonicity` (`244`) / `rating_pass_rates` (`223`) | 项目书 3027 的档位通过率倒挂否决条件 |
| `pipeline.py:249` → `baseline.compare_baselines` (`baseline.py:158`) | 两个基线：`ConstantBaseline`(77) + `IntervalBucketBaseline`(97)，Laplace 平滑（`_smoothed_rate` 70） |
| `pipeline.py:252` → `compare_with_reference` (`131`) | 与 `interval_bucket` 逐项对齐，产出 `criteria`（`166-173`）：相对降幅 ≥15% **且** 绝对 ECE ≤0.05 |
| `pipeline.py:270-286` | 判定顺序：单调性倒挂→`fail/monotonicity`；样本不足→`insufficient_data/below_min_events`；ECE 不达标→`fail/ece_criterion`；否则 `pass` |
| `pipeline.py:288-324` | `notes`：dry-run、builtin 非等价物、样本不足、未切分等一律写进 JSON，不靠人眼 |
| `pipeline.py:337-347` | `guardrails`：`writes_database: False`、`dry_run`、`enough_data` 等机器可读护栏 |
| `pipeline.py:349` → `params.build_payload` (`params.py:126`)；`pipeline.py:369` → `write_payload` (`params.py:334`) | 只写 `fsrs_params.json` + `fsrs_calibration.csv`，**不建表、不写库**（`params.validate_payload` 231 是发布门） |

**结论**：整条链路没有一处触碰 SQLAlchemy / 数据库 / 事件总线；唯一"写"是 `pipeline.py:367-373` 的两个文件。`--from-sqlite` 路径（`export.py:84`）也只是**只读**导出 `attempt_events`。

---

## 2. 隔离闸门的实现方式（`offline/fsrs/isolation.py`）

| 位置 | 机制 |
|---|---|
| `isolation.py:36-42` | 禁止根模块：`torch` / `fsrs` / `fsrs_optimizer` / `tensorflow` / `onnxruntime` |
| `isolation.py:101` `scan_app_imports()` | `ast.parse` 全量解析 `app/**/*.py`；`119` 静态 import，`124` **动态导入**（`importlib.import_module("torch")` / `__import__("torch")` 的字符串字面量也会被抓，`74-93`） |
| `isolation.py:157` `scan_dependency_files()` | `pyproject.toml` / `uv.lock` 不得出现 `torch`/`fsrs`；`Dockerfile` 不得引用 `requirements-offline.txt`；`requirements-offline.txt` **必须**同时含 `fsrs` 与 `torch`（否则"隔离"变"没装也没写清"） |
| `isolation.py:219` `isolation_report()` | 合并两路，`ok` 必须两者皆真 |

> 设计取向值得肯定：不靠 grep（注释里出现 "fsrs" 会骗过 grep），靠 AST 只看真实 import；且把"声明依赖"也算进检查，避免用"其实没装"来伪装隔离。

---

## 3. 命令输出（按任务顺序）

### 3.1 `uv run python -m offline.fsrs.cli --help`（退出码 0）

```text
usage: python -m offline.fsrs.cli [-h] [--input PATH] [--from-sqlite DB]
                                  [--space-id SPACE_ID] [--user-id USER_ID]
                                  [--limit LIMIT] [--out DIR] [--no-write]
                                  [--json]
                                  [--fit {optimizer,auto,builtin,none}]
                                  [--dry-run] [--passes PASSES]
                                  [--card-unit {kp,question}]
                                  [--session-window SESSION_WINDOW]
                                  [--slow-ratio SLOW_RATIO]
                                  [--e6-policy {exclude,good}]
                                  [--test-fraction TEST_FRACTION]
                                  [--n-bins N_BINS] [--min-events MIN_EVENTS]
                                  [--desired-retention P] [--check-isolation]
                                  [--quiet] [--version]

FSRS 离线 PoC：attempt_events → rating 映射 → 校准曲线/ECE → 固定间隔基线对比 → 参数 JSON（不写数据库）。

输入:
  --input PATH          CSV/JSONL；attempt 形态或 review-log 形态（自动识别）
  --from-sqlite DB      直接从 SQLite 的 attempt_events 只读导出（只读，不写库）
  ...
输出:
  --out DIR             输出目录（默认：系统临时目录下的 fsrs-poc-out，不写源码树）
拟合:
  --fit {optimizer,auto,builtin,none}
  --dry-run             演示流程：不拟合、不要求 fsrs/torch，用 FSRS-4.5 默认参数跑通
```

参数名与任务假设一致（`--check-isolation` 存在，无需另找）。

### 3.2 `uv run python -m offline.fsrs.cli --check-isolation`（退出码 0，即 0 = 通过）

```text
[offline-fsrs] 隔离检查通过：app/** 164 个文件无 torch/fsrs import；pyproject/uv.lock 无 torch/fsrs；Dockerfile 未引用 requirements-offline.txt。
```

同一函数的完整结构化报告（直接调 `isolation_report('.')`）：

```json
{
  "ok": true,
  "app_imports": { "ok": true, "app_dir": "app", "files_checked": 164,
                   "violations": [], "syntax_errors": [] },
  "dependency_files": { "ok": true, "checks": [
    { "name": "pyproject.toml:no-torch-fsrs", "ok": true, "detail": "干净" },
    { "name": "uv.lock:no-torch-fsrs",       "ok": true, "detail": "干净" },
    { "name": "Dockerfile:no-offline-requirements", "ok": true,
      "detail": "未引用 requirements-offline.txt（生产镜像只跑 uv sync --frozen --no-dev）" },
    { "name": "requirements-offline:declares-fsrs-torch", "ok": true,
      "detail": "fsrs=True torch=True" }
  ]}
}
```

### 3.3 极小 CSV 的 `--dry-run`（3 张卡 / 8 条记录，退出码 0）

输入 `%TEMP%\fsrs-audit\tiny.csv`（列名按 `dataset.py:74-81` 的 attempt 形态必需列）：

```csv
attempt_id,user_id,question_id,knowledge_point_id,created_at,is_correct,evidence_type,hint_level_used,is_retest,duration_ms
c01-1,u1,q01,kp01,2026-01-01T00:00:00+00:00,1,E1,L0,0,12000
c01-2,u1,q01,kp01,2026-01-04T00:00:00+00:00,1,E1,L0,0,11000
c01-3,u1,q01,kp01,2026-01-09T00:00:00+00:00,0,E4,L0,0,20000
c02-1,u1,q02,kp02,2026-01-02T00:00:00+00:00,1,E1,L0,0,13000
c02-2,u1,q02,kp02,2026-01-05T00:00:00+00:00,1,E4,L0,0,15000
c02-3,u1,q02,kp02,2026-01-11T00:00:00+00:00,1,E1,L0,0,10000
c03-1,u1,q03,kp03,2026-01-03T00:00:00+00:00,1,E1,L0,0,9000
c03-2,u1,q03,kp03,2026-01-08T00:00:00+00:00,0,E1,L0,0,18000
```

命令：`uv run python -m offline.fsrs.cli --dry-run --input …\tiny.csv --out …\out`

```text
[offline-fsrs] 输入：C:\Users\XFGF\AppData\Local\Temp\fsrs-audit\tiny.csv（attempt 形态，8 行）
[offline-fsrs] 序列：3 张卡 / 8 条记录 （丢弃重复 0，会话合并 0，E6 排除 0）
== FSRS 离线 PoC ==
参数来源        : builtin-default（fitted=False）
卡片/复习条数   : 3 / 8
测试观测数      : 2（E1/E4 5，门槛 400）
保持率(预测/实际): 0.9509 / 1.0000
log loss        : FSRS 0.0509 | 常数基线 0.9163 (+94.4%) | 间隔分箱基线 0.9163 (+94.4%)
Brier           : FSRS 0.0036 | 常数基线 0.3600 (+99.0%) | 间隔分箱基线 0.3600 (+99.0%)
ECE / MCE       : 0.0491 / 0.0491（相对间隔基线 +91.8%；门槛 ≥+15% 且 ECE ≤0.05）
校准单调性      : OK（检查 1 箱）
rating 单调性   : OK（检查 0 档）
结论            : insufficient_data（below_min_events）
参数来源细节    : fit_disabled
[offline-fsrs] 参数 JSON：C:\Users\XFGF\AppData\Local\Temp\fsrs-audit\out\fsrs_params.json
[offline-fsrs] 校准曲线 CSV：C:\Users\XFGF\AppData\Local\Temp\fsrs-audit\out\fsrs_calibration.csv
```

落盘产物只有 2 个文件（`fsrs_calibration.csv` 256 B、`fsrs_params.json` 9900 B），无 `.db`、无建表。

**重点字段复核**（`fsrs_params.json`）：

```json
{
  "schema_version": 1,
  "source": "builtin-default", "fitted": false,
  "evaluation": { "verdict": "insufficient_data", "verdict_reason": "below_min_events" },
  "guardrails": {
    "min_events_for_personal_fit": 400, "reviews": 8, "observations": 2,
    "e1_e4_observations": 5, "enough_data_basis": "e1_e4_observations",
    "enough_data": false, "dry_run": true, "writes_database": false,
    "note": "本脚本只写 JSON/CSV，不建表、不写库（V2 才建 fsrs_params 表）。"
  },
  "comparison": { "criteria": {
    "reference_baseline": "interval_bucket",
    "ece_relative_improvement_min": 0.15, "ece_absolute_max": 0.05,
    "ece_relative_ok": true, "ece_absolute_ok": true, "passes": true }},
  "desired_retention": { "value": 0.9, "source": "cli-default",
    "note": "V1 生产应从 spaces.settings.scheduler_poc.desired_retention 读取（初中 0.85 / 大学 0.92）；FSRS 内部不得硬编码" }
}
```

三点值得注意：
1. **ECE / 基线数字很漂亮（+91.8% 降幅、log loss 降 94.4%），但被 `insufficient_data` 兜住了**——8 条记录、2 个测试观测、1 个校准箱，指标没有统计意义。这正是否决逻辑的价值：`pipeline.py:270-286` 先判样本门槛，不让小样本的漂亮数字变成 `pass`。
2. `dry_run: true` + `writes_database: false` 写进 JSON，产物自带"不得用于生产"的机器可读标记（`pipeline.py:289-292`）。
3. `desired_retention` 是 `{value, source, note}` 结构而非裸浮点，明确指向 `spaces.settings.scheduler_poc.desired_retention`，没有硬编码到代码里。

### 3.4 隔离 grep（任务第 4、5 步）

**4a. `grep -rn "offline" ../backend/app --include=*.py`（⚠️ 任务预期"应为空"，实际 10 处命中）**

```text
app\kernel\contracts\scheduler.py:4:   capacity ledger. FSRS is a separate offline PoC and must not coexist in the V1
app\modules\evaluation\api.py:29:      from app.modules.evaluation.runner import OfflineEvaluationRunner
app\modules\evaluation\api.py:64:      return OfflineEvaluationRunner(request.app.state.db)
app\modules\evaluation\api.py:74:      "mode": "offline",
app\modules\evaluation\cli.py:37:      from app.modules.evaluation.runner import OfflineEvaluationRunner
app\modules\evaluation\cli.py:52:      "docs/integrations/offline_evaluation.md。"
app\modules\evaluation\cli.py:192:     runner = OfflineEvaluationRunner(database)
app\modules\evaluation\module.py:14:   from app.modules.evaluation.runner import OfflineEvaluationRunner
app\modules\evaluation\module.py:26:   self._runner: OfflineEvaluationRunner | None = None
...（截断在 10 行，全部为 evaluation 模块 / 注释文本）
```

逐条归类后**没有一条指向 `offline` 包**：8 处是 `evaluation` 模块自带的 `OfflineEvaluationRunner`（另一套东西：DB 内离线评估），2 处是英文注释/文档路径文本。为排除歧义，另做了精确检索（见下），确认 0 引用。

**4b. `grep -rn "import torch\|from fsrs\|import fsrs" ../backend/app --include=*.py` → `(empty)` ✅**

**4c. 精确检索（补充证据，替代不可靠的裸 "offline" 关键字）**

```text
=== 正则：^\s*(from|import)\s+offline | offline\.fsrs | offline import   （范围 app/**）
(empty) ✅

=== 全仓（排除 offline/fsrs、tests、.venv）：offline\.fsrs | offline-fsrs
(empty) ✅
```

即：**除了 `offline/` 目录自己与它的测试，仓库里没有任何地方提到 `offline.fsrs`**。

**5a. `grep -n "fsrs\|torch" pyproject.toml uv.lock` → 两者均 `(empty)` ✅**

**5b. `grep -n "requirements-offline" Dockerfile` → `(empty)` ✅**

### 3.5 依赖缺失时的行为（补测，验证"隔离即不可用"）

**默认 `--fit optimizer`（不装 `fsrs-optimizer`）→ 退出码 2，错误可读且指向离线环境：**

```text
[offline-fsrs] import fsrs_optimizer 失败：No module named 'fsrs_optimizer'
缺少 fsrs-optimizer（依赖 torch）。该依赖只能装在离线环境，不得进入生产镜像：
  cd backend
  python -m venv .venv-offline
  ...
EXIT=2
```

**`--fit builtin`（纯 Python）→ 退出码 0：**

```text
参数来源        : builtin-default（fitted=False）
参数来源细节    : insufficient_reviews
结论            : insufficient_data（below_min_events）
```

> 注意：这里 `source` 仍是 `builtin-default`、`fitted=False`，因为 `fit_builtin` 的 `min_reviews=50`（`optimizer.py:282/297-308`）远高于 8 条。**纯 Python 拟合器本身没有被真正执行过**——它只在测试的合成数据上被覆盖（`test_fsrs_poc.py` 中的坐标下降用例）。

### 3.6 `uv run pytest tests/offline/test_fsrs_poc.py -q`

```text
...............................................F...................      [100%]
=================================== FAILURES ===================================
_______________ test_backend_tree_has_no_stray_sqlite_databases _______________

>       assert offenders == [], f"backend/ 下不应有 *.db：{offenders}"
E       AssertionError: backend/ 下不应有 *.db：['E:\\个人ai学习与成长系统项目\\backend\\_audit_tax.db']
tests\offline\test_fsrs_poc.py:575: AssertionError
========================= short test summary info ===========================
FAILED tests/offline/test_fsrs_poc.py::test_backend_tree_has_no_stray_sqlite_databases
1 failed, 66 passed in 1.82s
```

排除这条仓库卫生用例后：

```text
$ uv run pytest tests/offline/test_fsrs_poc.py -q -k "not stray_sqlite"
..................................................................       [100%]
66 passed, 1 deselected in 1.55s
```

**失败原因已定位为环境杂物，不是 FSRS 缺陷**：`backend\_audit_tax.db`（843 KB）的创建时间是 `2026/12/4 22:00:55`，**不是本次审计命令产生的**（本次没有任何写库动作：隔离检查只读、grep 只读、pytest 的 PoC 用例全部写 `tmp_path`、`--dry-run`/`--fit builtin` 只写 `%TEMP%` 下的 JSON/CSV）。按只读约束，我**没有删除**它。更麻烦的是仓库状态在我审计期间还在变：几分钟后 `_audit_tax.db` 消失、`backend\dev.db`（22:02:51）出现，重跑同一条用例依然 FAILED（失败对象换成 `dev.db`）。详见 §7 E-1。

隔离相关的 7 条用例（全部通过）：

```text
tests/offline/test_fsrs_poc.py::test_isolation_app_imports_are_clean
tests/offline/test_fsrs_poc.py::test_isolation_dependency_files_are_clean
tests/offline/test_fsrs_poc.py::test_isolation_scanner_detects_static_and_dynamic_imports
tests/offline/test_fsrs_poc.py::test_cli_check_isolation_exits_zero
tests/offline/test_fsrs_poc.py::test_cli_dry_run_works_without_fsrs_or_torch
tests/offline/test_fsrs_poc.py::test_cli_missing_optimizer_has_readable_error_and_exit_2
tests/offline/test_fsrs_poc.py::test_optimizer_status_distinguishes_fitter_from_scheduler
```

### 3.7 生产调度不会被启用（任务第 7 步）

`grep -n "scheduler_poc\|fsrs" app/modules/planning/scheduler.py`：

```text
scheduler.py:100:  """FSRS is a separate offline PoC; it must stay disabled in V1."""
scheduler.py:102:  section = self._config.get(ctx.space_id, "scheduler_poc")
scheduler.py:123:  FSRS is an offline PoC only: if someone flips ``scheduler_poc.enabled``
scheduler.py:130:  "scheduler_poc_enabled",
scheduler.py:131:  "scheduler_poc.enabled 必须为 false：FSRS 不得进入 V1 生产调度",
```

全仓 `scheduler_poc` 出现面（排除 `.venv`/`node_modules`）：

| 位置 | 性质 |
|---|---|
| `app/kernel/config/defaults.json:12-16` | 默认值：`{"desired_retention": 0.85, "enabled": false, "note": "FSRS 仅离线 PoC…"}` ✅ 默认关闭 |
| `app/kernel/config/defaults.json:269/287/298/309` | 各学段覆盖只设 `desired_retention`（0.85/0.92），**没有一处覆盖 `enabled`** |
| `app/modules/planning/scheduler.py:99-105, 128-132` | 开关读取 + fail-closed 抛错 |
| `app/modules/planning/api.py:582` | 只是把 `scheduler_poc_enabled` 透出到状态接口（只读展示） |
| `app/modules/planning/schemas.py:239` | 响应字段声明 `scheduler_poc_enabled: bool` |
| `tests/modules/test_planning.py:815/825/1111` | 有专门测试 `test_scheduler_poc_must_stay_disabled`，扫描结果里 `scheduler_poc_enabled is False` |
| `offline/fsrs/{cli,params,pipeline,__init__}.py` | 只在文档/提示里提到，用于说明"生产应从这里读 `desired_retention`" |

---

## 4. 隔离证据（5 条互相独立）

### 4.1 AST 扫描：`app/**` 164 个文件，0 违规、0 语法错误
`isolation.py:101-138`：静态 `import` + `importlib.import_module` / `__import__` 字符串字面量一并扫描。结果 `violations: []`、`syntax_errors: []`。
> 这条比 grep 强：注释/日志里出现 `torch` 不会误报，用 `importlib` 动态绕过也会被抓（`test_isolation_scanner_detects_static_and_dynamic_imports` 证明扫描器本身有效）。

### 4.2 精确 grep：仓库无任何 `offline.fsrs` 外部引用
`^\s*(from|import)\s+offline` 在 `app/**` 空；全仓（排除 `offline/fsrs`、`tests`、`.venv`）搜 `offline.fsrs` / `offline-fsrs` 也空。

### 4.3 依赖清单：`pyproject.toml` / `uv.lock` 无 `torch`/`fsrs`
`grep -n "fsrs|torch"` 两者 0 命中。`requirements-offline.txt` 单独存在（且被 `isolation.py:196-206` 反查"必须同时声明 fsrs 和 torch"），生产安装入口是 `uv sync --frozen --no-dev`，只认 pyproject + lock。

### 4.4 运行时真实状态：环境里根本没有 torch / fsrs
```text
$ uv run python -c "import importlib.util as u; print(u.find_spec('torch'), u.find_spec('fsrs'), u.find_spec('fsrs_optimizer'))"
torch None
fsrs None
fsrs_optimizer None
```
即：**本机的 `.venv` 是"干净的生产 venv"**，而 PoC 的 `--dry-run` 在这个 venv 里能跑通 —— 这同时证明了两件事：依赖隔离是真的，离线流程不依赖重依赖。

### 4.5 生产镜像构建路径不引用离线清单
`Dockerfile:26-27` 只 `COPY pyproject.toml uv.lock` 后 `uv sync --frozen --no-dev --no-install-project`；全文件无 `requirements-offline`。镜像注释（`Dockerfile:8-9`）还显式写了"torch 不得进生产镜像"。

### 4.6 运行时加载检查：`app.main` 不拉离线包
```text
$ uv run python -c "import sys; from app.main import app; print([m for m in sys.modules if m.split('.')[0] in ('offline','torch','fsrs','fsrs_optimizer')])"
forbidden_modules_loaded= []
```
导入整个生产 app 后，`offline` / `torch` / `fsrs` / `fsrs_optimizer` 一个都没进 `sys.modules`。

---

## 5. `scheduler_poc.enabled = true` 时的行为（读代码复述）

相关代码：`app/modules/planning/scheduler.py:99-105`（读开关）、`114-134`（唯一会抛错的地方）。

1. **默认是关的**：`app/kernel/config/defaults.json:12-16` 里 `"enabled": false`，且没有任何学段覆盖把它打开（各学段只覆盖 `desired_retention`）。
2. **开关读取**（`poc_enabled`, `scheduler.py:99-105`）：从 space 配置取 `scheduler_poc` 段；是 dict 就取 `enabled`（缺省 `False`），是 bool 就直接用，否则 `False`。**是"缺省关闭"语义，不是"缺省开启"**。
3. **打开后会怎样**（`fixed_interval_due`, `scheduler.py:114-134`）：函数第一件事就是
   ```python
   if self.poc_enabled(ctx):
       raise ValidationFailed(
           "scheduler_poc_enabled",
           "scheduler_poc.enabled 必须为 false：FSRS 不得进入 V1 生产调度",
       )
   ```
   即：**fail-closed**。它不会"切到 FSRS 调度"，而是**直接拒绝计算生产 `due_at`**，抛 `ValidationFailed`（错误码 `scheduler_poc_enabled`）。任何走 `fixed_interval_due` 的路径——包括 `FixedIntervalReviewScheduler.schedule`（`scheduler.py:464`）——都会在算日期之前中断。
4. **因此打开开关的后果是"调度整体不可用 + 显式报错"，不是"悄悄换成 FSRS"**。设计意图写得很清楚：宁可让配置错误炸在脸上，也不允许两套调度器同时算日期（`scheduler.py:123-126`）。
5. **可观测性**：`app/modules/planning/api.py:582` 把 `scheduler_poc_enabled` 暴露在状态响应里（`schemas.py:239`），运维能看出开关被谁打开。
6. **有回归测试兜底**：`tests/modules/test_planning.py:815-825` 的 `test_scheduler_poc_must_stay_disabled` 显式 `set_override(..., {"enabled": True})` 后断言抛错；`:1111` 断言默认状态下 `scheduler_poc_enabled is False`。
7. **FSRS 侧也承认这一点**：`offline/fsrs/__init__.py:3-4` 明写"本包不是生产调度器，`enabled=true` 仍然 fail-closed，FSRS 不参与真实 `due_at`"；`pipeline.py:4` 明写"不碰 `scheduler_poc` 开关"。

**判定：✅ 生产调度不会因 FSRS 而被启用。** 唯一的"软肋"不是代码而是配置面——只要有人能改 `spaces.settings`（或 `defaults.json`），就能把 `enabled` 置 true；但那种情况下系统会**整体拒绝调度并报错**，属于"响亮的失败"，可接受。

---

## 6. 总结论

**✅ 离线可跑且生产隔离（4 项硬证据齐备）**

- **离线可跑**：在**没有 torch / fsrs / fsrs_optimizer** 的干净 venv 里，`--dry-run`（3 卡 8 条记录）退出码 0，产出 JSON + 校准 CSV，指标/基线/判定字段齐全；`--fit builtin` 同样退出码 0。默认 `--fit optimizer` 在缺依赖时给出可读提示并退出码 2（设计内）。
- **生产隔离**：AST 164 文件 0 违规；`app/**` 精确 grep 0 引用；`pyproject` / `uv.lock` 0 命中；`from app.main import app` 后 `offline`/`torch`/`fsrs` 均未进 `sys.modules`；`Dockerfile` 不引用离线清单。
- **调度不启用**：`scheduler_poc.enabled=true` → `ValidationFailed`，fail-closed，不静默双跑。
- **不落库**：`pipeline.py` 只写 2 个文件，`guardrails.writes_database = false` 写进产物。

**为什么不是满分 🟢（三条保留意见）**

1. 「真拟合」路径**零实跑**：本机没有 `torch`/`fsrs-optimizer`，也没有网络去装。本次只验证了"没有它也能跑通"，**没有验证"装上它之后拟合结果是否正确"**。`--fit builtin` 因 8 条 < `min_reviews=50` 也退回了默认参数。所以"FSRS 能提升校准"这个**业务结论完全未被本审计证实**，只有"流水线能跑"被证实。
2. 仓库当前有杂物 `_audit_tax.db` 导致 1 条测试红（与 FSRS 无关，但影响"全绿"结论）。
3. 隔离闸门有两个设计缺口（见 §7 P2-1/P2-2），当前事实无违规，但控制本身不覆盖这些路径。

---

## 7. 问题清单

### P2（建议修，不影响当前结论）

**P2-1 隔离扫描只覆盖 `app/**`，不覆盖同样进生产镜像的 `scripts/`、`migrations/`、`alembic/`**
`isolation.py:223` 只扫 `root / "app"`。生产镜像跑 `alembic upgrade head`（`Dockerfile:58`），迁移脚本也在镜像里，却不在闸门范围内。若有人在 `migrations/` 里 import `torch`，`--check-isolation` 仍然返回 0。
*建议*：把扫描根扩成 `("app", "migrations", "alembic", "scripts")` 并让 `files_checked` 分目录汇报。

**P2-2 闸门禁止 `torch`/`fsrs` 根模块，但**不禁止** `app` import `offline`**
`FORBIDDEN_IMPORT_ROOTS`（`isolation.py:36-42`）里没有 `offline`。也就是说 `app/xxx.py` 里写 `from offline.fsrs.pipeline import run_poc` **不会**被判违规——而"生产完全不引用离线 PoC"正是本次审计要证的性质。当前实测 0 处（§4.2），**事实合规但无自动防线**，将来一次误 merge 就能把离线包接进生产且闸门仍绿。
*建议*：把 `offline` 加入禁止根，或在 `scan_app_imports` 里额外禁 `offline`（并保留一条白名单机制给未来 V2 的显式接入）。

### P3（可选改进）

**P3-1 `checked = 0` 时单调性判 `ok = True`（空洞通过）**
本次 dry-run 里 `rating 单调性: OK（检查 0 档）`：`calibration.rating_monotonicity`（`calibration.py:279-281`）在没有任何档位样本时 `inversions=[]` → `ok=True`。实际含义是"无法判定"。当前被 `insufficient_data` 兜住了（`pipeline.py:270-286` 判定顺序保证样本不足时不判 pass），但**字段本身会误导**读 JSON 的 V2 导入脚本。
*建议*：`checked < 2` 时返回三态（`ok: null` 或 `detail: "insufficient_samples"`），与 `bin_monotonic` 的 1 箱情形一并处理。

**P3-2 `requirements-offline.txt` 的检查是子串匹配，可被注释骗过**
`isolation.py:197-205` 只判 `"fsrs" in text and "torch" in text`（小写后）。一个全是注释、实际没声明的文件也能过。
*建议*：解析非注释行 + 按包名匹配。

**P3-3 `Dockerfile` 的 `COPY . .`（`:30`）会把 `offline/` 源码带进生产镜像**
`.dockerignore` 没有排除 `offline/`。后果有限（依赖没装，`--fit optimizer` 会退出 2；`--dry-run` 能在容器里跑但**不写库、不影响调度**），但"生产镜像里躺着可以跑起来的离线 PoC"不是零风险（例如误把它挂进某个定时任务）。
*建议*：`.dockerignore` 加 `offline/`，或 `COPY` 显式列目录。

**P3-4 `--check-isolation` 的成功文案是硬编码字符串**
`cli.py:242-246` 的三句话是写死的，只有 `files_checked` 是变量。将来给 `scan_dependency_files` 加检查项，文案不会跟着变（虽然 `ok` 判定仍正确）。
*建议*：由 `report["dependency_files"]["checks"]` 渲染文案。

### 环境 / 非 FSRS 问题（记录，不修）

**E-1 仓库里的临时 `.db` 使 1 条测试失败（并发产物，非 FSRS 缺陷）**
`tests/offline/test_fsrs_poc.py:569-575`（`test_backend_tree_has_no_stray_sqlite_databases`）要求 `backend/` 下无 `*.db`。审计期间该目录确实有杂物，而且**在我审计的这几分钟里被换过一次**：

| 时刻 | 文件 | 说明 |
|---|---|---|
| 22:00:55 | `backend\_audit_tax.db`（843,776 B） | 我第一次跑 pytest 时的失败源 |
| 22:02:51 | `backend\dev.db` | 前者消失、后者出现（并发任务在跑）|
| 复核（22:04+） | 仍是 `dev.db` | 重跑该用例依旧 FAILED：`[...\backend\dev.db]` |

两个文件都**不是本次审计产生的**：本次所有命令要么只读（`--check-isolation` / grep / pytest 的 tmp_path 用例），要么只写 `%TEMP%` 下的 JSON/CSV（`--dry-run` / `--fit builtin`），没有任何写库路径；`--from-sqlite` 是只读导出且我未使用。按只读约束我未删除它们。

结论不变：**66 条 FSRS 用例全绿，唯一红的是这条"目录卫生"用例**，它对本仓库并发跑任务时出现的临时 db 极其敏感（CI 上也会偶发红）。清掉 `backend/dev.db` 后应为 67 passed。

**E-2 仓库无 git 基线**
`git status --short` 显示全部为 `??`（未跟踪），无法用 diff 佐证"审计期间无人改动源码"。本次只读声明基于"我只执行了 read/grep/pytest/CLI 这些非写命令"这一事实，而非版本控制证据。

---

## 附录：本次执行的命令清单

| # | 命令 | 退出码 |
|---|---|---|
| 1 | `uv run python -m offline.fsrs.cli --help` | 0 |
| 2 | `uv run python -m offline.fsrs.cli --check-isolation` | 0 |
| 3 | 写 `%TEMP%\fsrs-audit\tiny.csv`（3 卡 8 条）后 `… cli --dry-run --input … --out …` | 0 |
| 4a | `grep -rn "offline" app --include=*.py`（用 `Select-String`） | 10 命中（非 `offline` 包） |
| 4b | `grep -rn "import torch\|from fsrs\|import fsrs" app` | 0（空）|
| 4c | 精确检索 `^\s*(from\|import)\s+offline` / `offline.fsrs` | 0（空）|
| 5a | `grep -n "fsrs\|torch" pyproject.toml uv.lock` | 0（空）|
| 5b | `grep -n "requirements-offline" Dockerfile` | 0（空）|
| 6 | `uv run pytest tests/offline/test_fsrs_poc.py -q` | 1（66 passed / 1 failed，失败为杂物 `.db`）|
| 6' | 同上 `-k "not stray_sqlite"` | 0（66 passed / 1 deselected）|
| 7 | `grep -n "scheduler_poc\|fsrs" app/modules/planning/scheduler.py` | 5 命中（100/102/123/130/131）|
| 补 A | `cli --input … --out …`（默认 `--fit optimizer`） | 2（缺 `fsrs_optimizer`，提示合理）|
| 补 B | `cli --fit builtin --input …` | 0（`builtin-default`，`insufficient_reviews`）|
| 补 C | `python -c "from app.main import app; …sys.modules…"` | 0（被禁模块为空）|
| 补 D | `python -c "importlib.util.find_spec(...)"` | 0（torch/fsrs/fsrs_optimizer 均 None）|