from email.utils import formatdate, parsedate_to_datetime
from typing import TYPE_CHECKING, Any, Protocol

from .problem_response import (
    PRECONDITION_FAILED_DETAIL,
    PRECONDITION_FAILED_TITLE,
    problem_response,
)

if TYPE_CHECKING:
    from datetime import datetime

    from starlette.requests import Request
    from starlette.responses import Response

    from app.shared_kernel.paging import Cursor


LINK_DESCRIPTION = "RFC 8288 links: `next` while more follow, `first` after page one."


def http_date(dt: datetime) -> str:
    """Return an RFC 1123-formatted date string for the given datetime."""
    return formatdate(dt.timestamp(), usegmt=True)


def parse_http_date(value: str) -> datetime | None:
    """Parse an RFC 1123 date string, returning None if invalid."""
    try:
        return parsedate_to_datetime(value)
    except Exception:
        return None


def link_next_header(request: Request, after_cursor: str) -> str:
    """RFC 8288 Link header value pointing to the next page."""
    next_url = str(request.url.include_query_params(after=after_cursor))
    return f'<{next_url}>; rel="next"'


def link_first_header(request: Request) -> str:
    """RFC 8288 Link header value for the first page: this request, no cursor."""
    first_url = str(request.url.remove_query_params("after"))
    return f'<{first_url}>; rel="first"'


def page_links(request: Request, next_cursor: str | None) -> str | None:
    """The `Link` header of a page: `next` while there is one, `first` after the first.

    `next` comes first, so a reader that takes the first link finds the next page.
    """
    links = []
    if next_cursor is not None:
        links.append(link_next_header(request, next_cursor))
    if request.query_params.get("after"):
        links.append(link_first_header(request))
    return ", ".join(links) or None


def set_next_link(
    request: Request, response: Response, next_cursor: Cursor | None
) -> None:
    """Set `Link`: the next page when there is one, the first after page one."""
    links = page_links(request, None if next_cursor is None else next_cursor.encode())
    if links is not None:
        response.headers["Link"] = links


# --- OpenAPI response-dict helpers (used in router decorator `responses=`) ---


def conditional_get_responses() -> dict[int | str, dict[str, Any]]:
    """OpenAPI docs for ETag/Last-Modified on 200 and 304 on GET endpoints."""
    return {
        200: {
            "headers": {
                "ETag": {
                    "description": "Opaque version token for conditional requests.",
                    "schema": {"type": "string"},
                },
                "Last-Modified": {
                    "description": "RFC 1123 last-modification date.",
                    "schema": {"type": "string"},
                },
                "Cache-Control": {"schema": {"type": "string"}},
            }
        },
        304: {
            "description": "Not modified: the condition matched, so there is no body."
        },
    }


def conditional_patch_responses() -> dict[int | str, dict[str, Any]]:
    """OpenAPI docs for 412 Precondition Failed on conditional PATCH endpoints."""
    responses = problem_response(
        412,
        "Precondition failed: `If-Match` or `If-Unmodified-Since` no longer matches.",
        PRECONDITION_FAILED_TITLE,
        PRECONDITION_FAILED_DETAIL,
    )
    return {
        412: {
            **responses[412],
            "headers": {
                "ETag": {
                    "description": "Current ETag of the resource.",
                    "schema": {"type": "string"},
                }
            },
        }
    }


class PagedResult(Protocol):
    """What the paging headers read: a `Page`, or a result shaped like one."""

    @property
    def next(self) -> Cursor | None:
        """The cursor of the next page, or None on the last."""
        ...

    @property
    def total(self) -> int | None:
        """How many rows match, or None when the list did not count them."""
        ...


def set_page_headers(request: Request, response: Response, page: PagedResult) -> None:
    """Set `Link` to the next page, and `Total-Count` when the page knows the total."""
    set_next_link(request, response, page.next)
    if page.total is not None:
        response.headers["Total-Count"] = str(page.total)


def paging_responses(what: str) -> dict[int | str, dict[str, Any]]:
    """OpenAPI docs for the `Link` and `Total-Count` headers of a paged list.

    `what` names the rows counted, such as "API tokens".
    """
    return {
        200: {
            "headers": {
                "Link": {
                    "description": LINK_DESCRIPTION,
                    "schema": {"type": "string"},
                },
                "Total-Count": {
                    "description": f"{what} in total. Always exact.",
                    "schema": {"type": "integer"},
                },
            }
        }
    }
