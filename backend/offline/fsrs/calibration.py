"""校准曲线、ECE / MCE、单调性检查（纯 Python，无 numpy）。

两种检查，**不要混为一谈**：

1. **校准曲线（calibration curve）** —— 把预测保持率分箱，比较每箱的
   平均预测与平均实际通过率。指标：``ECE``（样本加权平均绝对误差）、
   ``MCE``（最大箱误差）、``log_loss``、``brier``。数据源是
   ``builtin.replay_sequences`` 产出的 ``Observation``。
   单调性检查在这里的含义是：预测更高的箱，实际通过率也应该更高
   （否则说明模型/参数在数据上是反着的）。

2. **rating 档位单调性** —— 项目书 3027 的否决条件："Easy 档实际通过率低于
   Good 档 = 映射错误"。这里的"实际通过率"不能取本次 rating（Again 按定义
   就是失败，桶内通过率恒为 0/1，检查会退化成恒真），而是取**该次复习之后
   同卡的下一复习是否通过**（``rating_pass_pairs``）。这是映射质量的真实
   信号，但会被历史间隔长度混淆（历史间隔来自固定间隔策略，不是 FSRS 排的），
   所以结论要写成"疑似"并要求影子运行复核。

两条检查任一不过，按项目书 13.3 的处置是**回退固定间隔 + 结构性 boost**，
不是调参硬上。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, Iterable, Sequence

from .records import Observation, RatingMappingError, ReviewSequence

__all__ = [
    "Bin",
    "MonotonicityResult",
    "brier_score",
    "calibration_bins",
    "expected_calibration_error",
    "log_loss",
    "maximum_calibration_error",
    "rating_monotonicity",
    "rating_pass_pairs",
    "rating_pass_rates",
    "bin_monotonicity",
    "summarize",
]

#: 概率裁剪，避免 log(0)。1e-12 对应单条样本 27.6 nats 惩罚，足够区分好坏。
EPS: Final[float] = 1e-12


@dataclass(frozen=True, slots=True)
class Bin:
    """一个等宽预测箱。"""

    index: int
    lower: float
    upper: float
    count: int
    mean_predicted: float | None
    mean_actual: float | None

    @property
    def gap(self) -> float:
        if self.mean_predicted is None or self.mean_actual is None:
            return 0.0
        return abs(self.mean_actual - self.mean_predicted)

    def as_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "lower": round(self.lower, 6),
            "upper": round(self.upper, 6),
            "count": self.count,
            "mean_predicted": None
            if self.mean_predicted is None
            else round(self.mean_predicted, 6),
            "mean_actual": None if self.mean_actual is None else round(self.mean_actual, 6),
        }


@dataclass(frozen=True, slots=True)
class MonotonicityResult:
    ok: bool
    checked: int
    inversions: tuple[dict[str, object], ...]
    detail: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "checked": self.checked,
            "inversions": list(self.inversions),
            "detail": self.detail,
        }


def _pairs(observations: Iterable[Observation]) -> list[tuple[float, int]]:
    return [(obs.predicted, obs.actual) for obs in observations]


def log_loss(observations: Sequence[Observation]) -> float:
    """二元交叉熵（越小越好）。空集返回 0.0。"""

    pairs = _pairs(observations)
    if not pairs:
        return 0.0
    total = 0.0
    for predicted, actual in pairs:
        p = min(max(predicted, EPS), 1.0 - EPS)
        total += -(actual * math.log(p) + (1 - actual) * math.log(1.0 - p))
    return total / len(pairs)


def brier_score(observations: Sequence[Observation]) -> float:
    """Brier 分数 = mean((p - y)^2)（越小越好）。"""

    pairs = _pairs(observations)
    if not pairs:
        return 0.0
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs)


def calibration_bins(
    observations: Sequence[Observation],
    *,
    n_bins: int = 10,
) -> list[Bin]:
    """等宽分箱：``[i/n, (i+1)/n)``，p == 1.0 落进最后一箱。"""

    if n_bins < 1:
        raise RatingMappingError(f"n_bins 必须 >= 1，收到 {n_bins!r}")
    buckets: list[list[tuple[float, int]]] = [[] for _ in range(n_bins)]
    for predicted, actual in _pairs(observations):
        index = min(int(predicted * n_bins), n_bins - 1)
        buckets[index].append((predicted, actual))

    bins: list[Bin] = []
    for index, items in enumerate(buckets):
        count = len(items)
        bins.append(
            Bin(
                index=index,
                lower=index / n_bins,
                upper=(index + 1) / n_bins,
                count=count,
                mean_predicted=(
                    sum(p for p, _ in items) / count if count else None
                ),
                mean_actual=(sum(a for _, a in items) / count if count else None),
            )
        )
    return bins


def expected_calibration_error(bins: Sequence[Bin]) -> float:
    """ECE = Σ (n_b / N) * |acc_b - conf_b|；空箱不参与。"""

    total = sum(bin_.count for bin_ in bins)
    if total == 0:
        return 0.0
    return sum(bin_.count * bin_.gap for bin_ in bins) / total


def maximum_calibration_error(bins: Sequence[Bin]) -> float:
    """MCE = max_b |acc_b - conf_b|（只看非空箱）。"""

    gaps = [bin_.gap for bin_ in bins if bin_.count]
    return max(gaps) if gaps else 0.0


def bin_monotonicity(
    bins: Sequence[Bin],
    *,
    tolerance: float = 0.05,
) -> MonotonicityResult:
    """校准曲线单调性：实际通过率应随预测箱单调不减。

    ``tolerance`` 允许小幅抖动（小样本箱天然噪声大）；超过即记为倒挂。
    """

    checked = [bin_ for bin_ in bins if bin_.count]
    inversions: list[dict[str, object]] = []
    previous: Bin | None = None
    for bin_ in checked:
        assert bin_.mean_actual is not None
        if previous is not None:
            assert previous.mean_actual is not None
            if bin_.mean_actual < previous.mean_actual - tolerance:
                inversions.append(
                    {
                        "previous_bin": previous.index,
                        "previous_actual": round(previous.mean_actual, 6),
                        "bin": bin_.index,
                        "actual": round(bin_.mean_actual, 6),
                        "drop": round(previous.mean_actual - bin_.mean_actual, 6),
                    }
                )
        previous = bin_
    return MonotonicityResult(
        ok=not inversions,
        checked=len(checked),
        inversions=tuple(inversions),
        detail=(
            "校准曲线单调"
            if not inversions
            else "校准曲线出现倒挂：预测更高的箱反而通过率更低，模型/参数不可信"
        ),
    )


def rating_pass_pairs(
    sequences: Sequence[ReviewSequence],
) -> list[tuple[int, int]]:
    """``(本次 rating, 下一次复习是否通过)``；每张卡最后一条没有后继。"""

    pairs: list[tuple[int, int]] = []
    for sequence in sequences:
        records = sequence.records
        for current, following in zip(records, records[1:]):
            pairs.append((current.rating, following.outcome))
    return pairs


def rating_pass_rates(
    pairs: Sequence[tuple[int, int]],
    *,
    min_samples: int = 5,
) -> dict[int, dict[str, float | int]]:
    """各 rating 档位的观测通过率；样本 < ``min_samples`` 标 ``low_sample``。"""

    buckets: dict[int, list[int]] = {1: [], 2: [], 3: [], 4: []}
    for rating, outcome in pairs:
        buckets.setdefault(rating, []).append(outcome)
    result: dict[int, dict[str, float | int]] = {}
    for rating, outcomes in buckets.items():
        count = len(outcomes)
        result[rating] = {
            "count": count,
            "pass_rate": (sum(outcomes) / count) if count else 0.0,
            "low_sample": int(count < min_samples),
        }
    return result


def rating_monotonicity(
    pairs: Sequence[tuple[int, int]],
    *,
    min_samples: int = 5,
    tolerance: float = 0.02,
) -> MonotonicityResult:
    """项目书 3027 的否决条件：Again ≤ Hard ≤ Good ≤ Easy 的实测通过率。

    只用样本量 >= ``min_samples`` 的档位比较（小样本档位的不确定性会制造
    假倒挂，那种情况应该在报告里写"样本不足"，而不是判失败）。
    """

    rates = rating_pass_rates(pairs, min_samples=min_samples)
    usable = [
        (rating, data)
        for rating, data in sorted(rates.items())
        if data["count"] >= min_samples
    ]
    inversions: list[dict[str, object]] = []
    previous: tuple[int, dict[str, float | int]] | None = None
    for rating, data in usable:
        if previous is not None:
            previous_rate = float(previous[1]["pass_rate"])
            current_rate = float(data["pass_rate"])
            if current_rate < previous_rate - tolerance:
                inversions.append(
                    {
                        "previous_rating": previous[0],
                        "previous_pass_rate": round(previous_rate, 6),
                        "rating": rating,
                        "pass_rate": round(current_rate, 6),
                        "drop": round(previous_rate - current_rate, 6),
                    }
                )
        previous = (rating, data)
    return MonotonicityResult(
        ok=not inversions,
        checked=len(usable),
        inversions=tuple(inversions),
        detail=(
            "档位通过率单调"
            if not inversions
            else "rating 档位通过率倒挂：按 13.3 判定映射错误，应回退固定间隔"
        ),
    )


def summarize(
    observations: Sequence[Observation],
    *,
    n_bins: int = 10,
) -> dict[str, object]:
    """一次算齐校准指标（JSON 友好）。"""

    bins = calibration_bins(observations, n_bins=n_bins)
    actual_rate = (
        sum(obs.actual for obs in observations) / len(observations)
        if observations
        else 0.0
    )
    mean_predicted = (
        sum(obs.predicted for obs in observations) / len(observations)
        if observations
        else 0.0
    )
    return {
        "observations": len(observations),
        "mean_predicted": round(mean_predicted, 6),
        "mean_actual": round(actual_rate, 6),
        "log_loss": round(log_loss(observations), 6),
        "brier": round(brier_score(observations), 6),
        "ece": round(expected_calibration_error(bins), 6),
        "mce": round(maximum_calibration_error(bins), 6),
        "bins": [bin_.as_dict() for bin_ in bins],
        "bin_monotonic": bin_monotonicity(bins).as_dict(),
    }