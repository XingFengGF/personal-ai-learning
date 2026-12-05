"""Poll worker: advance due parse tasks from the database.

The database is the only source of truth (project book 7.2). This process is
therefore stateless: it scans ``parse_tasks`` rows whose ``next_poll_at`` is due,
advances each one with :meth:`DocumentPipeline.process_task`, and exits (``--once``)
or repeats on an interval.

Usage::

    python -m app.modules.ingestion.worker --once
    python -m app.modules.ingestion.worker --once --limit 20
    python -m app.modules.ingestion.worker --interval 5
    python -m app.modules.ingestion.worker --interval 30 --with-services

``--once`` is the test-friendly mode used by the acceptance checklist.
``--with-services`` boots the full module registry (platform PII scrubber, LLM
gateway, pending confirmations) exactly like the API process, for both ``--once``
and the resident ``--interval`` mode. Without the flag the worker stays "bare":
the database pipeline still advances local text tasks, but cloud channels cannot
be gated and failed tasks never reach the pending-confirmation queue.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.kernel.config.registry import ConfigRegistry
from app.kernel.config.settings import Settings
from app.kernel.context import ModuleContext, ServiceRegistry
from app.kernel.contracts.document import DocumentParser
from app.kernel.db.database import Database
from app.kernel.events import EventBus
from app.kernel.registry import ModuleRegistry
from app.modules.ingestion import repository as repo
from app.modules.ingestion.factory import build_pipeline
from app.modules.ingestion.options import now_utc, polling_policy
from app.modules.ingestion.pipeline import DocumentPipeline


def build_runtime(
    settings: Settings | None = None,
) -> tuple[Database, ConfigRegistry, DocumentPipeline]:
    """Build a standalone pipeline (no FastAPI app, no request context)."""

    active_settings = settings or Settings()
    database = Database(active_settings.database_url)
    config = ConfigRegistry()
    pipeline = build_pipeline(database, config)
    return database, config, pipeline


async def run_once(
    *,
    pipeline: DocumentPipeline | None = None,
    database: Database | None = None,
    config: ConfigRegistry | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Advance every currently due task once; returns a JSON-friendly summary."""

    owned_db = False
    if pipeline is None:
        database, config, pipeline = build_runtime()
        owned_db = True
    assert database is not None
    if limit is None:
        limit = int(polling_policy(config, None).get("worker_batch_size", 50)) if config else 50

    summary: dict[str, Any] = {
        "status": "ok",
        "scanned": 0,
        "advanced": 0,
        "succeeded": 0,
        "failed": 0,
        "errors": [],
    }
    try:
        async with database.session() as session:
            task_ids = await repo.due_task_ids(session, now_utc(), limit=limit)
        summary["scanned"] = len(task_ids)
        for task_id in task_ids:
            try:
                snapshot = await pipeline.process_task(task_id)
            except Exception as exc:  # noqa: BLE001 - one bad task must not stop the batch
                summary["errors"].append({"task_id": str(task_id), "error": str(exc)[:300]})
                continue
            summary["advanced"] += 1
            if snapshot.status == "succeeded":
                summary["succeeded"] += 1
            elif snapshot.status == "failed":
                summary["failed"] += 1
    except SQLAlchemyError as exc:
        # A fresh checkout may not have run Alembic yet; --once must stay a safe
        # probe rather than crashing the acceptance checklist.
        summary["status"] = "skipped"
        summary["reason"] = "schema_not_initialized"
        summary["error"] = str(exc)[:300]
    finally:
        if owned_db:
            await database.dispose()
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ingestion 解析轮询 worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="只扫描并推进一轮后退出（测试/验收用）",
    )
    parser.add_argument("--limit", type=int, default=None, help="单轮最多处理多少任务")
    parser.add_argument(
        "--interval",
        type=float,
        default=5.0,
        help="常驻模式的扫描间隔秒数（默认 5）",
    )
    parser.add_argument(
        "--with-services",
        action="store_true",
        help="启动完整模块注册表（PII scrubber / LLM 网关可用，适合生产 worker）",
    )
    return parser


@dataclass
class WorkerRuntime:
    """Everything one worker process needs for its lifetime.

    ``services`` / ``registry`` are ``None`` in bare mode; the owning code must
    always call :meth:`aclose` so the module registry and the DB engine are shut
    down (and the ingestion pipeline's provider registry released) exactly once.
    """

    database: Database
    config: ConfigRegistry
    pipeline: DocumentPipeline
    services: ServiceRegistry | None = None
    registry: ModuleRegistry | None = None

    async def aclose(self) -> None:
        if self.registry is not None:
            registry, self.registry = self.registry, None
            await registry.shutdown()
        await self.database.dispose()


async def build_worker_runtime(
    *,
    with_services: bool = False,
    settings: Settings | None = None,
) -> WorkerRuntime:
    """Build the DB+pipeline pair, optionally with the full module registry.

    ``with_services=True`` is the production shape: ``ModuleRegistry.startup``
    registers ``DocumentParser``, the platform ``PiiScrubber`` and the
    pending-confirmation queue in the same service registry the API uses, so
    cloud channels are gate-able and failed tasks can enter 待确认. The default
    (``False``) keeps the historical bare pipeline for the acceptance checklist
    and isolated tests.
    """

    active_settings = settings or Settings()
    if not with_services:
        database, config, pipeline = build_runtime(active_settings)
        return WorkerRuntime(database=database, config=config, pipeline=pipeline)

    database = Database(active_settings.database_url)
    config = ConfigRegistry()
    services = ServiceRegistry()
    module_context = ModuleContext(
        settings=active_settings,
        db=database,
        config=config,
        events=EventBus(),
        services=services,
        module_name="worker",
    )
    registry = ModuleRegistry()  # imports model modules -> Base.metadata complete
    if active_settings.env != "prod":
        # Dev/test convenience only; production runs Alembic first.
        await database.create_all()
    try:
        await registry.startup(module_context)
        pipeline = services.get(DocumentParser, requester="ingestion-worker")
    except BaseException:  # noqa: BLE001 - startup failure must not leak the engine
        await registry.shutdown()
        await database.dispose()
        raise
    return WorkerRuntime(
        database=database,
        config=config,
        pipeline=pipeline,
        services=services,
        registry=registry,
    )


async def run_loop(
    limit: int | None,
    interval: float,
    *,
    with_services: bool = False,
    settings: Settings | None = None,
    max_rounds: int | None = None,
) -> dict[str, Any]:
    """Scan on an interval (the resident worker).

    ``max_rounds`` is a test/smoke hook: ``None`` means "until interrupted"
    (the CLI behaviour), a positive int stops after that many rounds and returns
    the last summary.
    """

    runtime = await build_worker_runtime(with_services=with_services, settings=settings)
    summary: dict[str, Any] = {"status": "ok", "round": 0}
    try:
        while max_rounds is None or summary["round"] < max_rounds:
            summary = await run_once(
                pipeline=runtime.pipeline,
                database=runtime.database,
                config=runtime.config,
                limit=limit,
            )
            summary["round"] = summary.get("round", 0) + 1
            print(json.dumps(summary, ensure_ascii=False), flush=True)
            if max_rounds is not None and summary["round"] >= max_rounds:
                break
            await asyncio.sleep(max(0.5, interval))
    finally:
        await runtime.aclose()
    return summary


async def _run_once_with_services(limit: int | None) -> dict[str, Any]:
    """Boot the module registry so platform/tutor services are available.

    This is the production-shaped worker mode: the PII scrubber and LLM gateway
    are resolved through the same service registry the API uses, so enabled
    cloud channels can actually advance. ``run_once`` stays importable/pure for
    tests.
    """

    runtime = await build_worker_runtime(with_services=True)
    try:
        return await run_once(
            pipeline=runtime.pipeline,
            database=runtime.database,
            config=runtime.config,
            limit=limit,
        )
    finally:
        await runtime.aclose()


async def _bootstrap_dev_schema(limit: int | None) -> dict[str, Any]:
    """Dev-only convenience: create the ingestion tables, then scan once.

    Production deployments run Alembic before starting the worker; the bootstrap
    is limited to ``APP_ENV=dev`` so a fresh checkout's acceptance command is not
    just a noisy "schema missing" probe.
    """

    settings = Settings()
    if settings.env == "prod":
        return {
            "status": "skipped",
            "reason": "schema_not_initialized",
            "hint": "生产环境请先执行 alembic upgrade head",
        }
    database, config, pipeline = build_runtime(settings)
    try:
        await database.create_all()
        return await run_once(
            pipeline=pipeline,
            database=database,
            config=config,
            limit=limit,
        )
    finally:
        await database.dispose()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.once:
        if args.with_services:
            summary = asyncio.run(_run_once_with_services(args.limit))
        else:
            summary = asyncio.run(run_once(limit=args.limit))
        if summary.get("status") == "skipped" and summary.get("reason") == "schema_not_initialized":
            summary = asyncio.run(_bootstrap_dev_schema(args.limit))
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    try:
        asyncio.run(
            run_loop(
                args.limit,
                args.interval,
                with_services=args.with_services,
            )
        )
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "WorkerRuntime",
    "build_runtime",
    "build_worker_runtime",
    "main",
    "run_loop",
    "run_once",
]