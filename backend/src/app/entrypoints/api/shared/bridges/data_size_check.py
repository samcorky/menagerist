"""Report how much the instance stores, for the administrators' Status page."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import func, select, text

from app.modules.system.domain.readiness import CheckObservation, CheckStatus
from app.platform.database import DATABASE_OUTAGE_ERRORS

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = structlog.get_logger(__name__)

# Both queries together stay well under the 5 seconds another probe waits for the
# one connection they share.
_QUERY_TIMEOUT_MS = 1000

_DATABASE_SIZE = "SELECT pg_database_size(current_database())"
_ORIGINALS_SIZE = "SELECT coalesce(sum(size), 0) FROM media_assets"


class DataSizeCheck:
    """The size of the database and of the original media files.

    Information only: a size that cannot be read, or not in time, is a warning. The
    media total leaves out the thumbnails, whose sizes are not recorded.
    """

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        *,
        timeout_ms: int = _QUERY_TIMEOUT_MS,
    ) -> None:
        self._factory = factory
        self._timeout_ms = timeout_ms

    async def run(self) -> dict[str, CheckObservation]:
        """Read each size on its own, so one that fails does not hide the other."""
        return {
            "database:size": await self._size(_DATABASE_SIZE),
            "storage:originalFilesSize": await self._size(_ORIGINALS_SIZE),
        }

    async def _size(self, query: str) -> CheckObservation:
        value: int | str = "unknown"
        status = CheckStatus.WARN
        output: str | None = "The size could not be read."
        try:
            async with self._factory() as session:
                await session.execute(
                    select(
                        func.set_config(
                            "statement_timeout", str(self._timeout_ms), True
                        )
                    )
                )
                value = int((await session.execute(text(query))).scalar_one())
            status, output = CheckStatus.PASS, None
        except Exception as error:
            if isinstance(error, DATABASE_OUTAGE_ERRORS):
                logger.warning("data size check failed", error=type(error).__name__)
            else:
                logger.exception("data size check failed")
        return CheckObservation(
            component_type="datastore",
            observed_value=value,
            observed_unit="bytes",
            status=status,
            time=datetime.now(UTC),
            output=output,
        )
