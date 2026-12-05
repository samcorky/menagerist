"""Where a source's field goes by default, before the person has chosen."""

from typing import TYPE_CHECKING, Final

from app.modules.enrichment.domain.conversion import TargetKind, convert
from app.shared_kernel.field_names import name_index, other_numbers, plain

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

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
    names: Iterable[str] = (),
    options: Mapping[str, Sequence[str]] | None = None,
) -> str | None:
    """Return the field `value` should go to by default, or `None`.

    The target is a field with the same key or the same label (ignoring case, spaces,
    hyphens and underscores), else the core field the source's name usually means.
    Failing that, one named in the singular or plural of it, or by one of `names`,
    which the source says its field is also called. It is proposed only if it can
    take the value; otherwise the person chooses. Tags are never proposed.
    """
    exact = same_name(source_field, value, fields, labels, options)
    if exact is not None:
        return exact
    index = _index(fields, labels)
    for name in (source_field, *names):
        for form in (plain(name), *other_numbers(name)):
            if (target := index.get(form)) and _takes(target, value, fields, options):
                return target
    return None


def same_name(
    source_field: str,
    value: object,
    fields: Mapping[str, TargetKind],
    labels: Mapping[str, str],
    options: Mapping[str, Sequence[str]] | None = None,
) -> str | None:
    """Return the field called just what the source calls `source_field`, or `None`."""
    target = _index(fields, labels).get(plain(source_field))
    if target is None or not _takes(target, value, fields, options):
        return None
    return target


def _index(
    fields: Mapping[str, TargetKind], labels: Mapping[str, str]
) -> dict[str, str]:
    return name_index(
        ((key, labels.get(key, key)) for key in fields),
        {key: names for key, names in _CORE_NAMES.items() if key in fields},
    )


def _takes(
    target: str,
    value: object,
    fields: Mapping[str, TargetKind],
    options: Mapping[str, Sequence[str]] | None,
) -> bool:
    offered = (options or {}).get(target, ())
    return target != _NEVER_PROPOSED and (
        convert(value, fields[target], offered) is not None
    )
