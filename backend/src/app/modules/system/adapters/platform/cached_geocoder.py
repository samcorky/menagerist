"""A cache and a throttle around a `Geocoder`.

The same question is not sent twice in a day, and no more than one lookup a second
leaves the server, whoever is asking, as the public services require. Entries are
addressed by a digest, so what somebody typed is not a key anywhere.
"""

import asyncio
import hashlib
import json
from datetime import timedelta
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.system.domain.places import AddressLookupBusyError, PlaceMatch
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    JsonValue,
    ShortLivedStoreError,
    WindowCount,
)

if TYPE_CHECKING:
    from app.modules.system.ports.geocoder import Geocoder
    from app.shared_kernel.short_lived_store import ShortLivedStore

logger = structlog.get_logger()

_CACHE: Final = "geocoding"
_THROTTLE: Final = "geocoding_throttle"
_KEEP_FOR: Final = timedelta(days=1)
_ONE_SECOND: Final = timedelta(seconds=1)
# How many seconds a lookup may queue for before the person is asked to retry.
_ATTEMPTS: Final = 3


class CachedGeocoder:
    """`Geocoder` that remembers answers and keeps to one lookup a second."""

    def __init__(
        self, geocoder: Geocoder, store: ShortLivedStore, *, source: str
    ) -> None:
        """Wrap `geocoder`; `source` names it, so changing service changes answers."""
        self._geocoder = geocoder
        self._store = store
        self._source = source
        self._throttle = LookupThrottle(store)

    async def search(self, text: str) -> list[PlaceMatch]:
        """Return the cached answer, or ask the service and keep it."""
        address = self._address("search", " ".join(text.split()).casefold())
        found = _matches(await self._remembered(address))
        if found is None:
            await self._throttle.admit()
            found = await self._geocoder.search(text)
            await self._remember(address, found)
        return found

    async def reverse(self, lat: float, lon: float) -> PlaceMatch | None:
        """Return the cached answer, or ask the service and keep it."""
        address = self._address("reverse", f"{lat},{lon}")
        found = _matches(await self._remembered(address))
        if found is None:
            await self._throttle.admit()
            match = await self._geocoder.reverse(lat, lon)
            found = [] if match is None else [match]
            await self._remember(address, found)
        return found[0] if found else None

    def _address(self, operation: str, subject: str) -> str:
        question = json.dumps([self._source, operation, subject])
        return hashlib.sha256(question.encode()).hexdigest()

    async def _remembered(self, address: str) -> JsonValue:
        try:
            return await self._store.get(_CACHE, address)
        except ShortLivedStoreError:
            logger.warning("address lookup cache unavailable")
            return None

    async def _remember(self, address: str, found: list[PlaceMatch]) -> None:
        value: JsonValue = [
            [m.lat, m.lon, m.label, m.country, m.region, m.city] for m in found
        ]
        try:
            await self._store.put(_CACHE, address, value, ttl=_KEEP_FOR)
        except ShortLivedStoreError:
            logger.warning("address lookup cache unavailable")


class LookupThrottle:
    """One lookup a second, shared by every service and everyone asking."""

    def __init__(self, store: ShortLivedStore) -> None:
        self._store = store
        self._fallback = InMemoryShortLivedStore()

    async def admit(self) -> None:
        """Wait for a turn.

        Raises:
            AddressLookupBusyError: If too many are already queued.
        """
        for attempt in range(_ATTEMPTS):
            window = await self._hit()
            if window.count <= 1:
                return
            if attempt < _ATTEMPTS - 1:
                await asyncio.sleep(window.resets_in.total_seconds())
        msg = "Too many address lookups at once. Try again in a moment."
        raise AddressLookupBusyError(msg, retry_after=1)

    async def _hit(self) -> WindowCount:
        try:
            return await self._store.hit(_THROTTLE, "lookups", window=_ONE_SECOND)
        except ShortLivedStoreError:
            logger.warning("address lookup rate store unavailable")
            return await self._fallback.hit(_THROTTLE, "lookups", window=_ONE_SECOND)


def _matches(value: JsonValue) -> list[PlaceMatch] | None:
    """Read a stored answer, or None if there is none or it is not what was stored."""
    if not isinstance(value, list):
        return None
    found: list[PlaceMatch] = []
    for entry in value:
        match entry:
            case [
                float() | int() as lat,
                float() | int() as lon,
                str() as label,
                str() | None as country,
                str() | None as region,
                str() | None as city,
            ]:
                found.append(
                    PlaceMatch(
                        lat=lat,
                        lon=lon,
                        label=label,
                        country=country,
                        region=region,
                        city=city,
                    )
                )
            case _:
                return None
    return found
