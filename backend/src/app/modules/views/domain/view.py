import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from app.modules.views.domain.errors import InvalidViewError
from app.shared_kernel.mixins import Identifiable, SoftDeletable
from app.shared_kernel.slug import Slug
from app.shared_kernel.stored_query_limits import stored_query_problem, value_problem

MAX_NAME_LENGTH = 120
# A path of its own under `/views`, so a view with this slug could not be read by it.
RESERVED_SLUGS = frozenset({"deleted"})


class ViewKind(StrEnum):
    """Which page of Explore a saved view opens."""

    MAP = "map"
    CONNECTIONS = "connections"
    TIMELINE = "timeline"


def setup_problem(setup: dict[str, Any]) -> str | None:
    """Say why `setup` could not be stored or returned safely, or `None` if it can.

    The filter is a whole search of its own, so it has the depth of one to itself.
    """
    rest = {key: value for key, value in setup.items() if key != "filter"}
    for part in (setup.get("filter"), rest):
        if isinstance(part, dict):
            problem = stored_query_problem(part, noun="A view")
            if problem is not None:
                return problem
    return None


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not 1 <= len(cleaned) <= MAX_NAME_LENGTH:
        raise InvalidViewError(
            f"A view name must be 1 to {MAX_NAME_LENGTH} characters."
        )
    problem = value_problem(cleaned, "A view name")
    if problem is not None:
        raise InvalidViewError(problem)
    return cleaned


@dataclass(kw_only=True, eq=False)
class View(Identifiable, SoftDeletable):
    """A way of looking at items that a person set up and named.

    `setup` is what the page needs to show it again: what is in it (`q`, `type`,
    `filter`) and what only its kind has. It holds no items, so it always shows what
    matches now.
    """

    name: str
    slug: Slug
    owner_id: uuid.UUID
    kind: ViewKind
    setup: dict[str, Any]

    @classmethod
    def create(
        cls,
        *,
        name: str,
        slug: Slug,
        owner_id: uuid.UUID,
        kind: ViewKind,
        setup: dict[str, Any],
    ) -> View:
        """Create a view with a new id and timestamps.

        Raises:
            InvalidViewError: If the trimmed name is not 1 to 120 characters.
        """
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            name=_clean_name(name),
            slug=slug,
            owner_id=owner_id,
            kind=kind,
            setup=setup,
            created_at=now,
            updated_at=now,
        )

    @property
    def filter(self) -> dict[str, Any] | None:
        """The saved filter, a search query, or `None` when it has none."""
        found = self.setup.get("filter")
        return found if isinstance(found, dict) else None

    def rename(self, name: str) -> None:
        """Change the name, leaving the slug alone so links keep working.

        Raises:
            InvalidViewError: If the trimmed name is not 1 to 120 characters.
        """
        with self.changing():
            self.name = _clean_name(name)

    def rename_slug(self, slug: Slug) -> None:
        """Change the slug, and with it the view's link."""
        with self.changing():
            self.slug = slug

    def replace_setup(self, kind: ViewKind, setup: dict[str, Any]) -> None:
        """Save another setup in place of this one.

        Raises:
            InvalidViewError: If it is for another kind: a view's link always opens
                the same page.
        """
        if kind is not self.kind:
            raise InvalidViewError("A view cannot be changed to another kind.")
        with self.changing():
            self.setup = setup
