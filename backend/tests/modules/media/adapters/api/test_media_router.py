import uuid
from typing import TYPE_CHECKING

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.attach_target_access import (
    get_attach_target_access,
)
from app.entrypoints.api.shared.bridges.media_item_links import get_media_item_links
from app.modules.media.adapters.api.dependencies import (
    get_image_processor,
    get_link_fetcher,
    get_media_repos,
    get_media_storage,
    get_media_uow,
    get_removes_photo_location,
)
from app.modules.media.adapters.imaging.in_memory_image_processor import (
    InMemoryImageProcessor,
)
from app.modules.media.adapters.persistence.in_memory_media_asset_repository import (
    InMemoryMediaAssetRepository,
)
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.media.ports.item_links import ItemLink
from app.shared_kernel.outbound_http import InMemoryOutboundHttp, OutboundResponse

if TYPE_CHECKING:
    import pytest
    from fastapi import FastAPI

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


def _app_with_in_memory_media(
    *, longest_side: int = 320
) -> tuple[FastAPI, InMemoryMediaAssetRepository, InMemoryMediaStorage]:
    app = create_app()
    repo = InMemoryMediaAssetRepository()
    storage = InMemoryMediaStorage()
    image_processor = InMemoryImageProcessor(longest_side=longest_side)
    repos = make_in_memory_repos(assets=repo)
    uow = create_in_memory_media_uow(repos)
    app.dependency_overrides[get_media_uow] = lambda: uow
    app.dependency_overrides[get_media_repos] = lambda: repos
    app.dependency_overrides[get_media_storage] = lambda: storage
    app.dependency_overrides[get_attach_target_access] = lambda: _AllowAllTargets()
    app.dependency_overrides[get_image_processor] = lambda: image_processor
    return app, repo, storage


def test_stage_and_get_round_trip() -> None:
    """POST /media stages an asset; GET /media/{id} returns its metadata."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    response = client.post(
        "/api/v1/media",
        files={"file": ("cover.jpg", TINY_JPEG, "image/jpeg")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "staged"
    assert body["filename"] == "cover.jpg"
    assert body["content_type"] == "image/jpeg"
    assert body["size"] == len(TINY_JPEG)
    assert body["thumbnail_url"] == f"/api/v1/media/{body['id']}/thumbnail"
    assert (body["thumbnail_width"], body["thumbnail_height"]) == (320, 240)

    get_response = client.get(f"/api/v1/media/{body['id']}")
    assert get_response.status_code == 200
    assert body["taken_at"] is None
    assert get_response.json() == body


def test_get_media_returns_404_for_missing_id() -> None:
    """GET /media/{id} returns 404 for an unknown id."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    response = client.get(f"/api/v1/media/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.json()["title"] == "MediaAssetNotFoundError"


def test_update_media_renames_filename_without_changing_extension() -> None:
    """PATCH /media/{id} updates the stored filename while keeping the extension."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    stage = client.post(
        "/api/v1/media",
        files={"file": ("cover.jpg", b"data", "image/jpeg")},
    ).json()

    response = client.patch(
        f"/api/v1/media/{stage['id']}",
        json={"filename": "front page"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["filename"] == "front page.jpg"

    get_response = client.get(f"/api/v1/media/{stage['id']}")
    assert get_response.status_code == 200
    assert get_response.json()["filename"] == "front page.jpg"


def test_update_media_rejects_extension_change() -> None:
    """PATCH /media/{id} rejects attempts to replace the file extension."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    stage = client.post(
        "/api/v1/media",
        files={"file": ("cover.jpg", b"data", "image/jpeg")},
    ).json()

    response = client.patch(
        f"/api/v1/media/{stage['id']}",
        json={"filename": "front.png"},
    )

    assert response.status_code == 400
    assert "filename extension cannot be changed" in response.text


def test_delete_removes_asset() -> None:
    """DELETE /media/{id} returns 204 and the asset is no longer retrievable."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    stage = client.post(
        "/api/v1/media",
        files={"file": ("f.jpg", b"data", "image/jpeg")},
    ).json()

    delete_response = client.delete(f"/api/v1/media/{stage['id']}")
    assert delete_response.status_code == 204

    assert client.get(f"/api/v1/media/{stage['id']}").status_code == 404


def test_delete_returns_404_for_missing_asset() -> None:
    """DELETE /media/{id} returns 404 for an unknown id."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    response = client.delete(f"/api/v1/media/{uuid.uuid4()}")

    assert response.status_code == 404


def test_stream_content_returns_bytes() -> None:
    """GET /media/{id}/content streams the file bytes with caching headers."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    stage = client.post(
        "/api/v1/media",
        files={"file": ("f.jpg", TINY_JPEG, "image/jpeg")},
    ).json()

    response = client.get(f"/api/v1/media/{stage['id']}/content")

    assert response.status_code == 200
    assert response.content == TINY_JPEG
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["content-disposition"] == 'inline; filename="f.jpg"'
    assert "etag" in response.headers
    assert "cache-control" in response.headers

    # Conditional GET via ETag
    etag = response.headers["etag"]
    cached_resp = client.get(
        f"/api/v1/media/{stage['id']}/content",
        headers={"If-None-Match": etag},
    )
    assert cached_resp.status_code == 304


def test_a_renamed_file_is_sent_again_with_its_new_filename() -> None:
    """A browser holding the old copy gets a 200 with the new name, not a 304."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)
    stage = client.post(
        "/api/v1/media",
        files={"file": ("cover.jpg", TINY_JPEG, "image/jpeg")},
    ).json()
    url = f"/api/v1/media/{stage['id']}/content"
    first = client.get(url)
    revalidate = {
        "If-None-Match": first.headers["etag"],
        "If-Modified-Since": first.headers["last-modified"],
    }
    assert client.get(url, headers=revalidate).status_code == 304

    client.patch(f"/api/v1/media/{stage['id']}", json={"filename": "front page"})
    after = client.get(url, headers=revalidate)

    assert after.status_code == 200
    assert after.headers["content-disposition"] == 'inline; filename="front page.jpg"'
    assert after.headers["etag"] != first.headers["etag"]


def test_uploads_and_thumbnails_are_rate_limited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Past its allowance a route answers 429 with Retry-After."""
    monkeypatch.setenv("MENAGERIST_RATE_LIMIT_UPLOADS_PER_MINUTE", "1")
    monkeypatch.setenv("MENAGERIST_RATE_LIMIT_THUMBNAILS_PER_MINUTE", "1")
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)
    files = {"file": ("f.jpg", TINY_JPEG, "image/jpeg")}

    stage = client.post("/api/v1/media", files=files)
    assert stage.status_code == 201
    refused = client.post("/api/v1/media", files=files)
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1

    url = f"/api/v1/media/{stage.json()['id']}/thumbnail"
    assert client.get(url).status_code == 200
    assert client.get(url).status_code == 429


def test_stream_thumbnail_returns_thumbnail_bytes() -> None:
    """GET /media/{id}/thumbnail streams the thumbnail bytes."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    stage = client.post(
        "/api/v1/media",
        files={"file": ("f.jpg", TINY_JPEG, "image/jpeg")},
    ).json()

    response = client.get(f"/api/v1/media/{stage['id']}/thumbnail")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["content-disposition"] == 'inline; filename="f.jpg.webp"'
    assert "etag" in response.headers

    # Conditional GET via ETag
    etag = response.headers["etag"]
    cached_resp = client.get(
        f"/api/v1/media/{stage['id']}/thumbnail",
        headers={"If-None-Match": etag},
    )
    assert cached_resp.status_code == 304


def test_a_big_photo_lists_its_larger_thumbnails_and_serves_each() -> None:
    """The response names each size with its shape; `?size=` streams that one."""
    app, _, _ = _app_with_in_memory_media(longest_side=3000)
    client = TestClient(app)
    stage = client.post(
        "/api/v1/media",
        files={"file": ("f.jpg", TINY_JPEG, "image/jpeg")},
    ).json()
    base = f"/api/v1/media/{stage['id']}/thumbnail"

    assert stage["thumbnail_sizes"] == [
        {"width": 640, "height": 480, "url": f"{base}?size=640"},
        {"width": 1280, "height": 960, "url": f"{base}?size=1280"},
    ]
    small = client.get(base)
    medium = client.get(f"{base}?size=640")
    assert medium.status_code == 200
    assert medium.headers["content-type"] == "image/webp"
    # Each size has its own cache key, so one's 304 is never taken for another's.
    assert medium.headers["etag"] != small.headers["etag"]
    assert (
        client.get(
            f"{base}?size=640", headers={"If-None-Match": small.headers["etag"]}
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{base}?size=640", headers={"If-None-Match": medium.headers["etag"]}
        ).status_code
        == 304
    )


def test_a_size_the_photo_does_not_have_is_not_found() -> None:
    """A small photo has no larger thumbnails; nor does an unknown size exist."""
    small_app, _, _ = _app_with_in_memory_media()
    small = TestClient(small_app)
    stage = small.post(
        "/api/v1/media",
        files={"file": ("f.jpg", TINY_JPEG, "image/jpeg")},
    ).json()
    big_app, _, _ = _app_with_in_memory_media(longest_side=3000)
    big = TestClient(big_app)
    stage_big = big.post(
        "/api/v1/media",
        files={"file": ("f.jpg", TINY_JPEG, "image/jpeg")},
    ).json()

    assert stage["thumbnail_sizes"] == []
    assert (
        small.get(f"/api/v1/media/{stage['id']}/thumbnail?size=640").status_code == 404
    )
    assert (
        big.get(f"/api/v1/media/{stage_big['id']}/thumbnail?size=999").status_code
        == 404
    )


def test_stream_thumbnail_returns_404_when_no_thumbnail() -> None:
    """GET /media/{id}/thumbnail returns 404 when asset has no thumbnail."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)

    stage = client.post(
        "/api/v1/media",
        files={"file": ("doc.txt", b"plain text", "text/plain")},
    ).json()

    response = client.get(f"/api/v1/media/{stage['id']}/thumbnail")
    assert response.status_code == 404


def test_content_and_thumbnail_serve_a_non_latin1_filename() -> None:
    """A name outside latin-1 gets an ASCII fallback and an RFC 5987 name."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)
    stage = client.post(
        "/api/v1/media",
        files={"file": ("☃ Snow (sleeve).jpg", TINY_JPEG, "image/jpeg")},
    ).json()

    content = client.get(f"/api/v1/media/{stage['id']}/content")
    thumbnail = client.get(f"/api/v1/media/{stage['id']}/thumbnail")

    assert content.status_code == 200
    assert thumbnail.status_code == 200
    encoded = "%E2%98%83%20Snow%20%28sleeve%29"
    assert content.headers["content-disposition"] == (
        f"inline; filename=\"_ Snow (sleeve).jpg\"; filename*=UTF-8''{encoded}.jpg"
    )
    assert thumbnail.headers["content-disposition"].endswith(f"{encoded}.jpg.webp")


def test_stage_refuses_a_decompression_bomb_with_400(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An image over the pixel limit is a 400, not a 500, and nothing is kept."""
    import io

    from PIL import Image

    from app.modules.media.adapters.imaging import pillow_processor
    from app.modules.media.adapters.imaging.pillow_processor import PillowImageProcessor

    monkeypatch.setattr(pillow_processor, "MAX_IMAGE_PIXELS", 100)
    app, _, storage = _app_with_in_memory_media()
    app.dependency_overrides[get_image_processor] = PillowImageProcessor
    buffer = io.BytesIO()
    Image.new("L", (40, 40)).save(buffer, format="PNG")

    response = TestClient(app).post(
        "/api/v1/media",
        files={"file": ("bomb.png", buffer.getvalue(), "image/png")},
    )

    assert response.status_code == 400
    assert response.json()["title"] == "ImageTooLargeError"
    assert storage._files == {}


def test_a_pictures_location_can_be_read_and_removed() -> None:
    """GET says where; DELETE takes it out of the file."""
    app, _, _ = _app_with_in_memory_media()
    client = TestClient(app)
    asset = client.post(
        "/api/v1/media",
        files={"file": ("a.jpg", TINY_JPEG + b"GPS", "image/jpeg")},
    ).json()
    url = f"/api/v1/media/{asset['id']}/location"

    found = client.get(url)

    assert found.json() == {"location": {"lat": 51.5074, "lon": -0.1278}}
    assert found.headers["Cache-Control"] == "private, no-store"
    assert client.get(f"/api/v1/media/{asset['id']}").json()["taken_at"] == {
        "lat": 51.5074,
        "lon": -0.1278,
    }
    assert client.delete(url).status_code == 204
    assert client.get(url).json() == {"location": None}
    assert client.get(f"/api/v1/media/{asset['id']}").json()["taken_at"] is None
    assert (
        client.get(f"/api/v1/media/{asset['id']}").json()["sha256"] != (asset["sha256"])
    )


def test_an_upload_drops_its_location_for_someone_who_asked() -> None:
    """The preference reaches the stored file."""
    app, _, _ = _app_with_in_memory_media()
    app.dependency_overrides[get_removes_photo_location] = lambda: True
    client = TestClient(app)

    asset = client.post(
        "/api/v1/media",
        files={"file": ("a.jpg", TINY_JPEG + b"GPS", "image/jpeg")},
    ).json()

    content = client.get(f"/api/v1/media/{asset['id']}/content").content
    assert b"GPS" not in content


LINKED_ITEM = uuid.UUID(int=7)
LINK_URL = "https://www.ti.com/lit/ds/symlink/na555.pdf"
LINKED_PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"


class _Links:
    async def link(
        self, item_id: uuid.UUID, field: str, *, scope: ContentFilter
    ) -> ItemLink | None:
        if (item_id, field) == (LINKED_ITEM, "datasheet"):
            return ItemLink(url=LINK_URL, name="NE555P Datasheet")
        return None


def _link_client(body: bytes) -> tuple[TestClient, InMemoryMediaAssetRepository]:
    app, assets, _ = _app_with_in_memory_media()
    http = InMemoryOutboundHttp()
    http.reply(
        LINK_URL, OutboundResponse(url=LINK_URL, status=200, headers={}, body=body)
    )
    app.dependency_overrides[get_media_item_links] = lambda: _Links()
    app.dependency_overrides[get_link_fetcher] = lambda: http
    return TestClient(app), assets


def test_a_linked_pdf_is_kept_as_one_of_the_item_s_files() -> None:
    """Named by the item and field, typed by its bytes."""
    client, assets = _link_client(LINKED_PDF)

    response = client.post(
        "/api/v1/media/attachments/fetch",
        json={"target_id": str(LINKED_ITEM), "field": "datasheet"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["target_id"] == str(LINKED_ITEM)
    asset = assets._assets[uuid.UUID(response.json()["asset_id"])]
    assert (asset.filename, asset.content_type) == (
        "NE555P Datasheet.pdf",
        "application/pdf",
    )


def test_a_web_page_and_a_missing_link_are_refused() -> None:
    """A page is a 400 and a field with no address a 404."""
    client, _ = _link_client(b"<html><body>hello</body></html>")

    page = client.post(
        "/api/v1/media/attachments/fetch",
        json={"target_id": str(LINKED_ITEM), "field": "datasheet"},
    )
    missing = client.post(
        "/api/v1/media/attachments/fetch",
        json={"target_id": str(LINKED_ITEM), "field": "manual"},
    )

    assert page.status_code == 400
    assert page.json()["detail"] == "That address is a web page, not a file."
    assert missing.status_code == 404
