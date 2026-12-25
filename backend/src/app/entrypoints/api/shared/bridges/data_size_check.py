"""Report how much the instance stores, for the Status page."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import text

from app.modules.system.domain.readiness import CheckObservation, CheckStatus
from app.platform.database import DATABASE_OUTAGE_ERRORS

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = structlog.get_logger(__name__)


def _row(
    value: int | str, *, now: datetime, status: CheckStatus, output: str | None
) -> CheckObservation:
    return CheckObservation(
        component_type="datastore",
        observed_value=value,
        observed_unit="bytes",
        status=status,
        time=now,
        output=output,
    )


class DataSizeCheck:
    """The size of the database and of the stored media.

    Information only, so a query that fails is a warning, not a readiness failure:
    the instance still serves while its sizes cannot be read.
    """

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    async def run(self) -> dict[str, CheckObservation]:
        """Read both sizes in one short session."""
        now = datetime.now(UTC)
        try:
            async with self._factory() as session:
                database = (
                    await session.execute(
                        text("SELECT pg_database_size(current_database())")
                    )
                ).scalar_one()
                media = (
                    await session.execute(
                        text("SELECT coalesce(sum(size), 0) FROM media_assets")
                    )
                ).scalar_one()
        except Exception as error:
            if isinstance(error, DATABASE_OUTAGE_ERRORS):
                logger.warning("data size check failed", error=type(error).__name__)
            else:
                logger.exception("data size check failed")
            unknown = "The size could not be read."
            return {
                "database:size": _row(
                    "unknown", now=now, status=CheckStatus.WARN, output=unknown
                ),
                "storage:mediaSize": _row(
                    "unknown", now=now, status=CheckStatus.WARN, output=unknown
                ),
            }
        return {
            "database:size": _row(
                int(database), now=now, status=CheckStatus.PASS, output=None
            ),
            "storage:mediaSize": _row(
                int(media), now=now, status=CheckStatus.PASS, output=None
            ),
        }
