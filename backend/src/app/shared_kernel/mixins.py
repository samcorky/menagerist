import uuid
from collections.abc import Iterator  # noqa: TC003
from contextlib import contextmanager
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from typing import Any

from app.shared_kernel.changes import snapshot, tracking


@dataclass(kw_only=True, eq=False)
class Identifiable:
    """An entity identified by a uuid7 primary key."""

    id: uuid.UUID


@dataclass(kw_only=True, eq=False)
class Owned:
    """An entity owned by one user.

    `None` only occurs on legacy rows that predate the first-admin claim;
    factories still require a real UUID.
    """

    owner_id: uuid.UUID | None


@dataclass(kw_only=True, eq=False)
class Timestamped:
    """An entity that tracks its own creation and last-modified times."""

    created_at: datetime
    updated_at: datetime

    def touch(self) -> None:
        """Update `updated_at` to the current time."""
        self.updated_at = datetime.now(UTC)

    @contextmanager
    def changing(self) -> Iterator[None]:
        """Move `updated_at` only if the block really changes the entity.

        For edits that may write back what is already there. A change the entity's
        own fields do not show, such as to what it holds elsewhere, calls `touch`.
        """
        with tracking(self._state) as tracked:
            yield
        if tracked.changes:
            self.touch()

    def _state(self) -> dict[str, Any]:
        """A copy of every field but the times, to compare before and after."""
        return snapshot(
            {},
            field={
                f.name: getattr(self, f.name)
                for f in fields(self)
                if f.name not in ("created_at", "updated_at")
            },
        )


@dataclass(kw_only=True, eq=False)
class SoftDeletable(Timestamped):
    """A `Timestamped` entity that is deactivated rather than physically removed."""

    deleted_at: datetime | None = None

    @property
    def is_deleted(self) -> bool:
        """Whether this entity has been soft-deleted."""
        return self.deleted_at is not None

    def soft_delete(self) -> None:
        """Mark this entity as deleted, timestamping the lifecycle change."""
        now = datetime.now(UTC)
        self.deleted_at = now
        self.updated_at = now

    def restore(self) -> None:
        """Clear the deletion mark, timestamping the lifecycle change."""
        self.deleted_at = None
        self.updated_at = datetime.now(UTC)
