"""Example table proving the mixins and JSONB adapter work.

It intentionally contains no business logic; later modules replace it with real
tables. Importing this module registers the table on ``Base.metadata``.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import (
    Base,
    SchemaVersionMixin,
    SpaceScopedMixin,
    TimestampMixin,
)
from app.kernel.db.types import JSONB


class ExampleNote(Base, TimestampMixin, SchemaVersionMixin, SpaceScopedMixin):
    __tablename__ = "example_notes"

    note_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    content: Mapped[str] = mapped_column(String(500), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)