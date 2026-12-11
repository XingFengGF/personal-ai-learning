"""LLM rubric for the "clear understanding" double condition (2.1-B / 265–276).

Scope is deliberately narrow: the rubric only decides **whether the tutor gives a
full explanation right away after L3, or keeps asking** — it is *not* a lock on
the learner's right to open the question bank's solution.

When the LLM is unavailable or returns junk the verdict is conservative
(``satisfied=False``): the tutor keeps asking instead of assuming mastery.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.kernel.contracts.context import RequestContext
from app.kernel.contracts.llm import CachePolicy, LLMClient, Message, TaskType
from app.modules.tutor.contracts import RubricVerdict
from app.modules.tutor.prompts import (
    RUBRIC_JSON_SCHEMA,
    RUBRIC_PROMPT_VERSION,
    build_rubric_messages,
)

logger = logging.getLogger(__name__)

DEFAULT_CONFIDENCE_THRESHOLD = 0.6


def parse_rubric_payload(content: str) -> dict[str, Any] | None:
    """Extract the rubric JSON from a (possibly fenced) model answer."""

    text = (content or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        text = "\n".join(lines).strip()
    candidate = _first_json_object(text)
    if candidate is None:
        return None
    try:
        payload = json.loads(candidate)
    except (TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _first_json_object(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


_TRUE_TOKENS: frozenset[str] = frozenset({"true", "1", "yes", "y"})
_FALSE_TOKENS: frozenset[str] = frozenset({"false", "0", "no", "n"})


def _as_bool(value: Any) -> bool | None:
    """Strict boolean coercion for one rubric flag (N2).

    ``bool("false")`` is ``True`` in Python, so a model that answered with string
    booleans used to turn "did not understand" into "understood" and drop the
    learner to L0. Only explicit spellings are accepted; anything else is
    *unknown* (``None``) and makes the whole payload unusable — the verdict then
    degrades conservatively (keep asking) instead of guessing "yes".
    """

    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    if isinstance(value, str):
        token = value.strip().lower()
        if token in _TRUE_TOKENS:
            return True
        if token in _FALSE_TOKENS:
            return False
    return None


def verdict_from_payload(
    payload: dict[str, Any] | None,
    *,
    threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> RubricVerdict:
    if not isinstance(payload, dict):
        return RubricVerdict(
            root_cause_match=False,
            path_coherent=False,
            confidence=0.0,
            satisfied=False,
            degraded=True,
        )
    root_cause = _as_bool(payload.get("root_cause_match", False))
    path = _as_bool(payload.get("path_coherent", False))
    if root_cause is None or path is None:
        # A flag arrived in a shape we cannot trust: the rubric as a whole is
        # unusable. Do not read it as "yes" (the pre-N2 behaviour).
        logger.warning("rubric 返回的布尔字段无法解析，按未满足处理：%r", dict(payload))
        return RubricVerdict(
            root_cause_match=False,
            path_coherent=False,
            confidence=0.0,
            satisfied=False,
            degraded=True,
            raw=dict(payload),
        )
    try:
        confidence = float(payload.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = min(1.0, max(0.0, confidence))
    satisfied = root_cause and path and confidence >= float(threshold)
    return RubricVerdict(
        root_cause_match=root_cause,
        path_coherent=path,
        confidence=confidence,
        satisfied=satisfied,
        degraded=False,
        raw=dict(payload),
    )


@dataclass(frozen=True, slots=True)
class RubricEvaluator:
    """One structured-output call; total failure degrades conservatively."""

    threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    prompt_version: str = RUBRIC_PROMPT_VERSION
    temperature: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    async def evaluate(
        self,
        ctx: RequestContext,
        llm: LLMClient | None,
        *,
        self_explanation: str,
        question_stem: str | None = None,
        error_taxonomy: Sequence[str] | None = None,
        solution_steps: Sequence[str] | None = None,
    ) -> RubricVerdict:
        explanation = (self_explanation or "").strip()
        if not explanation:
            return verdict_from_payload(None, threshold=self.threshold)
        if llm is None:
            return verdict_from_payload(None, threshold=self.threshold)

        messages: list[Message] = build_rubric_messages(
            self_explanation=explanation,
            question_stem=question_stem,
            error_taxonomy=error_taxonomy,
            solution_steps=solution_steps,
        )
        try:
            response = await llm.chat(
                ctx,
                messages,
                task_type=TaskType.TUTOR_QUALITY,
                temperature=self.temperature,
                max_tokens=400,
                json_schema=RUBRIC_JSON_SCHEMA,
                cache_policy=CachePolicy.NONE,
            )
        except Exception:  # noqa: BLE001 - conservative on every failure mode
            logger.warning("rubric LLM 调用失败，按未满足处理", exc_info=True)
            return verdict_from_payload(None, threshold=self.threshold)

        payload = parse_rubric_payload(response.content)
        return verdict_from_payload(payload, threshold=self.threshold)


__all__ = [
    "DEFAULT_CONFIDENCE_THRESHOLD",
    "RubricEvaluator",
    "parse_rubric_payload",
    "verdict_from_payload",
]