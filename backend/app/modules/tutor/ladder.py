"""The deterministic L0–L4 hint ladder (project book 2.1-B, 233–282).

Everything here is a pure function of (current level, streak, space config,
learner consent). No LLM is involved, so the same inputs always produce the same
level — that is the whole point of the ladder being "确定性".

| level | behaviour                              | upgrade                                   | downgrade                          |
|-------|----------------------------------------|-------------------------------------------|------------------------------------|
| L0    | observe only, record                   | no progress → ask; consent/auto → L1       | —                                  |
| L1    | light hint (entry point, no core step) | no progress → L2 if adaptive & max ≥ 2     | restates cause + next step → L0    |
| L2    | step-by-step guidance                  | no progress & learner asks → L3            | self-directed progress → L1        |
| L3    | targeted teaching + worked example     | —                                          | afterwards E3 is forced            |
| L4    | full answer view (only max ≥ 4)        | learner request, one-shot                  | one-shot, forces E3 on that answer |
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.modules.tutor.contracts import (
    LadderAction,
    Policy,
    RubricVerdict,
    SolutionView,
)

LEVELS: tuple[str, ...] = ("L0", "L1", "L2", "L3", "L4")
_LEVEL_INDEX = {level: index for index, level in enumerate(LEVELS)}

# Levels that oblige the next answer to be E3 (kernel HINT_LEVELS_REQUIRING_E3).
LEVELS_REQUIRING_E3: frozenset[str] = frozenset({"L2", "L3", "L4"})


def level_index(level: str) -> int:
    """0 for L0 … 4 for L4; unknown levels degrade to L0 (fail closed)."""

    return _LEVEL_INDEX.get(str(level), 0)


def level_at(index: int) -> str:
    return LEVELS[max(0, min(len(LEVELS) - 1, index))]


def next_level(level: str) -> str:
    return level_at(level_index(level) + 1)


@dataclass(frozen=True, slots=True)
class LadderConfig:
    """Typed view over ``config.get(space_id, "tutor")``."""

    policy: str = Policy.ADAPTIVE_L0L3.value
    max_hint_level: int = 2
    solution_view: str = SolutionView.AFTER_ATTEMPT.value
    consecutive_triggers: int = 2
    auto_hint: bool = False

    @classmethod
    def from_section(
        cls,
        section: Mapping[str, Any] | None,
        *,
        auto_hint: bool = False,
    ) -> "LadderConfig":
        section = section if isinstance(section, Mapping) else {}
        try:
            max_level = int(section.get("max_hint_level", 2))
        except (TypeError, ValueError):
            max_level = 2
        try:
            triggers = int(section.get("consecutive_triggers", 2))
        except (TypeError, ValueError):
            triggers = 2
        policy = str(section.get("policy") or Policy.ADAPTIVE_L0L3.value)
        solution_view = str(
            section.get("solution_view") or SolutionView.AFTER_ATTEMPT.value
        )
        return cls(
            policy=policy,
            max_hint_level=max(0, min(4, max_level)),
            solution_view=solution_view,
            consecutive_triggers=max(1, triggers),
            auto_hint=auto_hint,
        )

    @property
    def adaptive(self) -> bool:
        return self.policy == Policy.ADAPTIVE_L0L3.value


@dataclass(frozen=True, slots=True)
class LadderDecision:
    action: LadderAction
    current_level: str
    next_level: str
    reason: str
    requires_consent: bool = False
    force_e3: bool = False
    notice: str | None = None

    @property
    def level_changed(self) -> bool:
        return self.next_level != self.current_level


class HintLadder:
    """Pure ladder transitions. The service persists the returned level."""

    # ------------------------------------------------------------- no progress
    def on_no_progress(
        self,
        current_level: str,
        *,
        streak: int,
        config: LadderConfig,
        declined: bool = False,
        auto_hint: bool | None = None,
    ) -> LadderDecision:
        level = _normalize(current_level)
        auto = config.auto_hint if auto_hint is None else bool(auto_hint)

        if declined:
            # Product decision (2026-12-07, #10): a refusal silences *automatic*
            # escalation for the rest of this question — "同一题内不再重复弹出
            # 提示" (项目书 252). It is not a lock: the learner can still ask via
            # ``accept_hint``, which clears the flag and re-arms the ladder.
            return LadderDecision(
                action=LadderAction.STAY,
                current_level=level,
                next_level=level,
                reason="declined_by_learner",
            )
        if streak < max(1, config.consecutive_triggers):
            return LadderDecision(
                action=LadderAction.STAY,
                current_level=level,
                next_level=level,
                reason="insufficient_no_progress",
            )

        if level == "L0":
            if auto:
                return LadderDecision(
                    action=LadderAction.ESCALATE,
                    current_level=level,
                    next_level="L1",
                    reason="auto_hint_enabled",
                )
            return LadderDecision(
                action=LadderAction.OFFER,
                current_level=level,
                next_level="L1",
                reason="consent_required_for_L1",
                requires_consent=True,
                notice="需要一点提示吗？",
            )

        if level == "L1":
            if not config.adaptive:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="policy_capped_L1",
                )
            if config.max_hint_level < 2:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="max_hint_level_lt_2",
                )
            return LadderDecision(
                action=LadderAction.ESCALATE,
                current_level=level,
                next_level="L2",
                reason="no_progress_at_L1",
            )

        if level == "L2":
            if config.max_hint_level < 3:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="max_hint_level_lt_3",
                )
            return LadderDecision(
                action=LadderAction.OFFER,
                current_level=level,
                next_level="L3",
                reason="consent_required_for_L3",
                requires_consent=True,
                notice="需要我完整讲一遍吗？",
            )

        # L3 / L4 are the top of the ladder.
        return LadderDecision(
            action=LadderAction.STAY,
            current_level=level,
            next_level=level,
            reason="top_of_ladder",
        )

    # ---------------------------------------------------------------- consent
    def on_consent(
        self,
        current_level: str,
        *,
        config: LadderConfig,
        target_level: str | None = None,
    ) -> LadderDecision:
        """Apply a consent/request. ``target_level='L4'`` is the only L4 gate."""

        level = _normalize(current_level)
        target = _normalize(target_level) if target_level else next_level(level)

        if target == "L4":
            if config.max_hint_level < 4:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="l4_not_enabled_for_space",
                )
            if level_index(level) >= 4:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="l4_already_used",
                )
            if level_index(target) <= level_index(level):
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="target_not_above_current",
                )
            return LadderDecision(
                action=LadderAction.ESCALATE,
                current_level=level,
                next_level="L4",
                reason="learner_requested_L4",
                force_e3=True,
                notice="本次为完整答案视图，仅此一次。",
            )

        if level_index(target) > level_index(level) + 1:
            # The ladder never skips a rung.
            target = next_level(level)

        if level_index(target) <= level_index(level):
            return LadderDecision(
                action=LadderAction.STAY,
                current_level=level,
                next_level=level,
                reason="target_not_above_current",
            )

        if target == "L1":
            return LadderDecision(
                action=LadderAction.ESCALATE,
                current_level=level,
                next_level="L1",
                reason="learner_consented_L1",
            )

        if target == "L2":
            if not config.adaptive:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="policy_capped_L1",
                )
            if config.max_hint_level < 2:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="max_hint_level_lt_2",
                )
            return LadderDecision(
                action=LadderAction.ESCALATE,
                current_level=level,
                next_level="L2",
                reason="learner_consented_L2",
            )

        if target == "L3":
            if config.max_hint_level < 3:
                return LadderDecision(
                    action=LadderAction.STAY,
                    current_level=level,
                    next_level=level,
                    reason="max_hint_level_lt_3",
                )
            return LadderDecision(
                action=LadderAction.ESCALATE,
                current_level=level,
                next_level="L3",
                reason="learner_consented_L3",
                force_e3=True,
            )

        return LadderDecision(
            action=LadderAction.STAY,
            current_level=level,
            next_level=level,
            reason="no_transition",
        )

    # -------------------------------------------------------------- downgrade
    def on_progress(
        self,
        current_level: str,
        *,
        config: LadderConfig,
        rubric: RubricVerdict | None = None,
    ) -> LadderDecision:
        """Learner is moving again. Satisfied rubric → L0, else → L1."""

        level = _normalize(current_level)
        if level == "L0":
            return LadderDecision(
                action=LadderAction.STAY,
                current_level=level,
                next_level=level,
                reason="already_L0",
            )
        if rubric is not None and rubric.satisfied:
            return LadderDecision(
                action=LadderAction.DOWNGRADE,
                current_level=level,
                next_level="L0",
                reason="rubric_satisfied_restate_root_cause_and_path",
            )
        if level == "L1":
            return LadderDecision(
                action=LadderAction.STAY,
                current_level=level,
                next_level=level,
                reason="L1_waiting_for_restatement",
            )
        return LadderDecision(
            action=LadderAction.DOWNGRADE,
            current_level=level,
            next_level="L1",
            reason="self_directed_progress",
        )

    # --------------------------------------------------------------- helpers
    def e3_required(self, level: str, *, force_e3: bool = False) -> bool:
        return force_e3 or _normalize(level) in LEVELS_REQUIRING_E3


def _normalize(level: str | None) -> str:
    candidate = str(level or "L0").strip().upper()
    return candidate if candidate in _LEVEL_INDEX else "L0"


__all__ = [
    "LEVELS",
    "LEVELS_REQUIRING_E3",
    "HintLadder",
    "LadderConfig",
    "LadderDecision",
    "level_at",
    "level_index",
    "next_level",
]