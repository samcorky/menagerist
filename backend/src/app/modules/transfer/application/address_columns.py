"""Find the places a column of addresses names, asking the lookup service once each."""

from typing import TYPE_CHECKING

from app.modules.transfer.domain.errors import InvalidImportFileError
from app.modules.transfer.domain.tabular import MAX_ADDRESS_LOOKUPS

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.transfer.application.csv_rows import CsvTable
    from app.modules.transfer.ports.place_lookup import FoundPlace, PlaceLookup


def address_text(cell: str) -> str:
    """An address as it is asked, with the spacing tidied."""
    return " ".join(cell.split())


async def look_up_addresses(
    table: CsvTable,
    targets: Mapping[str, int],
    lookup: PlaceLookup | None,
) -> dict[str, FoundPlace | None]:
    """Return the place for each different address in the columns in `targets`.

    `targets` maps a field's key to the index of its address column. Addresses that
    differ only in case or spacing are asked once.

    Raises:
        InvalidImportFileError: there is no lookup service, or too many addresses.
        PlaceLookupUnavailableError: the service cannot answer.
    """
    if not targets:
        return {}
    if lookup is None:
        raise InvalidImportFileError(
            "Address lookup is not set up, so an address column cannot be used."
        )
    asked: dict[str, str] = {}
    for index in targets.values():
        for row in table.rows:
            text = address_text(row[index])
            if text:
                asked.setdefault(text.casefold(), text)
    if len(asked) > MAX_ADDRESS_LOOKUPS:
        raise InvalidImportFileError(
            f"This file has {len(asked)} different addresses to look up; at most "
            + f"{MAX_ADDRESS_LOOKUPS} at a time. Split the file, or use a latitude "
            + "and a longitude column."
        )
    return {key: await lookup.find(text) for key, text in asked.items()}
