"""The sets an item's media is kept in: attach into one, list, move between them."""

import uuid
from typing import TYPE_CHECKING, Any

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.attach_target_access import (
    get_attach_target_access,
)
from app.modules.media.adapters.api.dependencies import (
    get_image_processor,
    get_media_repos,
    get_media_storage,
    get_media_uow,
)
from app.modules.media.adapters.imaging.in_memory_image_processor import (
    InMemoryImageProcessor,
)
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)

if TYPE_CHECKING:
    from app.modules.media.domain.media_attachment import AttachmentTarget
    from app.shared_kernel.content_filter import ContentFilter

TINY_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010101004800480000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c28372930313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffda0008010100003f00bf00ffd9"
)


class _AllowAllTargets:
    async def can_attach(
        self, target_type: AttachmentTarget, target_id: uuid.UUID, scope: ContentFilter
    ) -> bool:
        return True


def _client() -> TestClient:
    app = create_app()
    repos = make_in_memory_repos()
    uow = create_in_memory_media_uow(repos)
    app.dependency_overrides[get_media_uow] = lambda: uow
    app.dependency_overrides[get_media_repos] = lambda: repos
    storage = InMemoryMediaStorage()
    app.dependency_overrides[get_media_storage] = lambda: storage
    app.dependency_overrides[get_attach_target_access] = lambda: _AllowAllTargets()
    app.dependency_overrides[get_image_processor] = lambda: InMemoryImageProcessor()
    return TestClient(app)


def _stage(client: TestClient) -> str:
    response = client.post(
        "/api/v1/media", files={"file": ("c.jpg", TINY_JPEG, "image/jpeg")}
    )
    return str(response.json()["id"])


def _attach(
    client: TestClient, asset_id: str, item_id: uuid.UUID, **extra: object
) -> Any:  # noqa: ANN401 - the test client's response type
    return client.post(
        f"/api/v1/media/{asset_id}/attachments",
        json={"target_type": "node", "target_id": str(item_id), **extra},
    )


def test_a_file_is_attached_into_a_set_and_listed_with_it() -> None:
    """The set given on attach is returned, and listed with the item's media."""
    client = _client()
    item_id = uuid.uuid4()
    boxed, loose = _stage(client), _stage(client)

    attached = _attach(client, boxed, item_id, field_key="box-photos")
    _attach(client, loose, item_id)

    assert attached.status_code == 201
    assert attached.json()["field_key"] == "box-photos"
    listed = client.get(f"/api/v1/nodes/{item_id}/media").json()
    assert {item["id"]: item["field_key"] for item in listed} == {
        boxed: "box-photos",
        loose: None,
    }


def test_a_set_that_is_not_a_field_key_is_refused() -> None:
    """A key with capitals or spaces is refused as invalid input, not stored."""
    client = _client()
    asset = _stage(client)

    response = _attach(client, asset, uuid.uuid4(), field_key="Box photos")

    assert response.status_code == 400


def test_a_file_moves_between_sets_and_back_to_none() -> None:
    """PUT .../attachments/set changes only the set."""
    client = _client()
    item_id = uuid.uuid4()
    asset = _stage(client)
    _attach(client, asset, item_id)

    moved = client.put(
        f"/api/v1/media/{asset}/attachments/set",
        json={
            "target_type": "node",
            "target_id": str(item_id),
            "field_key": "receipts",
        },
    )
    assert moved.status_code == 200
    assert moved.json()["field_key"] == "receipts"

    back = client.put(
        f"/api/v1/media/{asset}/attachments/set",
        json={"target_type": "node", "target_id": str(item_id), "field_key": None},
    )
    assert back.json()["field_key"] is None


def test_moving_a_file_that_is_not_attached_there_is_a_404() -> None:
    """The file has to be attached to that item."""
    client = _client()
    asset = _stage(client)

    response = client.put(
        f"/api/v1/media/{asset}/attachments/set",
        json={
            "target_type": "node",
            "target_id": str(uuid.uuid4()),
            "field_key": "receipts",
        },
    )

    assert response.status_code == 404


def test_a_listed_file_says_where_it_came_from_when_it_came_from_a_source() -> None:
    """Files a person uploaded have no source; the field is there for the others."""
    client = _client()
    item_id = uuid.uuid4()
    asset = _stage(client)
    _attach(client, asset, item_id)

    [listed] = client.get(f"/api/v1/nodes/{item_id}/media").json()

    assert listed["source_provider"] is None
    assert listed["source_ref"] is None
