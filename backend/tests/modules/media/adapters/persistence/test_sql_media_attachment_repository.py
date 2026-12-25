import asyncio
import uuid
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.modules.media.adapters.persistence.media_asset_repository import (
    SqlAlchemyMediaAssetRepository,
)
from app.modules.media.adapters.persistence.media_attachment_repository import (
    SqlAlchemyMediaAttachmentRepository,
)
from app.modules.media.adapters.persistence.unit_of_work import create_media_uow
from app.modules.media.application.set_media_cover import (
    SetMediaCover,
    SetMediaCoverCommand,
)
from app.modules.media.domain.errors import CoverAlreadySetError
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import (
    AttachmentKey,
    AttachmentTarget,
    MediaAttachment,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.content_filter import ContentFilter

pytestmark = pytest.mark.integration

_RACE_ROUNDS = 20


async def _asset(session: AsyncSession) -> MediaAsset:
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="c.png",
        content_type="image/png",
        size=1,
        sha256="c",
    )
    await SqlAlchemyMediaAssetRepository(session).add(asset)
    return asset


async def test_second_cover_for_one_target_raises_cover_already_set(
    db_session: AsyncSession,
) -> None:
    """The real unique index surfaces as the domain error, not an IntegrityError."""
    repo = SqlAlchemyMediaAttachmentRepository(db_session)
    node_id = uuid.uuid7()
    first, second = await _asset(db_session), await _asset(db_session)
    await repo.add(
        MediaAttachment.for_node(
            asset_id=first.id, node_id=node_id, attribute_key=AttachmentKey.COVER
        )
    )

    with pytest.raises(CoverAlreadySetError):
        await repo.add(
            MediaAttachment.for_node(
                asset_id=second.id, node_id=node_id, attribute_key=AttachmentKey.COVER
            )
        )

    # The savepoint leaves the session usable and the first cover intact.
    stored = await repo.list_for_target(
        AttachmentTarget.NODE, node_id, scope=ContentFilter.everyone()
    )
    assert [a.asset_id for a in stored] == [first.id]


async def test_other_integrity_errors_are_not_translated(
    db_session: AsyncSession,
) -> None:
    """Only the cover constraint maps to the domain error."""
    repo = SqlAlchemyMediaAttachmentRepository(db_session)

    with pytest.raises(IntegrityError):
        await repo.add(
            MediaAttachment.for_node(asset_id=uuid.uuid7(), node_id=uuid.uuid7())
        )


async def test_covers_on_different_targets_and_plain_attachments_are_allowed(
    db_session: AsyncSession,
) -> None:
    """The constraint is per target and only for the cover key."""
    repo = SqlAlchemyMediaAttachmentRepository(db_session)
    node_id = uuid.uuid7()
    asset = await _asset(db_session)
    await repo.add(
        MediaAttachment.for_node(
            asset_id=asset.id, node_id=node_id, attribute_key=AttachmentKey.COVER
        )
    )
    await repo.add(
        MediaAttachment.for_node(
            asset_id=asset.id, node_id=uuid.uuid7(), attribute_key=AttachmentKey.COVER
        )
    )
    await repo.add(MediaAttachment.for_node(asset_id=asset.id, node_id=node_id))


async def test_concurrent_set_cover_calls_serialise_to_one_cover(
    postgres_url: str,
) -> None:
    """Two simultaneous set-cover calls on one item both succeed; one cover remains."""
    engine = create_async_engine(postgres_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        for _ in range(_RACE_ROUNDS):
            node_id = uuid.uuid7()
            async with factory() as session:
                assets = [await _asset(session), await _asset(session)]
                for asset in assets:
                    await SqlAlchemyMediaAttachmentRepository(session).add(
                        MediaAttachment.for_node(asset_id=asset.id, node_id=node_id)
                    )
                await session.commit()

            async def set_cover(
                asset_id: uuid.UUID, node_id: uuid.UUID = node_id
            ) -> None:
                await SetMediaCover(
                    create_media_uow(factory), InMemoryAccessGuard()
                ).handle(
                    SetMediaCoverCommand(
                        asset_id=asset_id,
                        target_type=AttachmentTarget.NODE,
                        target_id=node_id,
                    ),
                    SYSTEM_ACTOR,
                )

            await asyncio.gather(*(set_cover(a.id) for a in assets))

            async with factory() as session:
                stored = await SqlAlchemyMediaAttachmentRepository(
                    session
                ).list_for_target(
                    AttachmentTarget.NODE, node_id, scope=ContentFilter.everyone()
                )
            covers = [a for a in stored if a.attribute_key is AttachmentKey.COVER]
            assert len(stored) == 2
            assert len(covers) == 1
    finally:
        async with engine.begin() as connection:
            await connection.execute(text("DELETE FROM media_attachments"))
            await connection.execute(text("DELETE FROM media_assets"))
        await engine.dispose()


async def test_cover_assets_come_back_for_each_target_in_one_lookup(
    db_session: AsyncSession,
) -> None:
    """Covers of several targets arrive together; plain attachments are not covers."""
    repo = SqlAlchemyMediaAttachmentRepository(db_session)
    has_cover, plain_only, nothing = uuid.uuid7(), uuid.uuid7(), uuid.uuid7()
    cover, plain = await _asset(db_session), await _asset(db_session)
    await repo.add(
        MediaAttachment.for_node(
            asset_id=cover.id, node_id=has_cover, attribute_key=AttachmentKey.COVER
        )
    )
    await repo.add(MediaAttachment.for_node(asset_id=plain.id, node_id=plain_only))

    found = await repo.list_cover_assets(
        AttachmentTarget.NODE,
        [has_cover, plain_only, nothing],
        scope=ContentFilter.everyone(),
    )

    assert {target: asset.id for target, asset in found.items()} == {
        has_cover: cover.id
    }


async def test_cover_assets_stay_inside_the_scope(db_session: AsyncSession) -> None:
    """Someone else's cover is not returned, and no targets means no query."""
    repo = SqlAlchemyMediaAttachmentRepository(db_session)
    node_id = uuid.uuid7()
    asset = await _asset(db_session)
    await repo.add(
        MediaAttachment.for_node(
            asset_id=asset.id, node_id=node_id, attribute_key=AttachmentKey.COVER
        )
    )

    stranger = ContentFilter.of(uuid.uuid7())
    assert (
        await repo.list_cover_assets(AttachmentTarget.NODE, [node_id], scope=stranger)
        == {}
    )
    assert (
        await repo.list_cover_assets(
            AttachmentTarget.NODE, [], scope=ContentFilter.everyone()
        )
        == {}
    )


async def test_a_set_is_stored_changed_and_read_back(
    db_session: AsyncSession,
) -> None:
    """The set survives a round trip, a move is saved, and a cover can be in one."""
    repo = SqlAlchemyMediaAttachmentRepository(db_session)
    node_id = uuid.uuid7()
    asset = await _asset(db_session)
    attachment = MediaAttachment.for_node(
        asset_id=asset.id,
        node_id=node_id,
        attribute_key=AttachmentKey.COVER,
        field_key="box-photos",
    )
    await repo.add(attachment)

    [stored] = await repo.list_for_target(
        AttachmentTarget.NODE, node_id, scope=ContentFilter.everyone()
    )
    assert (stored.field_key, stored.attribute_key) == (
        "box-photos",
        AttachmentKey.COVER,
    )

    stored.move_to_set("receipts")
    await repo.update(stored)
    [moved] = await repo.list_for_target(
        AttachmentTarget.NODE, node_id, scope=ContentFilter.everyone()
    )
    assert (moved.field_key, moved.attribute_key) == ("receipts", AttachmentKey.COVER)


async def test_where_a_kept_picture_came_from_is_stored_and_read_back(
    db_session: AsyncSession,
) -> None:
    """The source and its picture survive the round trip; a person's upload has none."""
    repo = SqlAlchemyMediaAssetRepository(db_session)
    kept = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="TMDB poster.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="k",
        source_provider="tmdb",
        source_ref="poster.jpg",
    )
    own = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="mine.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="m",
    )
    await repo.add(kept)
    await repo.add(own)

    found = await repo.get(kept.id, scope=ContentFilter.everyone())
    mine = await repo.get(own.id, scope=ContentFilter.everyone())

    assert found is not None
    assert (found.source_provider, found.source_ref) == ("tmdb", "poster.jpg")
    assert mine is not None
    assert (mine.source_provider, mine.source_ref) == (None, None)


async def test_the_sources_with_kept_pictures_are_listed_once_each(
    db_session: AsyncSession,
) -> None:
    """The real query: distinct sources over every owner, never own uploads."""
    repo = SqlAlchemyMediaAssetRepository(db_session)
    for provider in ("tmdb", "tmdb", "open_library", None):
        await repo.add(
            MediaAsset.create(
                owner_id=SYSTEM_ACTOR.id,
                filename="f.jpg",
                content_type="image/jpeg",
                size=1,
                sha256="s",
                source_provider=provider,
                source_ref="r" if provider else None,
            )
        )

    found = await repo.source_providers()

    assert {"tmdb", "open_library"} <= found
    assert None not in found


async def test_files_of_many_targets_come_in_one_query_in_order(
    db_session: AsyncSession,
) -> None:
    """Only the kind of target asked for, inside the scope, oldest first."""
    repo = SqlAlchemyMediaAttachmentRepository(db_session)
    node_id, other = uuid.uuid7(), uuid.uuid7()
    first, second = await _asset(db_session), await _asset(db_session)
    await repo.add(MediaAttachment.for_node(asset_id=first.id, node_id=node_id))
    await repo.add(MediaAttachment.for_node(asset_id=second.id, node_id=other))
    everyone = ContentFilter.everyone()
    # More than the 32,767 parameters a query may have.
    many = [other, node_id, *(uuid.uuid7() for _ in range(40_000))]

    found = await repo.list_files(AttachmentTarget.NODE, many, scope=everyone)
    assert [(a.target_id, asset.id) for a, asset in found] == [
        (node_id, first.id),
        (other, second.id),
    ]
    assert await repo.list_files(AttachmentTarget.EDGE, many, scope=everyone) == []
    assert await repo.list_files(AttachmentTarget.NODE, [], scope=everyone) == []
    stranger = ContentFilter.of(uuid.uuid7())
    assert await repo.list_files(AttachmentTarget.NODE, many, scope=stranger) == []
