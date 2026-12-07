from typing import Protocol


class KeptPictureSources(Protocol):
    """Which sources have supplied a picture a person has kept as their own."""

    async def providers(self) -> frozenset[str]:
        """Return the keys of the sources any kept picture came from."""
        ...
