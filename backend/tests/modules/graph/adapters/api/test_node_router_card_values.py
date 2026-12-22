"""Lists and searches carry the worked-out values a card shows."""

from typing import Any

from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.modules.graph.adapters.api.dependencies import get_graph_repos, get_graph_uow
from app.modules.graph.adapters.persistence.in_memory_external_conditions import (
    InMemoryExternalConditions,
)
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)


def _client() -> TestClient:
    app = create_app()
    provider = InMemoryExternalConditions()
    repos = build_in_memory_graph_repos(external=provider, definitions=provider)
    app.dependency_overrides[get_graph_uow] = lambda: create_in_memory_graph_uow(repos)
    app.dependency_overrides[get_graph_repos] = lambda: repos
    return TestClient(app)


def _type(client: TestClient, slug: str, highlights: list[str]) -> None:
    """A type with a worked-out count of what is part of it."""
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "members": {
                "title": "Members",
                "x-menagerist": {
                    "kind": "computed",
                    "result": "number",
                    "expression": {
                        "v": 1,
                        "expr": {
                            "op": "related",
                            "fn": "count",
                            "relationship": "part-of",
                            "direction": "in",
                        },
                    },
                },
            }
        },
        "x-menagerist": {
            "version": 1,
            "highlights": {"card": [{"key": key} for key in highlights]},
        },
    }
    made = client.post(
        "/api/v1/node-types",
        json={"slug": slug, "label": slug.title(), "attributes_schema": schema},
    )
    assert made.status_code == 201, made.text


def _set(client: TestClient) -> tuple[str, str, str]:
    """A shown set with two members, and a set whose card shows nothing worked out."""
    made = client.post(
        "/api/v1/edge-types",
        json={
            "slug": "part-of",
            "label": "Part of",
            "reverse_label": "Includes",
            "directional": True,
        },
    )
    assert made.status_code == 201, made.text
    _type(client, "shown", ["members"])
    _type(client, "plain", [])
    ids = []
    for name, slug in (("Series", "shown"), ("Quiet", "plain")):
        ids.append(
            client.post("/api/v1/nodes", json={"name": name, "type": slug}).json()["id"]
        )
    for name in ("One", "Two"):
        member = client.post("/api/v1/nodes", json={"name": name}).json()["id"]
        joined = client.post(
            "/api/v1/edges",
            json={"source_id": member, "target_id": ids[0], "type": "part-of"},
        )
        assert joined.status_code == 201, joined.text
    return ids[0], ids[1], ""


def _values(item: dict[str, Any]) -> dict[str, Any] | None:
    found = item["computed"]
    return None if found is None else {c["key"]: c["value"] for c in found}


def test_the_list_gives_the_worked_out_values_a_card_shows() -> None:
    """An item whose type highlights a worked-out field carries it; others do not."""
    client = _client()
    shown, plain, _ = _set(client)

    listed = {n["id"]: n for n in client.get("/api/v1/nodes?type=shown").json()}
    other = {n["id"]: n for n in client.get("/api/v1/nodes?type=plain").json()}

    assert _values(listed[shown]) == {"members": 2}
    assert _values(other[plain]) is None


def test_a_search_gives_the_worked_out_values_a_card_shows() -> None:
    """Search pages carry them the same way."""
    client = _client()
    shown, plain, _ = _set(client)

    response = client.post(
        "/api/v1/nodes/search", json={"query": {"v": 1, "where": None}}
    )

    found = {n["id"]: n for n in response.json()["items"]}
    assert _values(found[shown]) == {"members": 2}
    assert _values(found[plain]) is None
