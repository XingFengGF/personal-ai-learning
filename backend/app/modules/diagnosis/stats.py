"""诊断期用的 Beta 后验工具（纯函数，不依赖 ``attempts`` 模块内部）。

诊断会话必须能在**不 import attempts 实现**的前提下自行汇总"本次 session 的
证据 + 第 0 层先验"，才能判断停诊规则②「关键节点置信区间半宽 < 0.15」并产出
三档结论。公式与 4.3.1 完全一致（同一后验、无第二套算法）：

* ``alpha = prior.alpha + Σy``、``beta = prior.beta + Σ(1−y)``；
* 区间 = ``Beta(alpha, beta)`` 的 ``[5%, 95%]`` 分位（正则化不完全 Beta +
  二分求分位，与 ``attempts.estimator`` 同数值口径，只是不给本模块开内部
  import 的口子）。

V1 只处理会话内的顺序证据（不做时间衰减）：一次诊断 session ≤10 分钟，
衰减因子在同一 session 内可视为 1。
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from app.modules.diagnosis.contracts import Prior

CREDIBLE_MASS = 0.90
_EPS = 1e-12


def _beta_continued_fraction(a: float, b: float, x: float) -> float:
    """Lentz 连分式（Lentz/NR ``betacf``）。"""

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
    """正则化不完全 Beta 函数 ``I_x(a, b)``（Beta 分布 CDF）。"""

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


def beta_ppf(q: float, a: float, b: float, *, tolerance: float = 1e-10) -> float:
    """Beta 分布分位数（对 CDF 二分）。"""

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
    mass: float = CREDIBLE_MASS,
) -> tuple[float, float]:
    """``[5%, 95%]`` 可信区间。"""

    if a <= 0.0 or b <= 0.0:
        return 0.0, 1.0
    tail = (1.0 - mass) / 2.0
    return beta_ppf(tail, a, b), beta_ppf(1.0 - tail, a, b)


def half_width(a: float, b: float) -> float:
    """置信区间半宽 ``(hi − lo) / 2``（停诊规则②的度量）。"""

    lower, upper = beta_interval(a, b)
    return max(0.0, (upper - lower) / 2.0)


@dataclass(frozen=True, slots=True)
class SessionPosterior:
    """单知识点在「先验 + 本次会话证据」下的后验摘要。"""

    alpha: float
    beta: float
    estimate: float
    uncertainty: float
    sample_count: int
    correct_count: int

    @property
    def half_width(self) -> float:
        return self.uncertainty


def posterior_for(
    prior: Prior,
    results: Iterable[bool],
) -> SessionPosterior:
    """把会话内 ``True/False`` 序列叠到先验上（顺序无关，Beta 可交换）。"""

    outcomes = [bool(item) for item in results]
    correct = sum(1 for item in outcomes if item)
    wrong = len(outcomes) - correct
    alpha = max(_EPS, float(prior.alpha) + float(correct))
    beta = max(_EPS, float(prior.beta) + float(wrong))
    total = alpha + beta
    return SessionPosterior(
        alpha=alpha,
        beta=beta,
        estimate=alpha / total,
        uncertainty=half_width(alpha, beta),
        sample_count=len(outcomes),
        correct_count=correct,
    )


def estimate_mean(prior: Prior, results: Iterable[bool] = ()) -> float:
    """只要均值（选题 ``p_k``）。"""

    outcomes = [bool(item) for item in results]
    alpha = float(prior.alpha) + sum(1 for item in outcomes if item)
    beta = float(prior.beta) + sum(1 for item in outcomes if not item)
    total = alpha + beta
    if total <= 0.0:
        return 0.5
    return alpha / total


#: 三档粗分类的阈值（4.4：只给"大概率会/大概率不会/说不准"，不给百分比）。
LIKELY_MASTERED_MIN = 0.70
LIKELY_UNMASTERED_MAX = 0.30


def verdict_level(estimate: float, uncertainty: float) -> str:
    """把后验均值映射为三档粗分类。

    ``uncertainty`` 只用于保证"非常不确定"时不硬判（区间半宽 > 0.25 时归
    "说不准"），三档本身就是展示口径，不对外解释成百分比。
    """

    value = float(estimate)
    width = max(0.0, float(uncertainty))
    if width > 0.25:
        return "unsure"
    if value >= LIKELY_MASTERED_MIN:
        return "likely_mastered"
    if value <= LIKELY_UNMASTERED_MAX:
        return "likely_unmastered"
    return "unsure"


__all__ = [
    "CREDIBLE_MASS",
    "LIKELY_MASTERED_MIN",
    "LIKELY_UNMASTERED_MAX",
    "SessionPosterior",
    "beta_cdf",
    "beta_interval",
    "beta_ppf",
    "estimate_mean",
    "half_width",
    "posterior_for",
    "verdict_level",
]