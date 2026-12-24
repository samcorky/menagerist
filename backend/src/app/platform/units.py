"""The shipped unit lists, and the setting type that reads a size such as `2 GiB`."""

import json
from functools import cache

from app.platform.shared_data import shared_data_path
from app.shared_kernel.units import UnitList, normalise_quantity, to_base, unit_lists

DATA_SIZE = "data_size"


@cache
def shipped_unit_lists() -> dict[str, UnitList]:
    """Every list in `shared/data/units.json`, by name."""
    raw = json.loads(shared_data_path("data/units.json").read_text(encoding="utf-8"))
    return unit_lists(raw["lists"])


def normalise_data_size(text: str) -> str:
    """The kept form of a size: `2gib` and `2048 MiB` become `2 GiB` and `2048 MiB`."""
    return normalise_quantity(text, shipped_unit_lists()[DATA_SIZE])


def data_size_bytes(text: str) -> int:
    """A size such as `2 GiB` in bytes."""
    return to_base(text, shipped_unit_lists()[DATA_SIZE])
