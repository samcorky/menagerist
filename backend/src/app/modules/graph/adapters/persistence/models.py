import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import (
    IdentifiableMixin,
    OwnedMixin,
    SoftDeletableMixin,
    TimestampedMixin,
)


def _epoch(column: str) -> str:
    """The epoch-seconds index expression as Postgres reflects it."""
    return f"(EXTRACT(epoch FROM timezone('UTC'::text, {column}))::double precision)"


class NodeTypeModel(IdentifiableMixin, OwnedMixin, SoftDeletableMixin, Base):
    """ORM row for a node type.

    Storage shape kept separate from `domain.NodeType`.
    """

    __tablename__ = "node_types"
    # Only live rows reserve a slug, and only within their owner; the use cases check
    # this too, the index backs them.
    __table_args__ = (
        CheckConstraint(
            "parent IS NULL OR parent <> slug", name="ck_node_types_not_own_parent"
        ),
        Index(
            "uq_node_types_owner_slug_live",
            "owner_id",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    slug: Mapped[str] = mapped_column(index=True)
    label: Mapped[str]
    description: Mapped[str | None]
    attributes_schema: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    icon: Mapped[str | None]
    colour: Mapped[str | None]
    # The slug of the type this is a subtype of; the use cases keep it one level deep.
    parent: Mapped[str | None] = mapped_column(index=True)
    # The type's own display and behaviour choices (`TypeSettings`); only those made.
    settings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class AreaModel(IdentifiableMixin, OwnedMixin, TimestampedMixin, Base):
    """ORM row for a named area: its rings of [longitude, latitude] corners."""

    __tablename__ = "areas"
    __table_args__ = (Index("ix_areas_owner_id", "owner_id"),)

    name: Mapped[str]
    outline: Mapped[list[list[list[list[float]]]]] = mapped_column(JSONB)


class NodePointModel(Base):
    """Where an item's values are, so a search by place need not read every item.

    Derived from `nodes.attributes` by `domain.location.points_of` and written
    with them. A search by place is answered from here, so every way of writing
    items has to keep it in step.
    """

    __tablename__ = "node_points"
    __table_args__ = (Index("ix_node_points_field_lat", "field", "sub_key", "lat"),)

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), primary_key=True
    )
    field: Mapped[str] = mapped_column(primary_key=True)
    sub_key: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    lat: Mapped[float]
    lon: Mapped[float]


class EdgePointModel(Base):
    """Where a connection's values are: `NodePointModel` for connections.

    Derived from `edges.attributes` and written with them.
    """

    __tablename__ = "edge_points"
    __table_args__ = (Index("ix_edge_points_field_lat", "field", "sub_key", "lat"),)

    edge_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("edges.id", ondelete="CASCADE"), primary_key=True
    )
    field: Mapped[str] = mapped_column(primary_key=True)
    sub_key: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    lat: Mapped[float]
    lon: Mapped[float]


class NodeModel(IdentifiableMixin, OwnedMixin, SoftDeletableMixin, Base):
    """ORM row for a node - the storage shape, kept separate from `domain.Node`."""

    __tablename__ = "nodes"
    __table_args__ = (
        Index("ix_nodes_owner_id_id", "owner_id", "id"),
        Index(
            "ix_nodes_attributes_gin",
            "attributes",
            postgresql_using="gin",
            postgresql_ops={"attributes": "jsonb_path_ops"},
        ),
        Index(
            "ix_nodes_tags_gin",
            "tags",
            postgresql_using="gin",
            postgresql_ops={"tags": "jsonb_path_ops"},
        ),
        # The migration adds COLLATE "C" to both name-sort indexes; Alembic's
        # reflection drops it, so it is left out here to keep the models in sync.
        Index(
            "ix_nodes_owner_name_sort",
            "owner_id",
            text("lower(immutable_unaccent(name))"),
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_nodes_owner_name_sort_desc",
            "owner_id",
            text("lower(immutable_unaccent(name)) DESC"),
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_nodes_owner_created_sort",
            "owner_id",
            text(_epoch("created_at")),
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_nodes_owner_updated_sort",
            "owner_id",
            text(_epoch("updated_at")),
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_nodes_owner_edited_sort",
            "owner_id",
            text(_epoch("edited_at")),
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # Backs per-item field conditions (query_sql._declares).
        Index(
            "ix_nodes_extra_schema_gin",
            "extra_schema",
            postgresql_using="gin",
            postgresql_ops={"extra_schema": "jsonb_path_ops"},
            postgresql_where=text("extra_schema IS NOT NULL"),
        ),
        Index(
            "ix_nodes_name_trgm",
            text("immutable_unaccent(name)"),
            postgresql_using="gin",
            postgresql_ops={"immutable_unaccent(name)": "gin_trgm_ops"},
        ),
        Index(
            "ix_nodes_description_trgm",
            text("immutable_unaccent(description)"),
            postgresql_using="gin",
            postgresql_ops={"immutable_unaccent(description)": "gin_trgm_ops"},
        ),
        Index(
            "ix_nodes_attributes_text_trgm",
            text("immutable_unaccent(attributes::text)"),
            postgresql_using="gin",
            postgresql_ops={"immutable_unaccent(attributes::text)": "gin_trgm_ops"},
        ),
    )

    name: Mapped[str]
    type: Mapped[str | None] = mapped_column(index=True, nullable=True)
    description: Mapped[str | None]
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    extra_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NodeFavouriteModel(Base):
    """ORM row recording that one user has favourited one item.

    `user_id` has no foreign key: accounts belong to another module, as `owner_id`
    does on the content tables.
    """

    __tablename__ = "node_favourites"

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EdgeModel(IdentifiableMixin, OwnedMixin, SoftDeletableMixin, Base):
    """ORM row for an edge - the storage shape, kept separate from `domain.Edge`."""

    __tablename__ = "edges"
    # The live-only (type, end) indexes serve the multi-hop walk in `reach`.
    __table_args__ = (
        Index("ix_edges_owner_id_id", "owner_id", "id"),
        Index(
            "ix_edges_live_type_source_id",
            "type",
            "source_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_edges_live_type_target_id",
            "type",
            "target_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("nodes.id"), index=True)
    target_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("nodes.id"), index=True)
    type: Mapped[str] = mapped_column(index=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class EdgeTypeModel(IdentifiableMixin, OwnedMixin, SoftDeletableMixin, Base):
    """ORM row for an edge type."""

    __tablename__ = "edge_types"
    __table_args__ = (
        CheckConstraint(
            "parent IS NULL OR parent <> slug", name="ck_edge_types_not_own_parent"
        ),
        Index("ix_edge_types_parent", "parent"),
        CheckConstraint(
            "holder IN ('source', 'target', 'none') "
            + "AND (holder = 'none' OR directional)",
            name="ck_edge_types_holder",
        ),
        Index(
            "uq_edge_types_owner_slug_live",
            "owner_id",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    slug: Mapped[str] = mapped_column(index=True)
    parent: Mapped[str | None]
    label: Mapped[str]
    reverse_label: Mapped[str | None]
    description: Mapped[str | None]
    directional: Mapped[bool] = mapped_column(default=True)
    attributes_schema: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    # Backstopped by ck_edge_types_holder; the domain owns the rule.
    holder: Mapped[str] = mapped_column(default="none", server_default="none")
    # Item type slugs allowed at each end; empty means no limit.
    source_types: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=list, server_default="{}"
    )
    target_types: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=list, server_default="{}"
    )


class HistoryEntryModel(IdentifiableMixin, OwnedMixin, Base):
    """ORM row for one change to an item or a connection."""

    __tablename__ = "history_entries"
    __table_args__ = (
        Index("ix_history_entries_item_ids", "item_ids", postgresql_using="gin"),
        Index("ix_history_entries_owner_id_at", "owner_id", "at"),
        Index("ix_history_entries_group_id", "group_id"),
        Index("ix_history_entries_run_id", "run_id"),
    )

    subject_kind: Mapped[str]
    subject_id: Mapped[uuid.UUID]
    item_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    kind: Mapped[str]
    actor_id: Mapped[uuid.UUID]
    via_token: Mapped[bool]
    cause: Mapped[str]
    run_id: Mapped[uuid.UUID | None]
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    undoes: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
