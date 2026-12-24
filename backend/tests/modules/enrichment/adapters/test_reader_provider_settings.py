from datetime import timedelta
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
        lambda: _Reader(
            {"enrichment_tmdb.enabled": True, "enrichment_books.enabled": False}
        )
    )

    assert await settings.is_enabled("tmdb") is True
    assert await settings.is_enabled("books") is False


async def test_a_providers_policy_is_read_from_its_own_group() -> None:
    """The cache lifetime and the rate come from that provider's settings."""
    settings = ReaderProviderSettings(
        lambda: _Reader(
            {
                "enrichment_tmdb.cache_ttl": "6 h",
                "enrichment_tmdb.lookups_per_second": 3,
                "enrichment_tmdb.forget_on_upgrade": False,
            }
        )
    )

    policy = await settings.policy("tmdb")

    assert policy.cache_ttl == timedelta(hours=6)
    assert policy.lookups_per_second == 3
    assert policy.forget_on_upgrade is False


async def test_each_question_reads_the_settings_afresh() -> None:
    """The providers keep this for the whole process, so it never keeps a value."""
    made: list[_Reader] = []

    def reader() -> _Reader:
        made.append(_Reader({"enrichment_tmdb.enabled": len(made) > 0}))
        return made[-1]

    settings = ReaderProviderSettings(reader)

    assert await settings.is_enabled("tmdb") is False
    assert await settings.is_enabled("tmdb") is True
    assert len(made) == 2
