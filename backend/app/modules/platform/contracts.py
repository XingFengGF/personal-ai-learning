"""Cross-module contracts of the ``platform`` governance module.

Other modules may import **only** this file (never ``models`` / ``service`` /
``api``). It exposes:

* :class:`ScrubResult` / :class:`PiiScrubber` — mandatory pre-egress PII gate
  (project book 12.4 / CONTRACTS §13; DOMAIN_MAP §8.2).
* :class:`PendingConfirmationService` — the two confirmation entry points
  (:mod:`app.modules.platform` 8.7).
* :class:`AuditService` — append-only governance audit trail (7.8 审计三件套).
* :class:`ConfigAdminService` — DB-backed hot update / rollback of the kernel
  :class:`~app.kernel.config.registry.ConfigRegistry` (7.7).
* :class:`ToolCatalog` — registration surface for tool functions that
  :class:`~app.kernel.contracts.config.ToolExecutor` is allowed to run (7.8).
* :class:`EgressPolicy` — the single pre-egress whitelist gate backed by
  ``config.get(space_id, "external_egress")`` (project book 12.4 / CONTRACTS §13).

Everything here is dependency-free apart from the kernel contract types so that
importing ``platform.contracts`` never creates an import cycle.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.kernel.contracts.context import RequestContext

logger = logging.getLogger(__name__)

# Allowed ``pending_confirmations.kind`` values (project book 8.7 + 7.2 L3).
# ``parse_failure`` is owned by ``ingestion``: a terminal parse failure
# (``sla_exceeded`` / ``max_attempts_exceeded`` / ``provider_disabled``) must be
# visible in the user-facing queue instead of silently dead-ending the task.
CONFIRMATION_KINDS: tuple[str, ...] = (
    "question_fix",
    "plan_change",
    "parse_failure",
    "other",
)
PENDING_STATUSES: tuple[str, ...] = (
    "pending",
    "accepted",
    "rejected",
    "expired",
)


@dataclass(frozen=True, slots=True)
class ScrubResult:
    """Outcome of one PII scrub pass. Never contains the mapping itself."""

    text: str
    pii_found: bool
    mapping_count: int


class PiiScrubber(ABC):
    """Replace personal data with stable placeholders before any egress.

    ``restore`` is deliberately best-effort: the persisted table stores only
    salted hashes (12.4 L0 rule), so a placeholder can be restored only in the
    process that produced it. Cross-process restore must go through a user-facing
    export that re-reads the encrypted source data.
    """

    @abstractmethod
    def scrub(self, ctx: RequestContext, text: str) -> ScrubResult:
        """Return placeholder text plus ``pii_found``; never return plaintext mappings."""

    @abstractmethod
    def restore(self, ctx: RequestContext, text: str) -> str:
        """Restore placeholders created in this process back to plaintext."""


class EgressPolicy(ABC):
    """Pre-egress whitelist gate (project book 12.4「外发白名单、默认全关」).

    Every call that leaves the machine must pass it *before* the adapter is
    touched: ``tutor`` for ``chat``/``embed``, ``ingestion`` for an external
    ``provider.submit``. The contract is intentionally tiny — implementations
    read ``external_egress`` from the shared config registry and either return or
    raise :class:`~app.kernel.errors.Forbidden` with
    ``code="egress_not_allowed"``.

    ``channel`` mirrors ``external_egress.allow_list[].channel``
    (``llm_text`` / ``llm_vision`` / ``doc_parse`` / ``embedding``).
    ``purpose`` is the caller-declared intent (tutor: ``TaskType.value``;
    ingestion: the effective parse profile, or ``import``).
    """

    @abstractmethod
    def assert_allowed(
        self,
        ctx: RequestContext,
        *,
        channel: str,
        purpose: str,
    ) -> None:
        """Allow this egress, or raise ``Forbidden(code="egress_not_allowed")``."""


#: Attribute used to carry the process' :class:`EgressPolicy` on the shared
#: ``ConfigRegistry``. ``tutor`` builds ``SqlLLMClient`` and ``ingestion`` builds
#: ``DocumentPipeline`` during *their own* startup — possibly before (and always
#: independently of) ``platform`` startup — so both can only resolve the gate
#: lazily. The one platform-wide singleton they all already hold is the config
#: registry, which therefore doubles as the carrier. ``platform.startup`` binds
#: it and also registers the very same object in ``ctx.services``.
_EGRESS_BINDING_ATTR = "_external_egress_policy"


def bind_egress_policy(config: Any, policy: EgressPolicy) -> None:
    """Attach the active gate to the shared config registry (tolerant no-op)."""

    try:
        setattr(config, _EGRESS_BINDING_ATTR, policy)
    except (AttributeError, TypeError):  # pragma: no cover - 只读代理适配器
        logger.warning(
            "外发白名单无法绑定到 config 适配器 %r：egress 校验将按「未注册」降级",
            type(config).__name__,
        )


def resolve_egress_policy(config: Any) -> EgressPolicy | None:
    """Return the bound gate, or ``None`` when no module registered one.

    ``None`` is only legitimate in isolated unit tests (a pipeline/client built
    without the platform module): callers must log once and *allow*, because a
    missing binding there is "the gate was never wired", not "the operator
    allowed the egress". Production startup always binds it.
    """

    if config is None:
        return None
    policy = getattr(config, _EGRESS_BINDING_ATTR, None)
    return policy if isinstance(policy, EgressPolicy) else None


class PendingConfirmationService(ABC):
    """Queue of user-facing confirmations (8.7 两个入口)."""

    @abstractmethod
    async def create(
        self,
        ctx: RequestContext,
        *,
        kind: str,
        payload: dict[str, Any],
        dedupe_key: str,
    ) -> UUID:
        """Create (or return the existing) confirmation id for ``dedupe_key``."""

    @abstractmethod
    async def resolve(
        self,
        ctx: RequestContext,
        confirmation_id: UUID,
        *,
        accepted: bool,
        note: str | None = None,
    ) -> None:
        """Move a pending confirmation to ``accepted`` / ``rejected``."""


class AuditService(ABC):
    """Append-only audit trail; one row per governance-relevant action."""

    @abstractmethod
    async def log(
        self,
        ctx: RequestContext,
        *,
        action: str,
        target_type: str,
        target_id: str | None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """Persist one audit row scoped to the request's space/user."""


class ToolCatalog(ABC):
    """Registration surface for the functions ``ToolExecutor`` may run.

    Modules register deterministic tool functions here instead of writing
    tables directly; execution still goes through the policy gate.
    """

    @abstractmethod
    def register_tool(
        self,
        name: str,
        fn: Any,
        *,
        description: str = "",
    ) -> None:
        """Register ``fn(ctx, args) -> Any`` (sync or async) under ``name``."""

    @abstractmethod
    def registered_tools(self) -> tuple[str, ...]:
        """Return the sorted names of every registered tool function."""


class ConfigAdminService(ABC):
    """Admin-facing config hot update / rollback (7.7, 1-second TTL safe)."""

    @abstractmethod
    async def effective(self, ctx: RequestContext, section: str) -> dict[str, Any]:
        """Return the section value currently effective for the request space."""

    @abstractmethod
    async def publish(
        self,
        ctx: RequestContext,
        section: str,
        value: dict[str, Any],
        *,
        note: str | None = None,
    ) -> int:
        """Persist + hot-apply ``value``; return the new registry version."""

    @abstractmethod
    async def rollback(self, ctx: RequestContext, version: int) -> int:
        """Restore the state recorded by ``config_versions.version``."""

    @abstractmethod
    async def list_versions(
        self,
        ctx: RequestContext,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List version snapshots visible to the request space."""

    @abstractmethod
    async def backfill(self) -> int:
        """Load active ``config_registry`` rows into the kernel registry."""

    @abstractmethod
    def install_listener(self) -> None:
        """Record every registry version change into ``config_versions``."""