"""4.4 第 1 层诊断选题（确定性，纯函数；**不复用 AQSE 的 5.1 排序**）。

公式（项目书 745–754）：

    q_j = clamp(p_k − γ · (d_j − 0.5), 0.05, 0.95)

``p_k`` 为该知识点当前 ``mastery_estimate``，``γ`` 默认 0.5（可配）。选
``|q_j − 0.5|`` 最小者（即"最接近五五开"= 信息量最大）。难度缺失时
``q_j = p_k``。

tie-break（确定性，保证同输入同输出）：``|q−0.5|`` → 题型未出现过 →
难度升序 → ``question_id`` 字符串升序。项目书的「拓扑靠前 > 考试权重」两
档在本模块拿不到（``diagnosis`` 只依赖 questions/identity 契约，不 import
``knowledge``），故退化为余下两档；先验全为 0.5 时选题因此仍由确定性链决定。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.modules.questions.contracts import QuestionInfo

MIN_PROBABILITY = 0.05
MAX_PROBABILITY = 0.95
DEFAULT_GAMMA = 0.5
MAX_PER_KNOWLEDGE_POINT = 3
MAX_QUESTIONS_PER_SESSION = 20


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def predicted_probability(
    p_k: float,
    difficulty: float | None,
    *,
    gamma: float = DEFAULT_GAMMA,
) -> float:
    """``q_j = clamp(p_k − γ(d_j − 0.5), 0.05, 0.95)``；难度缺失时 ``q_j = p_k``。"""

    base = _clamp(float(p_k), MIN_PROBABILITY, MAX_PROBABILITY)
    if difficulty is None:
        return base
    gamma_value = max(0.0, float(gamma))
    return _clamp(
        base - gamma_value * (float(difficulty) - 0.5),
        MIN_PROBABILITY,
        MAX_PROBABILITY,
    )


@dataclass(frozen=True, slots=True)
class SelectionDecision:
    """一次选题结果。"""

    question: QuestionInfo
    knowledge_point_id: UUID
    predicted_probability: float


def _pick_knowledge_point(
    question: QuestionInfo,
    per_kp_counts: Mapping[UUID, int],
    max_per_kp: int,
) -> UUID | None:
    """多选题取"已作答最少"的主知识点；同等时按 UUID 字符串定序。"""

    eligible = [
        kp
        for kp in question.knowledge_point_ids
        if int(per_kp_counts.get(kp, 0)) < int(max_per_kp)
    ]
    if not eligible:
        return None
    return min(eligible, key=lambda kp: (int(per_kp_counts.get(kp, 0)), str(kp)))


def select_question(
    candidates: Sequence[QuestionInfo],
    *,
    p_by_knowledge_point: Mapping[UUID, float],
    asked_question_ids: Sequence[UUID] | set[UUID] = (),
    per_knowledge_point_counts: Mapping[UUID, int] | None = None,
    asked_question_types: Sequence[str] | set[str] = (),
    max_per_knowledge_point: int = MAX_PER_KNOWLEDGE_POINT,
    gamma: float = DEFAULT_GAMMA,
) -> SelectionDecision | None:
    """从候选中选下一题；无可用候选返回 ``None``。"""

    asked = set(asked_question_ids)
    counts = dict(per_knowledge_point_counts or {})
    seen_types = set(asked_question_types)
    best_key: tuple[float, int, float, str] | None = None
    best: SelectionDecision | None = None
    for candidate in candidates:
        if candidate.question_id in asked:
            continue
        knowledge_point_id = _pick_knowledge_point(
            candidate, counts, max_per_knowledge_point
        )
        if knowledge_point_id is None:
            continue
        p_k = float(p_by_knowledge_point.get(knowledge_point_id, 0.5))
        probability = predicted_probability(p_k, candidate.difficulty, gamma=gamma)
        novelty = 0 if candidate.question_type not in seen_types else 1
        difficulty_key = (
            0.5
            if candidate.difficulty is None
            else round(float(candidate.difficulty), 6)
        )
        key = (
            round(abs(probability - 0.5), 12),
            novelty,
            difficulty_key,
            str(candidate.question_id),
        )
        if best_key is None or key < best_key:
            best_key = key
            best = SelectionDecision(
                question=candidate,
                knowledge_point_id=knowledge_point_id,
                predicted_probability=probability,
            )
    return best


__all__ = [
    "DEFAULT_GAMMA",
    "MAX_PER_KNOWLEDGE_POINT",
    "MAX_QUESTIONS_PER_SESSION",
    "SelectionDecision",
    "predicted_probability",
    "select_question",
]