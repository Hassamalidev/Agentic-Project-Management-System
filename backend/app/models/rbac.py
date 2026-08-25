"""Role-based access control tables.

    roles ──< role_permissions >── permissions
      │              (scope)
      └──< user_roles >── users

* ``permissions`` is a global vocabulary, not tenant-scoped: "task:update" means
  the same thing in every organization.
* ``roles.organization_id IS NULL`` marks a built-in role shared by every tenant.
  A custom role created by an Admin carries that Admin's organization_id and is
  invisible to other tenants.
* ``role_permissions.scope`` is what makes one permission serve several roles -
  see ``app.permissions.registry.Scope``.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.permissions.registry import Action, Resource, Scope

scope_enum = Enum(
    Scope,
    name="permission_scope",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)
resource_enum = Enum(
    Resource,
    name="permission_resource",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)
action_enum = Enum(
    Action,
    name="permission_action",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)

if TYPE_CHECKING:
    from app.models.user import User


class Permission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "permissions"
    __table_args__ = (
        UniqueConstraint("resource", "action", name="uq_permissions_resource_action"),
    )

    resource: Mapped[Resource] = mapped_column(resource_enum, nullable=False, index=True)
    action: Mapped[Action] = mapped_column(action_enum, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)

    @property
    def key(self) -> str:
        return f"{self.resource}:{self.action}"

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Permission {self.key}>"


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "roles"
    __table_args__ = (
        # Two partial indexes rather than one UNIQUE(organization_id, slug),
        # because in SQL two NULLs are not equal - a plain unique constraint
        # would let "admin" be inserted as a global role many times over.
        Index(
            "uq_roles_slug_global",
            "slug",
            unique=True,
            postgresql_where=text("organization_id IS NULL"),
        ),
        Index(
            "uq_roles_slug_per_org",
            "organization_id",
            "slug",
            unique=True,
            postgresql_where=text("organization_id IS NOT NULL"),
        ),
    )

    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Built-in roles cannot be deleted or renamed through the API; an Admin who
    # wants different grants clones one instead.
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Assignable only to platform accounts (organization_id IS NULL).
    is_platform_role: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )

    permissions: Mapped[list[RolePermission]] = relationship(
        back_populates="role", cascade="all, delete-orphan", lazy="selectin"
    )
    users: Mapped[list[User]] = relationship(
        secondary="user_roles",
        primaryjoin="Role.id == UserRole.role_id",
        secondaryjoin="User.id == UserRole.user_id",
        back_populates="roles",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Role {self.slug}>"


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True
    )
    scope: Mapped[Scope] = mapped_column(scope_enum, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    role: Mapped[Role] = relationship(back_populates="permissions")
    permission: Mapped[Permission] = relationship(lazy="joined")


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    # Kept for the audit trail even though audit_logs also records the event -
    # this answers "who granted this?" without a log scan.
    granted_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
