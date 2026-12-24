"""A quantity written as a number and a unit, such as `2 GiB`.

A `UnitList` is the units a quantity may use and each one's factor to the first (the
base unit). Parsing, formatting and converting live here once, so a setting and an item
field read the same text the same way. The frontend has the same rules in
`field-types/units`; `shared/contracts/units.json` holds the cases both must pass.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

_PARTS: Final = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*$")


@dataclass(frozen=True, kw_only=True)
class Unit:
    """One unit: a stored key, a shown label and, if known, a worth in base units."""

    key: str
    label: str
    factor: Decimal | None = None


@dataclass(frozen=True)
class UnitList:
    """The units of a quantity; the first is the base unit and has factor 1.

    A list may leave factors out, as a cooking list does: its units are only labels.
    """

    name: str
    units: tuple[Unit, ...]

    @property
    def keys(self) -> list[str]:
        """The unit keys, in the order shown."""
        return [unit.key for unit in self.units]

    def find(self, text: str) -> Unit | None:
        """The unit a typed name means, ignoring case, or None."""
        wanted = text.casefold()
        return next((u for u in self.units if u.key.casefold() == wanted), None)


def unit_lists(raw: Mapping[str, Mapping[str, object]]) -> dict[str, UnitList]:
    """Build the lists from the `lists` object of `shared/data/units.json`."""
    built: dict[str, UnitList] = {}
    for name, body in raw.items():
        rows = body["units"]
        assert isinstance(rows, list)
        built[name] = UnitList(
            name=name,
            units=tuple(
                Unit(
                    key=r["key"],
                    label=r["label"],
                    factor=Decimal(str(r["factor"])) if "factor" in r else None,
                )
                for r in rows
            ),
        )
    return built


def parse_quantity(text: str, units: UnitList) -> tuple[Decimal, Unit]:
    """Read `2 GiB`, `2gib` or `0.5 TiB` as a number and a unit of `units`.

    :raises ValueError: the text is not a number then one of the units, naming them.
    """
    match = _PARTS.match(text)
    unit = units.find(match.group(2)) if match else None
    if match is None or unit is None:
        example = units.units[-2 if len(units.units) > 1 else 0].key
        msg = (
            f"use a number and a unit, such as 2 {example} "
            + f"(units: {', '.join(units.keys)})"
        )
        raise ValueError(msg)
    return Decimal(match.group(1)), unit


def format_quantity(number: Decimal, unit: Unit) -> str:
    """The text a value is kept and shown as: `2 GiB`, with no trailing zeros."""
    text = format(number.normalize(), "f")
    return f"{text} {unit.label}"


def normalise_quantity(text: str, units: UnitList) -> str:
    """The kept form of a typed quantity; `2gib` and `2048 MiB` read as written."""
    number, unit = parse_quantity(text, units)
    return format_quantity(number, unit)


def to_base(text: str, units: UnitList) -> int:
    """The quantity in base units, rounded down to a whole one."""
    number, unit = parse_quantity(text, units)
    if unit.factor is None:
        raise ValueError(f"{unit.key} has no factor to convert by")
    return int(number * unit.factor)
