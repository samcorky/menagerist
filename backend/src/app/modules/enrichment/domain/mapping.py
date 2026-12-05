"""Where a source's field goes by default, before the person has chosen."""

from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.conversion import TargetKind, convert
from app.shared_kernel.field_names import name_index, plain

if TYPE_CHECKING:
    from collections.abc import Mapping

# The core fields of an item, and the names a source may give them.
_CORE_NAMES: Final = {
    "name": ("title",),
    "description": ("description",),
}
# Tags are the person's own: never proposed, and filled only where they choose to.
_NEVER_PROPOSED: Final = "tags"


def propose_target(
    source_field: str,
    value: object,
    fields: Mapping[str, TargetKind],
    labels: Mapping[str, str],
) -> str | None:
    """Return the field `value` should go to by default, or `None`.

    The target is a field with the same key or the same label (ignoring case, spaces,
    hyphens and underscores), else the core field the source's name usually means. It
    is proposed only if it can take the value; otherwise the person chooses. Tags are
    never proposed.
    """
    index = name_index(
        ((key, labels.get(key, key)) for key in fields),
        {key: names for key, names in _CORE_NAMES.items() if key in fields},
    )
    target = index.get(plain(source_field))
    if target in (None, _NEVER_PROPOSED) or convert(value, fields[target]) is None:
        return None
    return target
