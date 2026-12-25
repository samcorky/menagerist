"""The data size check reports both sizes, and only warns when it cannot."""

from unittest.mock import MagicMock

from app.entrypoints.api.shared.bridges.data_size_check import DataSizeCheck
from app.modules.system.domain.readiness import CheckStatus


class _Result:
    def __init__(self, value: int) -> None:
        self._value = value

    def scalar_one(self) -> int:
        return self._value


class _Session:
    def __init__(self, values: list[int] | Exception) -> None:
        self._values = values

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def execute(self, _statement: object) -> _Result:
        if isinstance(self._values, Exception):
            raise self._values
        return _Result(self._values.pop(0))


def _factory(values: list[int] | Exception) -> MagicMock:
    return MagicMock(return_value=_Session(values))


async def test_both_sizes_are_reported_in_bytes() -> None:
    """The database size and the media total come back as passing byte counts."""
    result = await DataSizeCheck(_factory([5000, 700])).run()

    assert result["database:size"].observed_value == 5000
    assert result["storage:mediaSize"].observed_value == 700
    for row in result.values():
        assert row.observed_unit == "bytes"
        assert row.status is CheckStatus.PASS


async def test_an_unreadable_size_only_warns() -> None:
    """A failed query leaves the instance ready and says the size is unknown."""
    result = await DataSizeCheck(_factory(RuntimeError("boom"))).run()

    for row in result.values():
        assert row.observed_value == "unknown"
        assert row.status is CheckStatus.WARN


async def test_an_outage_only_warns_too() -> None:
    """A database that is down is a quiet warning here, since other checks fail."""
    result = await DataSizeCheck(_factory(ConnectionRefusedError())).run()

    assert result["database:size"].status is CheckStatus.WARN
