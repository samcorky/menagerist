"""The rules for a thing a person names and links to by slug, unique among theirs."""

import uuid
from typing import TYPE_CHECKING

from app.shared_kernel.slug import Slug, slugify

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

MAX_SLUG_LENGTH = 120
# Leaves room for a `-2`, `-3`... suffix when a derived slug is taken.
_DERIVED_SLUG_LENGTH = MAX_SLUG_LENGTH - 8


def is_uuid_shaped(value: str) -> bool:
    """Whether `value` parses as a UUID, so would be read as an id in a path."""
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def given_slug(
    value: str, *, noun: str, reserved: frozenset[str] = frozenset()
) -> Slug:
    """Normalise a slug a caller gave for a `noun`, such as "collection".

    Raises:
        ValueError: With words for the person, if it is too long, has no letters or
            numbers, looks like an id or is `reserved`.
    """
    too_long = f"A {noun} slug can be up to {MAX_SLUG_LENGTH} characters."
    if len(value) > MAX_SLUG_LENGTH:
        raise ValueError(too_long)
    try:
        slug = Slug(value)
    except ValueError as exc:
        raise ValueError(f"A {noun} slug must contain letters or numbers.") from exc
    if len(slug.value) > MAX_SLUG_LENGTH:
        raise ValueError(too_long)
    if is_uuid_shaped(slug.value):
        raise ValueError(f"A {noun} slug cannot look like an id.")
    if slug.value in reserved:
        raise ValueError(f"'{slug}' cannot be used as a {noun} slug.")
    return slug


async def derived_slug(
    name: str,
    *,
    fallback: str,
    is_held: Callable[[str], Awaitable[bool]],
    reserved: frozenset[str] = frozenset(),
) -> Slug:
    """Derive a slug from `name`, suffixing `-2`, `-3`... until it is not held.

    A candidate that looks like an id or is `reserved` is skipped too, so a derived
    slug is never ambiguous in a path. A name with nothing usable gives `fallback`.
    """
    base = slugify(name)[:_DERIVED_SLUG_LENGTH].strip("-") or fallback
    candidate = base
    number = 2
    while (
        is_uuid_shaped(candidate) or candidate in reserved or await is_held(candidate)
    ):
        candidate = f"{base}-{number}"
        number += 1
    return Slug(candidate)
