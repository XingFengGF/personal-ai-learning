"""Attempt evidence contract (project book 4.2 / 7.4).

``attempt_events`` is the only source of learning evidence. Business modules
must record through ``EvidenceEventStore``; they may not write the table
directly. The weight table below is intentionally a fixed V1 prior, not a
statistical calibration result.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping
from uuid import UUID

from app.kernel.contracts.context import RequestContext


class EvidenceType(str, Enum):
    E1 = "E1"  # 独立作答
    E2 = "E2"  # 轻提示后作答
    E3 = "E3"  # 引导/讲解后作答
    E4 = "E4"  # 延迟复测
    E5 = "E5"  # 变式/迁移作答
    E6 = "E6"  # 项目/实践成果


class HintLevel(str, Enum):
    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"


class WeightSource(str, Enum):
    V1_PRIOR = "v1_prior"
    CALIBRATED = "calibrated"
    DEGRADED = "degraded"


# 项目书 4.2《V1 权重：六档经验权重》权威表。
# E6 的 0.85 仅适用于沙箱/测试客观判分；主观自评使用 E6_SUBJECTIVE_WEIGHT=0.60。
EVIDENCE_WEIGHTS: Mapping[EvidenceType, float] = MappingProxyType(
    {
        EvidenceType.E1: 1.00,
        EvidenceType.E5: 0.95,
        EvidenceType.E4: 0.90,
        EvidenceType.E6: 0.85,
        EvidenceType.E2: 0.40,
        EvidenceType.E3: 0.20,
    }
)
E6_SUBJECTIVE_WEIGHT: float = 0.60

# String-keyed view for serialization/config use; the enum-keyed table above is
# the typed API. Both intentionally expose the same V1 priors.
EVIDENCE_WEIGHTS_BY_CODE: Mapping[str, float] = MappingProxyType(
    {evidence.value: weight for evidence, weight in EVIDENCE_WEIGHTS.items()}
)

# 只有 E1/E4/E5 进入 Beta 后验；n_ind 按事件条数统计，不按权重折算。
INDEPENDENT_EVIDENCE_TYPES: frozenset[EvidenceType] = frozenset(
    {EvidenceType.E1, EvidenceType.E4, EvidenceType.E5}
)

# L2/L3/L4 必须对应 E3（含 L4，堵住 L4+E1 绕过）。
HINT_LEVELS_REQUIRING_E3: frozenset[HintLevel] = frozenset(
    {HintLevel.L2, HintLevel.L3, HintLevel.L4}
)


def evidence_weight_for(
    evidence_type: EvidenceType,
    *,
    objective: bool = True,
) -> float:
    """Return the V1 prior weight for an evidence type."""

    if evidence_type is EvidenceType.E6 and not objective:
        return E6_SUBJECTIVE_WEIGHT
    return EVIDENCE_WEIGHTS[evidence_type]


@dataclass(frozen=True, slots=True)
class AttemptEventIn:
    """An event submitted by a business module; the store fills weights."""

    space_id: UUID
    user_id: UUID
    question_id: UUID
    question_version: int
    evidence_type: EvidenceType
    hint_level_used: HintLevel
    client_attempt_id: UUID
    is_correct: bool
    viewed_solution_before_answer: bool = False
    is_retest: bool = False
    parent_attempt_id: UUID | None = None
    duration_ms: int | None = None
    step_records: dict[str, Any] | None = None
    error_type: str | None = None
    hint_detail: dict[str, Any] | None = None
    parser_confidence: float | None = None
    external_task_id: str | None = None
    evidence_weight: float | None = None
    weight_source: WeightSource = WeightSource.V1_PRIOR
    soft_evidence_weight: float | None = None


@dataclass(frozen=True, slots=True)
class AttemptEventOut:
    """Persisted evidence with server-assigned identifiers and weights."""

    attempt_id: UUID
    space_id: UUID
    user_id: UUID
    question_id: UUID
    question_version: int
    evidence_type: EvidenceType
    hint_level_used: HintLevel
    is_correct: bool
    evidence_weight: float
    weight_source: WeightSource
    created_at: datetime
    client_attempt_id: UUID
    viewed_solution_before_answer: bool = False
    is_retest: bool = False
    parent_attempt_id: UUID | None = None
    duration_ms: int | None = None
    step_records: dict[str, Any] | None = None
    error_type: str | None = None
    hint_detail: dict[str, Any] | None = None
    parser_confidence: float | None = None
    external_task_id: str | None = None
    soft_evidence_weight: float | None = None
    corrects_attempt_id: UUID | None = None
    estimator_version: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class EvidenceEventStore(ABC):
    """The only writer of ``attempt_events``."""

    @abstractmethod
    async def record(
        self,
        ctx: RequestContext,
        event: AttemptEventIn,
    ) -> AttemptEventOut:
        """Validate, weight and append one evidence event idempotently."""

    @abstractmethod
    async def correct(
        self,
        ctx: RequestContext,
        original_attempt_id: UUID,
        event: AttemptEventIn,
    ) -> AttemptEventOut:
        """Append a reversing event; history rows are never overwritten."""