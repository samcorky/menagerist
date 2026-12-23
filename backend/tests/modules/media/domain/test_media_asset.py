import pytest

from app.modules.media.domain.media_asset import MediaAsset, MediaStatus
from app.shared_kernel.actor import SYSTEM_ACTOR
from app.shared_kernel.errors import ValidationError


def test_create_sets_fields_and_staged_status() -> None:
    """MediaAsset.create sets all fields and defaults status to STAGED."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="cover.jpg",
        content_type="image/jpeg",
        size=1024,
        sha256="abc123",
    )

    assert asset.filename == "cover.jpg"
    assert asset.content_type == "image/jpeg"
    assert asset.size == 1024
    assert asset.sha256 == "abc123"
    assert asset.status is MediaStatus.STAGED
    assert asset.created_at == asset.updated_at


def test_create_with_explicit_asset_id_uses_it() -> None:
    """MediaAsset.create with asset_id uses the caller-supplied id."""
    import uuid

    asset_id = uuid.uuid7()
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        asset_id=asset_id,
        filename="photo.png",
        content_type="image/png",
        size=512,
        sha256="def456",
    )

    assert asset.id == asset_id


def test_create_without_asset_id_generates_one() -> None:
    """MediaAsset.create without asset_id generates a uuid."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="photo.png",
        content_type="image/png",
        size=512,
        sha256="def456",
    )

    assert asset.id is not None


@pytest.mark.parametrize("filename", ["", "   "])
def test_create_rejects_empty_filename(filename: str) -> None:
    """MediaAsset.create raises ValidationError for empty or blank filename."""
    with pytest.raises(ValidationError, match="filename must be provided"):
        MediaAsset.create(
            owner_id=SYSTEM_ACTOR.id,
            filename=filename,
            content_type="image/jpeg",
            size=1024,
            sha256="abc",
        )


def test_promote_transitions_staged_to_attached() -> None:
    """promote() changes status from STAGED to ATTACHED and updates updated_at."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    original_updated_at = asset.updated_at

    asset.promote()

    assert asset.status is MediaStatus.ATTACHED
    assert asset.updated_at >= original_updated_at


def test_promote_raises_if_already_attached() -> None:
    """promote() raises ValidationError if the asset is not staged."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    asset.promote()

    with pytest.raises(ValidationError, match="cannot promote"):
        asset.promote()


def test_promote_raises_if_orphaned() -> None:
    """promote() raises ValidationError if the asset is orphaned."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    asset.promote()
    asset.orphan()

    with pytest.raises(ValidationError, match="cannot promote"):
        asset.promote()


def test_rename_keeps_existing_extension_and_updates_timestamp() -> None:
    """rename() preserves the extension and touches updated_at."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="cover.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    original_updated_at = asset.updated_at

    asset.rename("front page")

    assert asset.filename == "front page.jpg"
    assert asset.updated_at >= original_updated_at


def test_rename_rejects_extension_change() -> None:
    """rename() rejects a different extension even when it looks valid."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="cover.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )

    with pytest.raises(ValidationError, match="filename extension cannot be changed"):
        asset.rename("front page.png")


@pytest.mark.parametrize("filename", ["", "   "])
def test_rename_rejects_empty_filename(filename: str) -> None:
    """rename() raises ValidationError for an empty or blank filename."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="cover.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )

    with pytest.raises(ValidationError, match="filename must be provided"):
        asset.rename(filename)


def test_rename_uses_requested_extension_when_original_has_none() -> None:
    """rename() keeps the requested extension when the original filename lacks one."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="cover",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )

    asset.rename("front page.jpg")

    assert asset.filename == "front page.jpg"


def test_orphan_transitions_attached_to_orphaned() -> None:
    """orphan() changes status from ATTACHED to ORPHANED and updates updated_at."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    asset.promote()
    original_updated_at = asset.updated_at

    asset.orphan()

    assert asset.status is MediaStatus.ORPHANED
    assert asset.updated_at >= original_updated_at


def test_orphan_raises_if_staged() -> None:
    """orphan() raises ValidationError if the asset is staged."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )

    with pytest.raises(ValidationError, match="cannot orphan"):
        asset.orphan()


def test_mark_thumbnail_generated_sets_flag_and_hash() -> None:
    """mark_thumbnail_generated sets has_thumbnail and stores the thumbnail's hash."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="original-hash",
    )

    asset.mark_thumbnail_generated(sha256="thumbnail-hash", width=320, height=180)

    assert asset.has_thumbnail is True
    assert asset.thumbnail_sha256 == "thumbnail-hash"
    assert asset.thumbnail_sha256 != asset.sha256
    assert (asset.thumbnail_width, asset.thumbnail_height) == (320, 180)


def test_a_new_asset_has_no_thumbnail_size() -> None:
    """Until a thumbnail is made, its size is unknown."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )

    assert (asset.thumbnail_width, asset.thumbnail_height) == (None, None)


def test_orphan_raises_if_already_orphaned() -> None:
    """orphan() raises ValidationError if the asset is already orphaned."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    asset.promote()
    asset.orphan()

    with pytest.raises(ValidationError, match="cannot orphan"):
        asset.orphan()


def test_an_asset_has_no_source_unless_it_came_from_one() -> None:
    """A file a person uploads carries no source."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="mine.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="a",
    )

    assert (asset.source_provider, asset.source_ref) == (None, None)


def test_an_asset_kept_from_a_source_remembers_which_and_its_copy_does_too() -> None:
    """The source follows the file, so a duplicated item still credits it."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="TMDB poster.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="a",
        source_provider="tmdb",
        source_ref="poster.jpg",
    )

    copy = asset.duplicate(owner_id=SYSTEM_ACTOR.id)

    assert (asset.source_provider, asset.source_ref) == ("tmdb", "poster.jpg")
    assert (copy.source_provider, copy.source_ref) == ("tmdb", "poster.jpg")


def test_reclaim_puts_an_orphaned_asset_back() -> None:
    """reclaim() changes status from ORPHANED to ATTACHED."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )
    asset.promote()
    asset.orphan()

    asset.reclaim()

    assert asset.status is MediaStatus.ATTACHED


def test_reclaim_raises_unless_orphaned() -> None:
    """reclaim() raises ValidationError for an asset that is not orphaned."""
    asset = MediaAsset.create(
        owner_id=SYSTEM_ACTOR.id,
        filename="f.jpg",
        content_type="image/jpeg",
        size=1,
        sha256="x",
    )

    with pytest.raises(ValidationError, match="cannot reclaim"):
        asset.reclaim()
