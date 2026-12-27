import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.table_files import PictureReport


class PlanAction(StrEnum):
    """What applying a plan would do with one entity of the bundle.

    `UNCHANGED` is one the person already has. `SKIP` is left out, with the reason:
    it has no key, something it joins is not imported, or the person deleted it
    after importing it. `AMBIGUOUS` names more than one entity, so it is left out
    too. Neither stops the rest being applied. `UPDATE` is an item an earlier import
    made whose source has since changed fields that the person has not edited.
    `MISSING` is an item an earlier import made that the source no longer holds; it
    is only reported, and applying leaves it as it is, unless the person chose to
    delete it: then it is a `DELETE`, which applying moves to Recently deleted.
    """

    CREATE = "create"
    UPDATE = "update"
    UNCHANGED = "unchanged"
    SKIP = "skip"
    CONFLICT = "conflict"
    AMBIGUOUS = "ambiguous"
    MISSING = "missing"
    DELETE = "delete"


class ClashPolicy(StrEnum):
    """What planning does with a type whose name the person already uses.

    `SKIP` keeps theirs and plans the type `unchanged`; `CONFLICT` plans it as a
    conflict, which stops the bundle being applied.
    """

    SKIP = "skip"
    CONFLICT = "conflict"


@dataclass(kw_only=True, frozen=True, eq=False)
class PlannedEntity:
    """One entity of the bundle and what applying the plan would do with it.

    An item recognised as one the person has names it in `matched_id` and
    `matched_name`. For an `UPDATE`, `changed` lists the fields applying takes from
    the source (`name`, `description`, `tags`, `attributes.<key>`) and `kept` the
    ones both the person and the source changed, which stay as theirs. `source_key`
    is the key the entity has in its source, if it has one, and `deleted` marks one
    left out because the person deleted it after importing it, which sending its
    key in `restore` brings back. An item to be created that shares its name with
    one the person has names that one in `namesake_id` and `namesake_name`; it is
    still created unless left out.
    """

    kind: EntityKind
    ref: str
    label: str
    action: PlanAction
    reason: str | None = None
    matched_id: uuid.UUID | None = None
    matched_name: str | None = None
    changed: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()
    source_key: str | None = None
    deleted: bool = False
    namesake_id: uuid.UUID | None = None
    namesake_name: str | None = None


@dataclass(kw_only=True, frozen=True, eq=False)
class PlanBlocker:
    """Something that stops the whole bundle being applied.

    `code` names the error applying would raise, as the API's problem `title` does.
    """

    code: str
    reason: str


@dataclass(kw_only=True, frozen=True, eq=False)
class Plan:
    """What applying a bundle would do, worked out before anything is written."""

    bundle_id: str
    entities: tuple[PlannedEntity, ...]
    blockers: tuple[PlanBlocker, ...] = ()
    # When and by which version the file was made, if it says; only shown.
    made_at: datetime | None = None
    made_by_version: str | None = None
    made_by_newer_version: bool = False
    # What the pictures zipped with a CSV come to; None when none came with it.
    pictures: PictureReport | None = None

    @property
    def ready(self) -> bool:
        """Whether the plan can be applied: nothing blocks it and nothing conflicts."""
        return not self.blockers and not self.conflicts

    @property
    def conflicts(self) -> tuple[PlannedEntity, ...]:
        """The entities that stop the plan being applied."""
        return self.with_action(PlanAction.CONFLICT)

    def with_action(self, action: PlanAction) -> tuple[PlannedEntity, ...]:
        """The entities applying would treat as `action`, in bundle order."""
        return tuple(e for e in self.entities if e.action is action)
