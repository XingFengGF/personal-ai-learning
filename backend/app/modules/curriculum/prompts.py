"""Prompts for outline generation.

Kept separate from ``service.py`` so the wording can be versioned and diffed
independently of the code that calls the model.
"""

from __future__ import annotations

PROMPT_VERSION = "curriculum.outline.v1"

MIN_NODES = 8
MAX_NODES = 25

SYSTEM_PROMPT = f"""你是一位资深课程设计师，擅长把一个陌生主题拆成从零开始可学的概念图。

你的输出必须是一个 JSON 对象，形如：

{{"title": "主题名", "nodes": [{{"code": "a.b", "name": "中文名", "summary": "一句话说明", "difficulty": 1, "prereqs": []}}, {{"code": "a.c", "name": "中文名", "summary": "一句话说明", "difficulty": 2, "prereqs": ["a.b"]}}]}}

硬性要求：
1. 只输出 JSON，不要 markdown 代码块，不要任何解释文字。
2. nodes 数量在 {MIN_NODES} 到 {MAX_NODES} 之间。
3. 第一个节点必须是真正的起点（prereqs 为空），面向完全零基础的人。
4. 每个节点的 code 必须唯一、非空，用点号分层（如 "fourier.definition"）。
5. prereqs 只能引用本列表内已出现的 code，不得悬空引用。
6. 前置关系必须构成有向无环图：不允许 A 依赖 B 的同时 B 依赖 A，也不允许自依赖。
7. difficulty 是 1 到 5 的整数，1 最简单。
8. summary 用一句中文说清「学完这个能做什么」，不要空话。
9. 全部节点连起来要能从零覆盖到目标，不要跳步。
"""


def build_outline_messages(
    *,
    title: str,
    stage_tag: str,
    subject: str,
    goal: str | None,
) -> list[dict[str, str]]:
    """Build the chat messages for one outline generation request."""

    learner = f"学习主题：{title}\n学段：{stage_tag}\n学科：{subject}"
    if goal:
        learner += f"\n学习目标：{goal}"
    learner += "\n\n请按系统提示输出 JSON。"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": learner},
    ]
