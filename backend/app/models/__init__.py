"""SQLAlchemy models.

Every model must be imported here so that Alembic's autogenerate sees the full
metadata and so that string-based relationship targets resolve.
"""

from app.models.audit import AuditLog
from app.models.base import Base
from app.models.organization import Organization
from app.models.rbac import Permission, Role, RolePermission, UserRole
from app.models.token import RefreshToken, VerificationPurpose, VerificationToken
from app.models.user import User, UserStatus

__all__ = [
    "AuditLog",
    "Base",
    "Organization",
    "Permission",
    "RefreshToken",
    "Role",
    "RolePermission",
    "User",
    "UserRole",
    "UserStatus",
    "VerificationPurpose",
    "VerificationToken",
]
