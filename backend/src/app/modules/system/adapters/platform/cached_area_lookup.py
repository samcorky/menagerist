"""A cache and a throttle around an `AreaLookup`.

The public service requires both: the same name is not asked twice in a day, and no
more than one lookup a second leaves the server, counted with address lookups.
"""

import hashlib
import json
from datetime import timedelta
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.system.adapters.platform.cached_geocoder import LookupThrottle
from app.modules.system.domain.places import AreaMatch
from app.shared_kernel.short_lived_store import JsonValue, ShortLivedStoreError

if TYPE_CHECKING:
    from app.modules.system.ports.area_lookup import AreaLookup
    from app.shared_kernel.short_lived_store import ShortLivedStore

logger = structlog.get_logger()

_CACHE: Final = "area_lookup_polygons"
_KEEP_FOR: Final = timedelta(days=1)


class CachedAreaLookup:
    """`AreaLookup` that remembers answers and keeps to one lookup a second."""

    def __init__(
        self, lookup: AreaLookup, store: ShortLivedStore, *, source: str
    ) -> None:
        """Wrap `lookup`; `source` names it, so changing service changes answers."""
        self._lookup = lookup
        self._store = store
        self._source = source
        self._throttle = LookupThrottle(store)

    async def search(self, text: str) -> list[AreaMatch]:
        """Return the cached answer, or ask the service and keep it."""
        question = json.dumps([self._source, " ".join(text.split()).casefold()])
        address = hashlib.sha256(question.encode()).hexdigest()
        found = _matches(await self._remembered(address))
        if found is None:
            await self._throttle.admit()
            found = await self._lookup.search(text)
            await self._remember(address, found)
        return found

    async def _remembered(self, address: str) -> JsonValue:
        try:
            return await self._store.get(_CACHE, address)
        except ShortLivedStoreError:
            logger.warning("area lookup cache unavailable")
            return None

    async def _remember(self, address: str, found: list[AreaMatch]) -> None:
        value: JsonValue = [
            [
                m.label,
                [
                    [[list(corner) for corner in ring] for ring in polygon]
                    for polygon in m.outline
                ],
            ]
            for m in found
        ]
        try:
            await self._store.put(_CACHE, address, value, ttl=_KEEP_FOR)
        except ShortLivedStoreError:
            logger.warning("area lookup cache unavailable")


def _matches(value: JsonValue) -> list[AreaMatch] | None:
    """Read a stored answer, or None if there is none or it is not what was stored."""
    if not isinstance(value, list):
        return None
    found: list[AreaMatch] = []
    for entry in value:
        match entry:
            case [str() as label, list() as polygons]:
                outline = tuple(
                    tuple(
                        tuple((float(lon), float(lat)) for lon, lat in ring)
                        for ring in polygon
                    )
                    for polygon in polygons
                )
                found.append(AreaMatch(label=label, outline=outline))
            case _:
                return None
    return found
