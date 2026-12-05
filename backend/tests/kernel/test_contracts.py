"""Smoke checks for the stable kernel contract surface."""

from __future__ import annotations

import dataclasses

import pytest

from app.kernel.contracts.config import ToolPolicy, kill_switch_key, KillSwitchLevel
from app.kernel.contracts.evidence import (
    E6_SUBJECTIVE_WEIGHT,
    EVIDENCE_WEIGHTS,
    EvidenceType,
    evidence_weight_for,
)
from app.kernel.contracts.llm import CostClass, LLMResponse
from app.kernel.contracts.scheduler import ReviewCandidate
from app.kernel.contracts.selector import SelectionLimits


def test_evidence_weight_table_matches_project_book() -> None:
    assert EVIDENCE_WEIGHTS[EvidenceType.E1] == 1.00
    assert EVIDENCE_WEIGHTS[EvidenceType.E5] == 0.95
    assert EVIDENCE_WEIGHTS[EvidenceType.E4] == 0.90
    assert EVIDENCE_WEIGHTS[EvidenceType.E6] == 0.85
    assert EVIDENCE_WEIGHTS[EvidenceType.E2] == 0.40
    assert EVIDENCE_WEIGHTS[EvidenceType.E3] == 0.20
    assert evidence_weight_for(EvidenceType.E6, objective=False) == E6_SUBJECTIVE_WEIGHT


def test_llm_response_is_frozen() -> None:
    response = LLMResponse(
        content="ok",
        model="m",
        provider="p",
        input_tokens=1,
        output_tokens=2,
        latency_ms=3,
        finish_reason="stop",
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        response.content = "changed"  # type: ignore[misc]


def test_tool_policy_requires_cost_for_external_api() -> None:
    with pytest.raises(ValueError):
        ToolPolicy(
            tool_name="external",
            allowed_roles=("agent",),
            idempotency_key_template="{workflow_id}",
            external_api=True,
        )
    policy = ToolPolicy(
        tool_name="external",
        allowed_roles=("agent",),
        idempotency_key_template="{workflow_id}",
        external_api=True,
        max_cost_per_call=0.01,
    )
    assert policy.max_cost_per_call == 0.01


def test_kill_switch_four_levels() -> None:
    assert kill_switch_key(KillSwitchLevel.TOOL, "write") == "killswitch.tool.write"
    assert kill_switch_key(KillSwitchLevel.AGENT, "tutor") == "killswitch.agent.tutor"
    assert kill_switch_key(KillSwitchLevel.SPACE, "s1") == "killswitch.space.s1"
    assert kill_switch_key(KillSwitchLevel.GLOBAL) == "killswitch.all_writes"


def test_contract_defaults_are_immutable_enough() -> None:
    limits = SelectionLimits()
    assert limits.count == 10
    candidate = ReviewCandidate(user_id=__import__("uuid").uuid4(), knowledge_point_id=__import__("uuid").uuid4())
    assert candidate.priority == 0.0
    assert CostClass.PARSE.value == "parse"