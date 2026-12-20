"""Remembered entries: one row per person, list and key."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import IdentifiableMixin


class MemoryEntryModel(IdentifiableMixin, Base):
    """A thing the app remembers for a person, or the mark that it was forgotten."""

    __tablename__ = "memory_entries"
    __table_args__ = (
        Index("uq_memory_entries_owner", "owner_id", "list_key", "key", unique=True),
    )

    owner_id: Mapped[UUID]
    list_key: Mapped[str]
    key: Mapped[str]
    value: Mapped[dict[str, str]] = mapped_column(JSONB)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed: Mapped[bool]
