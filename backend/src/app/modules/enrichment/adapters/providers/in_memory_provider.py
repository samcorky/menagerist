from typing import TYPE_CHECKING, Any

from app.modules.enrichment.domain.errors import UnknownRecordKindError
from app.modules.enrichment.domain.provider import (
    Candidate,
    EnrichedRecord,
    ProviderImage,
    ProviderInfo,
    RegionalRelease,
    RelatedRecords,
    SourceRecord,
)
from app.shared_kernel.errors import NotFoundError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


class InMemoryEnrichmentProvider:
    """A provider over a few records held in memory, for tests and local runs.

    `records` maps a kind to `{external_id: (title, fields)}`. Search matches the title
    ignoring case, and reports how often it was asked so a test can see whether a
    provider that was off was ever called.
    """

    def __init__(
        self,
        info: ProviderInfo,
        records: Mapping[str, Mapping[str, tuple[str, Mapping[str, Any]]]],
        *,
        has_api_key: bool = False,
    ) -> None:
        """Initialise with what the provider is, and its records by kind."""
        self._info = info
        self._has_api_key = has_api_key
        self._records = records
        self.images: dict[str, ProviderImage] = {}
        self.large_images: dict[str, ProviderImage] = {}
        # The address of a record's own page, by id, for the records that have one.
        self.urls: dict[str, str] = {}
        # The ids other sources share, by record id, for the records that have them.
        self.identifiers: dict[str, tuple[str, ...]] = {}
        # What differs by region, by record id.
        self.releases: dict[str, tuple[RegionalRelease, ...]] = {}
        # A record's page: its summary and the groups linked to it, by record id.
        self.summaries: dict[str, str] = {}
        self.related: dict[str, tuple[RelatedRecords, ...]] = {}
        self.calls = 0

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        return self._info

    @property
    def has_api_key(self) -> bool:
        """Whether a key is set, as the test says."""
        return self._has_api_key

    def _kind(self, kind: str) -> Mapping[str, tuple[str, Mapping[str, Any]]]:
        if self._info.kind(kind) is None:
            msg = f"'{self._info.label}' does not search '{kind}'."
            raise UnknownRecordKindError(msg)
        return self._records.get(kind, {})

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` records of `kind` whose title contains `text`."""
        self.calls += 1
        needle = text.casefold()
        found = [
            Candidate(
                external_id=external_id,
                title=title,
                image=external_id if external_id in self.images else None,
                url=self.urls.get(external_id),
                identifiers=self.identifiers.get(external_id, ()),
            )
            for external_id, (title, _fields) in self._kind(kind).items()
            if needle in title.casefold()
        ]
        return found[offset : offset + limit]

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record, or raise `NotFoundError` when there is none."""
        self.calls += 1
        entry = self._kind(kind).get(external_id)
        if entry is None:
            msg = f"There is no {kind} '{external_id}' at '{self._info.label}'."
            raise NotFoundError(msg)
        return EnrichedRecord(
            external_id=external_id,
            kind=kind,
            fields=entry[1],
            identifiers=self.identifiers.get(external_id, ()),
            image=external_id if external_id in self.images else None,
            releases=self.releases.get(external_id, ()),
        )

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the record's page, or raise `NotFoundError` when there is none."""
        self.calls += 1
        entry = self._kind(kind).get(external_id)
        if entry is None:
            msg = f"There is no {kind} '{external_id}' at '{self._info.label}'."
            raise NotFoundError(msg)
        return SourceRecord(
            record=Candidate(
                external_id=external_id,
                title=entry[0],
                image=external_id if external_id in self.images else None,
                url=self.urls.get(external_id),
                identifiers=self.identifiers.get(external_id, ()),
            ),
            summary=self.summaries.get(external_id),
            related=self.related.get(external_id, ()),
        )

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the records of `kind` holding any of `identifiers`."""
        self.calls += 1
        wanted = set(identifiers)
        return [
            Candidate(
                external_id=external_id,
                title=title,
                identifiers=self.identifiers.get(external_id, ()),
            )
            for external_id, (title, _fields) in self._kind(kind).items()
            if wanted.intersection(self.identifiers.get(external_id, ()))
        ]

    async def image(self, ref: str) -> ProviderImage:
        """Return the picture held under `ref`, or raise `NotFoundError`."""
        self.calls += 1
        found = self.images.get(ref)
        if found is None:
            msg = f"There is no picture '{ref}' at '{self._info.label}'."
            raise NotFoundError(msg)
        return found

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the large picture under `ref`, or the small one when there is none."""
        self.calls += 1
        found = self.large_images.get(ref) or self.images.get(ref)
        if found is None:
            msg = f"There is no picture '{ref}' at '{self._info.label}'."
            raise NotFoundError(msg)
        return found
