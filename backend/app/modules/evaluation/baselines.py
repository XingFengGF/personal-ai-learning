"""对照基线：规则贝叶斯（V1 生产公式复算）与多数类。

两个基线的定位不同：

* :class:`RuleBetaBaseline` —— **所有比较的锚**（项目书 7.6）。它必须与
  ``attempts`` 模块的生产公式**逐项一致**：先验 ``Beta(1,1)``、只有
  E1/E4/E5 进后验、权重取 kernel 的六档经验权重、增量
  ``A ← A·λ(Δ) + w·y``、读时懒衰减 ``λ(Δ)=2^(−Δ/H)``、``[5%,95%]`` 分位
  区间（``mass=0.90``）。预测 ``p`` 只用**该条之前**的证据（逐步滚动，无前视
  泄漏）。模块边界禁止 ``import app.modules.attempts.estimator``，所以公式
  在这里按同一算法复写；``tests/modules/test_evaluation.py`` 用生产的纯函数
  做了逐点对拍，任何一处漂移都会让测试失败。
* :class:`MajorityBaseline` —— 多数类基线，用于「全猜多数类」对照与
  Cohen's κ（项目书 16.2 诊断一致性口径）。它没有任何区分度：AUC 期望 0.5，
  所以它的 log loss / Brier 就是「只报基线率」的参照上界。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Mapping, Protocol, Sequence, runtime_checkable

from app.kernel.contracts.evidence import (
    EVIDENCE_WEIGHTS_BY_CODE,
    INDEPENDENT_EVIDENCE_TYPES,
)
from app.modules.evaluation.contracts import CREDIBLE_MASS, DEFAULT_HALF_LIFE_DAYS
from app.modules.evaluation.dataset import EvalRecord, days_between
from app.modules.evaluation.metrics import beta_interval

INDEPENDENT_EVIDENCE_CODES: frozenset[str] = frozenset(
    item.value for item in INDEPENDENT_EVIDENCE_TYPES
)


def decay_factor(delta_days: float, half_life_days: float) -> float:
    """``λ(Δ) = 2^(−Δ/H)``；``Δ <= 0`` 时为 1，``H <= 0`` 时为 0。

    与 ``attempts.estimator.decay_factor`` 同式（对拍测试见 test_evaluation）。
    """

    if delta_days <= 0.0:
        return 1.0
    if half_life_days <= 0.0:
        return 0.0
    return 2.0 ** (-delta_days / half_life_days)


@dataclass(frozen=True, slots=True)
class Prediction:
    """单条样本的预测；``lower``/``upper`` 是可信区间（可选）。"""

    probability: float
    lower: float | None = None
    upper: float | None = None
    nominal_coverage: float | None = None

    def to_dict(self) -> dict[str, float | None]:
        return {
            "probability": self.probability,
            "lower": self.lower,
            "upper": self.upper,
            "nominal_coverage": self.nominal_coverage,
        }


@runtime_checkable
class ProbabilityBaseline(Protocol):
    """本地基线协议：按时间滚动给出 ``[0,1]`` 概率。"""

    name: str
    provides_interval: bool

    def predict(
        self,
        evaluated: Sequence[EvalRecord],
        *,
        history: Sequence[EvalRecord] = (),
    ) -> tuple[Prediction, ...]:
        """``evaluated`` 与返回元组**同序对齐**；``history`` 只用于预热状态。"""


# ---------------------------------------------------------------------------
# 多数类
# ---------------------------------------------------------------------------
class MajorityBaseline:
    """多数类基线：所有样本都给「参考集里的正类比例」。

    概率口径（而不是硬标签）是为了能和 log loss / Brier / ECE 同台比较；
    硬标签由 :meth:`majority_label` 提供，供 κ 与「全猜多数类」一致率使用。
    """

    name = "majority"
    provides_interval = False

    def __init__(self, *, fallback_rate: float = 0.5) -> None:
        self._fallback_rate = min(max(float(fallback_rate), 0.0), 1.0)

    def rate(
        self,
        evaluated: Sequence[EvalRecord],
        *,
        history: Sequence[EvalRecord] = (),
    ) -> float:
        reference = list(history) or list(evaluated)
        if not reference:
            return self._fallback_rate
        positives = sum(1 for record in reference if record.is_correct)
        return positives / len(reference)

    def majority_label(
        self,
        evaluated: Sequence[EvalRecord],
        *,
        history: Sequence[EvalRecord] = (),
    ) -> int:
        return 1 if self.rate(evaluated, history=history) >= 0.5 else 0

    def predict(
        self,
        evaluated: Sequence[EvalRecord],
        *,
        history: Sequence[EvalRecord] = (),
    ) -> tuple[Prediction, ...]:
        rate = self.rate(evaluated, history=history)
        return tuple(Prediction(probability=rate) for _ in evaluated)


# ---------------------------------------------------------------------------
# 规则贝叶斯（V1 生产公式的离线复算）
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class _BetaEvidence:
    """一个 ``(user, knowledge_point)`` 的未衰减证据计数（同生产 ``BetaState``）。"""

    evid_a: float = 0.0
    evid_b: float = 0.0
    as_of: datetime | None = None
    independent_count: int = 0


class RuleBetaBaseline:
    """规则贝叶斯基线（``beta-v1`` 的离线复算）。

    * 先验 ``Beta(1,1)``，先验伪计数**不衰减**；
    * 只有 E1/E4/E5 更新 ``A/B``（E2/E3/E6 不动状态，与生产一致）；
    * 权重来自 ``app.kernel.contracts.evidence.EVIDENCE_WEIGHTS_BY_CODE``；
    * 区间为 ``Beta(α, β)`` 的 ``[5%, 95%]`` 分位（``mass=0.90``），
      用于「后验覆盖率」维度；
    * 状态按 ``(user_id, knowledge_point_id)`` 分组；没有考点的记录退化为
      按 ``(user_id, question_id)`` 分组（报告里会体现样本构成）。
    """

    name = "rule_beta"
    provides_interval = True

    def __init__(
        self,
        *,
        prior_alpha: float = 1.0,
        prior_beta: float = 1.0,
        half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
        credible_mass: float = CREDIBLE_MASS,
        interval_tolerance: float = 1e-7,
        interval_cache_size: int = 20000,
    ) -> None:
        if prior_alpha <= 0.0 or prior_beta <= 0.0:
            raise ValueError("Beta 先验参数必须为正")
        if not 0.0 < credible_mass < 1.0:
            raise ValueError("credible_mass 必须在 (0, 1)")
        self.prior_alpha = float(prior_alpha)
        self.prior_beta = float(prior_beta)
        self.half_life_days = (
            float(half_life_days) if half_life_days > 0 else DEFAULT_HALF_LIFE_DAYS
        )
        self.credible_mass = float(credible_mass)
        self.interval_tolerance = float(interval_tolerance)
        self._cache_limit = max(0, int(interval_cache_size))
        self._interval_cache: dict[tuple[float, float], tuple[float, float]] = {}

    # -- 状态 ------------------------------------------------------------
    @staticmethod
    def _group_key(record: EvalRecord) -> tuple[str, str]:
        if record.knowledge_point_id:
            return record.user_id, f"kp:{record.knowledge_point_id}"
        return record.user_id, f"q:{record.question_id}"

    def _apply(self, states: dict[tuple[str, str], _BetaEvidence], record: EvalRecord) -> None:
        if record.evidence_type not in INDEPENDENT_EVIDENCE_CODES:
            # E2/E3/E6：不进后验，也不推进 as_of（与 apply_sample 一致）。
            return
        key = self._group_key(record)
        state = states.get(key)
        if state is None:
            state = _BetaEvidence()
            states[key] = state
        factor = (
            1.0
            if state.as_of is None
            else decay_factor(
                days_between(record.created_at, state.as_of), self.half_life_days
            )
        )
        weight = float(EVIDENCE_WEIGHTS_BY_CODE.get(record.evidence_type, 1.0))
        correct = 1.0 if record.is_correct else 0.0
        state.evid_a = state.evid_a * factor + weight * correct
        state.evid_b = state.evid_b * factor + weight * (1.0 - correct)
        state.as_of = record.created_at
        state.independent_count += 1

    def _posterior(
        self,
        state: _BetaEvidence | None,
        at: datetime,
    ) -> tuple[float, float, float]:
        if state is None:
            evid_a = evid_b = 0.0
        else:
            factor = (
                1.0
                if state.as_of is None
                else decay_factor(days_between(at, state.as_of), self.half_life_days)
            )
            evid_a = state.evid_a * factor
            evid_b = state.evid_b * factor
        alpha = max(self.prior_alpha + evid_a, 1e-12)
        beta = max(self.prior_beta + evid_b, 1e-12)
        probability = alpha / (alpha + beta)
        lower, upper = self._interval(alpha, beta)
        return probability, lower, upper

    def _interval(self, alpha: float, beta: float) -> tuple[float, float]:
        key = (round(alpha, 6), round(beta, 6))
        cached = self._interval_cache.get(key)
        if cached is not None:
            return cached
        value = beta_interval(
            alpha,
            beta,
            mass=self.credible_mass,
            tolerance=self.interval_tolerance,
        )
        if self._cache_limit and len(self._interval_cache) >= self._cache_limit:
            self._interval_cache.clear()
        self._interval_cache[key] = value
        return value

    # -- 推理 ------------------------------------------------------------
    def predict(
        self,
        evaluated: Sequence[EvalRecord],
        *,
        history: Sequence[EvalRecord] = (),
    ) -> tuple[Prediction, ...]:
        states: dict[tuple[str, str], _BetaEvidence] = {}
        predictions: list[Prediction | None] = [None] * len(evaluated)

        combined: list[tuple[EvalRecord, int | None]] = [
            (record, None) for record in history
        ]
        combined.extend((record, index) for index, record in enumerate(evaluated))
        combined.sort(
            key=lambda item: (
                item[0].created_at,
                item[0].order,
                -1 if item[1] is None else item[1],
            )
        )

        for record, position in combined:
            if position is not None:
                probability, lower, upper = self._posterior(
                    states.get(self._group_key(record)), record.created_at
                )
                predictions[position] = Prediction(
                    probability=probability,
                    lower=lower,
                    upper=upper,
                    nominal_coverage=self.credible_mass,
                )
            self._apply(states, record)

        # ``evaluated`` 为空时返回空元组；否则每个位置都必须被填满。
        return tuple(
            item if item is not None else Prediction(probability=0.5)
            for item in predictions
        )


BASELINE_FACTORIES: Mapping[str, Callable[..., ProbabilityBaseline]] = {
    "rule_beta": RuleBetaBaseline,
    "majority": MajorityBaseline,
}


__all__ = [
    "BASELINE_FACTORIES",
    "INDEPENDENT_EVIDENCE_CODES",
    "MajorityBaseline",
    "Prediction",
    "ProbabilityBaseline",
    "RuleBetaBaseline",
    "decay_factor",
]