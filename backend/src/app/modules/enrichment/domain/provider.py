"""What an outside source offers: the kinds of record it searches, and what it returns.

A provider (TMDB, Open Library, MusicBrainz) searches one or more kinds of record
(TMDB offers movies, TV shows and people), so a Movie type picks `movie` and an Actor
type picks `person`. These are plain values: no HTTP, no settings.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any


@dataclass(frozen=True, kw_only=True)
class RecordKind:
    """A kind of record a provider can search, such as `movie` or `person`."""

    key: str
    label: str


@dataclass(frozen=True, kw_only=True)
class ProviderInfo:
    """What a provider is called and what it can search."""

    key: str
    label: str
    kinds: tuple[RecordKind, ...]
    needs_api_key: bool = False
    # Whether the source's terms let Menagerist keep its values by itself: the copy on
    # a match. A person may always apply its values to their item, as they could copy
    # them by hand.
    storage_allowed: bool = True
    # Whether the source's terms let its pictures be saved as an item's own media
    # without asking. Opt-in: a source says yes explicitly. A person may still keep
    # one of any other source's, warned first, as they could download and upload it.
    pictures_saveable: bool = False
    # How long the source's terms let its values be kept, or None for no limit. Kept
    # values older than this are not shown, and are dropped.
    keep_values_for: timedelta | None = None
    # Whether a record `find` gives alone may be linked without the person choosing.
    # False where the id it finds by is not one thing's (a maker's part number).
    finds_for_certain: bool = True
    attribution: str | None = None
    # Where the source lives on the web, so its credit can link to it.
    website: str | None = None
    # A line shown beside the search box saying what else it understands (an ISBN, a
    # link to a record), worded by the source.
    search_hint: str | None = None
    # What else a field of this source's is usually called, to find the item field
    # that means the same (`birthday`: "Born"). The singular and plural need no entry.
    field_names: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def kind(self, key: str) -> RecordKind | None:
        """Return the kind with `key`, or None when the provider does not search it."""
        return next((kind for kind in self.kinds if kind.key == key), None)


@dataclass(frozen=True, kw_only=True)
class Candidate:
    """One search result: enough for a person to tell which record is the right one.

    `image` is the source's own reference to a picture of the record (a book's cover),
    read back with `EnrichmentProvider.image`; it is never a URL.
    `details` are short lines shown under the title, most telling first (for a book:
    the author and year, the publisher, the ISBN). The source words them, so the
    result needs no knowledge of what it describes.
    `url` is the address of the record's own page at the source, so a person can look
    at it there before choosing; it is always on the source's own site.
    `identifiers` are the ids other sources share that the search already gave (a
    book's ISBN), so the result can be recognised as an item matched elsewhere.
    `link_detail` is what the source says about the record's link to the record it is
    listed under (the part an actor played, a writer's job), kept apart from `details`
    so it can be stored on a connection. It is None when the source says nothing.
    """

    external_id: str
    title: str
    details: tuple[str, ...] = ()
    image: str | None = None
    url: str | None = None
    identifiers: tuple[str, ...] = ()
    link_detail: str | None = None


@dataclass(frozen=True, kw_only=True)
class RelatedRecords:
    """Records a source states are linked to another, as one group.

    `label` is the source's relation in collector's words ("Cast", "Part of"), and
    every record in `records` is of `kind` at the same source, best first. Only links
    the source states as facts belong here, never its recommendations.
    """

    key: str
    label: str
    kind: str
    records: tuple[Candidate, ...]
    # How many the source has when `records` is only the first of them; None when whole.
    total: int | None = None


@dataclass(frozen=True, kw_only=True)
class SourceRecord:
    """One record as its own page shows it, with what the source links to it.

    `record` is the record as a result shows it; `summary` is the source's longer
    description, if it has one (a film's overview, an author's biography).
    """

    record: Candidate
    summary: str | None = None
    related: tuple[RelatedRecords, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ProviderImage:
    """A picture a source offers for a record, fetched when shown and never stored."""

    content_type: str
    data: bytes
    # How long a browser may keep it, where the source's terms say less than a day.
    max_age: timedelta = timedelta(days=1)


@dataclass(frozen=True, kw_only=True)
class RegionalRelease:
    """When something came out in one region, on one platform if it says which."""

    region: str
    date: str
    platform: str | None = None


@dataclass(frozen=True, kw_only=True)
class Localisation:
    """The title and cover something has in one region, where they differ."""

    region: str
    title: str | None = None
    image: str | None = None


@dataclass(frozen=True, kw_only=True)
class EnrichedRecord:
    """A fetched record: the provider's own field names and their values.

    `identifiers` are its ids that other sources share (`imdb:tt0133093`), from
    `record_identifiers`, so the same thing at another source can be recognised.
    `image` is the source's reference to a picture of it, as a candidate's is.
    `releases` and `localisations` are what differs by region (`domain.regions`).
    """

    external_id: str
    kind: str
    fields: Mapping[str, Any]
    identifiers: tuple[str, ...] = ()
    image: str | None = None
    releases: tuple[RegionalRelease, ...] = ()
    localisations: tuple[Localisation, ...] = ()
    # When the source was asked for it: a cached copy keeps the time it was first read.
    read_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class ProviderPolicy:
    """How a source is used: how long lookups are kept, and how fast it is asked."""

    cache_ttl: timedelta
    lookups_per_second: int
    # Whether what an earlier version of the app kept is asked for again.
    forget_on_upgrade: bool = True


@dataclass(frozen=True, kw_only=True)
class Provenance:
    """Where a value came from: the provider, its id for the record, and when."""

    provider: str
    external_id: str
    fetched_at: datetime
