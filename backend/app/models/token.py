"""Refresh tokens and single-use verification tokens.

Neither table ever stores a usable secret. The raw token goes to the client
once; the database holds only its SHA-256 digest, so a database leak does not
hand out sessions or password resets.
"""

from __future__ import annotations

import enum
from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class RefreshToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One row per issued refresh token, rotated on every use.

    Reuse detection: tokens issued from the same login share a ``family_id``.
    Rotation revokes the presented token and issues a successor in the same
    family. If an already-revoked token is presented, either the user's cookie
    jar is stale or a token was stolen and replayed - we cannot tell which, so
    the whole family is revoked and the user re-authenticates.
    """

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("ix_refresh_tokens_user_active", "user_id", "revoked_at"),
        Index("ix_refresh_tokens_family", "family_id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    family_id: Mapped[UUID] = mapped_column(nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)

    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    replaced_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("refresh_tokens.id", ondelete="SET NULL"), nullable=True
    )

    user_agent: Mapped[str | None] = mapped_column(String(400), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(INET, nullable=True)

    @property
    def is_active(self) -> bool:
        from app.core.security import utcnow

        return self.revoked_at is None and self.expires_at > utcnow()


class VerificationPurpose(enum.StrEnum):
    EMAIL_VERIFICATION = "email_verification"
    PASSWORD_RESET = "password_reset"
    INVITE = "invite"


verification_purpose_enum = Enum(
    VerificationPurpose,
    name="verification_purpose",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)


class VerificationToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single-use, short-lived token for email verification, reset and invites."""

    __tablename__ = "verification_tokens"
    __table_args__ = (Index("ix_verification_tokens_user_purpose", "user_id", "purpose"),)

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose: Mapped[VerificationPurpose] = mapped_column(verification_purpose_enum, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Snapshot of the address the token was sent to. If the user changes their
    # email mid-flight, the outstanding token must not validate the new one.
    sent_to_email: Mapped[str] = mapped_column(
        String(320), nullable=False, server_default=text("''")
    )
