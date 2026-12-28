"""Router tests for /api/v1/collections over in-memory adapters."""

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.bridges.collection_items import get_item_lookup
from app.modules.collections.adapters.api.collection.schemas import CollectionResponse
from app.modules.collections.adapters.api.dependencies import (
    get_collections_repos,
    get_collections_uow,
)
from app.modules.collections.adapters.persistence.in_memory_collection_repository import (  # noqa: E501
    InMemoryCollectionRepository,
)
from app.modules.collections.adapters.persistence.in_memory_item_lookup import (
    InMemoryItemLookup,
)
from app.modules.collections.adapters.persistence.in_memory_membership_repository import (  # noqa: E501
    InMemoryMembershipRepository,
)
from app.modules.collections.adapters.persistence.unit_of_work import (
    create_in_memory_collections_uow,
)
from app.modules.collections.application.list_collections import CollectionSort
from app.modules.collections.ports.unit_of_work import CollectionsRepos
from app.shared_kernel.paging import decode_cursor

if TYPE_CHECKING:
    from collections.abc import Callable

BASE = "/api/v1/collections"


@dataclass
class Api:
    """A test client plus the controllable item lookup behind it."""

    client: TestClient
    items: InMemoryItemLookup

    def live_item(self) -> str:
        """Mark a fresh item id live and return it."""
        item_id = uuid.uuid7()
        self.items.live.add(item_id)
        return str(item_id)

    def create(self, name: str = "Shelf", **extra: str) -> dict[str, Any]:
        """Create a collection and return its JSON body."""
        response = self.client.post(BASE, json={"name": name, **extra})
        assert response.status_code == 201
        body: dict[str, Any] = response.json()
        return body


@pytest.fixture
def api() -> Api:
    """Return an app wired to in-memory repositories and a settable item lookup."""
    app = create_app()
    collections = InMemoryCollectionRepository()
    repos = CollectionsRepos(
        collections=collections,
        memberships=InMemoryMembershipRepository(collections),
    )
    items = InMemoryItemLookup()
    app.dependency_overrides[get_collections_uow] = lambda: (
        create_in_memory_collections_uow(repos)
    )
    app.dependency_overrides[get_collections_repos] = lambda: repos
    app.dependency_overrides[get_item_lookup] = lambda: items
    return Api(client=TestClient(app), items=items)


def test_create_returns_201_with_derived_slug_and_exact_body(api: Api) -> None:
    """POST creates a manual private collection with a derived slug."""
    response = api.client.post(
        BASE, json={"name": "  Weekend Watchlist ", "description": "Soon."}
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "id",
        "name",
        "slug",
        "description",
        "kind",
        "visibility",
        "definition",
        "summary",
        "favourite",
        "item_count",
        "item_count_capped",
        "warnings",
        "created_at",
        "updated_at",
    }
    assert body["name"] == "Weekend Watchlist"
    assert body["slug"] == "weekend-watchlist"
    assert body["description"] == "Soon."
    assert body["kind"] == "manual"
    assert body["visibility"] == "private"
    assert body["item_count"] == 0
    assert body["definition"] is None
    assert body["summary"] is None
    assert body["favourite"] is False
    assert body["item_count_capped"] is False
    assert body["warnings"] == []
    assert api.client.get(f"{BASE}/{body['id']}").json() == body


def test_create_with_explicit_slug_and_conflict_is_409(api: Api) -> None:
    """An explicit slug is used; reusing a live slug is a 409 problem."""
    created = api.create("Films", slug="movies")
    assert created["slug"] == "movies"

    response = api.client.post(BASE, json={"name": "Other", "slug": "movies"})

    assert response.status_code == 409
    assert response.json()["title"] == "ConflictError"


def test_create_blank_name_is_rejected(api: Api) -> None:
    """A blank name is refused by the domain as a validation problem (400)."""
    response = api.client.post(BASE, json={"name": "   "})

    assert response.status_code == 400
    assert response.json()["title"] == "InvalidCollectionError"


def test_create_overlong_name_is_422(api: Api) -> None:
    """A name over 120 characters fails request validation."""
    response = api.client.post(BASE, json={"name": "x" * 121})

    assert response.status_code == 422


def test_get_returns_collection_and_404_when_unknown(api: Api) -> None:
    """GET returns the collection with an ETag; an unknown id is a 404."""
    created = api.create("Shelf")

    response = api.client.get(f"{BASE}/{created['id']}")
    missing = api.client.get(f"{BASE}/{uuid.uuid4()}")

    assert response.status_code == 200
    assert response.json() == created
    assert response.headers["ETag"].startswith('W/"')
    assert missing.status_code == 404
    assert missing.json()["title"] == "CollectionNotFoundError"


def test_get_with_matching_etag_is_304(api: Api) -> None:
    """GET with If-None-Match of the current ETag returns 304."""
    created = api.create()
    etag = api.client.get(f"{BASE}/{created['id']}").headers["ETag"]

    response = api.client.get(
        f"{BASE}/{created['id']}", headers={"If-None-Match": etag}
    )

    assert response.status_code == 304


def test_patch_changes_name_and_description_keeps_slug(api: Api) -> None:
    """PATCH renames and sets a description; the slug is untouched."""
    created = api.create("Shelf")

    response = api.client.patch(
        f"{BASE}/{created['id']}", json={"name": "Renamed", "description": "Notes"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Renamed"
    assert body["description"] == "Notes"
    assert body["slug"] == "shelf"
    assert body["id"] == created["id"]
    assert body["updated_at"] > created["updated_at"]
    assert response.headers["ETag"] != ""


def test_patch_blank_description_clears_it_and_omitted_is_unchanged(api: Api) -> None:
    """A blank description clears; omitting it leaves it as it was."""
    created = api.create("Shelf", description="Notes")

    unchanged = api.client.patch(f"{BASE}/{created['id']}", json={"name": "Shelf 2"})
    cleared = api.client.patch(f"{BASE}/{created['id']}", json={"description": ""})

    assert unchanged.json()["description"] == "Notes"
    assert cleared.json()["description"] is None


def test_patch_keeps_item_count(api: Api) -> None:
    """PATCH responds with the current live item count."""
    created = api.create()
    api.client.put(
        f"{BASE}/{created['id']}/items", json={"item_ids": [api.live_item()]}
    )

    response = api.client.patch(f"{BASE}/{created['id']}", json={"name": "New"})

    assert response.json()["item_count"] == 1


def test_patch_if_match_current_etag_succeeds_and_stale_is_412(api: Api) -> None:
    """PATCH honours If-Match: the current ETag passes, a stale one is a 412."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    etag = api.client.get(url).headers["ETag"]

    ok = api.client.patch(url, json={"name": "One"}, headers={"If-Match": etag})
    stale = api.client.patch(url, json={"name": "Two"}, headers={"If-Match": etag})

    assert ok.status_code == 200
    assert ok.headers["ETag"] != etag
    assert stale.status_code == 412
    assert stale.headers["ETag"] == ok.headers["ETag"]
    assert api.client.get(url).json()["name"] == "One"


def test_patch_without_if_match_is_allowed(api: Api) -> None:
    """Like other entities, PATCH without a precondition header proceeds."""
    created = api.create()

    response = api.client.patch(f"{BASE}/{created['id']}", json={"name": "Free"})

    assert response.status_code == 200


def test_patch_unknown_is_404_and_blank_name_is_400(api: Api) -> None:
    """PATCH on a missing collection is 404; a blank name is a validation problem."""
    created = api.create()

    missing = api.client.patch(f"{BASE}/{uuid.uuid4()}", json={"name": "x"})
    blank = api.client.patch(f"{BASE}/{created['id']}", json={"name": " "})

    assert missing.status_code == 404
    assert blank.status_code == 400


def test_delete_returns_204_then_404_and_frees_the_slug(api: Api) -> None:
    """DELETE soft-deletes; GET is then 404 and the slug can be reused."""
    created = api.create("Shelf")

    deleted = api.client.delete(f"{BASE}/{created['id']}")
    after = api.client.get(f"{BASE}/{created['id']}")
    again = api.client.post(BASE, json={"name": "Other", "slug": "shelf"})

    assert deleted.status_code == 204
    assert deleted.content == b""
    assert after.status_code == 404
    assert again.status_code == 201
    assert api.client.delete(f"{BASE}/{created['id']}").status_code == 404


def test_list_pages_with_link_header_and_counts(api: Api) -> None:
    """GET list returns exact counts and a Link header while more pages remain."""
    first = api.create("A")
    second = api.create("B")
    third = api.create("C")
    api.client.put(
        f"{BASE}/{second['id']}/items",
        json={"item_ids": [api.live_item(), api.live_item()]},
    )

    page_one = api.client.get(BASE, params={"limit": 2})

    assert page_one.status_code == 200
    assert [c["id"] for c in page_one.json()] == [first["id"], second["id"]]
    assert [c["item_count"] for c in page_one.json()] == [0, 2]
    link = page_one.headers["Link"]
    assert 'rel="next"' in link
    assert decode_cursor(_next_after(page_one.headers["Link"])).id == uuid.UUID(
        second["id"]
    )

    page_two = api.client.get(
        BASE, params={"limit": 2, "after": _next_after(page_one.headers["Link"])}
    )

    assert [c["id"] for c in page_two.json()] == [third["id"]]
    assert 'rel="next"' not in page_two.headers.get("Link", "")
    assert 'rel="first"' not in page_one.headers["Link"]
    first_url = page_two.headers["Link"].split("<")[1].split(">")[0]
    assert "after" not in parse_qs(urlparse(first_url).query)
    assert 'rel="first"' in page_two.headers["Link"]


def _next_after(link: str) -> str:
    """The `after` cursor a `Link` header value points to."""
    url = link[link.index("<") + 1 : link.index(">")]
    return parse_qs(urlparse(url).query)["after"][0]


def test_list_empty_and_no_link_when_all_fit(api: Api) -> None:
    """An empty list is []; an exact fit has no Link header."""
    assert api.client.get(BASE).json() == []
    api.create("A")

    response = api.client.get(BASE, params={"limit": 1})

    assert len(response.json()) == 1
    assert 'rel="next"' not in response.headers.get("Link", "")


def test_list_without_counts_leaves_every_count_null(api: Api) -> None:
    """?counts=false lists the same collections with no count; the default counts."""
    shelf = api.create("Shelf")
    item = api.live_item()
    api.client.put(f"{BASE}/{shelf['id']}/items", json={"item_ids": [item]})

    bare = api.client.get(BASE, params={"counts": "false"}).json()
    counted = api.client.get(BASE).json()

    assert [(c["id"], c["item_count"]) for c in bare] == [(shelf["id"], None)]
    assert counted[0]["item_count"] == 1


def test_list_item_id_filter_returns_only_shelves_holding_it(api: Api) -> None:
    """?item_id= lists only the collections that hold the item."""
    holding = api.create("Holding")
    api.create("Empty")
    item = api.live_item()
    api.client.put(f"{BASE}/{holding['id']}/items", json={"item_ids": [item]})

    response = api.client.get(BASE, params={"item_id": item})

    assert [c["id"] for c in response.json()] == [holding["id"]]
    assert response.json()[0]["item_count"] == 1


def test_list_q_returns_only_matching_collections(api: Api) -> None:
    """?q= keeps collections whose name contains the text."""
    api.create("Tapes")
    api.create("Vinyl")

    response = api.client.get(BASE, params={"q": "ta"})

    assert [c["name"] for c in response.json()] == ["Tapes"]


def test_list_whitespace_q_is_unfiltered(api: Api) -> None:
    """A whitespace-only ?q= behaves as no filter."""
    api.create("Tapes")
    api.create("Vinyl")

    response = api.client.get(BASE, params={"q": "   "})

    assert len(response.json()) == 2


def test_list_q_over_200_characters_is_422(api: Api) -> None:
    """?q= is capped at 200 characters."""
    assert api.client.get(BASE, params={"q": "a" * 201}).status_code == 422
    assert api.client.get(BASE, params={"q": "a" * 200}).status_code == 200


def test_put_items_adds_and_is_idempotent(api: Api) -> None:
    """PUT adds items and reports how many were new; repeating adds none."""
    created = api.create()
    a, b = api.live_item(), api.live_item()
    url = f"{BASE}/{created['id']}/items"

    first = api.client.put(url, json={"item_ids": [a, b, a]})
    second = api.client.put(url, json={"item_ids": [a, b]})
    third = api.client.put(url, json={"item_ids": [a, api.live_item()]})

    assert first.status_code == 200
    assert first.json() == {"added": 2}
    assert second.json() == {"added": 0}
    assert third.json() == {"added": 1}
    assert api.client.get(f"{BASE}/{created['id']}").json()["item_count"] == 3


def test_put_items_with_unknown_item_names_it_and_adds_nothing(api: Api) -> None:
    """PUT with a non-item id is refused, naming the id; the shelf is unchanged."""
    created = api.create()
    good = api.live_item()
    bad = str(uuid.uuid4())

    response = api.client.put(
        f"{BASE}/{created['id']}/items", json={"item_ids": [good, bad]}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == f"Unknown or deleted items: {bad}"
    assert good not in response.json()["detail"]
    assert api.client.get(f"{BASE}/{created['id']}").json()["item_count"] == 0


def test_put_items_over_500_is_422(api: Api) -> None:
    """More than 500 ids fails request validation."""
    created = api.create()

    response = api.client.put(
        f"{BASE}/{created['id']}/items",
        json={"item_ids": [str(uuid.uuid4()) for _ in range(501)]},
    )

    assert response.status_code == 422


def test_put_items_malformed_id_is_422(api: Api) -> None:
    """A non-UUID id fails request validation."""
    created = api.create()

    response = api.client.put(
        f"{BASE}/{created['id']}/items", json={"item_ids": ["nope"]}
    )

    assert response.status_code == 422


def test_put_items_empty_list_adds_nothing(api: Api) -> None:
    """An empty id list is accepted and adds nothing."""
    created = api.create()

    response = api.client.put(f"{BASE}/{created['id']}/items", json={"item_ids": []})

    assert response.json() == {"added": 0}


def test_removing_an_item_lowers_the_count_and_repeats_safely(api: Api) -> None:
    """Removing one item returns 204, lowers the count, and can be repeated."""
    created = api.create()
    item = api.live_item()
    api.client.put(f"{BASE}/{created['id']}/items", json={"item_ids": [item]})
    url = f"{BASE}/{created['id']}/items/remove"

    first = api.client.post(url, json={"item_ids": [item]})
    second = api.client.post(url, json={"item_ids": [item]})

    assert first.status_code == 204
    assert second.status_code == 204
    assert api.client.get(f"{BASE}/{created['id']}").json()["item_count"] == 0


@pytest.mark.parametrize(
    "call",
    [
        lambda c, cid: c.put(f"{BASE}/{cid}/items", json={"item_ids": []}),
        lambda c, cid: c.post(
            f"{BASE}/{cid}/items/remove", json={"item_ids": [str(uuid.uuid4())]}
        ),
    ],
    ids=["put", "remove"],
)
def test_item_endpoints_404_for_unknown_collection(
    api: Api, call: Callable[[TestClient, uuid.UUID], Any]
) -> None:
    """Both item endpoints return 404 when the collection does not exist."""
    response = call(api.client, uuid.uuid4())

    assert response.status_code == 404
    assert response.json()["title"] == "CollectionNotFoundError"


def _etag(api: Api, collection_id: str) -> str:
    """Return the collection's current ETag."""
    return api.client.get(f"{BASE}/{collection_id}").headers["ETag"]


def test_etag_changes_when_items_are_added(api: Api) -> None:
    """Adding items moves the ETag, so a stale If-None-Match gets fresh counts."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    old = _etag(api, created["id"])
    api.client.put(f"{url}/items", json={"item_ids": [api.live_item()]})

    stale = api.client.get(url, headers={"If-None-Match": old})

    assert stale.status_code == 200
    assert stale.json()["item_count"] == 1
    assert stale.headers["ETag"] != old
    current = api.client.get(url, headers={"If-None-Match": stale.headers["ETag"]})
    assert current.status_code == 304


def test_etag_changes_when_an_item_is_removed(api: Api) -> None:
    """Removing an item moves the ETag and lowers the reported count."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    item = api.live_item()
    api.client.put(f"{url}/items", json={"item_ids": [item]})
    old = _etag(api, created["id"])
    api.client.post(f"{url}/items/remove", json={"item_ids": [item]})

    stale = api.client.get(url, headers={"If-None-Match": old})

    assert stale.status_code == 200
    assert stale.json()["item_count"] == 0
    assert stale.headers["ETag"] != old
    current = api.client.get(url, headers={"If-None-Match": stale.headers["ETag"]})
    assert current.status_code == 304


def test_patch_with_old_if_match_after_membership_change_is_412(api: Api) -> None:
    """Intended: membership changes alter the representation, so old If-Match fails."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    old = _etag(api, created["id"])
    api.client.put(f"{url}/items", json={"item_ids": [api.live_item()]})

    response = api.client.patch(url, json={"name": "Late"}, headers={"If-Match": old})

    assert response.status_code == 412


def test_etag_changes_when_a_live_item_disappears_without_a_collection_write(
    api: Api,
) -> None:
    """An item deleted elsewhere lowers item_count, so the old ETag must not 304."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    keep, gone = api.live_item(), api.live_item()
    api.client.put(f"{url}/items", json={"item_ids": [keep, gone]})
    first = api.client.get(url)
    old = first.headers["ETag"]
    assert first.json()["item_count"] == 2
    api.items.live.discard(uuid.UUID(gone))

    stale = api.client.get(url, headers={"If-None-Match": old})

    assert stale.status_code == 200
    assert stale.json()["item_count"] == 1
    assert stale.json()["updated_at"] == first.json()["updated_at"]
    new = stale.headers["ETag"]
    assert new != old
    assert api.client.get(url, headers={"If-None-Match": new}).status_code == 304
    assert api.client.get(url, headers={"If-None-Match": old}).status_code == 200


def test_patch_etag_follows_live_item_count(api: Api) -> None:
    """PATCH checks If-Match against the count-aware ETag and returns a matching one."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    keep, gone = api.live_item(), api.live_item()
    api.client.put(f"{url}/items", json={"item_ids": [keep, gone]})
    old = _etag(api, created["id"])
    api.items.live.discard(uuid.UUID(gone))
    fresh = _etag(api, created["id"])

    stale = api.client.patch(url, json={"name": "A"}, headers={"If-Match": old})
    ok = api.client.patch(url, json={"name": "B"}, headers={"If-Match": fresh})

    assert fresh != old
    assert stale.status_code == 412
    assert stale.headers["ETag"] == fresh
    assert ok.status_code == 200
    assert ok.json()["item_count"] == 1
    assert ok.headers["ETag"] == api.client.get(url).headers["ETag"]


def test_both_validators_after_live_count_drop_gets_200_not_304(api: Api) -> None:
    """If-None-Match decides alone: a matching If-Modified-Since must not give 304."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    keep, gone = api.live_item(), api.live_item()
    api.client.put(f"{url}/items", json={"item_ids": [keep, gone]})
    first = api.client.get(url)
    old_etag, last_modified = first.headers["ETag"], first.headers["Last-Modified"]
    api.items.live.discard(uuid.UUID(gone))

    stale = api.client.get(
        url, headers={"If-None-Match": old_etag, "If-Modified-Since": last_modified}
    )

    assert stale.status_code == 200
    assert stale.json()["item_count"] == 1
    assert stale.headers["ETag"] != old_etag
    assert stale.headers["Last-Modified"] == last_modified
    current = api.client.get(
        url,
        headers={
            "If-None-Match": stale.headers["ETag"],
            "If-Modified-Since": last_modified,
        },
    )
    assert current.status_code == 304
    assert current.headers["ETag"] == stale.headers["ETag"]


def test_if_modified_since_alone_still_gives_304_when_unchanged(api: Api) -> None:
    """With only If-Modified-Since the earlier behaviour is kept."""
    created = api.create()
    url = f"{BASE}/{created['id']}"
    last_modified = api.client.get(url).headers["Last-Modified"]

    response = api.client.get(url, headers={"If-Modified-Since": last_modified})

    assert response.status_code == 304


def test_create_blank_description_is_stored_as_null(api: Api) -> None:
    """A whitespace-only description on create is stored as null."""
    created = api.create("Shelf", description="   ")

    assert created["description"] is None


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_list_limit_out_of_range_is_422(api: Api, limit: int) -> None:
    """Limit must be between 1 and 100."""
    assert api.client.get(BASE, params={"limit": limit}).status_code == 422


def test_list_limit_bounds_are_accepted_and_link_is_correct(api: Api) -> None:
    """limit=1 pages one at a time; limit=100 returns everything without a Link."""
    first = api.create("A")
    second = api.create("B")

    one = api.client.get(BASE, params={"limit": 1})
    hundred = api.client.get(BASE, params={"limit": 100})

    assert [c["id"] for c in one.json()] == [first["id"]]
    assert decode_cursor(_next_after(one.headers["Link"])).id == uuid.UUID(first["id"])
    assert [c["id"] for c in hundred.json()] == [first["id"], second["id"]]
    assert 'rel="next"' not in hundred.headers.get("Link", "")


def test_list_q_ignores_accents(api: Api) -> None:
    """?q=cafe finds a collection named Café."""
    api.create("Café")
    api.create("Vinyl")

    response = api.client.get(BASE, params={"q": "cafe"})

    assert [c["name"] for c in response.json()] == ["Café"]


def test_patch_changes_slug_and_old_slug_stops_resolving(api: Api) -> None:
    """Patch changes slug and old slug stops resolving."""
    created = api.create("Shelf")

    response = api.client.patch(f"{BASE}/{created['id']}", json={"slug": "My Link"})

    assert response.status_code == 200
    assert response.json()["slug"] == "my-link"
    assert response.json()["id"] == created["id"]
    assert api.client.get(f"{BASE}/my-link").status_code == 200
    assert api.client.get(f"{BASE}/shelf").status_code == 404
    assert api.client.get(f"{BASE}/{created['id']}").status_code == 200


def test_patch_slug_conflict_is_409(api: Api) -> None:
    """Patch slug conflict is 409."""
    api.create("Taken")
    created = api.create("Shelf")

    response = api.client.patch(f"{BASE}/{created['id']}", json={"slug": "taken"})

    assert response.status_code == 409


def test_patch_unchanged_slug_is_a_success(api: Api) -> None:
    """Patch unchanged slug is a success."""
    created = api.create("Shelf")

    response = api.client.patch(f"{BASE}/{created['id']}", json={"slug": "shelf"})

    assert response.status_code == 200
    assert response.json()["slug"] == "shelf"


@pytest.mark.parametrize(
    "slug", ["", "   ", "!!!", "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"]
)
def test_patch_empty_unusable_or_uuid_slug_is_a_client_error(
    api: Api, slug: str
) -> None:
    """Patch empty unusable or uuid slug is a client error."""
    created = api.create("Shelf")

    response = api.client.patch(f"{BASE}/{created['id']}", json={"slug": slug})

    assert response.status_code == 400


def test_patch_regenerates_slug_from_renamed_name_with_suffix(api: Api) -> None:
    """Patch regenerates slug from renamed name with suffix."""
    api.create("Films")
    created = api.create("Shelf")
    api.client.patch(f"{BASE}/{created['id']}", json={"name": "Films"})

    response = api.client.patch(
        f"{BASE}/{created['id']}", json={"regenerate_slug": True}
    )

    assert response.status_code == 200
    assert response.json()["slug"] == "films-2"


def test_patch_slug_with_regenerate_is_rejected(api: Api) -> None:
    """Patch slug with regenerate is rejected."""
    created = api.create("Shelf")

    response = api.client.patch(
        f"{BASE}/{created['id']}", json={"slug": "x", "regenerate_slug": True}
    )

    assert response.status_code == 400
    assert api.client.get(f"{BASE}/shelf").status_code == 200


def test_create_with_uuid_shaped_slug_is_rejected(api: Api) -> None:
    """Create with uuid shaped slug is rejected."""
    response = api.client.post(BASE, json={"name": "Shelf", "slug": str(uuid.uuid7())})

    assert response.status_code == 400


def test_slug_patch_follows_if_match(api: Api) -> None:
    """Slug patch follows if match."""
    created = api.create("Shelf")
    stale = _etag(api, created["id"])
    assert (
        api.client.patch(f"{BASE}/{created['id']}", json={"name": "B"}).status_code
        == 200
    )

    response = api.client.patch(
        f"{BASE}/{created['id']}", json={"slug": "new"}, headers={"If-Match": stale}
    )
    fresh = api.client.patch(
        f"{BASE}/{created['id']}",
        json={"slug": "new"},
        headers={"If-Match": _etag(api, created["id"])},
    )

    assert response.status_code == 412
    assert fresh.status_code == 200
    assert fresh.headers["ETag"] != stale


def test_every_collection_route_accepts_id_or_slug(api: Api) -> None:
    """Every collection route accepts id or slug."""
    created = api.create("Shelf")
    item = api.live_item()

    for ref in (created["id"], "shelf"):
        url = f"{BASE}/{ref}"
        assert api.client.get(url).json()["id"] == created["id"]
        assert (
            api.client.patch(url, json={"description": ref}).json()["slug"] == "shelf"
        )
        assert (
            api.client.put(f"{url}/items", json={"item_ids": [item]}).status_code == 200
        )
        assert api.client.get(f"{url}/items/count").json() == {"count": 1}
        assert (
            api.client.post(
                f"{url}/items/remove", json={"item_ids": [item]}
            ).status_code
            == 204
        )
        assert api.client.get(f"{url}/items/count").json() == {"count": 0}

    assert api.client.delete(f"{BASE}/shelf").status_code == 204
    assert api.client.get(f"{BASE}/{created['id']}").status_code == 404


def test_unknown_slug_is_404_on_every_route(api: Api) -> None:
    """Unknown slug is 404 on every route."""
    item = uuid.uuid4()
    calls = [
        api.client.get(f"{BASE}/nope"),
        api.client.get(f"{BASE}/nope/items/count"),
        api.client.patch(f"{BASE}/nope", json={"name": "x"}),
        api.client.delete(f"{BASE}/nope"),
        api.client.put(f"{BASE}/nope/items", json={"item_ids": []}),
        api.client.post(f"{BASE}/nope/items/remove", json={"item_ids": [str(item)]}),
    ]

    assert [c.status_code for c in calls] == [404] * 6
    assert calls[0].json()["title"] == "CollectionNotFoundError"


def test_deleted_collections_slug_no_longer_resolves_and_is_reusable(api: Api) -> None:
    """Deleted collections slug no longer resolves and is reusable."""
    created = api.create("Shelf")
    api.client.delete(f"{BASE}/shelf")

    assert api.client.get(f"{BASE}/shelf").status_code == 404
    assert (
        api.client.patch(f"{BASE}/{created['id']}", json={"slug": "x"}).status_code
        == 404
    )
    again = api.create("Other")
    assert (
        api.client.patch(f"{BASE}/{again['id']}", json={"slug": "shelf"}).status_code
        == 200
    )
    assert api.client.get(f"{BASE}/shelf").json()["id"] == again["id"]


def test_list_sorts_by_a_key_and_pages_through_it(api: Api) -> None:
    """`sort` changes the order, and the `Link` keeps it for the next page."""
    for name in ["banana", "Apple", "cherry"]:
        api.create(name)

    first = api.client.get(BASE, params={"sort": "name", "limit": 2})
    second = api.client.get(
        BASE,
        params={
            "sort": "name",
            "limit": 2,
            "after": _next_after(first.headers["Link"]),
        },
    )

    assert [c["name"] for c in first.json()] == ["Apple", "banana"]
    assert "sort=name" in first.headers["Link"]
    assert [c["name"] for c in second.json()] == ["cherry"]
    assert 'rel="next"' not in second.headers.get("Link", "")


def test_list_order_desc_alone_lists_the_newest_first(api: Api) -> None:
    """With no `sort`, `order=desc` reverses the default order by id."""
    first = api.create("A")
    second = api.create("B")

    response = api.client.get(BASE, params={"order": "desc"})

    assert [c["id"] for c in response.json()] == [second["id"], first["id"]]


def test_list_an_old_bare_id_cursor_still_resumes_the_default_order(api: Api) -> None:
    """Links from before sorting carried the row's id, and still work."""
    first = api.create("A")
    second = api.create("B")

    response = api.client.get(BASE, params={"after": first["id"]})

    assert [c["id"] for c in response.json()] == [second["id"]]


def test_list_a_cursor_from_another_sort_is_a_400(api: Api) -> None:
    """Passing a name-sorted cursor to an id-ordered list names the mismatch."""
    api.create("A")
    api.create("B")
    first = api.client.get(BASE, params={"sort": "name", "limit": 1})

    response = api.client.get(
        BASE, params={"after": _next_after(first.headers["Link"])}
    )

    assert response.status_code == 400


def test_list_an_unreadable_cursor_is_a_400(api: Api) -> None:
    """A cursor that is not one is the caller's mistake."""
    assert api.client.get(BASE, params={"after": "not-a-cursor"}).status_code == 400


def test_list_an_unknown_sort_key_is_a_422(api: Api) -> None:
    """`sort` is an enum, so an unknown key is rejected with the accepted values."""
    response = api.client.get(BASE, params={"sort": "colour"})

    assert response.status_code == 422
    assert "name" in response.text


@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("sort", [key.value for key in CollectionSort])
def test_list_walks_every_sort_key_to_the_end_in_order(
    api: Api, sort: str, order: str
) -> None:
    """Following `Link` visits each collection once, in the order the key gives.

    The contract the list convention asks of a route: no id repeats or goes
    missing, and every key the enum declares orders correctly both ways.
    """
    created = [api.create(name) for name in ["b", "A", "b", "c", "B", "a", "c"]]
    expected_ids = {c["id"] for c in created}

    everything = api.client.get(
        BASE, params={"sort": sort, "order": order, "limit": 100}
    ).json()
    seen: list[dict[str, Any]] = []
    params: dict[str, Any] = {"sort": sort, "order": order, "limit": 2}
    while True:
        response = api.client.get(BASE, params=params)
        seen.extend(response.json())
        if 'rel="next"' not in response.headers.get("Link", ""):
            break
        params = {**params, "after": _next_after(response.headers["Link"])}

    assert [c["id"] for c in seen] == [c["id"] for c in everything]
    assert {c["id"] for c in seen} == expected_ids
    assert len(seen) == len(expected_ids)

    def key(collection: dict[str, Any]) -> str:
        name: str = collection[sort]
        return name.lower() if sort == "name" else name

    values = [key(c) for c in seen]
    assert values == sorted(values, reverse=order == "desc")


def test_the_sort_keys_a_route_declares_are_fields_of_the_collection() -> None:
    """The enum's keys are names in the response, so a client sorts by what it sees."""
    assert {key.value for key in CollectionSort} <= set(CollectionResponse.model_fields)


def test_list_says_how_many_collections_match_on_every_page(api: Api) -> None:
    """`Total-Count` is the filtered list, not the page; absent with an item filter."""
    for name in ("Tapes", "Tabs", "Vinyl"):
        api.create(name)
    holding = api.create("Holding")
    item = api.live_item()
    api.client.put(f"{BASE}/{holding['id']}/items", json={"item_ids": [item]})

    everything = api.client.get(BASE, params={"limit": 2})
    searched = api.client.get(BASE, params={"q": "ta", "limit": 1})
    holding_item = api.client.get(BASE, params={"item_id": item})

    assert everything.headers["Total-Count"] == "4"
    assert searched.headers["Total-Count"] == "2"
    assert "Total-Count" not in holding_item.headers


def test_patch_sets_resets_and_validates_the_summary(api: Api) -> None:
    """`summary` is null until set, kept by other edits, and can be reset."""
    created = api.create("Shelf")
    totals = [{"fn": "sum", "type": "film", "key": "price"}]

    assert created["summary"] is None
    chosen = api.client.patch(f"{BASE}/{created['id']}", json={"summary": totals})
    renamed = api.client.patch(f"{BASE}/{created['id']}", json={"name": "Other"})
    reset = api.client.patch(f"{BASE}/{created['id']}", json={"reset_summary": True})
    both = api.client.patch(
        f"{BASE}/{created['id']}", json={"summary": [], "reset_summary": True}
    )
    bad = api.client.patch(f"{BASE}/{created['id']}", json={"summary": [{"x": 1}]})
    unhashable = api.client.patch(
        f"{BASE}/{created['id']}", json={"summary": [{"fn": []}]}
    )
    repeated = api.client.patch(
        f"{BASE}/{created['id']}", json={"summary": [{"fn": "count"}] * 2}
    )

    assert chosen.json()["summary"] == totals
    assert renamed.json()["summary"] == totals
    assert reset.json()["summary"] is None
    assert both.status_code == 400
    assert (bad.status_code, unhashable.status_code, repeated.status_code) == (
        400,
        400,
        400,
    )


def test_patch_favourite_marks_it_without_touching_the_collection(api: Api) -> None:
    """A favourite-only PATCH sets the flag and leaves updated_at as it was."""
    created = api.create("Shelf")

    response = api.client.patch(f"{BASE}/{created['id']}", json={"favourite": True})

    assert response.status_code == 200
    assert response.json() == {**created, "favourite": True}
    assert api.client.get(f"{BASE}/{created['id']}").json()["favourite"] is True

    response = api.client.patch(f"{BASE}/{created['id']}", json={"favourite": False})

    assert response.json()["favourite"] is False
    assert api.client.get(f"{BASE}/{created['id']}").json() == created


def test_favourite_changes_the_etag_so_a_cached_copy_is_not_reused(api: Api) -> None:
    """The flag does not move updated_at, so the ETag has to carry it."""
    created = api.create("Shelf")
    before = api.client.get(f"{BASE}/{created['id']}").headers["ETag"]

    api.client.patch(f"{BASE}/{created['id']}", json={"favourite": True})

    after = api.client.get(f"{BASE}/{created['id']}")
    assert after.headers["ETag"] != before
    stale = api.client.get(f"{BASE}/{created['id']}", headers={"If-None-Match": before})
    assert stale.status_code == 200


def test_list_filters_by_favourite(api: Api) -> None:
    """favourite=true keeps the favourites, false the rest, absent all."""
    liked = api.create("Liked")
    api.create("Plain")
    api.client.patch(f"{BASE}/{liked['id']}", json={"favourite": True})

    def names(**params: str) -> list[str]:
        response = api.client.get(BASE, params=params)
        assert response.status_code == 200
        return sorted(c["name"] for c in response.json())

    assert names(favourite="true") == ["Liked"]
    assert names(favourite="false") == ["Plain"]
    assert names() == ["Liked", "Plain"]
