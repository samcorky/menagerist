"""The Postgres short-lived store: one unlogged table, correct across workers.

The table is `UNLOGGED`, so writes skip the write-ahead log and a crash empties it,
which is safe because nothing in it is a source of truth. Every operation is one
statement in its own short transaction, so it never joins (or is rolled back with)
the request that called it. Times come from the database's clock, so several
workers agree on what has expired.
"""

from datetime import datetime  # noqa: TC003  (the mapper reads `Mapped[datetime]`)
from functools import lru_cache, wraps
from typing import TYPE_CHECKING, Any, Final, cast

from sqlalchemy import (
    DateTime,
    Index,
    Integer,
    String,
    case,
    cast as sql_cast,
    delete,
    func,
    literal_column,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base, get_session_factory
from app.shared_kernel.short_lived_store import (
    MAX_NAME_LENGTH,
    JsonValue,
    ShortLivedStoreError,
    WindowCount,
    check_duration,
    check_name,
    check_value,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from datetime import timedelta

    from sqlalchemy import CursorResult
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# `clock_timestamp()`, not `now()`: `now()` is frozen at the start of a transaction.
_NOW: Final = func.clock_timestamp()


def _unavailable[**P, R](
    method: Callable[P, Coroutine[Any, Any, R]],
) -> Callable[P, Coroutine[Any, Any, R]]:
    """Report a database that cannot be reached as `ShortLivedStoreError`."""

    @wraps(method)
    async def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await method(*args, **kwargs)
        except (SQLAlchemyError, OSError) as exc:
            msg = "The short-lived store could not be reached."
            raise ShortLivedStoreError(msg) from exc

    return guarded


class ShortLivedEntryModel(Base):
    """One value or counter, by namespace and key, until it expires."""

    __tablename__ = "short_lived_entries"
    __table_args__ = (
        Index("ix_short_lived_entries_expires_at", "expires_at"),
        {"prefixes": ["UNLOGGED"]},
    )

    namespace: Mapped[str] = mapped_column(String(MAX_NAME_LENGTH), primary_key=True)
    key: Mapped[str] = mapped_column(String(MAX_NAME_LENGTH), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PostgresShortLivedStore:
    """`ShortLivedStore` over `short_lived_entries`."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    @_unavailable
    async def get(self, namespace: str, key: str) -> JsonValue:
        """Return the live value stored for the key, or `None`."""
        statement = select(ShortLivedEntryModel.value).where(
            ShortLivedEntryModel.namespace == namespace,
            ShortLivedEntryModel.key == key,
            ShortLivedEntryModel.expires_at > _NOW,
        )
        async with self._sessions() as session:
            return cast("JsonValue", await session.scalar(statement))

    @_unavailable
    async def put(
        self, namespace: str, key: str, value: JsonValue, *, ttl: timedelta
    ) -> None:
        """Upsert the value, then sweep what has expired."""
        check_name(namespace, key)
        check_duration("time to live", ttl)
        check_value(value)
        statement = insert(ShortLivedEntryModel).values(
            namespace=namespace, key=key, value=value, expires_at=_NOW + ttl
        )
        statement = statement.on_conflict_do_update(
            index_elements=["namespace", "key"],
            set_={
                "value": statement.excluded.value,
                "expires_at": statement.excluded.expires_at,
            },
        )
        async with self._sessions.begin() as session:
            await session.execute(statement)
            await self._sweep(session)

    @_unavailable
    async def hit(self, namespace: str, key: str, *, window: timedelta) -> WindowCount:
        """Count one use in one statement, so callers never share a count."""
        check_name(namespace, key)
        check_duration("window", window)
        table = ShortLivedEntryModel
        ended = table.expires_at <= _NOW
        one = func.to_jsonb(literal_column("1"))
        insertion = insert(table).values(
            namespace=namespace, key=key, value=one, expires_at=_NOW + window
        )
        statement = insertion.on_conflict_do_update(
            index_elements=["namespace", "key"],
            set_={
                "value": case(
                    (ended, one),
                    else_=func.to_jsonb(sql_cast(table.value, Integer) + 1),
                ),
                "expires_at": case((ended, _NOW + window), else_=table.expires_at),
            },
        ).returning(sql_cast(table.value, Integer), table.expires_at - _NOW)
        async with self._sessions.begin() as session:
            count, resets_in = (await session.execute(statement)).one()
            if count == 1:
                await self._sweep(session)
        return WindowCount(count=int(count), resets_in=cast("timedelta", resets_in))

    @_unavailable
    async def delete(self, namespace: str, key: str) -> None:
        """Forget the entry for the key now."""
        statement = delete(ShortLivedEntryModel).where(
            ShortLivedEntryModel.namespace == namespace,
            ShortLivedEntryModel.key == key,
        )
        async with self._sessions.begin() as session:
            await session.execute(statement)

    @_unavailable
    async def clear(self, namespace: str) -> int:
        """Forget every entry in the namespace now."""
        statement = delete(ShortLivedEntryModel).where(
            ShortLivedEntryModel.namespace == namespace
        )
        async with self._sessions.begin() as session:
            result = await session.execute(statement)
        return cast("CursorResult[Any]", result).rowcount

    @_unavailable
    async def sweep(self) -> int:
        """Remove every entry that has expired."""
        async with self._sessions.begin() as session:
            return await self._sweep(session)

    @staticmethod
    async def _sweep(session: AsyncSession) -> int:
        result = await session.execute(
            delete(ShortLivedEntryModel).where(ShortLivedEntryModel.expires_at <= _NOW)
        )
        return cast("CursorResult[Any]", result).rowcount


@lru_cache(maxsize=1)
def get_short_lived_store() -> PostgresShortLivedStore:
    """Return the process-wide store, kept in the application database."""
    return PostgresShortLivedStore(get_session_factory())
