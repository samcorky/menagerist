import uuid
from typing import Any

from sqlalchemy import Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import IdentifiableMixin, SoftDeletableMixin


class ViewModel(IdentifiableMixin, SoftDeletableMixin, Base):
    """ORM row for a saved view."""

    __tablename__ = "saved_views"
    # Only live rows reserve a slug, per owner; the use cases check this too, the
    # index backs them.
    __table_args__ = (
        Index(
            "uq_saved_views_slug_live",
            "owner_id",
            "slug",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_saved_views_owner_id", "owner_id", "id"),
    )

    name: Mapped[str]
    slug: Mapped[str]
    owner_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    setup: Mapped[dict[str, Any]] = mapped_column(JSONB)
