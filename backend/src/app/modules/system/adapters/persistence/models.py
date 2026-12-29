"""The stored result of the latest release check for each source and channel."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base


class UpdateCheckModel(Base):
    """One row per repository and channel, so a result is never reused across them."""

    __tablename__ = "update_checks"

    key: Mapped[str] = mapped_column(primary_key=True)
    source: Mapped[str]
    channel: Mapped[str]
    latest_version: Mapped[str | None]
    latest_url: Mapped[str | None]
    # Null on rows stored before titles were kept; read back as the version.
    latest_title: Mapped[str | None]
    latest_published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    latest_prerelease: Mapped[bool] = mapped_column(default=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    failure: Mapped[str | None]
    # The revision the published edge image was built from; null when it was not
    # read, which is every build that is not a development one.
    edge_revision: Mapped[str | None]


class ProcessMetricsModel(Base):
    """What one web or scheduler process has counted, saved by it every minute.

    Rows of processes that stop are removed once they fall out of date.
    """

    __tablename__ = "process_metrics"

    process_id: Mapped[str] = mapped_column(primary_key=True)
    written_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    samples: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
