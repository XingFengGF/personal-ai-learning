"""Module descriptor for ``platform`` (governance: config, gates, audit)."""

from __future__ import annotations

import logging

from fastapi import APIRouter

from app.adapters.redis_store import build_kv
from app.kernel.context import ModuleContext
from app.kernel.contracts.config import ToolExecutor
from app.modules.platform import models as _models  # noqa: F401 - register tables
from app.modules.platform.api import router as api_router
from app.modules.platform.audit import SqlAuditService
from app.modules.platform.auditor import Auditor, build_default_auditor
from app.modules.platform.config_service import ConfigService
from app.modules.platform.confirmations import SqlPendingConfirmationService
from app.modules.platform.contracts import (
    AuditService,
    ConfigAdminService,
    EgressPolicy,
    PendingConfirmationService,
    PiiScrubber,
    ToolCatalog,
    bind_egress_policy,
)
from app.modules.platform.egress import ConfigEgressPolicy
from app.modules.platform.pii import RegexPiiScrubber
from app.modules.platform.tool_executor import DefaultToolExecutor
from app.modules.platform.tools import build_tool_registrations
from app.modules.platform.workflow import WorkflowRunner

logger = logging.getLogger(__name__)


class PlatformModule:
    name = "platform"
    version = "0.1.0"
    depends_on: tuple[str, ...] = ()
    router: APIRouter | None = api_router

    def __init__(self) -> None:
        self._services: tuple[object, ...] = ()

    async def startup(self, ctx: ModuleContext) -> None:
        """Register governance services, replay config, install the version listener.

        The kernel ``ConfigRegistry`` instance is shared, never replaced: the DB
        adapter only backfills it and records version changes.
        """

        audit = SqlAuditService(ctx.db)
        scrubber = RegexPiiScrubber(ctx.db)
        confirmations = SqlPendingConfirmationService(ctx.db)
        config_service = ConfigService(
            ctx.db,
            ctx.config_registry,
            audit=audit,
        )
        await config_service.backfill()
        config_service.install_listener()

        # Pre-egress whitelist (project book 12.4). ``tutor``/``ingestion`` are
        # built during their own startup, so the gate is both registered as a
        # service and bound to the shared config registry they already hold;
        # either lookup is lazy. Binding here is the production guarantee that no
        # egress point ever runs in the "not registered → allow" fallback.
        egress = ConfigEgressPolicy(ctx.config)
        bind_egress_policy(ctx.config, egress)

        # Optional cross-process kill-switch mirror. ``build_kv`` probes Redis
        # once and falls back to an in-process KV (warning logged) so startup
        # never depends on Redis being reachable.
        kv = await build_kv(ctx.settings)

        # 14.2: deterministic result validator. Every tool result is checked
        # against a declarative spec before it counts as a success; the verdict
        # is persisted on ``agent_tasks.output_redacted['audit']``.
        auditor = build_default_auditor()

        executor = DefaultToolExecutor(
            db=ctx.db,
            config=ctx.config,
            scrubber=scrubber,
            audit=audit,
            confirmations=confirmations,
            kv=kv,
            auditor=auditor,
        )
        # 7.8 / 14.1: register the first real tools (handlers resolve their
        # target module service lazily through ``ctx.get_service``), then let
        # ``tool_policies`` rows override these defaults, so operators can
        # tighten roles/budgets without a code change.
        for registration in build_tool_registrations(ctx):
            executor.register_tool(
                registration.name,
                registration.fn,
                description=registration.description,
            )
            executor.register_policy(registration.policy)
        await executor.load_policies()

        # 14.1 / 14.3: the deterministic orchestrator. Every step goes through
        # ``executor.invoke``; the cost ceiling is the declared per-call cost.
        # ``db`` enables the resume path (pause → accept → resume) and
        # ``auditor`` the post-step deterministic check (14.2).
        workflow_runner = WorkflowRunner(
            executor,
            cost_resolver=executor.declared_cost,
            db=ctx.db,
            auditor=auditor,
        )

        ctx.register_service(Auditor, auditor)
        ctx.register_service(ConfigAdminService, config_service)
        ctx.register_service(EgressPolicy, egress)
        ctx.register_service(PiiScrubber, scrubber)
        ctx.register_service(RegexPiiScrubber, scrubber)
        ctx.register_service(PendingConfirmationService, confirmations)
        ctx.register_service(SqlPendingConfirmationService, confirmations)
        ctx.register_service(AuditService, audit)
        ctx.register_service(ToolExecutor, executor)
        ctx.register_service(ToolCatalog, executor)
        ctx.register_service(DefaultToolExecutor, executor)
        ctx.register_service(WorkflowRunner, workflow_runner)
        self._services = (
            config_service,
            scrubber,
            confirmations,
            audit,
            executor,
            workflow_runner,
            auditor,
        )

    async def shutdown(self) -> None:
        # Release the optional Redis pool held by the executor's kill-switch
        # mirror; a no-op for InMemoryKV / no Redis.
        for service in self._services:
            close = getattr(service, "aclose", None)
            if close is None:
                continue
            try:
                await close()
            except Exception:  # noqa: BLE001 - shutdown must not raise
                logger.warning("platform 服务关闭失败", exc_info=True)
        self._services = ()


module = PlatformModule()