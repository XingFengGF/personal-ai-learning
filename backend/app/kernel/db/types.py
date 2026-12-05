"""Dialect-neutral column types."""

from sqlalchemy import JSON, Uuid
from sqlalchemy.dialects import postgresql

# SQLite stores JSON text; PostgreSQL uses the native JSONB type.
JSONB = JSON().with_variant(postgresql.JSONB(), "postgresql")

# SQLAlchemy 2.0's Uuid type round-trips ``uuid.UUID`` objects across dialects.
UUIDType = Uuid
# Alias for models that want ``from app.kernel.db.types import UUID``.
UUID = Uuid

__all__ = ["JSONB", "UUID", "UUIDType"]