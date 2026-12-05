"""Columns kept as imported items' own fields: their definition and a guessed kind."""

from typing import TYPE_CHECKING, Any, Final

from app.modules.transfer.application.cell_values import convert_cell
from app.modules.transfer.domain.errors import CellValueError, InvalidImportFileError
from app.modules.transfer.domain.tabular import (
    MAX_CHOICE_OPTIONS,
    DayMonthOrder,
    ExtraField,
    ExtraFieldKind,
    FieldSpec,
)
from app.shared_kernel.field_shapes import SHAPES, is_usable_key, property_for

if TYPE_CHECKING:
    from collections.abc import Iterable

# Tried in order; text takes anything, so it is the last resort.
_GUESSES: Final = (
    ExtraFieldKind.NUMBER,
    ExtraFieldKind.BOOLEAN,
    ExtraFieldKind.DATE,
    ExtraFieldKind.PARTIAL_DATE,
)


def check_key(key: str) -> None:
    """Refuse a key the frontend could not use.

    Raises:
        InvalidImportFileError: the key is not lowercase letters, digits and `_`.
    """
    if not is_usable_key(key):
        raise InvalidImportFileError(f"'{key}' is not a usable key for a field.")


def choice_options(cells: Iterable[str], title: str) -> tuple[str, ...]:
    """The column's different values, in the order they first appear.

    Raises:
        InvalidImportFileError: there are more than a choice should offer.
    """
    options: dict[str, None] = {}
    for cell in cells:
        if text := cell.strip():
            options[text] = None
    if len(options) > MAX_CHOICE_OPTIONS:
        raise InvalidImportFileError(
            f"{title} has more than {MAX_CHOICE_OPTIONS} different values; "
            + "keep it as text."
        )
    return tuple(options)


def extra_property(field: ExtraField, options: tuple[str, ...] = ()) -> dict[str, Any]:
    """The JSON Schema property an item keeps for `field`."""
    prop = property_for(str(field.kind), field.title)
    if field.kind is ExtraFieldKind.CHOICE:
        prop["enum"] = list(options)
    return prop


def extra_spec(field: ExtraField, options: tuple[str, ...] = ()) -> FieldSpec:
    """`field` as the cell conversion needs it."""
    shape = SHAPES[str(field.kind)]
    return FieldSpec(
        key=field.key,
        title=field.title,
        json_type=shape["type"],
        kind=str(field.kind),
        options=options if field.kind is ExtraFieldKind.CHOICE else None,
    )


def suggest_kind(
    cells: Iterable[str], day_month_order: DayMonthOrder
) -> ExtraFieldKind:
    """The first kind that takes every value in the column; text when none does."""
    values = [cell for cell in cells if cell.strip()]
    if not values:
        return ExtraFieldKind.TEXT
    for kind in _GUESSES:
        spec = extra_spec(ExtraField(key="guess", title="guess", kind=kind))
        try:
            for value in values:
                convert_cell(
                    value, spec, list_separator=",", day_month_order=day_month_order
                )
        except CellValueError:
            continue
        return kind
    return ExtraFieldKind.TEXT
