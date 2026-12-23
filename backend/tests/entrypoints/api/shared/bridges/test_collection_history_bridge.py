"""A collection's changes, kept in the shared history the graph owns."""

import uuid
from datetime import UTC, datetime

from app.entrypoints.api.shared.bridges.collection_history import GraphCollectionHistory
from app.modules.collections.domain.collection_history import (
    CollectionAction,
    CollectionCause,
    CollectionChange,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
)
from app.modules.graph.domain.history import HistoryKind, SubjectKind
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest

OWNER = uuid.UUID(int=1)
ACTOR = Actor(id=OWNER, roles=frozenset({"member"}))


def _change(collection_id: uuid.UUID, action: CollectionAction) -> CollectionChange:
    return CollectionChange(
        action=action,
        collection_id=collection_id,
        owner_id=OWNER,
        changes={"name": {"new": "Watchlist"}},
        at=datetime.now(UTC),
    )


async def test_a_change_is_kept_as_an_entry_about_the_collection() -> None:
    """The entry is owned by the collection's owner and concerns no item."""
    repos = build_in_memory_graph_repos()
    history = GraphCollectionHistory(repos)
    collection_id = uuid.uuid7()

    await history.record(_change(collection_id, CollectionAction.CREATED), ACTOR)

    assert repos.history is not None
    page = await repos.history.page_for_subject(
        SubjectKind.COLLECTION,
        collection_id,
        scope=ContentFilter.of(OWNER),
        page=PageRequest(),
    )
    (entry,) = page.items
    assert (entry.kind, entry.owner_id, entry.item_ids) == (
        HistoryKind.COLLECTION_CREATED,
        OWNER,
        (),
    )


async def test_entries_are_read_back_as_the_collections_own() -> None:
    """In the owner's scope only."""
    history = GraphCollectionHistory(build_in_memory_graph_repos())
    collection_id = uuid.uuid7()
    await history.record(_change(collection_id, CollectionAction.UPDATED), ACTOR)

    mine = await history.page(
        collection_id, scope=ContentFilter.of(OWNER), page=PageRequest()
    )
    theirs = await history.page(
        collection_id, scope=ContentFilter.of(uuid.UUID(int=2)), page=PageRequest()
    )

    (entry,) = mine.items
    assert (entry.action, entry.cause) == (
        CollectionAction.UPDATED,
        CollectionCause.EDIT,
    )
    assert theirs.items == []


async def test_purging_forgets_the_collections_entries() -> None:
    """Only that collection's."""
    history = GraphCollectionHistory(build_in_memory_graph_repos())
    gone, kept = uuid.uuid7(), uuid.uuid7()
    for collection_id in (gone, kept):
        await history.record(_change(collection_id, CollectionAction.CREATED), ACTOR)

    await history.purge(gone)

    scope = ContentFilter.of(OWNER)
    assert (await history.page(gone, scope=scope, page=PageRequest())).items == []
    assert len((await history.page(kept, scope=scope, page=PageRequest())).items) == 1


async def test_without_a_history_nothing_is_kept_or_read() -> None:
    """A graph with no history makes these no-ops."""
    repos = build_in_memory_graph_repos()
    repos.history = None
    history = GraphCollectionHistory(repos)
    collection_id = uuid.uuid7()

    await history.record(_change(collection_id, CollectionAction.CREATED), ACTOR)
    await history.purge(collection_id)

    page = await history.page(
        collection_id, scope=ContentFilter.of(OWNER), page=PageRequest()
    )
    assert page.items == []


async def test_one_entry_is_read_back_only_for_its_own_collection() -> None:
    """`get` finds an entry in scope, and nothing for another subject or scope."""
    history = GraphCollectionHistory(build_in_memory_graph_repos())
    collection_id = uuid.uuid7()
    await history.record(_change(collection_id, CollectionAction.UPDATED), ACTOR)
    page = await history.page(
        collection_id, scope=ContentFilter.of(OWNER), page=PageRequest()
    )
    entry_id = page.items[0].id

    assert await history.get(collection_id, entry_id, scope=ContentFilter.of(OWNER))
    assert (
        await history.get(uuid.uuid7(), entry_id, scope=ContentFilter.of(OWNER))
    ) is None
    assert (
        await history.get(
            collection_id, entry_id, scope=ContentFilter.of(uuid.UUID(int=2))
        )
    ) is None
    assert (
        await history.get(collection_id, uuid.uuid7(), scope=ContentFilter.of(OWNER))
    ) is None


async def test_an_entry_of_another_kind_of_subject_is_not_found_here() -> None:
    """The id of an entry about something else does not open."""
    repos = build_in_memory_graph_repos()
    history = GraphCollectionHistory(repos)
    other = uuid.uuid7()
    await history.record(_change(other, CollectionAction.UPDATED), ACTOR)
    assert repos.history is not None
    stored = await repos.history.page_for_subject(
        SubjectKind.COLLECTION, other, scope=ContentFilter.of(OWNER), page=PageRequest()
    )
    entry_id = stored.items[0].id

    assert (
        await history.get(uuid.uuid7(), entry_id, scope=ContentFilter.of(OWNER)) is None
    )


async def test_without_a_history_no_entry_is_found() -> None:
    """A graph with no history has nothing to get."""
    repos = build_in_memory_graph_repos()
    repos.history = None

    assert (
        await GraphCollectionHistory(repos).get(
            uuid.uuid7(), uuid.uuid7(), scope=ContentFilter.of(OWNER)
        )
    ) is None
