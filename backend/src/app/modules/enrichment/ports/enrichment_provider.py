from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.modules.enrichment.domain.provider import (
        Candidate,
        EnrichedRecord,
        ProviderImage,
        ProviderInfo,
        SourceRecord,
    )


class EnrichmentProvider(Protocol):
    """An outside source that can find records and return their fields.

    A real provider takes an `OutboundHttp` and never builds its own HTTP client, so
    internal addresses are refused and timeouts and size caps apply. It reports a
    failure with an `OutboundHttpError` mapped onto the application's own errors.
    """

    @property
    def info(self) -> ProviderInfo:
        """Return what the provider is called and what it can search."""
        ...

    @property
    def has_api_key(self) -> bool:
        """Whether a key is set for a source that needs one; never the key itself."""
        ...

    async def search(
        self, kind: str, text: str, *, limit: int = 10, offset: int = 0
    ) -> list[Candidate]:
        """Return up to `limit` records of `kind` matching `text`, best first.

        `offset` skips that many of the best, so a later window follows the first.
        """
        ...

    async def fetch(self, kind: str, external_id: str) -> EnrichedRecord:
        """Return the record with `external_id`, with the provider's own field names."""
        ...

    async def record(self, kind: str, external_id: str) -> SourceRecord:
        """Return the record with `external_id` and the records it is linked to.

        Raises:
            NotFoundError: If there is no such record.
        """
        ...

    async def find(self, kind: str, identifiers: Sequence[str]) -> list[Candidate]:
        """Return the records of `kind` known here by any of the shared `identifiers`.

        None when this source can look a record up by none of them, in which case it
        is not asked anything.
        """
        ...

    async def image(self, ref: str) -> ProviderImage:
        """Return the picture a candidate's `image` reference names.

        Raises:
            NotFoundError: If the reference is not one the source gave, or it has no
                picture.
        """
        ...

    async def large_image(self, ref: str) -> ProviderImage:
        """Return the same picture at the size worth keeping, as a person's own.

        `image` is the small version a result shows; this is the larger one, fetched
        only when a person chooses to keep a picture (see
        `ProviderInfo.pictures_saveable`).

        Raises:
            NotFoundError: If the reference is not one the source gave, or it has no
                picture.
        """
        ...


@runtime_checkable
class AsksAfresh(Protocol):
    """A provider that can ask its source again rather than hand out a kept copy."""

    async def fetch_afresh(self, kind: str, external_id: str) -> EnrichedRecord:
        """Ask the source for the record now, and keep the answer for the next ask."""
        ...


@runtime_checkable
class ReportsAllowance(Protocol):
    """A provider whose source says in its replies how much more it may be asked."""

    def take_wait(self) -> int | None:
        """The seconds to send nothing for, as the last reply showed; told once."""
        ...
