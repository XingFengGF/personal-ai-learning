"""Deterministic quality-grade derivation (project book 3.2 / DOMAIN_MAP §2.4).

The rule is intentionally a **pure function** of an evidence dictionary so it can
be unit-tested and re-used by the contribution review flow. No LLM is involved.

Evidence keys (all optional, unknown keys ignored):

``user_confirmed`` / ``contributor_self_report``
    The contributor (or the end user) confirms the answer. 只作补充证据，
    **永远不能单独把题目升到 B**——否则用户可以先自己确认答案、再用这道题测
    自己。
``rule_validated``
    A deterministic checker passed (e.g. expression equivalence, answer schema,
    option-consistency rules). 独立证据之一。
``solver_verified``
    Independent re-solution by a verifier (offline tool / second solver).
``authority_ref``
    Non-empty reference to an authoritative source (textbook edition, exam
    paper id, rubric). 独立证据之一。
``independent_evidence``
    Admin explicitly confirms that an independent verification happened. Only
    this flag (or ``admin_verified``) can unlock grade **A**.
``admin_verified``
    Alias of ``independent_evidence`` used when the admin re-checked by hand.
``unreviewed_ai`` / ``ai_draft``
    Unreviewed AI-generated content (project book 14.2: V1 不设命题 Agent，AI
    生成题默认 C 级草稿).
``low_confidence_ocr``
    Low-confidence OCR parse; caps at C.
``disputed``
    Known ambiguity/controversy; caps at C.
``grade_cap``
    Upper bound from the data source (e.g. imported taxonomy batches are capped
    at ``"B"``, project book 8.4 rule 1).

Rules, in order:

1. Unreviewed AI / low-confidence OCR / disputed → **C**（不可被任何标记覆盖）。
2. 独立证据 = ``rule_validated`` 或 ``solver_verified`` 或非空 ``authority_ref``。
3. 无独立证据 → **C**（用户确认、admin 的口头印象都不够）。
4. 有独立证据 + 管理员显式 ``independent_evidence``/``admin_verified`` → **A**。
5. 有独立证据 → **B**。
6. 最后按 ``grade_cap`` 封顶。
"""

from __future__ import annotations

from typing import Any

GRADE_ORDER: dict[str, int] = {"C": 1, "B": 2, "A": 3}


def _truthy(evidence: dict[str, Any], *keys: str) -> bool:
    return any(bool(evidence.get(key)) for key in keys)


def _non_empty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) > 0
    return True


def has_independent_evidence(evidence: dict[str, Any]) -> bool:
    """Return whether at least one *independent* evidence marker is present."""

    return (
        _truthy(evidence, "rule_validated", "solver_verified")
        or _non_empty(evidence.get("authority_ref"))
    )


def derive_quality_grade(evidence: dict[str, Any]) -> str:
    """Derive ``A`` / ``B`` / ``C`` from an evidence dictionary (pure).

    >>> derive_quality_grade({"user_confirmed": True})
    'C'
    >>> derive_quality_grade({"rule_validated": True})
    'B'
    >>> derive_quality_grade({"rule_validated": True, "independent_evidence": True})
    'A'
    """

    payload = dict(evidence or {})

    if _truthy(payload, "unreviewed_ai", "ai_draft", "low_confidence_ocr", "disputed"):
        return "C"

    independent_proof = has_independent_evidence(payload)
    if not independent_proof:
        # 只有用户/贡献者确认，或干脆没有任何验证：最高 C。
        return "C"

    admin_independent = _truthy(payload, "independent_evidence", "admin_verified")
    grade = "A" if admin_independent else "B"

    cap = payload.get("grade_cap")
    if isinstance(cap, str) and cap in GRADE_ORDER:
        if GRADE_ORDER[grade] > GRADE_ORDER[cap]:
            grade = cap
    return grade


def lower_grade(left: str, right: str) -> str:
    """Return the stricter (lower) of two grades; unknown values are ignored."""

    ranked = [g for g in (left, right) if g in GRADE_ORDER]
    if not ranked:
        return "C"
    return min(ranked, key=lambda grade: GRADE_ORDER[grade])


__all__ = [
    "GRADE_ORDER",
    "derive_quality_grade",
    "has_independent_evidence",
    "lower_grade",
]