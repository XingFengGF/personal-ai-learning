"""共享判分契约（练习 / 诊断 / 测评共用；kernel 级避免跨模块内部 import）。

三态（``GradingSource``）与真实证据等级（``EvidenceType``）在这里一次定义：

* ``objective_auto`` —— 客观题服务端自动判分；按是否看解析 / 提示 / 复测 /
  变式落到 E1/E4/E5 或 E3，只有 E1/E4/E5 进入独立计数与 Beta 后验。
* ``pending_review`` —— 主观题或无法自动判定：返回 ``is_correct=None``，
  **不产出证据类型**，调用方不得写证据（写了会污染后验）。
* ``self_report`` —— 学生自评「会做」：只记低权重 E3（0.20），不进入独立
  计数；同时保留 ``self_report`` 标记以便审计与后续复测。

``grade_answer`` 的行为与改造前 ``assessment.service`` 中的实现逐字一致，
由该模块复导出，既有 ``from app.modules.assessment.service import ...`` 不破坏。
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from app.kernel.contracts.evidence import (
    EVIDENCE_WEIGHTS,
    HINT_LEVELS_REQUIRING_E3,
    INDEPENDENT_EVIDENCE_TYPES,
    EvidenceType,
    HintLevel,
)

#: 可自动判分的题型（小写）。
OBJECTIVE_SINGLE: frozenset[str] = frozenset(
    {"choice", "single_choice", "single", "single_select", "单选"}
)
OBJECTIVE_FILL: frozenset[str] = frozenset(
    {"fill", "fill_blank", "blank", "填空"}
)
OBJECTIVE_JUDGE: frozenset[str] = frozenset(
    {"judge", "true_false", "truefalse", "判断"}
)
OBJECTIVE_CALC: frozenset[str] = frozenset(
    {"simple_calc", "calc", "calculation"}
)
OBJECTIVE_TYPES: frozenset[str] = (
    OBJECTIVE_SINGLE | OBJECTIVE_FILL | OBJECTIVE_JUDGE | OBJECTIVE_CALC
)
#: 题目 ``answer`` JSON 里可能承载标准值的键（按优先级）。
ANSWER_KEYS: tuple[str, ...] = ("value", "answer", "option", "correct", "text", "key")

#: 三态判分来源（写入 step_records / 响应，供审计与前端展示）。
GRADING_SOURCE_VALUES: Mapping[str, str] = MappingProxyType(
    {
        "objective_auto": "客观题服务端自动判分",
        "pending_review": "主观题或无法自动判定，待人工复核；不写证据",
        "self_report": "学生自评「会做」；仅记低权重 E3，不进入独立计数",
    }
)


class GradingSource(str, Enum):
    """一次作答的判分来源（三态）。"""

    OBJECTIVE_AUTO = "objective_auto"
    PENDING_REVIEW = "pending_review"
    SELF_REPORT = "self_report"


@dataclass(frozen=True, slots=True)
class GradingResult:
    """判分结论：三态 + 真实证据等级 + 权重/独立计数口径。"""

    is_correct: bool | None
    source: GradingSource
    evidence_type: EvidenceType | None
    evidence_weight: float | None
    independent: bool

    @property
    def pending(self) -> bool:
        return self.source is GradingSource.PENDING_REVIEW


def normalise_scalar(value: Any) -> str:
    """归一化标量：NFKC、casefold、压缩空白；数字按 ``:g`` 输出。"""

    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return f"{float(value):g}"
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return str(value).strip().casefold()
    text = unicodedata.normalize("NFKC", str(value))
    return " ".join(text.strip().casefold().split())


def _as_sequence(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    return [value]


def answers_equal(expected: Any, submitted: Any) -> bool:
    """归一化比较；空值一律判错（空答案不应算对）。"""

    if expected is None or submitted is None:
        return False
    if isinstance(expected, (list, tuple, set, frozenset)) or isinstance(
        submitted, (list, tuple, set, frozenset)
    ):
        left = {normalise_scalar(item) for item in _as_sequence(expected)}
        right = {normalise_scalar(item) for item in _as_sequence(submitted)}
        left.discard("")
        right.discard("")
        return bool(left) and left == right
    left, right = normalise_scalar(expected), normalise_scalar(submitted)
    if not left or not right:
        return False
    if left == right:
        return True
    # 数值等价：``1`` == ``1.0`` == ``1.00``（只在两边都能解析为有限浮点时生效）。
    left_number, right_number = _as_number(left), _as_number(right)
    return (
        left_number is not None
        and right_number is not None
        and left_number == right_number
    )


def _as_number(text: str) -> float | None:
    """可解析为有限数字时返回 float，否则 ``None``（纯函数、无异常）。"""

    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def extract_answer_value(payload: Any) -> Any:
    """从题目/作答 JSON 中取出可比较的值。

    题目 ``answer`` 是 JSON object（``{"value": 2}`` / ``{"option": "A"}``）；
    学员提交可能是裸字符串。这里统一成标量（或列表）再比较。
    """

    if isinstance(payload, Mapping):
        for key in ANSWER_KEYS:
            if key in payload and payload[key] is not None:
                return payload[key]
        if len(payload) == 1:
            return next(iter(payload.values()))
        return None
    return payload


def grade_answer(
    question_type: str | None,
    expected_answer: Any,
    submitted: Any,
) -> bool | None:
    """返回 ``True``/``False``；主观题返回 ``None``（待人工复核）。"""

    qtype = (question_type or "").strip().casefold()
    if qtype not in OBJECTIVE_TYPES:
        return None
    return answers_equal(
        extract_answer_value(expected_answer),
        extract_answer_value(submitted),
    )


def resolve_grading(
    question_type: str | None,
    expected_answer: Any,
    submitted: Any,
    *,
    self_report: bool = False,
    viewed_solution: bool = False,
    hint_level: HintLevel = HintLevel.L0,
    is_retest: bool = False,
    is_variant: bool = False,
) -> GradingResult:
    """把一次作答解析成三态结论 + 真实证据等级。

    * ``self_report`` 优先：学生自评「会做」记 E3（0.20），不进入独立计数；
    * 客观题按归一化比较自动判分；看解析 / L2–L4 提示强制降为 E3；
    * 复测 / 变式分别落 E4 / E5（仍属独立证据）；
    * 主观题或无法判定 → ``pending_review``，``evidence_type=None``。
    """

    if self_report:
        return GradingResult(
            is_correct=True,
            source=GradingSource.SELF_REPORT,
            evidence_type=EvidenceType.E3,
            evidence_weight=EVIDENCE_WEIGHTS[EvidenceType.E3],
            independent=False,
        )

    verdict = grade_answer(question_type, expected_answer, submitted)
    if verdict is None:
        return GradingResult(
            is_correct=None,
            source=GradingSource.PENDING_REVIEW,
            evidence_type=None,
            evidence_weight=None,
            independent=False,
        )

    if viewed_solution or hint_level in HINT_LEVELS_REQUIRING_E3:
        evidence_type = EvidenceType.E3
    elif is_variant:
        evidence_type = EvidenceType.E5
    elif is_retest:
        evidence_type = EvidenceType.E4
    else:
        evidence_type = EvidenceType.E1

    return GradingResult(
        is_correct=bool(verdict),
        source=GradingSource.OBJECTIVE_AUTO,
        evidence_type=evidence_type,
        evidence_weight=EVIDENCE_WEIGHTS[evidence_type],
        independent=evidence_type in INDEPENDENT_EVIDENCE_TYPES,
    )


__all__ = [
    "ANSWER_KEYS",
    "GRADING_SOURCE_VALUES",
    "GradingResult",
    "GradingSource",
    "OBJECTIVE_CALC",
    "OBJECTIVE_FILL",
    "OBJECTIVE_JUDGE",
    "OBJECTIVE_SINGLE",
    "OBJECTIVE_TYPES",
    "answers_equal",
    "extract_answer_value",
    "grade_answer",
    "normalise_scalar",
    "resolve_grading",
]
