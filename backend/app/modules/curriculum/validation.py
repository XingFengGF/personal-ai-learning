"""Outline validation, kept pure so it is easy to test in isolation."""

from __future__ import annotations

from app.modules.curriculum.schemas import Outline
from app.modules.knowledge.contracts import CycleDetected, detect_cycles


class OutlineInvalid(Exception):
    """Raised when a model answer is structurally unusable.

    Attributes:
        reasons: Human-readable problems, joined into the stored error text.
    """

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


def validate_outline(outline: Outline) -> None:
    """Reject outlines that cannot become a learnable graph.

    Checks, in order:

    1. duplicate ``code`` values;
    2. dangling ``prereqs`` (a reference to a code that is not in the list);
    3. self-references;
    4. cycles in the prerequisite graph.

    ``difficulty`` bounds are already enforced by the Pydantic model.
    """

    reasons: list[str] = []
    seen: set[str] = set()
    duplicates: list[str] = []
    for node in outline.nodes:
        if node.code in seen:
            duplicates.append(node.code)
        seen.add(node.code)
    if duplicates:
        reasons.append(f"code 重复：{', '.join(sorted(set(duplicates))[:5])}")

    known = seen
    dangling: list[str] = []
    self_refs: list[str] = []
    for node in outline.nodes:
        for prereq in node.prereqs:
            if prereq == node.code:
                self_refs.append(node.code)
            elif prereq not in known:
                dangling.append(f"{node.code}->{prereq}")
    if self_refs:
        reasons.append(f"自依赖：{', '.join(sorted(set(self_refs))[:5])}")
    if dangling:
        reasons.append(f"悬空前置：{', '.join(sorted(set(dangling))[:5])}")

    if not reasons:
        edges = [
            (prereq, node.code) for node in outline.nodes for prereq in node.prereqs
        ]
        try:
            cycles = detect_cycles([node.code for node in outline.nodes], edges)
        except CycleDetected:  # pragma: no cover - detect_cycles returns a list
            cycles = []
        if cycles:
            rendered = "; ".join(" -> ".join(cycle) for cycle in cycles[:3])
            reasons.append(f"前置关系有环：{rendered}")

    if reasons:
        raise OutlineInvalid(reasons)
