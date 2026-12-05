"""Tables owned by ``platform`` (DOMAIN_MAP §8.3).

Importing this module registers every table on ``Base.metadata``; ``module.py``
imports it at the top for exactly that reason.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base, SchemaVersionMixin, TimestampMixin
from app.kernel.db.types import JSONB


class ConfigEntry(Base, TimestampMixin, SchemaVersionMixin):
    """Active configuration row: ``(scope, space_id, section)`` is unique."""

    __tablename__ = "config_registry"
    __table_args__ = (
        UniqueConstraint(
            "scope",
            "space_id",
            "section",
            name="uq_config_registry_scope_space_section",
        ),
        Index("ix_config_registry_scope_active", "scope", "is_active"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="global")
    space_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    section: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ConfigEntry {self.scope}:{self.space_id}:{self.section}>"


class ConfigVersion(Base):
    """Immutable before/after snapshot used for rollback (7.7)."""

    __tablename__ = "config_versions"
    __table_args__ = (
        Index("ix_config_versions_section_space", "section", "scope", "space_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    # Monotonic per-deployment sequence, assigned by ConfigService (SQLite cannot
    # autoincrement a non-primary-key column).
    version: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    section: Mapped[str] = mapped_column(String(100), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="global")
    space_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    before: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    after: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    change_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PendingConfirmation(Base):
    """User confirmation queue entry (8.7 两个入口 + 防堆积)."""

    __tablename__ = "pending_confirmations"
    __table_args__ = (
        UniqueConstraint(
            "space_id",
            "user_id",
            "kind",
            "dedupe_key",
            name="uq_pending_confirmations_dedupe",
        ),
        Index(
            "ix_pending_confirmations_lookup",
            "space_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    space_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    resolved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    resolution_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AgentTask(Base):
    """One gated tool invocation + audit triple (7.8, CONTRACTS §8).

    V1 stores a de-identifiable ``prompt_redacted`` / ``response_redacted`` pair on
    purpose: project book 15 keeps the redacted prompt/response pair for later
    offline use, which is why the redaction happens before the insert.
    """

    __tablename__ = "agent_tasks"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_agent_tasks_idempotency_key"),
        Index("ix_agent_tasks_space_created", "space_id", "created_at"),
        Index("ix_agent_tasks_tool_created", "tool_name", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    space_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    agent_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    workflow_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    node_id: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    intent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    input_redacted: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )
    output_redacted: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )
    prompt_redacted: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_redacted: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[Any] = mapped_column(JSONB, nullable=True)
    state_snapshot_before: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
    )
    state_snapshot_after: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
    )
    approval_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_ticket_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    rollback_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    config_version_snapshot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_credits: Mapped[float | None] = mapped_column(Numeric(10, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class AuditLog(Base):
    """Governance audit trail; append only."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_space_created", "space_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    space_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    target_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class GrowthSnapshot(Base):
    """Account-level growth rollup (12.3 防呆字段; V1 建表, 阶段 3 填充)."""

    __tablename__ = "growth_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "period_type",
            "period_start",
            name="uq_growth_snapshots_period",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class StrategyExperiment(Base):
    """V3 placeholder table (12.3 / 2787); V1 only creates it."""

    __tablename__ = "strategy_experiments"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    space_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PiiMapping(Base):
    """Hashed mapping record; plaintext is never persisted (12.4 L0 rule)."""

    __tablename__ = "pii_mappings"
    __table_args__ = (
        UniqueConstraint(
            "space_id",
            "entity_hash",
            "placeholder",
            name="uq_pii_mappings_entity_placeholder",
        ),
        Index("ix_pii_mappings_space_placeholder", "space_id", "placeholder"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    space_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    entity_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    placeholder: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ToolPolicyRow(Base, TimestampMixin):
    """DB mirror of :class:`app.kernel.contracts.config.ToolPolicy`.

    ``space_id IS NULL`` is the global default; a non-null row overrides it for
    one space (7.8 两个部分唯一索引语义, expressed as one unique constraint plus
    a service-level NULL check because SQLite/PostgreSQL treat NULLs differently).
    """

    __tablename__ = "tool_policies"
    __table_args__ = (
        UniqueConstraint(
            "tool_name",
            "space_id",
            name="uq_tool_policies_tool_space",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    space_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    allowed_roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    requires_approval: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )
    budget_max_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    budget_max_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_key_template: Mapped[str] = mapped_column(
        String(300),
        nullable=False,
        default="{workflow_id}:{node_id}:{tool_name}:{deterministic_target_id}",
    )
    sandbox_required: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    external_api: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_cost_per_call: Mapped[float | None] = mapped_column(Float, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)