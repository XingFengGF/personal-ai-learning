"""``evaluation`` 模块对外契约 —— **离线**评估唯一入口（项目书 7.6 / 16.2 / 13.1）。

四条不可协商的边界（本模块所有代码共同遵守）：

1. **只离线**：本模块的任何执行路径都不得发起网络请求；``runner`` 只在
   admin 离线接口、CLI 与测试里被触发。**不进在线请求链路**——业务模块
   不允许 ``import app.modules.evaluation`` 的 runner 来算实时状态，实时
   状态只有一个来源：``attempts`` 模块的 Beta 估计器（项目书 7.6）。
2. **不进生产镜像**：可选后端（pyBKT / py-irt / PyEdmine）只登记在
   ``backend/requirements-eval.txt``，``pyproject.toml`` 不引入；``torch``
   不出现在任何依赖清单里（项目书 7.6「torch 依赖隔离」）。
3. **V1 只提供接口**（CONTRACTS §6「V1 不实现训练，只提供接口、三档口径
   与门槛」）：V1 不训练、不拟合任何模型；可选后端在 V1 里只做「可用性
   探测 + 数据格式适配」，真训练留给 V2 离线脚本。
4. **模型导入失败不能让模块导入失败**：可选后端一律懒加载，
   缺失时抛 :class:`OptionalDependencyMissing`，由 runner 降级为
   ``skipped`` 并在报告里写清原因。

三个公共口径（与项目书 7.6 / 16.2 逐字对齐）：

* ``seqEnd5``（用户冷启动）：只用每个用户前 5 次交互做预测；
* ``queNum5``（题目冷启动）：训练集中出现 ≤ 5 次的题目；
* ``double_cold``（双冷）：用户与题目同时处于冷启动。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Sequence


# ---------------------------------------------------------------------------
# 常量与口径
# ---------------------------------------------------------------------------
class ColdStartSplit(str, Enum):
    """三档冷启动口径（直接采用 PyEdmine 定义，项目书 16.2）。"""

    SEQ_END_5 = "seqEnd5"
    QUE_NUM_5 = "queNum5"
    DOUBLE_COLD = "double_cold"


COLD_START_SPLITS: tuple[ColdStartSplit, ...] = (
    ColdStartSplit.SEQ_END_5,
    ColdStartSplit.QUE_NUM_5,
    ColdStartSplit.DOUBLE_COLD,
)

COLD_START_DEFINITIONS: Mapping[str, str] = {
    "seqEnd5": (
        "用户冷启动：只评估每个用户按时间排序后的前 5 次交互（order <= 5），"
        "历史只允许包含这 5 条之前的同一用户事件。"
    ),
    "queNum5": (
        "题目冷启动：只评估在**训练集**中出现次数 <= 5 的题目上的作答；"
        "没有训练集时退化为按评估全集计数（报告会告警）。"
    ),
    "double_cold": (
        "双冷：同时满足 seqEnd5（用户前 5 次交互）与 queNum5（训练集低频题目）。"
    ),
}


class DatasetSource(str, Enum):
    """评估数据集来源。文件来源只允许 CLI（HTTP 不接受任意本地路径）。"""

    DB = "db"
    INLINE = "inline"
    JSONL = "jsonl"
    JSON = "json"
    CSV = "csv"


SUPPORTED_MODELS: tuple[str, ...] = (
    "rule_beta",
    "majority",
    "pybkt",
    "py_irt",
    "pyedmine",
)

LOCAL_MODELS: frozenset[str] = frozenset({"rule_beta", "majority"})
OPTIONAL_MODELS: frozenset[str] = frozenset({"pybkt", "py_irt", "pyedmine"})

#: 指标实现版本；报告里落盘，便于跨版本比较时判断口径是否变化。
METRICS_VERSION = "eval-metrics-v1"
RUNNER_VERSION = "eval-runner-v1"

#: 单项 Bootstrap 默认重采样次数与固定种子（可复现，项目书 7.6「小样本稳定性」）。
DEFAULT_BOOTSTRAP_RESAMPLES = 500
DEFAULT_BOOTSTRAP_SEED = 20260101
DEFAULT_ECE_BINS = 10

#: 冷启动口径的两个魔数（项目书 16.2 / PyEdmine）。
SEQ_COLD_LENGTH = 5
ITEM_COLD_MAX = 5

#: 与 attempts 模块 ``beta-v1`` 对齐的默认半衰期（天）与可信区间质量。
DEFAULT_HALF_LIFE_DAYS = 45.0
CREDIBLE_MASS = 0.90

#: 16.2 模型切换门槛（只用于生成告警，不在这里做放行决定）。
ECE_ABS_LIMIT = 0.05
ECE_RELATIVE_IMPROVEMENT = 0.15
COVERAGE_TOLERANCE = 0.08
MIN_SWITCH_SAMPLE = 500
#: 覆盖率在极小样本上没有统计意义（分箱后每箱 1-2 条），低于该值只报数不告警。
MIN_COVERAGE_SAMPLE = 30


# ---------------------------------------------------------------------------
# 异常（都可被 runner 捕获并降级为 skipped / 可读错误）
# ---------------------------------------------------------------------------
class OptionalDependencyMissing(RuntimeError):
    """离线可选后端未安装。

    **不是** ``ImportError`` 的子类：业务代码不应把它当作导入失败处理，
    runner 只把它当作「该模型降级为 skipped」的信号。
    """

    def __init__(self, backend: str, *, module: str, hint: str = "") -> None:
        self.backend = backend
        self.module = module
        self.hint = hint
        message = f"离线评估后端 {backend!r} 需要可选依赖 {module!r}，当前环境未安装。"
        if hint:
            message = f"{message} 安装方式：{hint}"
        super().__init__(message)


class BackendNotReady(RuntimeError):
    """后端依赖在、但 V1 未实现训练/推理（CONTRACTS §6：V1 只提供接口）。"""

    def __init__(self, backend: str, *, reason: str = "v1_interface_only") -> None:
        self.backend = backend
        self.reason = reason
        super().__init__(
            f"离线评估后端 {backend!r} 在 V1 只提供接口与数据适配，"
            f"训练/推理由 V2 离线脚本实现（reason={reason}）。"
        )


# ---------------------------------------------------------------------------
# 请求 / 报告
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class EvaluationRequest:
    """一次离线评估的完整输入。

    ``records`` / ``dataset_path`` / DB 三选一，由 ``dataset_source`` 决定：

    * ``DB``：从 ``attempt_events`` 导出（只读 ``SELECT``，按 ``space_id`` 过滤）；
    * ``INLINE``：调用方直接给记录（HTTP ``/run`` 只允许这一种或 DB）；
    * ``JSONL`` / ``JSON`` / ``CSV``：本地文件，**仅 CLI**。
    """

    dataset_source: DatasetSource = DatasetSource.DB
    dataset_path: str | None = None
    dataset_name: str | None = None
    records: tuple[Mapping[str, Any], ...] = ()
    models: tuple[str, ...] = ("rule_beta", "majority")
    cold_start_splits: tuple[ColdStartSplit, ...] = COLD_START_SPLITS

    # 抽样 / 过滤
    min_samples: int = 1
    min_samples_per_user: int = 1
    min_samples_per_item: int = 1
    max_records: int = 20000
    space_id: str | None = None
    user_id: str | None = None
    since: datetime | None = None
    until: datetime | None = None

    # 时间切分：None = 不切分（全量按时间顺序滚动评估，无前视泄漏）
    train_fraction: float | None = 0.7
    split_at: datetime | None = None

    # 指标参数
    ece_bins: int = DEFAULT_ECE_BINS
    bootstrap_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS
    seq_cold_length: int = SEQ_COLD_LENGTH
    item_cold_max: int = ITEM_COLD_MAX
    credible_mass: float = CREDIBLE_MASS

    def __post_init__(self) -> None:
        for model in self.models:
            if model not in SUPPORTED_MODELS:
                raise ValueError(
                    f"不支持的评估模型 {model!r}；可选：{', '.join(SUPPORTED_MODELS)}"
                )
        if self.min_samples < 0:
            raise ValueError("min_samples 不能为负")
        if self.train_fraction is not None and not 0.0 < self.train_fraction < 1.0:
            raise ValueError(
                "train_fraction 必须在 (0, 1)；全量滚动评估请传 None"
            )
        if self.ece_bins < 2:
            raise ValueError("ece_bins 至少为 2")
        if self.bootstrap_resamples < 0:
            raise ValueError("bootstrap_resamples 不能为负")

    @property
    def model_names(self) -> tuple[str, ...]:
        return tuple(self.models)


@dataclass(frozen=True, slots=True)
class ModelResult:
    """单个候选模型的评估结果。``status`` 只有 ``ok`` / ``skipped`` 两种。"""

    model_name: str
    status: str = "ok"
    reason: str | None = None
    sample_count: int = 0
    metrics: Mapping[str, float | None] = field(default_factory=dict)
    cold_start: Mapping[str, Mapping[str, float | None]] = field(
        default_factory=dict
    )
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "status": self.status,
            "reason": self.reason,
            "sample_count": self.sample_count,
            "metrics": _floats(self.metrics),
            "cold_start": {
                split: _floats(values) for split, values in self.cold_start.items()
            },
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """一次离线评估的可序列化结果（``POST /run`` 与 CLI 共用）。"""

    dataset_name: str
    dataset_source: str
    sample_count: int
    train_count: int
    test_count: int
    models: tuple[ModelResult, ...]
    cold_start_splits: tuple[str, ...]
    metrics_version: str = METRICS_VERSION
    runner_version: str = RUNNER_VERSION
    duration_ms: float = 0.0
    generated_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    warnings: tuple[str, ...] = ()
    notes: Mapping[str, Any] = field(default_factory=dict)

    def model(self, name: str) -> ModelResult | None:
        for item in self.models:
            if item.model_name == name:
                return item
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_name": self.dataset_name,
            "dataset_source": self.dataset_source,
            "sample_count": self.sample_count,
            "train_count": self.train_count,
            "test_count": self.test_count,
            "models": [item.to_dict() for item in self.models],
            "cold_start_splits": list(self.cold_start_splits),
            "metrics_version": self.metrics_version,
            "runner_version": self.runner_version,
            "duration_ms": round(float(self.duration_ms), 3),
            "generated_at": self.generated_at.isoformat(),
            "warnings": list(self.warnings),
            "notes": dict(self.notes),
        }


def _floats(values: Mapping[str, Any]) -> dict[str, float | None]:
    """把指标值规整成 JSON 安全的 ``float | None``。"""

    cleaned: dict[str, float | None] = {}
    for key, value in values.items():
        if value is None:
            cleaned[str(key)] = None
        elif isinstance(value, bool):
            cleaned[str(key)] = 1.0 if value else 0.0
        else:
            try:
                cleaned[str(key)] = float(value)
            except (TypeError, ValueError):
                cleaned[str(key)] = None
    return cleaned


# ---------------------------------------------------------------------------
# 唯一抽象：EvaluationRunner
# ---------------------------------------------------------------------------
class EvaluationRunner(ABC):
    """离线评估唯一入口（项目书 7.6）。

    刻意**只有一个**方法：``run``。V1 不做 ``shadow_compare`` —— 影子对比
    需要生产窗口数据与放行决策，属于 V2 的运维流程；V1 只产出离线报告。
    """

    @abstractmethod
    async def run(self, request: EvaluationRequest) -> EvaluationReport:
        """执行一次离线评估，返回可序列化报告。

        Raises:
            DatasetError: 数据集为空 / 格式非法 / 切分后无样本（HTTP 422）。
            OptionalDependencyMissing: 由具体模型适配器抛出，runner 负责
                降级为 ``skipped``，不会向上冒泡。
        """


__all__ = [
    "BackendNotReady",
    "COLD_START_DEFINITIONS",
    "COLD_START_SPLITS",
    "COVERAGE_TOLERANCE",
    "CREDIBLE_MASS",
    "ColdStartSplit",
    "DEFAULT_BOOTSTRAP_RESAMPLES",
    "DEFAULT_BOOTSTRAP_SEED",
    "DEFAULT_ECE_BINS",
    "DEFAULT_HALF_LIFE_DAYS",
    "DatasetSource",
    "ECE_ABS_LIMIT",
    "ECE_RELATIVE_IMPROVEMENT",
    "EvaluationReport",
    "EvaluationRequest",
    "EvaluationRunner",
    "ITEM_COLD_MAX",
    "LOCAL_MODELS",
    "METRICS_VERSION",
    "MIN_SWITCH_SAMPLE",
    "MIN_COVERAGE_SAMPLE",
    "ModelResult",
    "OPTIONAL_MODELS",
    "OptionalDependencyMissing",
    "RUNNER_VERSION",
    "SEQ_COLD_LENGTH",
    "SUPPORTED_MODELS",
]