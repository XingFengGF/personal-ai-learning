# `evaluation` — 离线评估

离线评估唯一入口（项目书 7.6 / 16.2 / 13.1）：从 `attempt_events` 或外部数据
算出 AUC / log loss / Brier / ECE / 后验覆盖率 / 校准单调性，并按 PyEdmine 三档
冷启动口径（`seqEnd5` / `queNum5` / `double_cold`）分别报告。

## 边界

- **做**：数据集导出（只读 `SELECT`）、时间切分、最小样本过滤、纯 Python 指标、
  规则贝叶斯基线（`beta-v1` 公式复算）、多数类基线、可选后端懒加载探测与数据
  格式适配、CLI、admin 离线接口。
- **不做**：不训练、不推理（V1 只提供接口，CONTRACTS §6）、不写库、不建表、
  不发网络请求、不进在线请求链路、不自动切换生产模型。
- **不引入**：`torch` / `numpy` / `scipy` / `sklearn`；可选后端只登记在
  `backend/requirements-eval.txt`，不写进 `pyproject.toml`。
- HTTP 接口**不接受**本地文件路径：数据只来自库（按 `space_id` 过滤）或 inline
  记录；文件来源走 CLI。

## 对外服务（`startup` 注册）

| 契约 | 实现 | 用途 |
|---|---|---|
| `app.modules.evaluation.contracts.EvaluationRunner` | `runner.OfflineEvaluationRunner` | `run(request) -> EvaluationReport` |

## REST（挂载于 `/api/v1/evaluation`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/ping` | 冒烟 |
| GET | `/baselines` | 本地基线 + 三档口径 + 可选后端可用性（`v1_interface_only`） |
| POST | `/run` | admin 专属；`dataset_source=db|inline`，返回报告 |

## 算法口径

- **只读导出**：独立 MetaData 里的 `ATTEMPT_EVENTS_READ` 镜像 8 列，不参与建表、
  不 import `attempts` 内部实现（边界只允许对方 `contracts`）。
- **`order`**：用户内 1-based 交互序号，加载时一次算定，切分/过滤**绝不重算**。
- **时间切分**：`fraction` 或 `at`；`None` = 不切分（全量滚动评估，无前视泄漏）。
- **三档冷启动**：`seqEnd5` = `order <= 5`；`queNum5` = **训练集**频次 ≤ 5 的题目；
  `double_cold` = 两者同时。无训练集时 `queNum5` 退化为按评估集计数并写 note。
- **规则贝叶斯**：`Beta(1,1)` 先验、只有 E1/E4/E5 进后验、六档权重取 kernel 常量、
  `A ← A·λ + w·y`、`λ(Δ)=2^(−Δ/H)`、`[5%,95%]` 分位区间；与 `attempts.estimator`
  的纯函数在测试里**逐点对拍**。
- **后验覆盖率**：按预测概率分箱，比较箱内平均区间与实测通过率（二值结局下逐条
  命中率会退化，口径见 `docs/integrations/offline_evaluation.md` §3.1）。

## 可选后端

`adapters.py` 用 `importlib.util.find_spec` 探测、`importlib.import_module` 懒加载：
缺依赖抛 `OptionalDependencyMissing`，依赖在但 V1 不训练抛 `BackendNotReady`，
runner 两种都降级为 `status="skipped"` 并写 `reason`。安装说明从
`requirements-eval.txt` 读取（代码不写死版本）。许可证：只读不复制，首次 import
前把上游 LICENSE 归档到 `docs/licenses/`。

## 测试入口

```bash
cd backend
uv run pytest tests/modules/test_evaluation.py -q
uv run python -m app.modules.evaluation.cli --help
```

合成数据全部在 `tests/fixtures/eval_*.json`：`eval_basic.json`（CLI/加载）、
`eval_cold_start.json`（三档口径手算）、`eval_invalid.json`（坏行报错）。

## 扩展点

- **V2 训练**：在 `PyBKTAdapter.predict` 里调上游 `fit`，输入用现成的
  `convert()` 输出；三档口径、指标与报告结构不用改。
- **新指标**：加在 `metrics.compute_metrics` 的字典里，并补一条手算测试。
- **新冷启动口径**：`contracts.ColdStartSplit` + `dataset.EvalDataset.cold_start_subset`
  各加一处，并在 `COLD_START_DEFINITIONS` 写清定义。