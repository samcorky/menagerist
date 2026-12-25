"""The data size check reports each size, and only warns when it cannot."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.entrypoints.api.shared.bridges.data_size_check import DataSizeCheck
from app.modules.system.domain.readiness import CheckStatus

DATABASE = "database:size"
ORIGINALS = "storage:originalFilesSize"


def _factory(*answers: int | Exception) -> MagicMock:
    """One session per size: it sets the time limit, then answers or fails."""
    sessions = []
    for answer in answers:
        result = MagicMock()
        result.scalar_one.return_value = answer
        session = AsyncMock()
        session.__aenter__.return_value = session
        session.__aexit__.return_value = None
        session.execute.side_effect = [
            MagicMock(),
            answer if isinstance(answer, Exception) else result,
        ]
        sessions.append(session)
    return MagicMock(side_effect=sessions)


async def test_both_sizes_are_reported_in_bytes() -> None:
    """The database size and the media total come back as passing byte counts."""
    result = await DataSizeCheck(_factory(5000, 700)).run()

    assert result[DATABASE].observed_value == 5000
    assert result[ORIGINALS].observed_value == 700
    for row in result.values():
        assert row.observed_unit == "bytes"
        assert row.status is CheckStatus.PASS
        assert row.output is None


@pytest.mark.parametrize("error", [RuntimeError("boom"), ConnectionRefusedError()])
async def test_a_size_that_cannot_be_read_only_warns(error: Exception) -> None:
    """The failed size is unknown, without the error, and the other still shows."""
    result = await DataSizeCheck(_factory(5000, error)).run()

    assert result[DATABASE].status is CheckStatus.PASS
    assert result[ORIGINALS].observed_value == "unknown"
    assert result[ORIGINALS].status is CheckStatus.WARN
    assert result[ORIGINALS].output == "The size could not be read."
