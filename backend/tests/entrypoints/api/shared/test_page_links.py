"""The `Link` header of a page: `next` while more follow, `first` after page one."""

from urllib.parse import parse_qs, urlparse

import pytest
from starlette.requests import Request

from app.entrypoints.api.shared.http.http_headers import page_links

pytestmark = pytest.mark.fast


def _request(query: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "http",
            "server": ("test", 80),
            "path": "/api/v1/items",
            "query_string": query.encode(),
            "headers": [],
        }
    )


def _urls(links: str) -> dict[str, str]:
    """Each link's URL by relation."""
    found = {}
    for part in links.split(", "):
        url, _, rel = part.partition(">; rel=")
        found[rel.strip('"')] = url.removeprefix("<")
    return found


def test_the_first_page_names_only_the_next() -> None:
    """Page one links only to the page after it."""
    links = page_links(_request("limit=2&sort=name"), "c1")

    assert links is not None
    assert list(_urls(links)) == ["next"]
    assert parse_qs(urlparse(_urls(links)["next"]).query)["after"] == ["c1"]


def test_a_middle_page_names_next_first_and_first_drops_only_the_cursor() -> None:
    """A later page names next, then first, which keeps every other parameter."""
    links = page_links(_request("limit=2&sort=name&after=c1"), "c2")

    assert links is not None
    assert links.startswith("<")
    assert links.index('rel="next"') < links.index('rel="first"')
    urls = _urls(links)
    assert parse_qs(urlparse(urls["next"]).query)["after"] == ["c2"]
    assert parse_qs(urlparse(urls["first"]).query) == {"limit": ["2"], "sort": ["name"]}


def test_the_last_page_after_the_first_names_only_first() -> None:
    """The last page past page one still has a way back to the start."""
    links = page_links(_request("after=c2"), None)

    assert links is not None
    assert list(_urls(links)) == ["first"]
    assert urlparse(_urls(links)["first"]).query == ""


def test_a_one_page_list_has_no_link() -> None:
    """A list that fits one page has no `Link`."""
    assert page_links(_request("limit=50"), None) is None


def test_an_empty_cursor_is_the_first_page() -> None:
    """An empty `after` is no cursor."""
    assert page_links(_request("after="), None) is None
