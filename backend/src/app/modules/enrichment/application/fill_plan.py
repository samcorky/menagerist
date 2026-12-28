"""What a review takes by default, shared by the review page and a bulk fill run.

The review page ticks the rows the review marks `ticked` and takes each from its
`default_pick`. A bulk run applies exactly that for each item a person lets it, so the
two cannot disagree about what "the defaults" are.
"""

from typing import TYPE_CHECKING

from app.modules.enrichment.application.apply_all_sources import AcceptedValue
from app.modules.enrichment.domain.enrichment_run import FillField

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from app.modules.enrichment.domain.combined_review import CombinedRow


def default_values(rows: Iterable[CombinedRow]) -> list[AcceptedValue]:
    """Return the fields a review accepts untouched, each from its default source."""
    return [
        AcceptedValue(target=row.target, provider=row.default_pick)
        for row in rows
        if row.ticked
    ]


# A run keeps what each fill would write for the page to show, not to write: so a
# long text or list is kept only as far as the page could show it.
_TEXT_KEPT = 120
_LIST_KEPT = 5


def _shown(value: object) -> object:
    """`value` cut to what the run page could show of it."""
    if isinstance(value, str):
        return value[:_TEXT_KEPT]
    if isinstance(value, (list, tuple)):
        return [_shown(v) for v in value[:_LIST_KEPT]]
    return value


def default_fill(
    rows: Iterable[CombinedRow], titles: Mapping[str, str]
) -> tuple[FillField, ...]:
    """Return what `default_values` would write, each field with its title and value.

    A field the type does not name, such as the item's description, is titled from
    its key.
    """
    found: list[FillField] = []
    for row in rows:
        if not row.ticked:
            continue
        pick = row.default_pick
        offer = next((o for o in row.offers if o.provider == pick), None)
        value = row.proposed if offer is None else offer.value
        if row.combined and isinstance(value, list) and isinstance(row.current, list):
            # A combined list keeps the item's own entries: show only what it gains.
            value = [entry for entry in value if entry not in row.current]
        found.append(
            FillField(
                key=row.target,
                title=titles.get(row.target)
                or row.target.replace("_", " ").capitalize(),
                value=_shown(value),
            )
        )
    return tuple(found)
