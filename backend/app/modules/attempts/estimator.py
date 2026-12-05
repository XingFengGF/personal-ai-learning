"""Beta 后验认知状态估计器（项目书 4.3.1 / 4.3.2，CONTRACTS §9 §11）。

V1 唯一的状态更新公式，全部是**可单测的纯函数**：

* 先验 ``Beta(alpha0, beta0)``：``alpha0 = m·n0``、``beta0 = (1−m)·n0``，
  ``n0`` 封顶 10；无先验时 ``Beta(1,1)``；先验伪计数**不衰减**。
* 只有 E1/E4/E5 进入后验；E2 只进辅助统计（``soft_evidence_weight``）；
  E3 不进；E6 单独保留项目证据。
* 增量：``A ← A·λ(Δ) + w·y``、``B ← B·λ(Δ) + w·(1−y)``、``as_of ← t``；
  读时懒衰减 ``λ(Δ) = 2^(−Δ/H)``，``H = half_life_days``（默认 45 天）。
* 区间：``Beta(alpha, beta)`` 的 ``[5%, 95%]`` 分位数，用正则化不完全 Beta
  函数 + 二分求分位（无 scipy、无近似分布）；``uncertainty = (hi − lo) / 2``。
* 五级映射：CONTRACTS §11 表自上而下取首个命中 + 失败缓冲；阈值全部来自
  ``ConfigRegistry`` 的 ``mastery_mapping`` 段，缺省时用本文件默认值兜底。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Iterable, Mapping
from uuid import UUID

from app.kernel.contracts.estimator import (
    CognitiveStateEstimator,
    MasteryLevel,
    UserKnowledgeState,
)
from app.kernel.contracts.evidence import (
    INDEPENDENT_EVIDENCE_TYPES,
    AttemptEventOut,
    EvidenceType,
)
from app.modules.attempts.evidence import is_objective_evidence
from app.modules.attempts.timeutil import as_utc, days_between

ESTIMATOR_VERSION = "beta-v1"
DEFAULT_HALF_LIFE_DAYS = 45.0
PRIOR_N0_CAP = 10.0
CREDIBLE_MASS = 0.90
# 90% 双侧正态临界值；仅用于「由区间半宽反推等效样本量」的 2 参数兼容路径。
NORMAL_Z_90 = 1.6448536269514722
_EPS = 1e-12

LEVEL_ORDER: tuple[MasteryLevel, ...] = (
    MasteryLevel.UNMASTERED,
    MasteryLevel.PRELIMINARY,
    MasteryLevel.BASIC,
    MasteryLevel.PROFICIENT,
    MasteryLevel.TRANSFER,
)


def clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def level_rank(level: MasteryLevel | str) -> int:
    """五级顺序下标（迁移 4 > 熟练 3 > 基本 2 > 初步 1 > 未掌握 0）。"""

    target = MasteryLevel(level)
    return LEVEL_ORDER.index(target)


def level_from_rank(rank: int) -> MasteryLevel:
    return LEVEL_ORDER[max(0, min(rank, len(LEVEL_ORDER) - 1))]


def demote(level: MasteryLevel, steps: int, *, floor: MasteryLevel) -> MasteryLevel:
    """降级但不"升级"：``unmastered`` 降级仍是 ``unmastered``。"""

    rank = level_rank(level)
    floor_rank = level_rank(floor)
    target = min(rank, max(rank - max(0, steps), floor_rank))
    return level_from_rank(target)


# ---------------------------------------------------------------------------
# 先验
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Prior:
    """先验参数 + 溯源（``prior_confidence`` 仅展示，不进公式）。"""

    alpha: float = 1.0
    beta: float = 1.0
    source: str = "uniform"
    confidence: float | None = None
    version: str | None = None


UNIFORM_PRIOR = Prior()


def prior_from_estimate(
    mean: float | None,
    n0: float | None,
    *,
    source: str = "self_report",
    confidence: float | None = None,
    version: str | None = None,
    n0_cap: float = PRIOR_N0_CAP,
) -> Prior:
    """``alpha0 = m·n0``、``beta0 = (1−m)·n0``，``n0`` 封顶 10。

    没有可用先验（``mean is None`` 或 ``n0 <= 0``）时回落 ``Beta(1,1)``。
    """

    if mean is None or n0 is None or float(n0) <= 0.0:
        return UNIFORM_PRIOR
    mean_value = clamp(float(mean), _EPS, 1.0 - _EPS)
    n0_value = min(float(n0), float(n0_cap))
    alpha = max(mean_value * n0_value, _EPS)
    beta = max((1.0 - mean_value) * n0_value, _EPS)
    return Prior(
        alpha=alpha,
        beta=beta,
        source=source,
        confidence=confidence,
        version=version,
    )


# ---------------------------------------------------------------------------
# Beta 分布（正则化不完全 Beta + 二分分位）
# ---------------------------------------------------------------------------


def _beta_continued_fraction(a: float, b: float, x: float) -> float:
    """Lentz 连分式（Lentz/NR ``betacf``），用于正则化不完全 Beta。"""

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
    """正则化不完全 Beta 函数 ``I_x(a, b)``（即 Beta 分布的 CDF）。"""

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
    """Beta 分布分位数（对 CDF 二分，保证单调）。"""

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
    """``[5%, 95%]`` 可信区间（``mass=0.90``）。"""

    if a <= 0.0 or b <= 0.0:
        return 0.0, 1.0
    tail = (1.0 - mass) / 2.0
    return beta_ppf(tail, a, b), beta_ppf(1.0 - tail, a, b)


# ---------------------------------------------------------------------------
# 衰减与证据状态
# ---------------------------------------------------------------------------


def decay_factor(delta_days: float, half_life_days: float) -> float:
    """``λ(Δ) = 2^(−Δ/H)``；``Δ = H`` 时恰好 0.5，``Δ <= 0`` 时为 1。"""

    if delta_days <= 0.0:
        return 1.0
    if half_life_days <= 0.0:
        return 0.0
    return 2.0 ** (-delta_days / half_life_days)


@dataclass(frozen=True, slots=True)
class EvidenceSample:
    """估计器视角的一条证据（已由 Store 定好权重）。"""

    evidence_type: EvidenceType
    is_correct: bool
    evidence_weight: float
    occurred_at: datetime
    objective: bool = False

    @property
    def counts_as_independent(self) -> bool:
        return self.evidence_type in INDEPENDENT_EVIDENCE_TYPES


@dataclass(frozen=True, slots=True)
class BetaState:
    """持久化状态 + 只用于映射的历史标记。

    ``evid_a`` / ``evid_b`` 是 ``as_of`` 时刻的**未衰减**证据计数；
    ``mastery_prob`` / ``uncertainty`` 不入库，由 :func:`posterior` 派生。
    """

    evid_a: float = 0.0
    evid_b: float = 0.0
    as_of: datetime | None = None
    prior_alpha: float = 1.0
    prior_beta: float = 1.0
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS
    independent_sample_count: int = 0
    last_independent_result: bool | None = None
    prev_independent_result: bool | None = None
    has_e4_pass: bool = False
    last_e5_pass_at: datetime | None = None
    last_objective_e6_pass_at: datetime | None = None
    has_e2_or_e3: bool = False


def apply_sample(state: BetaState, sample: EvidenceSample) -> BetaState:
    """增量更新：一条证据落到 Beta 状态上（E1/E4/E5 才动 A/B）。"""

    occurred_at = as_utc(sample.occurred_at)
    if state.as_of is None:
        factor = 1.0
    else:
        factor = decay_factor(
            days_between(occurred_at, state.as_of), state.half_life_days
        )

    independent = sample.counts_as_independent
    weight = float(sample.evidence_weight)
    if independent:
        evid_a = state.evid_a * factor + weight * (1.0 if sample.is_correct else 0.0)
        evid_b = state.evid_b * factor + weight * (0.0 if sample.is_correct else 1.0)
        return replace(
            state,
            evid_a=evid_a,
            evid_b=evid_b,
            as_of=occurred_at,
            independent_sample_count=state.independent_sample_count + 1,
            prev_independent_result=state.last_independent_result,
            last_independent_result=sample.is_correct,
            has_e4_pass=state.has_e4_pass
            or (sample.evidence_type is EvidenceType.E4 and sample.is_correct),
            last_e5_pass_at=(
                occurred_at
                if sample.evidence_type is EvidenceType.E5 and sample.is_correct
                else state.last_e5_pass_at
            ),
        )

    # E2 / E3 / E6：不进 Beta 后验（E3 永远不计入独立掌握）。
    has_e2_or_e3 = state.has_e2_or_e3 or sample.evidence_type in (
        EvidenceType.E2,
        EvidenceType.E3,
    )
    last_objective_e6 = state.last_objective_e6_pass_at
    if (
        sample.evidence_type is EvidenceType.E6
        and sample.is_correct
        and sample.objective
    ):
        last_objective_e6 = occurred_at
    return replace(
        state,
        has_e2_or_e3=has_e2_or_e3,
        last_objective_e6_pass_at=last_objective_e6,
    )


def replay(
    samples: Iterable[EvidenceSample],
    *,
    prior: Prior = UNIFORM_PRIOR,
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    now: datetime | None = None,
) -> BetaState:
    """从事件历史重放（仅用于更正 / 管理端重算；日常写入走增量）。"""

    state = BetaState(
        prior_alpha=prior.alpha,
        prior_beta=prior.beta,
        half_life_days=half_life_days,
    )
    for sample in sorted(samples, key=lambda item: as_utc(item.occurred_at)):
        state = apply_sample(state, sample)
    if state.as_of is None and now is not None:
        state = replace(state, as_of=as_utc(now))
    return state


def decayed_evidence(state: BetaState, now: datetime) -> tuple[float, float]:
    """读时懒衰减：``A_now = A·λ(now − as_of)``，先验不衰减。"""

    if state.as_of is None:
        return state.evid_a, state.evid_b
    factor = decay_factor(days_between(now, state.as_of), state.half_life_days)
    return state.evid_a * factor, state.evid_b * factor


def posterior(state: BetaState, now: datetime) -> tuple[float, float]:
    """返回 ``(alpha, beta) = (alpha0 + A_now, beta0 + B_now)``。"""

    evid_a, evid_b = decayed_evidence(state, now)
    alpha = max(state.prior_alpha + evid_a, _EPS)
    beta = max(state.prior_beta + evid_b, _EPS)
    return alpha, beta


def mastery_probability(state: BetaState, now: datetime) -> float:
    alpha, beta = posterior(state, now)
    return alpha / (alpha + beta)


def effective_sample_size(state: BetaState, now: datetime) -> float:
    evid_a, evid_b = decayed_evidence(state, now)
    return evid_a + evid_b


def interval(state: BetaState, now: datetime) -> tuple[float, float]:
    alpha, beta = posterior(state, now)
    return beta_interval(alpha, beta)


def uncertainty(state: BetaState, now: datetime) -> float:
    low, high = interval(state, now)
    return max(0.0, (high - low) / 2.0)


def implied_sample_size(prob: float, half_width: float) -> int:
    """由 90% 区间半宽反推等效样本量（正态近似，兼容无 A/B 的调用方）。

    ``sd = half_width / z90``；``Beta(alpha, beta)`` 的 ``Var = p(1−p)/(n+1)``，
    故 ``n = p(1−p)/sd² − 1``。只用于 kernel ABC 的两参数 ``mastery_mapping``，
    权威路径始终显式传 ``n_ind``。
    """

    if half_width <= 0.0:
        return 0
    sd = half_width / NORMAL_Z_90
    variance = sd * sd
    if variance <= 0.0:
        return 0
    value = prob * (1.0 - prob) / variance - 1.0
    return max(0, int(round(value)))


# ---------------------------------------------------------------------------
# 五级映射（CONTRACTS §11）
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MappingConfig:
    """``mastery_mapping`` 配置段；全部是经验默认值，可被 space 覆盖。"""

    proficient_min_independent: int = 4
    proficient_min_lower: float = 0.60
    basic_min_independent: int = 3
    basic_min_prob: float = 0.70
    basic_min_lower: float = 0.50
    preliminary_min_prob: float = 0.40
    transfer_window_days: float = 60.0
    failure_buffer_levels: int = 1
    # 项目书未给「provisional」阈值；V1 取 n_ind < 2 视为「诊断结论待复测确认」
    # （与 6.2.2 n_ind < 2 不判塌同一门槛）。
    provisional_min_independent: int = 2

    @classmethod
    def from_section(cls, section: Mapping[str, Any] | None) -> "MappingConfig":
        """从 ConfigRegistry 的 ``mastery_mapping`` 段构造，缺键用默认值兜底。"""

        section = section or {}

        def number(key: str, default: float) -> float:
            value = section.get(key, default)
            try:
                return float(value)
            except (TypeError, ValueError):
                return default

        def integer(key: str, default: int) -> int:
            return int(number(key, float(default)))

        return cls(
            proficient_min_independent=integer("proficient_min_independent", 4),
            proficient_min_lower=number("proficient_min_lower", 0.60),
            basic_min_independent=integer("basic_min_independent", 3),
            basic_min_prob=number("basic_min_prob", 0.70),
            basic_min_lower=number("basic_min_lower", 0.50),
            preliminary_min_prob=number("preliminary_min_prob", 0.40),
            transfer_window_days=number("transfer_window_days", 60.0),
            failure_buffer_levels=integer("failure_buffer_levels", 1),
            provisional_min_independent=integer("provisional_min_independent", 2),
        )


DEFAULT_MAPPING = MappingConfig()


def half_life_days_from_config(config: Any, space_id: UUID | str | None) -> float:
    """``scheduler.half_life_days``（默认 45）；非法值回落默认。"""

    section = config.get(space_id, "scheduler", default={})
    try:
        value = float(section.get("half_life_days", DEFAULT_HALF_LIFE_DAYS))
    except (TypeError, ValueError):
        return DEFAULT_HALF_LIFE_DAYS
    return value if value > 0.0 else DEFAULT_HALF_LIFE_DAYS


def mapping_config_from_config(config: Any, space_id: UUID | str | None) -> MappingConfig:
    section = config.get(space_id, "mastery_mapping", default={})
    return MappingConfig.from_section(section)


def map_mastery_level(
    prob: float,
    lower: float,
    *,
    n_ind: int,
    last_independent_result: bool | None = None,
    prev_independent_result: bool | None = None,
    has_e4_pass: bool = False,
    has_recent_e5_pass: bool = False,
    has_recent_objective_e6_pass: bool = False,
    has_e2_or_e3: bool = False,
    cfg: MappingConfig = DEFAULT_MAPPING,
) -> MasteryLevel:
    """CONTRACTS §11：自上而下取首个命中，再套失败缓冲。

    ``lower`` 是 Beta 后验 5% 分位；``n_ind`` 是独立证据（E1/E4/E5）**条数**，
    不按权重折算。
    """

    prob = clamp(float(prob), 0.0, 1.0)
    lower = clamp(float(lower), 0.0, 1.0)
    n_ind = max(0, int(n_ind))

    proficient_ok = (
        n_ind >= cfg.proficient_min_independent
        and has_e4_pass
        and lower >= cfg.proficient_min_lower
    )
    if proficient_ok and (has_recent_e5_pass or has_recent_objective_e6_pass):
        level = MasteryLevel.TRANSFER
    elif proficient_ok:
        level = MasteryLevel.PROFICIENT
    elif (
        n_ind >= cfg.basic_min_independent
        and prob >= cfg.basic_min_prob
        and lower >= cfg.basic_min_lower
    ):
        level = MasteryLevel.BASIC
    elif (n_ind >= 1 and prob >= cfg.preliminary_min_prob) or has_e2_or_e3:
        level = MasteryLevel.PRELIMINARY
    else:
        level = MasteryLevel.UNMASTERED

    # 失败缓冲：单次失败降一级（下限初步理解）；连续两次至多初步理解，
    # 此时 p < 0.40 一律落未掌握（比"按表自然落入"更保守，堵住
    # 「有 E2/E3 记录即永远停在初步理解」的漏洞）。
    if last_independent_result is False:
        level = demote(
            level,
            cfg.failure_buffer_levels,
            floor=MasteryLevel.PRELIMINARY,
        )
        if prev_independent_result is False:
            if level_rank(level) > level_rank(MasteryLevel.PRELIMINARY):
                level = MasteryLevel.PRELIMINARY
            if prob < cfg.preliminary_min_prob:
                level = MasteryLevel.UNMASTERED
    return level


def flags_for_state(
    state: BetaState,
    now: datetime,
    *,
    window_days: float = 60.0,
) -> dict[str, bool]:
    """把历史标记折算成 ``map_mastery_level`` 需要的布尔量。"""

    now = as_utc(now)

    def within_window(value: datetime | None) -> bool:
        if value is None:
            return False
        return days_between(now, value) <= window_days

    return {
        "has_e4_pass": state.has_e4_pass,
        "has_recent_e5_pass": within_window(state.last_e5_pass_at),
        "has_recent_objective_e6_pass": within_window(
            state.last_objective_e6_pass_at
        ),
        "has_e2_or_e3": state.has_e2_or_e3,
    }


# ---------------------------------------------------------------------------
# kernel ABC 实现
# ---------------------------------------------------------------------------


class BetaCognitiveStateEstimator(CognitiveStateEstimator):
    """``CognitiveStateEstimator`` 的 V1 实现（Beta 后验 + 五级映射）。"""

    def __init__(
        self,
        *,
        mapping: MappingConfig | None = None,
        half_life_days: float = DEFAULT_HALF_LIFE_DAYS,
    ) -> None:
        self._mapping = mapping or DEFAULT_MAPPING
        self._half_life_days = (
            half_life_days if half_life_days > 0 else DEFAULT_HALF_LIFE_DAYS
        )

    @property
    def estimator_version(self) -> str:
        return ESTIMATOR_VERSION

    def update(
        self,
        state: UserKnowledgeState,
        event: AttemptEventOut,
    ) -> UserKnowledgeState:
        """兼容 kernel ABC 的单步更新。

        ``UserKnowledgeState`` 只携带 ``mastery_prob`` / ``uncertainty``，没有
        ``evid_a`` / ``evid_b``；权威增量路径是 Store 持久化的 ``BetaState`` +
        :func:`apply_sample`。这里用「均值 + 区间半宽」反推等效 ``alpha/beta``
        后走同一套公式，保证方向与量级正确（属于兼容层，精度低于持久化路径）。
        """

        occurred_at = as_utc(event.created_at)
        prob = clamp(state.mastery_prob, _EPS, 1.0 - _EPS)
        half_width = max(0.0, float(state.uncertainty))
        implied_n = max(1.0, float(implied_sample_size(prob, half_width)) + 2.0)
        alpha = max(prob * implied_n, _EPS)
        beta = max((1.0 - prob) * implied_n, _EPS)
        previous = BetaState(
            evid_a=max(0.0, alpha - 1.0),
            evid_b=max(0.0, beta - 1.0),
            as_of=occurred_at,
            half_life_days=self._half_life_days,
            independent_sample_count=state.independent_sample_count,
            last_independent_result=state.last_independent_result,
        )
        sample = EvidenceSample(
            evidence_type=event.evidence_type,
            is_correct=event.is_correct,
            evidence_weight=float(event.evidence_weight),
            occurred_at=occurred_at,
            objective=is_objective_evidence(event.step_records),
        )
        updated = apply_sample(previous, sample)
        flags = flags_for_state(
            updated, occurred_at, window_days=self._mapping.transfer_window_days
        )
        level = map_mastery_level(
            mastery_probability(updated, occurred_at),
            interval(updated, occurred_at)[0],
            n_ind=updated.independent_sample_count,
            last_independent_result=updated.last_independent_result,
            prev_independent_result=updated.prev_independent_result,
            cfg=self._mapping,
            **flags,
        )
        return replace(
            state,
            mastery_prob=mastery_probability(updated, occurred_at),
            uncertainty=uncertainty(updated, occurred_at),
            independent_sample_count=updated.independent_sample_count,
            last_independent_result=updated.last_independent_result,
            last_evidence_type=event.evidence_type,
            mastery_level=level,
            provisional=(
                updated.independent_sample_count
                < self._mapping.provisional_min_independent
            ),
            as_of=occurred_at,
            estimator_version=ESTIMATOR_VERSION,
        )

    def mastery_mapping(
        self,
        prob: float,
        uncertainty: float,
        *,
        lower: float | None = None,
        n_ind: int | None = None,
        evidence: BetaState | None = None,
        cfg: MappingConfig | None = None,
        now: datetime | None = None,
    ) -> MasteryLevel:
        """五级映射（满足 ABC 的 2 参数签名，并支持完整上下文）。

        只给 ``prob`` / ``uncertainty`` 时：``lower = prob − uncertainty``，
        用正态近似反推等效 ``n_ind``，且因缺少 E4/E5 历史，最高只能到
        ``basic``——这是刻意保守的兼容路径；Store 会传完整上下文。
        """

        mapping = cfg or self._mapping
        if evidence is None:
            derived_lower = (
                clamp(prob - uncertainty, 0.0, 1.0) if lower is None else lower
            )
            derived_n = (
                implied_sample_size(prob, uncertainty) if n_ind is None else n_ind
            )
            return map_mastery_level(
                prob,
                derived_lower,
                n_ind=derived_n,
                cfg=mapping,
            )

        moment = now if now is not None else evidence.as_of
        moment = as_utc(moment) if moment is not None else None
        if lower is None:
            lower = (
                interval(evidence, moment)[0]
                if moment is not None
                else clamp(prob - uncertainty, 0.0, 1.0)
            )
        if n_ind is None:
            n_ind = evidence.independent_sample_count
        flags = (
            flags_for_state(
                evidence, moment, window_days=mapping.transfer_window_days
            )
            if moment is not None
            else {
                "has_e4_pass": evidence.has_e4_pass,
                "has_recent_e5_pass": evidence.last_e5_pass_at is not None,
                "has_recent_objective_e6_pass": (
                    evidence.last_objective_e6_pass_at is not None
                ),
                "has_e2_or_e3": evidence.has_e2_or_e3,
            }
        )
        return map_mastery_level(
            prob,
            lower,
            n_ind=n_ind,
            last_independent_result=evidence.last_independent_result,
            prev_independent_result=evidence.prev_independent_result,
            cfg=mapping,
            **flags,
        )


__all__ = [
    "BetaCognitiveStateEstimator",
    "BetaState",
    "CREDIBLE_MASS",
    "DEFAULT_MAPPING",
    "ESTIMATOR_VERSION",
    "EvidenceSample",
    "LEVEL_ORDER",
    "MappingConfig",
    "Prior",
    "UNIFORM_PRIOR",
    "apply_sample",
    "beta_cdf",
    "beta_interval",
    "beta_ppf",
    "clamp",
    "decay_factor",
    "decayed_evidence",
    "demote",
    "effective_sample_size",
    "flags_for_state",
    "half_life_days_from_config",
    "implied_sample_size",
    "interval",
    "level_from_rank",
    "level_rank",
    "map_mastery_level",
    "mapping_config_from_config",
    "mastery_probability",
    "posterior",
    "prior_from_estimate",
    "replay",
    "uncertainty",
]