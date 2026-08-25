"""User accounts.

Tenancy note
------------
``email`` is globally unique and a user belongs to exactly one organization.
That keeps login a single unambiguous lookup by email, with no workspace picker.
The tradeoff: one human working with two software houses on this deployment
needs two addresses. If that ever becomes a real requirement, the migration path
is a ``memberships`` join table (user <-> organization) plus an org selection
step after authentication - the rest of the model does not change, because
authorization already resolves through ``user_roles``, not through this column.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.organization import Organization
    from app.models.rbac import Role


class UserStatus(enum.StrEnum):
    PENDING_INVITE = "pending_invite"  # invited, has not set a password yet
    ACTIVE = "active"
    SUSPENDED = "suspended"  # temporarily blocked by an admin
    DEACTIVATED = "deactivated"  # soft-deleted; retained for audit integrity


# native_enum=False renders VARCHAR + CHECK instead of a Postgres ENUM type.
# Adding a value to a Postgres ENUM inside a transaction is restricted and makes
# Alembic downgrades awkward; a CHECK constraint is a plain ALTER.
user_status_enum = Enum(
    UserStatus,
    name="user_status",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    # NULL means a platform-level account (Super Admin) that belongs to no tenant.
    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    # NULL until an invited user completes signup, so an invite never implies a
    # guessable placeholder credential.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'UTC'"))

    status: Mapped[UserStatus] = mapped_column(
        user_status_enum, nullable=False, server_default=text("'pending_invite'")
    )
    is_email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Simple in-database lockout. A real rate limiter (Redis) is not available on
    # the free tier, so this covers the credential-stuffing case at least.
    failed_login_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped[Organization | None] = relationship(back_populates="users")
    # user_roles carries two FKs to users (user_id, granted_by_user_id), so the
    # join condition has to be spelled out rather than inferred.
    roles: Mapped[list[Role]] = relationship(
        secondary="user_roles",
        primaryjoin="User.id == UserRole.user_id",
        secondaryjoin="Role.id == UserRole.role_id",
        back_populates="users",
        lazy="selectin",
    )

    @property
    def is_active(self) -> bool:
        return self.status == UserStatus.ACTIVE

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<User {self.email}>"
