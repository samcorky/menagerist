import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, PrimaryKeyConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.database import Base
from app.platform.orm_mixins import IdentifiableMixin, TimestampedMixin


class UserModel(IdentifiableMixin, TimestampedMixin, Base):
    """ORM row for a user; usernames are stored lower-cased."""

    __tablename__ = "users"

    username: Mapped[str] = mapped_column(unique=True)
    display_name: Mapped[str]
    password_hash: Mapped[str]
    role: Mapped[str]
    password_expired: Mapped[bool]
    disabled: Mapped[bool]
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # All three are set together, or all are null (the initials default).
    avatar_version: Mapped[str | None]
    avatar_source: Mapped[str | None]
    avatar_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SessionModel(IdentifiableMixin, Base):
    """ORM row for a sign-in session; only the token hash is stored."""

    __tablename__ = "sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None]
    client_ip: Mapped[str | None]
    client_platform: Mapped[str | None]
    client_mobile: Mapped[bool | None]
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), index=True
    )
    display_mode: Mapped[str | None]


class DeviceModel(IdentifiableMixin, Base):
    """ORM row for a remembered browser; only the device cookie's hash is stored."""

    __tablename__ = "devices"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    user_agent: Mapped[str | None]
    platform: Mapped[str | None]
    mobile: Mapped[bool | None]
    display_mode: Mapped[str | None]
    name: Mapped[str | None]


class ApiTokenModel(IdentifiableMixin, Base):
    """ORM row for a personal access token; only the secret's hash is stored."""

    __tablename__ = "api_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str]
    secret_hash: Mapped[str]
    grants: Mapped[list[str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Null for a token that never expires.
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    # When a token that never expired was given an expiry, the server no longer
    # allowing them.
    expiry_limited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SignInAttemptModel(Base):
    """ORM row for a failure counter; the key is a hash, never the raw value."""

    __tablename__ = "sign_in_attempts"
    __table_args__ = (
        PrimaryKeyConstraint("key_type", "key_hash"),
        Index("ix_sign_in_attempts_window_start", "window_start"),
    )

    key_type: Mapped[str]
    key_hash: Mapped[str]
    failure_count: Mapped[int]
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
