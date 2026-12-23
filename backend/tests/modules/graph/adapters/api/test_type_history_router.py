"""An item type's and a connection type's history over the API (#1330)."""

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


def test_an_item_types_changes_are_listed_newest_first() -> None:
    """A type's own entries carry no item, and say what each field was and became."""
    client = _client(build_in_memory_graph_repos())
    made = client.post(
        "/api/v1/node-types", json={"slug": "film", "label": "Film"}
    ).json()
    client.patch(f"/api/v1/node-types/{made['id']}", json={"label": "Movie"})

    listed = client.get(f"/api/v1/node-types/{made['id']}/history")

    assert listed.status_code == 200, listed.text
    updated, created = listed.json()
    assert (updated["subject_kind"], updated["action"]) == ("node_type", "updated")
    assert updated["item_ids"] == []
    assert updated["changes"] == {"label": {"old": "Film", "new": "Movie"}}
    assert created["action"] == "created"
    assert listed.headers["Total-Count"] == "2"


def test_a_connection_types_changes_are_listed() -> None:
    """The same for a connection type."""
    client = _client(build_in_memory_graph_repos())
    made = client.post(
        "/api/v1/edge-types", json={"slug": "owns", "label": "Owns"}
    ).json()

    listed = client.get(f"/api/v1/edge-types/{made['id']}/history")

    (created,) = listed.json()
    assert (created["subject_kind"], created["action"]) == ("edge_type", "created")


def test_the_history_of_an_unknown_type_is_a_404() -> None:
    """Only a type the person can see has a history to read."""
    client = _client(build_in_memory_graph_repos())

    assert client.get(f"/api/v1/node-types/{uuid.uuid7()}/history").status_code == 404
    assert client.get(f"/api/v1/edge-types/{uuid.uuid7()}/history").status_code == 404
