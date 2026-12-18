"""What a review takes by default, shared by the review page and a bulk fill run.

The review page ticks the rows the review marks `ticked` and takes each from its
`default_pick`. A bulk run applies exactly that for each item a person lets it, so the
two cannot disagree about what "the defaults" are.
"""

from typing import TYPE_CHECKING

from app.modules.enrichment.application.apply_all_sources import AcceptedValue

if TYPE_CHECKING:
    from collections.abc import Iterable

    from app.modules.enrichment.domain.combined_review import CombinedRow


def default_values(rows: Iterable[CombinedRow]) -> list[AcceptedValue]:
    """Return the fields a review accepts untouched, each from its default source."""
    return [
        AcceptedValue(target=row.target, provider=row.default_pick)
        for row in rows
        if row.ticked
    ]
