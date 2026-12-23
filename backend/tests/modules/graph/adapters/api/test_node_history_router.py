"""An item's history over the API (#1068)."""

import uuid
from typing import TYPE_CHECKING

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.modules.graph.adapters.api.dependencies import get_graph_repos, get_graph_uow
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)

if TYPE_CHECKING:
    from app.modules.graph.ports.unit_of_work import GraphRepos


def _client(repos: GraphRepos) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_graph_uow] = lambda: create_in_memory_graph_uow(repos)
    app.dependency_overrides[get_graph_repos] = lambda: repos
    return TestClient(app)


def test_an_items_history_is_listed_newest_first_a_page_at_a_time() -> None:
    """Who changed what, when and why, with a cursor to the older entries."""
    client = _client(build_in_memory_graph_repos())
    item = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    client.patch(f"/api/v1/nodes/{item['id']}", json={"name": "Aliens"})

    first = client.get(f"/api/v1/nodes/{item['id']}/history", params={"limit": 1})
    second = client.get(first.links["next"]["url"])

    (updated,) = first.json()
    assert first.status_code == 200, first.text
    assert (updated["subject_kind"], updated["action"]) == ("item", "updated")
    assert updated["cause"] == "edit"
    assert updated["changes"] == {"name": {"old": "Alien", "new": "Aliens"}}
    assert updated["item_ids"] == [item["id"]]
    assert first.headers["Total-Count"] == "2"
    assert [entry["action"] for entry in second.json()] == ["created"]
    assert "next" not in second.links


def test_oldest_first_when_asked() -> None:
    """The order can be turned round."""
    client = _client(build_in_memory_graph_repos())
    item = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    client.patch(f"/api/v1/nodes/{item['id']}", json={"name": "Aliens"})

    listed = client.get(f"/api/v1/nodes/{item['id']}/history", params={"order": "asc"})

    assert [e["action"] for e in listed.json()] == ["created", "updated"]


def test_the_history_of_an_unknown_item_is_a_404() -> None:
    """Only an item the person can see has a history to read."""
    client = _client(build_in_memory_graph_repos())

    missing = client.get(f"/api/v1/nodes/{uuid.uuid7()}/history")

    assert missing.status_code == 404


def test_repositories_that_keep_no_history_list_nothing() -> None:
    """The store is optional on the bundle."""
    repos = build_in_memory_graph_repos()
    repos.history = None
    client = _client(repos)
    item = client.post("/api/v1/nodes", json={"name": "Alien"}).json()

    assert client.get(f"/api/v1/nodes/{item['id']}/history").json() == []


def test_a_change_can_be_undone_and_the_undo_is_listed() -> None:
    """The response says what was put back; the history gains an entry naming it."""
    repos = build_in_memory_graph_repos()
    client = _client(repos)
    item = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    client.patch(f"/api/v1/nodes/{item['id']}", json={"name": "Aliens"})
    entries = client.get(f"/api/v1/nodes/{item['id']}/history").json()

    undone = client.post(f"/api/v1/nodes/{item['id']}/history/{entries[0]['id']}/undo")

    assert undone.status_code == 200, undone.text
    assert undone.json()["restored"] == ["name"]
    assert undone.json()["skipped"] == []
    assert client.get(f"/api/v1/nodes/{item['id']}").json()["name"] == "Alien"
    newest = client.get(f"/api/v1/nodes/{item['id']}/history").json()[0]
    assert (newest["cause"], newest["undoes"]) == ("undo", entries[0]["id"])


def test_a_change_to_a_field_since_changed_is_reported_skipped() -> None:
    """Narrowed to one field, and left where it has moved on."""
    client = _client(build_in_memory_graph_repos())
    item = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    client.patch(f"/api/v1/nodes/{item['id']}", json={"name": "Aliens"})
    entry = client.get(f"/api/v1/nodes/{item['id']}/history").json()[0]
    client.patch(f"/api/v1/nodes/{item['id']}", json={"name": "Predator"})

    undone = client.post(
        f"/api/v1/nodes/{item['id']}/history/{entry['id']}/undo",
        json={"fields": ["name"]},
    )

    assert undone.json()["skipped"] == [{"field": "name", "reason": "changed_since"}]


def test_undoing_an_unknown_entry_or_a_creation_is_refused() -> None:
    """404 for no such entry, 400 for one that is not a change to details."""
    client = _client(build_in_memory_graph_repos())
    item = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    created = client.get(f"/api/v1/nodes/{item['id']}/history").json()[0]

    unknown = client.post(f"/api/v1/nodes/{item['id']}/history/{uuid.uuid7()}/undo")
    creation = client.post(f"/api/v1/nodes/{item['id']}/history/{created['id']}/undo")

    assert unknown.status_code == 404
    assert creation.status_code == 400


def test_a_bulk_action_can_be_undone_by_its_run() -> None:
    """Tagging two items in bulk, then undoing the run."""
    client = _client(build_in_memory_graph_repos())
    first = client.post("/api/v1/nodes", json={"name": "A"}).json()
    second = client.post("/api/v1/nodes", json={"name": "B"}).json()
    client.post(
        "/api/v1/nodes/tags", json={"ids": [first["id"], second["id"]], "add": ["x"]}
    )
    run = client.get(f"/api/v1/nodes/{first['id']}/history").json()[0]["run_id"]

    undone = client.post(f"/api/v1/nodes/runs/{run}/undo")

    assert undone.status_code == 200, undone.text
    assert undone.json()["run_id"] == run
    assert [item["restored"] for item in undone.json()["items"]] == [["tags"]] * 2
    assert client.get(f"/api/v1/nodes/{first['id']}").json()["tags"] == []


def test_undoing_an_unknown_run_is_a_404() -> None:
    """Nothing was done under that id."""
    client = _client(build_in_memory_graph_repos())

    assert client.post(f"/api/v1/nodes/runs/{uuid.uuid7()}/undo").status_code == 404
