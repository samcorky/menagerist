import uuid
from typing import TYPE_CHECKING

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.graph.adapters.api.dependencies import get_graph_repos, get_graph_uow
from app.modules.graph.adapters.persistence.in_memory_edge_repository import (
    InMemoryEdgeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_edge_type_repository import (
    InMemoryEdgeTypeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_repository import (
    InMemoryNodeRepository,
)
from app.modules.graph.adapters.persistence.in_memory_node_type_repository import (
    InMemoryNodeTypeRepository,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    create_in_memory_graph_uow,
)
from app.modules.graph.ports.unit_of_work import GraphRepos
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from fastapi import FastAPI


def _app_with_in_memory_graph() -> FastAPI:
    app = create_app()
    repos = GraphRepos(
        nodes=InMemoryNodeRepository(),
        edges=InMemoryEdgeRepository(),
        node_types=InMemoryNodeTypeRepository(),
        edge_types=InMemoryEdgeTypeRepository(),
    )
    app.dependency_overrides[get_graph_uow] = lambda: create_in_memory_graph_uow(repos)
    app.dependency_overrides[get_graph_repos] = lambda: repos
    return app


def _admin_client() -> TestClient:
    """A client acting as an administrator (structure deletes are admin-only)."""
    app = _app_with_in_memory_graph()
    actor = Actor(id=uuid.UUID(int=1), roles=frozenset({"admin"}))
    app.dependency_overrides[get_current_actor] = lambda: actor
    return TestClient(app)


def test_create_get_list_and_404_round_trip() -> None:
    """An edge type created via the API can be fetched and listed; a miss is 404."""
    client = TestClient(_app_with_in_memory_graph())

    create_response = client.post(
        "/api/v1/edge-types",
        json={
            "slug": "directed-by",
            "label": "Directed By",
            "reverse_label": "Directed",
            "directional": True,
        },
    )
    assert create_response.status_code == 201
    et = create_response.json()
    assert et["slug"] == "directed-by"
    assert et["label"] == "Directed By"
    assert et["reverse_label"] == "Directed"
    assert et["directional"] is True

    get_response = client.get(f"/api/v1/edge-types/{et['id']}")
    assert get_response.status_code == 200
    assert get_response.json() == et

    list_response = client.get("/api/v1/edge-types")
    assert list_response.status_code == 200
    assert et in list_response.json()

    missing_response = client.get(f"/api/v1/edge-types/{uuid.uuid4()}")
    assert missing_response.status_code == 404
    assert missing_response.json()["title"] == "EdgeTypeNotFoundError"


def test_create_edge_type_returns_409_on_slug_conflict() -> None:
    """POST with a duplicate slug returns 409."""
    client = TestClient(_app_with_in_memory_graph())
    client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Directed By"}
    )

    response = client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Duplicate"}
    )

    assert response.status_code == 409


def test_update_edge_type_applies_changes() -> None:
    """PATCH updates editable fields and leaves slug unchanged."""
    client = TestClient(_app_with_in_memory_graph())
    et = client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Directed By"}
    ).json()

    update_response = client.patch(
        f"/api/v1/edge-types/{et['id']}",
        json={"label": "Helmed By", "reverse_label": "Helmed"},
    )

    assert update_response.status_code == 200
    updated = update_response.json()
    assert updated["label"] == "Helmed By"
    assert updated["reverse_label"] == "Helmed"
    assert updated["slug"] == "directed-by"


def test_update_edge_type_returns_404_when_missing() -> None:
    """PATCH on a nonexistent edge type returns 404."""
    client = TestClient(_app_with_in_memory_graph())

    response = client.patch(
        f"/api/v1/edge-types/{uuid.uuid4()}", json={"label": "Ghost"}
    )

    assert response.status_code == 404


def test_delete_edge_type_then_get_returns_404() -> None:
    """DELETE soft-deletes the edge type; subsequent GET returns 404."""
    client = _admin_client()
    et = client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Directed By"}
    ).json()

    delete_response = client.delete(f"/api/v1/edge-types/{et['id']}")
    assert delete_response.status_code == 204

    assert client.get(f"/api/v1/edge-types/{et['id']}").status_code == 404
    assert et not in client.get("/api/v1/edge-types").json()


def test_delete_edge_type_returns_404_when_missing() -> None:
    """DELETE on a nonexistent edge type returns 404."""
    client = _admin_client()

    response = client.delete(f"/api/v1/edge-types/{uuid.uuid4()}")

    assert response.status_code == 404


def test_delete_edge_type_returns_409_when_edges_still_use_it() -> None:
    """DELETE returns 409 when active edges reference the edge type."""
    client = _admin_client()
    et = client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Directed By"}
    ).json()
    source = client.post("/api/v1/nodes", json={"name": "Ridley Scott"}).json()
    target = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    client.post(
        "/api/v1/edges",
        json={
            "source_id": source["id"],
            "target_id": target["id"],
            "type": "directed-by",
        },
    )

    response = client.delete(f"/api/v1/edge-types/{et['id']}")

    assert response.status_code == 409
    assert response.json()["title"] == "EdgeTypeInUseError"


def test_delete_edge_type_succeeds_when_no_active_edges_use_it() -> None:
    """DELETE succeeds when no active edges reference the edge type."""
    client = _admin_client()
    et = client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Directed By"}
    ).json()
    # A different edge type's edges should not block this deletion
    source = client.post("/api/v1/nodes", json={"name": "Ridley Scott"}).json()
    target = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    client.post(
        "/api/v1/edges",
        json={"source_id": source["id"], "target_id": target["id"], "type": "produced"},
    )

    response = client.delete(f"/api/v1/edge-types/{et['id']}")

    assert response.status_code == 204


def test_attributes_schema_round_trips_through_create_and_update() -> None:
    """attributes_schema is stored on create and can be updated via PATCH."""
    client = TestClient(_app_with_in_memory_graph())
    schema: dict[str, object] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"since": {"title": "Since", "type": "string", "format": "date"}},
    }

    et = client.post(
        "/api/v1/edge-types",
        json={
            "slug": "directed-by",
            "label": "Directed By",
            "attributes_schema": schema,
        },
    ).json()
    assert et["attributes_schema"] == schema

    new_schema: dict[str, object] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {},
    }
    updated = client.patch(
        f"/api/v1/edge-types/{et['id']}",
        json={"attributes_schema": new_schema},
    ).json()
    assert updated["attributes_schema"] == new_schema


def test_attribute_usage_and_purge_round_trip() -> None:
    """Usage counts edges holding a key; purge removes it and answers 204."""
    client = _admin_client()
    et = client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Directed by"}
    ).json()
    source = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    target = client.post("/api/v1/nodes", json={"name": "Ridley Scott"}).json()
    for attrs in ({"old": 1}, {"old": 2}, {}):
        client.post(
            "/api/v1/edges",
            json={
                "source_id": source["id"],
                "target_id": target["id"],
                "type": "directed-by",
                "attributes": attrs,
            },
        )
    base = f"/api/v1/edge-types/{et['id']}/attributes/old"

    assert client.get(f"{base}/usage").json() == {"count": 2}
    purge = client.delete(base)
    assert purge.status_code == 204
    assert purge.content == b""
    assert client.get(f"{base}/usage").json() == {"count": 0}


def test_attribute_usage_and_purge_return_404_for_missing_type() -> None:
    """Both endpoints report a missing edge type as 404."""
    client = _admin_client()
    base = f"/api/v1/edge-types/{uuid.uuid4()}/attributes/old"

    assert client.get(f"{base}/usage").status_code == 404
    assert client.delete(base).status_code == 404


def test_attribute_usage_can_filter_by_value() -> None:
    """`?value=` counts only edges whose attribute equals that string."""
    client = TestClient(_app_with_in_memory_graph())
    et = client.post(
        "/api/v1/edge-types", json={"slug": "directed-by", "label": "Directed by"}
    ).json()
    source = client.post("/api/v1/nodes", json={"name": "Alien"}).json()
    target = client.post("/api/v1/nodes", json={"name": "Ridley Scott"}).json()
    for status in ("Draft", "Live"):
        client.post(
            "/api/v1/edges",
            json={
                "source_id": source["id"],
                "target_id": target["id"],
                "type": "directed-by",
                "attributes": {"status": status},
            },
        )
    base = f"/api/v1/edge-types/{et['id']}/attributes/status/usage"

    assert client.get(base, params={"value": "Draft"}).json() == {"count": 1}


def test_attribute_usage_and_purge_can_target_a_group_sub_key() -> None:
    """`?sub_key=` counts and purges rows of a group array, not the whole key."""
    client = _admin_client()
    et = client.post(
        "/api/v1/edge-types", json={"slug": "loaned-to", "label": "Loaned to"}
    ).json()
    source = client.post("/api/v1/nodes", json={"name": "Drill"}).json()
    target = client.post("/api/v1/nodes", json={"name": "Neighbour"}).json()
    client.post(
        "/api/v1/edges",
        json={
            "source_id": source["id"],
            "target_id": target["id"],
            "type": "loaned-to",
            "attributes": {"terms": [{"note": "care", "duration": "2w"}]},
        },
    )
    base = f"/api/v1/edge-types/{et['id']}/attributes/terms"

    assert client.get(f"{base}/usage", params={"sub_key": "duration"}).json() == {
        "count": 1
    }
    purge = client.delete(base, params={"sub_key": "duration"})
    assert purge.status_code == 204
    assert purge.content == b""
    assert client.get(f"{base}/usage", params={"sub_key": "duration"}).json() == {
        "count": 0
    }


def test_item_type_limits_are_set_changed_and_cleared() -> None:
    """The limits round-trip, PATCH replaces them and an empty list clears one."""
    client = TestClient(_app_with_in_memory_graph())
    created = client.post(
        "/api/v1/edge-types",
        json={
            "slug": "signed-by",
            "label": "Signed by",
            "source_types": ["Book", "comic"],
            "target_types": ["person"],
        },
    )
    assert created.status_code == 201
    et = created.json()
    assert (et["source_types"], et["target_types"]) == (["book", "comic"], ["person"])

    plain = client.post("/api/v1/edge-types", json={"slug": "near", "label": "Near"})
    assert (plain.json()["source_types"], plain.json()["target_types"]) == ([], [])

    patched = client.patch(
        f"/api/v1/edge-types/{et['id']}",
        json={"source_types": [], "label": "Autograph"},
    )
    assert patched.status_code == 200
    assert (patched.json()["source_types"], patched.json()["target_types"]) == (
        [],
        ["person"],
    )

    blank = client.patch(f"/api/v1/edge-types/{et['id']}", json={"target_types": [" "]})
    assert blank.status_code == 400


def test_holder_is_set_changed_and_refused_without_a_direction() -> None:
    """`holder` round-trips, PATCH changes it, and a direction is required."""
    client = TestClient(_app_with_in_memory_graph())
    created = client.post(
        "/api/v1/edge-types",
        json={"slug": "located-in", "label": "Located in", "holder": "target"},
    )
    assert created.status_code == 201
    et = created.json()
    assert et["holder"] == "target"

    plain = client.post("/api/v1/edge-types", json={"slug": "near", "label": "Near"})
    assert plain.json()["holder"] == "none"

    patched = client.patch(f"/api/v1/edge-types/{et['id']}", json={"holder": "source"})
    assert patched.status_code == 200
    assert patched.json()["holder"] == "source"

    refused = client.patch(
        f"/api/v1/edge-types/{et['id']}", json={"directional": False}
    )
    assert refused.status_code == 400
    assert client.get(f"/api/v1/edge-types/{et['id']}").json()["directional"] is True
    unknown = client.post(
        "/api/v1/edge-types",
        json={"slug": "odd", "label": "Odd", "holder": "middle"},
    )
    assert unknown.status_code == 422


def test_a_subtype_is_created_moved_and_a_parent_protected() -> None:
    """Over the API: the parent comes back, null clears it, and deletion is refused."""
    client = _admin_client()
    family = client.post(
        "/api/v1/edge-types", json={"slug": "family", "label": "Family"}
    ).json()
    child = client.post(
        "/api/v1/edge-types",
        json={"slug": "parent-of", "label": "Parent of", "parent": "family"},
    )
    assert child.status_code == 201, child.text
    assert child.json()["parent"] == "family"
    address = f"/api/v1/edge-types/{child.json()['id']}"

    assert client.delete(f"/api/v1/edge-types/{family['id']}").status_code == 409
    assert client.patch(address, json={"label": "Parent"}).json()["parent"] == "family"
    assert client.patch(address, json={"parent": None}).json()["parent"] is None
    assert client.delete(f"/api/v1/edge-types/{family['id']}").status_code == 204
