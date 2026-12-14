"""A named area a person keeps, to search inside."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from app.shared_kernel.errors import ConflictError, NotFoundError, ValidationError
from app.shared_kernel.mixins import Identifiable, Owned, Timestamped
from app.shared_kernel.outline import (
    MAX_OUTLINE_POINTS,
    MIN_RING_POINTS,
    Outline,
    outline_size,
)

MAX_AREA_NAME: Final = 200
# Enough for anyone's places, and few enough to list without paging.
MAX_AREAS: Final = 200


class InvalidAreaError(ValidationError):
    """Raised for an area with no name or a shape that is not one."""


class AreaNotFoundError(NotFoundError):
    """Raised when there is no such area in the caller's scope."""


class AreaLimitError(ConflictError):
    """Raised when a person already keeps as many areas as they may."""


def _named(name: str) -> str:
    name = name.strip()
    if not name or len(name) > MAX_AREA_NAME:
        msg = f"Give the area a name of up to {MAX_AREA_NAME} characters."
        raise InvalidAreaError(msg)
    return name


def _checked(outline: Outline) -> Outline:
    if not outline or not all(outline):
        msg = "An area needs an outline."
        raise InvalidAreaError(msg)
    if outline_size(outline) > MAX_OUTLINE_POINTS:
        msg = f"That outline has more than {MAX_OUTLINE_POINTS:,} corners."
        raise InvalidAreaError(msg)
    for ring in (ring for polygon in outline for ring in polygon):
        if len(ring) < MIN_RING_POINTS or ring[0] != ring[-1]:
            msg = "Each ring needs at least three corners and must end where it began."
            raise InvalidAreaError(msg)
        if not all(-180 <= lon <= 180 and -90 <= lat <= 90 for lon, lat in ring):
            msg = "Every corner must be on the globe."
            raise InvalidAreaError(msg)
    return outline


@dataclass(kw_only=True, eq=False)
class Area(Identifiable, Owned, Timestamped):
    """A name and the outline it stands for, owned by one person."""

    name: str
    outline: Outline

    def __post_init__(self) -> None:
        """Tidy the name and refuse what is not a shape."""
        self.name = _named(self.name)
        self.outline = _checked(self.outline)

    def rename(self, name: str) -> None:
        """Call the area something else.

        Raises:
            InvalidAreaError: If the name will not do.
        """
        self.name = _named(name)
        self.updated_at = datetime.now(UTC)

    @classmethod
    def create(cls, *, owner_id: uuid.UUID, name: str, outline: Outline) -> Area:
        """Create a new area, generating its id and timestamps."""
        now = datetime.now(UTC)
        return cls(
            id=uuid.uuid7(),
            owner_id=owner_id,
            name=name,
            outline=outline,
            created_at=now,
            updated_at=now,
        )
