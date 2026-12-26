"""What a search finds, and how well each find matches."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class SearchKind(StrEnum):
    """The kinds of thing the search can find, in the order ties are shown."""

    ITEM = "item"
    COLLECTION = "collection"
    VIEW = "view"
    ITEM_TYPE = "item_type"
    SAVED_FIELD = "saved_field"
    EXAMPLE_PACK = "example_pack"
    USER = "user"
    PREFERENCE = "preference"
    SETTING = "setting"
    SCHEDULED_TASK = "scheduled_task"


# The tiers of how well a hit matches, and `score`, are in `shared_kernel.text`,
# where the graph module's relevance sort reads them too.
# Added to an item in the collection being viewed, so it beats the same match elsewhere.
IN_COLLECTION_BONUS = 5
# Added to a favourite, so it beats the same match that is not one. Small enough that
# with the collection bonus it still stays under the gap between two kinds of match.
FAVOURITE_BONUS = 3


@dataclass(frozen=True, kw_only=True)
class SearchHit:
    """One thing found, with enough to show it and to open it.

    `ref` is what the owner calls it: an id for items, collections, views, saved
    fields and users, a slug for item types, a pack's id for example packs, a key for
    settings, preferences and scheduled tasks.
    """

    kind: SearchKind
    ref: str
    title: str
    description: str | None = None
    # Where it lives or what it is: an item's type slug, a setting's group, a saved
    # field's kind, a user's role, a view's kind.
    group: str | None = None
    # A setting's or preference's group as people know it ("Dates and times").
    group_title: str | None = None
    # A collection's or view's address segment, and a collection's live item count.
    slug: str | None = None
    item_count: int | None = None
    # An item's field values, which the client uses to say why it matched.
    attributes: dict[str, Any] | None = field(default=None, hash=False)
    # An item found by text held on one of its connections: the item at the other end,
    # and the text, so the result can say why it matched.
    via_item: str | None = None
    via_text: str | None = None
    # An item that belongs to the collection the search was asked about.
    in_collection: bool = False
    # An item or collection the person has marked as a favourite.
    favourite: bool = False
    # A person's current picture, so their row can show it; None shows initials.
    avatar_version: str | None = None
    score: int = 0

    def rated(self, value: int) -> SearchHit:
        """Return this hit with its score set."""
        return SearchHit(
            kind=self.kind,
            ref=self.ref,
            title=self.title,
            description=self.description,
            group=self.group,
            group_title=self.group_title,
            slug=self.slug,
            item_count=self.item_count,
            attributes=self.attributes,
            via_item=self.via_item,
            via_text=self.via_text,
            in_collection=self.in_collection,
            favourite=self.favourite,
            avatar_version=self.avatar_version,
            score=value,
        )


@dataclass(frozen=True, kw_only=True)
class SearchOutcome:
    """Ranked hits, and the kinds whose source could not answer."""

    hits: list[SearchHit]
    failed: list[SearchKind]
