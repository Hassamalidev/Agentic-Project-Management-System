"""The permission vocabulary and the default role -> permission -> scope matrix.

Design goals
------------
* A permission is a ``(resource, action)`` pair, rendered as ``"task:update"``.
* A *grant* additionally carries a **scope**, which answers "over which rows?".
  This is what lets one permission string serve six roles: a Developer and a
  Project Manager both hold ``task:update``, but at ``ASSIGNED`` and ``PROJECT``
  scope respectively.
* Roles and grants live in the database, not in code. This module is only the
  seed for the six built-in roles plus the canonical vocabulary. Creating a
  custom role later is an INSERT, not a code change - which is the requirement
  that ruled out scattered ``if role == "admin"`` checks.
* Route handlers ask for a permission and receive back the caller's effective
  scope; narrowing the query by that scope is the service layer's job.

Phase 1 enforces the organization / user / role / permission / audit_log /
system resources. The project, sprint, task, hr and reporting resources are
registered now so that Phase 2 and 3 only add grant rows, never a schema or
enum migration.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Resource(StrEnum):
    # --- Phase 1 (enforced today) ---
    ORGANIZATION = "organization"
    USER = "user"
    ROLE = "role"
    PERMISSION = "permission"
    AUDIT_LOG = "audit_log"
    SYSTEM = "system"
    # --- Phase 2 (vocabulary reserved) ---
    PROJECT = "project"
    EPIC = "epic"
    SPRINT = "sprint"
    TASK = "task"
    COMMENT = "comment"
    ATTACHMENT = "attachment"
    TIME_ENTRY = "time_entry"
    # --- Phase 3 (vocabulary reserved) ---
    EMPLOYEE = "employee"
    LEAVE_REQUEST = "leave_request"
    ATTENDANCE = "attendance"
    PERFORMANCE_REVIEW = "performance_review"
    # --- Phase 4 ---
    REPORT = "report"


class Action(StrEnum):
    CREATE = "create"
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"
    LIST = "list"
    ASSIGN = "assign"
    APPROVE = "approve"
    EXPORT = "export"
    MANAGE = "manage"  # administrative catch-all (settings, membership, config)


class Scope(StrEnum):
    """Row-visibility qualifier attached to a grant.

    Ordered from narrowest to widest by :data:`SCOPE_RANK`. When a user holds
    several roles granting the same permission, the widest scope wins.
    """

    NONE = "none"
    OWN = "own"  # rows whose subject is the actor (own profile, own leave)
    ASSIGNED = "assigned"  # rows the actor is assigned to / participates in
    PROJECT = "project"  # rows in projects the actor is a member of
    ORGANIZATION = "organization"  # any row in the actor's own organization
    ALL = "all"  # across every organization (platform level)


SCOPE_RANK: dict[Scope, int] = {
    Scope.NONE: 0,
    Scope.OWN: 1,
    Scope.ASSIGNED: 2,
    Scope.PROJECT: 3,
    Scope.ORGANIZATION: 4,
    Scope.ALL: 5,
}


def widest(a: Scope, b: Scope) -> Scope:
    return a if SCOPE_RANK[a] >= SCOPE_RANK[b] else b


@dataclass(frozen=True, slots=True)
class Permission:
    resource: Resource
    action: Action

    @property
    def key(self) -> str:
        return f"{self.resource}:{self.action}"

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.key


def P(resource: Resource, action: Action) -> Permission:
    return Permission(resource, action)


CRUD = (Action.CREATE, Action.READ, Action.UPDATE, Action.DELETE, Action.LIST)
READONLY = (Action.READ, Action.LIST)


def _expand(
    resource: Resource, actions: tuple[Action, ...], scope: Scope
) -> list[tuple[Permission, Scope]]:
    return [(P(resource, a), scope) for a in actions]


# ---------------------------------------------------------------------------
# Full permission vocabulary. Every permission the system will ever check must
# appear here; the seeder inserts exactly this set into the `permissions` table.
# ---------------------------------------------------------------------------
ALL_PERMISSIONS: list[Permission] = [
    *[P(Resource.ORGANIZATION, a) for a in (*CRUD, Action.MANAGE)],
    *[P(Resource.USER, a) for a in (*CRUD, Action.MANAGE)],
    *[P(Resource.ROLE, a) for a in (*CRUD, Action.ASSIGN)],
    *[P(Resource.PERMISSION, a) for a in READONLY],
    *[P(Resource.AUDIT_LOG, a) for a in (*READONLY, Action.EXPORT)],
    *[P(Resource.SYSTEM, a) for a in (Action.READ, Action.MANAGE)],
    *[P(Resource.PROJECT, a) for a in (*CRUD, Action.MANAGE)],
    *[P(Resource.EPIC, a) for a in CRUD],
    *[P(Resource.SPRINT, a) for a in (*CRUD, Action.MANAGE)],
    *[P(Resource.TASK, a) for a in (*CRUD, Action.ASSIGN)],
    *[P(Resource.COMMENT, a) for a in CRUD],
    *[P(Resource.ATTACHMENT, a) for a in (Action.CREATE, Action.READ, Action.DELETE, Action.LIST)],
    *[P(Resource.TIME_ENTRY, a) for a in (*CRUD, Action.APPROVE)],
    *[P(Resource.EMPLOYEE, a) for a in (*CRUD, Action.MANAGE)],
    *[P(Resource.LEAVE_REQUEST, a) for a in (*CRUD, Action.APPROVE)],
    *[P(Resource.ATTENDANCE, a) for a in (*CRUD, Action.APPROVE)],
    *[P(Resource.PERFORMANCE_REVIEW, a) for a in CRUD],
    *[P(Resource.REPORT, a) for a in (*READONLY, Action.EXPORT)],
]

PERMISSIONS_BY_KEY: dict[str, Permission] = {p.key: p for p in ALL_PERMISSIONS}


# ---------------------------------------------------------------------------
# Built-in roles
# ---------------------------------------------------------------------------
SUPER_ADMIN = "super_admin"
ADMIN = "admin"
HR = "hr"
PROJECT_MANAGER = "project_manager"
DEVELOPER = "developer"
CLIENT = "client"


@dataclass(frozen=True, slots=True)
class RoleDefinition:
    slug: str
    name: str
    description: str
    is_platform_role: bool  # true => not bound to any single organization
    grants: tuple[tuple[Permission, Scope], ...]


def _super_admin_grants() -> list[tuple[Permission, Scope]]:
    """Super Admin holds every permission at ALL scope, by construction.

    Enumerating rather than special-casing keeps a single code path: there is no
    "if user.is_super_admin: return True" shortcut anywhere in the checker, so
    the permission logic that is exercised for ordinary users is the same logic
    that runs for the most privileged one.
    """
    return [(p, Scope.ALL) for p in ALL_PERMISSIONS]


ROLE_DEFINITIONS: tuple[RoleDefinition, ...] = (
    RoleDefinition(
        slug=SUPER_ADMIN,
        name="Super Admin",
        description="Platform operator. Full access across every organization.",
        is_platform_role=True,
        grants=tuple(_super_admin_grants()),
    ),
    RoleDefinition(
        slug=ADMIN,
        name="Admin",
        description="Owns one organization: its users, roles, projects and settings.",
        is_platform_role=False,
        grants=tuple(
            [
                # Read + configure own org, but never create or delete organizations.
                *_expand(
                    Resource.ORGANIZATION,
                    (Action.READ, Action.UPDATE, Action.MANAGE),
                    Scope.ORGANIZATION,
                ),
                *_expand(Resource.USER, (*CRUD, Action.MANAGE), Scope.ORGANIZATION),
                *_expand(Resource.ROLE, (*CRUD, Action.ASSIGN), Scope.ORGANIZATION),
                *_expand(Resource.PERMISSION, READONLY, Scope.ORGANIZATION),
                *_expand(Resource.AUDIT_LOG, (*READONLY, Action.EXPORT), Scope.ORGANIZATION),
                *_expand(Resource.SYSTEM, (Action.READ,), Scope.ORGANIZATION),
                *_expand(Resource.PROJECT, (*CRUD, Action.MANAGE), Scope.ORGANIZATION),
                *_expand(Resource.EPIC, CRUD, Scope.ORGANIZATION),
                *_expand(Resource.SPRINT, (*CRUD, Action.MANAGE), Scope.ORGANIZATION),
                *_expand(Resource.TASK, (*CRUD, Action.ASSIGN), Scope.ORGANIZATION),
                *_expand(Resource.COMMENT, CRUD, Scope.ORGANIZATION),
                *_expand(
                    Resource.ATTACHMENT,
                    (Action.CREATE, Action.READ, Action.DELETE, Action.LIST),
                    Scope.ORGANIZATION,
                ),
                *_expand(Resource.TIME_ENTRY, (*CRUD, Action.APPROVE), Scope.ORGANIZATION),
                *_expand(Resource.REPORT, (*READONLY, Action.EXPORT), Scope.ORGANIZATION),
                # Deliberately NOT granted: employee / leave_request / attendance /
                # performance_review. HR data is isolated from Admin by default; an
                # organization that wants an HR-capable Admin assigns both roles.
            ]
        ),
    ),
    RoleDefinition(
        slug=HR,
        name="HR",
        description=(
            "People operations: employee records, leave, attendance, performance. "
            "No project or task visibility."
        ),
        is_platform_role=False,
        grants=tuple(
            [
                *_expand(Resource.EMPLOYEE, (*CRUD, Action.MANAGE), Scope.ORGANIZATION),
                *_expand(Resource.LEAVE_REQUEST, (*CRUD, Action.APPROVE), Scope.ORGANIZATION),
                *_expand(Resource.ATTENDANCE, (*CRUD, Action.APPROVE), Scope.ORGANIZATION),
                *_expand(Resource.PERFORMANCE_REVIEW, CRUD, Scope.ORGANIZATION),
                # Needs to see who exists in order to attach employee records, but
                # cannot create, delete or re-role anyone.
                *_expand(Resource.USER, READONLY, Scope.ORGANIZATION),
                *_expand(Resource.REPORT, (*READONLY, Action.EXPORT), Scope.ORGANIZATION),
                # Explicitly no project / epic / sprint / task / comment / time_entry.
            ]
        ),
    ),
    RoleDefinition(
        slug=PROJECT_MANAGER,
        name="Project Manager",
        description="Runs projects, sprints and delivery for the projects they are a member of.",
        is_platform_role=False,
        grants=tuple(
            [
                *_expand(
                    Resource.PROJECT,
                    (Action.READ, Action.UPDATE, Action.LIST, Action.MANAGE),
                    Scope.PROJECT,
                ),
                *_expand(Resource.PROJECT, (Action.CREATE,), Scope.ORGANIZATION),
                *_expand(Resource.EPIC, CRUD, Scope.PROJECT),
                *_expand(Resource.SPRINT, (*CRUD, Action.MANAGE), Scope.PROJECT),
                *_expand(Resource.TASK, (*CRUD, Action.ASSIGN), Scope.PROJECT),
                *_expand(Resource.COMMENT, CRUD, Scope.PROJECT),
                *_expand(
                    Resource.ATTACHMENT,
                    (Action.CREATE, Action.READ, Action.DELETE, Action.LIST),
                    Scope.PROJECT,
                ),
                *_expand(
                    Resource.TIME_ENTRY, (Action.READ, Action.LIST, Action.APPROVE), Scope.PROJECT
                ),
                *_expand(
                    Resource.TIME_ENTRY,
                    (Action.CREATE, Action.UPDATE, Action.DELETE),
                    Scope.OWN,
                ),
                # Needs the org directory to staff projects; cannot modify users.
                *_expand(Resource.USER, READONLY, Scope.ORGANIZATION),
                *_expand(Resource.REPORT, (*READONLY, Action.EXPORT), Scope.PROJECT),
            ]
        ),
    ),
    RoleDefinition(
        slug=DEVELOPER,
        name="Developer",
        description="Delivers work: reads their projects, updates the tasks assigned to them.",
        is_platform_role=False,
        grants=tuple(
            [
                *_expand(Resource.PROJECT, READONLY, Scope.PROJECT),
                *_expand(Resource.EPIC, READONLY, Scope.PROJECT),
                *_expand(Resource.SPRINT, READONLY, Scope.PROJECT),
                *_expand(Resource.TASK, (Action.READ, Action.LIST, Action.CREATE), Scope.PROJECT),
                *_expand(Resource.TASK, (Action.UPDATE,), Scope.ASSIGNED),
                *_expand(
                    Resource.COMMENT, (Action.READ, Action.LIST, Action.CREATE), Scope.PROJECT
                ),
                *_expand(Resource.COMMENT, (Action.UPDATE, Action.DELETE), Scope.OWN),
                *_expand(
                    Resource.ATTACHMENT, (Action.CREATE, Action.READ, Action.LIST), Scope.PROJECT
                ),
                *_expand(Resource.ATTACHMENT, (Action.DELETE,), Scope.OWN),
                *_expand(Resource.TIME_ENTRY, CRUD, Scope.OWN),
                *_expand(Resource.USER, READONLY, Scope.ORGANIZATION),
                *_expand(
                    Resource.LEAVE_REQUEST,
                    (Action.CREATE, Action.READ, Action.LIST, Action.UPDATE),
                    Scope.OWN,
                ),
                *_expand(Resource.ATTENDANCE, (Action.READ, Action.LIST, Action.CREATE), Scope.OWN),
            ]
        ),
    ),
    RoleDefinition(
        slug=CLIENT,
        name="Client / Stakeholder",
        description=(
            "External stakeholder. Read-only, restricted to the projects they are "
            "attached to. Never sees internal comments, costs or time entries."
        ),
        is_platform_role=False,
        grants=tuple(
            [
                *_expand(Resource.PROJECT, READONLY, Scope.PROJECT),
                *_expand(Resource.EPIC, READONLY, Scope.PROJECT),
                *_expand(Resource.SPRINT, READONLY, Scope.PROJECT),
                *_expand(Resource.TASK, READONLY, Scope.PROJECT),
                *_expand(Resource.COMMENT, (*READONLY, Action.CREATE), Scope.PROJECT),
                *_expand(Resource.ATTACHMENT, READONLY, Scope.PROJECT),
                *_expand(Resource.REPORT, READONLY, Scope.PROJECT),
                # No time_entry, no user directory, no audit log, no HR.
                # Internal-vs-client comment visibility is a row-level concern
                # handled by Phase 2's comment service, not by this matrix.
            ]
        ),
    ),
)

ROLE_DEFINITIONS_BY_SLUG: dict[str, RoleDefinition] = {r.slug: r for r in ROLE_DEFINITIONS}
