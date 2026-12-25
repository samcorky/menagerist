"""What undoing an import took back, and what it left in place and why."""

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from app.modules.graph.domain.history import SubjectKind
from app.shared_kernel.changes import changes_between

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.shared_kernel.changes import Changes


class KeptReason(StrEnum):
    """Why something an import made was left in place."""

    EDITED = "edited"
    # It has a connection, file or collection of the person's own, or items use it.
    IN_USE = "in_use"
    # A type that things in Recently deleted need, to be restored.
    NEEDED = "needed"
    NOT_ALLOWED = "not_allowed"


@dataclass(frozen=True, kw_only=True)
class Kept:
    """One thing an undo left as it is."""

    kind: SubjectKind
    subject_id: uuid.UUID
    label: str
    reason: KeptReason


@dataclass(kw_only=True)
class ImportUndone:
    """What came of undoing an import, read from how things stand afterwards.

    Something already gone counts as taken back, so carrying on after an interruption
    gives the same answer as a run that was never interrupted.
    """

    items_removed: int = 0
    # Items the import changed that are as they were, and ones it deleted that are back.
    items_reverted: int = 0
    items_restored: int = 0
    connections_removed: int = 0
    files_removed: int = 0
    types_removed: int = 0
    collections_removed: int = 0
    kept: list[Kept] = field(default_factory=list)
    # The items and connections the import made that are not there any more.
    gone: set[uuid.UUID] = field(default_factory=set)
    # For each item it changed, the fields that hold their old value again; one that
    # was empty before is `None`.
    reverted: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict)


def as_added(changes: Changes, current: Mapping[str, Any]) -> bool:
    """Whether a thing still holds exactly what the entry that added it says."""
    added = {key: change["new"] for key, change in changes.items() if "new" in change}
    return not changes_between(added, current)


def as_before(change: Mapping[str, Any], key: str, current: Mapping[str, Any]) -> bool:
    """Whether a field holds what it did before the change."""
    old = {key: change["old"]} if "old" in change else {}
    now = {key: current[key]} if key in current else {}
    return not changes_between(old, now)
