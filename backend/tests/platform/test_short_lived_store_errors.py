"""A database that cannot be reached is one error a caller can choose to ride out."""

from datetime import timedelta
from typing import TYPE_CHECKING, Any, NoReturn, cast

import pytest
from sqlalchemy.exc import OperationalError

from app.platform.short_lived_store import PostgresShortLivedStore
from app.shared_kernel.short_lived_store import ShortLivedStoreError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.ext.asyncio import async_sessionmaker


class _Down:
    """A session factory whose database is not there."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def __call__(self) -> NoReturn:
        raise self._error

    def begin(self) -> NoReturn:
        raise self._error


def _store(error: Exception) -> PostgresShortLivedStore:
    return PostgresShortLivedStore(cast("async_sessionmaker[Any]", _Down(error)))


_HOUR = timedelta(hours=1)
_OPERATIONS: list[Callable[[PostgresShortLivedStore], Awaitable[object]]] = [
    lambda s: s.get("n", "k"),
    lambda s: s.put("n", "k", 1, ttl=_HOUR),
    lambda s: s.hit("n", "k", window=_HOUR),
    lambda s: s.delete("n", "k"),
    lambda s: s.clear("n"),
    lambda s: s.sweep(),
]


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize(
    "error",
    [OperationalError("select", {}, Exception("down")), ConnectionRefusedError()],
    ids=["database-error", "connection-refused"],
)
async def test_every_operation_reports_an_unreachable_database(
    operation: Callable[[PostgresShortLivedStore], Awaitable[object]],
    error: Exception,
) -> None:
    """The caller sees `ShortLivedStoreError`, never a driver's own error."""
    with pytest.raises(ShortLivedStoreError):
        await operation(_store(error))


async def test_a_mistake_in_the_arguments_is_not_hidden() -> None:
    """Only an unreachable database is reported as such; bad input still raises."""
    with pytest.raises(ValueError, match="positive"):
        await _store(ConnectionRefusedError()).put("n", "k", 1, ttl=timedelta(0))
