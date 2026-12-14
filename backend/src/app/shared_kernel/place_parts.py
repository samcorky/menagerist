"""The parts of an address a saved place keeps beside its point, to count places by.

A location value may carry `country`, `region` (a state or county-sized part) and
`city` (a town or city), as a lookup service or source states them. They are never
worked out from the point or the written label.
"""

from typing import Final

PLACE_PARTS: Final = ("country", "region", "city")
