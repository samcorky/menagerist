"""Tests for SetMediaSet - move a picture between an item's sets of media."""

import uuid

import pytest

from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (
    InMemoryMediaAssetRepository,
)
from app.modules.media.adapters.persistence.in_memory_media_attachment_repository import (  # noqa: E501
    InMemoryMediaAttachmentRepository,
)
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.application.set_media_set import SetMediaSet, SetMediaSetCommand
from app.modules.media.domain.errors import (
    MediaAssetNotFoundError,
    MediaAttachmentNotFoundError,
)
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.media.domain.media_attachment import (
    AttachmentKey,
    AttachmentTarget,
    MediaAttachment,
)
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.errors import ValidationError


def _asset(content_type: str = "image/jpeg") -> MediaAsset:
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f",
        content_type=content_type,
        size=1,
        sha256="x",
    )
    asset.promote()
    return asset


def _make_use_case() -> tuple[
    SetMediaSet, InMemoryMediaAssetRepository, InMemoryMediaAttachmentRepository
]:
    assets = InMemoryMediaAssetRepository()
    attachments = InMemoryMediaAttachmentRepository(assets)
    repos = make_in_memory_repos(assets=assets, attachments=attachments)
    return (
        SetMediaSet(create_in_memory_media_uow(repos), InMemoryAccessGuard()),
        assets,
        attachments,
    )


def _command(
    asset: MediaAsset, node: uuid.UUID, field_key: str | None
) -> SetMediaSetCommand:
    return SetMediaSetCommand(
        asset_id=asset.id,
        target_type=AttachmentTarget.NODE,
        target_id=node,
        field_key=field_key,
    )


async def test_a_picture_moves_into_a_set_and_back_to_none() -> None:
    """Moving changes only the set, for a picture or any other file."""
    use_case, assets, attachments = _make_use_case()
    node = uuid.uuid4()
    pdf = _asset("application/pdf")
    await assets.add(pdf)
    await attachments.add(MediaAttachment.for_node(asset_id=pdf.id, node_id=node))

    moved = await use_case.handle(_command(pdf, node, "receipts"), SYSTEM_ACTOR)
    assert moved.field_key == "receipts"

    back = await use_case.handle(_command(pdf, node, None), SYSTEM_ACTOR)
    assert back.field_key is None


async def test_moving_a_picture_leaves_its_cover_marker_alone() -> None:
    """The cover is its own marker, so a cover can move sets and stay the cover."""
    use_case, assets, attachments = _make_use_case()
    node = uuid.uuid4()
    photo = _asset()
    await assets.add(photo)
    await attachments.add(
        MediaAttachment.for_node(
            asset_id=photo.id, node_id=node, attribute_key=AttachmentKey.COVER
        )
    )

    moved = await use_case.handle(_command(photo, node, "box-photos"), SYSTEM_ACTOR)

    assert moved.attribute_key is AttachmentKey.COVER
    assert moved.field_key == "box-photos"


async def test_an_unknown_asset_is_not_found() -> None:
    """A picture that does not exist cannot be moved."""
    use_case, _, _ = _make_use_case()

    with pytest.raises(MediaAssetNotFoundError):
        await use_case.handle(
            _command(_asset(), uuid.uuid4(), "receipts"), SYSTEM_ACTOR
        )


async def test_a_picture_not_attached_to_the_item_is_not_found() -> None:
    """Moving needs the picture to be attached to that item."""
    use_case, assets, _ = _make_use_case()
    photo = _asset()
    await assets.add(photo)

    with pytest.raises(MediaAttachmentNotFoundError):
        await use_case.handle(_command(photo, uuid.uuid4(), "receipts"), SYSTEM_ACTOR)


async def test_a_set_that_is_not_a_field_key_is_refused() -> None:
    """The set must be a plain field key."""
    use_case, assets, attachments = _make_use_case()
    node = uuid.uuid4()
    photo = _asset()
    await assets.add(photo)
    await attachments.add(MediaAttachment.for_node(asset_id=photo.id, node_id=node))

    with pytest.raises(ValidationError):
        await use_case.handle(_command(photo, node, "Not A Key"), SYSTEM_ACTOR)
