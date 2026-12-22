import asyncio
import socket
from functools import lru_cache
from typing import TYPE_CHECKING

from sqlalchemy.exc import (
    InterfaceError,
    OperationalError,
    TimeoutError as PoolTimeoutError,
)
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.platform.config import get_database_settings

if TYPE_CHECKING:
    from collections.abc import Awaitable

# Errors that mean the database is unreachable, or too busy to give a connection,
# rather than the code being wrong. `PoolTimeoutError` is a request that waited for a
# pooled connection and gave up: an overload to answer with "try again", not a fault.
DATABASE_OUTAGE_ERRORS = (
    InterfaceError,
    OperationalError,
    ConnectionError,
    socket.gaierror,
    PoolTimeoutError,
)

# The readiness probes have a connection of their own, so a pool that is full of
# requests cannot make them wait: they report on the database, not on the load.
_PROBE_POOL_TIMEOUT = 5


class Base(DeclarativeBase):
    """Shared declarative base every module's persistence models register on."""


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    """Return the process-wide async database engine."""
    settings = get_database_settings()
    return create_async_engine(
        str(settings.url),
        pool_size=settings.pool_size,
        max_overflow=settings.max_overflow,
    )


@lru_cache(maxsize=1)
def get_probe_engine() -> AsyncEngine:
    """Return the engine for readiness probes: one connection, never shared.

    Kept apart from `get_engine` so that a pool every request has checked out still
    leaves the probes a connection to ask the database with. It costs one connection
    per process more than `connections_per_process`.
    """
    return create_async_engine(
        str(get_database_settings().url),
        pool_size=1,
        max_overflow=0,
        pool_timeout=_PROBE_POOL_TIMEOUT,
    )


@lru_cache(maxsize=1)
def get_probe_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the session factory the readiness checks read the database with."""
    return async_sessionmaker(get_probe_engine(), expire_on_commit=False)


@lru_cache(maxsize=1)
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the process-wide session factory each unit of work is built from."""
    return async_sessionmaker(get_engine(), expire_on_commit=False)


def run_async[T](awaitable: Awaitable[T]) -> T:
    """Run `awaitable` on a fresh event loop, then release the pooled connections.

    The engine is cached for the process, but `asyncio.run` closes its loop on
    return, and a pooled asyncpg connection cannot outlive the loop that opened it.
    Disposing the engine here lets a long-lived process, such as the interactive
    shell, run several commands in turn. The engine is rebuilt lazily on next use.
    """

    async def run() -> T:
        try:
            return await awaitable
        finally:
            if get_engine.cache_info().currsize:
                await get_engine().dispose()
            if get_probe_engine.cache_info().currsize:
                await get_probe_engine().dispose()

    return asyncio.run(run())
