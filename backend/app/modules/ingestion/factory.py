"""Factories shared by the module startup, API fallback path and the worker."""

from __future__ import annotations

from typing import Any

from app.kernel.config.registry import ConfigRegistry
from app.kernel.contracts.llm import LLMClient
from app.kernel.db.database import Database
from app.kernel.context import ServiceRegistry
from app.modules.ingestion.pipeline import DocumentPipeline
from app.modules.ingestion.retrieval import HybridRetrievalService, RetrievalCache


def build_pipeline(
    db: Database,
    config: ConfigRegistry,
    *,
    services: ServiceRegistry | None = None,
    scrubber: Any | None = None,
    provider_overrides: dict[str, Any] | None = None,
    provider_registry: Any | None = None,
    clock: Any | None = None,
    storage: Any | None = None,
    confirmation_resolver: Any | None = None,
) -> DocumentPipeline:
    """Build a pipeline bound to the current process' services.

    Both the PII scrubber and the pending-confirmation queue are resolved
    lazily: ``platform`` may register its services after ``ingestion`` starts
    (ingestion only declares the dependency, it never imports platform
    internals). Tests may inject ``storage`` (an ``ObjectStorage``) so uploads
    never touch ``/opt``.
    """

    scrubber_resolver = None
    if scrubber is None and services is not None:
        scrubber_resolver = lambda: _resolve_pii_scrubber(services)
    return DocumentPipeline(
        db,
        config,
        provider_registry=provider_registry,
        provider_overrides=provider_overrides,
        scrubber=scrubber,
        scrubber_resolver=scrubber_resolver,
        llm_resolver=_llm_resolver(services),
        clock=clock,
        storage=storage,
        confirmation_resolver=confirmation_resolver
        or _confirmation_resolver(services),
    )


def build_retrieval(
    db: Database,
    config: ConfigRegistry,
    *,
    services: ServiceRegistry | None = None,
    cache: RetrievalCache | None = None,
    clock: Any | None = None,
) -> HybridRetrievalService:
    return HybridRetrievalService(
        db,
        config,
        llm_resolver=_llm_resolver(services),
        clock=clock,
        cache=cache,
    )


def _resolve_pii_scrubber(services: ServiceRegistry) -> Any | None:
    try:
        from app.modules.platform.contracts import PiiScrubber
    except ImportError:  # isolated unit run without the platform module
        return None
    if not services.has(PiiScrubber):
        return None
    return services.get(PiiScrubber, requester="ingestion")


def _confirmation_resolver(services: ServiceRegistry | None) -> Any | None:
    """Resolve the platform confirmation queue lazily (P0-12).

    Returning ``None`` lets the pipeline degrade to a logged warning instead of
    failing a parse because the queue is not wired in an isolated run.
    """

    if services is None:
        return None

    def resolve() -> Any | None:
        try:
            from app.modules.platform.contracts import PendingConfirmationService
        except ImportError:  # isolated unit run without the platform module
            return None
        if not services.has(PendingConfirmationService):
            return None
        return services.get(PendingConfirmationService, requester="ingestion")

    return resolve


def _llm_resolver(services: ServiceRegistry | None) -> Any | None:
    if services is None:
        return None

    def resolve() -> LLMClient | None:
        if not services.has(LLMClient):
            return None
        return services.get(LLMClient, requester="ingestion")

    return resolve