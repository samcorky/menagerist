"""Router tests for /api/v1/views over in-memory adapters."""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.view_filters import get_filter_checker
from app.modules.views.adapters.api.dependencies import get_views_repos, get_views_uow
from app.modules.views.adapters.persistence.in_memory_filter_checker import (
    InMemoryFilterChecker,
)
from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.adapters.persistence.unit_of_work import (
    create_in_memory_views_uow,
)
from app.modules.views.domain.view_warning import ViewWarning
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.platform.shared_data import shared_data_path

BASE = "/api/v1/views"
FILTER: dict[str, Any] = {"v": 1, "where": {"op": "and", "children": []}}
MAP: dict[str, Any] = {
    "kind": "map",
    "q": "alien",
    "type": "film",
    "filter": FILTER,
    "field": {"key": "filmed_at", "sub_key": ""},
    "position": {"longitude": -0.5, "latitude": 51.25, "zoom": 9.0},
}


@dataclass
class Api:
    """A test client with the store and checker behind it."""

    client: TestClient
    store: InMemoryViewRepository
    checker: InMemoryFilterChecker

    def create(self, name: str = "Films", **setup: Any) -> dict[str, Any]:  # noqa: ANN401
        """Save a view and return its body."""
        response = self.client.post(
            BASE, json={"name": name, "setup": {"kind": "map", **setup}}
        )
        assert response.status_code == 201, response.text
        body: dict[str, Any] = response.json()
        return body


@pytest.fixture
def api() -> Api:
    """Return an app wired to in-memory views."""
    app = create_app()
    store = InMemoryViewRepository()
    repos = ViewsRepos(views=store)
    checker = InMemoryFilterChecker()
    app.dependency_overrides[get_views_uow] = lambda: create_in_memory_views_uow(repos)
    app.dependency_overrides[get_views_repos] = lambda: repos
    app.dependency_overrides[get_filter_checker] = lambda: checker
    return Api(client=TestClient(app), store=store, checker=checker)


def test_a_map_comes_back_as_it_was_sent(api: Api) -> None:
    """By its id and by its slug."""
    created = api.client.post(BASE, json={"name": "Near London", "setup": MAP})
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["slug"], body["setup"], body["warnings"]) == ("near-london", MAP, [])

    for address in (body["id"], "near-london"):
        assert api.client.get(f"{BASE}/{address}").json() == body


def test_a_timeline_comes_back_as_it_was_sent(api: Api) -> None:
    """One left as it opens needs only its kind."""
    setup = {
        "kind": "timeline",
        "q": None,
        "type": "poster",
        "filter": FILTER,
        "field": {"on": "connection", "key": "signed_on", "sub_key": ""},
        "within": "2020s",
        "oldest_first": True,
        "connections": [
            {"type": "at", "outgoing": True},
            {"type": "signed-by", "outgoing": False},
        ],
        "lanes": {
            "by": "field",
            "type": "gig",
            "key": "venue",
            "relationship": None,
            "direction": None,
            "part": "city",
            "layout": "one",
            "order": "own",
            "shown": ["Bristol", "Cardiff"],
            "most": 2,
            "rest": False,
            "none": False,
        },
    }
    body = api.client.post(BASE, json={"name": "Signings", "setup": setup}).json()
    assert (body["setup"], body["warnings"]) == (setup, [])
    listed = api.client.get(BASE, params={"kind": "timeline"}).json()
    assert [view["name"] for view in listed] == ["Signings"]

    plain = {"kind": "timeline"}
    body = api.client.post(BASE, json={"name": "All", "setup": plain}).json()
    assert body["setup"] == {
        "kind": "timeline",
        "q": None,
        "type": None,
        "filter": None,
        "field": None,
        "within": None,
        "oldest_first": False,
        "connections": None,
        "lanes": None,
    }


def test_a_timeline_is_kept_on_a_period_the_page_can_show(api: Api) -> None:
    """The page reads the same list of what is a period."""
    periods = json.loads(
        shared_data_path("contracts/timeline-periods.json").read_text(encoding="utf-8")
    )

    def status(period: str) -> int:
        setup = {"kind": "timeline", "within": period}
        return api.client.post(BASE, json={"name": "P", "setup": setup}).status_code

    assert {period: status(period) for period in periods["valid"]} == dict.fromkeys(
        periods["valid"], 201
    )
    assert {period: status(period) for period in periods["invalid"]} == dict.fromkeys(
        periods["invalid"], 422
    )


def test_a_connections_map_has_every_choice_filled_in(api: Api) -> None:
    """What was left out has its usual value, so a reader need not know them."""
    start = str(uuid.uuid7())
    setup = {
        "kind": "connections",
        "start": start,
        "display": {"icons": True, "names": "always"},
    }

    body = api.client.post(BASE, json={"name": "Around", "setup": setup}).json()

    assert body["setup"] == {
        "kind": "connections",
        "q": None,
        "type": None,
        "filter": None,
        "start": start,
        "steps": 1,
        "connection": None,
        "as_list": False,
        "display": {
            "colour": True,
            "icons": True,
            "arrows": False,
            "names": "always",
            "alone": True,
            "by_size": True,
            "size": 1.0,
            "spacing": 1.0,
        },
    }


@pytest.mark.parametrize(
    "setup",
    [
        {},
        {"kind": "calendar"},
        {"kind": "timeline", "field": {"on": "person", "key": "born"}},
        {"kind": "timeline", "steps": 2},
        {"kind": "timeline", "connections": [{"type": "at", "extra": 1}]},
        {"kind": "timeline", "connections": [{"type": "x"}] * 101},
        {"kind": "timeline", "lanes": {"by": "connection"}},
        {"kind": "timeline", "lanes": {"by": "type"}},
        {
            "kind": "timeline",
            "lanes": {
                "by": "type",
                "layout": "one",
                "order": "own",
                "shown": [],
                "most": 13,
            },
        },
        {
            "kind": "timeline",
            "lanes": {
                "by": "type",
                "layout": "one",
                "order": "own",
                "shown": ["x"] * 101,
            },
        },
        {"kind": "map", "steps": 2},
        {"kind": "map", "position": {"longitude": 181, "latitude": 0, "zoom": 1}},
        {"kind": "connections", "steps": 4},
        {"kind": "connections", "start": "not-an-id"},
        {"kind": "connections", "display": {"names": "always", "size": 3}},
        {"kind": "connections", "display": {"names": "never"}},
    ],
)
def test_a_setup_that_is_not_one_is_refused(api: Api, setup: dict[str, Any]) -> None:
    """Each kind takes only its own settings, within their limits."""
    response = api.client.post(BASE, json={"name": "Bad", "setup": setup})
    assert response.status_code == 422, response.text


def test_what_the_rules_refuse_has_its_own_status(api: Api) -> None:
    """A broken filter and a blank name are 400s, a taken slug a 409."""
    api.create("Films")
    for payload, status in (
        ({"name": "x", "setup": {"kind": "map", "filter": {"where": 3}}}, 400),
        ({"name": " ", "setup": {"kind": "map"}}, 400),
        ({"name": "x", "slug": "films", "setup": {"kind": "map"}}, 409),
    ):
        response = api.client.post(BASE, json=payload)
        assert response.status_code == status, response.text


def test_the_list_is_paged_and_narrowed(api: Api) -> None:
    """By name and by kind, with the total in a header."""
    api.create("Beaches")
    api.create("Attics")
    api.client.post(BASE, json={"name": "Family", "setup": {"kind": "connections"}})

    page = api.client.get(BASE, params={"sort": "name", "limit": 2})
    assert [v["name"] for v in page.json()] == ["Attics", "Beaches"]
    assert page.headers["Total-Count"] == "3"
    assert 'rel="next"' in page.headers["Link"]
    kind = api.client.get(BASE, params={"kind": "connections"}).json()
    assert [v["name"] for v in kind] == ["Family"]
    named = api.client.get(BASE, params={"q": "beach"}).json()
    assert [v["name"] for v in named] == ["Beaches"]


def test_a_view_is_changed_by_id_or_slug(api: Api) -> None:
    """The old slug stops working and the kind is fixed."""
    view = api.create("Films")

    changed = api.client.patch(
        f"{BASE}/films",
        json={"name": "Cinema", "regenerate_slug": True, "setup": MAP},
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["slug"], changed.json()["setup"]) == ("cinema", MAP)
    assert api.client.get(f"{BASE}/films").status_code == 404
    other = api.client.patch(
        f"{BASE}/{view['id']}", json={"setup": {"kind": "connections"}}
    )
    assert other.status_code == 400


def test_a_read_is_conditional_on_the_view_and_its_warnings(api: Api) -> None:
    """A warning that appears changes the tag, and a stale one cannot be saved over."""
    view = api.create("Films", filter=FILTER)
    address = f"{BASE}/{view['id']}"
    tag = api.client.get(address).headers["ETag"]
    same = {"If-None-Match": tag}
    assert api.client.get(address, headers=same).status_code == 304

    api.checker.warnings = [ViewWarning(path="where", message="Gone.")]
    read = api.client.get(address, headers=same)
    assert read.json()["warnings"] == [{"path": "where", "message": "Gone."}]
    stale = {"If-Match": tag}
    refused = api.client.patch(address, json={"name": "New"}, headers=stale)
    assert refused.status_code == 412
    current = {"If-Match": read.headers["ETag"]}
    saved = api.client.patch(address, json={"name": "New"}, headers=current)
    assert saved.status_code == 200
    assert api.client.get(address).headers["ETag"] == saved.headers["ETag"]


def test_a_deleted_view_can_be_restored_or_purged(api: Api) -> None:
    """From the deleted list, by its id."""
    view = api.create("Films")
    assert api.client.delete(f"{BASE}/films").status_code == 204
    [gone] = api.client.get(f"{BASE}/deleted").json()
    assert (gone["id"], gone["name"], gone["kind"]) == (view["id"], "Films", "map")

    restored = api.client.post(f"{BASE}/{view['id']}/restore")
    assert restored.json()["slug"] == "films"
    assert api.client.delete(f"{BASE}/{view['id']}/purge").status_code == 404
    api.client.delete(f"{BASE}/{view['id']}")
    assert api.client.delete(f"{BASE}/{view['id']}/purge").status_code == 204
    assert api.client.get(f"{BASE}/deleted").json() == []


def test_a_stored_setup_that_makes_no_sense_does_not_break_the_list(api: Api) -> None:
    """It reads as an empty view that says so; an unknown setting is left out."""
    broken, newer = api.create("Broken"), api.create("Newer", q="alien")
    api.store._views[uuid.UUID(broken["id"])].setup = {"position": "everywhere"}
    api.store._views[uuid.UUID(newer["id"])].setup["tilt"] = 3

    found = {v["name"]: v for v in api.client.get(BASE).json()}

    assert found["Broken"]["setup"]["position"] is None
    assert "cannot be read" in found["Broken"]["warnings"][0]["message"]
    assert (found["Newer"]["setup"]["q"], found["Newer"]["warnings"]) == ("alien", [])
