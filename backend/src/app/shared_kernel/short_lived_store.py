"""A shared store for values that expire: cached replies, counters, last outcomes.

Callers depend on `ShortLivedStore` and never on how it is kept. The Postgres adapter
(`platform/short_lived_store.py`) is correct across workers; `InMemoryShortLivedStore`
serves tests and a single process. Nothing here is a source of truth: an empty store
only means "nothing cached", so a restart or a lost row is always safe. Do not put
secrets or personal data in it.

Each namespace holds one kind of entry: values stored with `put` are read with `get`,
and counters are driven with `hit`. Mixing the two on one key is a mistake.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Protocol

from app.shared_kernel.errors import InfrastructureError

if TYPE_CHECKING:
    from collections.abc import Callable

type JsonValue = (
    bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None
)

MAX_VALUE_BYTES: Final = 64 * 1024
MAX_NAME_LENGTH: Final = 200


class ShortLivedStoreError(InfrastructureError):
    """The store could not be read or written. A caller decides whether to go on."""


@dataclass(frozen=True, kw_only=True)
class WindowCount:
    """Hits on a key in its window so far, and the time the window has left."""

    count: int
    resets_in: timedelta


class ShortLivedStore(Protocol):
    """Values and counters that expire by themselves."""

    async def get(self, namespace: str, key: str) -> JsonValue:
        """Return the live value stored for the key, or `None` when there is none."""
        ...

    async def put(
        self, namespace: str, key: str, value: JsonValue, *, ttl: timedelta
    ) -> None:
        """Store `value` until `ttl` has passed, replacing any earlier value.

        Raises:
            ValueError: If the namespace or key is empty or too long, `ttl` is not
                positive, or the value is larger than `MAX_VALUE_BYTES` as JSON.
        """
        ...

    async def hit(self, namespace: str, key: str, *, window: timedelta) -> WindowCount:
        """Count one use of the key in its current window and return the count.

        `resets_in` is the time the window has left.

        The first hit starts a window of length `window`; hits until it ends add to
        the count, and the next hit after it starts a new window at 1. The count is
        atomic, so concurrent callers never share a number.

        Raises:
            ValueError: If the namespace or key is empty or too long, or `window`
                is not positive.
        """
        ...

    async def delete(self, namespace: str, key: str) -> None:
        """Forget the entry for the key now, whether it is a value or a count."""
        ...

    async def clear(self, namespace: str) -> int:
        """Forget every entry in the namespace now and return how many there were."""
        ...

    async def sweep(self) -> int:
        """Remove every entry that has expired and return how many there were."""
        ...


def check_name(namespace: str, key: str) -> None:
    """Refuse an empty or oversized namespace or key.

    Raises:
        ValueError: If either is empty or longer than `MAX_NAME_LENGTH`.
    """
    for label, name in (("namespace", namespace), ("key", key)):
        if not name or len(name) > MAX_NAME_LENGTH:
            msg = f"A {label} must be 1 to {MAX_NAME_LENGTH} characters."
            raise ValueError(msg)


def check_duration(label: str, duration: timedelta) -> None:
    """Refuse a time to live or window that is not positive.

    Raises:
        ValueError: If `duration` is zero or negative.
    """
    if duration <= timedelta(0):
        msg = f"A {label} must be positive."
        raise ValueError(msg)


def check_value(value: JsonValue) -> None:
    """Refuse a value that is not JSON or is larger than `MAX_VALUE_BYTES`.

    Raises:
        ValueError: If the value cannot be written as JSON or is too large.
    """
    try:
        size = len(json.dumps(value).encode())
    except (TypeError, ValueError) as exc:
        msg = "A stored value must be JSON."
        raise ValueError(msg) from exc
    if size > MAX_VALUE_BYTES:
        msg = f"A stored value must be at most {MAX_VALUE_BYTES} bytes as JSON."
        raise ValueError(msg)


def _copy(value: JsonValue) -> JsonValue:
    """A deep copy through JSON, as a database would hold it."""
    copied: JsonValue = json.loads(json.dumps(value))
    return copied


class InMemoryShortLivedStore:
    """Keeps entries in the process, with a clock a test can move."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._entries: dict[tuple[str, str], tuple[JsonValue, datetime]] = {}

    async def get(self, namespace: str, key: str) -> JsonValue:
        """Return the live value stored for the key, or `None`."""
        entry = self._entries.get((namespace, key))
        if entry is None or entry[1] <= self._clock():
            return None
        return _copy(entry[0])

    async def put(
        self, namespace: str, key: str, value: JsonValue, *, ttl: timedelta
    ) -> None:
        """Store `value` until `ttl` has passed, then sweep what has expired."""
        check_name(namespace, key)
        check_duration("time to live", ttl)
        check_value(value)
        # A copy through JSON, as a database would hold it, so a caller cannot
        # change a stored value by changing the one it passed in.
        stored = _copy(value)
        self._entries[(namespace, key)] = (stored, self._clock() + ttl)
        await self.sweep()

    async def hit(self, namespace: str, key: str, *, window: timedelta) -> WindowCount:
        """Count one use of the key in its current window."""
        check_name(namespace, key)
        check_duration("window", window)
        now = self._clock()
        entry = self._entries.get((namespace, key))
        if entry is not None and entry[1] > now and isinstance(entry[0], int):
            count = entry[0] + 1
            self._entries[(namespace, key)] = (count, entry[1])
            return WindowCount(count=count, resets_in=entry[1] - now)
        self._entries[(namespace, key)] = (1, now + window)
        await self.sweep()
        return WindowCount(count=1, resets_in=window)

    async def delete(self, namespace: str, key: str) -> None:
        """Forget the entry for the key now."""
        self._entries.pop((namespace, key), None)

    async def clear(self, namespace: str) -> int:
        """Forget every entry in the namespace now."""
        gone = [k for k in self._entries if k[0] == namespace]
        for entry_key in gone:
            del self._entries[entry_key]
        return len(gone)

    async def sweep(self) -> int:
        """Remove every entry that has expired."""
        now = self._clock()
        gone = [k for k, (_, expires) in self._entries.items() if expires <= now]
        for entry_key in gone:
            del self._entries[entry_key]
        return len(gone)
