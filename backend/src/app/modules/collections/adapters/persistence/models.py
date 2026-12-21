import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import IdentifiableMixin, SoftDeletableMixin


class CollectionModel(IdentifiableMixin, SoftDeletableMixin, Base):
    """ORM row for a collection."""

    __tablename__ = "collections"
    # Only live rows reserve a slug, per owner; the use cases check this too, the
    # index backs them.
    __table_args__ = (
        Index(
            "uq_collections_slug_live",
            "owner_id",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_collections_owner_id", "owner_id"),
    )

    name: Mapped[str]
    slug: Mapped[str]
    description: Mapped[str | None]
    kind: Mapped[str]
    owner_id: Mapped[uuid.UUID]
    visibility: Mapped[str]
    # Null for manual collections; opaque to this module.
    definition: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # The totals shown on the collection; null means automatic.
    summary: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)


class CollectionFavouriteModel(Base):
    """ORM row recording that one user has favourited one collection.

    `user_id` has no foreign key: accounts belong to another module, as `owner_id`
    does on the content tables.
    """

    __tablename__ = "collection_favourites"

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CollectionMemberModel(Base):
    """ORM row placing an item on a collection.

    `item_id` has no foreign key: items belong to another module.
    """

    __tablename__ = "collection_members"

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id"), primary_key=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, index=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
