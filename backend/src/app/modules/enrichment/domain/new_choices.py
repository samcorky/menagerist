"""Values a source gives that a choice field does not offer yet.

A review lists them so the person may add one to the field's choices. Nothing is
added unless they ask, and a field using a saved list is left to the list.
"""

from collections.abc import Iterable, Mapping  # noqa: TC003
from dataclasses import dataclass
from typing import Final, Protocol

from app.modules.enrichment.domain.conversion import CHOICE_KINDS, TargetKind
from app.shared_kernel.field_names import name_index, other_numbers, plain
from app.shared_kernel.text import fold

MAX_CHOICE_LENGTH: Final = 100
_MAX_OFFERS: Final = 20


class _Field(Protocol):
    """What is needed of a field to offer it a choice (`FieldInfo`)."""

    @property
    def kind(self) -> TargetKind: ...

    @property
    def label(self) -> str: ...

    @property
    def options(self) -> tuple[str, ...]: ...

    @property
    def addable(self) -> bool: ...


@dataclass(frozen=True, kw_only=True)
class NewChoice:
    """A choice to add to the field `target`."""

    target: str
    value: str


@dataclass(frozen=True, kw_only=True)
class ChoiceOffer:
    """A source's value that the field it means has no choice for."""

    target: str
    source_field: str
    value: str


def _target(
    source_field: str,
    mapping: Mapping[str, str],
    fields: Mapping[str, _Field],
    names: Iterable[str],
) -> str | None:
    """The field the source's field means, going by its name alone."""
    if (chosen := mapping.get(source_field)) in fields:
        return chosen
    index = name_index((key, info.label) for key, info in fields.items())
    forms = [plain(source_field)]
    for name in (source_field, *names):
        forms += [plain(name), *other_numbers(name)]
    return next((index[form] for form in forms if form in index), None)


def _missing(value: object, options: Iterable[str]) -> list[str]:
    """The entries of `value` that are none of `options`, each once."""
    known = {fold(option) for option in options}
    found: dict[str, str] = {}
    for entry in value if isinstance(value, list) else [value]:
        text = entry.strip() if isinstance(entry, str) else ""
        if text and len(text) <= MAX_CHOICE_LENGTH and fold(text) not in known:
            found.setdefault(fold(text), text)
    return list(found.values())[:_MAX_OFFERS]


def choice_offers(
    record: Mapping[str, object],
    mapping: Mapping[str, str],
    fields: Mapping[str, _Field],
    names: Mapping[str, tuple[str, ...]] | None = None,
) -> list[ChoiceOffer]:
    """Return what could be added as a choice, in the record's order.

    A field that holds one choice is offered a new one only for a single value.
    """
    offers: list[ChoiceOffer] = []
    for source_field, value in record.items():
        target = _target(
            source_field, mapping, fields, (names or {}).get(source_field, ())
        )
        info = None if target is None else fields[target]
        if target is None or info is None:
            continue
        if info.kind not in CHOICE_KINDS or not info.addable:
            continue
        several = isinstance(value, list) and len(value) > 1
        if info.kind is TargetKind.CHOICE and several:
            continue
        offers += [
            ChoiceOffer(target=target, source_field=source_field, value=missing)
            for missing in _missing(value, info.options)
        ]
    return offers
