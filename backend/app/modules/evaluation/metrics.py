"""纯 Python 指标实现（无 numpy / scipy / sklearn，项目书 7.6 / 16.2）。

所有函数都是**纯函数**：输入两个等长序列（真实标签 ``0/1`` 与预测概率），
输出 ``float | None``。``None`` 表示该指标在当前样本上不可计算（例如只有
单一类别时 AUC 无定义），调用方必须原样保留 ``None``，不要用 0 顶替——0 在
AUC 上是「比随机还差」的意思，会误导模型切换判断。

实现口径（与项目书 7.6 评估维度逐条对应）：

* **AUC**：Mann–Whitney U 秩和统计量，并列预测概率取平均秩；
* **log loss**：``−mean[y·ln p + (1−y)·ln(1−p)]``，``p`` 先夹到 ``[ε, 1−ε]``；
* **Brier**：``mean[(p − y)²]``；
* **ECE**：等宽分箱（默认 10 箱），``Σ (n_b/n)·|acc_b − conf_b|``；
* **后验覆盖率**：``mean[lo_i <= y_i <= hi_i]``，并与标称质量比较偏差；
* **校准单调性**：按预测概率分箱后，实际通过率必须单调不减，
  **破单调即否决**（项目书 16.2）；
* **Bootstrap 区间**：固定种子的 percentile bootstrap，用于「以下界判定」
  的 ECE 相对降幅门槛（项目书 7.6 口径统一）。

Beta 分位数（``beta_cdf`` / ``beta_ppf`` / ``beta_interval``）与
``attempts.estimator`` 使用同一算法（Lentz 连分式 + 二分）。模块边界禁止
``import app.modules.attempts.estimator``，所以这里**重复实现**一份，只用于
离线复算；``tests/modules/test_evaluation.py`` 里有一条对拍测试，用生产
纯函数验证两者数值一致。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Callable, Sequence

_EPS = 1e-12
_LOG_EPS = 1e-12


# ---------------------------------------------------------------------------
# 基础校验
# ---------------------------------------------------------------------------
def _pairs(
    labels: Sequence[int],
    probabilities: Sequence[float],
) -> list[tuple[int, float]]:
    if len(labels) != len(probabilities):
        raise ValueError(
            f"labels 与 probabilities 长度不一致：{len(labels)} != {len(probabilities)}"
        )
    pairs: list[tuple[int, float]] = []
    for label, prob in zip(labels, probabilities):
        value = 0 if int(label) == 0 else 1
        pairs.append((value, float(prob)))
    return pairs


def accuracy(
    labels: Sequence[int],
    probabilities: Sequence[float],
    *,
    threshold: float = 0.5,
) -> float | None:
    """二分类准确率（``p >= threshold`` 判为 1）。"""

    pairs = _pairs(labels, probabilities)
    if not pairs:
        return None
    hits = sum(1 for label, prob in pairs if (1 if prob >= threshold else 0) == label)
    return hits / len(pairs)


def label_rate(labels: Sequence[int]) -> float | None:
    """正类基线比例（用于多数类基线与样本均衡检查）。"""

    if not labels:
        return None
    return sum(1 for label in labels if int(label) == 1) / len(labels)


# ---------------------------------------------------------------------------
# AUC（秩和，处理并列）
# ---------------------------------------------------------------------------
def roc_auc(labels: Sequence[int], probabilities: Sequence[float]) -> float | None:
    """ROC AUC；单一类别时返回 ``None``。"""

    pairs = _pairs(labels, probabilities)
    if not pairs:
        return None
    positives = sum(1 for label, _ in pairs if label == 1)
    negatives = len(pairs) - positives
    if positives == 0 or negatives == 0:
        return None

    ranked = sorted(pairs, key=lambda item: item[1])
    rank_sum_positives = 0.0
    index = 0
    total = len(ranked)
    while index < total:
        end = index
        while end + 1 < total and ranked[end + 1][1] == ranked[index][1]:
            end += 1
        # 1-based 平均秩：index+1 .. end+1
        average_rank = (index + end + 2) / 2.0
        for position in range(index, end + 1):
            if ranked[position][0] == 1:
                rank_sum_positives += average_rank
        index = end + 1

    return (rank_sum_positives - positives * (positives + 1) / 2.0) / (
        positives * negatives
    )


# ---------------------------------------------------------------------------
# 概率类指标
# ---------------------------------------------------------------------------
def log_loss(labels: Sequence[int], probabilities: Sequence[float]) -> float | None:
    """二元 log loss（自然对数）。"""

    pairs = _pairs(labels, probabilities)
    if not pairs:
        return None
    total = 0.0
    for label, prob in pairs:
        clipped = min(max(prob, _LOG_EPS), 1.0 - _LOG_EPS)
        total += -math.log(clipped) if label == 1 else -math.log1p(-clipped)
    return total / len(pairs)


def brier_score(labels: Sequence[int], probabilities: Sequence[float]) -> float | None:
    """Brier 分数：``mean[(p − y)²]``，越小越好。"""

    pairs = _pairs(labels, probabilities)
    if not pairs:
        return None
    return sum((prob - label) ** 2 for label, prob in pairs) / len(pairs)


# ---------------------------------------------------------------------------
# 校准：分箱、ECE、MCE、单调性
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class CalibrationBin:
    """一个等宽分箱的统计量（``lower``/``upper`` 为左闭右开，最后一箱右闭）。"""

    index: int
    lower: float
    upper: float
    count: int
    mean_prediction: float
    observed_rate: float


def calibration_bins(
    labels: Sequence[int],
    probabilities: Sequence[float],
    *,
    n_bins: int = 10,
) -> tuple[CalibrationBin, ...]:
    """等宽分箱；只返回非空箱，按箱下标升序。"""

    if n_bins < 2:
        raise ValueError("n_bins 至少为 2")
    pairs = _pairs(labels, probabilities)
    if not pairs:
        return ()

    buckets: dict[int, list[tuple[int, float]]] = {}
    for label, prob in pairs:
        clipped = min(max(prob, 0.0), 1.0)
        index = min(int(clipped * n_bins), n_bins - 1)
        buckets.setdefault(index, []).append((label, clipped))

    width = 1.0 / n_bins
    bins: list[CalibrationBin] = []
    for index in sorted(buckets):
        items = buckets[index]
        count = len(items)
        bins.append(
            CalibrationBin(
                index=index,
                lower=index * width,
                upper=(index + 1) * width,
                count=count,
                mean_prediction=sum(prob for _, prob in items) / count,
                observed_rate=sum(label for label, _ in items) / count,
            )
        )
    return tuple(bins)


def expected_calibration_error(
    labels: Sequence[int],
    probabilities: Sequence[float],
    *,
    n_bins: int = 10,
) -> float | None:
    """ECE：分箱后 ``Σ (n_b/n)·|acc_b − conf_b|``。"""

    bins = calibration_bins(labels, probabilities, n_bins=n_bins)
    if not bins:
        return None
    total = sum(item.count for item in bins)
    if total == 0:
        return None
    return (
        sum(
            item.count / total * abs(item.observed_rate - item.mean_prediction)
            for item in bins
        )
    )


def maximum_calibration_error(
    labels: Sequence[int],
    probabilities: Sequence[float],
    *,
    n_bins: int = 10,
) -> float | None:
    """MCE：最大单箱校准偏差（比 ECE 更保守，记录用）。"""

    bins = calibration_bins(labels, probabilities, n_bins=n_bins)
    if not bins:
        return None
    return max(abs(item.observed_rate - item.mean_prediction) for item in bins)


@dataclass(frozen=True, slots=True)
class MonotonicityReport:
    """校准单调性结果；``violations`` 是 ``(前箱置信, 前箱实测, 后箱置信, 后箱实测)``。"""

    monotonic: bool
    violations: tuple[tuple[float, float, float, float], ...]
    bins_used: int


def calibration_monotonicity(
    bins: Sequence[CalibrationBin],
    *,
    tolerance: float = 0.0,
) -> MonotonicityReport:
    """按预测概率升序检查实测通过率是否单调不减。

    ``tolerance`` 只用于吸收分箱内的采样噪声，默认 0（项目书 16.2：
    破单调即否决）。返回的 ``violations`` 供报告与人工复核使用。
    """

    ordered = sorted(bins, key=lambda item: item.mean_prediction)
    violations: list[tuple[float, float, float, float]] = []
    previous: CalibrationBin | None = None
    for item in ordered:
        if previous is not None and item.observed_rate < previous.observed_rate - tolerance:
            violations.append(
                (
                    previous.mean_prediction,
                    previous.observed_rate,
                    item.mean_prediction,
                    item.observed_rate,
                )
            )
        previous = item
    return MonotonicityReport(
        monotonic=not violations,
        violations=tuple(violations),
        bins_used=len(ordered),
    )


# ---------------------------------------------------------------------------
# 后验覆盖率
# ---------------------------------------------------------------------------
def _bucket_index(probability: float, n_bins: int) -> int:
    clipped = min(max(float(probability), 0.0), 1.0)
    return min(int(clipped * n_bins), n_bins - 1)


def posterior_coverage(
    labels: Sequence[int],
    probabilities: Sequence[float],
    lower: Sequence[float],
    upper: Sequence[float],
    *,
    n_bins: int = 10,
) -> float | None:
    """后验覆盖率：按预测概率分箱后，平均可信区间是否盖住该箱实测通过率。

    **为什么不是逐条比对**：``[5%, 95%]`` 是**概率空间**里的可信区间，而结局
    是 0/1 点质量——落在 (0,1) 内部的区间永远装不下 0 或 1，逐条命中率必然
    是 0，指标会退化成常数。所以按项目书 16.2「95% 区间实际覆盖真值的比例」
    的语义，用**箱内实测通过率**作为真值的离线代理：

    * 先按预测概率等宽分箱（默认 10 箱）；
    * 每箱取该箱预测区间的均值 ``[lo, hi]`` 与实测通过率 ``acc``；
    * ``acc`` 落在 ``[lo, hi]`` 内即该箱「命中」；覆盖率 = 命中箱数 / 非空箱数。

    这样「假装很确定」（窄区间 + 实测率在区间外）会被抓出来，而宽区间不会
    被二值结局的退化打败。标称质量与实测覆盖率的偏差见
    :func:`coverage_deviation`。
    """

    if not (len(labels) == len(probabilities) == len(lower) == len(upper)):
        raise ValueError("labels / probabilities / lower / upper 长度必须一致")
    if n_bins < 2:
        raise ValueError("n_bins 至少为 2")
    if not labels:
        return None

    buckets: dict[int, list[tuple[int, float, float]]] = {}
    for label, probability, low, high in zip(labels, probabilities, lower, upper):
        index = _bucket_index(probability, n_bins)
        buckets.setdefault(index, []).append(
            (0 if int(label) == 0 else 1, float(low), float(high))
        )

    hits = 0
    for items in buckets.values():
        observed = sum(label for label, _, _ in items) / len(items)
        mean_low = sum(low for _, low, _ in items) / len(items)
        mean_high = sum(high for _, _, high in items) / len(items)
        if min(mean_low, mean_high) <= observed <= max(mean_low, mean_high):
            hits += 1
    return hits / len(buckets)


def coverage_deviation(coverage: float | None, nominal: float) -> float | None:
    """覆盖率与标称质量的**绝对**偏差（项目书：≤ 8 个百分点）。"""

    if coverage is None:
        return None
    return abs(coverage - nominal)


# ---------------------------------------------------------------------------
# Bootstrap 置信区间
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class BootstrapInterval:
    """percentile bootstrap 结果；样本不足或退化时上下界为 ``None``。"""

    estimate: float | None
    lower: float | None
    upper: float | None
    resamples: int = 0

    @property
    def available(self) -> bool:
        return self.estimate is not None and self.lower is not None


def _percentile(sorted_values: Sequence[float], quantile: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = quantile * (len(sorted_values) - 1)
    lower_index = int(math.floor(position))
    upper_index = int(math.ceil(position))
    if lower_index == upper_index:
        return sorted_values[lower_index]
    fraction = position - lower_index
    return sorted_values[lower_index] * (1.0 - fraction) + sorted_values[
        upper_index
    ] * fraction


def bootstrap_interval(
    labels: Sequence[int],
    probabilities: Sequence[float],
    metric: Callable[[Sequence[int], Sequence[float]], float | None],
    *,
    resamples: int = 500,
    seed: int = 20260101,
    alpha: float = 0.05,
) -> BootstrapInterval:
    """固定种子的 percentile bootstrap（同一 ``seed`` 结果逐位可复现）。

    重采样里出现 ``None``（例如全正样本导致 AUC 无定义）时跳过该次；
    有效重采样少于 20 次则不给区间，只给点估计。
    """

    pairs = _pairs(labels, probabilities)
    if not pairs:
        return BootstrapInterval(estimate=None, lower=None, upper=None, resamples=0)
    base_labels = [label for label, _ in pairs]
    base_probs = [prob for _, prob in pairs]
    estimate = metric(base_labels, base_probs)
    if estimate is None or resamples <= 0 or len(pairs) < 2:
        return BootstrapInterval(
            estimate=estimate,
            lower=None,
            upper=None,
            resamples=0,
        )

    rng = random.Random(seed)
    size = len(pairs)
    samples: list[float] = []
    for _ in range(resamples):
        picked_labels: list[int] = []
        picked_probs: list[float] = []
        for _ in range(size):
            position = rng.randrange(size)
            picked_labels.append(base_labels[position])
            picked_probs.append(base_probs[position])
        value = metric(picked_labels, picked_probs)
        if value is not None:
            samples.append(float(value))

    if len(samples) < 20:
        return BootstrapInterval(
            estimate=estimate,
            lower=None,
            upper=None,
            resamples=len(samples),
        )
    samples.sort()
    return BootstrapInterval(
        estimate=estimate,
        lower=_percentile(samples, alpha / 2.0),
        upper=_percentile(samples, 1.0 - alpha / 2.0),
        resamples=len(samples),
    )


# ---------------------------------------------------------------------------
# Cohen's κ（诊断一致性 / 多数类基线对比，项目书 16.2）
# ---------------------------------------------------------------------------
def cohens_kappa(
    labels: Sequence[int],
    predictions: Sequence[int],
) -> float | None:
    """Cohen's κ；``pe == 1``（双方恒定同类）时返回 ``None``。"""

    if len(labels) != len(predictions):
        raise ValueError("labels 与 predictions 长度必须一致")
    if not labels:
        return None
    total = len(labels)
    observed = sum(
        1 for label, pred in zip(labels, predictions) if int(label) == int(pred)
    ) / total
    expected = 0.0
    for value in (0, 1):
        label_share = sum(1 for label in labels if int(label) == value) / total
        pred_share = sum(1 for pred in predictions if int(pred) == value) / total
        expected += label_share * pred_share
    if abs(1.0 - expected) < _EPS:
        return None
    return (observed - expected) / (1.0 - expected)


# ---------------------------------------------------------------------------
# Beta 分布（与 attempts.estimator 同算法，供 rule_beta 基线复算区间）
# ---------------------------------------------------------------------------
def _beta_continued_fraction(a: float, b: float, x: float) -> float:
    max_iter = 300
    eps = 3.0e-12
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def beta_cdf(x: float, a: float, b: float) -> float:
    """正则化不完全 Beta 函数 ``I_x(a, b)``（Beta 分布的 CDF）。"""

    if a <= 0.0 or b <= 0.0:
        raise ValueError("Beta 参数必须为正")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_front = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log1p(-x)
    )
    front = math.exp(log_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_continued_fraction(a, b, x) / a
    return 1.0 - front * _beta_continued_fraction(b, a, 1.0 - x) / b


def beta_ppf(
    q: float,
    a: float,
    b: float,
    *,
    tolerance: float = 1e-10,
) -> float:
    """Beta 分位数（对 CDF 二分，保证单调）。"""

    if not 0.0 < q < 1.0:
        raise ValueError("q 必须在 (0, 1)")
    low, high = 0.0, 1.0
    for _ in range(200):
        middle = (low + high) / 2.0
        if beta_cdf(middle, a, b) < q:
            low = middle
        else:
            high = middle
        if high - low < tolerance:
            break
    return (low + high) / 2.0


def beta_interval(
    a: float,
    b: float,
    *,
    mass: float = 0.90,
    tolerance: float = 1e-7,
) -> tuple[float, float]:
    """Beta 可信区间（默认 ``[5%, 95%]``，``mass=0.90``）。"""

    if a <= 0.0 or b <= 0.0:
        return 0.0, 1.0
    if not 0.0 < mass < 1.0:
        raise ValueError("mass 必须在 (0, 1)")
    tail = (1.0 - mass) / 2.0
    return (
        beta_ppf(tail, a, b, tolerance=tolerance),
        beta_ppf(1.0 - tail, a, b, tolerance=tolerance),
    )


# ---------------------------------------------------------------------------
# 汇总：一次算完报告需要的全部指标
# ---------------------------------------------------------------------------
def compute_metrics(
    labels: Sequence[int],
    probabilities: Sequence[float],
    *,
    lower: Sequence[float] | None = None,
    upper: Sequence[float] | None = None,
    nominal_coverage: float | None = None,
    bins: int = 10,
    resamples: int = 500,
    seed: int = 20260101,
) -> dict[str, float | None]:
    """返回报告里的 ``metrics`` 字典（键名稳定，JSON 友好）。"""

    pairs = _pairs(labels, probabilities)
    base_labels = [label for label, _ in pairs]
    base_probs = [prob for _, prob in pairs]
    total = len(pairs)

    auc = roc_auc(base_labels, base_probs)
    auc_interval = bootstrap_interval(
        base_labels, base_probs, roc_auc, resamples=resamples, seed=seed
    )
    ece = expected_calibration_error(base_labels, base_probs, n_bins=bins)
    ece_metric = lambda ls, ps: expected_calibration_error(  # noqa: E731
        ls, ps, n_bins=bins
    )
    ece_interval = bootstrap_interval(
        base_labels, base_probs, ece_metric, resamples=resamples, seed=seed
    )
    monotonicity = calibration_monotonicity(
        calibration_bins(base_labels, base_probs, n_bins=bins)
    )

    metrics: dict[str, float | None] = {
        "sample_size": float(total) if total else None,
        "label_rate": label_rate(base_labels),
        "auc": auc,
        "auc_lower": auc_interval.lower,
        "auc_upper": auc_interval.upper,
        "log_loss": log_loss(base_labels, base_probs),
        "brier": brier_score(base_labels, base_probs),
        "accuracy": accuracy(base_labels, base_probs),
        "ece": ece,
        "ece_lower": ece_interval.lower,
        "ece_upper": ece_interval.upper,
        "mce": maximum_calibration_error(base_labels, base_probs, n_bins=bins),
        "calibration_monotonic": 1.0 if monotonicity.monotonic else 0.0,
        "monotonic_violations": float(len(monotonicity.violations)),
        "posterior_coverage": None,
        "posterior_coverage_nominal": nominal_coverage,
        "coverage_deviation": None,
        "bootstrap_resamples": float(resamples) if resamples > 0 else None,
    }

    if lower is not None and upper is not None:
        coverage = posterior_coverage(
            base_labels, base_probs, lower, upper, n_bins=bins
        )
        metrics["posterior_coverage"] = coverage
        if nominal_coverage is not None:
            metrics["coverage_deviation"] = coverage_deviation(
                coverage, nominal_coverage
            )
    return metrics


__all__ = [
    "BootstrapInterval",
    "CalibrationBin",
    "MonotonicityReport",
    "accuracy",
    "beta_cdf",
    "beta_interval",
    "beta_ppf",
    "bootstrap_interval",
    "brier_score",
    "calibration_bins",
    "calibration_monotonicity",
    "cohens_kappa",
    "compute_metrics",
    "coverage_deviation",
    "expected_calibration_error",
    "label_rate",
    "log_loss",
    "maximum_calibration_error",
    "posterior_coverage",
    "roc_auc",
]