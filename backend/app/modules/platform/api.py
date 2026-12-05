"""HTTP routes of the ``platform`` module (mounted at ``/api/v1/platform``)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from fastapi.routing import APIRoute
from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Uuid,
    func,
    select,
)

from app.adapters.redis_store import InMemoryKV, RedisKV
from app.kernel.context import ModuleContext
from app.kernel.contracts.config import ToolCallRequest
from app.kernel.contracts.context import RequestContext
from app.kernel.errors import Forbidden, ServiceNotFound, ValidationFailed
from app.kernel.http.security import RequireUser, space_guard
from app.modules.platform.confirmations import SqlPendingConfirmationService
from app.modules.platform.contracts import ConfigAdminService, PendingConfirmationService
from app.modules.platform.cost import parse_month, reconcile_month
from app.modules.platform.growth import (
    PERIOD_TYPES,
    build_overview,
    build_report,
    list_snapshots,
    rebuild,
)
from app.modules.platform.metrics import CONTENT_TYPE, REQUEST_METRICS, collect_all
from app.modules.platform.pii import RegexPiiScrubber
from app.modules.platform.queries import list_agent_tasks, list_audit_logs
from app.modules.platform.schemas import (
    ConfigPublishResponse,
    ConfigPutRequest,
    ConfigSectionResponse,
    ConfirmationCreateRequest,
    ConfirmationResolveRequest,
    GrowthOverviewResponse,
    GrowthPeriod,
    GrowthReportResponse,
    KillSwitchRequest,
    PiiPolicyStat,
    PiiScrubRequest,
    PiiScrubResponse,
    PiiStatsResponse,
    ToolInvokeRequest,
    WorkflowResumeRequest,
    WorkflowRunRequest,
)
from app.modules.platform.tool_executor import DefaultToolExecutor
from app.modules.platform.workflow import WorkflowRunner
from app.modules.platform.workflow_resume import find_approval_workflows

logger = logging.getLogger(__name__)


class TimedRoute(APIRoute):
    """Route-level request hook: count + time every platform request (P0-14).

    A process-wide middleware would have to be registered in ``app/main.py``
    (owned by another change), so the hook lives on the router itself. The route
    **template** (``/config/{section}``, module-relative — the module is always
    mounted at ``/api/v1/platform``) is used as a label so cardinality stays
    bounded and no tenant id or raw path leaks into the metrics.
    """

    def get_route_handler(self):  # type: ignore[no-untyped-def]
        original = super().get_route_handler()

        async def timed_handler(request: Request):  # type: ignore[no-untyped-def]
            started = time.perf_counter()
            try:
                response = await original(request)
            except Exception as exc:  # noqa: BLE001 - re-raised after recording
                status = int(getattr(exc, "status_code", 500) or 500)
                REQUEST_METRICS.observe(
                    request.method,
                    self.path,
                    status,
                    time.perf_counter() - started,
                )
                raise
            REQUEST_METRICS.observe(
                request.method,
                self.path,
                response.status_code,
                time.perf_counter() - started,
            )
            return response

        return timed_handler


router = APIRouter(route_class=TimedRoute)

#: Read-only Core mirror of ``ingestion``'s ``pii_scrub_logs`` (DOMAIN_MAP §6.2).
#: Cross-module imports are limited to ``contracts`` (check_boundaries), so the
#: aggregation declares the four columns it reads instead of importing the
#: ``ingestion`` model. It is never used for writes and never touches the ORM
#: metadata used by Alembic.
PII_SCRUB_LOGS = Table(
    "pii_scrub_logs",
    MetaData(),
    Column("id", Uuid(as_uuid=True), primary_key=True),
    Column("space_id", Uuid(as_uuid=True), nullable=False),
    Column("entity_count", Integer, nullable=False),
    Column("policy", String(32), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

#: ``killswitch`` read model: which KV implementation the executor really got.
KV_BACKEND_MEMORY = "memory"
KV_BACKEND_REDIS = "redis"

RequireContext = Annotated[RequestContext, Depends(space_guard)]


ADMIN_ROLE = "admin"
#: Why the JWT claim is not authoritative: identity only signs the *space* role
#: (``owner`` / ``teacher`` / ``student``) or ``member`` into the token, while
#: the platform admin bit lives on ``users.platform_role``. The DB row is the
#: source of truth (same rule as ``questions/service.py::is_admin``); the claim
#: is only a fallback for deployments where the identity contract is absent.
_ADMIN_REQUIRED_MESSAGE = "该接口需要 admin 平台角色"


def _identity_contract() -> type[Any] | None:
    """Lazily import the identity contract (the module may not be installed)."""

    try:
        from app.modules.identity.contracts import IdentityService
    except ImportError:  # pragma: no cover - identity module not installed
        return None
    return IdentityService


def _identity_service(request: Request) -> Any | None:
    """Resolve the registered :class:`IdentityService`, or ``None`` if absent."""

    contract = _identity_contract()
    if contract is None:  # pragma: no cover - identity module not installed
        return None
    try:
        return _module_context(request).get_service(contract)
    except ServiceNotFound:  # pragma: no cover - startup order guarantees it
        return None


async def _identity_platform_role(
    ctx: RequestContext, request: Request
) -> str | None:
    """Return the caller's ``users.platform_role``.

    ``None`` means "identity could not answer" — module not installed, contract
    not registered, or the lookup failed (e.g. the dev-header user does not
    exist in the DB). Callers then fall back to the signed JWT role claim. An
    empty ``platform_role`` is also treated as unknown for the same reason.
    """

    identity = _identity_service(request)
    if identity is None:
        return None
    if ctx.user_id is None:
        return None
    try:
        user = await identity.get_user(ctx, ctx.user_id)
    except Exception:  # noqa: BLE001 - identity unavailable → role fallback
        logger.debug("platform admin check: identity lookup failed", exc_info=True)
        return None
    return getattr(user, "platform_role", "") or None


async def _ensure_admin(ctx: RequestContext, request: Request) -> RequestContext:
    """Admin gate shared by read-only and write management dependencies.

    Identity is authoritative: a real ``users.platform_role == 'admin'`` row
    grants access even though the token only carries the space role. The JWT
    ``role`` claim is the fallback used when identity cannot answer.
    """

    if ctx.user_id is None:
        raise Forbidden("admin_required", _ADMIN_REQUIRED_MESSAGE)

    platform_role = await _identity_platform_role(ctx, request)
    if platform_role is not None:
        if platform_role != ADMIN_ROLE:
            raise Forbidden("admin_required", _ADMIN_REQUIRED_MESSAGE)
        return ctx

    if ctx.role != ADMIN_ROLE:
        raise Forbidden("admin_required", _ADMIN_REQUIRED_MESSAGE)
    return ctx


async def require_admin(ctx: RequireContext, request: Request) -> RequestContext:
    """Management read endpoints require the platform admin identity."""

    return await _ensure_admin(ctx, request)


async def require_admin_user(ctx: RequireUser, request: Request) -> RequestContext:
    """Management write endpoints: a real user identity before the admin gate.

    ``require_user`` subsumes ``space_guard`` (401 ``space_required`` first,
    then 401 ``user_required``), so an admin-role caller without a user can no
    longer write config/killswitch/growth rows attributed to nobody.
    """

    return await _ensure_admin(ctx, request)


async def require_user_context(ctx: RequireUser) -> RequestContext:
    """Non-admin write endpoints: identity required, any space member allowed."""

    return ctx


AdminContext = Annotated[RequestContext, Depends(require_admin)]
AdminWriteContext = Annotated[RequestContext, Depends(require_admin_user)]
UserContext = Annotated[RequestContext, Depends(require_user_context)]


def _module_context(request: Request) -> ModuleContext:
    return request.app.state.ctx.with_module("platform")


def _config_service(request: Request) -> ConfigAdminService:
    return _module_context(request).get_service(ConfigAdminService)


def _confirmations(request: Request) -> SqlPendingConfirmationService:
    service = _module_context(request).get_service(PendingConfirmationService)
    if not isinstance(service, SqlPendingConfirmationService):  # pragma: no cover
        raise RuntimeError("PendingConfirmationService 适配器不是 SQL 实现")
    return service


def _executor(request: Request) -> DefaultToolExecutor:
    return _module_context(request).get_service(DefaultToolExecutor)


def _workflow_runner(request: Request) -> WorkflowRunner:
    return _module_context(request).get_service(WorkflowRunner)


def _policy_view(policy: Any) -> dict[str, Any]:
    """JSON view of one ``ToolPolicy`` returned by ``GET /tools``."""

    return {
        "allowed_roles": list(policy.allowed_roles),
        "requires_approval": bool(policy.requires_approval),
        "budget_max_calls": policy.budget_max_calls,
        "budget_max_tokens": policy.budget_max_tokens,
        "sandbox_required": bool(policy.sandbox_required),
        "external_api": bool(policy.external_api),
        "max_cost_per_call": policy.max_cost_per_call,
        "enabled": bool(policy.enabled),
        "idempotency_key_template": policy.idempotency_key_template,
        "space_override": policy.space_id is not None,
    }


def _scrubber(request: Request) -> RegexPiiScrubber:
    return _module_context(request).get_service(RegexPiiScrubber)


def _space_str(ctx: RequestContext) -> str | None:
    return str(ctx.space_id) if ctx.space_id else None


def _kv_backend(executor: DefaultToolExecutor) -> str:
    """Name the mirror implementation the executor actually holds.

    Read-only introspection of the injected adapter (its private attribute is
    part of no contract); an unknown adapter is reported conservatively as the
    in-process backend rather than claiming cross-process visibility.
    """

    kv = getattr(executor, "_kv", None)
    if isinstance(kv, RedisKV):
        return KV_BACKEND_REDIS
    if kv is None or isinstance(kv, InMemoryKV):
        return KV_BACKEND_MEMORY
    return KV_BACKEND_MEMORY


# --------------------------------------------------------------------------
# Config hot update (7.7)
# --------------------------------------------------------------------------
@router.get("/config/versions")
async def list_config_versions(
    request: Request,
    ctx: AdminContext,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """Admin: list config version snapshots visible to the current space."""

    service = _config_service(request)
    return await service.list_versions(ctx, limit=limit, offset=offset)


@router.post("/config/rollback/{version}")
async def rollback_config(
    request: Request,
    version: int,
    ctx: AdminWriteContext,
) -> dict[str, Any]:
    """Admin: restore the section state recorded by ``version``."""

    service = _config_service(request)
    registry_version = await service.rollback(ctx, version)
    return {
        "rolled_back_to": version,
        "registry_version": registry_version,
        "space_id": _space_str(ctx),
    }


@router.get("/config/{section}")
async def get_config_section(
    request: Request,
    section: str,
    ctx: RequireContext,
) -> ConfigSectionResponse:
    """Return the value currently effective for the request space."""

    service = _config_service(request)
    value = await service.effective(ctx, section)
    registry = _module_context(request).config_registry
    return ConfigSectionResponse(
        section=section,
        space_id=_space_str(ctx),
        value=value,
        registry_version=registry.get_version(),
    )


@router.put("/config/{section}")
async def publish_config_section(
    request: Request,
    section: str,
    body: ConfigPutRequest,
    ctx: AdminWriteContext,
) -> ConfigPublishResponse:
    """Admin: persist, hot-apply and version one config section."""

    service = _config_service(request)
    registry_version = await service.publish(
        ctx,
        section,
        body.value,
        note=body.note,
    )
    effective = await service.effective(ctx, section)
    versions = await service.list_versions(ctx, limit=1, offset=0)
    return ConfigPublishResponse(
        section=section,
        space_id=_space_str(ctx),
        value=effective,
        registry_version=registry_version,
        config_version_rows=len(versions),
    )


# --------------------------------------------------------------------------
# Pending confirmations (8.7)
# --------------------------------------------------------------------------
@router.get("/confirmations")
async def list_confirmations(
    request: Request,
    ctx: RequireContext,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """List confirmations of the current space (optionally by status)."""

    return await _confirmations(request).list(
        ctx,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post("/confirmations")
async def create_confirmation(
    request: Request,
    body: ConfirmationCreateRequest,
    ctx: UserContext,
) -> dict[str, Any]:
    """Create (or dedupe to) one pending confirmation."""

    confirmation_id = await _confirmations(request).create(
        ctx,
        kind=body.kind,
        payload=body.payload,
        dedupe_key=body.dedupe_key,
    )
    return {"id": str(confirmation_id), "status": "pending"}


@router.post("/confirmations/{confirmation_id}/accept")
async def accept_confirmation(
    request: Request,
    confirmation_id: UUID,
    ctx: UserContext,
    body: ConfirmationResolveRequest | None = None,
) -> dict[str, Any]:
    """Accept one pending confirmation.

    When the ticket belongs to a workflow step parked at ``awaiting_approval``,
    the run is continued immediately (``workflow.auto_resume_on_approval``,
    default ``true``). A failure there is logged and never turns the successful
    approval into an error: the operator can always call
    ``POST /workflows/{id}/resume`` explicitly.
    """

    service = _confirmations(request)
    await service.resolve(
        ctx,
        confirmation_id,
        accepted=True,
        note=body.note if body else None,
    )
    row = await service.get(ctx, confirmation_id)
    await _maybe_auto_resume(request, ctx, confirmation_id)
    return {"id": row["id"], "status": row["status"]}


async def _maybe_auto_resume(
    request: Request,
    ctx: RequestContext,
    confirmation_id: UUID,
) -> None:
    """Best-effort auto-resume after an approval (14.1 pause → accept → resume)."""

    try:
        if not _auto_resume_enabled(request, ctx):
            return
        db = request.app.state.db
        runner = _workflow_runner(request)
        targets = await find_approval_workflows(
            db,
            space_id=ctx.space_id,
            ticket_id=confirmation_id,
        )
        for workflow_id, node_id in targets:
            plan = runner.peek_paused_plan(workflow_id)
            if plan is None:
                logger.info(
                    "auto-resume 跳过：workflow=%s 无进程内 plan 快照（需显式 resume）",
                    workflow_id,
                )
                continue
            result = await runner.resume(ctx, workflow_id, plan=plan)
            logger.info(
                "auto-resume 完成：workflow=%s node=%s status=%s",
                workflow_id,
                node_id,
                result.status,
            )
    except Exception:  # noqa: BLE001 - approval already succeeded; never 500
        logger.warning(
            "auto-resume 失败（审批结果不受影响）：confirmation=%s",
            confirmation_id,
            exc_info=True,
        )


def _workflow_section(request: Request, ctx: RequestContext) -> dict[str, Any]:
    """Read the ``workflow`` config section for the request space.

    ``ConfigRegistry.get`` only returns sections that exist in
    ``kernel/config/defaults.json``; ``workflow`` is a platform-owned section
    (no kernel default), so the full ``snapshot()`` is consulted first and the
    ordinary ``get`` is the fallback for other ConfigRegistry implementations.
    This keeps ``PUT /config/workflow`` hot-applicable without touching kernel
    defaults.
    """

    config = request.app.state.config
    snapshot = getattr(config, "snapshot", None)
    if callable(snapshot):
        try:
            merged = snapshot(ctx.space_id) or {}
        except Exception:  # noqa: BLE001 - fall back to get()
            merged = {}
        section = merged.get("workflow") if isinstance(merged, dict) else None
        if isinstance(section, dict):
            return section
    try:
        section = config.get(ctx.space_id, "workflow", {})
    except Exception:  # noqa: BLE001 - config outage keeps the documented default
        logger.warning("读取 workflow 配置失败，按默认值处理", exc_info=True)
        return {}
    return section if isinstance(section, dict) else {}


def _auto_resume_enabled(request: Request, ctx: RequestContext) -> bool:
    """Read ``workflow.auto_resume_on_approval`` (default ``True``)."""

    section = _workflow_section(request, ctx)
    value = section.get("auto_resume_on_approval", True)
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


@router.post("/confirmations/{confirmation_id}/reject")
async def reject_confirmation(
    request: Request,
    confirmation_id: UUID,
    ctx: UserContext,
    body: ConfirmationResolveRequest | None = None,
) -> dict[str, Any]:
    """Reject one pending confirmation."""

    service = _confirmations(request)
    await service.resolve(
        ctx,
        confirmation_id,
        accepted=False,
        note=body.note if body else None,
    )
    row = await service.get(ctx, confirmation_id)
    return {"id": row["id"], "status": row["status"]}


# --------------------------------------------------------------------------
# Audit + agent tasks (7.8 审计三件套)
# --------------------------------------------------------------------------
@router.get("/audit")
async def list_audit(
    request: Request,
    ctx: AdminContext,
    action: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """Admin: recent audit rows of the current space."""

    return await list_audit_logs(
        request.app.state.db,
        space_id=ctx.space_id,
        action=action,
        limit=limit,
        offset=offset,
    )


@router.get("/agent-tasks")
async def list_tasks(
    request: Request,
    ctx: AdminContext,
    tool_name: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """Admin: recent gated tool invocations of the current space."""

    return await list_agent_tasks(
        request.app.state.db,
        space_id=ctx.space_id,
        tool_name=tool_name,
        status=status,
        limit=limit,
        offset=offset,
    )


# --------------------------------------------------------------------------
# Kill switch (7.8 四级)
# --------------------------------------------------------------------------
@router.get("/killswitch")
async def get_killswitch(request: Request, ctx: RequireContext) -> dict[str, Any]:
    """Return the currently effective kill-switch state (direct read).

    ``kv_backend`` reports the *actual* injected mirror implementation
    (``InMemoryKV`` → ``memory``, ``RedisKV`` → ``redis``, nothing injected →
    ``memory``) so an operator is not misled into believing a cross-process
    mirror is live just because ``redis_enabled`` is true. Every other field is
    unchanged.
    """

    executor = _executor(request)
    state = executor.killswitch_state(ctx.space_id)
    state["space_id"] = _space_str(ctx)
    state["kv_backend"] = _kv_backend(executor)
    return state


@router.post("/killswitch")
async def set_killswitch(
    request: Request,
    body: KillSwitchRequest,
    ctx: AdminWriteContext,
) -> dict[str, Any]:
    """Admin: flip one kill-switch level (memory mirror + config_registry)."""

    return await _executor(request).set_killswitch(
        ctx,
        body.level,
        body.target,
        body.enabled,
    )


# --------------------------------------------------------------------------
# Tool invocation demo (7.8 唯一写入口)
# --------------------------------------------------------------------------
@router.post("/tools/invoke")
async def invoke_tool(
    request: Request,
    body: ToolInvokeRequest,
    ctx: AdminWriteContext,
) -> dict[str, Any]:
    """Admin/internal: run one call through the full ``ToolExecutor`` gate."""

    call = ToolCallRequest(
        tool_name=body.tool_name,
        intent=body.intent,
        args=body.args,
        agent_name=body.agent_name,
        workflow_id=body.workflow_id,
        node_id=body.node_id,
        deterministic_target_id=body.deterministic_target_id,
        metadata=body.metadata,
    )
    result = await _executor(request).invoke(ctx, call)
    return {
        "allowed": result.allowed,
        "requires_approval": result.requires_approval,
        "idempotency_key": result.idempotency_key,
        "result": result.result,
        "error_code": result.error_code,
        "error_message": result.error_message,
        "approval_ticket_id": (
            str(result.approval_ticket_id) if result.approval_ticket_id else None
        ),
        "from_cache": result.from_cache,
    }


@router.get("/tools")
async def list_tools(request: Request, ctx: RequireContext) -> dict[str, Any]:
    """List the real registered tools plus their effective policies.

    ``tools`` stays a name list (backward compatible); ``policies`` adds the
    executor-side gate view — including ``requires_approval`` and
    ``max_cost_per_call`` — so an operator can audit the catalogue without
    reading code. ``count`` is the actual registration count (7.8).
    """

    executor = _executor(request)
    names = list(executor.registered_tools())
    policies = executor.effective_policies(ctx.space_id)
    return {
        "space_id": _space_str(ctx),
        "count": len(names),
        "tools": names,
        "policies": {
            name: _policy_view(policy) for name, policy in sorted(policies.items())
        },
    }


# --------------------------------------------------------------------------
# Workflow runner (7.8 / 14.1–14.3 V1 minimal)
# --------------------------------------------------------------------------
@router.post("/workflows/run")
async def run_workflow(
    request: Request,
    body: WorkflowRunRequest,
    ctx: AdminWriteContext,
) -> dict[str, Any]:
    """Admin: run one deterministic plan through the ``ToolExecutor`` gate.

    Every step is a ``ToolCallRequest``; the result reports per-step status and
    duration plus the terminal ``budget_*`` / ``duplicate_plan`` / tool error
    code. Budget caps are enforced by the runner, not by request validation.
    """

    runner = _workflow_runner(request)
    result = await runner.run(ctx, body.to_plan())
    return result.to_dict()


@router.post("/workflows/{workflow_id}/resume")
async def resume_workflow(
    request: Request,
    workflow_id: UUID,
    ctx: AdminWriteContext,
    body: WorkflowResumeRequest | None = None,
) -> dict[str, Any]:
    """Admin: continue a workflow parked at ``awaiting_approval`` (P0-10).

    The step rows come from ``agent_tasks`` (which step is parked, was it
    approved); the plan comes from the body or the runner's paused-plan cache.
    Completed steps are replayed from their stored results, never re-executed,
    so calling this twice is safe — the second call answers
    ``409 nothing_to_resume`` because no step is parked any more.

    Error ladder (all ``409`` unless noted):

    * ``nothing_to_resume`` — no ``awaiting_approval`` step for this workflow;
    * ``approval_pending`` — the confirmation ticket is not accepted yet;
    * ``resume_plan_missing`` — process restarted, resend ``steps``;
    * ``resume_plan_mismatch`` — the resent steps do not match the breakpoint;
    * ``403`` — caller is not the platform admin role.
    """

    runner = _workflow_runner(request)
    plan = body.to_plan(workflow_id) if body is not None and body.steps else None
    result = await runner.resume(ctx, workflow_id, plan=plan)
    return result.to_dict()


# --------------------------------------------------------------------------
# Observability (P0-14 / 16.4): Prometheus text exposition
# --------------------------------------------------------------------------
@router.get("/metrics", response_class=PlainTextResponse)
async def get_metrics(request: Request, ctx: AdminContext) -> PlainTextResponse:
    """Admin: Prometheus text exposition of platform/DB/worker/LLM health.

    Scraped from inside the module prefix (``/api/v1/platform/metrics``) because
    a root-level ``/api/v1/metrics`` route would require a change in
    ``app/main.py``/``app/kernel`` — out of this change set's scope. The
    space guard still applies, so the scrape token must carry a space and the
    ``admin`` role (or, in a trusted network, the documented dev headers).

    Rendering is dependency-free (no ``prometheus_client``) and never raises: a
    broken aggregate is skipped, a broken database reports ``platform_db_up 0``.
    """

    body = await collect_all(
        request.app.state.db,
        modules=request.app.state.registry.summary(),
    )
    return PlainTextResponse(body, media_type=CONTENT_TYPE)


# --------------------------------------------------------------------------
# Cost reconciliation (P1-23)
# --------------------------------------------------------------------------
@router.get("/cost/reconcile")
async def reconcile_cost(
    request: Request,
    ctx: AdminContext,
    month: str | None = Query(
        default=None,
        description="YYYY-MM（UTC）；缺省为当月",
    ),
) -> dict[str, Any]:
    """Admin: compare ``space_cost_monthly`` with the ``llm_call_logs`` aggregate.

    ``delta_credits = ledger - (logged + estimated_unpriced)``. When the
    ``pricing`` config section is empty the estimate is skipped and the response
    reports ``pricing_configured=false`` plus ``unpriced_calls`` instead of
    silently treating unknown prices as zero.
    """

    parsed = parse_month(month)
    pricing = request.app.state.config.get(ctx.space_id, "pricing", {}) or {}
    return await reconcile_month(
        request.app.state.db,
        space_id=cast(UUID, ctx.space_id),
        month=parsed,
        pricing=pricing,
    )


# --------------------------------------------------------------------------
# Growth snapshots (12.3)
# --------------------------------------------------------------------------
@router.get("/growth/snapshots")
async def get_growth_snapshots(
    request: Request,
    ctx: RequireContext,
    period_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """List the caller's real ``growth_snapshots`` rows (period_start 倒序).

    Rows are produced by ``POST /growth/snapshots/rebuild``; an account that never
    rebuilt gets ``[]`` (empty is data, not an error). ``period_start`` is UTC
    ISO; ``payload`` carries the aggregation that was written.
    """

    return await list_snapshots(
        request.app.state.db,
        user_id=ctx.user_id,
        period_type=period_type,
        limit=limit,
        offset=offset,
    )


@router.post("/growth/snapshots/rebuild")
async def rebuild_growth_snapshots(
    request: Request,
    ctx: AdminWriteContext,
    period_type: str = Query(default="week", description="day / week / month"),
    start: date | None = Query(
        default=None,
        description="周期第一天（week=周一、month=1 日）；缺省按 end/今天 推导",
    ),
    end: date | None = Query(
        default=None,
        description="周期最后一天（Asia/Shanghai，含）；缺省为今天",
    ),
) -> dict[str, Any]:
    """Admin: 计算并写入当前用户在该周期的成长快照（幂等 upsert）。

    * ``period_type`` 非法 → 422 ``invalid_period_type``；
    * ``start`` 不是该周期第一天 / ``end < start`` → 422 ``invalid_window``；
    * 同一 ``(user, period_type, period_start)`` 重复调用只更新 payload：
      第一次 ``created=1, updated=0``，之后 ``created=0, updated=1``，``total``
      始终是本次写入行数（成功即 1）。
    """

    if period_type not in PERIOD_TYPES:
        raise ValidationFailed(
            "invalid_period_type",
            f"period_type 必须是 {', '.join(PERIOD_TYPES)} 之一",
        )
    try:
        return await rebuild(
            request.app.state.db,
            user_id=cast(UUID, ctx.user_id),
            period_type=period_type,
            start=start,
            end=end,
            space_id=ctx.space_id,
        )
    except ValueError as exc:
        raise ValidationFailed("invalid_window", str(exc)) from exc


async def _read_growth(
    request: Request,
    ctx: RequestContext,
    period: GrowthPeriod,
    end: date | None,
    *,
    report: bool,
) -> dict[str, Any]:
    """Run one read-only growth aggregation for the *calling* user only."""

    user_id = cast(UUID, ctx.user_id)  # RequireUser 已保证非空
    builder = build_report if report else build_overview
    async with request.app.state.db.session() as session:
        return await builder(
            session,
            user_id,
            period,
            end,
            space_id=ctx.space_id,
        )


@router.get("/growth/overview", response_model=GrowthOverviewResponse)
async def get_growth_overview(
    request: Request,
    ctx: RequireUser,
    period: GrowthPeriod = Query(default="week"),
    end: date | None = Query(
        default=None,
        description="窗口最后一天（Asia/Shanghai），缺省为今天",
    ),
) -> GrowthOverviewResponse:
    """当前登录用户自己的成长概览（只读；``period`` 非法 → 422）。

    ``week`` 从周一 00:00 起、``month`` 从 1 日 00:00 起，都到 ``end`` 当日
    24:00 止；仅统计 ``ctx.user_id`` 自己的数据（``attempt_events`` / ``tasks``
    额外限定当前 space）。
    """

    overview = await _read_growth(request, ctx, period, end, report=False)
    return GrowthOverviewResponse(**overview)


@router.get("/growth/report", response_model=GrowthReportResponse)
async def get_growth_report(
    request: Request,
    ctx: RequireUser,
    period: GrowthPeriod = Query(default="week"),
    end: date | None = Query(
        default=None,
        description="窗口最后一天（Asia/Shanghai），缺省为今天",
    ),
) -> GrowthReportResponse:
    """overview + ``suggestions``：薄弱点、空周期、计划缺口与连续天数。"""

    report = await _read_growth(request, ctx, period, end, report=True)
    return GrowthReportResponse(**report)


# --------------------------------------------------------------------------
# PII debug (12.4)
# --------------------------------------------------------------------------
@router.get("/pii/stats", response_model=PiiStatsResponse)
async def get_pii_stats(
    request: Request,
    ctx: AdminContext,
    days: int = Query(default=30, ge=1, le=365),
) -> PiiStatsResponse:
    """Admin: aggregate the count-only scrub audit of the current space.

    ``pii_scrub_logs`` stores counts only (never plaintext or the mapping), and
    this endpoint reads the same four columns: row count, ``sum(entity_count)``
    and the per-``policy`` split over the last ``days`` days. A space with no
    rows answers 200 with zeros — an empty audit is data, not an error.
    """

    since = datetime.now(UTC) - timedelta(days=days)
    statement = (
        select(
            PII_SCRUB_LOGS.c.policy.label("policy"),
            func.count().label("row_count"),
            func.coalesce(func.sum(PII_SCRUB_LOGS.c.entity_count), 0).label(
                "entity_count"
            ),
        )
        .where(
            PII_SCRUB_LOGS.c.space_id == ctx.space_id,
            PII_SCRUB_LOGS.c.created_at >= since,
        )
        .group_by(PII_SCRUB_LOGS.c.policy)
        .order_by(PII_SCRUB_LOGS.c.policy)
    )
    async with request.app.state.db.session() as session:
        rows = (await session.execute(statement)).all()

    buckets = [
        PiiPolicyStat(
            policy=str(row.policy),
            count=int(row.row_count or 0),
            entity_count=int(row.entity_count or 0),
        )
        for row in rows
    ]
    return PiiStatsResponse(
        space_id=_space_str(ctx) or "",
        days=days,
        since=since,
        total_count=sum(bucket.count for bucket in buckets),
        total_entity_count=sum(bucket.entity_count for bucket in buckets),
        by_policy=buckets,
    )


@router.post("/pii/scrub")
async def scrub_text(
    request: Request,
    body: PiiScrubRequest,
    ctx: UserContext,
) -> PiiScrubResponse:
    """Debug helper: return placeholders + ``pii_found``, never the mapping."""

    scrubber = _scrubber(request)
    result = scrubber.scrub(ctx, body.text)
    await scrubber.flush(ctx)
    return PiiScrubResponse(
        text=result.text,
        pii_found=result.pii_found,
        mapping_count=result.mapping_count,
    )