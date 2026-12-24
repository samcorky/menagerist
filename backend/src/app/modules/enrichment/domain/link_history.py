"""What a change to an item's match to a source says, for the item's history.

A link is kept whole in the entry: every part of its `LinkState`, so a later undo can
put it back exactly. Only events are kept, never what a source said.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from app.modules.enrichment.domain.undo import LinkState
from app.shared_kernel.changes import Changes, changes_between, snapshot

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.enrichment.domain.enrichment_link import EnrichmentLink


class LinkAction(StrEnum):
    """What happened to an item's link to a source."""

    ADDED = "added"
    UPDATED = "updated"
    REMOVED = "removed"


@dataclass(frozen=True, kw_only=True)
class Origin:
    """Why a change was made: the run it belongs to, or the entry an undo puts back.

    `group_id` names the review applied by hand that it belongs to.
    """

    cause: str = "enrichment"
    run_id: uuid.UUID | None = None
    undoes: uuid.UUID | None = None
    group_id: uuid.UUID | None = None


@dataclass(frozen=True, kw_only=True)
class LinkChange:
    """One change to an item's link to one source."""

    action: LinkAction
    link_id: uuid.UUID
    item_id: uuid.UUID
    owner_id: uuid.UUID | None
    provider: str
    changes: Changes
    at: datetime
    origin: Origin = Origin()


def link_values(state: LinkState) -> dict[str, Any]:
    """A flat copy of what a history entry keeps of a link."""
    values = snapshot(
        {
            "kind": state.kind,
            "external_id": state.external_id,
            "fetched_at": state.fetched_at.isoformat(),
            "identifiers": list(state.identifiers),
            "image": state.image,
        },
        given=state.given,
        own_mapping=state.own_mapping,
        targets=state.targets,
    )
    values.update({f"fields.{key}": digest for key, digest in state.fields.items()})
    return values


def state_of(values: Mapping[str, Any]) -> LinkState:
    """The link a flat copy from `link_values` stood for, as it stood."""

    def under(prefix: str) -> dict[str, Any]:
        return {
            key.removeprefix(prefix): value
            for key, value in values.items()
            if key.startswith(prefix)
        }

    return LinkState(
        kind=values["kind"],
        external_id=values["external_id"],
        fetched_at=datetime.fromisoformat(values["fetched_at"]),
        identifiers=tuple(values.get("identifiers", ())),
        image=values.get("image"),
        fields=under("fields."),
        given={key: list(entries) for key, entries in under("given.").items()},
        own_mapping=under("own_mapping."),
        targets=under("targets."),
    )


def put_back(
    changes: Changes, held: Mapping[str, Any]
) -> tuple[dict[str, Any], list[str], list[str]]:
    """What a link holds once the changes are undone, where it is as they left it.

    Each changed value goes back to what it was if the link still holds what the change
    made it, and is left alone otherwise. Returns the values, then the keys put back
    and the keys left. `provider` names the link and is not one of its values.
    """
    values = dict(held)
    restored: list[str] = []
    left: list[str] = []
    for key, change in changes.items():
        if key == "provider":
            continue
        holds = ("new" in change and key in held and held[key] == change["new"]) or (
            "new" not in change and key not in held
        )
        if not holds:
            left.append(key)
            continue
        if "old" in change:
            values[key] = change["old"]
        else:
            values.pop(key, None)
        restored.append(key)
    return values, restored, left


def added(link: EnrichmentLink, origin: Origin = Origin()) -> LinkChange:
    """An item was matched to a record, with everything kept about it as new."""
    return _change(
        LinkAction.ADDED,
        link,
        changes_between({}, {"provider": link.provider, **link_values(link.state())}),
        origin,
    )


def removed(link: EnrichmentLink, origin: Origin = Origin()) -> LinkChange:
    """An item's match was let go, with everything kept about it as the old value."""
    return _change(
        LinkAction.REMOVED,
        link,
        changes_between({"provider": link.provider, **link_values(link.state())}, {}),
        origin,
    )


def updated(
    before: LinkState,
    link: EnrichmentLink,
    origin: Origin = Origin(),
) -> LinkChange | None:
    """An item's match changed from `before`, or `None` if it holds the same."""
    changes = changes_between(link_values(before), link_values(link.state()))
    return _change(LinkAction.UPDATED, link, changes, origin) if changes else None


def _change(
    action: LinkAction, link: EnrichmentLink, changes: Changes, origin: Origin
) -> LinkChange:
    return LinkChange(
        action=action,
        link_id=link.id,
        item_id=link.item_id,
        owner_id=link.owner_id,
        provider=link.provider,
        changes=changes,
        at=link.updated_at,
        origin=origin,
    )
