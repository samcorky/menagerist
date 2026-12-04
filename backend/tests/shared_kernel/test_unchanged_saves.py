"""Writing back what an entity already holds keeps its time, for each entity (#1069)."""

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from app.modules.collections.domain.collection import Collection
from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.edge_type import EdgeType
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.node_type import NodeType
from app.modules.identity.domain.user import User
from app.modules.media.domain.media_asset import MediaAsset
from app.modules.presets.domain.preset import VALID_KINDS, Preset
from app.shared_kernel.slug import Slug

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.shared_kernel.mixins import Timestamped

OWNER = uuid.UUID(int=1)
PAST = datetime(2020, 1, 1, tzinfo=UTC)

type Edit = Callable[[], tuple[Timestamped, Callable[[str], None]]]


def _item() -> tuple[Timestamped, Callable[[str], None]]:
    item = Node.create(owner_id=OWNER, name="same", tags=["a"])
    return item, lambda value: item.update(name=value, tags=["a"])


def _connection() -> tuple[Timestamped, Callable[[str], None]]:
    edge = Edge.create(
        owner_id=OWNER,
        source_id=uuid.uuid7(),
        target_id=uuid.uuid7(),
        type="by",
        attributes={"role": "same"},
    )
    return edge, lambda value: edge.update(attributes={"role": value})


def _item_type() -> tuple[Timestamped, Callable[[str], None]]:
    kind = NodeType.create(owner_id=OWNER, slug="film", label="same")
    return kind, lambda value: kind.update(label=value)


def _connection_type() -> tuple[Timestamped, Callable[[str], None]]:
    kind = EdgeType.create(owner_id=OWNER, slug="by", label="same")
    return kind, lambda value: kind.update(label=value)


def _collection() -> tuple[Timestamped, Callable[[str], None]]:
    collection = Collection.create(name="same", slug=Slug("same"), owner_id=OWNER)
    return collection, collection.rename


def _account() -> tuple[Timestamped, Callable[[str], None]]:
    user = User.create(username="val", display_name="same", password_hash="x", now=PAST)
    return user, user.rename


def _file() -> tuple[Timestamped, Callable[[str], None]]:
    asset = MediaAsset.create(
        owner_id=OWNER,
        filename="same.png",
        content_type="image/png",
        size=1,
        sha256="0" * 64,
    )
    return asset, asset.rename


def _preset() -> tuple[Timestamped, Callable[[str], None]]:
    preset = Preset.create(
        owner_id=OWNER, kind=sorted(VALID_KINDS)[0], label="same", definition={}
    )
    return preset, lambda value: preset.update(label=value, definition={})


EDITS: tuple[Edit, ...] = (
    _item,
    _connection,
    _item_type,
    _connection_type,
    _collection,
    _account,
    _file,
    _preset,
)


@pytest.mark.parametrize("make", EDITS)
def test_saving_the_same_value_keeps_the_time(make: Edit) -> None:
    """Nothing changed, so nothing is stamped."""
    entity, edit = make()
    entity.updated_at = PAST

    edit("same")

    assert entity.updated_at == PAST


@pytest.mark.parametrize("make", EDITS)
def test_saving_a_new_value_moves_the_time(make: Edit) -> None:
    """A real change is still stamped."""
    entity, edit = make()
    entity.updated_at = PAST

    edit("different")

    assert entity.updated_at > PAST
