import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from app.modules.enrichment.application.apply_all_sources import (
    AcceptedPicture,
    AcceptedValue,
    ApplyAllSourcesCommand,
)
from app.modules.enrichment.application.apply_review import (
    AcceptedField,
    ApplyReviewCommand,
)
from app.modules.enrichment.application.enrich_now import EnrichOutcome
from app.modules.enrichment.application.find_possible_matches import (
    FindPossibleMatchesQuery,
)
from app.modules.enrichment.application.link_item import LinkItemCommand
from app.modules.enrichment.application.list_source_records import (
    MAX_RECORDS_PER_PAGE,
    ListSourceRecordsQuery,
    SourceRecordsPage,
)
from app.modules.enrichment.application.look_up_records import (
    MAX_KINDS,
    KindToAsk,
    LookUpRecordsQuery,
)
from app.modules.enrichment.application.read_all_sources import SourceStatus
from app.modules.enrichment.application.reject_match import RejectMatchCommand
from app.modules.enrichment.application.review_all_sources import (
    OfferedPicture,
    ReviewAllSourcesQuery,
)
from app.modules.enrichment.application.review_item import ReviewItemQuery
from app.modules.enrichment.application.save_source_picture import (
    SaveSourcePictureCommand,
)
from app.modules.enrichment.application.search_candidates import (
    CandidatePage,
    FoundCandidate,
    SearchCandidatesQuery,
)
from app.modules.enrichment.application.set_type_sources import (
    SetTypeSourcesCommand,
    SourceChoice,
)
from app.modules.enrichment.application.undo_review import UndoReviewCommand
from app.modules.enrichment.domain.combined_review import Outcome
from app.modules.enrichment.domain.conversion import TargetKind
from app.modules.enrichment.domain.new_choices import ChoiceOffer, NewChoice
from app.modules.enrichment.domain.new_fields import NewField
from app.modules.enrichment.domain.places import ChosenPlace, needs_lookup
from app.modules.enrichment.domain.review import Basis
from app.platform.request_model import RequestModel
from app.shared_kernel.paging import Cursor, decode_cursor
from app.shared_kernel.three_way import FieldStatus

if TYPE_CHECKING:
    from app.modules.enrichment.application.apply_all_sources import (
        ApplyAllSourcesResult,
    )
    from app.modules.enrichment.application.apply_review import ApplyResult
    from app.modules.enrichment.application.enrich_now import EnrichNowResult
    from app.modules.enrichment.application.list_item_sources import ItemSource
    from app.modules.enrichment.application.list_source_credits import SourceCredit
    from app.modules.enrichment.application.look_up_records import (
        LookedUpRecord,
        LookupGroup,
    )
    from app.modules.enrichment.application.look_up_source_record import (
        SourceRecordView,
    )
    from app.modules.enrichment.application.read_all_sources import SourceState
    from app.modules.enrichment.application.review_all_sources import AllSourcesReview
    from app.modules.enrichment.application.review_item import ReviewResult
    from app.modules.enrichment.application.take_back_field import TakeBackResult
    from app.modules.enrichment.application.type_sources import TypeSourceView
    from app.modules.enrichment.application.undo_review import UndoResult
    from app.modules.enrichment.domain.combined_review import (
        CombinedRow,
        Offer,
        UnmappedField,
    )
    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.modules.enrichment.domain.provider import (
        Candidate,
        DataNotice,
        ProviderInfo,
        RecordKind,
    )
    from app.modules.enrichment.domain.rejected_match import RejectedMatch
    from app.modules.enrichment.domain.review import ReviewRow

PROVIDER_EXAMPLE: dict[str, Any] = {
    "key": "tmdb",
    "label": "The Movie Database",
    "needs_api_key": True,
    "kinds": [
        {"key": "movie", "label": "Movies"},
        {"key": "person", "label": "People"},
    ],
    "attribution": "This application uses TMDB and the TMDB APIs.",
    "website": "https://www.themoviedb.org",
    "pictures_saveable": True,
}


class RecordKindResponse(BaseModel):
    """A kind of record a source can search."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"key": "movie", "label": "Movies"}]}
    )

    key: str = Field(description="Stable key of the kind, such as `movie`.")
    label: str = Field(description="What to call the kind.")

    @classmethod
    def from_domain(cls, kind: RecordKind) -> RecordKindResponse:
        """Build from a record kind."""
        return cls(key=kind.key, label=kind.label)


class EnrichmentProviderResponse(BaseModel):
    """An outside source an administrator has turned on."""

    model_config = ConfigDict(json_schema_extra={"examples": [PROVIDER_EXAMPLE]})

    key: str = Field(description="Stable key of the source, used to choose it.")
    label: str = Field(description="What the source is called.")
    needs_api_key: bool = Field(
        description="Whether the administrator had to supply a key for it."
    )
    kinds: list[RecordKindResponse] = Field(
        description="The kinds of record it can search."
    )
    attribution: str | None = Field(
        description="The credit the source asks to be shown wherever its data is used."
    )
    website: str | None = Field(
        description="Where the source lives on the web, for its credit to link to."
    )
    pictures_saveable: bool = Field(
        description="Whether the source's terms let its pictures be saved as an "
        + "item's own media. When false they are only shown live."
    )

    @classmethod
    def from_domain(cls, info: ProviderInfo) -> EnrichmentProviderResponse:
        """Build from a provider's description. No key or setting value is included."""
        return cls(
            key=info.key,
            label=info.label,
            needs_api_key=info.needs_api_key,
            kinds=[RecordKindResponse.from_domain(kind) for kind in info.kinds],
            attribution=info.attribution,
            website=info.website,
            pictures_saveable=info.pictures_saveable,
        )


TYPE_SOURCE_EXAMPLE: dict[str, Any] = {
    "provider": "tmdb",
    "provider_label": "The Movie Database",
    "kind": "movie",
    "kind_label": "Movies",
    "mapping": {"release_year": "year"},
    "enabled": True,
    "field_rank": {"year": 0},
}


class TypeSourceResponse(BaseModel):
    """A source an item type is enriched from."""

    model_config = ConfigDict(json_schema_extra={"examples": [TYPE_SOURCE_EXAMPLE]})

    provider: str = Field(description="Key of the source.")
    provider_label: str = Field(description="What the source is called.")
    kind: str = Field(description="Key of the kind of record it searches.")
    kind_label: str = Field(description="What to call that kind of record.")
    mapping: dict[str, str] = Field(
        description="Each field name of the source, sent to a field key of the type."
    )
    enabled: bool = Field(
        description="Whether an administrator has the source turned on. A source that "
        + "is off is kept, and offered again when it is turned back on."
    )
    field_rank: dict[str, int] = Field(
        description="Fields this source is preferred for, each with its place from 0 "
        + "among the sources that name it. A field no source names takes the source "
        + "order."
    )

    @classmethod
    def from_domain(cls, view: TypeSourceView) -> TypeSourceResponse:
        """Build from a type source view."""
        return cls(
            provider=view.provider,
            provider_label=view.provider_label,
            kind=view.kind,
            kind_label=view.kind_label,
            mapping=view.mapping,
            enabled=view.enabled,
            field_rank=view.field_rank,
        )


class SourceChoiceRequest(RequestModel):
    """One source chosen for an item type."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "provider": "tmdb",
                    "kind": "movie",
                    "mapping": {"release_year": "year"},
                }
            ]
        },
    )

    provider: str = Field(description="Key of the source, as the sources list gives.")
    kind: str = Field(description="Key of the kind of record to search.")
    mapping: dict[str, str] = Field(
        default_factory=dict,
        description="Each field name of the source, sent to a field key of the type. "
        + "May be left empty and filled in when matching.",
    )
    field_rank: dict[str, NonNegativeInt] = Field(
        default_factory=dict,
        description="Fields this source is preferred for, each with its place from 0 "
        + "among the sources that name it. A field no source names takes the source "
        + "order.",
    )


class SetTypeSourcesRequest(RequestModel):
    """The sources for an item type, in order; the list replaces what was there."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "sources": [
                        {
                            "provider": "tmdb",
                            "kind": "movie",
                            "mapping": {"release_year": "year"},
                        }
                    ]
                }
            ]
        },
    )

    sources: list[SourceChoiceRequest] = Field(
        description="Every source the type is enriched from; an empty list clears it.",
        max_length=20,
    )

    def to_command(self, type_id: uuid.UUID) -> SetTypeSourcesCommand:
        """Convert to the application command."""
        return SetTypeSourcesCommand(
            type_id=type_id,
            sources=[
                SourceChoice(
                    provider=s.provider,
                    kind=s.kind,
                    mapping=s.mapping,
                    field_rank=s.field_rank,
                )
                for s in self.sources
            ],
        )


ITEM_SOURCE_LINK_EXAMPLE: dict[str, Any] = {
    "external_id": "603",
    "kind": "movie",
    "fetched_at": "2026-11-30T12:00:00Z",
    "applied_at": "2026-11-30T12:00:00Z",
}
ITEM_SOURCE_EXAMPLE: dict[str, Any] = {
    "provider": "tmdb",
    "provider_label": "The Movie Database",
    "kind": "movie",
    "kind_label": "Movies",
    "link": ITEM_SOURCE_LINK_EXAMPLE,
    "attribution": "This application uses TMDB and the TMDB APIs.",
    "search_hint": "Or paste a TMDB link, or tmdb: and its number.",
    "gave": ["Year", "Directors"],
    "gave_keys": ["year", "directors"],
    "notice": {
        "text": "Data provided by Discogs.",
        "url": "https://www.discogs.com/release/249504",
    },
}


class ItemSourceLinkResponse(BaseModel):
    """The outside record an item is matched to."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [ITEM_SOURCE_LINK_EXAMPLE]}
    )

    external_id: str = Field(description="The source's own id for the record.")
    kind: str = Field(description="Key of the kind of record.")
    fetched_at: datetime = Field(description="When the record was last fetched.")
    applied_at: datetime | None = Field(
        description=(
            "When its values were last applied to the item; null for a match with "
            + "nothing applied."
        )
    )


REJECTED_MATCH_EXAMPLE: dict[str, Any] = {
    "id": "0197c9a0-4b6e-7a53-8d1f-2c4e6a8b0d13",
    "provider": "open_library",
    "kind": "author",
    "external_id": "OL1234567A",
    "title": "Dimitri Andreas",
    "detail": "Born 1961",
    "created_at": "2026-12-09T15:00:00Z",
}


class RejectedMatchResponse(BaseModel):
    """A source record ruled out for an item."""

    model_config = ConfigDict(json_schema_extra={"examples": [REJECTED_MATCH_EXAMPLE]})

    id: uuid.UUID = Field(description="Id of the rejection, used to take it back.")
    provider: str = Field(description="Key of the source.")
    kind: str = Field(description="Key of the kind of record.")
    external_id: str = Field(description="The source's own id for the record.")
    title: str = Field(description="The record's title as it was shown.")
    detail: str | None = Field(description="A line of detail as it was shown, if any.")
    created_at: datetime = Field(description="When the record was ruled out.")

    @classmethod
    def from_domain(cls, rejection: RejectedMatch) -> RejectedMatchResponse:
        """Convert from the domain entity."""
        return cls(
            id=rejection.id,
            provider=rejection.provider,
            kind=rejection.kind,
            external_id=rejection.external_id,
            title=rejection.title,
            detail=rejection.detail,
            created_at=rejection.created_at,
        )


class PossibleMatchesRequest(RequestModel):
    """What to look for at the sources an item is not matched at."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"text": "Dimitri Andreas"}]}
    )

    text: str = Field(description="The name to search for, usually the item's.")

    def to_query(self, item_id: uuid.UUID) -> FindPossibleMatchesQuery:
        """Convert to the application query."""
        return FindPossibleMatchesQuery(item_id=item_id, text=self.text)


class RejectMatchRequest(RequestModel):
    """A record at a source that is not the item."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "provider": "open_library",
                    "external_id": "OL1234567A",
                    "title": "Dimitri Andreas",
                    "detail": "Born 1961",
                }
            ]
        },
    )

    provider: str = Field(description="Key of the source.")
    external_id: str = Field(description="The source's own id for the record.")
    title: str = Field(description="The record's title, to name it in a list.")
    detail: str | None = Field(default=None, description="A line of detail, if any.")

    def to_command(self, item_id: uuid.UUID) -> RejectMatchCommand:
        """Convert to the application command."""
        return RejectMatchCommand(
            item_id=item_id,
            provider=self.provider,
            external_id=self.external_id,
            title=self.title,
            detail=self.detail,
        )


class DataNoticeResponse(BaseModel):
    """A line a source asks to be shown beside its data, with where it links."""

    text: str = Field(description="The line, as the source words it.")
    url: str = Field(description="The page at the source that the data came from.")

    @classmethod
    def from_domain(cls, notice: DataNotice | None) -> DataNoticeResponse | None:
        """Convert from the domain value, keeping None."""
        return None if notice is None else cls(text=notice.text, url=notice.url)


class ItemSourceResponse(BaseModel):
    """A source the Enrich button offers for an item."""

    model_config = ConfigDict(json_schema_extra={"examples": [ITEM_SOURCE_EXAMPLE]})

    provider: str = Field(description="Key of the source.")
    provider_label: str = Field(description="What the source is called.")
    kind: str = Field(description="Key of the kind of record it searches.")
    kind_label: str = Field(description="What to call that kind of record.")
    link: ItemSourceLinkResponse | None = Field(
        description="The record the item is already matched to, or null."
    )
    attribution: str | None = Field(
        description="The credit the source asks to be shown beside its data, if any."
    )
    search_hint: str | None = Field(
        description="What else its search understands, such as a link, if it says."
    )
    gave: list[str] = Field(
        description="The names of the item's fields that still hold what it gave."
    )
    gave_keys: list[str] = Field(
        description="The keys of those fields, in the same order, to take one back by."
    )

    notice: DataNoticeResponse | None = Field(
        description="The line to show beside the matched record's data, or null."
    )

    @classmethod
    def from_domain(cls, source: ItemSource) -> ItemSourceResponse:
        """Build from an item source."""
        link = source.link
        return cls(
            provider=source.provider,
            provider_label=source.provider_label,
            kind=source.kind,
            kind_label=source.kind_label,
            attribution=source.attribution,
            notice=DataNoticeResponse.from_domain(source.notice),
            search_hint=source.search_hint,
            gave=list(source.gave),
            gave_keys=list(source.gave_keys),
            link=None
            if link is None
            else ItemSourceLinkResponse(
                external_id=link.external_id,
                kind=link.kind,
                fetched_at=link.fetched_at,
                applied_at=link.applied_at,
            ),
        )


# Where a result's picture is served: the images route of this module.
IMAGE_PATH: Final = "/api/v1/enrichment/sources"

CANDIDATE_EXAMPLE: dict[str, Any] = {
    "external_id": "603",
    "title": "The Matrix",
    "details": ["1999", "Warner Bros."],
    "image_url": "/api/v1/enrichment/sources/tmdb/images/abc123",
    "url": "https://www.themoviedb.org/movie/603",
}


class SearchSourceRequest(RequestModel):
    """What to look for at a source."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"provider": "tmdb", "text": "the matrix"}]},
    )

    provider: str = Field(description="Key of the source to search.")
    text: str = Field(
        description="What to look for: a title, a name, or a barcode or ISBN."
    )
    offset: int = Field(
        default=0,
        ge=0,
        description="How many results to skip, to read the page after those shown.",
    )

    def to_query(self, item_id: uuid.UUID) -> SearchCandidatesQuery:
        """Convert to the application query."""
        return SearchCandidatesQuery(
            item_id=item_id,
            provider=self.provider,
            text=self.text,
            offset=self.offset,
        )


class CandidateResponse(BaseModel):
    """One record a source offers as a match."""

    model_config = ConfigDict(json_schema_extra={"examples": [CANDIDATE_EXAMPLE]})

    external_id: str = Field(description="The source's own id for the record.")
    title: str = Field(description="What the record is called.")
    details: list[str] = Field(
        description="Short lines that tell similar records apart, most telling first.",
    )

    image_url: str | None = Field(
        description="Where to load a picture of the record, when it has one."
    )
    url: str | None = Field(
        default=None,
        description="The record's own page at the source, to look at before choosing.",
    )
    link_detail: str | None = Field(
        default=None,
        description="What the source says about this record's link to the record it is "
        + "listed under (the part played, the job done), when it says anything.",
    )

    @classmethod
    def from_domain(cls, candidate: Candidate, provider: str) -> CandidateResponse:
        """Build from a search result offered by `provider`."""
        return cls(
            external_id=candidate.external_id,
            title=candidate.title,
            details=list(candidate.details),
            url=candidate.url,
            link_detail=candidate.link_detail,
            image_url=(
                None
                if candidate.image is None
                else f"{IMAGE_PATH}/{provider}/images/{candidate.image}"
            ),
        )


class FoundCandidateResponse(BaseModel):
    """A search result, with how many of the person's other items it is matched to."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"record": CANDIDATE_EXAMPLE, "other_items": 1}]
        }
    )

    record: CandidateResponse = Field(description="The record the source offers.")
    other_items: int = Field(
        description="How many other items of yours are already matched to this record.",
    )

    @classmethod
    def from_found(cls, found: FoundCandidate, provider: str) -> FoundCandidateResponse:
        """Build from a search result offered by `provider`."""
        return cls(
            record=CandidateResponse.from_domain(found.candidate, provider),
            other_items=found.other_items,
        )


class CandidatePageResponse(BaseModel):
    """One page of search results."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "records": [{"record": CANDIDATE_EXAMPLE, "other_items": 0}],
                    "has_more": False,
                }
            ]
        }
    )

    records: list[FoundCandidateResponse] = Field(
        description="The results on this page, best match first."
    )
    has_more: bool = Field(
        description="Whether the source has more results after this page."
    )

    @classmethod
    def from_domain(cls, page: CandidatePage, provider: str) -> CandidatePageResponse:
        """Build from a page of results offered by `provider`."""
        return cls(
            records=[
                FoundCandidateResponse.from_found(found, provider)
                for found in page.records
            ],
            has_more=page.has_more,
        )


LOOKUP_GROUP_EXAMPLE: dict[str, Any] = {
    "provider": "tmdb",
    "provider_label": "TMDB",
    "kind": "movie",
    "kind_label": "Films",
    "type_ids": ["01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"],
    "records": [
        {
            "external_id": "105",
            "title": "Back to the Future",
            "details": ["1985", "Marty McFly is sent back in time."],
            "image_url": "/api/v1/enrichment/sources/tmdb/images/abc123.jpg",
            "url": "https://www.themoviedb.org/movie/105",
            "item_ids": [],
            "edition_item_ids": [],
        }
    ],
    "failure": None,
    "has_more": False,
}


class LookUpKind(RequestModel):
    """A kind of record at a source."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"provider": "tmdb", "kind": "movie"}]},
    )

    provider: str = Field(description="Key of the source.")
    kind: str = Field(description="Key of the kind of record.")


class LookUpRequest(RequestModel):
    """What to look for across the sources."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"text": "back to the future"},
                {
                    "text": "star trek",
                    "kinds": [
                        {"provider": "tmdb", "kind": "movie"},
                        {"provider": "tmdb", "kind": "collection"},
                    ],
                },
            ]
        },
    )

    text: str = Field(description="What to look for: a title, a name, or an id.")
    kinds: list[LookUpKind] | None = Field(
        default=None,
        max_length=MAX_KINDS,
        description=(
            "The source and kind pairs to look in, such as films and film collections "
            + "at TMDB, whether or not an item type uses them. Without it, the kinds "
            + "the person's item types use."
        ),
    )

    def to_query(self) -> LookUpRecordsQuery:
        """Convert to the application query."""
        return LookUpRecordsQuery(
            text=self.text,
            kinds=None
            if self.kinds is None
            else tuple(KindToAsk(provider=k.provider, kind=k.kind) for k in self.kinds),
        )


class LookupRecordResponse(CandidateResponse):
    """A record a source offered, and the items already matched to it."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{**CANDIDATE_EXAMPLE, "item_ids": [], "edition_item_ids": []}]
        }
    )

    item_ids: list[uuid.UUID] = Field(
        description="Items the person already has matched to this record."
    )
    edition_item_ids: list[uuid.UUID] = Field(
        description="Items holding another edition of the same work (a book matched "
        + "to another of its editions). The record is not theirs, but the person has "
        + "the book; it can still be added as an edition of its own.",
    )


class LookupGroupResponse(BaseModel):
    """What one source offered for one kind of record."""

    model_config = ConfigDict(json_schema_extra={"examples": [LOOKUP_GROUP_EXAMPLE]})

    provider: str = Field(description="Key of the source.")
    provider_label: str = Field(description="What the source is called.")
    kind: str = Field(description="Key of the kind of record.")
    kind_label: str = Field(description="What to call that kind of record.")
    type_ids: list[uuid.UUID] = Field(
        description="The person's item types set up for this source and kind."
    )
    records: list[LookupRecordResponse] = Field(
        description="The best matches, best first; empty when there are none."
    )
    failure: str | None = Field(
        default=None,
        description="Why the source gave nothing, when it could not be asked.",
    )
    has_more: bool = Field(
        description="Whether the source has more of this kind than these; the search "
        + "of one source and kind pages through the rest."
    )

    @classmethod
    def from_domain(cls, group: LookupGroup) -> LookupGroupResponse:
        """Build from a group of results."""
        return cls(
            provider=group.provider,
            provider_label=group.provider_label,
            kind=group.kind,
            kind_label=group.kind_label,
            type_ids=list(group.type_ids),
            records=[
                LookupRecordResponse(
                    **CandidateResponse.from_domain(
                        record.candidate, group.provider
                    ).model_dump(),
                    item_ids=list(record.item_ids),
                    edition_item_ids=list(record.edition_item_ids),
                )
                for record in group.records
            ],
            failure=group.failure,
            has_more=group.has_more,
        )


class ClearedCacheResponse(BaseModel):
    """How many cached lookups were forgotten."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"entries": 42, "sources": 1}]}
    )

    entries: NonNegativeInt = Field(
        description="How many cached lookups were forgotten."
    )
    sources: NonNegativeInt = Field(description="How many sources were cleared.")


class SourceCreditResponse(BaseModel):
    """A source that is owed a credit, and whether it is turned off."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "key": "tmdb",
                    "label": "TMDB",
                    "attribution": "This application uses TMDB and the TMDB APIs.",
                    "website": "https://www.themoviedb.org",
                    "turned_off": False,
                }
            ]
        }
    )

    key: str = Field(description="Stable key of the source.")
    label: str = Field(description="What the source is called.")
    attribution: str = Field(description="The credit the source asks to be shown.")
    website: str | None = Field(description="Where the source lives on the web.")
    turned_off: bool = Field(
        description="Whether the source is turned off and credited only for the "
        + "pictures already kept from it."
    )

    @classmethod
    def from_domain(cls, credit: SourceCredit) -> SourceCreditResponse:
        """Build from a source owed a credit."""
        return cls(
            key=credit.info.key,
            label=credit.info.label,
            attribution=credit.info.attribution or "",
            website=credit.info.website,
            turned_off=credit.turned_off,
        )


class SaveSourcePictureRequest(RequestModel):
    """A source's picture to keep as the item's own file."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "provider": "tmdb",
                    "ref": "pXo5T1zUjwFSBVlbJGV9ZmFMYmZ.jpg",
                    "field_key": "box",
                    "as_cover": True,
                }
            ]
        },
    )

    provider: str = Field(description="Key of the source the picture is from.")
    ref: str = Field(description="The source's reference to the picture.")
    field_key: str | None = Field(
        default=None,
        description="The set to keep it in: the key of one of the item type's media "
        + "fields; none for the item's default set.",
    )
    as_cover: bool = Field(
        default=False, description="Whether it becomes the item's cover."
    )

    def to_command(self, item_id: uuid.UUID) -> SaveSourcePictureCommand:
        """Convert to the application command."""
        return SaveSourcePictureCommand(
            item_id=item_id,
            provider=self.provider,
            ref=self.ref,
            field_key=self.field_key,
            as_cover=self.as_cover,
        )


class SavedSourcePictureResponse(BaseModel):
    """The file a source's picture became."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"asset_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"}]
        }
    )

    asset_id: uuid.UUID = Field(
        description="The new file's id, as in the item's media."
    )


class LinkItemRequest(RequestModel):
    """The record an item is matched to."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"external_id": "603"}]}
    )

    external_id: str = Field(description="The source's own id for the record.")

    def to_command(self, item_id: uuid.UUID, provider: str) -> LinkItemCommand:
        """Convert to the application command."""
        return LinkItemCommand(
            item_id=item_id, provider=provider, external_id=self.external_id
        )


def link_response(link: EnrichmentLink) -> ItemSourceLinkResponse:
    """Describe an item link."""
    return ItemSourceLinkResponse(
        external_id=link.external_id,
        kind=link.kind,
        fetched_at=link.fetched_at,
        applied_at=link.applied_at,
    )


NEW_FIELD_EXAMPLE: dict[str, Any] = {
    "key": "written_by",
    "label": "Written by",
    "kind": "list",
}


class NewFieldKind(StrEnum):
    """The kinds a field added from a review can have: none that needs choices."""

    TEXT = "text"
    LONGTEXT = "longtext"
    NUMBER = "number"
    DATE = "date"
    PARTIAL_DATE = "partialdate"
    URL = "url"
    TAGS = "tags"
    ORDERED_LIST = "list"
    LOCATION = "location"


def _new_kinds(kinds: tuple[TargetKind, ...]) -> list[NewFieldKind]:
    return [NewFieldKind(kind.value) for kind in kinds]


class NewChoiceRequest(RequestModel):
    """A choice to add to a field, for a value it does not offer yet."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"target": "genres", "value": "Western"}]},
    )

    target: str = Field(max_length=64, description="The field's key.")
    value: str = Field(max_length=100, description="The choice to add.")

    def to_domain(self) -> NewChoice:
        """Convert to the domain choice."""
        return NewChoice(target=self.target, value=self.value)


class ChoiceOfferResponse(BaseModel):
    """A source's value that the field it means has no choice for."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "provider": "wikidata",
                    "source_field": "genres",
                    "target": "genres",
                    "value": "Western",
                }
            ]
        }
    )

    provider: str = Field(description="Key of the source.")
    source_field: str = Field(description="The source's name for the value.")
    target: str = Field(description="The field that could offer it.")
    value: str = Field(description="The value, as the source gives it.")

    @classmethod
    def of(cls, provider: str, offers: list[ChoiceOffer]) -> list[ChoiceOfferResponse]:
        """Build from one source's offers."""
        return [
            cls(
                provider=provider,
                source_field=offer.source_field,
                target=offer.target,
                value=offer.value,
            )
            for offer in offers
        ]


class NewFieldRequest(RequestModel):
    """A field to add to this item alone, for a value that has nowhere to go."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [NEW_FIELD_EXAMPLE]}
    )

    key: str = Field(
        max_length=64,
        description="The field's key: lowercase letters, digits and `_`, and not one "
        + "of the review's `taken_keys`.",
    )
    label: str = Field(max_length=100, description="The field's name.")
    kind: NewFieldKind = Field(
        description="The kind of value it holds, one of the value's `new_kinds`."
    )

    def to_domain(self) -> NewField:
        """Convert to the domain field."""
        return NewField(
            key=self.key, label=self.label, kind=TargetKind(self.kind.value)
        )


REVIEW_ROW_EXAMPLE: dict[str, Any] = {
    "needs_lookup": False,
    "source_field": "page_count",
    "value": 412,
    "target": "pages",
    "converted": 412,
    "current": 400,
    "status": "conflict",
    "ticked": False,
    "options": ["pages", "name", "description"],
    "new_kinds": ["number", "text"],
    "basis": "similar_name",
}
REVIEW_EXAMPLE: dict[str, Any] = {
    "rows": [REVIEW_ROW_EXAMPLE],
    "external_id": "OL7353617M",
    "kind": "book",
    "linked": True,
    "attribution": "Data from Open Library",
    "can_apply": True,
    "version": "2026-11-30T12:00:00Z",
    "fields": {"pages": "Pages", "name": "Name", "description": "Description"},
    "own_fields": [],
    "taken_keys": ["description", "name", "pages"],
    "choice_offers": [],
}


CHOSEN_PLACE_EXAMPLE: dict[str, Any] = {
    "lat": 50.2632,
    "lon": -5.051,
    "label": "Truro, Cornwall, England",
}


class ChosenPlaceRequest(RequestModel):
    """The match a person chose for a place a source only names."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [CHOSEN_PLACE_EXAMPLE]}
    )

    lat: float = Field(description="Latitude in degrees.", ge=-90, le=90)
    lon: float = Field(description="Longitude in degrees.", ge=-180, le=180)
    label: str = Field(description="The match's name.", min_length=1, max_length=500)

    def to_domain(self) -> ChosenPlace:
        """Convert to the domain value."""
        return ChosenPlace(lat=self.lat, lon=self.lon, label=self.label)


def _chosen(places: dict[str, ChosenPlaceRequest]) -> dict[str, ChosenPlace]:
    return {name: place.to_domain() for name, place in places.items()}


_PLACES_ONE: Final = (
    "The match chosen for a field with `needs_lookup`, by the source's field name. "
    + "It stands in for the name."
)
_PLACES_EACH: Final = (
    "The match chosen for a field with `needs_lookup`, by source and then by the "
    + "source's field name. It stands in for the name."
)


class ReviewRequest(RequestModel):
    """Which record at a source to look at for an item."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"provider": "open_library", "external_id": "OL7353617M"}]
        },
    )

    provider: str = Field(description="Key of the source.")
    external_id: str | None = Field(
        default=None,
        description="The source's own id for the record to look at. Leave it out to "
        + "use the record the item is already matched to.",
    )
    mapping: dict[str, str] = Field(
        default_factory=dict,
        description="Where the person has chosen some fields to go, by the source's "
        + "field name, taking the place of what is remembered for the item's type. "
        + "Nothing is saved: only an apply remembers it.",
        max_length=100,
    )
    new_fields: list[NewFieldRequest] = Field(
        default_factory=list,
        description="Fields to review as if this item had them. Nothing is saved.",
        max_length=50,
    )
    new_choices: list[NewChoiceRequest] = Field(
        default_factory=list,
        max_length=50,
        description="Choices to add to fields, from the review's `choice_offers`.",
    )
    places: dict[str, ChosenPlaceRequest] = Field(
        default_factory=dict, description=_PLACES_ONE, max_length=100
    )

    def to_query(self, item_id: uuid.UUID) -> ReviewItemQuery:
        """Convert to the application query."""
        return ReviewItemQuery(
            item_id=item_id,
            provider=self.provider,
            external_id=self.external_id,
            mapping=self.mapping,
            new_fields=[added.to_domain() for added in self.new_fields],
            new_choices=[added.to_domain() for added in self.new_choices],
            places=_chosen(self.places),
        )


class ReviewRowResponse(BaseModel):
    """One field of the source and where it would go on the item."""

    model_config = ConfigDict(json_schema_extra={"examples": [REVIEW_ROW_EXAMPLE]})

    source_field: str = Field(description="The source's name for the field.")
    value: Any = Field(description="What the source has, as the source gives it.")
    target: str | None = Field(
        description="The key of the item field it would go to, or null."
    )
    converted: Any = Field(
        description="What would be written to the target: shown as New in the review."
    )
    current: Any = Field(description="What the item holds in the target now.")
    status: FieldStatus | None = Field(
        description="How it stands against the item: `new` (nothing there), `same`, "
        + "`source_changed` (the source has a newer value and the item is as it was "
        + "applied), `item_edited` (the person changed it) or `conflict` (both "
        + "differ). Null when there is no target."
    )
    ticked: bool = Field(description="Whether the review accepts it by default.")
    options: list[str] = Field(
        description="The keys of the item fields that could take the value."
    )
    new_kinds: list[NewFieldKind] = Field(
        description="The kinds of new field that could hold the value, the best first."
    )
    basis: Basis | None = Field(
        description="Why it would go to the target: `chosen` (saved for the type), "
        + "`same_name` or `similar_name`. Null when there is no target."
    )
    needs_lookup: bool = Field(
        description="Whether the value names a place without saying where it is. "
        + "Send the match the person chooses in `places`."
    )

    @classmethod
    def from_domain(cls, row: ReviewRow) -> ReviewRowResponse:
        """Build from a review row."""
        return cls(
            source_field=row.source_field,
            value=row.value,
            target=row.target,
            converted=row.converted,
            current=row.current,
            status=row.status,
            ticked=row.ticked,
            options=list(row.options),
            new_kinds=_new_kinds(row.new_kinds),
            basis=row.basis,
            needs_lookup=needs_lookup(row.value),
        )


class ReviewResponse(BaseModel):
    """What a record at a source would change on an item, field by field."""

    model_config = ConfigDict(json_schema_extra={"examples": [REVIEW_EXAMPLE]})

    rows: list[ReviewRowResponse] = Field(description="One row for each source field.")
    external_id: str = Field(description="The source's id for the record.")
    kind: str = Field(description="Key of the kind of record.")
    linked: bool = Field(description="Whether the item is matched to this record.")
    attribution: str | None = Field(
        description="The credit the source asks for beside its values, or null."
    )
    can_apply: bool = Field(
        description="Whether the source's terms let its values be kept on the item."
    )
    version: datetime = Field(
        description="The item's version, to send back when applying."
    )
    fields: dict[str, str] = Field(
        description="The name of each item field a value can go to, by key."
    )
    own_fields: list[str] = Field(
        description="The keys of the fields this item alone has, new ones included."
    )
    taken_keys: list[str] = Field(description="Keys a new field cannot have.")
    choice_offers: list[ChoiceOfferResponse] = Field(
        description="Values that could be added as choices of a field."
    )

    @classmethod
    def from_domain(cls, review: ReviewResult) -> ReviewResponse:
        """Build from a review."""
        return cls(
            rows=[ReviewRowResponse.from_domain(row) for row in review.rows],
            external_id=review.external_id,
            kind=review.kind,
            linked=review.linked,
            attribution=review.attribution,
            can_apply=review.can_apply,
            version=review.version,
            fields=review.fields,
            own_fields=review.own_fields,
            taken_keys=review.taken_keys,
            choice_offers=ChoiceOfferResponse.of(review.provider, review.choice_offers),
        )


COMBINED_ROW_EXAMPLE: dict[str, Any] = {
    "target": "born",
    "current": "1964",
    "outcome": "agree",
    "offers": [
        {"provider": "wikidata", "source_field": "born", "value": "1964"},
        {"provider": "tmdb", "source_field": "birthday", "value": "1964-09-02"},
    ],
    "proposed": "1964-09-02",
    "chosen_from": ["tmdb"],
    "status": "conflict",
    "ticked": False,
    "combined": False,
}
SOURCE_STATE_EXAMPLE: dict[str, Any] = {
    "provider": "wikidata",
    "label": "Wikidata",
    "kind": "person",
    "status": "unavailable",
    "message": "The source could not be reached. Try again in a moment.",
    "external_id": "Q43416",
    "linked": True,
    "attribution": "Data from Wikidata",
}
OFFER_EXAMPLE: dict[str, Any] = {
    "provider": "tmdb",
    "source_field": "birthday",
    "value": "1964-09-02",
}
UNMAPPED_FIELD_EXAMPLE: dict[str, Any] = {
    "needs_lookup": True,
    "provider": "tmdb",
    "source_field": "birth_place",
    "value": {"label": "Chicago"},
    "target": "birthplace",
    "options": ["birthplace"],
    "new_kinds": ["location", "text"],
}
COMBINED_REVIEW_EXAMPLE: dict[str, Any] = {
    "rows": [COMBINED_ROW_EXAMPLE],
    "unmapped": [],
    "sources": [SOURCE_STATE_EXAMPLE],
    "version": "2026-12-05T12:00:00Z",
    "fields": {"born": "Born", "name": "Name"},
    "own_fields": [],
    "taken_keys": ["born", "name"],
    "choice_offers": [],
    "pictures": [
        {
            "provider": "openlibrary",
            "label": "Open Library",
            "ref": "8231856-L",
            "image_url": "/api/v1/enrichment/sources/openlibrary/images/8231856-L",
            "saved": False,
        }
    ],
    "has_cover": False,
}


class OfferedPictureResponse(BaseModel):
    """A picture a source offers for its record, which could be kept on the item."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "provider": "openlibrary",
                    "label": "Open Library",
                    "ref": "8231856-L",
                    "image_url": (
                        "/api/v1/enrichment/sources/openlibrary/images/8231856-L"
                    ),
                    "saved": False,
                }
            ]
        }
    )

    provider: str = Field(description="Key of the source that offers it.")
    label: str = Field(description="The source's name, for people.")
    ref: str = Field(
        description="The source's reference to the picture, to send back to keep it."
    )
    image_url: str = Field(description="Where to load the picture to look at.")
    saved: bool = Field(description="Whether the item already holds a copy of it.")

    @classmethod
    def from_domain(cls, picture: OfferedPicture) -> OfferedPictureResponse:
        """Build from an offered picture."""
        return cls(
            provider=picture.provider,
            label=picture.label,
            ref=picture.ref,
            image_url=f"{IMAGE_PATH}/{picture.provider}/images/{picture.ref}",
            saved=picture.saved,
        )


class CombinedReviewRequest(RequestModel):
    """Choices to make while looking at all of a type's sources for an item."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"records": {"wikidata": "Q43416"}}]},
    )

    records: dict[str, str] = Field(
        default_factory=dict,
        description="By source, the id of a record to read instead of the one the "
        + "item is matched to.",
        max_length=20,
    )
    mappings: dict[str, dict[str, str]] = Field(
        default_factory=dict,
        description="Where the person has chosen some fields to go, by source and "
        + "then by the source's field name. Nothing is saved.",
        max_length=20,
    )
    new_fields: list[NewFieldRequest] = Field(
        default_factory=list,
        description="Fields to review as if this item had them. Nothing is saved.",
        max_length=50,
    )
    new_choices: list[NewChoiceRequest] = Field(
        default_factory=list,
        max_length=50,
        description="Choices to add to fields, from the review's `choice_offers`.",
    )
    places: dict[str, dict[str, ChosenPlaceRequest]] = Field(
        default_factory=dict, description=_PLACES_EACH, max_length=20
    )

    def to_query(self, item_id: uuid.UUID) -> ReviewAllSourcesQuery:
        """Convert to the application query."""
        return ReviewAllSourcesQuery(
            item_id=item_id,
            records=self.records,
            mappings=self.mappings,
            new_fields=[added.to_domain() for added in self.new_fields],
            new_choices=[added.to_domain() for added in self.new_choices],
            places={key: _chosen(found) for key, found in self.places.items()},
        )


class OfferResponse(BaseModel):
    """One source's value for an item field."""

    model_config = ConfigDict(json_schema_extra={"examples": [OFFER_EXAMPLE]})

    provider: str = Field(description="Key of the source.")
    source_field: str = Field(description="The source's name for the field.")
    value: Any = Field(description="What would be written from this source.")

    @classmethod
    def from_domain(cls, offer: Offer) -> OfferResponse:
        """Build from an offer."""
        return cls(
            provider=offer.provider,
            source_field=offer.source_field,
            value=offer.value,
        )


class CombinedRowResponse(BaseModel):
    """One item field, what each source offers for it and what is proposed."""

    model_config = ConfigDict(json_schema_extra={"examples": [COMBINED_ROW_EXAMPLE]})

    target: str = Field(description="The key of the item field.")
    current: Any = Field(description="What the item holds in it now.")
    outcome: Outcome = Field(
        description="`only` (one source gives it), `agree`, `differ`, or `merged` "
        + "(a list taking entries from several)."
    )
    combined: bool = Field(
        description="Whether `proposed` is a list built from the item's entries and "
        + "every source's, as for tags and multiple choice. One source's value can "
        + "still be taken instead."
    )
    offers: list[OfferResponse] = Field(
        description="Each source's value, in the order the field takes its sources."
    )
    proposed: Any = Field(description="What would be written.")
    chosen_from: list[str] = Field(
        description="The sources the proposed value comes from."
    )
    status: FieldStatus = Field(
        description="How the proposed value stands against the item."
    )
    ticked: bool = Field(description="Whether the review accepts it by default.")

    @classmethod
    def from_domain(cls, row: CombinedRow) -> CombinedRowResponse:
        """Build from a combined row."""
        return cls(
            target=row.target,
            current=row.current,
            outcome=row.outcome,
            offers=[OfferResponse.from_domain(offer) for offer in row.offers],
            proposed=row.proposed,
            chosen_from=list(row.chosen_from),
            status=row.status,
            ticked=row.ticked,
            combined=row.combined,
        )


class UnmappedFieldResponse(BaseModel):
    """A source's field that gives the item nothing yet."""

    model_config = ConfigDict(json_schema_extra={"examples": [UNMAPPED_FIELD_EXAMPLE]})

    provider: str = Field(description="Key of the source.")
    source_field: str = Field(description="The source's name for the field.")
    value: Any = Field(description="What the source has, as the source gives it.")
    target: str | None = Field(
        description="The field it will go to once it is looked up, if there is one."
    )
    options: list[str] = Field(
        description="The keys of the item fields that could take the value."
    )
    new_kinds: list[NewFieldKind] = Field(
        description="The kinds of new field that could hold the value, the best first."
    )
    needs_lookup: bool = Field(
        description="Whether the value names a place without saying where it is. "
        + "Send the match the person chooses in `places`."
    )

    @classmethod
    def from_domain(cls, found: UnmappedField) -> UnmappedFieldResponse:
        """Build from an unmapped field."""
        return cls(
            provider=found.provider,
            source_field=found.source_field,
            value=found.value,
            target=found.target,
            options=list(found.options),
            new_kinds=_new_kinds(found.new_kinds),
            needs_lookup=needs_lookup(found.value),
        )


class SourceStateResponse(BaseModel):
    """One of the type's sources, as the review found it."""

    model_config = ConfigDict(json_schema_extra={"examples": [SOURCE_STATE_EXAMPLE]})

    provider: str = Field(description="Key of the source.")
    label: str = Field(description="The source's name.")
    kind: str = Field(description="Key of the kind of record.")
    status: SourceStatus = Field(
        description="`read`, `not_matched` (no record chosen), `off`, `unavailable` "
        + "(it could not be read) or `not_kept` (its terms do not let values be kept)."
    )
    message: str | None = Field(
        description="Why the source could not be read, or null."
    )
    external_id: str | None = Field(description="The record read, or null.")
    linked: bool = Field(description="Whether the item is matched to that record.")
    attribution: str | None = Field(
        description="The credit the source asks for beside its values, or null."
    )

    @classmethod
    def from_domain(cls, state: SourceState) -> SourceStateResponse:
        """Build from a source's state."""
        return cls(
            provider=state.provider,
            label=state.label,
            kind=state.kind,
            status=state.status,
            message=state.message,
            external_id=state.external_id,
            linked=state.linked,
            attribution=state.attribution,
        )


class CombinedReviewResponse(BaseModel):
    """What all of a type's sources say about an item, field by field."""

    model_config = ConfigDict(json_schema_extra={"examples": [COMBINED_REVIEW_EXAMPLE]})

    rows: list[CombinedRowResponse] = Field(
        description="One row for each item field any source has something for."
    )
    unmapped: list[UnmappedFieldResponse] = Field(
        description="Source fields that go nowhere."
    )
    sources: list[SourceStateResponse] = Field(
        description="The type's sources, in its order."
    )
    version: datetime = Field(
        description="The item's version, to send back when applying."
    )
    fields: dict[str, str] = Field(
        description="The name of each item field a value can go to, by key."
    )
    own_fields: list[str] = Field(
        description="The keys of the fields this item alone has, new ones included."
    )
    taken_keys: list[str] = Field(description="Keys a new field cannot have.")
    choice_offers: list[ChoiceOfferResponse] = Field(
        description="Values that could be added as choices of a field."
    )
    pictures: list[OfferedPictureResponse] = Field(
        description="Pictures that sources whose terms allow it offer, to keep as the "
        + "item's own files. Rights to a picture vary, and may be its publisher's."
    )
    has_cover: bool = Field(
        description="Whether the item has a cover, which keeping a picture as the "
        + "cover would replace. Only read when `pictures` is not empty."
    )

    @classmethod
    def from_domain(cls, review: AllSourcesReview) -> CombinedReviewResponse:
        """Build from a review."""
        return cls(
            rows=[CombinedRowResponse.from_domain(row) for row in review.rows],
            unmapped=[UnmappedFieldResponse.from_domain(f) for f in review.unmapped],
            sources=[SourceStateResponse.from_domain(s) for s in review.sources],
            version=review.version,
            fields=review.fields,
            own_fields=review.own_fields,
            taken_keys=review.taken_keys,
            choice_offers=[
                found
                for provider, offers in review.choice_offers.items()
                for found in ChoiceOfferResponse.of(provider, offers)
            ],
            pictures=[OfferedPictureResponse.from_domain(p) for p in review.pictures],
            has_cover=review.has_cover,
        )


ACCEPTED_VALUE_EXAMPLE: dict[str, Any] = {"target": "born", "provider": "tmdb"}


class AcceptedValueRequest(RequestModel):
    """An item field the person ticked in a combined review."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [ACCEPTED_VALUE_EXAMPLE]}
    )

    target: str = Field(description="The key of the item field to fill.")
    provider: str | None = Field(
        default=None,
        description="The source whose value to take. Left out for a list, which "
        + "takes the merged entries of every source.",
    )


ACCEPTED_PICTURE_EXAMPLE: dict[str, Any] = {
    "provider": "openlibrary",
    "ref": "8231856-L",
    "as_cover": False,
}


class AcceptedPictureRequest(RequestModel):
    """A source picture the person ticked in a combined review."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [ACCEPTED_PICTURE_EXAMPLE]}
    )

    provider: str = Field(description="Key of the source that offers it.")
    ref: str = Field(
        description="The source's reference to the picture, from the review.",
        max_length=500,
    )
    as_cover: bool = Field(
        default=False,
        description="Whether to make it the item's cover, replacing any it has.",
    )


class ApplyComparisonRequest(RequestModel):
    """The choices made in a review of all of an item's sources."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "version": "2026-12-05T12:00:00Z",
                    "fields": [ACCEPTED_VALUE_EXAMPLE],
                }
            ]
        },
    )

    version: datetime = Field(description="The item's version from the review.")
    fields: list[AcceptedValueRequest] = Field(
        description="The fields ticked. May be empty when pictures are ticked.",
        max_length=100,
    )
    pictures: list[AcceptedPictureRequest] = Field(
        default_factory=list,
        description="The pictures ticked, to be kept as the item's own files.",
        max_length=10,
    )
    records: dict[str, str] = Field(
        default_factory=dict,
        description="The records chosen, as the review was asked for.",
        max_length=20,
    )
    mappings: dict[str, dict[str, str]] = Field(
        default_factory=dict,
        description="The field targets chosen, as the review was asked for.",
        max_length=20,
    )
    new_fields: list[NewFieldRequest] = Field(
        default_factory=list,
        description="The new fields, as the review was asked for. Only those "
        + "given a value are added.",
        max_length=50,
    )
    new_choices: list[NewChoiceRequest] = Field(
        default_factory=list,
        max_length=50,
        description="Choices to add to fields, from the review's `choice_offers`.",
    )
    places: dict[str, dict[str, ChosenPlaceRequest]] = Field(
        default_factory=dict, description=_PLACES_EACH, max_length=20
    )

    def to_command(self, item_id: uuid.UUID) -> ApplyAllSourcesCommand:
        """Convert to the application command."""
        return ApplyAllSourcesCommand(
            item_id=item_id,
            version=self.version,
            fields=[
                AcceptedValue(target=f.target, provider=f.provider) for f in self.fields
            ],
            records=self.records,
            mappings=self.mappings,
            new_fields=[added.to_domain() for added in self.new_fields],
            new_choices=[added.to_domain() for added in self.new_choices],
            places={key: _chosen(found) for key, found in self.places.items()},
            pictures=[
                AcceptedPicture(provider=p.provider, ref=p.ref, as_cover=p.as_cover)
                for p in self.pictures
            ],
        )


APPLY_COMPARISON_EXAMPLE: dict[str, Any] = {
    "version": "2026-12-05T12:00:05Z",
    "applied": ["born"],
    "undo_id": "q3Zx8mTn1c4VbYw0uJdE5hKp",
    "pictures": 1,
    "problems": [],
}


class ApplyComparisonResponse(BaseModel):
    """What applying a combined review wrote."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [APPLY_COMPARISON_EXAMPLE]}
    )

    version: datetime = Field(description="The item's new version.")
    applied: list[str] = Field(description="The keys of the item fields written.")
    undo_id: str | None = Field(
        description="A token to undo this with, or null if it cannot be undone."
    )
    pictures: int = Field(
        description="How many pictures were kept as the item's files."
    )
    problems: list[str] = Field(
        description="Why each picture that could not be kept was not. The fields "
        + "are written all the same."
    )

    @classmethod
    def from_domain(cls, result: ApplyAllSourcesResult) -> ApplyComparisonResponse:
        """Build from a result."""
        return cls(
            version=result.version,
            applied=result.applied,
            undo_id=result.undo_id,
            pictures=result.pictures,
            problems=result.problems,
        )


ENRICH_NOW_EXAMPLE: dict[str, Any] = {
    "outcome": "filled",
    "linked": ["wikidata"],
    "applied": ["born", "occupations"],
    "skipped": ["name"],
    "filled_by": {"wikidata": 2},
    "review": {"tmdb": "No match at TMDB yet."},
    "undo_id": "q3Zx8mTn1c4VbYw0uJdE5hKp",
    "pictures": 0,
}


class EnrichNowResponse(BaseModel):
    """What enriching an item in one go did."""

    model_config = ConfigDict(json_schema_extra={"examples": [ENRICH_NOW_EXAMPLE]})

    outcome: EnrichOutcome = Field(
        description="`filled` when fields were written, `nothing_to_fill` when the "
        + "sources had nothing for an empty field, `needs_review` when no source "
        + "could be used without a person choosing."
    )
    linked: list[str] = Field(
        description="The sources the item was matched to by this go, by source."
    )
    applied: list[str] = Field(description="The keys of the item fields written.")
    skipped: list[str] = Field(
        description="The keys of fields the item holds a different value for. They "
        + "are left alone, to be reviewed."
    )
    filled_by: dict[str, int] = Field(
        description="How many fields each source gave, by source."
    )
    review: dict[str, str] = Field(
        description="By source, why it was not used, such as no match or no saved "
        + "mapping yet."
    )
    undo_id: str | None = Field(
        description="A token to undo this with, or null if nothing was written."
    )
    pictures: int = Field(
        description="How many pictures were kept as the item's own files: one, as the "
        + "cover, for a type that chooses to and an item with none."
    )

    @classmethod
    def from_domain(cls, result: EnrichNowResult) -> EnrichNowResponse:
        """Build from a result."""
        return cls(
            outcome=result.outcome,
            linked=result.linked,
            applied=result.applied,
            skipped=result.skipped,
            filled_by=result.filled_by,
            review=result.review,
            undo_id=result.undo_id,
            pictures=result.pictures,
        )


APPLY_EXAMPLE: dict[str, Any] = {
    "version": "2026-11-30T12:00:05Z",
    "applied": ["page_count", "title"],
    "undo_id": "q3Zx8mTn1c4VbYw0uJdE5hKp",
}


class AcceptedFieldRequest(RequestModel):
    """A source field the person ticked and the item field it goes to."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"source_field": "page_count", "target": "pages"}]
        },
    )

    source_field: str = Field(description="The source's name for the field.")
    target: str = Field(description="The key of the item field it goes to.")


class ApplyReviewRequest(RequestModel):
    """The fields to write to an item from a record, as ticked in the review."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "provider": "open_library",
                    "external_id": "OL7353617M",
                    "version": "2026-11-30T12:00:00Z",
                    "fields": [{"source_field": "page_count", "target": "pages"}],
                    "mapping": {"subjects": "tags"},
                }
            ]
        },
    )

    provider: str = Field(description="Key of the source.")
    external_id: str = Field(description="The source's own id for the record.")
    version: datetime = Field(
        description="The item's version from the review. If the item has changed "
        + "since, nothing is written."
    )
    fields: list[AcceptedFieldRequest] = Field(
        description="The fields to write.", max_length=100
    )
    mapping: dict[str, str] = Field(
        default_factory=dict,
        description="Where every field goes, ticked or not, to remember for the "
        + "item's type.",
        max_length=100,
    )
    new_fields: list[NewFieldRequest] = Field(
        default_factory=list,
        description="The new fields, as the review was asked for. Only those "
        + "given a value are added.",
        max_length=50,
    )
    new_choices: list[NewChoiceRequest] = Field(
        default_factory=list,
        max_length=50,
        description="Choices to add to fields, from the review's `choice_offers`.",
    )
    places: dict[str, ChosenPlaceRequest] = Field(
        default_factory=dict, description=_PLACES_ONE, max_length=100
    )

    def to_command(self, item_id: uuid.UUID) -> ApplyReviewCommand:
        """Convert to the application command."""
        return ApplyReviewCommand(
            item_id=item_id,
            provider=self.provider,
            external_id=self.external_id,
            version=self.version,
            fields=[
                AcceptedField(source_field=f.source_field, target=f.target)
                for f in self.fields
            ],
            mapping=self.mapping,
            new_fields=[added.to_domain() for added in self.new_fields],
            new_choices=[added.to_domain() for added in self.new_choices],
            places=_chosen(self.places),
        )


class ApplyReviewResponse(BaseModel):
    """What was written."""

    model_config = ConfigDict(json_schema_extra={"examples": [APPLY_EXAMPLE]})

    version: datetime = Field(description="The item's new version.")
    applied: list[str] = Field(description="The source fields that were written.")
    undo_id: str | None = Field(
        description="Send this to undo the apply, within an hour and while the item "
        + "is unchanged. Null when it could not be kept."
    )

    @classmethod
    def from_domain(cls, result: ApplyResult) -> ApplyReviewResponse:
        """Build from the result of an apply."""
        return cls(
            version=result.version, applied=result.applied, undo_id=result.undo_id
        )


UNDO_EXAMPLE: dict[str, Any] = {"version": "2026-11-30T12:00:09Z"}


class UndoReviewRequest(RequestModel):
    """Which apply to undo."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"undo_id": "q3Zx8mTn1c4VbYw0uJdE5hKp"}]},
    )

    undo_id: str = Field(description="The `undo_id` the apply returned.")

    def to_command(self, item_id: uuid.UUID) -> UndoReviewCommand:
        """Convert to the application command."""
        return UndoReviewCommand(item_id=item_id, undo_id=self.undo_id)


class UndoReviewResponse(BaseModel):
    """The item after it was put back."""

    model_config = ConfigDict(json_schema_extra={"examples": [UNDO_EXAMPLE]})

    version: datetime = Field(description="The item's new version.")

    @classmethod
    def from_domain(cls, result: UndoResult) -> UndoReviewResponse:
        """Build from the result of an undo."""
        return cls(version=result.version)


TAKE_BACK_EXAMPLE: dict[str, Any] = {
    "version": "2026-11-30T12:00:09Z",
    "undo_id": "q3Zx8mTn1c4VbYw0uJdE5hKp",
}


class TakeBackResponse(BaseModel):
    """The item after one field was taken back."""

    model_config = ConfigDict(json_schema_extra={"examples": [TAKE_BACK_EXAMPLE]})

    version: datetime = Field(description="The item's new version.")
    undo_id: str | None = Field(
        description="A token to put the field and the link back with."
    )

    @classmethod
    def from_domain(cls, result: TakeBackResult) -> TakeBackResponse:
        """Build from the result."""
        return cls(version=result.version, undo_id=result.undo_id)


class SourceSearchRequest(RequestModel):
    """What to look for in one kind of record at one source, and which page."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"text": "dune", "limit": 20}]},
    )

    text: str = Field(description="What to look for: a title, a name, or an id.")
    cursor: str | None = Field(
        default=None,
        max_length=512,
        description="Where the previous page ended, from its `next_cursor`. Leave it "
        + "out for the first page; pass it back unchanged, with the same `text`.",
    )
    limit: int = Field(
        default=MAX_RECORDS_PER_PAGE,
        ge=1,
        le=MAX_RECORDS_PER_PAGE,
        description="Most records to return on this page.",
    )

    def to_query(self, provider: str, kind: str) -> ListSourceRecordsQuery:
        """Convert to the application query.

        Raises:
            InvalidCursorError: `cursor` is not a cursor.
        """
        return ListSourceRecordsQuery(
            provider=provider,
            kind=kind,
            text=self.text,
            after=None if self.cursor is None else decode_cursor(self.cursor),
            limit=self.limit,
        )


class SourceRecordsPageResponse(BaseModel):
    """One page of what one source offers for one kind of record."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": LOOKUP_GROUP_EXAMPLE["records"],
                    "next_cursor": Cursor.at_position(20).encode(),
                    "type_ids": LOOKUP_GROUP_EXAMPLE["type_ids"],
                }
            ]
        }
    )

    items: list[LookupRecordResponse] = Field(
        description="This page of records, in the source's own order, best first."
    )
    next_cursor: str | None = Field(
        description="Pass as `cursor` for the next page; null on the last."
    )
    type_ids: list[uuid.UUID] = Field(
        description="The person's item types set up for this source and kind, which "
        + "a record can be added to."
    )

    @classmethod
    def from_page(
        cls, page: SourceRecordsPage, provider: str
    ) -> SourceRecordsPageResponse:
        """Build from a page of records."""
        return cls(
            items=[
                LookupRecordResponse(
                    **CandidateResponse.from_domain(
                        record.candidate, provider
                    ).model_dump(),
                    item_ids=list(record.item_ids),
                    edition_item_ids=list(record.edition_item_ids),
                )
                for record in page.items
            ],
            next_cursor=None if page.next is None else page.next.encode(),
            type_ids=list(page.type_ids),
        )


def _looked_up(record: LookedUpRecord, provider: str) -> LookupRecordResponse:
    return LookupRecordResponse(
        **CandidateResponse.from_domain(record.candidate, provider).model_dump(),
        item_ids=list(record.item_ids),
        edition_item_ids=list(record.edition_item_ids),
    )


RELATED_GROUP_EXAMPLE: dict[str, Any] = {
    "key": "directors",
    "label": "Directed by",
    "kind": "person",
    "kind_label": "People",
    "type_ids": [],
    "records": [
        {
            "external_id": "9340",
            "title": "Lana Wachowski",
            "details": [],
            "image_url": "/api/v1/enrichment/sources/tmdb/images/lana.jpg",
            "url": "https://www.themoviedb.org/person/9340",
            "item_ids": [],
            "edition_item_ids": [],
        }
    ],
}
SOURCE_PICTURE_EXAMPLE: dict[str, Any] = {
    "provider": "tmdb",
    "provider_label": "TMDB",
    "kind": "movie",
    "external_id": "603",
    "image_url": CANDIDATE_EXAMPLE["image_url"],
    "url": CANDIDATE_EXAMPLE["url"],
}


class RelatedGroupResponse(BaseModel):
    """Records the source links to this one, in one group."""

    model_config = ConfigDict(json_schema_extra={"examples": [RELATED_GROUP_EXAMPLE]})

    key: str = Field(description="What links them, as the source says (`cast`).")
    label: str = Field(description="What to call the group (`Cast`, `Part of`).")
    kind: str = Field(description="Key of the kind of every record in the group.")
    kind_label: str = Field(description="What to call that kind of record.")
    type_ids: list[uuid.UUID] = Field(
        description="The person's item types whose saved sources take this kind, "
        + "which a record can be added to."
    )
    records: list[LookupRecordResponse] = Field(
        description="The records, best first, each with the items matched to it."
    )
    total: int | None = Field(
        default=None,
        description="How many the source has, when `records` is only the first of "
        + "them; null when it is all of them.",
    )


class SourcePictureResponse(BaseModel):
    """A picture of the record, or of the same thing at another source."""

    model_config = ConfigDict(json_schema_extra={"examples": [SOURCE_PICTURE_EXAMPLE]})

    provider: str = Field(description="Key of the source the picture is from.")
    provider_label: str = Field(description="What that source is called.")
    kind: str = Field(description="Key of the kind of the record it pictures.")
    external_id: str = Field(description="That source's id for the record.")
    image_url: str = Field(description="Where to load the picture.")
    url: str | None = Field(description="The record's own page at that source.")


class SourceRecordResponse(BaseModel):
    """One record's page: the record, what its source links to it, which are yours."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "provider": "tmdb",
                    "provider_label": "TMDB",
                    "kind": "movie",
                    "kind_label": "Films",
                    "record": {
                        **CANDIDATE_EXAMPLE,
                        "item_ids": [],
                        "edition_item_ids": [],
                    },
                    "summary": "Set in the 22nd century, The Matrix tells the story "
                    + "of a computer hacker.",
                    "type_ids": LOOKUP_GROUP_EXAMPLE["type_ids"],
                    "groups": [RELATED_GROUP_EXAMPLE],
                    "pictures": [SOURCE_PICTURE_EXAMPLE],
                    "notice": {
                        "text": "Data provided by Discogs.",
                        "url": "https://www.discogs.com/release/249504",
                    },
                }
            ]
        }
    )

    provider: str = Field(description="Key of the source.")
    provider_label: str = Field(description="What the source is called.")
    kind: str = Field(description="Key of the kind of record.")
    kind_label: str = Field(description="What to call that kind of record.")
    record: LookupRecordResponse = Field(
        description="The record, with the items already matched to it."
    )
    summary: str | None = Field(
        description="The source's longer description, when it has one."
    )
    type_ids: list[uuid.UUID] = Field(
        description="The person's item types whose saved sources take this kind."
    )
    groups: list[RelatedGroupResponse] = Field(
        description="What the source states is linked to the record, by relation. "
        + "Only facts the source states, never its recommendations."
    )
    pictures: list[SourcePictureResponse] = Field(
        description="The record's own picture first, then the same thing's at the "
        + "other turned-on sources the person's items are matched at."
    )
    notice: DataNoticeResponse | None = Field(
        description="The line to show beside the record's data, or null."
    )

    @classmethod
    def from_view(cls, view: SourceRecordView) -> SourceRecordResponse:
        """Build from a record's page."""
        return cls(
            provider=view.provider,
            provider_label=view.provider_label,
            kind=view.kind,
            kind_label=view.kind_label,
            record=_looked_up(view.record, view.provider),
            summary=view.summary,
            notice=DataNoticeResponse.from_domain(view.notice),
            type_ids=list(view.type_ids),
            groups=[
                RelatedGroupResponse(
                    key=group.key,
                    label=group.label,
                    kind=group.kind,
                    kind_label=group.kind_label,
                    type_ids=list(group.type_ids),
                    records=[_looked_up(r, view.provider) for r in group.records],
                    total=group.total,
                )
                for group in view.groups
            ],
            pictures=[
                SourcePictureResponse(
                    provider=picture.provider,
                    provider_label=picture.provider_label,
                    kind=picture.kind,
                    external_id=picture.external_id,
                    image_url=f"{IMAGE_PATH}/{picture.provider}/images/{picture.image}",
                    url=picture.url,
                )
                for picture in view.pictures
            ],
        )
