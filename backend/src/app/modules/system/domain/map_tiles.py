from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class MapTiles:
    """The tile source an administrator chose for the instance's maps."""

    url: str
    attribution: str
    max_zoom: int

    @property
    def origin(self) -> str:
        """The scheme and host that tiles are fetched from."""
        scheme, _, rest = self.url.partition("://")
        return f"{scheme}://{rest.partition('/')[0]}"
