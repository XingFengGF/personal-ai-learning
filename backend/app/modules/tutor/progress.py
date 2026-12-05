"""Deterministic "no progress" detector — **never** calls an LLM (2.1-B / 243–250).

One "round" is either one submitted answer or one tutor interaction turn. The
three criteria are evaluated independently; any hit marks the round as
"no progress" and the caller keeps the consecutive hit counter:

1. two consecutive submissions wrong with the *same* ``error_type``
   (the classification result must already be persisted — the tutor never
   guesses an error type from free text);
2. adjacent rounds add no new effective step (``step_records`` diff by stable
   step identity);
3. one question took longer than ``time_ratio`` × its estimated duration and
   nothing was submitted.

Two consecutive hits trigger one escalation; the threshold lives in
``config.get(space_id, "tutor").progress``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.modules.tutor.contracts import ProgressReason, ProgressVerdict

# The three criteria are on by default; spaces may disable one for research.
DEFAULT_PROGRESS_CONFIG: dict[str, Any] = {
    "same_error_twice": True,
    "no_new_steps": True,
    "over_time": True,
    "consecutive_triggers": 2,
    "time_ratio": 2.0,
}

# Keys that identify an "effective step" inside a step record dict.
_STEP_ID_KEYS: tuple[str, ...] = ("id", "step", "step_id", "name", "label", "key")


@dataclass(frozen=True, slots=True)
class TurnSnapshot:
    """The minimal deterministic facts of one round."""

    error_type: str | None = None
    step_records: tuple[Any, ...] = ()
    duration_ms: int | None = None
    expected_duration_ms: int | None = None
    submitted: bool = False
    hint_level: str = "L0"

    @classmethod
    def build(
        cls,
        *,
        error_type: str | None = None,
        step_records: Sequence[Any] | None = None,
        duration_ms: int | None = None,
        expected_duration_ms: int | None = None,
        submitted: bool = False,
        hint_level: str = "L0",
    ) -> "TurnSnapshot":
        records = tuple(step_records or ())
        return cls(
            error_type=error_type,
            step_records=records,
            duration_ms=duration_ms,
            expected_duration_ms=expected_duration_ms,
            submitted=submitted,
            hint_level=hint_level,
        )

    @property
    def effective_steps(self) -> frozenset[str]:
        """Stable identities of the effective steps in this round."""

        identities: set[str] = set()
        for record in self.step_records:
            identities.add(_step_identity(record))
        return frozenset(identities)


def _step_identity(record: Any) -> str:
    if isinstance(record, Mapping):
        for key in _STEP_ID_KEYS:
            value = record.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return str(value)
        # No explicit id: fall back to a canonical rendering of the record.
        return repr(sorted((str(k), str(v)) for k, v in record.items()))
    return str(record)


@dataclass(frozen=True, slots=True)
class ProgressConfig:
    """Typed view over ``config.get(space_id, "tutor").progress``."""

    same_error_twice: bool = True
    no_new_steps: bool = True
    over_time: bool = True
    consecutive_triggers: int = 2
    time_ratio: float = 2.0

    @classmethod
    def from_section(cls, section: Mapping[str, Any] | None) -> "ProgressConfig":
        raw = dict(DEFAULT_PROGRESS_CONFIG)
        if isinstance(section, Mapping):
            nested = section.get("progress")
            if isinstance(nested, Mapping):
                raw.update(dict(nested))
            # Flat overrides are accepted too, so a space can tune one key.
            for key in DEFAULT_PROGRESS_CONFIG:
                if key in section:
                    raw[key] = section[key]
        try:
            triggers = max(1, int(raw.get("consecutive_triggers", 2)))
        except (TypeError, ValueError):
            triggers = 2
        try:
            ratio = float(raw.get("time_ratio", 2.0))
        except (TypeError, ValueError):
            ratio = 2.0
        return cls(
            same_error_twice=bool(raw.get("same_error_twice", True)),
            no_new_steps=bool(raw.get("no_new_steps", True)),
            over_time=bool(raw.get("over_time", True)),
            consecutive_triggers=triggers,
            time_ratio=ratio,
        )


@dataclass(frozen=True, slots=True)
class Detection:
    """Detector output for one round, without the persisted streak."""

    reasons: tuple[ProgressReason, ...] = ()

    @property
    def no_progress(self) -> bool:
        return bool(self.reasons)


class ProgressDetector:
    """Pure detector; the streak counter is owned by the calling session."""

    def __init__(self, config: Mapping[str, Any] | ProgressConfig | None = None) -> None:
        self.config = (
            config
            if isinstance(config, ProgressConfig)
            else ProgressConfig.from_section(config)
        )

    # ------------------------------------------------------------------ rules
    def _same_error_twice(
        self,
        previous: TurnSnapshot | None,
        current: TurnSnapshot,
    ) -> bool:
        if not self.config.same_error_twice or previous is None:
            return False
        if not previous.error_type or not current.error_type:
            return False
        return previous.error_type == current.error_type

    def _no_new_steps(
        self,
        previous: TurnSnapshot | None,
        current: TurnSnapshot,
    ) -> bool:
        if not self.config.no_new_steps or previous is None:
            return False
        before = previous.effective_steps
        after = current.effective_steps
        # Two empty rounds carry no signal at all; do not fire on silence.
        if not before and not after:
            return False
        return after.issubset(before)

    def _over_time(self, current: TurnSnapshot) -> bool:
        if not self.config.over_time:
            return False
        if current.submitted:
            return False
        duration = current.duration_ms
        expected = current.expected_duration_ms
        if duration is None or expected is None or expected <= 0:
            return False
        return duration > self.config.time_ratio * expected

    # ------------------------------------------------------------------- API
    def detect(
        self,
        previous: TurnSnapshot | None,
        current: TurnSnapshot,
        *,
        streak: int = 0,
    ) -> ProgressVerdict:
        """Evaluate the three criteria for the round ``current``.

        ``streak`` is the number of consecutive no-progress rounds *before* this
        one; the returned streak includes ``current``. ``escalated`` is true when
        the streak has just reached ``consecutive_triggers`` (one escalation per
        reaching, so the caller must reset the streak when it applies it).
        """

        reasons: list[ProgressReason] = []
        if self._same_error_twice(previous, current):
            reasons.append(ProgressReason.SAME_ERROR_TWICE)
        if self._no_new_steps(previous, current):
            reasons.append(ProgressReason.NO_NEW_STEPS)
        if self._over_time(current):
            reasons.append(ProgressReason.OVER_TIME)

        no_progress = bool(reasons)
        next_streak = (max(0, int(streak)) + 1) if no_progress else 0
        escalated = no_progress and next_streak == self.config.consecutive_triggers
        return ProgressVerdict(
            no_progress=no_progress,
            reasons=tuple(reasons),
            streak=next_streak,
            escalated=escalated,
        )

    def detect_with_history(
        self,
        history: Sequence[TurnSnapshot],
        current: TurnSnapshot,
        *,
        streak: int = 0,
    ) -> ProgressVerdict:
        previous = history[-1] if history else None
        return self.detect(previous, current, streak=streak)


__all__ = [
    "DEFAULT_PROGRESS_CONFIG",
    "Detection",
    "ProgressConfig",
    "ProgressDetector",
    "TurnSnapshot",
]