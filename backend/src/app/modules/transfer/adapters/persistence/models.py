import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Index, false, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import IdentifiableMixin, OwnedMixin, TimestampedMixin


class RunModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for a bundle run.

    The table and `pack_id` keep the names they had when only example packs were
    installed, so moving the ledger into `transfer` needed no migration.
    """

    __tablename__ = "example_installations"
    # The unique index is a backstop only: the installer already refuses a second
    # active run of a bundle by the same person.
    __table_args__ = (
        Index(
            "uq_example_installations_active_pack",
            "pack_id",
            "owner_id",
            unique=True,
            postgresql_where=text("status IN ('installing', 'installed')"),
        ),
        Index("ix_example_installations_owner_id_id", "owner_id", "id"),
    )

    pack_id: Mapped[str] = mapped_column(index=True)
    status: Mapped[str]
    entities: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    installed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceLinkModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for a source link: a source's key for an entity and what was imported."""

    __tablename__ = "source_links"
    __table_args__ = (
        Index(
            "uq_source_links_owner_source_kind_key",
            "owner_id",
            "source",
            "kind",
            "key",
            unique=True,
        ),
        Index("ix_source_links_owner_id_source", "owner_id", "source"),
    )

    source: Mapped[str]
    kind: Mapped[str]
    key: Mapped[str]
    entity_id: Mapped[uuid.UUID]
    fields: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    replaced_id: Mapped[uuid.UUID | None]


class ItemImportModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for an uploaded import file and what became of it."""

    __tablename__ = "item_imports"
    __table_args__ = (
        Index("ix_item_imports_owner_id_id", "owner_id", "id"),
        Index("ix_item_imports_status_queued_at", "status", "queued_at"),
        Index("ix_item_imports_expires_at", "expires_at"),
    )

    filename: Mapped[str]
    size: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(server_default="csv")
    status: Mapped[str]
    options: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    grants: Mapped[list[str] | None] = mapped_column(JSONB)
    progress: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    failure: Mapped[str | None]
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    undoable: Mapped[bool] = mapped_column(server_default=false())
    undo: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    undo_failure: Mapped[str | None]
    undo_attempts: Mapped[int] = mapped_column(server_default="0")
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SavedMappingModel(IdentifiableMixin, TimestampedMixin, Base):
    """ORM row for a column mapping a person kept by name."""

    __tablename__ = "saved_mappings"
    # A name is the person's own for each item type, ignoring case.
    __table_args__ = (
        Index(
            "uq_saved_mappings_owner_type_name",
            "owner_id",
            "item_type",
            func.lower(text("name")),
            unique=True,
        ),
        Index("ix_saved_mappings_owner_id_id", "owner_id", "id"),
    )

    owner_id: Mapped[uuid.UUID]
    name: Mapped[str]
    item_type: Mapped[str]
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB)
