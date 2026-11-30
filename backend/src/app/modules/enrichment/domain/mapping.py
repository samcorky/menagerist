"""Where a source's field goes by default, before the person has chosen."""

import re
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.conversion import TargetKind, convert

if TYPE_CHECKING:
    from collections.abc import Mapping

# A source's field and the core field of an item that means the same.
_CORE: Final = {"title": "name", "description": "description", "subjects": "tags"}


def _plain(text: str) -> str:
    """Lower case with only letters and digits, so `Page count` meets `page_count`."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _natural_target(
    source_field: str, fields: Mapping[str, TargetKind], labels: Mapping[str, str]
) -> str | None:
    core = _CORE.get(source_field)
    if core is not None and core in fields:
        return core
    if source_field in fields:
        return source_field
    wanted = _plain(source_field)
    for key in fields:
        if _plain(labels.get(key, "")) == wanted and wanted:
            return key
    return None


def propose_target(
    source_field: str,
    value: object,
    fields: Mapping[str, TargetKind],
    labels: Mapping[str, str],
) -> str | None:
    """Return the field `value` should go to by default, or `None`.

    The natural target is the core field of the same meaning, else a type field with
    the same key, else one with the same label ignoring case and punctuation. It is
    proposed only if it can take the value; otherwise the person chooses.
    """
    target = _natural_target(source_field, fields, labels)
    if target is None or convert(value, fields[target]) is None:
        return None
    return target
