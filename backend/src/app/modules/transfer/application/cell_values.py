"""Turn the text of a spreadsheet cell into the value a field stores."""

import math
import re
from typing import TYPE_CHECKING

from app.modules.transfer.domain.errors import CellValueError
from app.modules.transfer.domain.tabular import DayMonthOrder, DayMonthOrderGuess
from app.shared_kernel.dates import DateParts, first_two_numbers, read_date

if TYPE_CHECKING:
    from collections.abc import Iterable

    from app.modules.transfer.domain.tabular import FieldSpec

_TRUE = frozenset({"yes", "y", "true", "1"})
_FALSE = frozenset({"no", "n", "false", "0"})
_DATE_HINT = "use 2019-08-19 or 19/08/2019"
_PARTIAL_HINT = (
    "use 2019, 2019-08, 2019-08-19, 08/2019, Oct-18, August 2019 or 19/08/2019"
)
_MONTHS_IN_YEAR = 12
_PAIR = 2
_MAX_LATITUDE = 90
_MAX_LONGITUDE = 180
_PLACE_HINT = "use latitude and longitude such as 51.5074, -0.1278"


def convert_cell(
    text: str,
    field: FieldSpec,
    *,
    list_separator: str,
    day_month_order: DayMonthOrder = DayMonthOrder.DAY_FIRST,
) -> str | int | float | bool | list[str] | dict[str, float] | None:
    """Return the value `text` gives for `field`, or `None` to leave the field out.

    Raises:
        CellValueError: the text is not a valid value for the field.
    """
    if not field.importable:
        raise CellValueError(field.reason or f"{field.title} cannot be imported yet")
    text = text.strip()
    if not text:
        return None
    if field.kind == "location":
        return _place(text)
    if field.multiple:
        return _choices(text, field, list_separator)
    if field.options is not None:
        return _choice(text, field.options)
    return _scalar(text, field, day_month_order)


def convert_place_pair(
    latitude: str, longitude: str, field: FieldSpec
) -> dict[str, float] | None:
    """Return the place two cells give, or `None` when both are empty.

    Raises:
        CellValueError: only one cell is filled, or they are not a place.
    """
    if not field.importable:
        raise CellValueError(field.reason or f"{field.title} cannot be imported yet")
    lat, lon = latitude.strip(), longitude.strip()
    if not lat and not lon:
        return None
    if not lat or not lon:
        raise CellValueError(
            f"{'latitude' if not lat else 'longitude'} is empty; a place needs both"
        )
    return _point(_degrees(lat, "latitude"), _degrees(lon, "longitude"))


def _place(text: str) -> dict[str, float]:
    """Read `51.5074, -0.1278`: the latitude then the longitude, split by `,` or `;`."""
    parts = [part for part in re.split(r"[;,]|\s+", text) if part]
    if len(parts) != _PAIR:
        raise CellValueError(f"'{text}' is not a place, {_PLACE_HINT}")
    return _point(_degrees(parts[0], "latitude"), _degrees(parts[1], "longitude"))


def _degrees(text: str, name: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise CellValueError(f"'{text}' is not a {name}, {_PLACE_HINT}") from None
    if not math.isfinite(value):
        raise CellValueError(f"'{text}' is not a {name}, {_PLACE_HINT}")
    return value


def _point(lat: float, lon: float) -> dict[str, float]:
    if abs(lat) > _MAX_LATITUDE:
        swapped = abs(lon) <= _MAX_LATITUDE
        raise CellValueError(
            f"latitude {lat:g} is outside -90 to 90"
            + (
                "; are latitude and longitude the wrong way round?"
                if swapped and abs(lat) <= _MAX_LONGITUDE
                else ""
            )
        )
    if abs(lon) > _MAX_LONGITUDE:
        raise CellValueError(f"longitude {lon:g} is outside -180 to 180")
    return {"lat": lat, "lon": lon}


def _scalar(
    text: str, field: FieldSpec, day_month_order: DayMonthOrder
) -> str | int | float | bool:
    if field.kind == "date":
        return _date(text, day_month_order)
    if field.kind == "partialdate":
        return _partial_date(text, day_month_order)
    if field.json_type == "string":
        return text
    if field.json_type in {"number", "integer"}:
        return _number(text, whole=field.json_type == "integer")
    if field.json_type == "boolean":
        return _yes_no(text)
    raise CellValueError(f"{field.title} cannot be imported yet")


def _choice(text: str, options: tuple[str, ...]) -> str:
    for option in options:
        if option.casefold() == text.casefold():
            return option
    raise CellValueError(f"'{text}' is not one of {', '.join(options)}")


def _choices(text: str, field: FieldSpec, separator: str) -> list[str]:
    options = field.options or ()
    parts = [part.strip() for part in text.split(separator) if part.strip()]
    return [_choice(part, options) for part in parts]


def _date(text: str, order: DayMonthOrder) -> str:
    parts = _read_date(text, order, _DATE_HINT)
    if parts.day is None:
        raise CellValueError(
            f"'{text}' has no day; a date needs one, use 2019-08-19 "
            + "(a partial date field takes a month or a year)"
        )
    return parts.iso()


def _partial_date(text: str, order: DayMonthOrder) -> str:
    return _read_date(text, order, _PARTIAL_HINT).iso()


def _read_date(text: str, order: DayMonthOrder, hint: str) -> DateParts:
    """Return the year and, if written, the month and day of a date in any shape."""
    parts = read_date(text, day_first=order is DayMonthOrder.DAY_FIRST)
    if parts is None:
        raise CellValueError(f"'{text}' is not a date, {hint}")
    return parts


def suggest_day_month_order(cells: Iterable[str]) -> DayMonthOrderGuess | None:
    """Suggest a date order from the cells written as three numbers, if there are any.

    A first number over 12 can only be a day and a second over 12 only a day in the
    other order. With neither, or with both, day first is a guess.
    """
    first_is_day = second_is_day = seen = False
    for cell in cells:
        numbers = first_two_numbers(cell)
        if numbers is None:
            continue
        seen = True
        first_is_day = first_is_day or numbers[0] > _MONTHS_IN_YEAR
        second_is_day = second_is_day or numbers[1] > _MONTHS_IN_YEAR
    if not seen:
        return None
    if second_is_day and not first_is_day:
        return DayMonthOrderGuess(order=DayMonthOrder.MONTH_FIRST, certain=True)
    return DayMonthOrderGuess(
        order=DayMonthOrder.DAY_FIRST, certain=first_is_day and not second_is_day
    )


def _number(text: str, *, whole: bool) -> int | float:
    try:
        value = int(text)
    except ValueError:
        pass
    else:
        return value
    try:
        decimal = float(text)
    except ValueError:
        raise CellValueError(f"'{text}' is not a number") from None
    if not math.isfinite(decimal):
        raise CellValueError(f"'{text}' is not a number")
    if whole:
        raise CellValueError(f"'{text}' is not a whole number")
    return decimal


def _yes_no(text: str) -> bool:
    word = text.casefold()
    if word in _TRUE:
        return True
    if word in _FALSE:
        return False
    raise CellValueError(f"'{text}' is not yes or no")
