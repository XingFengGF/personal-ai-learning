"""纯 Python 实现的 FSRS-4.5（不依赖 numpy / torch / fsrs 包）。

为什么自己写一份：

* 生产机 / CI 上**没有** ``torch``（这是硬约束），而校准曲线、ECE、基线
  对比必须能跑、能测；把评估绑死在 ``fsrs-optimizer`` 上会让 PoC 在缺依赖
  时完全不可用。
* ``fsrs-optimizer`` 拟合出的也是 FSRS-4.5 的 17 个权重，直接喂给这里的
  状态机即可评估——拟合和评估解耦，只有拟合会碰 torch。

模型（FSRS-4.5，17 参数）：

* 可提取性 ``R(t, S) = (1 + FACTOR * t / S) ** DECAY``，
  ``FACTOR = 19/81``、``DECAY = -0.5``（t 为天）。
* 初始 ``S0(G) = w[G-1]``；``D0(G) = w[4] - exp(w[5] * (G - 1)) + 1``，夹到 [1, 10]。
* 难度更新带均值回归：``D' = w[7] * w[4] + (1 - w[7]) * (D - w[6] * (G - 3))``。
* 成功：``S' = S * (1 + exp(w[8]) * (11 - D) * S ** -w[9]
  * (exp((1 - R) * w[10]) - 1) * hard_penalty * easy_bonus)``。
* 失败：``S' = w[11] * D ** -w[12] * ((S + 1) ** w[13] - 1) * exp(w[14] * (1 - R))``。

默认权重取自 FSRS-4.5 公开默认参数（fsrs4anki v4.5），**不是**在个人数据上
拟合出来的：它们只用于 ``--dry-run`` 演示与拟合初值。生产启用前必须用
``fsrs-optimizer`` 或 ``optimizer.fit_builtin`` 在 ≥400 条 E1/E4 上重拟合
（项目书 13.3 门槛）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, Iterable, Sequence

from .records import (
    Observation,
    RatingMappingError,
    ReviewSequence,
    elapsed_days,
    validate_rating,
)

__all__ = [
    "CardState",
    "DEFAULT_PARAMS",
    "FACTOR",
    "DECAY",
    "PARAM_NAMES",
    "PARAM_COUNT",
    "initial_difficulty",
    "initial_stability",
    "introduce",
    "next_difficulty",
    "next_stability",
    "replay",
    "replay_sequences",
    "retrieval_probability",
    "review",
]

FACTOR: Final[float] = 19.0 / 81.0
DECAY: Final[float] = -0.5

MIN_STABILITY: Final[float] = 0.01
MAX_STABILITY: Final[float] = 36500.0
MIN_DIFFICULTY: Final[float] = 1.0
MAX_DIFFICULTY: Final[float] = 10.0

#: FSRS-4.5 默认参数（17 个权重）。
DEFAULT_PARAMS: Final[tuple[float, ...]] = (
    0.4872,
    1.4003,
    3.7145,
    13.8206,
    5.1618,
    1.2298,
    0.8975,
    0.031,
    1.6474,
    0.1367,
    1.0461,
    2.1072,
    0.0793,
    0.3246,
    1.587,
    0.2272,
    2.8755,
)

PARAM_COUNT: Final[int] = len(DEFAULT_PARAMS)

PARAM_NAMES: Final[tuple[str, ...]] = (
    "w0_init_stability_again",
    "w1_init_stability_hard",
    "w2_init_stability_good",
    "w3_init_stability_easy",
    "w4_init_difficulty_base",
    "w5_init_difficulty_scale",
    "w6_difficulty_delta",
    "w7_difficulty_mean_reversion",
    "w8_stability_growth",
    "w9_stability_decay_scale",
    "w10_stability_retrievability_slope",
    "w11_lapse_base",
    "w12_lapse_difficulty_power",
    "w13_lapse_stability_power",
    "w14_lapse_retrievability_slope",
    "w15_hard_penalty",
    "w16_easy_bonus",
)


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _coerce_params(params: Sequence[float] | None) -> tuple[float, ...]:
    values = DEFAULT_PARAMS if params is None else tuple(float(item) for item in params)
    if len(values) != PARAM_COUNT:
        raise RatingMappingError(
            f"FSRS 参数必须是 {PARAM_COUNT} 个浮点数（FSRS-4.5），收到 {len(values)} 个"
        )
    for index, value in enumerate(values):
        if not math.isfinite(value):
            raise RatingMappingError(f"FSRS 参数第 {index} 项不是有限数：{value!r}")
    return values


@dataclass(frozen=True, slots=True)
class CardState:
    """一张卡的记忆状态（FSRS 的 S/D 两维）。"""

    stability: float
    difficulty: float
    reviews: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "stability", _clamp(float(self.stability), MIN_STABILITY, MAX_STABILITY))
        object.__setattr__(
            self, "difficulty", _clamp(float(self.difficulty), MIN_DIFFICULTY, MAX_DIFFICULTY)
        )


def initial_stability(rating: int, params: Sequence[float] | None = None) -> float:
    weights = _coerce_params(params)
    grade = validate_rating(rating)
    return max(weights[grade - 1], MIN_STABILITY)


def initial_difficulty(rating: int, params: Sequence[float] | None = None) -> float:
    weights = _coerce_params(params)
    grade = validate_rating(rating)
    raw = weights[4] - math.exp(weights[5] * (grade - 1)) + 1.0
    return _clamp(raw, MIN_DIFFICULTY, MAX_DIFFICULTY)


def retrieval_probability(elapsed: float, stability: float) -> float:
    """``R(t, S)``：间隔 t 天后仍能回忆的概率。"""

    safe_stability = max(float(stability), MIN_STABILITY)
    days = max(float(elapsed), 0.0)
    return _clamp((1.0 + FACTOR * days / safe_stability) ** DECAY, 0.0, 1.0)


def next_difficulty(
    difficulty: float,
    rating: int,
    params: Sequence[float] | None = None,
) -> float:
    weights = _coerce_params(params)
    grade = validate_rating(rating)
    delta = difficulty - weights[6] * (grade - 3)
    # 均值回归目标取 w[4]（FSRS-4.5 的 D0(4) 近似）。
    regressed = weights[7] * weights[4] + (1.0 - weights[7]) * delta
    return _clamp(regressed, MIN_DIFFICULTY, MAX_DIFFICULTY)


def next_stability(
    difficulty: float,
    stability: float,
    retrievability: float,
    rating: int,
    params: Sequence[float] | None = None,
) -> float:
    weights = _coerce_params(params)
    grade = validate_rating(rating)
    safe_stability = max(float(stability), MIN_STABILITY)
    safe_retrievability = _clamp(float(retrievability), 0.0, 1.0)

    if grade == 1:
        lapsed = (
            weights[11]
            * difficulty ** -weights[12]
            * ((safe_stability + 1.0) ** weights[13] - 1.0)
            * math.exp(weights[14] * (1.0 - safe_retrievability))
        )
        # 遗忘是退步：间隔不超过原稳定性，也不低于下限。
        return _clamp(min(lapsed, safe_stability), MIN_STABILITY, MAX_STABILITY)

    hard_penalty = weights[15] if grade == 2 else 1.0
    easy_bonus = weights[16] if grade == 4 else 1.0
    growth = (
        1.0
        + math.exp(weights[8])
        * (11.0 - difficulty)
        * safe_stability ** -weights[9]
        * (math.exp((1.0 - safe_retrievability) * weights[10]) - 1.0)
        * hard_penalty
        * easy_bonus
    )
    grown = safe_stability * growth
    # 答对后稳定性不允许下降（数值边界时 growth 可能 < 1）。
    return _clamp(max(grown, safe_stability), MIN_STABILITY, MAX_STABILITY)


def introduce(rating: int, params: Sequence[float] | None = None) -> CardState:
    """第一条复习：用 S0/D0 初始化。"""

    grade = validate_rating(rating)
    return CardState(
        stability=initial_stability(grade, params),
        difficulty=initial_difficulty(grade, params),
        reviews=1,
    )


def review(
    state: CardState,
    rating: int,
    elapsed: float,
    params: Sequence[float] | None = None,
) -> CardState:
    """按 FSRS 更新一次状态（先算 R，再更新 D/S）。"""

    grade = validate_rating(rating)
    retrievability = retrieval_probability(elapsed, state.stability)
    difficulty = next_difficulty(state.difficulty, grade, params)
    stability = next_stability(
        state.difficulty, state.stability, retrievability, grade, params
    )
    return CardState(stability=stability, difficulty=difficulty, reviews=state.reviews + 1)


def replay_sequences(
    sequences: Iterable[ReviewSequence],
    params: Sequence[float] | None = None,
) -> list[Observation]:
    """重放（replay）历史，产出每条"非首条"记录的预测保持率与实际结果。

    这就是校准曲线的数据源：预测“按当前参数，这张卡在隔了 t 天后还能回忆
    的概率”，实际“这次 rating 是否 >= 2”。首条记录没有前序、无法预测，
    不计入。
    """

    observations: list[Observation] = []
    for sequence in sequences:
        state: CardState | None = None
        previous_time = None
        for record in sequence.records:
            if state is None:
                state = introduce(record.rating, params)
                previous_time = record.review_time
                continue
            assert previous_time is not None
            elapsed = elapsed_days(previous_time, record.review_time)
            predicted = retrieval_probability(elapsed, state.stability)
            observations.append(
                Observation(
                    predicted=predicted,
                    actual=record.outcome,
                    rating=record.rating,
                    elapsed_days=elapsed,
                    card_id=record.card_id,
                    review_time=record.review_time,
                )
            )
            state = review(state, record.rating, elapsed, params)
            previous_time = record.review_time
    return observations


def replay(
    sequences: Iterable[ReviewSequence],
    params: Sequence[float] | None = None,
) -> list[Observation]:
    """``replay_sequences`` 的别名（CLI/文档里更短的名字）。"""

    return replay_sequences(sequences, params)