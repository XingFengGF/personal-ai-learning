"""Real, read/write-light tool functions registered into ``ToolExecutor``.

These are the first **production** registrations of the 7.8 tool catalogue
(previously ``register_tool`` only appeared in tests). Each handler:

* receives the immutable ``RequestContext`` plus a structured ``args`` dict;
* resolves its target service lazily through ``ctx.get_service(...)`` — the
  platform module never imports another module's ``service`` / ``models``,
  only its ``contracts`` (enforced by ``scripts/check_boundaries.py``);
* validates every argument explicitly (never parses an intent out of free
  text), so an untrusted agent can only pass the documented fields.

V1 registers three tools (one read-only, two deterministic writes):

=====================  ==================================  =============
name                   implementation                      approval
=====================  ==================================  =============
``task.create``        planning ``LearningTaskService.create_task``      no
``retest.create``      planning ``LearningTaskService.create_retest_task`` no
``knowledge.node.read`` knowledge ``KnowledgeGraphService.get_node``  no
=====================  ==================================  =============

``requires_approval=False`` is deliberate: these calls are space-internal,
deterministic, and idempotent-by-key; the approval interrupt is kept for
external / cost-bearing tools. ``max_cost_per_call=0.0`` records that nothing
leaves the machine (``external_api=False``), which also keeps the workflow
cost budget at zero for plans composed only of these tools.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.kernel.contracts.config import ToolPolicy
from app.kernel.contracts.context import RequestContext
from app.kernel.errors import ValidationFailed
from app.modules.knowledge.contracts import KnowledgeGraphService
from app.modules.planning.contracts import LearningTaskService, TaskInfo

logger = logging.getLogger(__name__)

TOOL_TASK_CREATE = "task.create"
TOOL_RETEST_CREATE = "retest.create"
TOOL_KNOWLEDGE_NODE_READ = "knowledge.node.read"

#: Same template as :data:`app.modules.platform.tool_executor.DEFAULT_IDEMPOTENCY_TEMPLATE`.
#: Duplicated instead of imported so ``tools`` stays importable without the
#: executor (and to keep a single explicit value in this module's policy rows).
IDEMPOTENCY_TEMPLATE = "{workflow_id}:{node_id}:{tool_name}:{deterministic_target_id}"

_TOOL_ROLES: tuple[str, ...] = ("owner", "member")


@dataclass(frozen=True, slots=True)
class ToolRegistration:
    """One ``ToolCatalog`` entry plus the policy the executor must enforce."""

    name: str
    description: str
    fn: Callable[[RequestContext, dict[str, Any]], Any]
    policy: ToolPolicy


# ---------------------------------------------------------------------------
# argument helpers (structured fields only)
# ---------------------------------------------------------------------------
def _arg_error(tool_name: str, field: str, message: str) -> ValidationFailed:
    return ValidationFailed(
        "tool_arg_invalid",
        f"{tool_name} 参数 {field} 非法：{message}",
        details={"tool": tool_name, "field": field},
    )


def _required_str(tool_name: str, args: Mapping[str, Any], field: str) -> str:
    value = args.get(field)
    if not isinstance(value, str) or not value.strip():
        raise _arg_error(tool_name, field, "必须是非空字符串")
    return value.strip()


def _optional_str(tool_name: str, args: Mapping[str, Any], field: str, default: str) -> str:
    if field not in args or args[field] is None:
        return default
    value = args[field]
    if not isinstance(value, str):
        raise _arg_error(tool_name, field, "必须是字符串")
    return value


def _required_uuid(tool_name: str, args: Mapping[str, Any], field: str) -> UUID:
    value = args.get(field)
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str) or not value.strip():
        raise _arg_error(tool_name, field, "必须是 UUID")
    try:
        return UUID(value.strip())
    except ValueError as exc:
        raise _arg_error(tool_name, field, "必须是 UUID") from exc


def _optional_datetime(
    tool_name: str,
    args: Mapping[str, Any],
    field: str,
) -> datetime | None:
    if field not in args or args[field] is None:
        return None
    value = args[field]
    if not isinstance(value, str):
        raise _arg_error(tool_name, field, "必须是 ISO-8601 字符串")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise _arg_error(tool_name, field, "必须是 ISO-8601 字符串") from exc


def _optional_payload(
    tool_name: str,
    args: Mapping[str, Any],
    field: str = "payload",
) -> dict[str, Any] | None:
    if field not in args or args[field] is None:
        return None
    value = args[field]
    if not isinstance(value, Mapping):
        raise _arg_error(tool_name, field, "必须是 JSON object")
    return dict(value)


def _identity_user(ctx: RequestContext, tool_name: str) -> UUID:
    """Identity comes from the request context, never from tool arguments."""

    if ctx.user_id is None:
        raise ValidationFailed(
            "identity_required",
            f"{tool_name} 需要用户身份（ctx.user_id）",
        )
    return ctx.user_id


# ---------------------------------------------------------------------------
# result projection (contracts expose frozen dataclasses only)
# ---------------------------------------------------------------------------
def _task_info_dict(info: TaskInfo) -> dict[str, Any]:
    return {
        "task_id": str(info.task_id),
        "user_id": str(info.user_id),
        "title": info.title,
        "task_type": info.task_type,
        "due_at": info.due_at.isoformat() if info.due_at else None,
        "status": info.status,
        "payload": dict(info.payload or {}),
    }


def _knowledge_node_dict(info: Any) -> dict[str, Any]:
    return {
        "node_id": str(info.node_id),
        "stage_tag": info.stage_tag,
        "subject": info.subject,
        "code": info.code,
        "name": info.name,
        "parent_id": str(info.parent_id) if info.parent_id else None,
    }


# ---------------------------------------------------------------------------
# handlers
# ---------------------------------------------------------------------------
def build_tool_registrations(module_ctx: Any) -> tuple[ToolRegistration, ...]:
    """Build the three handlers bound to the platform ``ModuleContext``.

    The ``module_ctx`` is captured, but the service lookup happens **inside**
    the handler on every call, so a tool invoked after planning/knowledge
    startup resolves the live singleton (and tests can inject fakes before the
    first call).
    """

    async def task_create(ctx: RequestContext, args: dict[str, Any]) -> dict[str, Any]:
        service = module_ctx.get_service(LearningTaskService)
        user_id = _identity_user(ctx, TOOL_TASK_CREATE)
        title = _required_str(TOOL_TASK_CREATE, args, "title")
        task_type = _required_str(TOOL_TASK_CREATE, args, "task_type")
        due_at = _optional_datetime(TOOL_TASK_CREATE, args, "due_at")
        payload = _optional_payload(TOOL_TASK_CREATE, args)
        info = await service.create_task(
            ctx,
            user_id=user_id,
            title=title,
            task_type=task_type,
            due_at=due_at,
            payload=payload,
        )
        return _task_info_dict(info)

    async def retest_create(ctx: RequestContext, args: dict[str, Any]) -> dict[str, Any]:
        service = module_ctx.get_service(LearningTaskService)
        user_id = _identity_user(ctx, TOOL_RETEST_CREATE)
        knowledge_point_id = _required_uuid(
            TOOL_RETEST_CREATE,
            args,
            "knowledge_point_id",
        )
        due_at = _optional_datetime(TOOL_RETEST_CREATE, args, "due_at")
        reason = _optional_str(TOOL_RETEST_CREATE, args, "reason", "E3")
        info = await service.create_retest_task(
            ctx,
            user_id=user_id,
            knowledge_point_id=knowledge_point_id,
            due_at=due_at,
            reason=reason,
        )
        return _task_info_dict(info)

    async def knowledge_node_read(
        ctx: RequestContext,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        service = module_ctx.get_service(KnowledgeGraphService)
        node_id = _required_uuid(TOOL_KNOWLEDGE_NODE_READ, args, "node_id")
        info = await service.get_node(ctx, node_id)
        return _knowledge_node_dict(info)

    return (
        ToolRegistration(
            name=TOOL_TASK_CREATE,
            description="创建学习任务（planning.LearningTaskService.create_task）",
            fn=task_create,
            policy=_policy(
                TOOL_TASK_CREATE,
                budget_max_calls=200,
            ),
        ),
        ToolRegistration(
            name=TOOL_RETEST_CREATE,
            description="创建变式/延迟复测任务（planning.LearningTaskService.create_retest_task）",
            fn=retest_create,
            policy=_policy(
                TOOL_RETEST_CREATE,
                budget_max_calls=100,
            ),
        ),
        ToolRegistration(
            name=TOOL_KNOWLEDGE_NODE_READ,
            description="读取知识点节点（knowledge.KnowledgeGraphService.get_node）",
            fn=knowledge_node_read,
            policy=_policy(
                TOOL_KNOWLEDGE_NODE_READ,
                budget_max_calls=2000,
            ),
        ),
    )


def default_tool_policies() -> tuple[ToolPolicy, ...]:
    """Return the three built-in policies without binding handlers.

    Useful for startup wiring and tests that only need to assert the policy
    surface (``requires_approval`` / ``max_cost_per_call`` / roles).
    """

    return tuple(
        registration.policy
        for registration in build_tool_registrations(_NullModuleContext())
    )


class _NullModuleContext:
    """Stand-in used by :func:`default_tool_policies` (handlers are not called)."""

    def get_service(self, _proto: Any) -> Any:  # pragma: no cover - defensive
        raise RuntimeError("default_tool_policies 不应调用 handler")


def _policy(tool_name: str, *, budget_max_calls: int) -> ToolPolicy:
    return ToolPolicy(
        tool_name=tool_name,
        allowed_roles=_TOOL_ROLES,
        idempotency_key_template=IDEMPOTENCY_TEMPLATE,
        requires_approval=False,
        budget_max_calls=budget_max_calls,
        budget_max_tokens=None,
        sandbox_required=False,
        external_api=False,
        # Local deterministic call: nothing leaves the machine, so the declared
        # per-call ceiling is exactly 0 (not "unset").
        max_cost_per_call=0.0,
        enabled=True,
    )


__all__ = [
    "IDEMPOTENCY_TEMPLATE",
    "TOOL_KNOWLEDGE_NODE_READ",
    "TOOL_RETEST_CREATE",
    "TOOL_TASK_CREATE",
    "ToolRegistration",
    "build_tool_registrations",
    "default_tool_policies",
]