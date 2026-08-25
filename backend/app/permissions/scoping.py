"""Turning a granted scope into a SQL predicate.

Phase 1 resolved *whether* a caller may perform an action and at what scope.
This module answers the second half: *which rows*. It exists as one file so the
translation from `Scope` to `WHERE` is written once rather than re-derived in
every handler — the place where multi-tenant systems usually spring leaks.

Two rules hold everywhere:

1. Every filter is anchored to the caller's organization. Even at
   `Scope.ORGANIZATION` the predicate names `organization_id` explicitly rather
   than relying on RLS, because RLS is the backstop, not the mechanism.
2. An unrecognised or absent scope yields `false()` — no rows. The failure mode
   is always "sees nothing", never "sees everything".
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, false, select, true

from app.models.planning import Epic, Sprint
from app.models.project import Project, ProjectMember, WorkflowState
from app.models.task import Task, TaskAssignee
from app.permissions.registry import Scope


def _member_project_ids(user_id: UUID):
    """Subquery of the project ids this user belongs to."""
    return select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)


def _assigned_task_ids(user_id: UUID):
    return select(TaskAssignee.task_id).where(TaskAssignee.user_id == user_id)


def project_filter(
    scope: Scope, *, user_id: UUID, organization_id: UUID | None
) -> ColumnElement[bool]:
    """Restrict `projects` rows to what `scope` permits."""
    if scope == Scope.ALL:
        return true()
    if organization_id is None:
        # A tenant-scoped grant held by an account with no organization can
        # match nothing. Fail closed rather than falling through.
        return false()

    same_org = Project.organization_id == organization_id
    if scope == Scope.ORGANIZATION:
        return same_org
    if scope in (Scope.PROJECT, Scope.ASSIGNED, Scope.OWN):
        # Below organization scope, everything collapses to membership: you can
        # reach a project only by being on it. ASSIGNED and OWN are narrower
        # than PROJECT for *tasks*, but a project itself has no assignee, so
        # membership is the right floor.
        return same_org & Project.id.in_(_member_project_ids(user_id))
    return false()


def task_filter(
    scope: Scope, *, user_id: UUID, organization_id: UUID | None
) -> ColumnElement[bool]:
    """Restrict `tasks` rows to what `scope` permits.

    The interesting case is `ASSIGNED`, which is what a Developer holds for
    `task:update`: they can read every task on their projects but may only
    change the ones assigned to them.
    """
    if scope == Scope.ALL:
        return true()
    if organization_id is None:
        return false()

    same_org = Task.organization_id == organization_id
    if scope == Scope.ORGANIZATION:
        return same_org
    if scope == Scope.PROJECT:
        return same_org & Task.project_id.in_(_member_project_ids(user_id))
    if scope == Scope.ASSIGNED:
        # Assigned to them, or raised by them. A developer who files a bug keeps
        # the ability to edit it before anyone picks it up; without the reporter
        # clause they would be locked out of their own unassigned task.
        return same_org & (Task.id.in_(_assigned_task_ids(user_id)) | (Task.reporter_id == user_id))
    if scope == Scope.OWN:
        return same_org & (Task.reporter_id == user_id)
    return false()


def epic_filter(
    scope: Scope, *, user_id: UUID, organization_id: UUID | None
) -> ColumnElement[bool]:
    if scope == Scope.ALL:
        return true()
    if organization_id is None:
        return false()
    same_org = Epic.organization_id == organization_id
    if scope == Scope.ORGANIZATION:
        return same_org
    if scope in (Scope.PROJECT, Scope.ASSIGNED, Scope.OWN):
        return same_org & Epic.project_id.in_(_member_project_ids(user_id))
    return false()


def sprint_filter(
    scope: Scope, *, user_id: UUID, organization_id: UUID | None
) -> ColumnElement[bool]:
    if scope == Scope.ALL:
        return true()
    if organization_id is None:
        return false()
    same_org = Sprint.organization_id == organization_id
    if scope == Scope.ORGANIZATION:
        return same_org
    if scope in (Scope.PROJECT, Scope.ASSIGNED, Scope.OWN):
        return same_org & Sprint.project_id.in_(_member_project_ids(user_id))
    return false()


def workflow_state_filter(
    scope: Scope, *, user_id: UUID, organization_id: UUID | None
) -> ColumnElement[bool]:
    if scope == Scope.ALL:
        return true()
    if organization_id is None:
        return false()
    same_org = WorkflowState.organization_id == organization_id
    if scope == Scope.ORGANIZATION:
        return same_org
    if scope in (Scope.PROJECT, Scope.ASSIGNED, Scope.OWN):
        return same_org & WorkflowState.project_id.in_(_member_project_ids(user_id))
    return false()
