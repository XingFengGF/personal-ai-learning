"""Cognitive-state estimator contract (project book 4.3)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID

from app.kernel.contracts.evidence import AttemptEventOut, EvidenceType


class MasteryLevel(str, Enum):
    UNMASTERED = "unmastered"
    PRELIMINARY = "preliminary"
    BASIC = "basic"
    PROFICIENT = "proficient"
    TRANSFER = "transfer"


@dataclass(frozen=True, slots=True)
class UserKnowledgeState:
    """Account-level Beta state; ``mastery_prob`` is derived at read time."""

    user_id: UUID
    knowledge_point_id: UUID
    mastery_prob: float
    uncertainty: float
    independent_sample_count: int
    as_of: datetime
    estimator_version: str
    mastery_level: MasteryLevel = MasteryLevel.UNMASTERED
    provisional: bool = False
    unstable: bool = False
    last_independent_result: bool | None = None
    last_evidence_type: EvidenceType | None = None


class CognitiveStateEstimator(ABC):
    """Single deterministic state-update implementation for V1."""

    @abstractmethod
    def update(
        self,
        state: UserKnowledgeState,
        event: AttemptEventOut,
    ) -> UserKnowledgeState:
        """Apply one evidence event to the Beta state."""

    @abstractmethod
    def mastery_mapping(
        self,
        prob: float,
        uncertainty: float,
    ) -> MasteryLevel:
        """Map probability + uncertainty to the five-level display status."""