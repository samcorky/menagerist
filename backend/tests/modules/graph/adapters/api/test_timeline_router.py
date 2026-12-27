"""The timeline routes, on a poster that is signed twice."""

import uuid
from typing import TYPE_CHECKING, Any

import pytest
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.modules.graph.adapters.api.dependencies import get_graph_repos, get_graph_uow
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.modules.graph.ports.unit_of_work import GraphRepos

ALICE = uuid.UUID(int=71)
DATE: dict[str, Any] = {"type": "string", "x-menagerist": {"kind": "partialdate"}}


def _schema(key: str) -> dict[str, Any]:
    return {"type": "object", "properties": {key: DATE}}


class Shelf:
    """A client with one poster on it, signed by two people."""

    def __init__(self, client: TestClient, repos: GraphRepos) -> None:
        self.client, self.repos = client, repos
        self.made(
            "node-types",
            slug="poster",
            label="Poster",
            attributes_schema=_schema("printed"),
        )
        self.made(
            "edge-types",
            slug="signed-by",
            label="Signed by",
            attributes_schema=_schema("signed_on"),
        )
        self.poster = self.made(
            "nodes", name="Alien", type="poster", attributes={"printed": "1979"}
        )
        self.signatures = {
            name: self.made(
                "edges",
                source_id=self.poster,
                target_id=self.made("nodes", name=name),
                type="signed-by",
                attributes={"signed_on": when},
            )
            for name, when in (("Sigourney", "2023-05-01"), ("Ridley", "2019-10"))
        }

    def made(self, what: str, **body: object) -> str:
        """Create something and return its id."""
        response = self.client.post(f"/api/v1/{what}", json=body)
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    def ask(self, path: str = "", **body: object) -> dict[str, Any]:
        """Read the timeline."""
        response = self.client.post(f"/api/v1/nodes/timeline{path}", json=body)
        assert response.status_code == 200, response.text
        answer: dict[str, Any] = response.json()
        return answer


@pytest.fixture
def shelf(as_user: Callable[..., None]) -> Shelf:
    """An app over in-memory repositories."""
    app = create_app()
    repos = build_in_memory_graph_repos()
    app.dependency_overrides[get_graph_repos] = lambda: repos
    app.dependency_overrides[get_graph_uow] = lambda: create_in_memory_graph_uow(repos)
    as_user(app, ALICE)
    return Shelf(TestClient(app), repos)


def test_a_poster_is_shown_gaining_its_signatures(shelf: Shelf) -> None:
    """The newest first unless told, each with who signed it."""
    answer = shelf.ask(about=shelf.poster, order="asc")

    assert [
        (e["date"], e["item"]["name"], e["other"] and e["other"]["name"])
        for e in answer["events"]
    ] == [
        ("1979", "Alien", None),
        ("2019-10", "Alien", "Ridley"),
        ("2023-05-01", "Alien", "Sigourney"),
    ]
    printed, first, _ = answer["events"]
    assert printed["connection_id"] is None
    assert first["connection_id"] == shelf.signatures["Ridley"]
    assert first["field"] == {
        "on": "connection",
        "type": "signed-by",
        "key": "signed_on",
        "sub_key": "",
        "label": "signed_on",
    }
    newest = shelf.ask(about=shelf.poster)["events"]
    assert [e["date"] for e in newest] == ["2023-05-01", "2019-10", "1979"]


def test_a_connected_items_date_says_how_it_is_joined(shelf: Shelf) -> None:
    """From the person, a poster designed on no known date is placed by its printing."""
    ellen = shelf.made("nodes", name="Ellen")
    shelf.made("edge-types", slug="designed", label="Designed")
    shelf.made("edges", source_id=ellen, target_id=shelf.poster, type="designed")

    assert shelf.ask(about=ellen)["events"] == []
    (event,) = shelf.ask(about=ellen, connected=True)["events"]
    assert (event["date"], event["item"]["name"], event["other"]) == (
        "1979",
        "Alien",
        None,
    )
    assert event["through"] == {"type": "designed", "outgoing": True}
    assert event["connection_id"] is None


def test_a_page_is_followed_by_its_cursor(shelf: Shelf) -> None:
    """Which another order refuses, as it does one that is made up."""
    page = shelf.ask(limit=2, start="1979", end="2019")
    assert [e["date"] for e in page["events"]] == ["2019-10", "1979"]
    assert page["next_cursor"] is None
    first = shelf.ask(limit=2)
    rest = shelf.ask(limit=2, cursor=first["next_cursor"])
    assert [e["date"] for e in rest["events"]] == ["1979"]
    for body in (
        {"cursor": "nonsense"},
        {"cursor": first["next_cursor"], "order": "asc"},
    ):
        assert shelf.client.post("/api/v1/nodes/timeline", json=body).status_code == 400


def test_a_summary_and_what_has_no_date(shelf: Shelf) -> None:
    """Counted by period, with the fields to choose from; one can be kept to."""
    plain = shelf.made("nodes", name="Mug")
    summary = shelf.ask("/summary", scale="decade")
    assert summary["periods"] == [
        {"start": "1970", "count": 1},
        {"start": "2010", "count": 1},
        {"start": "2020", "count": 1},
    ]
    assert (summary["undated"], summary["undated_capped"]) == (1, False)
    assert {f["key"] for f in summary["fields"]} == {"printed", "signed_on"}

    signed = {"on": "connection", "key": "signed_on"}
    assert len(shelf.ask(field=signed)["events"]) == 2
    undated = shelf.ask("/undated")
    assert [i["id"] for i in undated["items"]] == [plain]
    page = shelf.ask("/undated", field={"on": "item", "key": "printed"}, limit=2)
    assert len(page["items"]) == 2
    rest = shelf.ask(
        "/undated",
        field={"on": "item", "key": "printed"},
        limit=2,
        cursor=page["next_cursor"],
    )
    assert [i["name"] for i in rest["items"]] == ["Mug"]


def test_a_bad_request_says_what_is_wrong(shelf: Shelf) -> None:
    """A bound that is not a date is a 400, an unknown item a 404."""
    for body, status in (
        ({"start": "soon"}, 400),
        ({"about": str(uuid.uuid7())}, 404),
        ({"limit": 101}, 422),
        ({"field": {"on": "item", "key": "a", "extra": 1}}, 422),
    ):
        response = shelf.client.post("/api/v1/nodes/timeline", json=body)
        assert response.status_code == status, response.text


def test_what_was_deleted_meanwhile_is_left_out(
    shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its date was read, but there is no longer an item to show for it."""

    async def nothing(*_: object, **__: object) -> list[object]:
        return []

    monkeypatch.setattr(shelf.repos.nodes, "list", nothing)
    assert shelf.ask()["events"] == []
    assert shelf.ask("/undated")["items"] == []


def test_an_event_says_what_its_item_is_connected_to(shelf: Shelf) -> None:
    """In the ways asked for, the first few of each and how many there are."""
    for n in range(4):
        fair = shelf.made("nodes", name=f"Fair {n}")
        shelf.made("edges", source_id=shelf.poster, target_id=fair, type="shown-at")
    kind = {"type": "shown-at", "outgoing": True}

    assert kind in shelf.ask("/connections")["connections"]
    (event,) = shelf.ask(end="1980", connections=[kind])["events"]
    assert event["attributes"] == {}
    (shown,) = event["connections"]
    assert [i["name"] for i in shown["items"]] == ["Fair 0", "Fair 1", "Fair 2"]
    assert (shown["type"], shown["outgoing"], shown["total"]) == ("shown-at", True, 4)
    (every,) = shelf.ask(end="1980", connections="every")["events"]
    assert {c["type"] for c in every["connections"]} == {"shown-at", "signed-by"}
    bad = {"connections": "some"}
    assert shelf.client.post("/api/v1/nodes/timeline", json=bad).status_code == 422


SIGNERS: dict[str, Any] = {
    "by": "related",
    "relationship": "signed-by",
    "direction": "out",
}


def test_events_are_split_into_lanes_and_lanes_listed(shelf: Shelf) -> None:
    """Each signature under who signed; the poster's own date under both."""
    events = shelf.ask(order="asc", lanes=SIGNERS)["events"]
    assert [(e["date"], [lane["label"] for lane in e["lanes"]]) for e in events] == [
        ("1979", ["Ridley", "Sigourney"]),
        ("2019-10", ["Ridley"]),
        ("2023-05-01", ["Sigourney"]),
    ]
    assert shelf.ask()["events"][0]["lanes"] == []

    listed = shelf.ask("/lanes", lanes=SIGNERS, limit=1)
    assert listed["more"] == 1
    (busiest,) = listed["lanes"]
    assert {k: busiest[k] for k in ("label", "count", "first", "last")} == {
        "label": "Ridley",
        "count": 2,
        "first": "1979",
        "last": "2019-10",
    }


def test_some_lanes_events_are_kept(shelf: Shelf) -> None:
    """By key, and what the lanes shown leave over."""
    ridley = shelf.ask("/lanes", lanes=SIGNERS)["lanes"][0]["key"]

    def dates(**keep: object) -> list[str]:
        answer = shelf.ask(order="asc", lanes={**SIGNERS, **keep})
        return [e["date"] for e in answer["events"]]

    assert dates(only=[ridley]) == ["1979", "2019-10"]
    assert dates(beyond=[ridley]) == ["1979", "2023-05-01"]
    assert dates(only=[None]) == []
    periods = shelf.ask("/summary", scale="decade", lanes={**SIGNERS, "only": [ridley]})
    assert periods["periods"] == [
        {"start": "1970", "count": 1},
        {"start": "2010", "count": 1},
    ]


@pytest.mark.parametrize(
    "lanes",
    [
        {"by": "connection"},
        {"by": "type", "only": ["x" * 10_001]},
        {"by": "type", "order": "count"},
    ],
)
def test_lanes_that_cannot_be_are_refused(shelf: Shelf, lanes: object) -> None:
    """Before they are read."""
    response = shelf.client.post("/api/v1/nodes/timeline", json={"lanes": lanes})
    assert response.status_code == 422, response.text


def test_a_field_that_cannot_name_lanes_is_refused(shelf: Shelf) -> None:
    """As a query that does not fit the types is, saying where."""
    response = shelf.client.post(
        "/api/v1/nodes/timeline/lanes",
        json={"lanes": {"by": "field", "type": "poster", "key": "printed"}},
    )
    assert response.status_code == 400, response.text
    assert response.json()["detail"].startswith("lanes: ")


def test_bands_are_counted_by_month(shelf: Shelf) -> None:
    """In the order asked, by month unless another scale is."""
    ridley = shelf.ask("/lanes", lanes=SIGNERS)["lanes"][0]["key"]
    bands = [{"only": [ridley]}, {"beyond": [ridley]}, {"only": [None]}]

    found = shelf.ask("/lanes/periods", lanes=SIGNERS, bands=bands)

    assert found == {
        "bands": [
            {
                "count": 2,
                "periods": [
                    {"start": "1979", "count": 1},
                    {"start": "2019-10", "count": 1},
                ],
            },
            {
                "count": 2,
                "periods": [
                    {"start": "1979", "count": 1},
                    {"start": "2023-05", "count": 1},
                ],
            },
            {"count": 0, "periods": []},
        ],
        "warnings": [],
    }
    by_decade = shelf.ask("/lanes/periods", lanes=SIGNERS, bands=bands, scale="decade")
    assert by_decade["bands"][0]["periods"] == [
        {"start": "1970", "count": 1},
        {"start": "2010", "count": 1},
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"bands": [{"only": [None]}]},
        {"lanes": SIGNERS, "bands": []},
        {"lanes": SIGNERS, "bands": [{"only": [None]}] * 21},
        {"lanes": SIGNERS, "bands": [{"every": True}]},
    ],
)
def test_bands_that_cannot_be_are_refused(shelf: Shelf, body: object) -> None:
    """Without lanes, or with none, too many or one malformed."""
    response = shelf.client.post("/api/v1/nodes/timeline/lanes/periods", json=body)
    assert response.status_code == 422, response.text
