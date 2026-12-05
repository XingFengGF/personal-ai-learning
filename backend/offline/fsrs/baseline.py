"""固定间隔基线：与 FSRS 在同一批观测上比 log loss / Brier。

基线要回答的问题不是"正确率多少"，而是"**不用任何记忆模型**，仅凭现行
固定间隔策略产生的历史数据，能把'下一次复习是否通过'预测到多准"。因此
这里给两个基线，都在**训练切分**上拟合、在**测试切分**上打分，与 FSRS 的
``Observation`` 完全同一批行、同一个 ``actual``：

``constant``
    预测 = 训练集通过率（无信息基线）。它是最硬的底线：FSRS 连它都赢不了，
    说明参数或映射有问题，不该启用。

``interval_bucket``
    预测 = 训练集里"实际间隔天数"落在同一箱的通过率（0–1 / 1–3 / 3–7 /
    7–14 / 14–30 / 30–60 / 60+ 天）。这才是"固定间隔策略自己的保持率
    曲线"：它只用间隔，不建模 S/D，是 FSRS 的直接对手。
    箱内样本不足时退回全局通过率（``fallback``），避免小箱给极端概率。

**两个基线都做 Laplace 平滑**（``SMOOTHING = 1.0``，即 ``(通过数+1)/(样本数+2)``）。
这不是可有可无的细节：经验通过率恰好等于 1.0 时，测试集只要出现一次失败，
log loss 就是 ``-ln(1e-12) ≈ 27.6`` nats/条，一个 18 条的测试集会被单条样本
抬到 1.6——基线被人为做差，FSRS 反而显得赢麻了，对比失去意义。平滑让
"5/5 全过"读作 0.857 而不是 1.0，与 0/1 封顶的极端值拉开距离。``as_dict()``
会把 ``smoothing`` 一并写进报告，保证口径可复算。

两句必须写进文档的话：

* 历史间隔是**固定间隔策略排的**，所以 ``interval_bucket`` 在观测到间隔
  上有信息优势；FSRS 若只是打平，也说明"还没证明能换"，按 13.3 不应启用。
* 同保持率下的实际复习量（项目书 3025 的第三个指标）本 PoC **没有**实现，
  需要影子运行拿到真实复习日程后才有意义，列为 V2 接入前置项。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Final, Sequence

from . import calibration
from .records import Observation, RatingMappingError

__all__ = [
    "ConstantBaseline",
    "IntervalBucketBaseline",
    "INTERVAL_EDGES",
    "INTERVAL_LABELS",
    "MIN_BUCKET_SAMPLES",
    "SMOOTHING",
    "compare_baselines",
]

#: 间隔分箱边界（天）。最后一段是 60 天以上（含）。
INTERVAL_EDGES: Final[tuple[float, ...]] = (0.0, 1.0, 3.0, 7.0, 14.0, 30.0, 60.0)
INTERVAL_LABELS: Final[tuple[str, ...]] = (
    "0-1d",
    "1-3d",
    "3-7d",
    "7-14d",
    "14-30d",
    "30-60d",
    "60d+",
)

#: 箱内最少样本，低于则退回全局通过率。
MIN_BUCKET_SAMPLES: Final[int] = 5

#: Laplace 平滑强度：``(hits + S) / (n + 2S)``。见模块 docstring 的说明。
SMOOTHING: Final[float] = 1.0


def _smoothed_rate(hits: int, count: int) -> float:
    """``(hits + 1) / (count + 2)``，永不返回 0 或 1。"""

    return (hits + SMOOTHING) / (count + 2.0 * SMOOTHING)


@dataclass(frozen=True, slots=True)
class ConstantBaseline:
    """无信息基线：永远预测训练集通过率（Laplace 平滑后）。"""

    rate: float

    @classmethod
    def fit(cls, observations: Sequence[Observation]) -> "ConstantBaseline":
        if not observations:
            raise RatingMappingError("基线拟合需要至少一条观测")
        hits = sum(obs.actual for obs in observations)
        return cls(rate=_smoothed_rate(hits, len(observations)))

    def predict(self, observation: Observation) -> float:
        return self.rate

    def as_dict(self) -> dict[str, object]:
        return {"kind": "constant", "smoothing": SMOOTHING, "rate": round(self.rate, 6)}


@dataclass(frozen=True, slots=True)
class IntervalBucketBaseline:
    """按实际间隔天数分箱的经验保持率（固定间隔策略自己的曲线）。"""

    rates: tuple[float, ...]
    counts: tuple[int, ...]
    fallback: float

    @staticmethod
    def bucket_index(elapsed_days: float) -> int:
        days = max(float(elapsed_days), 0.0)
        for index in range(len(INTERVAL_EDGES) - 1):
            if days < INTERVAL_EDGES[index + 1]:
                return index
        return len(INTERVAL_EDGES) - 1

    @classmethod
    def fit(cls, observations: Sequence[Observation]) -> "IntervalBucketBaseline":
        if not observations:
            raise RatingMappingError("基线拟合需要至少一条观测")
        buckets: list[list[int]] = [[] for _ in INTERVAL_LABELS]
        for observation in observations:
            buckets[cls.bucket_index(observation.elapsed_days)].append(observation.actual)
        fallback = _smoothed_rate(
            sum(obs.actual for obs in observations), len(observations)
        )
        rates: list[float] = []
        counts: list[int] = []
        for items in buckets:
            counts.append(len(items))
            if len(items) >= MIN_BUCKET_SAMPLES:
                rates.append(_smoothed_rate(sum(items), len(items)))
            else:
                rates.append(fallback)
        return cls(rates=tuple(rates), counts=tuple(counts), fallback=fallback)

    def predict(self, observation: Observation) -> float:
        return self.rates[self.bucket_index(observation.elapsed_days)]

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": "interval_bucket",
            "smoothing": SMOOTHING,
            "fallback": round(self.fallback, 6),
            "buckets": [
                {
                    "label": label,
                    "samples": count,
                    "rate": round(rate, 6),
                }
                for label, count, rate in zip(INTERVAL_LABELS, self.counts, self.rates)
            ],
        }


def _predictions(
    observations: Sequence[Observation],
    predict: Callable[[Observation], float],
) -> list[Observation]:
    return [replace(observation, predicted=predict(observation)) for observation in observations]


def compare_baselines(
    train: Sequence[Observation],
    test: Sequence[Observation],
    *,
    n_bins: int = 10,
) -> dict[str, object]:
    """在训练集拟合、测试集打分；返回两个基线的指标字典。

    ``interval_bucket`` 是**参考基线**（现行固定间隔策略自己的保持率曲线），
    项目书 13.3 的"ECE 相对降幅 ≥15%"以它为分母；``constant`` 只作为
    "连模型都没有"的下限对照。两者都用同一批测试观测与同一套指标函数，
    因此和 FSRS 的 ``evaluation`` 可直接逐项相减。
    """

    constant = ConstantBaseline.fit(train)
    interval_bucket = IntervalBucketBaseline.fit(train)

    result: dict[str, object] = {}
    for name, baseline in (
        ("constant", constant),
        ("interval_bucket", interval_bucket),
    ):
        predicted = _predictions(test, baseline.predict)
        metrics = calibration.summarize(predicted, n_bins=n_bins)
        result[name] = {
            "reference": name == "interval_bucket",
            "fit": baseline.as_dict(),
            "metrics": {
                "observations": metrics["observations"],
                "mean_predicted": metrics["mean_predicted"],
                "mean_actual": metrics["mean_actual"],
                "log_loss": metrics["log_loss"],
                "brier": metrics["brier"],
                "ece": metrics["ece"],
            },
        }
    return result