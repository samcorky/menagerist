import uuid

import pytest

from app.modules.media.domain.media_attachment import (
    AttachmentKey,
    AttachmentTarget,
    MediaAttachment,
)
from app.shared_kernel.errors import ValidationError


def test_for_node_creates_attachment_targeting_node() -> None:
    """for_node is a convenience factory that sets target_type to NODE."""
    asset_id = uuid.uuid4()
    node_id = uuid.uuid4()

    attachment = MediaAttachment.for_node(asset_id=asset_id, node_id=node_id)

    assert attachment.asset_id == asset_id
    assert attachment.target_type is AttachmentTarget.NODE
    assert attachment.target_id == node_id
    assert attachment.attribute_key is None


def test_for_node_forwards_attribute_key() -> None:
    """for_node passes attribute_key through to the attachment."""
    attachment = MediaAttachment.for_node(
        asset_id=uuid.uuid4(), node_id=uuid.uuid4(), attribute_key=AttachmentKey.COVER
    )
    assert attachment.attribute_key is AttachmentKey.COVER


def test_for_edge_creates_attachment_targeting_edge() -> None:
    """for_edge is a convenience factory that sets target_type to EDGE."""
    asset_id = uuid.uuid4()
    edge_id = uuid.uuid4()

    attachment = MediaAttachment.for_edge(asset_id=asset_id, edge_id=edge_id)

    assert attachment.asset_id == asset_id
    assert attachment.target_type is AttachmentTarget.EDGE
    assert attachment.target_id == edge_id
    assert attachment.attribute_key is None


def test_mark_as_cover_sets_attribute_key_and_touches() -> None:
    """mark_as_cover flags the attachment as cover and bumps updated_at."""
    attachment = MediaAttachment.for_node(asset_id=uuid.uuid4(), node_id=uuid.uuid4())
    previous_updated_at = attachment.updated_at

    attachment.mark_as_cover()

    assert attachment.attribute_key is AttachmentKey.COVER
    assert attachment.updated_at >= previous_updated_at


def test_clear_attribute_key_unsets_slot_and_touches() -> None:
    """clear_attribute_key removes the slot label without affecting other fields."""
    attachment = MediaAttachment.for_node(
        asset_id=uuid.uuid4(), node_id=uuid.uuid4(), attribute_key=AttachmentKey.COVER
    )
    previous_updated_at = attachment.updated_at

    attachment.clear_attribute_key()

    assert attachment.attribute_key is None
    assert attachment.updated_at >= previous_updated_at


def test_an_attachment_belongs_to_no_set_unless_one_is_given() -> None:
    """A set is the key of a media field; none means the item's default set."""
    attachment = MediaAttachment.for_node(asset_id=uuid.uuid4(), node_id=uuid.uuid4())

    assert attachment.field_key is None


def test_for_node_and_for_edge_forward_the_set() -> None:
    """The factories pass the set through to the attachment."""
    node = MediaAttachment.for_node(
        asset_id=uuid.uuid4(), node_id=uuid.uuid4(), field_key="box-photos"
    )
    edge = MediaAttachment.for_edge(
        asset_id=uuid.uuid4(), edge_id=uuid.uuid4(), field_key="receipts"
    )

    assert node.field_key == "box-photos"
    assert edge.field_key == "receipts"


@pytest.mark.parametrize(
    "key", ["Box photos", "box photos", "-box", "_box", "box/photos", "", "a" * 65, "ü"]
)
def test_a_set_must_be_a_plain_field_key(key: str) -> None:
    """A set key is lower case letters, digits, `-` and `_`, of at most 64."""
    with pytest.raises(ValidationError):
        MediaAttachment.for_node(
            asset_id=uuid.uuid4(), node_id=uuid.uuid4(), field_key=key
        )


def test_move_to_set_changes_the_set_and_touches() -> None:
    """Moving an attachment to another set, or to none, bumps updated_at."""
    attachment = MediaAttachment.for_node(
        asset_id=uuid.uuid4(), node_id=uuid.uuid4(), field_key="box-photos"
    )
    previous_updated_at = attachment.updated_at

    attachment.move_to_set("receipts")
    assert attachment.field_key == "receipts"
    assert attachment.updated_at >= previous_updated_at

    attachment.move_to_set(None)
    assert attachment.field_key is None


def test_moving_to_a_set_that_is_not_a_field_key_is_refused() -> None:
    """The same rule holds when moving, not only when creating."""
    attachment = MediaAttachment.for_node(asset_id=uuid.uuid4(), node_id=uuid.uuid4())

    with pytest.raises(ValidationError):
        attachment.move_to_set("Not A Key")


def test_a_set_does_not_disturb_the_cover() -> None:
    """The cover marker and the set are independent."""
    attachment = MediaAttachment.for_node(
        asset_id=uuid.uuid4(), node_id=uuid.uuid4(), field_key="box-photos"
    )

    attachment.mark_as_cover()
    attachment.clear_attribute_key()

    assert attachment.field_key == "box-photos"
