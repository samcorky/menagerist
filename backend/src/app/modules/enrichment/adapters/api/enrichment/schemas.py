from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.enrichment.application.link_item import LinkItemCommand
from app.modules.enrichment.application.search_candidates import SearchCandidatesQuery
from app.modules.enrichment.application.set_type_sources import (
    SetTypeSourcesCommand,
    SourceChoice,
)
from app.platform.request_model import RequestModel

if TYPE_CHECKING:
    import uuid

    from app.modules.enrichment.application.list_item_sources import ItemSource
    from app.modules.enrichment.application.type_sources import TypeSourceView
    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.modules.enrichment.domain.provider import (
        Candidate,
        ProviderInfo,
        RecordKind,
    )

PROVIDER_EXAMPLE: dict[str, Any] = {
    "key": "tmdb",
    "label": "The Movie Database",
    "needs_api_key": True,
    "kinds": [
        {"key": "movie", "label": "Movies"},
        {"key": "person", "label": "People"},
    ],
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

    @classmethod
    def from_domain(cls, info: ProviderInfo) -> EnrichmentProviderResponse:
        """Build from a provider's description. No key or setting value is included."""
        return cls(
            key=info.key,
            label=info.label,
            needs_api_key=info.needs_api_key,
            kinds=[RecordKindResponse.from_domain(kind) for kind in info.kinds],
        )


TYPE_SOURCE_EXAMPLE: dict[str, Any] = {
    "provider": "tmdb",
    "provider_label": "The Movie Database",
    "kind": "movie",
    "kind_label": "Movies",
    "mapping": {"release_year": "year"},
    "enabled": True,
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


class SetTypeSourcesRequest(RequestModel):
    """The whole list of sources for an item type; it replaces what was there."""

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
                SourceChoice(provider=s.provider, kind=s.kind, mapping=s.mapping)
                for s in self.sources
            ],
        )


ITEM_SOURCE_LINK_EXAMPLE: dict[str, Any] = {
    "external_id": "603",
    "kind": "movie",
    "fetched_at": "2026-11-30T12:00:00Z",
}
ITEM_SOURCE_EXAMPLE: dict[str, Any] = {
    "provider": "tmdb",
    "provider_label": "The Movie Database",
    "kind": "movie",
    "kind_label": "Movies",
    "link": ITEM_SOURCE_LINK_EXAMPLE,
}


class ItemSourceLinkResponse(BaseModel):
    """The outside record an item is matched to."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [ITEM_SOURCE_LINK_EXAMPLE]}
    )

    external_id: str = Field(description="The source's own id for the record.")
    kind: str = Field(description="Key of the kind of record.")
    fetched_at: datetime = Field(description="When the record was last fetched.")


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

    @classmethod
    def from_domain(cls, source: ItemSource) -> ItemSourceResponse:
        """Build from an item source."""
        link = source.link
        return cls(
            provider=source.provider,
            provider_label=source.provider_label,
            kind=source.kind,
            kind_label=source.kind_label,
            link=None
            if link is None
            else ItemSourceLinkResponse(
                external_id=link.external_id,
                kind=link.kind,
                fetched_at=link.fetched_at,
            ),
        )


CANDIDATE_EXAMPLE: dict[str, Any] = {
    "external_id": "603",
    "title": "The Matrix",
    "subtitle": "1999",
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

    def to_query(self, item_id: uuid.UUID) -> SearchCandidatesQuery:
        """Convert to the application query."""
        return SearchCandidatesQuery(
            item_id=item_id, provider=self.provider, text=self.text
        )


class CandidateResponse(BaseModel):
    """One record a source offers as a match."""

    model_config = ConfigDict(json_schema_extra={"examples": [CANDIDATE_EXAMPLE]})

    external_id: str = Field(description="The source's own id for the record.")
    title: str = Field(description="What the record is called.")
    subtitle: str | None = Field(
        description="A detail that tells similar records apart, such as a year."
    )

    @classmethod
    def from_domain(cls, candidate: Candidate) -> CandidateResponse:
        """Build from a search result."""
        return cls(
            external_id=candidate.external_id,
            title=candidate.title,
            subtitle=candidate.subtitle,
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
        external_id=link.external_id, kind=link.kind, fetched_at=link.fetched_at
    )
