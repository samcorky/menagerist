import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from app.modules.enrichment.application.item_candidates import ItemCandidates
from app.modules.enrichment.application.look_up_records import (
    MAX_TEXT_LENGTH,
    LookedUpRecord,
    looked_up,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.type_sources import kind_for_item

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.item_types import ItemTypes  # noqa: TC001

# Needed at runtime: the CQRS signature test evaluates __init__ annotations.
from app.modules.enrichment.ports.provider_settings import ProviderSettings  # noqa: TC001
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access import Access, Content
from app.shared_kernel.cqrs import QueryHandler
from app.shared_kernel.errors import NotFoundError, ValidationError
from app.shared_kernel.paging import Cursor

if TYPE_CHECKING:
    from app.modules.enrichment.application.registry import ProviderRegistry
    from app.shared_kernel.access_guard import AccessGuard
    from app.shared_kernel.actor import Actor

# A page is at most one of a source's own pages, since each is a request to it.
MAX_RECORDS_PER_PAGE: Final = 20
# How far into a source's answer a person can page; past that, a better search helps.
MAX_POSITION: Final = 200


@dataclass(kw_only=True)
class ListSourceRecordsQuery:
    """Request for one page of what one source offers for one kind of record."""

    provider: str
    kind: str
    text: str
    after: Cursor | None = None
    limit: int = MAX_RECORDS_PER_PAGE
    # The item a record is being found for, which applies its rules.
    item_id: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class SourceRecordsPage:
    """One page of a source's records, and which of the person's types take them."""

    items: list[LookedUpRecord]
    next: Cursor | None
    type_ids: tuple[uuid.UUID, ...]


class ListSourceRecords(
    QueryHandler[EnrichmentRepos, ListSourceRecordsQuery, SourceRecordsPage]
):
    """Page through one source's records of one kind, best first, as the source ranks.

    The lookup shows the first few of each kind; this is the rest of one kind. The
    order is the source's own, so the cursor holds the source's position. Each record
    says which of the person's items are already matched to it. Nothing is created or
    linked, and a source that is off, or a kind it does not have, is not found.

    For an item (`item_id`), the kind must be the one its type uses at the source, and
    what may be offered is decided as on the item page (`ItemCandidates`): a record
    ruled out for the item, or stating an id that contradicts its links, is left out.
    The cursor still counts the source's own positions, so a page left short by them
    still points at the next.
    """

    access: ClassVar[Access] = Content(EnrichmentPermission.SOURCE_READ)

    def __init__(
        self,
        repos: EnrichmentRepos,
        guard: AccessGuard,
        registry: ProviderRegistry,
        settings: ProviderSettings,
        item_types: ItemTypes,
    ) -> None:
        super().__init__(repos, guard)
        self._registry = registry
        self._settings = settings
        self._item_types = item_types

    async def _handle(
        self, query: ListSourceRecordsQuery, actor: Actor
    ) -> SourceRecordsPage:
        """Return the page, with the cursor of the next while the source has more."""
        text = query.text.strip()[:MAX_TEXT_LENGTH]
        if not text:
            raise ValidationError("Enter something to look up.")
        position = 0 if query.after is None else query.after.position()
        if position > MAX_POSITION:
            msg = f"A source can be paged at most {MAX_POSITION} records in."
            raise ValidationError(msg)
        scope = self.scope(actor)
        if query.item_id is not None:
            kind = await kind_for_item(
                self._repos, self._item_types, query.item_id, query.provider, scope
            )
            if kind != query.kind:
                msg = f"This item's type looks for '{kind}' at '{query.provider}'."
                raise ValidationError(msg)
        enabled = {p.info.key: p for p in await self._registry.enabled(self._settings)}
        provider = enabled.get(query.provider)
        if provider is None or provider.info.kind(query.kind) is None:
            msg = f"No turned-on source offers '{query.kind}' at '{query.provider}'."
            raise NotFoundError(msg)
        size = max(1, min(query.limit, MAX_RECORDS_PER_PAGE))
        # One more than the page, to tell the last page from a full one.
        found = await provider.search(query.kind, text, limit=size + 1, offset=position)
        offered = found
        if query.item_id is not None:
            context = await ItemCandidates.load(self._repos, query.item_id, scope)
            offered = await context.offerable(provider, query.kind, found)
        shown = offered[:size]
        # The next page starts at the first record offered but not shown; with none,
        # past all that was read, as records left out still took the source's places.
        read = found.index(offered[size]) if len(offered) > size else len(found)
        records = await looked_up(
            self._repos, provider.info.key, query.kind, shown, scope
        )
        type_ids = tuple(
            source.type_id
            for source in await self._repos.type_sources.list_all(scope=scope)
            if (source.provider, source.kind) == (query.provider, query.kind)
        )
        more = len(found) > size and position + read <= MAX_POSITION
        return SourceRecordsPage(
            items=records,
            next=Cursor.at_position(position + read) if more else None,
            type_ids=type_ids,
        )
