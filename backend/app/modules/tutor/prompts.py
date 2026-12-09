"""Versioned prompt library for the tutor.

``PROMPT_VERSION`` is stamped on every LLM call (cache key + ``llm_call_logs``),
so changing a prompt cannot silently reuse a stale cache entry
(CONTRACTS §1.4).

Hard rule (anti-leak): **the reference answer / solution text is never inserted
into a prompt.** :func:`build_tutor_messages` only accepts the question *stem*
(题干) and the learner's own words; the signature makes it impossible to pass a
solution by accident. At L4 the learner gets the question bank's own solution
through ``TutorService.view_solution`` — no model call at all.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from app.kernel.contracts.llm import Message

logger = logging.getLogger(__name__)

PROMPT_VERSION = "tutor.prompts.v1"

RUBRIC_PROMPT_VERSION = f"{PROMPT_VERSION}.rubric"

#: Hard cap on the question stem inserted into a prompt (#19). The question bank
#: stores stems as free text with no length limit, so a runaway paste would
#: otherwise become a prompt-size explosion (timeout / 4xx → degraded answer).
MAX_QUESTION_STEM_CHARS = 2000

#: Budget for the replayed conversation (#19 sibling). The service already keeps
#: only the last 12 turns, but each turn may be an 8000-character paste, so 12
#: turns can still reach ~96k characters. Keep the newest turns that fit.
MAX_HISTORY_CHARS = 12000

#: Deterministic fallback text when the gateway is unavailable (project book
#: 7.1 step 6 "友好失败"): never fabricate an answer, never pretend success.
DEGRADED_REPLY = "AI 服务暂时不可用，已记录本次调用。你可以先继续，我稍后再接着引导。"

LEVEL_GUIDANCE: dict[str, str] = {
    "L0": (
        "当前等级 L0：只观察，不打断，不给提示。用一句话确认你在看他的思路即可。"
    ),
    "L1": (
        "当前等级 L1：给一个轻提示，只给切入点或一个关键问题，"
        "不得泄露核心解题步骤，不得给出最终答案。"
    ),
    "L2": (
        "当前等级 L2：分步骤引导。把问题拆成子步骤，每次只推进一个子步骤，"
        "并让学习者自己确认这一步的结果，不得一次性给出完整解答。"
    ),
    "L3": (
        "当前等级 L3：针对性教学。给出完整讲解与同类例题，"
        "讲清错因与正确思路的差别，并提醒学习者随后做一次无提示独立作答。"
    ),
    "L4": "当前等级 L4：完整答案视图由题库解析提供，不由模型生成。",
}

SYSTEM_TUTOR = (
    "你是「个人 AI 学习与成长系统」的 AI 学习导师，用苏格拉底式提问引导学习者，"
    "不代替学习者思考。\n"
    "必须遵守：\n"
    "1. 只围绕当前题目与学习者的思路作答，不扩展到无关话题。\n"
    "2. 严格按给定教学等级行事，不得越级给出更高等级的帮助。\n"
    "3. 不得编造题目条件；不确定时明确说明不确定，并请学习者核对题面。\n"
    "4. 不得声称学习者已经掌握——掌握只能由无提示独立作答 / 变式 / 延迟复测认定。\n"
    "5. 输出使用简体中文，数学表达可用行内 LaTeX。\n"
)

RUBRIC_SYSTEM = (
    "你是学习诊断评估器。根据题目信息与学习者自述，判断学习者是否达到"
    "「清晰理解」的两个条件：\n"
    "A. 准确识别问题根源（能区分语法错/逻辑错、概念错/计算错等）；\n"
    "B. 能连贯说明解决路径（步骤之间有因果关系，而不是罗列结论）。\n"
    "只输出 JSON，不要输出解释文字。confidence 是 0 到 1 的小数，"
    "表示你对自己判断的置信度；信息不足时给低 confidence。\n"
    "不要因为学习者写了答案就判定理解，也不要把「结论正确」等同于「路径连贯」。"
)

RUBRIC_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "root_cause_match": {"type": "boolean"},
        "path_coherent": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence": {"type": "string"},
    },
    "required": ["root_cause_match", "path_coherent", "confidence"],
    "additionalProperties": False,
}


def system_prompt(level: str) -> str:
    """System prompt for one hint level (versioned by ``PROMPT_VERSION``)."""

    guidance = LEVEL_GUIDANCE.get(level, LEVEL_GUIDANCE["L0"])
    return f"{SYSTEM_TUTOR}\n{guidance}"


def clip_question_stem(text: str, *, limit: int = MAX_QUESTION_STEM_CHARS) -> str:
    """Bound the question text that goes into a prompt (#19).

    The question bank stores the stem as free ``Text`` and nothing upstream caps
    it. A pasted 50k-character stem used to be shipped verbatim, burning the
    whole context window and ending as a timeout/4xx that the caller then saw as
    a degraded answer.

    Truncation is silent *in the prompt* on purpose: any marker such as
    "题干过长" would sit in a system message and could be echoed back to the
    learner. The operator-facing signal is the warning log below instead.
    """

    stem = text.strip()
    if len(stem) <= limit:
        return stem
    logger.warning(
        "题干过长，已截断后才拼进提示词（原 %s 字，保留前 %s 字）", len(stem), limit
    )
    return stem[:limit].rstrip()


def trim_history(
    history: Sequence[Message], *, limit: int = MAX_HISTORY_CHARS
) -> list[Message]:
    """Keep the newest conversational turns that fit the character budget.

    Same class of defect as #19: individual inputs are bounded (a learner turn
    is capped at 8000 chars by the request schema) but their *sum* is not, so a
    long session or a series of pastes can still build an oversized prompt.
    Oldest turns are dropped first; their absence is logged, not silent.
    """

    usable = [item for item in history if item.role in ("user", "assistant")]
    kept: list[Message] = []
    total = 0
    for item in reversed(usable):
        size = len(item.content)
        if kept and total + size > limit:
            break
        total += size
        kept.append(item)
    kept.reverse()
    if len(kept) < len(usable):
        logger.warning(
            "历史消息超出预算，已丢弃较早的 %s 条（保留 %s 字）",
            len(usable) - len(kept),
            limit,
        )
    return kept


def build_tutor_messages(
    *,
    level: str,
    learner_message: str,
    question_stem: str | None = None,
    history: Sequence[Message] = (),
    error_type: str | None = None,
) -> list[Message]:
    """Compose the chat payload.

    ``question_stem`` must be the question text only. A reference answer must
    never reach this function (see module docstring).
    """

    messages: list[Message] = [Message(role="system", content=system_prompt(level))]
    if question_stem:
        messages.append(
            Message(role="system", content=f"【题目】\n{clip_question_stem(question_stem)}")
        )
    if error_type:
        # Provenance matters: this value arrives straight from the learner's own
        # request (``TurnRequest.error_type``) — no taxonomy check, no diagnosis.
        # Labelling it "已落库" read as an authoritative verdict and invited the
        # model to trust a self-report (#13a).
        messages.append(
            Message(
                role="system",
                content=(
                    f"【学习者自报的错误类型（未经诊断验证）】{error_type}"
                    "（只作参考，不要直接告诉学习者标签）"
                ),
            )
        )
    for item in trim_history(history):
        messages.append(Message(role=item.role, content=item.content))
    messages.append(Message(role="user", content=learner_message))
    return messages


def build_rubric_messages(
    *,
    self_explanation: str,
    question_stem: str | None = None,
    error_taxonomy: Sequence[str] | None = None,
    solution_steps: Sequence[str] | None = None,
) -> list[Message]:
    """Rubric call payload.

    ``solution_steps`` are *step descriptions* supplied by the question bank for
    comparison only; they are never echoed back to the learner and never include
    the final answer text.
    """

    parts: list[str] = [RUBRIC_SYSTEM]
    if question_stem:
        parts.append(f"【题目】\n{clip_question_stem(question_stem)}")
    if error_taxonomy:
        parts.append("【允许的错误类型枚举】" + "、".join(str(item) for item in error_taxonomy))
    if solution_steps:
        parts.append(
            "【参考解题步骤（仅用于比对路径是否连贯）】\n"
            + "\n".join(f"{index + 1}. {step}" for index, step in enumerate(solution_steps))
        )
    parts.append(f"【学习者自述】\n{self_explanation.strip()}")
    parts.append(
        "请输出 JSON：{\"root_cause_match\": bool, \"path_coherent\": bool, "
        "\"confidence\": number, \"evidence\": string}"
    )
    return [
        Message(role="system", content=RUBRIC_SYSTEM),
        Message(role="user", content="\n\n".join(parts[1:])),
    ]


__all__ = [
    "DEGRADED_REPLY",
    "LEVEL_GUIDANCE",
    "MAX_QUESTION_STEM_CHARS",
    "PROMPT_VERSION",
    "RUBRIC_JSON_SCHEMA",
    "RUBRIC_PROMPT_VERSION",
    "SYSTEM_TUTOR",
    "build_rubric_messages",
    "build_tutor_messages",
    "clip_question_stem",
    "trim_history",
    "system_prompt",
]
