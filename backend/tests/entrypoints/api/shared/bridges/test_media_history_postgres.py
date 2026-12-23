"""A file change and its history entry commit together, in one session."""

import uuid
from typing import TYPE_CHECKING

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.entrypoints.api.shared.bridges.media_history import build_item_history
from app.modules.graph.adapters.persistence.unit_of_work import build_graph_repos
from app.modules.graph.domain.history import HistoryKind
from app.modules.graph.domain.node import Node
from app.modules.media.adapters.persistence.unit_of_work import (
    build_media_repos,
    create_media_uow,
)
from app.modules.media.application.update_media import UpdateMedia, UpdateMediaCommand
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import AttachmentTarget, MediaAttachment
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncSession

OWNER = uuid.UUID(int=0xA2)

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


async def test_a_rename_is_in_the_items_history(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A rename is in the items history."""
    node = Node.create(owner_id=OWNER, name="Item", type=None)
    asset = MediaAsset.create(
        owner_id=OWNER,
        filename="a.jpg",
        content_type="image/jpeg",
        size=3,
        sha256="x",
    )
    asset.promote()
    async with session_factory() as session:
        await build_graph_repos(session).nodes.add(node)
        media = build_media_repos(session)
        await media.assets.add(asset)
        await media.attachments.add(
            MediaAttachment.for_target(
                asset_id=asset.id,
                target_type=AttachmentTarget.NODE,
                target_id=node.id,
            )
        )
        await session.commit()

    await UpdateMedia(
        create_media_uow(session_factory, build_item_history), InMemoryAccessGuard()
    ).handle(UpdateMediaCommand(asset_id=asset.id, filename="b.jpg"), SYSTEM_ACTOR)

    async with session_factory() as session:
        history = build_graph_repos(session).history
        assert history is not None
        (entry,) = await history.list_for_item(node.id, scope=ContentFilter.of(OWNER))
    assert entry.kind is HistoryKind.MEDIA_UPDATED
    assert entry.subject_id == asset.id
    assert entry.changes == {"filename": {"old": "a.jpg", "new": "b.jpg"}}
