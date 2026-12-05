"""证据事件规整、防呆校验与六档权重（项目书 4.2 / 7.4，CONTRACTS §4 §10）。

全部是**纯函数**：不碰数据库、不读时钟，方便单测；``SqlEvidenceEventStore``
负责在事务里调用它们。

四口径不可互替（CONTRACTS §10 / 项目书 489–496）：

* ``evidence_type`` —— 证据情境（E1–E6）；
* ``evidence_weight`` —— 本次情境在 V1 估计器里的经验折扣；
* ``independent_sample_count`` —— 独立证据**条数**（不按权重折算）；
* ``mastery_level`` —— 规则映射后的展示状态（只由 ``mastery_mapping`` 产出）。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from app.kernel.contracts.evidence import (
    EVIDENCE_WEIGHTS,
    E6_SUBJECTIVE_WEIGHT,
    HINT_LEVELS_REQUIRING_E3,
    AttemptEventIn,
    EvidenceType,
    HintLevel,
    WeightSource,
)
from app.kernel.errors import ValidationFailed

# ``weight_source='degraded'`` 的固定折扣（CONTRACTS §10：E4 0.90→0.80、E5 0.95→0.85）。
DEGRADED_PENALTY = 0.10

# E6 客观判分的判别标记：V1 不新增列，由 ``step_records`` 里的显式标记区分
# 「沙箱/测试客观判分」与「主观成果自评」。两者权重不同、事后可审计。
OBJECTIVE_MARKERS = ("objective", "auto_graded")


def round_weight(value: float) -> float:
    """权重固定三位小数（禁止"看起来很精"的四位小数）。"""

    return round(float(value), 3)


def is_objective_evidence(step_records: dict | None) -> bool:
    """E6 是否客观判分：``step_records`` 显式给出 ``objective/auto_graded=True``。"""

    if not isinstance(step_records, dict):
        return False
    return any(step_records.get(marker) is True for marker in OBJECTIVE_MARKERS)


def coerce_event(event: AttemptEventIn) -> AttemptEventIn:
    """把外部传入的字符串枚举规整成枚举，并补齐 ``weight_source`` 缺省值。"""

    try:
        evidence_type = EvidenceType(event.evidence_type)
        hint_level = HintLevel(event.hint_level_used)
        weight_source = WeightSource(event.weight_source or WeightSource.V1_PRIOR)
        parent_attempt_id = event.parent_attempt_id
    except ValueError as exc:  # 非法枚举值
        raise ValidationFailed(
            "invalid_evidence_enum",
            "证据类型 / 提示等级 / 权重来源取值非法",
            details={"error": str(exc)},
        ) from exc

    return replace(
        event,
        evidence_type=evidence_type,
        hint_level_used=hint_level,
        weight_source=weight_source,
        parent_attempt_id=parent_attempt_id,
    )


def validate_event(event: AttemptEventIn) -> None:
    """项目书 7.4「强制校验（防呆）」硬规则。"""

    if event.hint_level_used in HINT_LEVELS_REQUIRING_E3 and (
        event.evidence_type is not EvidenceType.E3
    ):
        raise ValidationFailed(
            "hint_level_requires_e3",
            "hint_level_used ∈ {L2,L3,L4} 时 evidence_type 必须为 E3（含 L4，堵 L4+E1 绕过）",
            details={
                "hint_level_used": event.hint_level_used.value,
                "evidence_type": event.evidence_type.value,
            },
        )

    if event.viewed_solution_before_answer and event.evidence_type in (
        EvidenceType.E1,
        EvidenceType.E4,
        EvidenceType.E5,
    ):
        raise ValidationFailed(
            "viewed_solution_requires_e3",
            "查看解析后作答不得记为 E1/E4/E5（独立证据口径）",
            details={"evidence_type": event.evidence_type.value},
        )

    if event.is_retest and event.parent_attempt_id is None:
        raise ValidationFailed(
            "retest_requires_parent",
            "is_retest=True 时 parent_attempt_id 必填",
            details={},
        )

    if event.weight_source is WeightSource.CALIBRATED:
        raise ValidationFailed(
            "calibrated_not_available",
            "V1 只写 v1_prior / degraded；calibrated 需 ≥2000 条且 ≥3 space 的校准门槛",
            details={},
        )

    if event.duration_ms is not None and event.duration_ms < 0:
        raise ValidationFailed(
            "invalid_duration", "duration_ms 不能为负数", details={}
        )

    if event.parser_confidence is not None and not (
        0.0 <= float(event.parser_confidence) <= 1.0
    ):
        raise ValidationFailed(
            "invalid_parser_confidence",
            "parser_confidence 必须在 [0, 1]",
            details={},
        )

    if event.soft_evidence_weight is not None and not (
        -1.0 <= float(event.soft_evidence_weight) <= 1.0
    ):
        raise ValidationFailed(
            "invalid_soft_evidence_weight",
            "soft_evidence_weight 必须在 [-1, 1]",
            details={},
        )


def base_weight(event: AttemptEventIn) -> float:
    """六档权威表：E6 按客观/主观分 0.85 / 0.60，其余查表。"""

    if event.evidence_type is EvidenceType.E6:
        return (
            EVIDENCE_WEIGHTS[EvidenceType.E6]
            if is_objective_evidence(event.step_records)
            else E6_SUBJECTIVE_WEIGHT
        )
    return EVIDENCE_WEIGHTS[event.evidence_type]


@dataclass(frozen=True, slots=True)
class ResolvedWeights:
    """一次写入最终落库的权重口径。"""

    evidence_weight: float
    weight_source: WeightSource
    soft_evidence_weight: float | None


def resolve_weights(event: AttemptEventIn) -> ResolvedWeights:
    """按六档表 + ``weight_source`` 折扣得到最终 ``evidence_weight``。

    * ``v1_prior``：表中值；
    * ``degraded``：基础权重 − 0.10（找不到合规变式题、用原题延迟复测的兜底）；
    * 调用方传入的 ``event.evidence_weight`` 一律忽略——权重由 Store 权威填充，
      避免业务方（或 LLM）现场打权重。
    """

    weight = base_weight(event)
    source = event.weight_source or WeightSource.V1_PRIOR
    if source is WeightSource.DEGRADED:
        weight = max(0.0, weight - DEGRADED_PENALTY)

    soft = event.soft_evidence_weight
    if soft is None and event.evidence_type is EvidenceType.E2:
        # E2 只进辅助统计：用带符号软证据量记录"有提示下完成"的方向，
        # V1 不消费该列（V2 接 CoLearn 式软证据 BKT 时直接可用）。
        soft = weight if event.is_correct else -weight

    return ResolvedWeights(
        evidence_weight=round_weight(weight),
        weight_source=source,
        soft_evidence_weight=None if soft is None else round_weight(float(soft)),
    )


__all__ = [
    "DEGRADED_PENALTY",
    "OBJECTIVE_MARKERS",
    "ResolvedWeights",
    "base_weight",
    "coerce_event",
    "is_objective_evidence",
    "resolve_weights",
    "round_weight",
    "validate_event",
]