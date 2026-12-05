"""Per-question-type validators (project book 3.2 / RD 390-401).

The quality grade in :mod:`app.modules.questions.quality` is a *pure* function of
an evidence dictionary. This module produces the deterministic part of that
evidence: one registered validator per question shape, each returning a
:class:`ValidationResult` that can be turned into ``quality_evidence``.

V1 validators (no external dependency, no network call, no LLM):

``math_expression``
    Safe evaluation / simplification of a candidate and a reference expression
    with a pure-Python ``ast`` walker (``+ - * / **``, parentheses, unary sign).
    Values are exact :class:`fractions.Fraction`; equivalence is numeric with a
    relative tolerance so ``1/2`` == ``0.5`` and ``2*(3+4)`` == ``14``.
``choice_single`` / ``choice_multiple``
    Option-label and option-text uniqueness, ambiguity detection (two options
    that are numerically equivalent), "answer inside options", and multi-answer
    detection for single-choice questions.
``text_exact`` / ``text_normalized``
    Compare the stated answer with an explicit reference. The normalized variant
    folds whitespace, case and full/half width (NFKC).
``rubric_manual``
    Subjective questions (essay / proof) can never be auto-verified; they are
    routed to a human reviewer and cap the grade at C.

Grade effect (see ``quality.derive_quality_grade``): a passing deterministic
check is independent evidence and supports **B** (``evidence_grade_cap="B"``).
A failing check caps the question at **C** (``evidence_grade_cap="C"``); the
import path writes the returned evidence into ``quality_evidence`` so a
self-reported ``authority_ref`` can no longer lift an unverified row.
"""

from __future__ import annotations

import ast
import math
import unicodedata
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Iterable, Mapping, Protocol

from app.kernel.errors import ValidationFailed

# --------------------------------------------------------------------- names
MATH_EXPRESSION = "math_expression"
CHOICE_SINGLE = "choice_single"
CHOICE_MULTIPLE = "choice_multiple"
TEXT_EXACT = "text_exact"
TEXT_NORMALIZED = "text_normalized"
RUBRIC_MANUAL = "rubric_manual"

GRADE_B = "B"
GRADE_C = "C"

#: Relative + absolute tolerance used when a value is not exactly rational.
REL_TOLERANCE = 1e-9
#: Guard against ``9 ** 9 ** 9`` style expressions.
MAX_EXPONENT = 64
#: Longest option list / answer list the choice validators will inspect.
MAX_OPTIONS = 50


class ExpressionError(ValueError):
    """A candidate expression cannot be parsed or evaluated safely."""


# ------------------------------------------------------------------- results
@dataclass(frozen=True, slots=True)
class ValidationResult:
    """One validator verdict, JSON-serialisable for ``quality_evidence``."""

    validator: str
    passed: bool
    details: dict[str, Any] = field(default_factory=dict)
    evidence_grade_cap: str = GRADE_C

    @classmethod
    def success(
        cls,
        validator: str,
        details: Mapping[str, Any] | None = None,
        *,
        evidence_grade_cap: str = GRADE_B,
    ) -> ValidationResult:
        return cls(
            validator=validator,
            passed=True,
            details=dict(details or {}),
            evidence_grade_cap=evidence_grade_cap,
        )

    @classmethod
    def failure(
        cls,
        validator: str,
        details: Mapping[str, Any] | None = None,
        *,
        evidence_grade_cap: str = GRADE_C,
    ) -> ValidationResult:
        return cls(
            validator=validator,
            passed=False,
            details=dict(details or {}),
            evidence_grade_cap=evidence_grade_cap,
        )

    def to_dict(self) -> dict[str, Any]:
        """API/JSONB payload (``POST /questions/{id}/validate`` response shape)."""

        return {
            "passed": self.passed,
            "validator": self.validator,
            "details": dict(self.details),
            "evidence_grade_cap": self.evidence_grade_cap,
        }


class Validator(Protocol):
    """Structural protocol implemented by every registered validator."""

    name: str
    question_types: tuple[str, ...]

    def validate(self, question: Mapping[str, Any]) -> ValidationResult: ...


# ----------------------------------------------------------- expression core
def _clean_expression(expression: str) -> str:
    """Normalise a human-written expression into plain Python arithmetic."""

    if not isinstance(expression, str):
        raise ExpressionError("表达式必须是字符串")
    text = unicodedata.normalize("NFKC", expression).strip()
    for source, target in (
        ("×", "*"),
        ("·", "*"),
        ("÷", "/"),
        ("−", "-"),
        ("–", "-"),
        ("—", "-"),
        ("^", "**"),
    ):
        text = text.replace(source, target)
    if text.startswith("$") and text.endswith("$") and len(text) > 2:
        text = text[1:-1].strip()
    if "=" in text:
        # "x = 1/2", "2+2 = 4" → compare/validate the right-hand side.
        parts = [part.strip() for part in text.split("=") if part.strip()]
        if not parts:
            raise ExpressionError("表达式为空")
        text = parts[-1]
    if not text:
        raise ExpressionError("表达式为空")
    if len(text) > 500:
        raise ExpressionError("表达式过长")
    return text


def _constant(value: Any) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExpressionError(f"不支持的常量：{value!r}")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ExpressionError("常量必须是有限数值")
        # Fraction(str(0.1)) keeps the decimal the author wrote.
        return Fraction(str(value))
    return Fraction(value)


def _eval_node(node: ast.AST) -> Fraction:
    if isinstance(node, ast.Constant):
        return _constant(node.value)
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand)
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise ExpressionError("不支持的一元运算符")
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            if right == 0:
                raise ExpressionError("除数为零")
            return left / right
        if isinstance(node.op, ast.Pow):
            if right.denominator != 1:
                raise ExpressionError("幂指数必须写成整数")
            exponent = int(right)
            if abs(exponent) > MAX_EXPONENT:
                raise ExpressionError(f"幂指数绝对值不能超过 {MAX_EXPONENT}")
            if left == 0 and exponent < 0:
                raise ExpressionError("零不能取负指数")
            return left**exponent
        raise ExpressionError("不支持的二元运算符")
    raise ExpressionError("只支持数字、四则运算、幂与括号")


def evaluate_expression(expression: str) -> Fraction:
    """Safely evaluate ``expression`` and return an exact rational value.

    Raises:
        ExpressionError: on any non-arithmetic syntax, name, call or malformed
            input.  No ``eval``/``exec`` is used.
    """

    text = _clean_expression(expression)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"表达式语法错误：{exc.msg}") from exc
    return _eval_node(tree.body)


def format_value(value: Fraction | float) -> str:
    """Render a result: ``"1"`` / ``"1/2"`` for exact values, trimmed float."""

    if isinstance(value, Fraction):
        return str(value.numerator) if value.denominator == 1 else f"{value}"
    return f"{value:.12g}"


def simplify_expression(expression: str) -> str:
    """Evaluate and render the reduced value (e.g. ``"2*(1/4)"`` → ``"1/2"``)."""

    return format_value(evaluate_expression(expression))


def close_values(
    first: Fraction,
    second: Fraction,
    *,
    tolerance: float = REL_TOLERANCE,
) -> bool:
    """Numeric equivalence with a float fallback (guards absurd magnitudes)."""

    if first == second:
        return True
    try:
        return math.isclose(
            float(first),
            float(second),
            rel_tol=tolerance,
            abs_tol=tolerance,
        )
    except (OverflowError, ValueError):  # pragma: no cover - extreme exponents
        return False


def equivalent_expressions(
    left: str,
    right: str,
    *,
    tolerance: float = REL_TOLERANCE,
) -> bool:
    """Return whether two expressions have the same numeric value."""

    return close_values(
        evaluate_expression(left),
        evaluate_expression(right),
        tolerance=tolerance,
    )


def _numeric_equivalent_text(left: str, right: str) -> bool:
    """Best-effort numeric equivalence used to flag ambiguous options."""

    try:
        return equivalent_expressions(left, right)
    except ExpressionError:
        return False


# --------------------------------------------------------------- text utils
def _canonical_text(value: Any) -> str:
    """NFKC + casefold + whitespace folding; used by normalized comparisons."""

    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    if not isinstance(value, str):
        return ""
    folded = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(folded.split())


def _plain_text(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    if not isinstance(value, str):
        return ""
    return value.strip()


# ------------------------------------------------------------ answer access
_CANDIDATE_KEYS = ("value", "expression", "expr", "answer", "text", "result")
_REFERENCE_KEYS = ("expected", "reference", "target", "solution", "correct")
_STEP_RESULT_KEYS = ("result", "value", "expression", "answer", "text")


def _answer_mapping(question: Mapping[str, Any]) -> Mapping[str, Any]:
    answer = question.get("answer")
    return answer if isinstance(answer, Mapping) else {}


def _candidate_expression(question: Mapping[str, Any]) -> tuple[str, str] | None:
    answer = _answer_mapping(question)
    for key in _CANDIDATE_KEYS:
        raw = answer.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip(), f"answer.{key}"
    return None


def _reference_expression(question: Mapping[str, Any]) -> tuple[str, str] | None:
    answer = _answer_mapping(question)
    for key in _REFERENCE_KEYS:
        raw = answer.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip(), f"answer.{key}"
    steps = question.get("solution_steps")
    if isinstance(steps, (list, tuple)):
        for index in range(len(steps) - 1, -1, -1):
            step = steps[index]
            if not isinstance(step, Mapping):
                continue
            for key in _STEP_RESULT_KEYS:
                raw = step.get(key)
                if isinstance(raw, str) and raw.strip():
                    return raw.strip(), f"solution_steps[{index}].{key}"
    return None


def _candidate_text(question: Mapping[str, Any]) -> tuple[str, str] | None:
    answer = _answer_mapping(question)
    for key in ("value", "text", "answer"):
        raw = answer.get(key)
        if isinstance(raw, (str, int, float)) and not isinstance(raw, bool):
            text = _plain_text(raw)
            if text:
                return text, f"answer.{key}"
    return None


def _reference_text(question: Mapping[str, Any]) -> tuple[str, str] | None:
    answer = _answer_mapping(question)
    for key in _REFERENCE_KEYS:
        raw = answer.get(key)
        if isinstance(raw, (str, int, float)) and not isinstance(raw, bool):
            text = _plain_text(raw)
            if text:
                return text, f"answer.{key}"
    return None


# --------------------------------------------------------------- math logic
class MathExpressionValidator:
    """Expression equivalence for calculation questions."""

    name = MATH_EXPRESSION
    question_types: tuple[str, ...] = ("simple_calc", "complex_calc", "fill")

    def validate(self, question: Mapping[str, Any]) -> ValidationResult:
        candidate = _candidate_expression(question)
        reference = _reference_expression(question)
        if candidate is None:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "missing_candidate",
                    "expected_keys": list(_CANDIDATE_KEYS),
                    "requires_human": True,
                },
            )
        if reference is None:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "missing_reference",
                    "expected_keys": list(_REFERENCE_KEYS),
                    "requires_human": True,
                },
            )
        candidate_text, candidate_source = candidate
        reference_text, reference_source = reference
        try:
            candidate_value = evaluate_expression(candidate_text)
            reference_value = evaluate_expression(reference_text)
        except ExpressionError as exc:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "invalid_expression",
                    "error": str(exc),
                    "candidate": candidate_text,
                    "reference": reference_text,
                },
            )
        equivalent = close_values(candidate_value, reference_value)
        details = {
            "candidate": candidate_text,
            "candidate_source": candidate_source,
            "candidate_value": format_value(candidate_value),
            "reference": reference_text,
            "reference_source": reference_source,
            "reference_value": format_value(reference_value),
            "equivalent": equivalent,
            "tolerance": REL_TOLERANCE,
        }
        return (
            ValidationResult.success(self.name, details)
            if equivalent
            else ValidationResult.failure(self.name, details)
        )


# ------------------------------------------------------------- choice logic
def _option_text(raw: Any) -> str:
    if isinstance(raw, Mapping):
        for key in ("text", "content", "value", "label", "name", "title"):
            value = raw.get(key)
            if value is not None and not isinstance(value, (Mapping, list, tuple)):
                return str(value).strip()
        return ""
    if isinstance(raw, (str, int, float)) and not isinstance(raw, bool):
        return str(raw).strip()
    return ""


def _option_entries(options: Any) -> list[tuple[str, str]]:
    """Return ``[(label, text), ...]`` for list / mapping option shapes."""

    entries: list[tuple[str, str]] = []
    if isinstance(options, Mapping):
        for key, raw in options.items():
            entries.append((str(key).strip(), _option_text(raw)))
        return entries
    if isinstance(options, (list, tuple)):
        for index, raw in enumerate(options):
            default_label = chr(ord("A") + index) if index < 26 else str(index + 1)
            if isinstance(raw, Mapping):
                label = ""
                for key in ("label", "key", "id", "code", "option"):
                    value = raw.get(key)
                    if value is not None and not isinstance(value, (Mapping, list)):
                        label = str(value).strip()
                        break
                entries.append((label or default_label, _option_text(raw)))
            else:
                entries.append((default_label, _option_text(raw)))
        return entries
    return entries


def _answer_values(answer: Mapping[str, Any]) -> list[str]:
    values: list[str] = []

    def add(raw: Any) -> None:
        if isinstance(raw, (list, tuple)):
            for item in raw:
                add(item)
        elif isinstance(raw, (str, int, float)) and not isinstance(raw, bool):
            text = str(raw).strip()
            if text:
                values.append(text)

    for key in ("values", "answers", "selected", "selections", "choices", "keys"):
        add(answer.get(key))
    for key in ("value", "answer", "choice", "selected", "key", "label", "text"):
        add(answer.get(key))
    # Preserve order, drop exact duplicates (the same answer stated twice).
    return list(dict.fromkeys(values))


def _looks_multiple_choice(question: Mapping[str, Any]) -> bool:
    answer = _answer_mapping(question)
    if answer.get("multiple") is True:
        return True
    for key in ("values", "answers", "selected", "selections", "choices"):
        raw = answer.get(key)
        if isinstance(raw, (list, tuple)) and len(raw) > 1:
            return True
    options = question.get("options")
    flagged = 0
    if isinstance(options, (list, tuple)):
        for raw in options:
            if not isinstance(raw, Mapping):
                continue
            marker = raw.get("correct", raw.get("is_correct"))
            if marker is True or str(marker).strip().lower() in {"true", "1", "yes"}:
                flagged += 1
    return flagged > 1


class ChoiceValidator:
    """Option consistency + answer membership for single/multiple choice."""

    def __init__(self, name: str, *, multiple: bool) -> None:
        self.name = name
        self.multiple = multiple
        self.question_types: tuple[str, ...] = ("choice",)

    def validate(self, question: Mapping[str, Any]) -> ValidationResult:
        entries = _option_entries(question.get("options"))
        if not entries:
            return ValidationResult.failure(
                self.name, {"reason": "options_missing"}
            )
        if len(entries) > MAX_OPTIONS:
            return ValidationResult.failure(
                self.name,
                {"reason": "too_many_options", "option_count": len(entries)},
            )
        labels = [label for label, _text in entries]
        normalized_labels = [_canonical_text(label) for label in labels]
        if "" in normalized_labels:
            return ValidationResult.failure(
                self.name, {"reason": "option_label_missing"}
            )
        duplicate_labels = sorted(
            {
                labels[index]
                for index in range(len(labels))
                if normalized_labels.count(normalized_labels[index]) > 1
            }
        )
        if duplicate_labels:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "duplicate_option_label",
                    "duplicate_labels": duplicate_labels,
                },
            )
        filled_texts = [
            (label, _canonical_text(text))
            for label, text in entries
            if _canonical_text(text)
        ]
        duplicate_texts = sorted(
            {
                filled_texts[index][0]
                for index in range(len(filled_texts))
                if [item[1] for item in filled_texts].count(filled_texts[index][1])
                > 1
            }
        )
        if duplicate_texts:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "ambiguous_options",
                    "detail": "two_options_share_the_same_text",
                    "duplicate_text_labels": duplicate_texts,
                },
            )
        numeric_pairs = self._numeric_equivalent_pairs(entries)
        if numeric_pairs:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "ambiguous_options",
                    "detail": "two_options_are_numerically_equivalent",
                    "pairs": numeric_pairs,
                },
            )

        answer = _answer_mapping(question)
        values = _answer_values(answer)
        if not values:
            return ValidationResult.failure(
                self.name, {"reason": "answer_missing", "option_labels": labels}
            )
        if not self.multiple and len(values) > 1:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "multiple_answers",
                    "detail": "single_choice_expects_exactly_one_answer",
                    "answers": values,
                },
            )
        resolved: list[str] = []
        unknown: list[str] = []
        for value in values:
            label = _resolve_option(value, entries)
            if label is None:
                unknown.append(value)
            else:
                resolved.append(label)
        if unknown:
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "answer_not_in_options",
                    "unknown_answers": unknown,
                    "option_labels": labels,
                },
            )
        if len(set(resolved)) != len(resolved):
            return ValidationResult.failure(
                self.name,
                {
                    "reason": "duplicate_answers",
                    "detail": "the_same_option_is_answered_twice",
                    "answers": values,
                },
            )
        details = {
            "option_count": len(entries),
            "option_labels": labels,
            "answers": values,
            "resolved_labels": resolved,
            "multiple": self.multiple,
        }
        return ValidationResult.success(self.name, details)

    @staticmethod
    def _numeric_equivalent_pairs(
        entries: Iterable[tuple[str, str]],
    ) -> list[list[str]]:
        pairs: list[list[str]] = []
        items = [(label, text) for label, text in entries if text]
        for first in range(len(items)):
            for second in range(first + 1, len(items)):
                left_label, left_text = items[first]
                right_label, right_text = items[second]
                if _numeric_equivalent_text(left_text, right_text):
                    pairs.append([left_label, right_label])
        return pairs


def _resolve_option(
    value: str,
    entries: Iterable[tuple[str, str]],
) -> str | None:
    """Map an answer token to an option label (by label, then by text)."""

    normalized = _canonical_text(value)
    entries = list(entries)
    for label, _text in entries:
        if _canonical_text(label) == normalized:
            return label
    for label, text in entries:
        if text and _canonical_text(text) == normalized:
            return label
    return None


# --------------------------------------------------------------- text logic
class _TextValidatorBase:
    """Shared candidate/reference comparison; subclasses pick normalization."""

    name = TEXT_EXACT

    def normalise(self, value: str) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def validate(self, question: Mapping[str, Any]) -> ValidationResult:
        candidate = _candidate_text(question)
        reference = _reference_text(question)
        if candidate is None:
            return ValidationResult.failure(
                self.name,
                {"reason": "missing_candidate", "requires_human": True},
            )
        if reference is None:
            return ValidationResult.failure(
                self.name,
                {"reason": "missing_reference", "requires_human": True},
            )
        candidate_text, candidate_source = candidate
        reference_text, reference_source = reference
        left = self.normalise(candidate_text)
        right = self.normalise(reference_text)
        details = {
            "candidate": candidate_text,
            "candidate_source": candidate_source,
            "candidate_normalized": left,
            "reference": reference_text,
            "reference_source": reference_source,
            "reference_normalized": right,
            "matched": left == right,
        }
        return (
            ValidationResult.success(self.name, details)
            if left == right
            else ValidationResult.failure(self.name, details)
        )


class TextExactValidator(_TextValidatorBase):
    """Exact text comparison after trimming leading/trailing whitespace."""

    name = TEXT_EXACT
    question_types: tuple[str, ...] = ("fill", "short_answer")

    def normalise(self, value: str) -> str:
        return value.strip()


class TextNormalizedValidator(_TextValidatorBase):
    """Case / whitespace / full-width insensitive comparison (NFKC)."""

    name = TEXT_NORMALIZED
    question_types: tuple[str, ...] = ("fill", "short_answer")

    def normalise(self, value: str) -> str:
        return _canonical_text(value)


# ------------------------------------------------------------- rubric logic
class RubricManualValidator:
    """Subjective questions always require a human reviewer (rubric based)."""

    name = RUBRIC_MANUAL
    question_types: tuple[str, ...] = ("essay", "proof", "open")

    def validate(self, question: Mapping[str, Any]) -> ValidationResult:
        answer = _answer_mapping(question)
        rubric = answer.get("rubric") or question.get("rubric")
        details: dict[str, Any] = {
            "reason": "subjective_requires_manual_review",
            "requires_human": True,
            "rubric_present": bool(rubric),
        }
        if isinstance(rubric, (str, list, dict)) and rubric:
            details["rubric"] = rubric
        return ValidationResult.failure(self.name, details)


# ---------------------------------------------------------------- registry
_REGISTRY: dict[str, Validator] = {}


def register_validator(validator: Validator) -> Validator:
    """Register one validator instance under ``validator.name``."""

    name = getattr(validator, "name", None)
    if not isinstance(name, str) or not name:
        raise ValueError("validator.name 必须是非空字符串")
    if not callable(getattr(validator, "validate", None)):
        raise ValueError(f"验证器 {name!r} 缺少 validate() 方法")
    _REGISTRY[name] = validator
    return validator


def registered_validators() -> tuple[str, ...]:
    """Names of every registered validator (stable order)."""

    return tuple(sorted(_REGISTRY))


def get_validator(name: str) -> Validator:
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        raise ValidationFailed(
            code="unknown_validator",
            message=f"未注册的题目验证器：{name}",
            details={"validator": name, "available": list(registered_validators())},
        ) from exc


register_validator(MathExpressionValidator())
register_validator(ChoiceValidator(CHOICE_SINGLE, multiple=False))
register_validator(ChoiceValidator(CHOICE_MULTIPLE, multiple=True))
register_validator(TextExactValidator())
register_validator(TextNormalizedValidator())
register_validator(RubricManualValidator())


# --------------------------------------------------------------- selection
def _looks_numeric_answer(question: Mapping[str, Any]) -> bool:
    candidate = _candidate_expression(question)
    if candidate is None:
        return False
    text = candidate[0]
    allowed = set("0123456789.+-*/^()= ")
    return any(char.isdigit() for char in text) and set(text) <= allowed


def resolve_validator(
    question: Mapping[str, Any],
    *,
    validator: str | None = None,
) -> Validator:
    """Pick the validator for one question payload.

    An explicit ``validator`` name always wins (API / tests can force one),
    otherwise selection is driven by ``question_type`` and the answer shape.
    """

    if validator:
        return get_validator(validator)
    question_type = str(question.get("question_type") or "").strip().lower()
    if question_type == "choice":
        return get_validator(
            CHOICE_MULTIPLE if _looks_multiple_choice(question) else CHOICE_SINGLE
        )
    if question_type in {"simple_calc", "complex_calc"}:
        return get_validator(MATH_EXPRESSION)
    if question_type in {"essay", "proof", "open"}:
        return get_validator(RUBRIC_MANUAL)
    if question_type in {"fill", "short_answer"}:
        return get_validator(
            MATH_EXPRESSION if _looks_numeric_answer(question) else TEXT_NORMALIZED
        )
    return get_validator(TEXT_NORMALIZED)


def validate_question(
    question: Mapping[str, Any],
    *,
    validator: str | None = None,
) -> ValidationResult:
    """Run the selected validator over ``question`` (never raises on bad input)."""

    if not isinstance(question, Mapping):
        raise ValidationFailed(
            code="invalid_question_payload", message="待验证题目必须是 JSON object"
        )
    implementation = resolve_validator(question, validator=validator)
    return implementation.validate(question)


# --------------------------------------------------------------- evidence
def quality_evidence_for(result: ValidationResult) -> dict[str, Any]:
    """Convert one verdict into the ``quality_evidence`` keys of ``quality.py``."""

    evidence: dict[str, Any] = {
        "validator": result.validator,
        "rule_validated": result.passed,
        "validation": result.to_dict(),
    }
    if not result.passed:
        # A failed deterministic check must never be lifted by a self-reported
        # authority reference; ``grade_cap`` is applied last by derive_quality_grade.
        evidence["grade_cap"] = GRADE_C
    return evidence


def merge_quality_evidence(
    existing: Mapping[str, Any] | None,
    result: ValidationResult,
) -> dict[str, Any]:
    """Overlay validator evidence on caller evidence (validator wins on conflicts)."""

    merged = dict(existing or {})
    merged.update(quality_evidence_for(result))
    return merged


__all__ = [
    "CHOICE_MULTIPLE",
    "CHOICE_SINGLE",
    "GRADE_B",
    "GRADE_C",
    "MATH_EXPRESSION",
    "MAX_EXPONENT",
    "MAX_OPTIONS",
    "REL_TOLERANCE",
    "RUBRIC_MANUAL",
    "TEXT_EXACT",
    "TEXT_NORMALIZED",
    "ChoiceValidator",
    "ExpressionError",
    "MathExpressionValidator",
    "RubricManualValidator",
    "TextExactValidator",
    "TextNormalizedValidator",
    "ValidationResult",
    "Validator",
    "close_values",
    "equivalent_expressions",
    "evaluate_expression",
    "format_value",
    "get_validator",
    "merge_quality_evidence",
    "quality_evidence_for",
    "register_validator",
    "registered_validators",
    "resolve_validator",
    "simplify_expression",
    "validate_question",
]