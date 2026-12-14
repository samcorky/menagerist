"""A cache and a throttle around any enrichment source.

Wraps an `EnrichmentProvider` so every source gets the same two behaviours without
knowing about them: a lookup already made is answered from the shared short-lived
store, and a lookup that has to go out is held to the source's rate. The wrapped
source never sees either.

Entries are addressed by a digest of the question, so the person's search text is not
a key anywhere. Only a source's own public reply is stored, never a failure. A store
that cannot be reached does not stop a lookup: the cache is skipped and the rate is
kept in this process instead.
"""

import asyncio
import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

import structlog

from app.modules.enrichment.domain.errors import (
    ProviderBusyError,
    ProviderUnavailableError,
)
from app.modules.enrichment.domain.provider import (
    Candidate,
    EnrichedRecord,
    Localisation,
    ProviderImage,
    RegionalRelease,
    RelatedRecords,
    SourceRecord,
)
from app.modules.enrichment.domain.source_health import MAX_PAUSE, SourceHealth
from app.modules.enrichment.ports.enrichment_provider import ReportsAllowance
from app.shared_kernel.short_lived_store import (
    InMemoryShortLivedStore,
    JsonValue,
    ShortLivedStoreError,
    WindowCount,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Sequence

    from app.modules.enrichment.domain.provider import ProviderInfo, ProviderPolicy
    from app.modules.enrichment.ports.enrichment_provider import EnrichmentProvider
    from app.modules.enrichment.ports.provider_settings import ProviderSettings
    from app.modules.enrichment.ports.source_health_log import SourceHealthLog
    from app.shared_kernel.short_lived_store import ShortLivedStore

logger = structlog.get_logger()

# Bumped when a source's fields are mapped differently or a stored result changes
# shape, so older entries are never read.
CACHE_VERSION: Final = 7
# The longest a lookup waits for the next second before it asks the caller to retry.
MAX_WAIT_SECONDS: Final = 1.5
# How many seconds a lookup may queue for. A screen that searches every kind of a
# source at once sends several together, and a source held to one a second takes them
# one by one.
ADMIT_ATTEMPTS: Final = 4
_ONE_SECOND: Final = timedelta(seconds=1)


def cache_namespace(provider_key: str) -> str:
    """The namespace holding one source's cached lookups."""
    return f"enrichment:{provider_key}"


def _throttle_namespace(provider_key: str) -> str:
    return f"enrichment_throttle:{provider_key}"


class CachedProvider:
    """`EnrichmentProvider` that remembers lookups and keeps to a source's rate."""

    def __init__(
        self,
        provider: EnrichmentProvider,
        store: ShortLivedStore,
        settings: ProviderSettings,
        health: SourceHealthLog,
        *,
        version: str = "",
    ) -> None:
        """Wrap `provider`; `settings` says how long to keep lookups and how fast.

        `health` records the outcome of every call that goes out to the source.
        `version` is the app's: an upgrade can change what a source's records hold, so
        unless the source's settings say otherwise, another version's are not used.
        """
        self._provider = provider
        self._store = store
        self._settings = settings
        self._health = health
        self._version = version
        self._fallback = InMemoryShortLivedStore()
        # Kept here as well as in the log, so a pause holds when the store is down.
        self._paused = SourceHealth()

    @property
    def info(self) -> ProviderInfo:
        """Return the wrapped provider's own description."""
        return self._provider.info

    @property
    def has_api_key(self) -> bool:
        """Whether the wrapped provider has its key."""
        return self._provider.has_api_key

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return the cached answer, or ask the source (within its rate) and keep it."""
        policy = await self._settings.policy(self.info.key)
        subject = " ".join(text.split()).casefold()
        address = self._address(policy, "search", kind, subject, limit, offset)
        hit = await self._remembered(address)
        found = _candidates(hit)
        if found is not None:
            return found
        await self._admit(policy)
        candidates = await self._recorded(
            self._provider.search(kind, text, limit=limit, offset=offset)
        )
        await self._remember(address, [_stored(c) for c in candidates], policy)
        return candidates

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the cached record, or ask the source (within its rate) and keep it."""
        policy = await self._settings.policy(self.info.key)
        address = self._address(policy, "fetch", kind, external_id, None)
        record = _record(await self._remembered(address))
        if record is not None:
            return record
        await self._admit(policy)
        record = await self._recorded(self._provider.fetch(kind, external_id))
        await self._remember(
            address,
            {
                "external_id": record.external_id,
                "kind": record.kind,
                "fields": dict(record.fields),
                "identifiers": list(record.identifiers),
                "image": record.image,
                "releases": [[r.region, r.date, r.platform] for r in record.releases],
                "localisations": [
                    [one.region, one.title, one.image] for one in record.localisations
                ],
            },
            policy,
        )
        return record

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the cached page, or ask the source (within its rate) and keep it."""
        policy = await self._settings.policy(self.info.key)
        address = self._address(policy, "record", kind, external_id, None)
        page = _page(await self._remembered(address))
        if page is not None:
            return page
        await self._admit(policy)
        page = await self._recorded(self._provider.record(kind, external_id))
        await self._remember(
            address,
            {
                "record": _stored(page.record),
                "summary": page.summary,
                "related": [
                    {
                        "key": group.key,
                        "label": group.label,
                        "kind": group.kind,
                        "records": [_stored(r) for r in group.records],
                    }
                    for group in page.related
                ],
            },
            policy,
        )
        return page

    def _address(
        self,
        policy: ProviderPolicy,
        operation: str,
        kind: str,
        subject: str,
        limit: int | None,
        offset: int = 0,
    ) -> str:
        version = self._version if policy.forget_on_upgrade else ""
        return _address(version, operation, kind, subject, limit, offset)

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the cached answer, or ask the source (within its rate) and keep it."""
        policy = await self._settings.policy(self.info.key)
        address = self._address(
            policy, "find", kind, " ".join(sorted(identifiers)), None
        )
        found = _candidates(await self._remembered(address))
        if found is not None:
            return found
        await self._admit(policy)
        candidates = await self._recorded(self._provider.find(kind, identifiers))
        await self._remember(address, [_stored(c) for c in candidates], policy)
        return candidates

    async def image(self, ref: str) -> ProviderImage:
        """Return the picture as the source gives it.

        A picture is neither kept here nor counted against the lookup rate: the
        browser keeps it, and the route that serves it has its own allowance. It is
        also neither held by a pause the source asked for nor the cause of one, since
        a source's pictures are served by another service than its lookups (MusicBrainz
        asking for quiet says nothing about the Cover Art Archive).
        """
        return await self._provider.image(ref)

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the larger picture, passed on as `image` is: never kept or counted."""
        return await self._provider.large_image(ref)

    async def _recorded[T](self, call: Awaitable[T]) -> T:
        """Await a call to the source and record how it went."""
        try:
            result = await call
        except ProviderUnavailableError as exc:
            await self._health.failed(self.info.key, exc.failure)
            await self._pause(exc.retry_after)
            raise
        await self._health.succeeded(self.info.key)
        if isinstance(self._provider, ReportsAllowance):
            await self._pause(self._provider.take_wait())
        return result

    async def _pause(self, seconds: int | None) -> None:
        """Send the source nothing for as long as it asked, within the limit."""
        if seconds is None:
            return
        wait = min(seconds, int(MAX_PAUSE.total_seconds()))
        until = datetime.now(UTC) + timedelta(seconds=wait)
        self._paused = self._paused.paused(until)
        await self._health.paused(self.info.key, until)

    async def _hold(self) -> None:
        """Refuse to send anything while a pause the source asked for stands."""
        now = datetime.now(UTC)
        shared = await self._health.read(self.info.key)
        waits = [h.pause_left(now) for h in (shared, self._paused)]
        if left := max((w for w in waits if w), default=None):
            msg = f"{self.info.label} asked Menagerist to wait before asking again."
            raise ProviderBusyError(msg, retry_after=math.ceil(left.total_seconds()))

    async def _remembered(self, address: str) -> JsonValue:
        try:
            return await self._store.get(cache_namespace(self.info.key), address)
        except ShortLivedStoreError:
            logger.warning("enrichment cache unavailable", provider=self.info.key)
            return None

    async def _remember(
        self, address: str, value: JsonValue, policy: ProviderPolicy
    ) -> None:
        if policy.cache_ttl.total_seconds() <= 0:
            return
        try:
            await self._store.put(
                cache_namespace(self.info.key), address, value, ttl=policy.cache_ttl
            )
        except ShortLivedStoreError:
            logger.warning("enrichment cache unavailable", provider=self.info.key)

    async def _admit(self, policy: ProviderPolicy) -> None:
        """Hold a lookup that has to go out to the source's rate, or say to retry."""
        for attempt in range(ADMIT_ATTEMPTS):
            await self._hold()
            window = await self._hit()
            if window.count <= policy.lookups_per_second:
                return
            wait = window.resets_in.total_seconds()
            if attempt == ADMIT_ATTEMPTS - 1 or wait > MAX_WAIT_SECONDS:
                msg = f"{self.info.label} is being asked as fast as it allows."
                raise ProviderBusyError(msg, retry_after=max(1, math.ceil(wait)))
            await asyncio.sleep(wait)

    async def _hit(self) -> WindowCount:
        namespace = _throttle_namespace(self.info.key)
        try:
            return await self._store.hit(namespace, "lookups", window=_ONE_SECOND)
        except ShortLivedStoreError:
            logger.warning("enrichment rate store unavailable", provider=self.info.key)
            return await self._fallback.hit(namespace, "lookups", window=_ONE_SECOND)


def _address(
    version: str,
    operation: str,
    kind: str,
    subject: str,
    limit: int | None,
    offset: int = 0,
) -> str:
    """A digest of the question, so the text asked is never a key."""
    question = json.dumps(
        [CACHE_VERSION, version, operation, kind, subject, limit, offset]
    )
    return hashlib.sha256(question.encode()).hexdigest()


def _stored(candidate: Candidate) -> JsonValue:
    """A result as it is kept."""
    return {
        "external_id": candidate.external_id,
        "title": candidate.title,
        "details": list(candidate.details),
        "image": candidate.image,
        "url": candidate.url,
        "identifiers": list(candidate.identifiers),
        "link_detail": candidate.link_detail,
    }


def _candidate(entry: JsonValue) -> Candidate | None:
    """Read one stored result, or `None` if it is not what was stored."""
    if not isinstance(entry, dict):
        return None
    external_id, title, details, image = (
        entry.get("external_id"),
        entry.get("title"),
        entry.get("details"),
        entry.get("image"),
    )
    url = entry.get("url")
    link_detail = entry.get("link_detail")
    if (
        not isinstance(external_id, str)
        or not isinstance(title, str)
        or not isinstance(details, list)
        or not (image is None or isinstance(image, str))
        or not (url is None or isinstance(url, str))
    ):
        return None
    lines = tuple(line for line in details if isinstance(line, str))
    if len(lines) != len(details):
        return None
    return Candidate(
        external_id=external_id,
        title=title,
        details=lines,
        image=image,
        url=url,
        identifiers=_strings(entry.get("identifiers")),
        # A result kept before this was stored has none until it is fetched again.
        link_detail=link_detail if isinstance(link_detail, str) else None,
    )


def _candidates(value: JsonValue) -> list[Candidate] | None:
    """Read a stored search, or `None` if it is missing or not what was stored."""
    if not isinstance(value, list):
        return None
    found = [_candidate(entry) for entry in value]
    return None if any(c is None for c in found) else [c for c in found if c]


def _page(value: JsonValue) -> SourceRecord | None:
    """Read a stored record's page, or `None` if missing or not what was stored."""
    if not isinstance(value, dict):
        return None
    record = _candidate(value.get("record"))
    summary = value.get("summary")
    groups = value.get("related")
    if record is None or not (summary is None or isinstance(summary, str)):
        return None
    if not isinstance(groups, list):
        return None
    related: list[RelatedRecords] = []
    for group in groups:
        if not isinstance(group, dict):
            return None
        key, label, kind = group.get("key"), group.get("label"), group.get("kind")
        records = _candidates(group.get("records"))
        if (
            not (
                isinstance(key, str)
                and isinstance(label, str)
                and isinstance(kind, str)
            )
            or records is None
        ):
            return None
        related.append(
            RelatedRecords(key=key, label=label, kind=kind, records=tuple(records))
        )
    return SourceRecord(record=record, summary=summary, related=tuple(related))


def _strings(value: JsonValue) -> tuple[str, ...]:
    """The text entries of a stored list; none for what an older entry lacks."""
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _record(value: JsonValue) -> EnrichedRecord | None:
    """Read a stored record, or `None` if it is missing or not what was stored."""
    if not isinstance(value, dict):
        return None
    external_id, kind, fields = (
        value.get("external_id"),
        value.get("kind"),
        value.get("fields"),
    )
    if not (
        isinstance(external_id, str)
        and isinstance(kind, str)
        and isinstance(fields, dict)
    ):
        return None
    # A record kept before pictures were remembered says nothing about its picture, so
    # it is read again rather than taken to have none.
    if "image" not in value:
        return None
    # A record kept before identifiers were stored has none until it is fetched again.
    shared = value.get("identifiers")
    image = value["image"]
    return EnrichedRecord(
        external_id=external_id,
        kind=kind,
        fields=fields,
        identifiers=_strings(shared),
        image=image if isinstance(image, str) else None,
        releases=tuple(
            RegionalRelease(region=region, date=date, platform=platform)
            for region, date, platform in _triples(value.get("releases"))
            if region and date
        ),
        localisations=tuple(
            Localisation(region=region, title=title, image=picture)
            for region, title, picture in _triples(value.get("localisations"))
            if region
        ),
    )


def _triples(value: JsonValue) -> list[tuple[str | None, ...]]:
    """Each stored row of three, anything that is not a text read as None."""
    rows = value if isinstance(value, list) else []
    return [
        tuple(part if isinstance(part, str) else None for part in row)
        for row in rows
        if isinstance(row, list) and len(row) == 3
    ]
