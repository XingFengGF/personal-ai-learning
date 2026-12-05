"""Async SQLAlchemy engine/session wrapper."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool, StaticPool

from app.kernel.db.base import Base

logger = logging.getLogger(__name__)


class Database:
    """Owns one async engine and exposes short-lived sessions."""

    def __init__(self, url: str, *, echo: bool = False) -> None:
        self.url = url
        kwargs: dict[str, object] = {"echo": echo, "future": True}
        if url.startswith("sqlite+aiosqlite"):
            kwargs["poolclass"] = (
                StaticPool
                if ":memory:" in url or url.rstrip("/") == "sqlite+aiosqlite:"
                else NullPool
            )
            kwargs["connect_args"] = {"check_same_thread": False}
        else:
            kwargs["pool_pre_ping"] = True
        self.engine: AsyncEngine = create_async_engine(url, **kwargs)
        self._session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Yield a session, commit on success and roll back on exception."""

        session = self._session_factory()
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
        finally:
            await session.close()

    async def create_all(self, metadata: MetaData | None = None) -> None:
        """Create tables (tests/dev only; production uses Alembic)."""

        async with self.engine.begin() as connection:
            await connection.run_sync((metadata or Base.metadata).create_all)

    async def drop_all(self, metadata: MetaData | None = None) -> None:
        """Drop tables (tests only)."""

        async with self.engine.begin() as connection:
            await connection.run_sync((metadata or Base.metadata).drop_all)

    async def ping(self) -> bool:
        """Return ``True`` when a trivial query succeeds."""

        try:
            async with self.engine.connect() as connection:
                result = await connection.execute(text("SELECT 1"))
                return result.scalar_one() == 1
        except Exception:  # noqa: BLE001 - health endpoint turns this into degraded
            logger.warning("数据库 ping 失败", exc_info=True)
            return False

    async def dispose(self) -> None:
        """Release the connection pool."""

        await self.engine.dispose()