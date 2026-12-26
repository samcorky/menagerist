"""Slug rules shared by creating and updating a collection."""

from typing import TYPE_CHECKING

from app.modules.collections.domain.errors import InvalidCollectionError
from app.shared_kernel.slug_rules import derived_slug, given_slug

if TYPE_CHECKING:
    import uuid

    from app.modules.collections.ports.collection_repository import CollectionRepository
    from app.shared_kernel.content_filter import ContentFilter
    from app.shared_kernel.slug import Slug


def explicit_slug(value: str) -> Slug:
    """Normalise a caller-supplied slug, mapping an unusable one to a 400."""
    try:
        return given_slug(value, noun="collection")
    except ValueError as exc:
        raise InvalidCollectionError(str(exc)) from exc


async def free_slug(
    collections: CollectionRepository,
    name: str,
    scope: ContentFilter,
    *,
    excluding: uuid.UUID | None = None,
) -> Slug:
    """Derive a slug from `name` that no other live collection in `scope` has.

    The collection `excluding` does not count as a holder.
    """
    return await derived_slug(
        name,
        fallback="collection",
        is_held=lambda slug: slug_is_held(
            collections, slug, scope, excluding=excluding
        ),
    )


async def slug_is_held(
    collections: CollectionRepository,
    slug: str,
    scope: ContentFilter,
    *,
    excluding: uuid.UUID | None = None,
) -> bool:
    """Whether another live collection in `scope` already has `slug`."""
    found = await collections.get_by_slug(slug, scope=scope)
    return found is not None and found.id != excluding
