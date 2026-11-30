"""Async database engine / session helpers.

The engine is built lazily from ``settings.database_url`` so importing this
module never opens a connection.  :func:`init_db` creates every table, and
:func:`get_session` is the async context manager used by the API and worker.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from ..config import get_settings
from ..models import Base

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_initialized = False
_init_lock = asyncio.Lock()


def get_engine() -> AsyncEngine:
    """Return the process-wide async engine, creating it on first use."""
    global _engine, _session_factory
    if _engine is None:
        url = get_settings().database_url
        kwargs: dict[str, object] = {}
        is_sqlite = url.startswith("sqlite")
        if is_sqlite:
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
            if ":memory:" in url:
                # A single shared connection keeps in-memory databases usable
                # across the successive sessions opened by request handlers.
                kwargs["poolclass"] = StaticPool
        engine = create_async_engine(url, **kwargs)
        if is_sqlite:
            # Two processes (API + worker) share one SQLite file: WAL and a
            # busy timeout prevent "database is locked"; FK pragma activates
            # the declared ON DELETE cascades.
            @event.listens_for(engine.sync_engine, "connect")
            def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
                cursor = dbapi_connection.cursor()
                try:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA busy_timeout=30000")
                    cursor.execute("PRAGMA foreign_keys=ON")
                finally:
                    cursor.close()

        _engine = engine
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Return the session factory bound to :func:`get_engine`."""
    get_engine()
    assert _session_factory is not None
    return _session_factory


async def init_db() -> None:
    """Create all ORM tables if they do not exist yet."""
    async with get_engine().begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def ensure_db() -> None:
    """Run :func:`init_db` once per engine lifetime.

    Called from lifespan *and* from :func:`get_session` so the schema exists
    even when a client is created without running the ASGI lifespan.
    """
    global _initialized
    if _initialized:
        return
    async with _init_lock:
        if not _initialized:
            await init_db()
            _initialized = True


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield an :class:`AsyncSession`; callers own commit / rollback.

    On an uncaught exception the transaction is rolled back before the
    session is closed.  A clean exit leaves the caller's commits intact.
    """
    await ensure_db()
    async with get_sessionmaker()() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def close_engine() -> None:
    """Dispose the engine and forget initialization state (mostly for tests)."""
    global _engine, _session_factory, _initialized
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
    _initialized = False
