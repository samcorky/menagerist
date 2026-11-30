from typing import TYPE_CHECKING, Any, cast

from app.modules.enrichment.adapters.platform.reader_provider_settings import (
    ReaderProviderSettings,
)

if TYPE_CHECKING:
    from app.shared_kernel.settings import SettingKey


class _Reader:
    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    async def get[T](self, key: SettingKey[T], *, user_id: Any = None) -> T:  # noqa: ANN401
        return cast("T", self._values[key.key])


async def test_each_provider_is_read_from_its_own_settings_group() -> None:
    """A provider is on when its own `enrichment_<key>.enabled` is true."""
    settings = ReaderProviderSettings(
        _Reader({"enrichment_tmdb.enabled": True, "enrichment_books.enabled": False})
    )

    assert await settings.is_enabled("tmdb") is True
    assert await settings.is_enabled("books") is False
