"""SQLAlchemy models.

Every model must be imported here so that Alembic's autogenerate sees the full
metadata and so that string-based relationship targets resolve.
"""

from app.models.audit import AuditLog
from app.models.base import Base
from app.models.organization import Organization
from app.models.planning import Epic, EpicStatus, Sprint, SprintStatus
from app.models.project import (
    DEFAULT_WORKFLOW_STATES,
    Project,
    ProjectMember,
    ProjectStatus,
    StateCategory,
    WorkflowState,
)
from app.models.rbac import Permission, Role, RolePermission, UserRole
from app.models.task import (
    DependencyType,
    Label,
    Task,
    TaskAssignee,
    TaskDependency,
    TaskLabel,
    TaskPriority,
    TaskType,
)
from app.models.token import RefreshToken, VerificationPurpose, VerificationToken
from app.models.user import User, UserStatus

__all__ = [
    "DEFAULT_WORKFLOW_STATES",
    "AuditLog",
    "Base",
    "DependencyType",
    "Epic",
    "EpicStatus",
    "Label",
    "Organization",
    "Permission",
    "Project",
    "ProjectMember",
    "ProjectStatus",
    "RefreshToken",
    "Role",
    "RolePermission",
    "Sprint",
    "SprintStatus",
    "StateCategory",
    "Task",
    "TaskAssignee",
    "TaskDependency",
    "TaskLabel",
    "TaskPriority",
    "TaskType",
    "User",
    "UserRole",
    "UserStatus",
    "VerificationPurpose",
    "VerificationToken",
    "WorkflowState",
]
