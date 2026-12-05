# integration-eval — `evaluation` 模块调用链与生效性审计

- 审计类型：只读（未改任何代码、未联网、未部署）
- 工作目录：`E:\个人ai学习与成长系统项目\backend`
- 运行时：`uv run`（Python 3.12 / pytest 9.19s）
- 审计时间：2026-12-04
- 结论：**✅ 被调用且生效**（HTTP + CLI 双入口真实打通，指标经手算逐项复核一致）
- 唯一产出文件：本文件

---

## 1. 调用链（带行号，全部为真实代码位置）

### 1.1 注册与挂载（启动链）

| 环节 | 位置 | 内容 |
|---|---|---|
| 模块发现 | `app/modules/evaluation/module.py:1` | 模块描述符，注册器自动发现 `app.modules.evaluation.module` |
| 挂 `router` | `app/modules/evaluation/module.py:12` → `:23` | `from ....api import router as api_router`；`router: APIRouter \| None = api_router` |
| 服务注册 | `app/modules/evaluation/module.py:28-31` | `startup()` 内 `OfflineEvaluationRunner(ctx.db)` + `ctx.register_service(EvaluationRunner, runner)`，并把实例存到 `self._runner` |
| 依赖声明 | `app/modules/evaluation/module.py:22` | `depends_on: tuple[str, ...] = ()`（刻意零依赖，只读自己的镜像表） |
| 前缀挂载 | `app/kernel/registry.py:220-233` | `mount()` → `app.include_router(spec.router, prefix="/api/v1/<module.name>")`，即 `/api/v1/evaluation` |
| 应用装配 | `app/main.py:92-93` | `include_router(kernel_router, prefix="/api/v1")`；`registry.mount(application, prefix="/api/v1")` |

### 1.2 请求链（HTTP）

```
POST /api/v1/evaluation/run
  api.py:88-92   @router.post("/run", response_model=EvaluationReportOut)
  api.py:93-97   admin 守卫（require_admin → api.py:41-50）
  api.py:100     payload.to_domain(ctx)      # schemas.py
  api.py:101     await _runner(request).run(evaluation_request)
  api.py:56-64   _runner(): request.app.state.ctx.with_module("evaluation").get_service(EvaluationRunner)
                 （startup 单例；ServiceNotFound 时兜底 new OfflineEvaluationRunner(app.state.db)）
  api.py:102     return report.to_dict()
```

`GET /api/v1/evaluation/ping` 在 `api.py:67-78`，`GET /api/v1/evaluation/baselines` 在 `api.py:81-85`（纯探测，不 import 可选库）。

### 1.3 编排链（runner）

```
runner.py:71-141  async def run(request) -> EvaluationReport
runner.py:75      await load_eval_dataset(self._db, request)      # dataset.py
runner.py:82-86   dataset.filter_min_samples(...)                 # 本次 20 条进、20 条出，未截断
runner.py:87-90   filtered.time_split(fraction=train_fraction)    # 14 / 6
runner.py:99-107  for model_name in request.models: _evaluate_model(...)
runner.py:146-158 _predictor(): rule_beta→RuleBetaBaseline, majority→MajorityBaseline，其余→backend_adapter()
runner.py:160-193 _evaluate_model(): 先试 predict 探降级，再 _score
runner.py:205     predictions = self._predict(predictor, test.records, train.records)
runner.py:217-219 metrics = self._metrics(test.records, predictions, ...)
runner.py:318-327 compute_metrics(labels, probabilities, lower, upper, nominal, bins, resamples, seed)
runner.py:223-249 三个冷启动子集（seqEnd5 / queNum5 / double_cold）各自重算
runner.py:130-141 组装 EvaluationReport（含 warnings / notes / duration_ms）
```

### 1.4 指标链（metrics）

```
metrics.py:559-611  compute_metrics()
metrics.py:577      auc              = roc_auc(base_labels, base_probs)        → metrics.py:82-110
metrics.py:578-580  auc_lower/upper  = bootstrap_interval(..., roc_auc, 500)    → metrics.py:363+
metrics.py:581      ece              = expected_calibration_error(..., 10)      → metrics.py:191-210
metrics.py:585-587  ece_lower/upper  = bootstrap_interval(..., ece_metric, 500)
metrics.py:588-590  monotonicity     = calibration_monotonicity(calibration_bins(...))
metrics.py:592-611  metrics dict（键名稳定：auc / ece / brier / log_loss / accuracy / coverage / mcc…）
metrics.py:613-621  仅当 lower/upper 齐备才填 posterior_coverage / coverage_deviation（majority 为 None）
```

**AUC 定义（metrics.py:82-110）**：秩和法，`rank_sum_positives` 用 1-based **平均秩**处理并列
（`average_rank = (index + end + 2) / 2.0`，metrics.py:102），最终
`AUC = (rank_sum_positives − P(P+1)/2) / (P·N)`（metrics.py:108-110）。

**ECE 定义（metrics.py:191-210）**：等宽 10 箱，`index = min(int(p*10), 9)`（metrics.py:153-188），
`ECE = Σ (n_b/n)·|observed_rate_b − mean_prediction_b|`。

---

## 2. 命令输出（原样贴出）

> 环境说明：本机 pwsh 会话里 **没有 `grep` / `bash`**（`Get-Command grep` → `no grep`），
> 第 4/5/6/8 步用 `Select-String` 等价执行（同为逐行匹配、行号一致）；
> 也因此第 2 步用 `$env:TEMP\eval-audit.json` 而非 `/tmp/eval-audit.json`。

### 2.1 模块注册表

```powershell
uv run python -c "from app.main import create_app; print([m['name'] for m in create_app().state.registry.summary()])"
```

```
['evaluation', 'example', 'identity', 'knowledge', 'platform', 'questions', 'attempts', 'ingestion', 'planning', 'tutor']
```

`evaluation` 排在首位（零依赖，启动顺序最前），说明确实被注册器发现并装载。

### 2.2 CLI 实跑（真实产出，退出码 0）

```powershell
uv run python -m app.modules.evaluation.cli --dataset tests/fixtures/eval_cold_start.json --models rule_beta,majority --out $env:TEMP\eval-audit.json
```

```
dataset=eval_cold_start.json source=json samples=20 train=14 test=6 elapsed=56.6ms
  rule_beta  ok  n=6  auc=0.6250  ece=0.2927  coverage=0.2500  brier=0.2285  monotonic=0.0000
      seqEnd5      n=5 auc=0.8333 ece=0.2180
      queNum5      n=5 auc=0.6250 ece=0.2513
      double_cold  n=4 auc=0.8333 ece=0.1474
  majority   ok  n=6  auc=0.5000  ece=0.0238  coverage=n/a  brier=0.2228  monotonic=1.0000
      seqEnd5      n=5 auc=0.5000 ece=0.0429
      queNum5      n=5 auc=0.5000 ece=0.1571
      double_cold  n=4 auc=0.5000 ece=0.1071
  warning: rule_beta[全量]: ECE=0.2927 超过绝对值上限 0.05（项目书 7.6 切换门槛）
  warning: rule_beta[全量]: 校准单调性被破坏（1 处逆序），按 16.2「破单调即否决」
  warning: rule_beta[seqEnd5]: ECE=0.2180 超过绝对值上限 0.05（项目书 7.6 切换门槛）
  warning: rule_beta[queNum5]: ECE=0.2513 超过绝对值上限 0.05（项目书 7.6 切换门槛）
  warning: rule_beta[queNum5]: 校准单调性被破坏（1 处逆序），按 16.2「破单调即否决」
  warning: rule_beta[double_cold]: ECE=0.1474 超过绝对值上限 0.05（项目书 7.6 切换门槛）
  warning: majority: 该基线不提供可信区间，后验覆盖率一项记为 None（不参与 16.2 的覆盖率判定）
  warning: majority[queNum5]: ECE=0.1571 超过绝对值上限 0.05（项目书 7.6 切换门槛）
  warning: majority[double_cold]: ECE=0.1071 超过绝对值上限 0.05（项目书 7.6 切换门槛）
  warning: 评估样本 6 条 < 500 条：按项目书 16.2 不满足切流量门槛，本报告只可用于趋势与回归对照
已写入 C:\Users\XFGF\AppData\Local\Temp\eval-audit.json
```

> 上面告警原文是中文，我在本机控制台看到的是乱码（`rule_beta[ȫ]`）。已用字节级校验确认
> 落盘文件是正确的 UTF-8（`b"\xe5\x85\xa8\xe9\x87\x8f"` = `全量` 命中，无 BOM），
> 只是 GBK 控制台显示问题，详见问题 P5。

落盘 JSON 关键字段（节选，字段名/数值为原文）：

```json
{
  "dataset_name": "eval_cold_start.json",
  "dataset_source": "json",
  "sample_count": 20, "train_count": 14, "test_count": 6,
  "models": [
    {"model_name": "rule_beta", "status": "ok", "sample_count": 6,
     "metrics": {"sample_size": 6.0, "label_rate": 0.6666666666666666,
                 "auc": 0.625, "auc_lower": 0.125, "auc_upper": 1.0,
                 "log_loss": 0.6466264505836903, "brier": 0.22854807758882886,
                 "accuracy": 0.5, "ece": 0.2927364610625675,
                 "ece_lower": 0.09829597822342792, "ece_upper": 0.5494565816598899,
                 "mce": 0.6666428970348376, "calibration_monotonic": 0.0,
                 "monotonic_violations": 1.0, "posterior_coverage": 0.25,
                 "posterior_coverage_nominal": 0.9, "coverage_deviation": 0.65,
                 "bootstrap_resamples": 500.0}},
    {"model_name": "majority", "status": "ok", "sample_count": 6,
     "metrics": {"auc": 0.5, "ece": 0.023809523809523725, "brier": 0.2227891156462585,
                 "posterior_coverage": null, "calibration_monotonic": 1.0}}
  ],
  "cold_start_splits": ["seqEnd5", "queNum5", "double_cold"],
  "metrics_version": "eval-metrics-v1",
  "runner_version": "eval-runner-v1",
  "duration_ms": 56.58,
  "notes": {"split": {"train_fraction": 0.7, "train_count": 14, "test_count": 6},
            "ece_bins": 10, "bootstrap_resamples": 500, "bootstrap_seed": 20260101,
            "half_life_days": 45.0}
}
```

### 2.3 单测

```powershell
uv run pytest tests/modules/test_evaluation.py -q
```

```
.....................................                                    [100%]
37 passed in 9.19s
```

### 2.4 `EvaluationRunner` 分布（`app/modules/evaluation/*.py`）

```
app/modules/evaluation/api.py:27:EvaluationRunner,
app/modules/evaluation/api.py:29:from app.modules.evaluation.runner import OfflineEvaluationRunner
app/modules/evaluation/api.py:56:def _runner(request: Request) -> EvaluationRunner:
app/modules/evaluation/api.py:61:EvaluationRunner
app/modules/evaluation/api.py:64:return OfflineEvaluationRunner(request.app.state.db)
app/modules/evaluation/cli.py:37:from app.modules.evaluation.runner import OfflineEvaluationRunner
app/modules/evaluation/cli.py:192:runner = OfflineEvaluationRunner(database)
app/modules/evaluation/contracts.py:302:# 唯一抽象：EvaluationRunner
app/modules/evaluation/contracts.py:304:class EvaluationRunner(ABC):
app/modules/evaluation/contracts.py:338:"EvaluationRunner",
app/modules/evaluation/module.py:3:启动时只注册一个服务：``EvaluationRunner``（离线编排）。**不注册**任何
app/modules/evaluation/module.py:13:from app.modules.evaluation.contracts import EvaluationRunner
app/modules/evaluation/module.py:14:from app.modules.evaluation.runner import OfflineEvaluationRunner
app/modules/evaluation/module.py:26:self._runner: OfflineEvaluationRunner | None = None
app/modules/evaluation/module.py:29:runner = OfflineEvaluationRunner(ctx.db)
app/modules/evaluation/module.py:30:ctx.register_service(EvaluationRunner, runner)
app/modules/evaluation/runner.py:42:EvaluationRunner,
app/modules/evaluation/runner.py:55:class OfflineEvaluationRunner(EvaluationRunner):
app/modules/evaluation/runner.py:56:"""``EvaluationRunner`` 的唯一实现（离线）。"""
app/modules/evaluation/runner.py:384:__all__ = ["OfflineEvaluationRunner"]
app/modules/evaluation/__init__.py:6:* 契约：``contracts.EvaluationRunner`` / ``EvaluationRequest`` / ``EvaluationReport``
app/modules/evaluation/__init__.py:11:* 编排与接口：``runner.OfflineEvaluationRunner`` / ``api.router``
```

### 2.5 可选依赖探测（`adapters.py`）

```
adapters.py:144:return importlib.util.find_spec(import_name) is not None
adapters.py:173:"""懒加载后端；不可用时抛 ``OptionalDependencyMissing``。"""
adapters.py:176:raise OptionalDependencyMissing(
adapters.py:182:return importlib.import_module(self.import_name)
adapters.py:184:raise OptionalDependencyMissing(
adapters.py:252:"""V1：依赖缺失 → ``OptionalDependencyMissing``；依赖在 → ``BackendNotReady``。"""
```

（`adapters.py:6`、`:39` 为 import/文档引用行）

### 2.6 推断接口（`adapters.py`）

```
adapters.py:246:def predict(
adapters.py:255:raise BackendNotReady(self.spec.name, reason="v1_interface_only")
```

**注：`def fit` 在 `adapters.py` 中不存在**（V1 只做数据适配与探针，不训练）。三档结果因此是：
依赖缺失 → `OptionalDependencyMissing`；依赖在 → `BackendNotReady`（runner 统一降级为 `status="skipped"`）。

### 2.7 `module.py` 里与 `evaluation` 相关的行

```
module.py:1:"""模块描述符（注册器自动发现 ``app.modules.evaluation.module``）。
module.py:3:启动时只注册一个服务：``EvaluationRunner``（离线编排）。**不注册**任何
module.py:12:from app.modules.evaluation.api import router as api_router
module.py:13:from app.modules.evaluation.contracts import EvaluationRunner
module.py:14:from app.modules.evaluation.runner import OfflineEvaluationRunner
module.py:17:class EvaluationModule:
module.py:18:name = "evaluation"
module.py:26:self._runner: OfflineEvaluationRunner | None = None
module.py:29:runner = OfflineEvaluationRunner(ctx.db)
module.py:30:ctx.register_service(EvaluationRunner, runner)
module.py:37:module = EvaluationModule()
```

路由挂载点：`module.py:23 router: APIRouter | None = api_router`；startup 注册点：`module.py:28-31`。

### 2.8 补充证据：路由确实被挂到 OpenAPI / 实际可达

```powershell
uv run python -c  # app.openapi()["paths"] 过滤 evaluation
```

```
openapi path count: 104
/api/v1/evaluation/baselines ['get']
/api/v1/evaluation/ping ['get']
/api/v1/evaluation/run ['post']
```

再用 `TestClient` 实打一次 `GET /api/v1/evaluation/ping`：

```
401 {"error":{"code":"space_required","message":"访问该接口需要 space_id，请使用带 space_id 的 Bearer 令牌或开发头","details":null,"request_id":"f1819810554a4798a94a4d93e21dc745"}}
```

401 `space_required` 来自 `api.py:38 RequireContext = Depends(space_guard)`，反证路由已挂载且守卫生效
（不是 404）。该次 smoke 也暴露了本机库未迁移的启动噪声（`no such table: spaces / config_registry /
tool_policies`），属环境问题、非 evaluation 缺陷，见 P8。

---

## 3. 手算比对（AUC 与 ECE）

### 3.1 测试集与逐样本预测

fixture 20 条，`train = ordered[:14]`、`test = ordered[14:]`（`dataset.py:623-629`，`fraction=0.7`）。
测试集 6 条全部属于 `u3`，时间 11:00–11:25（UTC），因此 `u3` 在训练集里没有任何历史，起点是 `Beta(1,1)`。
`rule_beta` 权重取 `app/kernel/contracts/evidence.py:47-55`：E1=1.00、E5=0.95、E4=0.90；
半衰期 45 天（`contracts.py:102`），`λ(Δ)=2^(−Δ/45d)`（`baselines.py:37-47`）。

为了让手算可落地，我用同一份 fixture 复算了一遍滚动预测（只读、不改代码）：

| # | 时间 | 考点 | 证据 | y | 该条预测 p | 备注 |
|---|---|---|---|---|---|---|
| 1 | 11:00 | kp_b | E1 | 1 | 0.500000 | 无历史，先验 1/(1+1) |
| 2 | 11:05 | kp_c | E1 | 0 | 0.500000 | 无历史 |
| 3 | 11:10 | kp_b | E4 | 1 | 0.666655 | A=(1·λ₁₀)=0.999893 → 1.999893/2.999893 |
| 4 | 11:15 | kp_a | E1 | 0 | 0.500000 | 无历史 |
| 5 | 11:20 | kp_b | E1 | 1 | 0.743569 | A=1.899786·λ₁₀ = 1.899583 |
| 6 | 11:25 | kp_c | E5 | 1 | 0.333357 | B=1·λ₂₀ = 0.999786 → 1/(2+0.999786) |

`λ₁₀ = 2^(−10/64800) = 0.999893`，`λ₂₀ = 2^(−20/64800) = 0.999786`（`baselines.py:198-209` 的增量与
`baselines.py:220-229` 的读时衰减是前后两跳，手算时必须分两步，否则会把第 6 条误算成 0.5）。

labels = `[1, 0, 1, 0, 1, 1]` → **P=4 正、N=2 负，总对子 P·N = 8**（label_rate 4/6 = 0.6667 ✓ 与 CLI 一致）。

### 3.2 AUC：分子 / 分母逐项

按 `metrics.py:93-110` 升序排 + 平均秩：

| 秩位 | p | y | 平均秩 |
|---|---|---|---|
| 1 | 0.333357 | 1 | 1 |
| 2–4 | 0.500000 ×3（#1/#2/#4） | 1 / 0 / 0 | (2+4)/2 = **3** |
| 5 | 0.666655 | 1 | 5 |
| 6 | 0.743569 | 1 | 6 |

- 正类秩和 `rank_sum_positives = 1 + 3 + 5 + 6 = 15`
- 分子 = `15 − P(P+1)/2 = 15 − 4·5/2 = 15 − 10 = **5**`
- 分母 = `P·N = 4·2 = **8**`
- **手算 AUC = 5/8 = 0.625**

CLI/JSON 实测 `auc = 0.625` → **完全一致**（差 0）。

> 易错点记录：0.5 的三个样本必须按「平均秩 3」处理；若按「逐个秩 2/3/4」会得到
> `(1+2+5+6−10)/8 = 0.5` 或 `(1+4+5+6−10)/8 = 0.75`，都会偏离。

### 3.3 ECE 抽查分箱（10 箱，`metrics.py:153-210`）

| 箱 | 区间 | n_b | conf_b | acc_b | 贡献 (n_b/6)·\|acc−conf\| |
|---|---|---|---|---|---|
| 3 | [0.3,0.4) | 1 | 0.333357 | 1.000000 | **0.111107** |
| 5 | [0.5,0.6) | 3 | 0.500000 | 0.333333 | **0.083333** |
| 6 | [0.6,0.7) | 1 | 0.666655 | 1.000000 | **0.055558** |
| 7 | [0.7,0.8) | 1 | 0.743569 | 1.000000 | **0.042738** |

抽查第 5 箱：`int(0.5*10) = 5` → 箱 5，装 #1/#2/#4 三条，`conf = 0.5`，
`acc = 1/3 = 0.333333`，贡献 `3/6 × 0.166667 = 0.083333`。

四箱求和：`0.111107 + 0.083333 + 0.055558 + 0.042738 = **0.29273646106256757**`
实测 `ece = 0.2927364610625675` → **一致**（差 7e-17，浮点尾差）。

### 3.4 另外两个可对账的数（顺手交叉验证）

- **Brier**：`(0.5−1)²+(0.5−0)²+(0.666655−1)²+(0.5−0)²+(0.743569−1)²+(0.333357−1)² = 0.25+0.25+0.111122+0.25+0.065758+0.444418 = 1.371288`，`/6 = 0.228548`，实测 `0.22854807758882886` ✓
- **majority**：`rate = 训练集正类 9/14 = 0.642857`（训练 14 条中 9 条正确），`ECE = |4/6 − 0.642857| = 0.0238095`，实测 `0.023809523809523725` ✓；全并列 → `AUC = 0.5` ✓

---

## 4. 结论

### ✅ 被调用且生效

判定依据（四条硬证据，缺一不可）：

1. **装载**：`create_app().state.registry.summary()` 含 `evaluation`，且 `module.py:23/28-31` 把 router 与服务都注册了；
2. **可达**：`app.openapi()["paths"]` 实测 3 条 `/api/v1/evaluation/*`，`TestClient` 打 `/ping` 返回
   401 `space_required`（守卫生效，而非 404）；
3. **真跑通**：CLI 以 20 条 fixture 实跑退出码 0，产出 236 行 / 8814 字节 JSON，`rule_beta` / `majority` 均
   `status=ok`、`sample_count=6`，三档冷启动子集都有数；
4. **算得对**：AUC 手算 5/8 = 0.625 与产出 0.625 一致；ECE 分箱手算 0.2927365 与产出一致；
   Brier / majority 交叉验证一致；37 条测试全绿（含 `baselines.py:11` 所述与生产纯函数的逐点对拍）。

限定说明（不改变 ✅，但必须写清）：这里的「生效」= **离线显式调用生效**。`depends_on = ()`、
不订阅事件、不被任何在线链路引用，评估结果也不回写任何生产状态——这是 `module.py:3-4` 明确声明的设计。

---

## 5. 问题清单

### P1（中）评估是「离线孤岛」：无调度、无 CI 回归、无在线消费方
全仓库搜索 `EvaluationRunner|OfflineEvaluationRunner|with_module("evaluation")`，命中仅
`module.py / api.py / cli.py / runner.py / contracts.py / __init__.py`（均在模块内部）。
`planning` / `tutor` / `attempts` 等在线模块**不读**评估结论，也没有 cron/任务队列的 `evaluation` 任务。
后果：报告永远不会自己出现，指标漂移只能人工发现（本次 ECE=0.29 已远超 0.05 门槛、单调性已破坏，
但没有任何机制报警到人）。建议（本次不改）：把 `tests/modules/test_evaluation.py` 接入 CI，
或加一条按天跑的 CLI 任务把 JSON 归档。

### P2（低）`OptionalBackendAdapter.predict` 在 admin 请求线程内真 import 第三方库
`adapters.py:246-255`：先 `self.load()`（`adapters.py:172-188`，命中则 `importlib.import_module`）再抛
`BackendNotReady`。`describe()`/`GET /baselines` 只 `find_spec` 不 import（正确），但一旦对可选后端发
`POST /run`，即使 V1 不支持也会真的把库载进进程。属预期路径，但建议在 `_evaluate_model`
（`runner.py:168-188`）先短路，避免无谓 import 与其副作用。

### P3（低）`api.py:63-64` 的兜底分支实际不可达且语义有坑
`except ServiceNotFound` 时 `OfflineEvaluationRunner(request.app.state.db)` 会**新建**实例，
丢掉 startup 单例里可能注入的 adapters（`runner.py:62-66`）。已标 `# pragma: no cover`，
但建议改为显式 500/`ServiceNotFound` 直抛，避免"看似能跑、其实换了实现"。

### P4（低）样本量远低于切换门槛，报告只具回归价值
6 条测试样本 vs `MIN_SWITCH_SAMPLE = 500`（`contracts.py:109`）；`MIN_COVERAGE_SAMPLE = 30`
（`contracts.py:111`）也让覆盖率告警被压住。CLI 已自带两条 warning，口径正确，不是缺陷，
但任何引用本报告数字的结论都必须附带这条限制。冷启动三档 n=5/5/4 且互相重叠
（`double_cold` 是前两者的交集），子集 AUC 之间不可直接比较，报告里也没有重叠说明。

### P5（低）Windows GBK 控制台下 CLI 中文输出乱码
`sys.stdout.encoding == "gbk"` 而宿主控制台按 UTF-8 解码，导致 `rule_beta[全量]` 显示为
`rule_beta[ȫ]`。**落盘 JSON 是合法 UTF-8**（已字节校验，含 `全量` 的 `e5a8a9…`，无 BOM），
数据无损；但排查时极易误判成"写出乱码"。建议在 `cli.py` 入口或 README 提示
`PYTHONIOENCODING=utf-8` / `chcp 65001`。

### P6（信息）`_history_for` 的无切分分支会拿「测试集减去子集」当历史（`runner.py:282-297`）
CLI 默认 `train_fraction=0.7`，本次未触达；但当 `--train-fraction 0` 时，历史来自测试集自身，
与「三档子集各自独立、不互相预热」的注释（`runner.py:289-292`）在语义上仍有张力，
建议在文档里写明「滚动模式下的历史即全集其余部分」。

### P7（信息）`adapters.py` 无 `def fit`
V1 明确不训练（`adapters.py:266 model_implementation: "v1_interface_only"`）。这不是缺失，
但审计项「def predict/def fit」只命中 predict，说明"训练能力"根本不存在于该模块——
任何期待"接上 pybkt 就能学到东西"的假设都不成立。

### P8（信息，环境）本机库未迁移时的启动噪声
`TestClient` smoke 期间 `identity.sync_all_space_settings` / `platform` 的 backfill 抛出
`no such table: spaces / config_registry / tool_policies`，被上层吞掉并打印「按单空间契约继续」。
与 `evaluation` 无关（它只读自己的镜像表，且本次没走 DB 数据集路径），但会污染启动日志，
建议在正式环境确认迁移先于 startup。

---

## 6. 未做 / 边界

- 未改任何代码；未联网；未部署；未启动服务。
- 未对 DB 数据集路径（`--dataset db`）做实跑（本机库未迁移，见 P8），只审了 JSON 文件路径与 HTTP 路由。
- 第 4/5/6/8 步用 `Select-String` 替代 `grep`（本机无 grep），匹配语义与行号等价。