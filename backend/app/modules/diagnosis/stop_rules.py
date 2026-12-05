"""停诊规则（4.4 第 1 层，纯函数）。

任务书给定的五条规则，任一命中即停诊并写 ``provisional`` 结论：

1. 达到 ``question_budget``（默认 20 题）；
2. 关键节点置信区间半宽 < 0.15；
3. 连续 3 题结果与预测一致（按知识点计，对应 4.4 的 ``S(k)`` 子序列）；
4. 用户主动停止（由服务层直接调用 finalize，不经过本函数）；
5. 单次 session 累计时长 > 10 分钟。

「预测」取选题时算出的 ``q_j``：``q_j >= 0.5`` 预测"会做对"，否则预测
"会做错"。没有记录预测（历史数据）的节点不参与规则③，但仍参与其余规则。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

DEFAULT_QUESTION_BUDGET = 20
DEFAULT_HALF_WIDTH_THRESHOLD = 0.15
DEFAULT_PREDICTION_STREAK = 3
DEFAULT_MAX_SESSION_MS = 600_000  # 10 分钟

STOP_BUDGET = "question_budget_exhausted"
STOP_HALF_WIDTH = "credible_interval_narrow"
STOP_STREAK = "prediction_streak"
STOP_DURATION = "duration_exceeded"
STOP_USER = "user_stopped"


@dataclass(frozen=True, slots=True)
class NodeRecord:
    """停诊判定需要的最小节点信息（与 ORM 解耦，便于单测）。"""

    knowledge_point_id: UUID
    is_correct: bool
    predicted_probability: float | None = None
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class StopDecision:
    """停诊判定结果。"""

    should_stop: bool
    reason: str | None = None
    detail: dict[str, object] = field(default_factory=dict)


def total_duration_ms(nodes: Sequence[NodeRecord]) -> int:
    return sum(max(0, int(node.duration_ms or 0)) for node in nodes)


def key_knowledge_point(nodes: Sequence[NodeRecord]) -> UUID | None:
    """关键节点 = 本次会话作答最多的知识点；并列为空时按 UUID 定序。"""

    if not nodes:
        return None
    counts: dict[UUID, int] = {}
    for node in nodes:
        counts[node.knowledge_point_id] = counts.get(node.knowledge_point_id, 0) + 1
    return min(counts, key=lambda kp: (-counts[kp], str(kp)))


def _matches_prediction(node: NodeRecord) -> bool | None:
    if node.predicted_probability is None:
        return None
    return bool(node.is_correct) == (float(node.predicted_probability) >= 0.5)


def prediction_streak(
    nodes: Sequence[NodeRecord],
    *,
    length: int = DEFAULT_PREDICTION_STREAK,
) -> tuple[UUID | None, int]:
    """按知识点统计「连续结果与预测一致」的最大长度（``nodes`` 需按作答序）。"""

    if length <= 0:
        return None, 0
    streaks: dict[UUID, int] = {}
    best_kp: UUID | None = None
    best = 0
    for node in nodes:
        matched = _matches_prediction(node)
        if matched is None:
            streaks[node.knowledge_point_id] = 0
            continue
        if matched:
            streak = streaks.get(node.knowledge_point_id, 0) + 1
        else:
            streak = 0
        streaks[node.knowledge_point_id] = streak
        if streak > best:
            best = streak
            best_kp = node.knowledge_point_id
    return best_kp, best


def evaluate(
    nodes: Sequence[NodeRecord],
    *,
    asked_count: int,
    question_budget: int = DEFAULT_QUESTION_BUDGET,
    key_half_width: float | None = None,
    half_width_threshold: float = DEFAULT_HALF_WIDTH_THRESHOLD,
    streak_length: int = DEFAULT_PREDICTION_STREAK,
    duration_limit_ms: int = DEFAULT_MAX_SESSION_MS,
) -> StopDecision:
    """按 ①→②→③→⑤ 的顺序逐条判定（④ 由服务层处理）。"""

    if asked_count >= max(1, int(question_budget)):
        return StopDecision(
            True,
            STOP_BUDGET,
            {"asked_count": asked_count, "question_budget": int(question_budget)},
        )
    if key_half_width is not None and float(key_half_width) < float(
        half_width_threshold
    ):
        return StopDecision(
            True,
            STOP_HALF_WIDTH,
            {
                "key_half_width": round(float(key_half_width), 6),
                "threshold": float(half_width_threshold),
            },
        )
    streak_kp, streak = prediction_streak(nodes, length=streak_length)
    if streak >= int(streak_length):
        return StopDecision(
            True,
            STOP_STREAK,
            {
                "knowledge_point_id": str(streak_kp),
                "streak": streak,
            },
        )
    duration = total_duration_ms(nodes)
    if duration >= int(duration_limit_ms):
        return StopDecision(
            True,
            STOP_DURATION,
            {"duration_ms": duration, "limit_ms": int(duration_limit_ms)},
        )
    return StopDecision(False, None, {})


__all__ = [
    "DEFAULT_HALF_WIDTH_THRESHOLD",
    "DEFAULT_MAX_SESSION_MS",
    "DEFAULT_PREDICTION_STREAK",
    "DEFAULT_QUESTION_BUDGET",
    "NodeRecord",
    "STOP_BUDGET",
    "STOP_DURATION",
    "STOP_HALF_WIDTH",
    "STOP_STREAK",
    "STOP_USER",
    "StopDecision",
    "evaluate",
    "key_knowledge_point",
    "prediction_streak",
    "total_duration_ms",
]