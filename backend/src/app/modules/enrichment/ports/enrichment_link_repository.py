from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.shared_kernel.content_filter import ContentFilter


class EnrichmentLinkRepository(Protocol):
    """Access to enrichment links, independent of storage backend."""

    async def add(self, link: EnrichmentLink) -> None:
        """Add a new link.

        Raises:
            ConflictError: If the item already has a link to that provider.
        """
        ...

    async def save(self, link: EnrichmentLink) -> None:
        """Persist changes to an existing link."""
        ...

    async def remove(self, link: EnrichmentLink) -> None:
        """Delete a link, so the item is no longer matched to that record."""
        ...

    async def forget_kept_before(self, provider: str, before: datetime) -> int:
        """Forget, on every person's links to `provider`, records read before `before`.

        Returns how many links forgot theirs. It is not part of any link's history.
        """
        ...

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Delete every link of an item that is being hard-deleted, whoever owns it."""
        ...

    async def get_for_item(
        self, item_id: uuid.UUID, provider: str, *, scope: ContentFilter
    ) -> EnrichmentLink | None:
        """Return the item link to `provider`, or `None`."""
        ...

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[EnrichmentLink]:
        """Return every link the item has, ordered by provider."""
        ...

    async def list_pictured(
        self, item_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, list[EnrichmentLink]]:
        """Return each item's links that offer a picture, ordered by provider.

        One read for every item. An item with no such link is absent.
        """
        ...

    async def list_linked_items(
        self, *, scope: ContentFilter
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Return each owner and item with at least one link, once, by item id.

        Item ids are time-ordered, so the oldest items come first. For the scheduled
        check, which passes the scope covering everyone.
        """
        ...

    async def list_for_record(
        self, provider: str, external_id: str, *, scope: ContentFilter
    ) -> list[EnrichmentLink]:
        """Return every link to one record, so a changed record finds its items."""
        ...

    async def list_for_identifiers(
        self, identifiers: Collection[str], *, scope: ContentFilter
    ) -> dict[str, list[EnrichmentLink]]:
        """Return the links sharing each of some identifiers, whatever their source.

        An identifier no link has is absent from the result.
        """
        ...

    async def list_for_records(
        self, provider: str, external_ids: Collection[str], *, scope: ContentFilter
    ) -> dict[str, list[EnrichmentLink]]:
        """Return the links to each of several records of one provider, in one read.

        A record with no link is absent from the result.
        """
        ...
