"""A collection change and its history entry commit together, in one session."""

import uuid
from typing import TYPE_CHECKING

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.bridges.collection_history import (
    build_collection_history,
)
from app.modules.collections.adapters.persistence.in_memory_connection_lookup import (
    InMemoryConnectionLookup,
)
from app.modules.collections.adapters.persistence.in_memory_definition_checker import (
    InMemoryDefinitionChecker,
)
from app.modules.collections.adapters.persistence.unit_of_work import (
    create_collections_uow,
)
from app.modules.collections.application.create_collection import (
    CreateCollection,
    CreateCollectionCommand,
)
from app.modules.collections.application.delete_collection import (
    DeleteCollection,
    DeleteCollectionCommand,
)
from app.modules.collections.application.purge_deleted_collection import (
    PurgeDeletedCollection,
    PurgeDeletedCollectionCommand,
)
from app.modules.collections.domain.collection_history import CollectionAction
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.paging import PageRequest, SortOrder

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

OWNER = Actor(id=uuid.UUID(int=0xA3), roles=frozenset({"member"}))

pytestmark = pytest.mark.integration


@pytest.fixture
async def session_factory(
    postgres_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions on one connection whose outer transaction is rolled back."""
    engine = create_async_engine(postgres_url)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        yield async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        await transaction.rollback()
    await engine.dispose()


async def test_changes_are_kept_with_the_collection_and_go_with_it(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Created and deleted are in the history; purging forgets them."""
    uow = create_collections_uow(session_factory, build_collection_history)
    guard = InMemoryAccessGuard()
    made = await CreateCollection(
        uow, guard, InMemoryDefinitionChecker(), InMemoryConnectionLookup()
    ).handle(CreateCollectionCommand(name="Watchlist"), OWNER)
    await DeleteCollection(uow, guard).handle(
        DeleteCollectionCommand(collection_id=made.id), OWNER
    )

    async with session_factory() as session:
        history = build_collection_history(session)
        scope = ContentFilter.of(OWNER.id)
        page = await history.page(
            made.id,
            scope=scope,
            page=PageRequest(sort="created_at", order=SortOrder.DESC),
        )
        stranger = await history.page(
            made.id,
            scope=ContentFilter.of(uuid.UUID(int=0xA4)),
            page=PageRequest(sort="created_at", order=SortOrder.DESC),
        )
    assert [e.action for e in page.items] == [
        CollectionAction.DELETED,
        CollectionAction.CREATED,
    ]
    assert stranger.items == []

    await PurgeDeletedCollection(uow, guard).handle(
        PurgeDeletedCollectionCommand(collection_id=made.id), OWNER
    )
    async with session_factory() as session:
        gone = await build_collection_history(session).page(
            made.id,
            scope=scope,
            page=PageRequest(sort="created_at", order=SortOrder.DESC),
        )
    assert gone.items == []
