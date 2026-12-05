# 离线评估（offline evaluation）

> 对应项目书 **7.6 `EvaluationRunner`**（离线评估唯一入口）、**16.2 认知状态与冷启动**
> （三档口径 + 模型切换门槛）、**13.1 A 类：认知诊断与知识追踪**（PyEdmine / pyBKT /
> py-irt 的定位与许可）。
>
> 代码位置：`backend/app/modules/evaluation/`；
> 可选依赖登记：`backend/requirements-eval.txt`；
> 测试：`backend/tests/modules/test_evaluation.py`。

---

## 1. 定位与四条硬边界

| 做什么 | 不做什么 |
|---|---|
| 离线跑规则贝叶斯 / 多数类基线，产出 AUC、log loss、Brier、ECE、后验覆盖率、校准单调性与三档冷启动指标 | **不进在线请求链路**：`attempts` 模块的 Beta 估计器仍是唯一的实时状态来源 |
| 从 `attempt_events` **只读**导出数据集；支持 JSONL / JSON / CSV 外部数据 | **不写库**：不 `INSERT/UPDATE/DELETE` 任何表，`dataset.py` 只发 `SELECT` |
| 懒加载 pyBKT / py-irt / PyEdmine，缺依赖降级为 `skipped` | **不训练**：V1 只提供接口与数据适配（CONTRACTS §6），训练是 V2 离线脚本 |
| 给出 ECE / 覆盖率 / 单调性门槛的**告警**，供 V2 切流量决策 | **不发任何网络请求**：CLI 与接口都不拉外部数据，PyEdmine 的 dataset 下载脚本不在本模块 |

四条不能碰的边界（违反就会在 CI 或评审被拦）：

1. `evaluation` **不在生产链路**：业务模块禁止 import 本模块的 runner 去算实时状态。
2. **可选后端不进生产镜像**：只登记在 `requirements-eval.txt`，`pyproject.toml` 不引用；
   `torch` 不出现在任何清单里（项目书 7.6「torch 依赖隔离」）。
3. **模块导入零副作用**：没装 pyBKT 也能 `from app.main import create_app`；
   缺依赖只让对应模型 `skipped`。
4. **HTTP 不接受本地文件路径**：`POST /run` 只允许 `db` / `inline` 两种数据源，
   避免把「读服务器任意文件」做成 admin 能力；文件来源只走 CLI。

---

## 2. 快速开始

```bash
cd backend

# 1) 只跑本地基线（不需要装任何可选库）
uv run python -m app.modules.evaluation.cli \
  --dataset tests/fixtures/eval_cold_start.json \
  --models rule_beta,majority \
  --out /tmp/eval-report.json

# 2) 从库里导出真实数据（只读；强烈建议带 --space-id）
uv run python -m app.modules.evaluation.cli \
  --dataset db --space-id <space-uuid> \
  --models rule_beta,majority --train-fraction 0.7 \
  --min-samples 100 --out /tmp/eval-db.json

# 3) 看可选后端装没装（不会 import 它们，只看 find_spec）
uv run python -m app.modules.evaluation.cli --check-backends
```

退出码：`0` 成功（报告已写），`1` 任何失败（文件不存在、数据集为空、未知模型、
口径非法、数据库不可达）。失败只打一行可读原因到 stderr，不输出堆栈。

不用建表、不用起服务：`--dataset db` 走的是 `Settings().database_url`，只发 `SELECT`。

---

## 3. 指标公式

全部实现是**纯 Python**（`metrics.py`，无 numpy / scipy / sklearn），输入真实标签
`y ∈ {0,1}` 与预测概率 `p`。样本上无法定义的指标返回 `None`，**不要用 0 顶替**：
AUC=0 的含义是「比随机还差」，会和「无定义」混淆。

| 指标 | 公式 | 说明 |
|---|---|---|
| AUC | Mann–Whitney 秩和：`(Σ rank⁺ − n⁺(n⁺+1)/2) / (n⁺·n⁻)`，并列概率取平均秩 | 单一类别 → `None`；常数预测 → 0.5 |
| log loss | `−mean[y·ln p + (1−y)·ln(1−p)]`，`p` 夹到 `[1e-12, 1−1e-12]` | 越小越好 |
| Brier | `mean[(p − y)²]` | 概率均方误差 |
| ECE | 等宽 10 箱：`Σ (n_b/n)·|acc_b − conf_b|` | 给出 bootstrap 95% 区间（下界判定） |
| MCE | `max_b |acc_b − conf_b|` | 最坏一箱，比 ECE 保守 |
| 后验覆盖率 | 见下 | 与标称 `0.90` 的**绝对**偏差 ≤ 0.08 |
| 校准单调性 | 按预测概率升序，`acc_b` 必须单调不减 | **破单调即否决**，与 AUC 高低无关 |
| Cohen's κ | `(p_o − p_e)/(1 − p_e)` | 诊断一致性；与多数类基线对比 |
| Bootstrap | percentile，每指标独立 `random.Random(seed)` | 同 seed 逐位可复现 |

### 3.1 后验覆盖率为什么按箱算

`[5%, 95%]` 是**概率空间**里的可信区间，而结局是 0/1 点质量：任何落在 `(0,1)`
内部的区间都装不下 0 或 1，逐条「命中率」恒为 0，指标直接退化。所以采用项目书
16.2「95% 区间实际覆盖真值的比例」的可计算代理：

1. 按预测概率等宽分箱（`n_bins`，默认 10）；
2. 每箱取**平均区间** `[mean_lo, mean_hi]` 与**实测通过率** `acc`；
3. `acc ∈ [mean_lo, mean_hi]` 记该箱命中；覆盖率 = 命中箱数 / 非空箱数。

窄区间 + 实测率在区间外 = 「假装很确定」，会被抓出来（这正是 StanBKT 想解决的
问题，项目书 7.6）。分箱后每箱只有 1–2 条时覆盖率没有统计意义，因此
`sample_size < 30` 只报数、不产告警（`MIN_COVERAGE_SAMPLE`）。

### 3.2 ECE 的「相对降 15%」口径

项目书统一约定：`(baseline − candidate)/baseline ≥ 0.15` **且** 切换后绝对值
`≤ 0.05`，两者都要满足，并用 **bootstrap 95% 区间的下界**判定。本模块只**报告**
这两个数（`ece`、`ece_lower`、`ece_upper`）与告警，**不做放行决定**——放行属于
V2 的影子运行流程。

---

## 4. 冷启动三档口径（逐字实现）

| 档 | 定义 | 实现 |
|---|---|---|
| `seqEnd5` | 用户冷启动：只用每个用户**前 5 次交互**做预测 | 评估子集 = `order <= 5` 的记录；历史只有这些记录之前的同用户事件 |
| `queNum5` | 题目冷启动：**训练集**中出现 **≤ 5 次**的题目 | 先按时间切分得到 `train`，统计 `question_id` 频次，评估子集 = 测试集中题目频次 ≤ 5 的记录 |
| `double_cold` | 用户与题目双冷 | `order <= 5` **且** 题目在训练集频次 ≤ 5 |

三个定义都来自 PyEdmine（项目书 7.6 / 16.2），两个魔数写
`SEQ_COLD_LENGTH = 5`、`ITEM_COLD_MAX = 5`，可由请求参数覆盖（`seq_cold_length` /
`item_cold_max`）。

### 4.1 `order` 是什么

`order` = **该用户序列里的 1-based 交互序号**，由加载器在**加载时一次性**计算并
固化：按 `(createdAt, 显式 order, 原始行号)` 排序后编号。后续的
`filter_min_samples` / `time_split` / 冷启动子集**绝不重算** `order`——否则
`seqEnd5` 会随切分漂移，三档之间也不再可比。

### 4.2 三个容易踩的坑

1. **没有训练集时**（`--train-fraction 0`）：`queNum5` 退化为按评估全集计数，
   报告 note 会写「无训练集，按评估集计数」，请勿据此做正式结论。
2. **冷启动子集不互相预热**：三档子集各自独立计算，只用 `train` 作历史；
   测试集内部不互相喂状态，避免口径互相污染。
3. **切分后测试集为空** → 直接 422（`invalid_dataset`），不会静默出全 0 报告。

---

## 5. 数据来源与字段

### 5.1 字段

| 字段 | 别名（CSV/JSON/inline 都接受） | 必填 | 说明 |
|---|---|---|---|
| `userId` | `user_id` / `user` / `uid` | ✅ | 用户标识 |
| `questionId` | `question_id` / `question` / `item_id` | ✅ | 题目标识 |
| `knowledgePointId` | `knowledge_point_id` / `kp_id` | — | 缺省时基线按 `(user, question)` 分组 |
| `evidenceType` | `evidence_type` / `type` | — | `E1`…`E6`，默认 `E1`；非法值直接报错 |
| `isCorrect` | `is_correct` / `correct` / `label` | ✅ | 必须是布尔/0/1/true/false |
| `createdAt` | `created_at` / `timestamp` / `ts` | — | ISO8601 或 epoch 秒 |
| `order` | `seq` / `sequence` / `index` | — | 只用于同刻事件的稳定排序 |
| `spaceId` | `space_id` | — | 透传，便于回溯 |

时间戳**全部缺失**时按「序号秒」合成单调时间轴（`1970-01-01 + order 秒`），
并在报告 note 里注明；**部分缺失**直接报错，不猜。

### 5.2 从库里导出真实数据

`dataset.py` 用一张独立的**只读镜像 Table**（`ATTEMPT_EVENTS_READ`）描述
`attempt_events` 需要的 8 列，放在自己的 `MetaData` 里：不参与 `create_all`、
不影响迁移、也不需要 import `attempts` 的内部实现（模块边界只允许对方
`contracts`，而它没有暴露事件列表）。

手工导一份 SQL 也可以（只读）：

```sql
SELECT user_id, question_id, knowledge_point_id, evidence_type,
       is_correct, created_at, space_id
FROM attempt_events
WHERE space_id = :space_id
ORDER BY created_at ASC, attempt_id ASC;
```

把结果导出成 JSONL / CSV，再 `--dataset <file>` 即可。注意：

* **务必按 space 过滤**（项目书 16.3：跨 space 泄露必须为 0）；CLI 不给
  `--space-id` 时会在报告里写一条「导出跨 space 事件」的 note，仅限离线排障。
* `--max-records`（默认 20000）命中上限时报告会告警「样本被截断」。
* 一次评估不会改任何数据；重复跑结果一致（除非数据变了）。

### 5.3 HTTP 接口

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/v1/evaluation/ping` | 需 space | 冒烟 |
| `GET` | `/api/v1/evaluation/baselines` | 需 space | 本地基线 + 三档口径 + 可选后端可用性（纯探测） |
| `POST` | `/api/v1/evaluation/run` | **admin** | 跑一次评估，返回报告 |

`POST /run` 的请求体（`dataset_source` 只允许 `db` / `inline`）：

```json
{
  "dataset_source": "db",
  "models": ["rule_beta", "majority"],
  "cold_start_splits": ["seqEnd5", "queNum5", "double_cold"],
  "train_fraction": 0.7,
  "min_samples": 100,
  "bootstrap_resamples": 500,
  "bootstrap_seed": 20260101,
  "ece_bins": 10
}
```

`db` 来源**强制按请求上下文里的 `space_id`** 过滤；`inline` 用于外部数据与回归
用例（单次最多 5000 条）。错误一律走统一错误信封：

| 场景 | 状态码 | `code` |
|---|---|---|
| 非 admin | 403 | `admin_required` |
| 空数据集 / 切分后无样本 / 行格式非法 | 422 | `invalid_dataset` |
| 传了 `dataset_path`（HTTP 不允许） | 422 | `file_source_not_allowed` |
| 未知模型 | 422 | `unsupported_model` |
| 未知冷启动口径 | 422 | `unsupported_cold_start_split` |

---

## 6. 报告怎么读

```json
{
  "dataset_name": "eval_cold_start.json",
  "dataset_source": "json",
  "sample_count": 20, "train_count": 14, "test_count": 6,
  "models": [
    {
      "model_name": "rule_beta", "status": "ok", "reason": null,
      "sample_count": 6,
      "metrics": {"auc": 0.0, "log_loss": 0.69, "brier": 0.25,
                   "ece": 0.5, "ece_lower": 0.4, "ece_upper": 0.6,
                   "posterior_coverage": 1.0, "posterior_coverage_nominal": 0.9,
                   "coverage_deviation": 0.1, "calibration_monotonic": 1.0,
                   "monotonic_violations": 0.0, "...": "..."},
      "cold_start": {"seqEnd5": {"...": "..."}, "queNum5": {"...": "..."},
                      "double_cold": {"...": "..."}},
      "warnings": ["..."]
    }
  ],
  "cold_start_splits": ["seqEnd5", "queNum5", "double_cold"],
  "metrics_version": "eval-metrics-v1",
  "runner_version": "eval-runner-v1",
  "warnings": ["..."], "notes": {"...": "..."}
}
```

* `status = "skipped"` 的模型仍有 `reason`（缺依赖 / V1 未实现训练），**不是错误**；
* `warnings` 是给人看的结论提示（ECE 超 0.05、单调性破坏、覆盖率偏移、样本 < 500、
  可选后端缺失、数据被截断），**不是**自动放行/拦截器；
* `metrics_version` / `runner_version` 落盘，跨版本比较前先看这两个值。

---

## 7. 接 pyBKT / py-irt / PyEdmine

### 7.1 安装（只在一台离线评估机）

```bash
cd backend
uv pip install -r requirements-eval.txt   # 需要联网，生产镜像不装
```

`requirements-eval.txt` 是**唯一权威**：版本约束写在文件里，代码不写死。
`adapters.requirement_line()` 直接从该文件读安装说明，`/baselines` 把它原样
返回给前端。

| 后端 | 状态 | 许可 | 定位 |
|---|---|---|---|
| `rule_beta` | V1 已实现 | 自研 | 所有比较的锚 |
| `majority` | V1 已实现 | 自研 | 「全猜多数类」基线 / κ 对照 |
| `pybkt` | V1 仅接口 | MIT | V2 首选，版本须 ≥ 1.5 |
| `py_irt` | V1 仅接口 | MIT | 题目参数标定 |
| `pyedmine` | V1 仅接口 | 未核实 | 统一实验底座、三档口径 |

### 7.2 许可与「只读不复制」

* **不 vendoring 任何上游代码**：适配器只做数据转换，不复制算法实现。
* 首次 `import` 前，把上游 `LICENSE` 原文归档到 `docs/licenses/`，并在 CI
  白名单显式登记（项目书 13.1 对 EduCDM 的同类要求）。
* PyEdmine 的许可证在项目书里**未核实**：归档完成前只允许离线研究，不得
  把它产出的参数直接进生产。

### 7.3 现状：V1 只做「探测 + 数据适配」

```python
from app.modules.evaluation.adapters import PyBKTAdapter

adapter = PyBKTAdapter()
adapter.is_available()          # bool，内部只做 importlib.util.find_spec
payload = adapter.convert(records, history=history)
# {"backend": "pybkt",
#  "format": "long_table(user_id, skill_name, correct)",
#  "interactions": [...],   # 统一长表（含 is_evaluated 标记）
#  "rows": [[user, skill, 0/1], ...],
#  "counts": {...}, "split": None}
adapter.predict(records)        # 依赖缺失 → OptionalDependencyMissing
                                # 依赖在   → BackendNotReady(reason="v1_interface_only")
```

runner 捕获这两个异常后把模型标成 `skipped` 并写原因——这就是「装不装都不影响
模块可用」的实现方式。V2 要做的事：在 `PyBKTAdapter.predict` 里调用
`pyBKT.Model.fit`，输入就是 `convert()` 已经产出的 `rows`；三档口径与指标、报告
结构**不需要改**。

---

## 8. V1 结论怎么用于 V2 模型切换门槛

项目书 16.2 的切流量门槛，逐条对应到本模块的输出：

| 门槛 | 报告里看哪里 |
|---|---|
| 三档（seqEnd5 / queNum5 / double_cold）**全部**优于规则基线 | 每个模型 `cold_start.<档>.*` 与 `rule_beta` 同档对比 |
| ECE 相对降 ≥ 15% **且** 绝对值 ≤ 0.05 | `metrics.ece` / `ece_lower`（**下界判定**）对比基线；告警会直接写出超限 |
| 后验覆盖率与标称 95% 偏差 ≤ 8 个百分点 | `posterior_coverage` 与 `posterior_coverage_nominal`、`coverage_deviation` |
| 校准单调性不破 | `calibration_monotonic == 1.0`、`monotonic_violations == 0` |
| 评估集 ≥ 500 条独立作答 | `test_count`；小于 500 时报告直接告警「不满足切流量门槛」 |
| 影子运行 ≥ 2 周 | **本模块不管**：影子对比需要生产窗口数据，属 V2 运维流程 |
| StanBKT 只作校准参照、不参与切流量 | 它的价值体现在 `posterior_coverage`，不是 AUC |

**建议的 V2 流程**（不改本模块代码即可执行）：

1. 用 `--dataset db --space-id <x> --train-fraction 0.7` 导出并跑一次 V1 基线，
   把报告存档（`metrics_version` 变了就不能直接比）；
2. 装上 pyBKT 后重跑同一条命令，`--models rule_beta,pybkt`，对比三档；
3. 只有在 **三档全胜 + ECE 双口径达标 + 覆盖率达标 + 单调性不破 + 样本 ≥ 500**
   时才进入影子阶段；
4. 影子阶段结束后再按 16.2 的放行流程切换——**本模块永远不自动改生产**。

---

## 9. 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `status=skipped`，`reason` 提到 `OptionalDependencyMissing` | 没装可选库，正常。按 `install_hint` 装，或在 `requirements-eval.txt` 补一行 |
| `reason` 提到 `v1_interface_only` | 库装了，但 V1 不训练——这是 CONTRACTS §6 的规定，不是 bug |
| `auc` 是 `null` | 样本只有单一类别；先确认评估集里正负样本都有 |
| `ece` 很大、`calibration_monotonic = 0` | 基线校准不佳或样本太少；小样本（<30）别读覆盖率 |
| 422 `invalid_dataset` | 空数据集 / 切分后测试集空 / 行格式非法。错误消息里有行号与原因 |
| CLI 退出码 1 但没有堆栈 | 设计如此：CLI 只输出一行可读原因 |
| `--dataset db` 报连接错误 | 检查 `APP_DATABASE_URL`；离线评估不建表，库必须已迁移 |

---

## 10. 测试与验收

```bash
cd backend
uv run pytest tests/modules/test_evaluation.py -q
uv run python -m app.modules.evaluation.cli --help
uv run python -m scripts.check_boundaries
uv run python -c "from app.main import create_app; print([m['name'] for m in create_app().state.registry.summary()])"
```

测试覆盖（37 个用例，全部合成数据、无网络、不依赖可选库）：

* AUC / log loss / Brier / ECE 在已知小样本上的手算值；
* bootstrap 固定种子逐位可复现、区间上下界合理；
* 后验覆盖率（宽区间命中 / 窄区间落空 / 两箱一命中）；
* 校准单调性：完美校准通过、反向校准告警；
* 冷启动三档各一个用例，且三档子集互不相同；
* 数据集时间切分、最小样本过滤、JSONL/CSV 加载、坏行报错；
* `RuleBetaBaseline` 与 `attempts.estimator` 的纯函数**逐点对拍**（概率、区间、衰减）；
* 可选后端缺失 → `skipped` 而不抛；
* CLI 端到端（tmp 文件、报告落盘、退出码 0/1）与 `--help`；
* `/run` 非 admin 403、空数据集 422、文件路径拒绝、DB 来源端到端与 space 隔离。

---

## 11. V1 明确不做（遗留）

1. **不训练/不推理**任何可选后端（V2 离线脚本）；
2. **无 `shadow_compare`**：影子对比需要生产窗口数据与放行决策，属 V2；
3. **无跨学段（middle / high / college）分组报告**：当前数据集没有学段字段，
   要补需要 `attempt_events` 或题库侧的学段快照，属于内核/题库的改动，需要
   单独派单；
4. **无小样本稳定性（多 seed 方差）汇总**：单次运行只用一个 bootstrap seed，
   多 seed 扫描建议在 V2 的批处理脚本里循环 `bootstrap_seed` 实现；
5. **Alembic / 新表**：本模块不建表、不写库，因此没有迁移。