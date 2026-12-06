"""Reading an item as a review that may add choices sees it."""

from typing import TYPE_CHECKING

from app.shared_kernel.errors import ForbiddenError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.modules.enrichment.domain.new_choices import NewChoice
    from app.modules.enrichment.domain.review import ItemSnapshot
    from app.modules.enrichment.ports.item_fields import ItemFields
    from app.shared_kernel.actor import Actor


async def with_choices(
    item: ItemSnapshot,
    new: Sequence[NewChoice],
    item_fields: ItemFields,
    actor: Actor,
) -> ItemSnapshot:
    """Return `item` with `new` choices, offering additions only the actor may make.

    Raises:
        ForbiddenError: If a choice is for a type's field and the actor may not
            change item types.
    """
    if not await item_fields.may_add_type_choices(actor):
        item = item.without_additions_to_types()
        if any(
            (info := item.fields.get(c.target)) is not None and not info.own
            for c in new
        ):
            raise ForbiddenError("Adding a choice to an item type needs permission.")
    return item.with_new_choices(new)
