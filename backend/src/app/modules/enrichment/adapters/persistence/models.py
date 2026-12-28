"""The enrichment module tables."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String, false
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import IdentifiableMixin, OwnedMixin, TimestampedMixin


class EnrichmentLinkModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for an item match to one record of one provider."""

    __tablename__ = "enrichment_links"
    __table_args__ = (
        # One match per item and source; two items may share a record.
        Index(
            "uq_enrichment_links_owner_item_provider",
            "owner_id",
            "item_id",
            "provider",
            unique=True,
        ),
        # Finds every item matched to a record.
        Index(
            "ix_enrichment_links_owner_provider_external_id",
            "owner_id",
            "provider",
            "external_id",
        ),
        # Finds every link sharing any of some identifiers, whatever its source.
        Index("ix_enrichment_links_identifiers", "identifiers", postgresql_using="gin"),
        # Finds a source's kept records past the time its terms let them be kept.
        Index(
            "ix_enrichment_links_provider_kept_read_at",
            "provider",
            "kept_read_at",
            postgresql_where="kept_read_at IS NOT NULL",
        ),
    )

    item_id: Mapped[uuid.UUID]
    provider: Mapped[str]
    kind: Mapped[str]
    external_id: Mapped[str]
    fields: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    identifiers: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=list, server_default="{}"
    )
    image: Mapped[str | None] = mapped_column(String)
    given: Mapped[dict[str, list[str]]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    own_mapping: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    targets: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )
    # The record as the source last gave it, with when it was asked (`record_json`);
    # `kept_read_at` repeats the time so records past a source's limit can be found.
    kept: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    kept_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RejectedMatchModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for a source record ruled out for an item."""

    __tablename__ = "enrichment_rejected_matches"
    __table_args__ = (
        # One rejection per item and record.
        Index(
            "uq_enrichment_rejected_matches_owner_item_record",
            "owner_id",
            "item_id",
            "provider",
            "external_id",
            unique=True,
        ),
    )

    item_id: Mapped[uuid.UUID]
    provider: Mapped[str]
    kind: Mapped[str]
    external_id: Mapped[str]
    title: Mapped[str]
    detail: Mapped[str | None] = mapped_column(String)


class CollectionFindingModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for something a scan of a person's collection found."""

    __tablename__ = "enrichment_findings"
    __table_args__ = (
        # One finding for each hub and kind of work, so a scan refreshes it.
        Index(
            "uq_enrichment_findings_owner_hub",
            "owner_id",
            "provider",
            "hub_kind",
            "hub_id",
            "work_kind",
            unique=True,
        ),
    )

    kind: Mapped[str]
    provider: Mapped[str]
    hub_kind: Mapped[str]
    hub_id: Mapped[str]
    hub_title: Mapped[str]
    group_label: Mapped[str]
    work_kind: Mapped[str]
    have: Mapped[int]
    total: Mapped[int]
    at_least: Mapped[bool]
    missing: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    owned_item_ids: Mapped[list[str]] = mapped_column(JSONB)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    item_id: Mapped[uuid.UUID | None]


class TypeSourceModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for a source an item type is enriched from."""

    __tablename__ = "enrichment_type_sources"
    __table_args__ = (
        # One source per provider on a type.
        Index(
            "uq_enrichment_type_sources_owner_type_provider",
            "owner_id",
            "type_id",
            "provider",
            unique=True,
        ),
    )

    type_id: Mapped[uuid.UUID]
    provider: Mapped[str]
    kind: Mapped[str]
    mapping: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    position: Mapped[int] = mapped_column(default=0, server_default="0")
    field_rank: Mapped[dict[str, int]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )


class EnrichmentRunModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for a run in the enrichment queue."""

    __tablename__ = "enrichment_runs"
    __table_args__ = (
        # The worker takes the waiting run left longest.
        Index("ix_enrichment_runs_status_updated_at", "status", "updated_at"),
        Index("ix_enrichment_runs_owner_id_id", "owner_id", "id"),
    )

    kind: Mapped[str]
    status: Mapped[str]
    item_ids: Mapped[list[str]] = mapped_column(JSONB)
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    grants: Mapped[list[str] | None] = mapped_column(JSONB)
    scheduled: Mapped[bool] = mapped_column(server_default=false())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure: Mapped[str | None]
