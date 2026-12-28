from typing import TYPE_CHECKING

from app.shared_kernel.errors import ConflictError

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection
    from datetime import datetime

    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryEnrichmentLinkRepository:
    """Dict-backed `EnrichmentLinkRepository` for tests."""

    def __init__(self) -> None:
        self._links: dict[uuid.UUID, EnrichmentLink] = {}

    async def add(self, link: EnrichmentLink) -> None:
        """Add a new link, refusing a second one for the same item and provider."""
        if any(
            (other.owner_id, other.item_id, other.provider)
            == (link.owner_id, link.item_id, link.provider)
            for other in self._links.values()
        ):
            msg = "This item is already matched to a record from that source."
            raise ConflictError(msg)
        self._links[link.id] = link

    async def save(self, link: EnrichmentLink) -> None:
        """Persist changes to an existing link."""
        self._links[link.id] = link

    async def forget_kept_before(self, provider: str, before: datetime) -> int:
        """Forget records read before `before` on every link to `provider`."""
        gone = 0
        for link in self._links.values():
            read_at = link.kept.read_at if link.kept is not None else None
            if link.provider == provider and read_at is not None and read_at < before:
                link.drop_kept()
                gone += 1
        return gone

    async def remove(self, link: EnrichmentLink) -> None:
        """Delete a link."""
        self._links.pop(link.id, None)

    async def purge_for_item(self, item_id: uuid.UUID) -> None:
        """Delete every link of an item that is being hard-deleted."""
        self._links = {
            link_id: link
            for link_id, link in self._links.items()
            if link.item_id != item_id
        }

    async def get_for_item(
        self, item_id: uuid.UUID, provider: str, *, scope: ContentFilter
    ) -> EnrichmentLink | None:
        """Return the item link to `provider`, or `None`."""
        return next(
            (
                link
                for link in self._links.values()
                if (link.item_id, link.provider) == (item_id, provider)
                and scope.covers(link.owner_id)
            ),
            None,
        )

    async def list_pictured(
        self, item_ids: Collection[uuid.UUID], *, scope: ContentFilter
    ) -> dict[uuid.UUID, list[EnrichmentLink]]:
        """Return each item's links that offer a picture, ordered by provider."""
        wanted = set(item_ids)
        found: dict[uuid.UUID, list[EnrichmentLink]] = {}
        for link in sorted(self._links.values(), key=lambda link: link.provider):
            if link.item_id in wanted and link.image and scope.covers(link.owner_id):
                found.setdefault(link.item_id, []).append(link)
        return found

    async def list_linked_items(
        self, *, scope: ContentFilter
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Return each owner and item with at least one link, once, by item id."""
        found = {
            (link.owner_id, link.item_id)
            for link in self._links.values()
            if link.owner_id is not None and scope.covers(link.owner_id)
        }
        return sorted(found, key=lambda pair: pair[1])

    async def list_for_item(
        self, item_id: uuid.UUID, *, scope: ContentFilter
    ) -> list[EnrichmentLink]:
        """Return every link the item has, ordered by provider."""
        found = (
            link
            for link in self._links.values()
            if link.item_id == item_id and scope.covers(link.owner_id)
        )
        return sorted(found, key=lambda link: link.provider)

    async def list_for_records(
        self, provider: str, external_ids: Collection[str], *, scope: ContentFilter
    ) -> dict[str, list[EnrichmentLink]]:
        """Return the links to each of several records of one provider, in one read."""
        wanted = set(external_ids)
        found: dict[str, list[EnrichmentLink]] = {}
        for link in self._links.values():
            if (
                link.provider == provider
                and link.external_id in wanted
                and scope.covers(link.owner_id)
            ):
                found.setdefault(link.external_id, []).append(link)
        return found

    async def list_for_identifiers(
        self, identifiers: Collection[str], *, scope: ContentFilter
    ) -> dict[str, list[EnrichmentLink]]:
        """Return the links sharing each of some identifiers, whatever their source."""
        wanted = set(identifiers)
        found: dict[str, list[EnrichmentLink]] = {}
        for link in sorted(self._links.values(), key=lambda link: link.id):
            if not scope.covers(link.owner_id):
                continue
            for shared in wanted & set(link.identifiers):
                found.setdefault(shared, []).append(link)
        return found

    async def list_for_record(
        self, provider: str, external_id: str, *, scope: ContentFilter
    ) -> list[EnrichmentLink]:
        """Return every link to one record."""
        return [
            link
            for link in self._links.values()
            if (link.provider, link.external_id) == (provider, external_id)
            and scope.covers(link.owner_id)
        ]
