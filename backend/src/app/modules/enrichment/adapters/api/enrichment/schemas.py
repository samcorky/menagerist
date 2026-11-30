from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind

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
