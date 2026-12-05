"""Tests for the V1 workflow runner, real tool registrations and config schemas.

Coverage map (project book 7.8 / 14.1–14.3):

* workflow happy path — every step goes through ``ToolExecutor.invoke``;
* budget ① max steps / ④ wall clock / cost ceiling terminate with ``budget_*``;
* duplicate plan hash within the 10-minute window → ``duplicate_plan``;
* tool denial and approval interrupt stop the run and mark the rest skipped;
* plan caps are validated (``workflow_plan_invalid``);
* the three real tools are registered, expose policies, and are callable
  against fake module services (task.create / retest.create / knowledge read);
* ``SECTION_SCHEMAS`` accepts the shipped defaults, rejects type/range errors
  with a field path, and the publish API answers 422 ``config_schema_invalid``.

No test below talks to PostgreSQL/Redis or a real LLM.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.kernel.config.registry import ConfigRegistry
from app.kernel.contracts.config import ToolCallRequest, ToolResult
from app.kernel.contracts.context import RequestContext
from app.kernel.errors import ValidationFailed
from app.modules.knowledge.contracts import KnowledgeGraphService, KnowledgeNodeInfo
from app.modules.planning.contracts import LearningTaskService, TaskInfo
from app.modules.platform.audit import SqlAuditService
from app.modules.platform.config_schema import (
    SECTION_SCHEMAS,
    assert_section_valid,
    schema_section_names,
    validate_section,
)
from app.modules.platform.confirmations import SqlPendingConfirmationService
from app.modules.platform.models import AgentTask
from app.modules.platform.pii import RegexPiiScrubber
from app.modules.platform.tool_executor import DefaultToolExecutor
from app.modules.platform.tools import (
    TOOL_KNOWLEDGE_NODE_READ,
    TOOL_RETEST_CREATE,
    TOOL_TASK_CREATE,
    build_tool_registrations,
    default_tool_policies,
)
from app.modules.platform.workflow import (
    ERROR_BUDGET_COST,
    ERROR_BUDGET_MAX_STEPS,
    ERROR_BUDGET_WALL_CLOCK,
    ERROR_DUPLICATE_PLAN,
    RUN_STATUS_AWAITING_APPROVAL,
    RUN_STATUS_BUDGET_EXCEEDED,
    RUN_STATUS_COMPLETED,
    RUN_STATUS_DUPLICATE,
    RUN_STATUS_FAILED,
    STEP_STATUS_AWAITING_APPROVAL,
    STEP_STATUS_DENIED,
    STEP_STATUS_SKIPPED,
    STEP_STATUS_SUCCEEDED,
    WorkflowPlan,
    WorkflowRunner,
    WorkflowStep,
    coerce_plan,
    plan_fingerprint,
)

BASE = "/api/v1/platform"
DEFAULTS_PATH = (
    Path(__file__).resolve().parents[2] / "app" / "kernel" / "config" / "defaults.json"
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def make_ctx(*, role: str = "owner") -> RequestContext:
    return RequestContext(
        user_id=uuid4(),
        space_id=uuid4(),
        role=role,
        request_id="req-workflow-test",
        trace_id="trace-workflow-test",
    )


def ok_result(result: Any = None, *, key: str = "idem-1") -> ToolResult:
    return ToolResult(
        allowed=True,
        requires_approval=False,
        idempotency_key=key,
        result=result if result is not None else {"ok": True},
    )


def denied_result(code: str = "policy_not_found") -> ToolResult:
    return ToolResult(
        allowed=False,
        requires_approval=False,
        idempotency_key="idem-denied",
        error_code=code,
        error_message="工具被拒绝执行",
    )


class FakeExecutor:
    """Records every ``invoke`` and replays a scripted list of outcomes."""

    def __init__(
        self,
        outcomes: list[ToolResult | Exception] | None = None,
        *,
        on_invoke: Any = None,
    ) -> None:
        self.calls: list[ToolCallRequest] = []
        self._outcomes = list(outcomes or [])
        self._on_invoke = on_invoke

    async def invoke(self, ctx: RequestContext, call: ToolCallRequest) -> ToolResult:
        self.calls.append(call)
        if self._on_invoke is not None:
            self._on_invoke(len(self.calls))
        if self._outcomes:
            outcome = self._outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return ok_result({"step": len(self.calls)}, key=f"idem-{len(self.calls)}")


class FakeClock:
    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_plan(
    *steps: tuple[str, dict[str, Any]] | str,
    max_steps: int = 10,
    max_wall_clock_s: int = 120,
    max_cost_credits: float | None = None,
    workflow_id: UUID | None = None,
) -> WorkflowPlan:
    parsed: list[WorkflowStep] = []
    for index, item in enumerate(steps):
        if isinstance(item, str):
            parsed.append(
                WorkflowStep(
                    tool_name=item,
                    intent=f"step {index}",
                    args={"n": index},
                    deterministic_target_id=f"target-{index}",
                )
            )
        else:
            tool_name, args = item
            parsed.append(
                WorkflowStep(
                    tool_name=tool_name,
                    intent=f"step {index}",
                    args=args,
                    deterministic_target_id=f"target-{index}",
                )
            )
    return WorkflowPlan(
        workflow_id=workflow_id or uuid4(),
        steps=tuple(parsed),
        max_steps=max_steps,
        max_wall_clock_s=max_wall_clock_s,
        max_cost_credits=max_cost_credits,
    )


# ---------------------------------------------------------------------------
# workflow runner: budgets
# ---------------------------------------------------------------------------
async def test_workflow_runs_every_step_through_executor() -> None:
    executor = FakeExecutor()
    runner = WorkflowRunner(executor)
    ctx = make_ctx()
    plan = make_plan("task.create", "retest.create")

    result = await runner.run(ctx, plan)

    assert result.status == RUN_STATUS_COMPLETED
    assert result.error_code is None
    assert [step.status for step in result.steps] == [
        STEP_STATUS_SUCCEEDED,
        STEP_STATUS_SUCCEEDED,
    ]
    assert [step.node_id for step in result.steps] == ["step-0", "step-1"]
    assert [step.duration_ms for step in result.steps] == [0, 0]
    assert len(executor.calls) == 2
    assert executor.calls[0].workflow_id == plan.workflow_id
    assert executor.calls[1].tool_name == "retest.create"
    assert executor.calls[0].agent_name == "workflow_runner"
    assert executor.calls[0].deterministic_target_id == "target-0"
    assert result.total_cost_credits == 0.0
    assert result.plan_hash


async def test_workflow_stops_at_max_steps_budget() -> None:
    executor = FakeExecutor()
    runner = WorkflowRunner(executor)
    plan = make_plan("a.tool", "b.tool", "c.tool", max_steps=2)

    result = await runner.run(make_ctx(), plan)

    assert result.status == RUN_STATUS_BUDGET_EXCEEDED
    assert result.error_code == ERROR_BUDGET_MAX_STEPS
    assert len(executor.calls) == 2
    assert [step.status for step in result.steps] == [
        STEP_STATUS_SUCCEEDED,
        STEP_STATUS_SUCCEEDED,
        STEP_STATUS_SKIPPED,
    ]


async def test_workflow_stops_at_wall_clock_budget() -> None:
    clock = FakeClock()

    def _burn_time(call_number: int) -> None:
        if call_number == 1:
            clock.advance(121)

    executor = FakeExecutor(on_invoke=_burn_time)
    runner = WorkflowRunner(executor, clock=clock)
    plan = make_plan("a.tool", "b.tool", max_wall_clock_s=120)

    result = await runner.run(make_ctx(), plan)

    assert result.status == RUN_STATUS_BUDGET_EXCEEDED
    assert result.error_code == ERROR_BUDGET_WALL_CLOCK
    assert len(executor.calls) == 1
    assert result.steps[1].status == STEP_STATUS_SKIPPED
    assert result.elapsed_ms >= 121_000


async def test_workflow_stops_at_cost_budget() -> None:
    executor = FakeExecutor()
    runner = WorkflowRunner(executor, cost_resolver=lambda _name: 0.3)
    plan = make_plan("a.tool", "b.tool", max_cost_credits=0.5)

    result = await runner.run(make_ctx(), plan)

    assert result.status == RUN_STATUS_BUDGET_EXCEEDED
    assert result.error_code == ERROR_BUDGET_COST
    assert len(executor.calls) == 1
    assert result.total_cost_credits == pytest.approx(0.3)
    assert result.steps[1].status == STEP_STATUS_SKIPPED


async def test_workflow_zero_cost_ceiling_blocks_external_tool() -> None:
    """``max_cost_credits=0`` runs free tools only; a costed tool is stopped."""

    executor = FakeExecutor()
    costs = {"free.tool": 0.0, "paid.tool": 1.0}
    runner = WorkflowRunner(executor, cost_resolver=costs.get)
    plan = make_plan("free.tool", "paid.tool", max_cost_credits=0)

    result = await runner.run(make_ctx(), plan)

    assert result.status == RUN_STATUS_BUDGET_EXCEEDED
    assert result.error_code == ERROR_BUDGET_COST
    assert len(executor.calls) == 1


# ---------------------------------------------------------------------------
# workflow runner: duplicate plan + failures
# ---------------------------------------------------------------------------
async def test_workflow_duplicate_plan_is_circuit_broken() -> None:
    executor = FakeExecutor()
    runner = WorkflowRunner(executor)
    ctx = make_ctx()
    plan = make_plan("task.create")

    first = await runner.run(ctx, plan)
    first_hash = first.plan_hash
    second = await runner.run(ctx, plan)

    assert first.status == RUN_STATUS_COMPLETED
    assert second.status == RUN_STATUS_DUPLICATE
    assert second.error_code == ERROR_DUPLICATE_PLAN
    assert second.plan_hash == first_hash
    assert len(executor.calls) == 1
    assert second.steps[0].status == STEP_STATUS_SKIPPED


async def test_workflow_duplicate_detection_ignores_workflow_id() -> None:
    executor = FakeExecutor()
    runner = WorkflowRunner(executor)
    ctx = make_ctx()
    first = make_plan("task.create", workflow_id=uuid4())
    second = make_plan("task.create", workflow_id=uuid4())

    assert plan_fingerprint(first) == plan_fingerprint(second)
    await runner.run(ctx, first)
    duplicate = await runner.run(ctx, second)

    assert duplicate.status == RUN_STATUS_DUPLICATE
    assert len(executor.calls) == 1


async def test_workflow_tool_denial_stops_run() -> None:
    executor = FakeExecutor([denied_result("policy_not_found")])
    runner = WorkflowRunner(executor)
    plan = make_plan("a.tool", "b.tool")

    result = await runner.run(make_ctx(), plan)

    assert result.status == RUN_STATUS_FAILED
    assert result.error_code == "policy_not_found"
    assert result.steps[0].status == STEP_STATUS_DENIED
    assert result.steps[1].status == STEP_STATUS_SKIPPED
    assert len(executor.calls) == 1


async def test_workflow_exception_is_converted_to_failed_step() -> None:
    executor = FakeExecutor([RuntimeError("boom")])
    runner = WorkflowRunner(executor)

    result = await runner.run(make_ctx(), make_plan("a.tool"))

    assert result.status == RUN_STATUS_FAILED
    assert result.steps[0].status == "error"
    assert result.error_code == "tool_error"


async def test_workflow_approval_interrupt_pauses_run() -> None:
    executor = FakeExecutor(
        [
            ToolResult(
                allowed=True,
                requires_approval=True,
                idempotency_key="idem-approval",
                approval_ticket_id=uuid4(),
            )
        ]
    )
    runner = WorkflowRunner(executor)
    plan = make_plan("a.tool", "b.tool")

    result = await runner.run(make_ctx(), plan)

    assert result.status == RUN_STATUS_AWAITING_APPROVAL
    assert result.steps[0].status == STEP_STATUS_AWAITING_APPROVAL
    assert result.steps[0].requires_approval is True
    assert result.steps[1].status == STEP_STATUS_SKIPPED
    assert len(executor.calls) == 1


def test_workflow_plan_caps_are_validated() -> None:
    base = {
        "workflow_id": str(uuid4()),
        "steps": [{"tool_name": "task.create", "args": {}}],
    }
    with pytest.raises(ValidationFailed) as too_many:
        coerce_plan({**base, "max_steps": 11})
    assert too_many.value.code == "workflow_plan_invalid"
    assert too_many.value.details["field"] == "max_steps"

    with pytest.raises(ValidationFailed) as too_long:
        coerce_plan({**base, "max_wall_clock_s": 121})
    assert too_long.value.details["field"] == "max_wall_clock_s"

    with pytest.raises(ValidationFailed):
        coerce_plan({**base, "steps": []})

    with pytest.raises(ValidationFailed):
        coerce_plan({**base, "steps": [{"tool_name": "ok", "args": []}]})


# ---------------------------------------------------------------------------
# real tool registrations (fake module services)
# ---------------------------------------------------------------------------
class FakeLearningTaskService(LearningTaskService):
    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.retests: list[dict[str, Any]] = []

    async def create_task(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        title: str,
        task_type: str,
        due_at: datetime | None = None,
        payload: dict | None = None,
    ) -> TaskInfo:
        self.created.append(
            {
                "user_id": user_id,
                "title": title,
                "task_type": task_type,
                "due_at": due_at,
                "payload": payload,
            }
        )
        return TaskInfo(
            task_id=uuid4(),
            user_id=user_id,
            title=title,
            task_type=task_type,
            due_at=due_at,
            status="pending",
            payload=payload or {},
        )

    async def create_retest_task(
        self,
        ctx: RequestContext,
        *,
        user_id: UUID,
        knowledge_point_id: UUID,
        due_at: datetime | None = None,
        reason: str = "E3",
    ) -> TaskInfo:
        self.retests.append(
            {
                "user_id": user_id,
                "knowledge_point_id": knowledge_point_id,
                "due_at": due_at,
                "reason": reason,
            }
        )
        return TaskInfo(
            task_id=uuid4(),
            user_id=user_id,
            title="变式/延迟复测",
            task_type="retest",
            due_at=due_at,
            status="pending",
            payload={"knowledge_point_id": str(knowledge_point_id)},
        )


class FakeKnowledgeGraphService(KnowledgeGraphService):
    def __init__(self) -> None:
        self.reads: list[UUID] = []

    async def get_node(self, ctx: RequestContext, node_id: UUID) -> KnowledgeNodeInfo:
        self.reads.append(node_id)
        return KnowledgeNodeInfo(
            node_id=node_id,
            stage_tag="k12",
            subject="math",
            code="M-001",
            name="一元二次方程",
            parent_id=None,
        )

    async def prerequisite_ids(
        self,
        ctx: RequestContext,
        node_id: UUID,
        *,
        max_depth: int = 3,
        graph_version: str | None = None,
    ) -> list[UUID]:
        return []

    async def node_ids_for_stage(
        self,
        ctx: RequestContext,
        stage_tag: str,
        *,
        subject: str | None = None,
        graph_version: str | None = None,
    ) -> list[UUID]:
        return []


class FakeModuleContext:
    def __init__(self, services: dict[type, Any]) -> None:
        self._services = services

    def get_service(self, proto: type) -> Any:
        return self._services[proto]


def fake_tool_stack() -> tuple[FakeModuleContext, FakeLearningTaskService, FakeKnowledgeGraphService]:
    tasks = FakeLearningTaskService()
    knowledge = FakeKnowledgeGraphService()
    ctx = FakeModuleContext(
        {LearningTaskService: tasks, KnowledgeGraphService: knowledge}
    )
    return ctx, tasks, knowledge


def test_tool_catalogue_has_three_policies() -> None:
    policies = {policy.tool_name: policy for policy in default_tool_policies()}

    assert set(policies) == {TOOL_TASK_CREATE, TOOL_RETEST_CREATE, TOOL_KNOWLEDGE_NODE_READ}
    for policy in policies.values():
        assert policy.external_api is False
        assert policy.max_cost_per_call == 0.0
        assert policy.requires_approval is False
        assert policy.budget_max_calls is not None


async def test_task_create_tool_uses_ctx_identity_and_fake_service() -> None:
    module_ctx, tasks, _knowledge = fake_tool_stack()
    registrations = {r.name: r for r in build_tool_registrations(module_ctx)}
    ctx = make_ctx()

    payload = await registrations[TOOL_TASK_CREATE].fn(
        ctx,
        {"title": "复习二次函数", "task_type": "practice", "due_at": "2026-12-06T09:00:00Z"},
    )

    assert tasks.created[0]["user_id"] == ctx.user_id
    assert tasks.created[0]["title"] == "复习二次函数"
    assert tasks.created[0]["due_at"].tzinfo is not None
    assert payload["task_type"] == "practice"
    assert json.dumps(payload)  # JSON-safe for the agent_tasks result column


async def test_retest_and_knowledge_tools_use_fake_services() -> None:
    module_ctx, tasks, knowledge = fake_tool_stack()
    registrations = {r.name: r for r in build_tool_registrations(module_ctx)}
    ctx = make_ctx()
    kp_id = uuid4()
    node_id = uuid4()

    retest = await registrations[TOOL_RETEST_CREATE].fn(
        ctx,
        {"knowledge_point_id": str(kp_id), "reason": "E3"},
    )
    node = await registrations[TOOL_KNOWLEDGE_NODE_READ].fn(ctx, {"node_id": str(node_id)})

    assert tasks.retests[0]["knowledge_point_id"] == kp_id
    assert tasks.retests[0]["user_id"] == ctx.user_id
    assert retest["task_type"] == "retest"
    assert knowledge.reads == [node_id]
    assert node["code"] == "M-001"
    assert node["stage_tag"] == "k12"


async def test_tools_are_callable_through_executor_gate(db) -> None:
    module_ctx, tasks, _knowledge = fake_tool_stack()
    config = ConfigRegistry()
    executor = DefaultToolExecutor(
        db=db,
        config=config,
        scrubber=RegexPiiScrubber(db),
        audit=SqlAuditService(db),
        confirmations=SqlPendingConfirmationService(db),
    )
    for registration in build_tool_registrations(module_ctx):
        executor.register_tool(registration.name, registration.fn)
        executor.register_policy(registration.policy)

    ctx = make_ctx()
    result = await executor.invoke(
        ctx,
        ToolCallRequest(
            tool_name=TOOL_TASK_CREATE,
            intent="workflow step",
            args={"title": "今日练习", "task_type": "practice"},
            agent_name="workflow_runner",
            workflow_id=uuid4(),
            node_id="step-0",
            deterministic_target_id="task-1",
        ),
    )

    assert result.allowed is True, result.error_message
    assert result.result["task_type"] == "practice"
    assert tasks.created[0]["user_id"] == ctx.user_id
    async with db.session() as session:
        count = await session.scalar(select(func.count()).select_from(AgentTask))
    assert int(count or 0) == 1


async def test_get_tools_endpoint_reports_real_catalogue(client) -> None:
    response = client.get(f"{BASE}/tools", headers=headers())
    assert response.status_code == 200, response.text
    payload = response.json()

    assert payload["count"] >= 3
    assert set(payload["tools"]) >= {
        TOOL_TASK_CREATE,
        TOOL_RETEST_CREATE,
        TOOL_KNOWLEDGE_NODE_READ,
    }
    for name in (TOOL_TASK_CREATE, TOOL_RETEST_CREATE, TOOL_KNOWLEDGE_NODE_READ):
        policy = payload["policies"][name]
        assert policy["requires_approval"] is False
        assert policy["external_api"] is False
        assert policy["max_cost_per_call"] == 0.0
        assert policy["enabled"] is True


# ---------------------------------------------------------------------------
# config schemas
# ---------------------------------------------------------------------------
def test_section_schemas_accept_shipped_defaults() -> None:
    defaults = json.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))

    assert schema_section_names() == (
        "aqse",
        "budget",
        "capacity",
        "external_egress",
        "scheduler",
        "tutor",
    )
    for section in SECTION_SCHEMAS:
        assert validate_section(section, defaults[section]) == [], section


def test_section_schema_reports_field_path_on_bad_range() -> None:
    defaults = json.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))
    broken = {**defaults["budget"], "warn_at": 1.5}

    issues = validate_section("budget", broken)
    assert [(issue.path, issue.message) for issue in issues] == [
        ("budget.warn_at", "不能大于 1")
    ]

    with pytest.raises(ValidationFailed) as excinfo:
        assert_section_valid("budget", broken)
    error = excinfo.value
    assert error.code == "config_schema_invalid"
    assert error.status_code == 422
    assert error.details["fields"] == ["budget.warn_at"]
    assert error.details["errors"][0]["path"] == "budget.warn_at"


def test_section_schema_checks_nested_types_and_unknown_sections() -> None:
    defaults = json.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))
    broken = {
        **defaults["external_egress"],
        "allow_list": [{"channel": "unknown", "pii_policy": "scrub_required"}],
    }

    issues = validate_section("external_egress", broken)
    paths = {issue.path for issue in issues}
    assert "external_egress.allow_list[0].channel" in paths
    assert "external_egress.allow_list[0].purpose" in paths
    # Sections without a schema stay pass-through (forward compatible).
    assert validate_section("parse_routing", {"anything": object()}) == []


def test_config_publish_rejects_invalid_section_with_422(client) -> None:
    bad = client.put(
        f"{BASE}/config/budget",
        json={"value": {"warn_at": 1.5}, "note": "bad"},
        headers=headers(),
    )
    assert bad.status_code == 422, bad.text
    body = bad.json()["error"]
    assert body["code"] == "config_schema_invalid"
    assert body["details"]["fields"] == ["budget.warn_at"]

    good = client.put(
        f"{BASE}/config/budget",
        json={"value": {"warn_at": 0.9}},
        headers=headers(),
    )
    assert good.status_code == 200, good.text
    assert good.json()["value"]["warn_at"] == 0.9


# ---------------------------------------------------------------------------
# HTTP surface: workflow endpoint
# ---------------------------------------------------------------------------
def headers(*, role: str = "admin", space_id: UUID | None = None) -> dict[str, str]:
    return {
        "X-Role": role,
        "X-Space-Id": str(space_id or uuid4()),
        "X-User-Id": str(uuid4()),
    }


def test_workflow_endpoint_requires_admin_and_caps(client) -> None:
    forbidden = client.post(
        f"{BASE}/workflows/run",
        json={"steps": [{"tool_name": TOOL_KNOWLEDGE_NODE_READ, "args": {}}]},
        headers=headers(role="member"),
    )
    assert forbidden.status_code == 403, forbidden.text

    too_long = client.post(
        f"{BASE}/workflows/run",
        json={
            "steps": [{"tool_name": TOOL_KNOWLEDGE_NODE_READ, "args": {}}],
            "max_wall_clock_s": 999,
        },
        headers=headers(),
    )
    assert too_long.status_code == 422, too_long.text
    assert too_long.json()["error"]["code"] == "validation_failed"


def test_workflow_endpoint_reports_budget_and_denial(client) -> None:
    """Admin can run a plan; unknown tools are denied by the executor policy."""

    denied = client.post(
        f"{BASE}/workflows/run",
        json={
            "steps": [
                {"tool_name": "missing.tool", "args": {}},
                {"tool_name": TOOL_KNOWLEDGE_NODE_READ, "args": {}},
            ]
        },
        headers=headers(space_id=uuid4()),
    )
    assert denied.status_code == 200, denied.text
    payload = denied.json()
    assert payload["status"] == RUN_STATUS_FAILED
    assert payload["error_code"] == "policy_not_found"
    assert payload["steps"][0]["status"] == STEP_STATUS_DENIED
    assert payload["steps"][1]["status"] == STEP_STATUS_SKIPPED

    # An allowed step (real planning service, SQLite) runs, then the runner
    # stops before step 2 because max_steps=1.
    budget = client.post(
        f"{BASE}/workflows/run",
        json={
            "steps": [
                {
                    "tool_name": TOOL_TASK_CREATE,
                    "args": {"title": "预算用例任务", "task_type": "review"},
                },
                {
                    "tool_name": TOOL_TASK_CREATE,
                    "args": {"title": "不该被执行", "task_type": "review"},
                },
            ],
            "max_steps": 1,
        },
        headers=headers(space_id=uuid4()),
    )
    assert budget.status_code == 200, budget.text
    budget_payload = budget.json()
    assert budget_payload["error_code"] == ERROR_BUDGET_MAX_STEPS
    assert budget_payload["steps"][0]["status"] == STEP_STATUS_SUCCEEDED
    assert budget_payload["steps"][1]["status"] == STEP_STATUS_SKIPPED