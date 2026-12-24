"""Putting back a change to an item's match to a source, only while it is as it was."""

import uuid

from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_link_history import (
    InMemoryLinkHistory,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.application.undo_link_change import (
    Left,
    UndoLinkChange,
    UndoLinkChangeCommand,
    UndoLinkOutcome,
)
from app.modules.enrichment.domain import link_history
from app.modules.enrichment.domain.enrichment_link import EnrichmentLink
from app.modules.enrichment.domain.link_history import LinkAction, LinkChange, Origin
from app.modules.enrichment.ports.item_types import ItemType, TypeRef
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
ITEM = uuid.UUID(int=0x11)
FILM = TypeRef(
    id=uuid.UUID(int=0x21), slug="film", parent_id=None, field_keys=frozenset()
)
SCOPE = ContentFilter.of(ALICE.id)
ENTRY = uuid.UUID(int=0xE1)
RUN = uuid.UUID(int=0xB1)


class _World:
    def __init__(self, *, item: bool = True) -> None:
        self.history = InMemoryLinkHistory()
        self.repos = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
            history=self.history,
        )
        item_types = InMemoryItemTypes()
        item_types.add_type(ALICE.id, FILM)
        if item:
            item_types.add_item(ALICE.id, ITEM, ItemType(type=FILM))
        self.undo = UndoLinkChange(
            create_in_memory_enrichment_uow(self.repos),
            InMemoryAccessGuard(),
            item_types,
        )

    async def hold(self, **fields: str) -> EnrichmentLink:
        link = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", fields)
        await self.repos.links.add(link)
        return link

    async def link(self) -> EnrichmentLink | None:
        return await self.repos.links.get_for_item(ITEM, "films", scope=SCOPE)

    async def put_back(self, change: LinkChange) -> UndoLinkOutcome:
        return await self.undo.handle(
            UndoLinkChangeCommand(
                entry_id=ENTRY,
                action=change.action,
                link_id=change.link_id,
                item_id=ITEM,
                changes=change.changes,
                run_id=RUN,
            ),
            ALICE,
        )

    def recorded(self) -> list[LinkChange]:
        return [change for change, _ in self.history.recorded]


async def test_a_link_that_was_made_is_removed_while_it_is_as_it_was_made() -> None:
    """The undo takes it away and says which entry it put back."""
    world = _World()
    link = await world.hold(title="h1")

    outcome = await world.put_back(link_history.added(link))

    assert outcome == UndoLinkOutcome(reversed=True)
    assert await world.link() is None
    [removal] = world.recorded()
    assert removal.action is LinkAction.REMOVED
    assert removal.origin == Origin(cause="undo", run_id=RUN, undoes=ENTRY)


async def test_a_link_filled_from_since_is_left_when_its_making_is_undone() -> None:
    """What the person has done with the link since is theirs."""
    world = _World()
    link = await world.hold(title="h1")
    change = link_history.added(link)
    link.record_fetch("m1", {"title": "h1", "year": "h2"})
    await world.repos.links.save(link)

    outcome = await world.put_back(change)

    assert outcome.skipped == (("link", Left.CHANGED_SINCE),)
    assert await world.link() is link
    assert world.recorded() == []


async def test_a_link_that_has_gone_cannot_have_its_making_undone() -> None:
    """Nothing is there to remove."""
    world = _World()
    link = await world.hold()
    change = link_history.added(link)
    await world.repos.links.remove(link)

    outcome = await world.put_back(change)

    assert outcome.skipped == (("link", Left.CHANGED_SINCE),)


async def test_a_link_that_was_removed_comes_back_as_it_was() -> None:
    """The same link, with its id, record and digests."""
    world = _World()
    link = await world.hold(title="h1")
    link.know(["imdb:tt1"])
    link.remember({"genres": ["g1"]})
    link.see_picture("pic")
    change = link_history.removed(link)
    await world.repos.links.remove(link)

    outcome = await world.put_back(change)

    assert outcome == UndoLinkOutcome(reversed=True)
    back = await world.link()
    assert back is not None
    assert back.id == link.id
    assert back.state() == link.state()
    [made] = world.recorded()
    assert made.action is LinkAction.ADDED
    assert made.origin.undoes == ENTRY


async def test_a_removed_link_is_not_made_again_over_one_made_since() -> None:
    """The person matched the item again by hand; that match stays."""
    world = _World()
    link = await world.hold(title="h1")
    change = link_history.removed(link)
    await world.repos.links.remove(link)
    again = await world.hold()

    outcome = await world.put_back(change)

    assert outcome.skipped == (("link", Left.CHANGED_SINCE),)
    assert await world.link() is again


async def test_a_removed_link_of_an_item_that_has_gone_is_not_made_again() -> None:
    """There is no item to match."""
    world = _World(item=False)
    link = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    change = link_history.removed(link)

    outcome = await world.put_back(change)

    assert outcome.skipped == (("link", Left.CHANGED_SINCE),)
    assert await world.link() is None


async def test_an_entry_that_names_no_source_is_left() -> None:
    """Without the source there is no link to make."""
    world = _World()
    link = EnrichmentLink.create(ALICE.id, ITEM, "films", "movie", "m1", {})
    change = link_history.removed(link)
    change.changes.pop("provider")

    outcome = await world.put_back(change)

    assert outcome.skipped == (("link", Left.CHANGED_SINCE),)


async def test_a_change_to_a_link_is_put_back_value_by_value() -> None:
    """What was filled is forgotten again, and nothing else is touched."""
    world = _World()
    link = await world.hold(title="h1")
    before = link.state()
    link.record_apply("movie", "m1", {"year": "h2"})
    change = link_history.updated(before, link)
    assert change is not None

    outcome = await world.put_back(change)

    assert "fields.year" in outcome.restored
    held = await world.link()
    assert held is not None
    assert held.fields == {"title": "h1"}
    assert [c.action for c in world.recorded()] == [LinkAction.UPDATED]


async def test_a_value_changed_again_since_is_left_and_the_rest_put_back() -> None:
    """Only the values still as the change left them go back."""
    world = _World()
    link = await world.hold(title="h1")
    before = link.state()
    link.record_apply("movie", "m1", {"year": "h2", "length": "h3"})
    change = link_history.updated(before, link)
    assert change is not None
    link.record_fetch("m1", {**link.fields, "length": "h4"})
    await world.repos.links.save(link)

    outcome = await world.put_back(change)

    assert "fields.year" in outcome.restored
    assert ("fields.length", Left.CHANGED_SINCE) in outcome.skipped
    held = await world.link()
    assert held is not None
    assert held.fields == {"title": "h1", "length": "h4"}


async def test_a_change_to_a_link_that_has_gone_cannot_be_put_back() -> None:
    """Nothing is left to put values on."""
    world = _World()
    link = await world.hold(title="h1")
    before = link.state()
    link.record_apply("movie", "m1", {"year": "h2"})
    change = link_history.updated(before, link)
    assert change is not None
    await world.repos.links.remove(link)

    outcome = await world.put_back(change)

    assert outcome.skipped == (("link", Left.CHANGED_SINCE),)
    assert world.recorded() == []


async def test_a_change_that_nothing_still_holds_records_nothing() -> None:
    """If every value moved on, there is nothing to put back or record."""
    world = _World()
    link = await world.hold(title="h1")
    before = link.state()
    link.record_apply("movie", "m1", {"year": "h2"})
    change = link_history.updated(before, link)
    assert change is not None
    link.forget("year")
    link.record_fetch("m1", {"title": "h1", "year": "h9"})
    await world.repos.links.save(link)

    outcome = await world.put_back(change)

    assert outcome.restored == ()
    assert world.recorded() == []
