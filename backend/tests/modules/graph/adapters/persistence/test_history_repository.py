"""What every `HistoryRepository` must do, run against each implementation."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from app.modules.graph.adapters.persistence.history_repository import (
    SqlAlchemyHistoryRepository,
)
from app.modules.graph.adapters.persistence.in_memory_history_repository import (
    InMemoryHistoryRepository,
)
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.history import (
    ChangeCause,
    ChangeCount,
    HistoryEntry,
    HistoryKind,
    SubjectKind,
)
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest, SortOrder

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.graph.ports.history_repository import HistoryRepository

OWNER = uuid.UUID(int=1)
ACTOR = Actor(id=OWNER)
EVERYONE = ContentFilter.everyone()


def _item(owner: uuid.UUID = OWNER) -> Node:
    return Node.create(owner_id=owner, name="Alien")


async def lists_an_items_entries_newest_first(repo: HistoryRepository) -> None:
    """Its own changes and its connections', and nobody else's."""
    item, other, unrelated = _item(), _item(), _item()
    edge = Edge.create(
        owner_id=OWNER, source_id=other.id, target_id=item.id, type="signed-by"
    )
    created = HistoryEntry.for_item(
        item, HistoryKind.ITEM_CREATED, ACTOR, {"name": {"new": "Alien"}}
    )
    connected = HistoryEntry.for_connection(edge, HistoryKind.CONNECTION_ADDED, ACTOR)
    elsewhere = HistoryEntry.for_item(unrelated, HistoryKind.ITEM_CREATED, ACTOR)
    for entry in (created, connected, elsewhere):
        await repo.add(entry)

    found = await repo.list_for_item(item.id, scope=EVERYONE)

    assert [entry.id for entry in found] == [connected.id, created.id]
    assert found[1].changes == {"name": {"new": "Alien"}}
    assert found[1].item_ids == (item.id,)
    assert found[0].item_ids == (other.id, item.id)
    assert (found[1].kind, found[1].cause, found[1].actor_id) == (
        created.kind,
        created.cause,
        OWNER,
    )


async def keeps_to_the_scope(repo: HistoryRepository) -> None:
    """Another person's entries are not returned."""
    theirs = _item(owner=uuid.UUID(int=9))
    await repo.add(HistoryEntry.for_item(theirs, HistoryKind.ITEM_CREATED, ACTOR))

    mine = await repo.list_for_item(theirs.id, scope=ContentFilter(user_id=OWNER))
    all_of_it = await repo.list_for_item(theirs.id, scope=EVERYONE)

    assert (len(mine), len(all_of_it)) == (0, 1)


async def purging_an_item_removes_all_that_concerns_it(
    repo: HistoryRepository,
) -> None:
    """Its connections' entries go too; the other item keeps its own."""
    gone, kept = _item(), _item()
    edge = Edge.create(
        owner_id=OWNER, source_id=kept.id, target_id=gone.id, type="signed-by"
    )
    own = HistoryEntry.for_item(kept, HistoryKind.ITEM_CREATED, ACTOR)
    for entry in (
        own,
        HistoryEntry.for_item(gone, HistoryKind.ITEM_CREATED, ACTOR),
        HistoryEntry.for_connection(edge, HistoryKind.CONNECTION_ADDED, ACTOR),
    ):
        await repo.add(entry)

    await repo.purge_for_item(gone.id)

    assert await repo.list_for_item(gone.id, scope=EVERYONE) == []
    assert [e.id for e in await repo.list_for_item(kept.id, scope=EVERYONE)] == [own.id]


async def pages_an_items_entries_by_time(repo: HistoryRepository) -> None:
    """One page at a time, newest first, with the number there are."""
    item = _item()
    entries = []
    for kind in (HistoryKind.ITEM_CREATED, HistoryKind.ITEM_DELETED):
        item.touch()
        entries.append(HistoryEntry.for_item(item, kind, ACTOR))
        await repo.add(entries[-1])
    request = PageRequest(limit=1, sort="created_at", order=SortOrder.DESC)

    first = await repo.page_for_item(item.id, scope=EVERYONE, page=request)
    second = await repo.page_for_item(
        item.id, scope=EVERYONE, page=replace(request, after=first.next)
    )

    assert [e.id for e in first.items] == [entries[1].id]
    assert [e.id for e in second.items] == [entries[0].id]
    assert (first.total, second.next) == (2, None)


async def counts_what_the_person_did_not_do_themselves(repo: HistoryRepository) -> None:
    """Their own edits are left out; everything else counts once per item and group."""
    since = datetime.now(UTC) - timedelta(days=1)
    token = Actor(id=OWNER, grants=frozenset({"items:read"}))
    run = uuid.uuid7()
    imported, enriched, edited, by_hand, by_token, bulk = (_item() for _ in range(6))

    async def add(
        item: Node,
        kind: HistoryKind,
        cause: ChangeCause,
        *,
        actor: Actor = ACTOR,
        run_id: uuid.UUID | None = None,
    ) -> None:
        await repo.add(
            HistoryEntry.for_item(item, kind, actor, cause=cause, run_id=run_id)
        )

    await add(imported, HistoryKind.ITEM_CREATED, ChangeCause.IMPORT)
    await add(imported, HistoryKind.ITEM_UPDATED, ChangeCause.IMPORT)
    await add(imported, HistoryKind.ITEM_UPDATED, ChangeCause.IMPORT)
    await add(enriched, HistoryKind.ITEM_UPDATED, ChangeCause.ENRICHMENT, run_id=run)
    await add(edited, HistoryKind.ITEM_UPDATED, ChangeCause.ENRICHMENT)
    await add(edited, HistoryKind.ITEM_UPDATED, ChangeCause.UNDO)
    assert await repo.has_run(run, scope=ContentFilter.of(OWNER))
    assert not await repo.has_run(run, scope=ContentFilter.of(uuid.uuid7()))
    await add(by_hand, HistoryKind.ITEM_UPDATED, ChangeCause.EDIT)
    await add(by_token, HistoryKind.ITEM_UPDATED, ChangeCause.EDIT, actor=token)
    await add(bulk, HistoryKind.ITEM_DELETED, ChangeCause.BULK, run_id=run)
    theirs = _item(owner=uuid.UUID(int=9))
    await add(
        theirs,
        HistoryKind.ITEM_CREATED,
        ChangeCause.IMPORT,
        actor=Actor(id=uuid.UUID(int=9)),
    )
    edge = Edge.create(
        owner_id=OWNER, source_id=bulk.id, target_id=by_hand.id, type="signed-by"
    )
    await repo.add(
        HistoryEntry.for_connection(
            edge, HistoryKind.CONNECTION_ADDED, ACTOR, cause=ChangeCause.IMPORT
        )
    )

    counts = await repo.count_news_since(
        scope=ContentFilter(user_id=OWNER), since=since
    )

    assert sorted(
        (c.kind.value, c.cause.value, c.via_token, c.items) for c in counts
    ) == [
        ("item.created", "import", False, 1),
        ("item.deleted", "bulk", False, 1),
        ("item.updated", "edit", True, 1),
        ("item.updated", "enrichment", False, 1),
        ("item.updated", "import", False, 1),
    ]
    assert all(isinstance(c, ChangeCount) for c in counts)
    later = await repo.count_news_since(
        scope=ContentFilter(user_id=OWNER), since=datetime.now(UTC) + timedelta(days=1)
    )
    assert later == []


async def pages_a_types_entries_and_forgets_them(repo: HistoryRepository) -> None:
    """A type's history is its own, kept to its owner, and goes with the type."""
    type_a = NodeType.create(owner_id=OWNER, slug="film", label="Film")
    type_b = NodeType.create(owner_id=OWNER, slug="book", label="Book")
    first = HistoryEntry.for_type(
        type_a,
        SubjectKind.NODE_TYPE,
        HistoryKind.TYPE_CREATED,
        ACTOR,
        {"label": {"new": "Film"}},
    )
    second = HistoryEntry.for_type(
        type_a,
        SubjectKind.NODE_TYPE,
        HistoryKind.TYPE_UPDATED,
        ACTOR,
        {"label": {"old": "Film", "new": "Movie"}},
    )
    second = replace(second, at=first.at + timedelta(seconds=1))
    other = HistoryEntry.for_type(
        type_b, SubjectKind.NODE_TYPE, HistoryKind.TYPE_CREATED, ACTOR, {}
    )
    for entry in (first, second, other):
        await repo.add(entry)
    request = PageRequest(limit=10, after=None, sort="created_at", order=SortOrder.DESC)

    page = await repo.page_for_subject(
        SubjectKind.NODE_TYPE, type_a.id, scope=EVERYONE, page=request
    )
    wrong_kind = await repo.page_for_subject(
        SubjectKind.EDGE_TYPE, type_a.id, scope=EVERYONE, page=request
    )
    strangers = await repo.page_for_subject(
        SubjectKind.NODE_TYPE,
        type_a.id,
        scope=ContentFilter(user_id=uuid.UUID(int=9)),
        page=request,
    )
    await repo.purge_for_subject(type_a.id)
    after = await repo.page_for_subject(
        SubjectKind.NODE_TYPE, type_a.id, scope=EVERYONE, page=request
    )
    kept = await repo.page_for_subject(
        SubjectKind.NODE_TYPE, type_b.id, scope=EVERYONE, page=request
    )

    assert [e.id for e in page.items] == [second.id, first.id]
    assert page.items[0].item_ids == ()
    assert (wrong_kind.items, strangers.items, after.items) == ([], [], [])
    assert [e.id for e in kept.items] == [other.id]


async def gets_one_entry_and_keeps_what_it_undoes(repo: HistoryRepository) -> None:
    """Within the scope, with the entry an undo puts back."""
    item = _item()
    earlier = HistoryEntry.for_item(
        item, HistoryKind.ITEM_UPDATED, ACTOR, {"name": {"old": "A", "new": "B"}}
    )
    undo = HistoryEntry.for_item(
        item,
        HistoryKind.ITEM_UPDATED,
        ACTOR,
        {"name": {"old": "B", "new": "A"}},
        cause=ChangeCause.UNDO,
        undoes=earlier.id,
    )
    await repo.add(earlier)
    await repo.add(undo)

    found = await repo.get(undo.id, scope=EVERYONE)
    plain = await repo.get(earlier.id, scope=ContentFilter(user_id=OWNER))
    stranger = await repo.get(earlier.id, scope=ContentFilter(user_id=uuid.UUID(int=9)))
    missing = await repo.get(uuid.uuid7(), scope=EVERYONE)

    assert found is not None
    assert (found.undoes, found.cause) == (earlier.id, ChangeCause.UNDO)
    assert plain is not None
    assert plain.undoes is None
    assert (stranger, missing) == (None, None)


async def lists_one_runs_entries_oldest_first(repo: HistoryRepository) -> None:
    """Only that run's, and only within the scope."""
    run, other = uuid.uuid7(), uuid.uuid7()
    first, second, third = _item(), _item(), _item()
    mine = [
        HistoryEntry.for_item(
            item, HistoryKind.ITEM_UPDATED, ACTOR, cause=ChangeCause.BULK, run_id=run
        )
        for item in (first, second)
    ]
    elsewhere = HistoryEntry.for_item(
        third, HistoryKind.ITEM_UPDATED, ACTOR, cause=ChangeCause.BULK, run_id=other
    )
    theirs = HistoryEntry.for_item(
        _item(owner=uuid.UUID(int=9)),
        HistoryKind.ITEM_UPDATED,
        ACTOR,
        cause=ChangeCause.BULK,
        run_id=run,
    )
    for entry in (*mine, elsewhere, theirs):
        await repo.add(entry)

    found = await repo.list_for_run(run, scope=ContentFilter(user_id=OWNER))

    assert [entry.id for entry in found] == [entry.id for entry in mine]
    assert len(await repo.list_for_run(run, scope=EVERYONE)) == 3


async def keeps_what_a_file_was_attached_to(repo: HistoryRepository) -> None:
    """A file's entry says which item or connection it was on."""
    item = _item()
    target = uuid.uuid7()
    entry = HistoryEntry.for_media(
        uuid.uuid7(),
        OWNER,
        (item.id,),
        HistoryKind.MEDIA_ADDED,
        ACTOR,
        {"filename": {"new": "a.jpg"}},
        datetime.now(UTC),
        target_id=target,
    )
    await repo.add(entry)

    found = await repo.get(entry.id, scope=EVERYONE)

    assert found is not None
    assert found.target_id == target


async def finds_a_group_as_it_finds_a_run(repo: HistoryRepository) -> None:
    """An applied review's entries share a group, found by the same call as a run."""
    group = uuid.uuid7()
    item = _item()
    entry = HistoryEntry.for_item(
        item,
        HistoryKind.ITEM_UPDATED,
        ACTOR,
        cause=ChangeCause.ENRICHMENT,
        group_id=group,
    )
    link = HistoryEntry.for_link(
        uuid.uuid7(),
        OWNER,
        item.id,
        HistoryKind.LINK_ADDED,
        ACTOR,
        {"provider": {"new": "films"}},
        datetime.now(UTC),
        group_id=group,
    )
    plain = HistoryEntry.for_item(item, HistoryKind.ITEM_UPDATED, ACTOR)
    for added in (entry, link, plain):
        await repo.add(added)

    found = await repo.list_for_run(group, scope=ContentFilter(user_id=OWNER))
    kept = await repo.get(entry.id, scope=EVERYONE)

    assert {found_entry.id for found_entry in found} == {entry.id, link.id}
    assert kept is not None
    assert (kept.group_id, kept.run_id) == (group, None)


SCENARIOS = (
    lists_an_items_entries_newest_first,
    keeps_to_the_scope,
    purging_an_item_removes_all_that_concerns_it,
    pages_an_items_entries_by_time,
    counts_what_the_person_did_not_do_themselves,
    pages_a_types_entries_and_forgets_them,
    gets_one_entry_and_keeps_what_it_undoes,
    lists_one_runs_entries_oldest_first,
    keeps_what_a_file_was_attached_to,
    finds_a_group_as_it_finds_a_run,
)


@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_in_memory_history(
    scenario: Callable[[HistoryRepository], Awaitable[None]],
) -> None:
    """The in-memory implementation, every scenario."""
    await scenario(InMemoryHistoryRepository())


@pytest.mark.integration
@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_postgres_history(
    scenario: Callable[[HistoryRepository], Awaitable[None]],
    db_session: AsyncSession,
) -> None:
    """The Postgres implementation, the same scenarios."""
    await scenario(SqlAlchemyHistoryRepository(db_session))
