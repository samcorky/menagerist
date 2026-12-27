"""Router tests for /api/v1/imports/mappings over in-memory adapters."""

import uuid
from typing import Any

import pytest
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.transfer.adapters.api.dependencies import (
    get_transfer_repos,
    get_transfer_uow,
)
from app.modules.transfer.adapters.persistence.in_memory_import_repository import (
    InMemoryItemImportRepository,
)
from app.modules.transfer.adapters.persistence.in_memory_mapping_repository import (
    InMemorySavedMappingRepository,
)
from app.modules.transfer.adapters.persistence.in_memory_source_link_repository import (
    InMemorySourceLinkRepository,
)
from app.modules.transfer.adapters.persistence.unit_of_work import (
    create_in_memory_transfer_uow,
)
from app.modules.transfer.ports.unit_of_work import TransferRepos
from app.shared_kernel.actor import Actor

BASE = "/api/v1/imports/mappings"
ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
BOB = Actor(id=uuid.UUID(int=0xB2), roles=frozenset({"member"}))
SETTINGS: dict[str, Any] = {
    "mapping": [
        {"column": "Title", "target": "name", "extra": None},
        {
            "column": "Paper",
            "target": None,
            "extra": {"key": "paper", "title": "Paper", "kind": "choice"},
        },
    ],
    "connections": [
        {
            "column": "Label",
            "relationship_type": "released_by",
            "item_type": "label",
            "row_end": "source",
            "on_missing": "skip",
        }
    ],
    "list_separator": ";",
    "day_month_order": "month_first",
    "key_field": "catalogue",
}


class Server:
    """One instance's saved mappings, with a client per person."""

    def __init__(self) -> None:
        self.repos = TransferRepos(
            links=InMemorySourceLinkRepository(),
            imports=InMemoryItemImportRepository(),
            mappings=InMemorySavedMappingRepository(),
        )

    def client(self, actor: Actor = ALICE) -> TestClient:
        """A client acting as `actor`."""
        app = create_app()
        overrides = app.dependency_overrides
        overrides[get_current_actor] = lambda: actor
        overrides[get_transfer_repos] = lambda: self.repos
        overrides[get_transfer_uow] = lambda: create_in_memory_transfer_uow(self.repos)
        return TestClient(app)


@pytest.fixture
def server() -> Server:
    """A fresh instance."""
    return Server()


def _create(client: TestClient, name: str = "Discogs export", **extra: Any) -> Any:  # noqa: ANN401
    body = {"name": name, "item_type": "album", "settings": SETTINGS, **extra}
    return client.post(BASE, json=body)


def test_a_mapping_comes_back_as_it_was_sent(server: Server) -> None:
    """From the create, by its id, and in the list."""
    client = server.client()
    created = _create(client, "  Discogs   export ")
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["name"], body["item_type"], body["settings"]) == (
        "Discogs export",
        "album",
        SETTINGS,
    )
    assert client.get(f"{BASE}/{body['id']}").json() == body
    listed = client.get(BASE, params={"item_type": "album"})
    assert (listed.json(), listed.headers["Total-Count"]) == ([body], "1")
    assert client.get(BASE, params={"item_type": "film"}).json() == []


def test_a_name_used_for_the_type_is_a_409(server: Server) -> None:
    """Ignoring case; a bad name or no columns is a 400."""
    client = server.client()
    _create(client)
    taken = _create(client, "DISCOGS EXPORT")
    assert taken.status_code == 409
    assert "already have a mapping called" in taken.json()["detail"]
    assert _create(client, " ").status_code == 400
    empty = {"name": "A", "item_type": "album", "settings": {"mapping": []}}
    assert client.post(BASE, json=empty).status_code == 422


def test_a_mapping_is_renamed_given_new_settings_and_deleted(server: Server) -> None:
    """Honouring If-Match, and a 404 once deleted."""
    client = server.client()
    created = _create(client).json()
    url = f"{BASE}/{created['id']}"
    etag = client.get(url).headers["ETag"]

    stale = client.patch(url, json={"name": "Old"}, headers={"If-Match": '"stale"'})
    assert stale.status_code == 412
    changed = client.patch(
        url,
        json={"name": "Discogs CSV", "settings": {"mapping": SETTINGS["mapping"][:1]}},
        headers={"If-Match": etag},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["name"] == "Discogs CSV"
    assert changed.json()["settings"]["key_field"] is None
    assert (
        client.get(url, headers={"If-None-Match": changed.headers["ETag"]}).status_code
        == 304
    )

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404


def test_another_persons_mapping_is_a_404(server: Server) -> None:
    """For reading, changing and deleting."""
    created = _create(server.client()).json()
    url = f"{BASE}/{created['id']}"
    bob = server.client(BOB)
    assert bob.get(url).status_code == 404
    assert bob.patch(url, json={"name": "Mine"}).status_code == 404
    assert bob.delete(url).status_code == 404
    assert bob.get(BASE).json() == []


def test_a_token_without_the_import_permission_is_refused(server: Server) -> None:
    """Keeping mappings is part of importing."""
    token = Actor(id=ALICE.id, roles=ALICE.roles, grants=frozenset())
    assert _create(server.client(token)).status_code == 403
