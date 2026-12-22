"""The readiness probes have a connection of their own, apart from the request pool."""

import pytest
import sqlalchemy
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.pool import QueuePool

from app.platform.database import (
    DATABASE_OUTAGE_ERRORS,
    get_engine,
    get_probe_engine,
    get_probe_session_factory,
)


def test_the_probe_engine_is_apart_from_the_request_pool() -> None:
    """One connection, never borrowed from the pool the requests wait on."""
    probe = get_probe_engine()

    assert probe is not get_engine()
    assert isinstance(probe.pool, QueuePool)
    assert probe.pool.size() == 1
    assert probe.pool._max_overflow == 0
    assert probe.pool.timeout() == 5


def test_probe_sessions_are_made_on_the_probe_engine() -> None:
    """The factory the readiness checks use is bound to that engine."""
    assert get_probe_session_factory().kw["bind"] is get_probe_engine()


def test_waiting_for_a_pooled_connection_is_an_outage_not_a_fault() -> None:
    """A pool timeout is answered with 503, like a lost database."""
    assert PoolTimeoutError in DATABASE_OUTAGE_ERRORS


@pytest.mark.integration
async def test_a_probe_reaches_the_database(postgres_url: str) -> None:
    """The probe engine connects to the same database as the application."""
    del postgres_url
    async with get_probe_session_factory()() as session:
        assert await session.scalar(sqlalchemy.text("SELECT 1")) == 1
