"""Rules shared by the use cases that write a view."""

from typing import TYPE_CHECKING, Any

from app.modules.views.domain.errors import InvalidViewError
from app.shared_kernel.errors import ConflictError
from app.shared_kernel.slug_rules import derived_slug, given_slug
from app.shared_kernel.stored_query_limits import stored_query_problem

if TYPE_CHECKING:
    import uuid

    from app.modules.views.ports.filter_checker import FilterChecker
    from app.modules.views.ports.view_repository import ViewRepository
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.slug import Slug

# A path of its own under `/views`, so a view with this slug could not be read by it.
RESERVED_SLUGS = frozenset({"deleted"})


def explicit_slug(value: str) -> Slug:
    """Normalise a slug the caller gave, mapping an unusable one to a 400."""
    try:
        return given_slug(value, noun="view", reserved=RESERVED_SLUGS)
    except ValueError as exc:
        raise InvalidViewError(str(exc)) from exc


async def ensure_slug_is_free(
    views: ViewRepository,
    slug: Slug,
    scope: ContentFilter,
    *,
    excluding: uuid.UUID | None = None,
    advice: str = "",
) -> None:
    """Raise `ConflictError` if another live view in `scope` has `slug`."""
    if await _is_held(views, slug.value, scope, excluding):
        raise ConflictError(f"A view with slug '{slug}' already exists{advice}")


async def free_slug(
    views: ViewRepository,
    name: str,
    scope: ContentFilter,
    *,
    excluding: uuid.UUID | None = None,
) -> Slug:
    """Derive a slug from `name` that no other live view in `scope` has."""
    return await derived_slug(
        name,
        fallback="view",
        is_held=lambda slug: _is_held(views, slug, scope, excluding),
        reserved=RESERVED_SLUGS,
    )


async def ensure_setup_is_usable(
    setup: dict[str, Any], checker: FilterChecker, scope: ContentFilter
) -> None:
    """Refuse a setup that could not be stored or whose filter is malformed.

    Raises:
        InvalidViewError: If it is too large, too deeply nested, holds text that
            cannot be stored, or its filter is not a search query.
    """
    problem = stored_query_problem(setup, noun="A view")
    if problem is not None:
        raise InvalidViewError(problem)
    if setup.get("filter") is not None:
        await checker.check(setup["filter"], scope)


async def _is_held(
    views: ViewRepository,
    slug: str,
    scope: ContentFilter,
    excluding: uuid.UUID | None,
) -> bool:
    found = await views.get_by_slug(slug, scope=scope)
    return found is not None and found.id != excluding
