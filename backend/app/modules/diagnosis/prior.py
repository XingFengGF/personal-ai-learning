"""第 0 层先验降级链（项目书 4.4，纯函数）。

    优先级 0：imported（历史成绩/错题本统计；正确率收缩到 [0.1,0.9]，
              ``n0 = min(0.5 × 题量, 10)``，``prior_confidence = 0.45``）
    优先级 0'：self_report（``m ∈ {0.3,0.5,0.7}``、``n0 = 2``、0.30）
    优先级 1：graph_topology（真实先修拓扑 + 均匀 CPT → ``Beta(1,1)``、0.35）
    优先级 2：peer_aggregate（样本 ≥30 才启用，``n0 = min(n/3, 10)``、0.25）
    优先级 3：llm_draft（只出图结构，**CPT 强制均匀**、0.15）
    兜底：uniform（``0.5, 1``，显式低置信）

硬约束：LLM 永不产出条件概率数值，因此 ``llm_draft`` 的 payload 即使带了
``m`` / ``accuracy`` 也一律忽略，均值固定 0.5。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.modules.diagnosis.contracts import (
    PRIOR_CONFIDENCE,
    PRIOR_N0_CAP,
    PRIOR_PRIORITY,
    UNIFORM_PRIOR,
    Prior,
)

#: ``payload`` 里表示「正确率」的候选键（导入成绩 / 跨用户聚合共用）。
ACCURACY_KEYS: tuple[str, ...] = (
    "accuracy",
    "correct_rate",
    "success_rate",
    "mastery",
    "mean",
    "m",
)

#: ``payload`` 里表示「题量 / 样本数」的候选键。
COUNT_KEYS: tuple[str, ...] = (
    "question_count",
    "item_count",
    "attempted",
    "sample_count",
    "n",
    "total",
    "count",
)

#: 自评三档 → Beta 均值（4.4：``m ∈ {0.3, 0.5, 0.7}``）。
SELF_REPORT_LEVELS: dict[str, float] = {
    "low": 0.3,
    "medium": 0.5,
    "high": 0.7,
}

IMPORTED_ACCURACY_FLOOR = 0.1
IMPORTED_ACCURACY_CEILING = 0.9
PEER_MIN_SAMPLES = 30
SELF_REPORT_N0 = 2.0
GRAPH_TOPOLOGY_N0 = 2.0
LLM_DRAFT_N0 = 2.0


def _first_float(payload: Mapping[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key not in payload:
            continue
        value = payload.get(key)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                continue
    return None


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _version(payload: Mapping[str, Any], source: str) -> str:
    for key in ("graph_version", "version", "source_version"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return f"{source}:v1"


def imported_prior(
    payload: Mapping[str, Any],
    *,
    confidence: float | None = None,
    version: str | None = None,
) -> Prior | None:
    """导入成绩：正确率收缩到 ``[0.1, 0.9]``，``n0 = min(0.5×题量, 10)``。"""

    accuracy = _first_float(payload, ACCURACY_KEYS)
    count = _first_float(payload, COUNT_KEYS)
    if accuracy is None or count is None or count <= 0.0:
        return None
    mean = _clamp(accuracy, IMPORTED_ACCURACY_FLOOR, IMPORTED_ACCURACY_CEILING)
    n0 = min(0.5 * count, PRIOR_N0_CAP)
    return Prior(
        m=mean,
        n0=n0,
        source="imported",
        confidence=(
            confidence if confidence is not None else PRIOR_CONFIDENCE["imported"]
        ),
        version=version or _version(payload, "imported"),
    )


def self_report_prior(
    payload: Mapping[str, Any],
    *,
    confidence: float | None = None,
    version: str | None = None,
) -> Prior | None:
    """自评：``level ∈ {low, medium, high}`` 或直接给 ``m``；``n0 = 2``。"""

    level = payload.get("level")
    mean: float | None = None
    if isinstance(level, str) and level.strip().lower() in SELF_REPORT_LEVELS:
        mean = SELF_REPORT_LEVELS[level.strip().lower()]
    else:
        raw = _first_float(payload, ("m", "mastery", "confidence_level", "score"))
        if raw is not None:
            mean = _clamp(raw, 0.0, 1.0)
    if mean is None:
        return None
    return Prior(
        m=mean,
        n0=SELF_REPORT_N0,
        source="self_report",
        confidence=(
            confidence if confidence is not None else PRIOR_CONFIDENCE["self_report"]
        ),
        version=version or _version(payload, "self_report"),
    )


def graph_topology_prior(
    payload: Mapping[str, Any],
    *,
    confidence: float | None = None,
    version: str | None = None,
) -> Prior | None:
    """公共图谱命中：均匀 CPT → ``Beta(1,1)``（即 ``m=0.5, n0=2``）。"""

    return Prior(
        m=0.5,
        n0=GRAPH_TOPOLOGY_N0,
        source="graph_topology",
        confidence=(
            confidence
            if confidence is not None
            else PRIOR_CONFIDENCE["graph_topology"]
        ),
        version=version or _version(payload, "graph_topology"),
    )


def peer_aggregate_prior(
    payload: Mapping[str, Any],
    *,
    confidence: float | None = None,
    version: str | None = None,
) -> Prior | None:
    """跨用户匿名聚合：样本 ≥30 才启用，``n0 = min(n/3, 10)``。"""

    count = _first_float(payload, COUNT_KEYS)
    accuracy = _first_float(payload, ACCURACY_KEYS)
    if count is None or count < PEER_MIN_SAMPLES or accuracy is None:
        return None
    mean = _clamp(accuracy, 0.0, 1.0)
    n0 = min(count / 3.0, PRIOR_N0_CAP)
    return Prior(
        m=mean,
        n0=n0,
        source="peer_aggregate",
        confidence=(
            confidence
            if confidence is not None
            else PRIOR_CONFIDENCE["peer_aggregate"]
        ),
        version=version or _version(payload, "peer_aggregate"),
    )


def llm_draft_prior(
    payload: Mapping[str, Any],
    *,
    confidence: float | None = None,
    version: str | None = None,
) -> Prior | None:
    """LLM 图草案：只接受图结构，均值强制 0.5（**永不使用 payload 里的概率**）。"""

    return Prior(
        m=0.5,
        n0=LLM_DRAFT_N0,
        source="llm_draft",
        confidence=(
            confidence if confidence is not None else PRIOR_CONFIDENCE["llm_draft"]
        ),
        version=version or _version(payload, "llm_draft"),
    )


_BUILDERS = {
    "imported": imported_prior,
    "self_report": self_report_prior,
    "graph_topology": graph_topology_prior,
    "peer_aggregate": peer_aggregate_prior,
    "llm_draft": llm_draft_prior,
}


def prior_from_signal(source: str, signal: Any) -> Prior | None:
    """把一档信号换算成 :class:`Prior`；该档不可用返回 ``None``。

    ``signal`` 既可以是 :class:`app.modules.diagnosis.contracts.PriorSignal`，
    也可以是带 ``payload`` / ``confidence`` / ``version`` 属性的行对象（ORM）。
    """

    builder = _BUILDERS.get(source)
    if builder is None:
        return None
    payload = getattr(signal, "payload", None) or {}
    if not isinstance(payload, Mapping):
        payload = {}
    confidence = getattr(signal, "confidence", None)
    version = getattr(signal, "version", None)
    return builder(payload, confidence=confidence, version=version)


def resolve_prior(signals: Mapping[str, Any]) -> Prior:
    """按降级链选第一条可用信号；全不可用 → ``uniform(0.5, 1)``。"""

    for source in PRIOR_PRIORITY:
        signal = signals.get(source)
        if signal is None:
            continue
        prior = prior_from_signal(source, signal)
        if prior is not None:
            return prior
    return UNIFORM_PRIOR


__all__ = [
    "ACCURACY_KEYS",
    "COUNT_KEYS",
    "PEER_MIN_SAMPLES",
    "SELF_REPORT_LEVELS",
    "graph_topology_prior",
    "imported_prior",
    "llm_draft_prior",
    "peer_aggregate_prior",
    "prior_from_signal",
    "resolve_prior",
    "self_report_prior",
]