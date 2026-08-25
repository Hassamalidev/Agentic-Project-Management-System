"""Scope-aware row loaders shared by the Phase 2 routes.

Every handler that touches a project, epic, sprint or task goes through here, so
the "load it, but only if this caller may see it" logic exists once.

The read/write split matters. A Developer holds ``task:read`` at PROJECT scope
and ``task:update`` at ASSIGNED scope. Loading a task for editing under the
*write* scope alone would 404 on a task they can plainly see on the board, which
reads as a bug. So writes load under the caller's read scope and then check the
write scope separately, producing a 403 that says exactly what is missing.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import selectinload

from app.api.deps import Authorized, Principal
from app.core.errors import NotFound, PermissionDenied
from app.models.planning import Epic, Sprint
from app.models.project import Project, WorkflowState
from app.models.task import Task, TaskLabel
from app.permissions import scoping
from app.permissions.registry import SCOPE_RANK, Action, Resource, Scope


def _principal(auth: Authorized | Principal) -> Principal:
    return auth.principal if isinstance(auth, Authorized) else auth


def scope_of(auth: Authorized | Principal, resource: Resource, action: Action) -> Scope:
    return _principal(auth).permissions.scope_for(resource, action)


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------
def project_query(auth: Authorized | Principal, scope: Scope) -> Select:
    p = _principal(auth)
    return select(Project).where(
        scoping.project_filter(scope, user_id=p.user.id, organization_id=p.organization_id)
    )


async def load_project(
    auth: Authorized | Principal, project_id: UUID, *, scope: Scope | None = None
) -> Project:
    p = _principal(auth)
    resolved = scope if scope is not None else scope_of(auth, Resource.PROJECT, Action.READ)
    project = await p.db.scalar(project_query(auth, resolved).where(Project.id == project_id))
    if project is None:
        # 404 rather than 403: distinguishing "exists but hidden" from "does not
        # exist" would let a caller enumerate other teams' project ids.
        raise NotFound("Project not found.")
    return project


async def load_project_for_write(auth: Authorized, project_id: UUID, *, action: Action) -> Project:
    project = await load_project(auth, project_id)
    require_write(auth, Resource.PROJECT, action)
    return project


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
def task_query(auth: Authorized | Principal, scope: Scope) -> Select:
    p = _principal(auth)
    return (
        select(Task)
        .options(
            selectinload(Task.assignees),
            selectinload(Task.labels).selectinload(TaskLabel.label),
        )
        .where(scoping.task_filter(scope, user_id=p.user.id, organization_id=p.organization_id))
    )


async def load_task(
    auth: Authorized | Principal, task_id: UUID, *, scope: Scope | None = None
) -> Task:
    p = _principal(auth)
    resolved = scope if scope is not None else scope_of(auth, Resource.TASK, Action.READ)
    task = await p.db.scalar(task_query(auth, resolved).where(Task.id == task_id))
    if task is None:
        raise NotFound("Task not found.")
    return task


async def load_task_for_write(auth: Authorized, task_id: UUID, *, action: Action) -> Task:
    """Load a task the caller can see, then verify they may change it.

    This is where ASSIGNED scope becomes visible to the user: a Developer gets a
    403 naming ``task:update`` and the fact that their grant only reaches
    assigned rows, instead of a confusing 404 for a card on their own board.
    """
    p = _principal(auth)
    task = await load_task(auth, task_id, scope=scope_of(auth, Resource.TASK, Action.READ))

    write_scope = scope_of(auth, Resource.TASK, action)
    if write_scope == Scope.NONE:
        raise PermissionDenied(
            f"This action requires the 'task:{action}' permission.",
            details={"required_permission": f"task:{action}", "granted_scope": "none"},
        )

    # Re-run the same filter as a row test rather than a query: cheaper, and it
    # keeps one definition of what each scope means.
    allowed = await p.db.scalar(
        task_query(auth, write_scope).where(Task.id == task.id).with_only_columns(Task.id)
    )
    if allowed is None:
        raise PermissionDenied(
            f"Your 'task:{action}' permission is limited to {write_scope} tasks.",
            code="out_of_scope",
            details={
                "required_permission": f"task:{action}",
                "granted_scope": str(write_scope),
                "task_id": str(task.id),
            },
        )
    return task


def require_write(auth: Authorized, resource: Resource, action: Action) -> Scope:
    """Assert a second permission beyond the one the route declared.

    Used where one endpoint performs two logically distinct actions - moving a
    task into a sprint is ``task:update`` plus ``sprint:update``, and both should
    be checked rather than assumed.
    """
    scope = scope_of(auth, resource, action)
    if scope == Scope.NONE:
        raise PermissionDenied(
            f"This action requires the '{resource}:{action}' permission.",
            details={"required_permission": f"{resource}:{action}", "granted_scope": "none"},
        )
    return scope


def assert_scope_at_least(auth: Authorized, scope: Scope, minimum: Scope, permission: str) -> None:
    if SCOPE_RANK[scope] < SCOPE_RANK[minimum]:
        raise PermissionDenied(
            f"This action requires '{permission}' at {minimum} scope or wider.",
            details={
                "required_permission": permission,
                "required_scope": str(minimum),
                "granted_scope": str(scope),
            },
        )


# ---------------------------------------------------------------------------
# Epics, sprints and board columns
# ---------------------------------------------------------------------------
async def load_epic(
    auth: Authorized | Principal, epic_id: UUID, *, scope: Scope | None = None
) -> Epic:
    p = _principal(auth)
    resolved = scope if scope is not None else scope_of(auth, Resource.EPIC, Action.READ)
    epic = await p.db.scalar(
        select(Epic)
        .where(scoping.epic_filter(resolved, user_id=p.user.id, organization_id=p.organization_id))
        .where(Epic.id == epic_id)
    )
    if epic is None:
        raise NotFound("Epic not found.")
    return epic


async def load_sprint(
    auth: Authorized | Principal, sprint_id: UUID, *, scope: Scope | None = None
) -> Sprint:
    p = _principal(auth)
    resolved = scope if scope is not None else scope_of(auth, Resource.SPRINT, Action.READ)
    sprint = await p.db.scalar(
        select(Sprint)
        .where(
            scoping.sprint_filter(resolved, user_id=p.user.id, organization_id=p.organization_id)
        )
        .where(Sprint.id == sprint_id)
    )
    if sprint is None:
        raise NotFound("Sprint not found.")
    return sprint


async def load_state(
    auth: Authorized | Principal, state_id: UUID, *, project_id: UUID | None = None
) -> WorkflowState:
    p = _principal(auth)
    scope = scope_of(auth, Resource.PROJECT, Action.READ)
    stmt = (
        select(WorkflowState)
        .where(
            scoping.workflow_state_filter(
                scope, user_id=p.user.id, organization_id=p.organization_id
            )
        )
        .where(WorkflowState.id == state_id)
    )
    if project_id is not None:
        stmt = stmt.where(WorkflowState.project_id == project_id)
    state = await p.db.scalar(stmt)
    if state is None:
        raise NotFound("Board column not found on this project.")
    return state
