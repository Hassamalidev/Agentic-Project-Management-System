"""Projects, membership and board-column configuration."""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import Authorized, PaginationDep, require
from app.api.loaders import load_project, load_state
from app.core.errors import Conflict, ValidationError
from app.models.project import Project, ProjectStatus, WorkflowState
from app.models.task import Task
from app.models.user import User
from app.permissions.registry import Action, Resource, Scope
from app.schemas.common import ErrorResponse, MessageResponse, Page
from app.schemas.project import (
    MembershipUpdate,
    MemberSummary,
    ProjectCreate,
    ProjectDetail,
    ProjectRead,
    ProjectUpdate,
    WorkflowStateCreate,
    WorkflowStateRead,
    WorkflowStateUpdate,
)
from app.services import audit
from app.services import projects as project_service

log = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/projects",
    tags=["projects"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
        404: {"model": ErrorResponse, "description": "Not found"},
    },
)

AUDITED_PROJECT_FIELDS = (
    "key",
    "name",
    "description",
    "status",
    "lead_user_id",
    "client_name",
    "start_date",
    "target_date",
)


@router.get("", response_model=Page[ProjectRead], summary="List projects you can see")
async def list_projects(
    pagination: PaginationDep,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.LIST)],
    search: Annotated[str | None, Query(max_length=200)] = None,
    status_filter: Annotated[ProjectStatus | None, Query(alias="status")] = None,
    include_archived: Annotated[bool, Query()] = False,
) -> Page[ProjectRead]:
    """Scope decides the row set.

    An Admin (organization scope) sees every project in the tenant. A Developer
    or Project Manager (project scope) sees only the ones they are a member of.
    Same handler, same query - only the predicate differs.
    """
    from app.api.loaders import project_query

    stmt = project_query(auth, auth.scope)
    if not include_archived:
        stmt = stmt.where(Project.archived_at.is_(None))
    if status_filter:
        stmt = stmt.where(Project.status == status_filter)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(or_(Project.name.ilike(pattern), Project.key.ilike(pattern)))

    total = await auth.db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (
        await auth.db.scalars(
            stmt.order_by(Project.name).limit(pagination.limit).offset(pagination.offset)
        )
    ).all()

    return Page[ProjectRead](
        items=[ProjectRead.model_validate(p) for p in rows],
        total=total or 0,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "",
    response_model=ProjectDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
    responses={409: {"model": ErrorResponse, "description": "Project key already in use"}},
)
async def create_project(
    payload: ProjectCreate,
    auth: Annotated[
        Authorized, require(Resource.PROJECT, Action.CREATE, min_scope=Scope.ORGANIZATION)
    ],
) -> ProjectDetail:
    if auth.organization_id is None:
        raise ValidationError(
            "A platform account must act within an organization to create projects.",
            code="organization_required",
        )

    project = await project_service.create_project(
        auth.db,
        organization_id=auth.organization_id,
        creator_id=auth.user.id,
        name=payload.name,
        key=payload.key,
        description=payload.description,
        status=payload.status,
        lead_user_id=payload.lead_user_id,
        client_name=payload.client_name,
        start_date=payload.start_date,
        target_date=payload.target_date,
        color=payload.color,
        member_user_ids=payload.member_user_ids,
    )

    await audit.record(
        auth.db,
        action="project.created",
        resource_type="project",
        resource_id=project.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={"key": project.key, "name": project.name, "status": project.status.value},
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    return await _detail(auth, project)


@router.get("/{project_id}", response_model=ProjectDetail, summary="Read one project")
async def read_project(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.READ)],
) -> ProjectDetail:
    project = await load_project(auth, project_id, scope=auth.scope)
    return await _detail(auth, project)


@router.patch("/{project_id}", response_model=ProjectDetail, summary="Update a project")
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.UPDATE)],
) -> ProjectDetail:
    project = await load_project(auth, project_id, scope=auth.scope)
    before = audit.snapshot(project, AUDITED_PROJECT_FIELDS)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(project, field, value)

    if project.start_date and project.target_date and project.target_date < project.start_date:
        raise ValidationError("Target date cannot be before the start date.")

    # Changing the lead must not leave them unable to see the project, since
    # their access is project-scoped and resolves through membership.
    if project.lead_user_id and not await project_service.is_member(
        auth.db, project_id=project.id, user_id=project.lead_user_id
    ):
        await project_service.set_members(
            auth.db,
            project=project,
            user_ids=[
                m["user_id"] for m in await project_service.member_summaries(auth.db, project.id)
            ]
            + [project.lead_user_id],
            organization_id=project.organization_id,
            actor_id=auth.user.id,
        )

    await audit.record(
        auth.db,
        action="project.updated",
        resource_type="project",
        resource_id=project.id,
        organization_id=project.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(project, AUDITED_PROJECT_FIELDS),
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return await _detail(auth, project)


@router.delete(
    "/{project_id}", response_model=MessageResponse, summary="Archive a project (soft delete)"
)
async def archive_project(
    project_id: uuid.UUID,
    auth: Annotated[
        Authorized, require(Resource.PROJECT, Action.DELETE, min_scope=Scope.ORGANIZATION)
    ],
) -> MessageResponse:
    """Archive rather than delete.

    A hard delete would cascade away every task, and with them the history that
    velocity, cycle time and the audit trail are built from. Archiving hides the
    project and stops new work without destroying the record.
    """
    project = await load_project(auth, project_id, scope=auth.scope)
    if project.archived_at is not None:
        return MessageResponse(message="Project is already archived.")

    before = audit.snapshot(project, AUDITED_PROJECT_FIELDS)
    await project_service.archive_project(auth.db, project)

    await audit.record(
        auth.db,
        action="project.archived",
        resource_type="project",
        resource_id=project.id,
        organization_id=project.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(project, AUDITED_PROJECT_FIELDS),
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return MessageResponse(message=f"Project {project.key} archived.")


# ---------------------------------------------------------------------------
# Membership
# ---------------------------------------------------------------------------
@router.get(
    "/{project_id}/members", response_model=list[MemberSummary], summary="List project members"
)
async def list_members(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.READ)],
) -> list[MemberSummary]:
    project = await load_project(auth, project_id, scope=auth.scope)
    rows = await project_service.member_summaries(auth.db, project.id)
    return [MemberSummary(**r) for r in rows]


@router.put(
    "/{project_id}/members",
    response_model=list[MemberSummary],
    summary="Replace the project's member list",
)
async def replace_members(
    project_id: uuid.UUID,
    payload: MembershipUpdate,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.MANAGE)],
) -> list[MemberSummary]:
    """Membership is what makes project-scoped permissions concrete.

    Adding someone here is what lets a project-scoped role reach this project's
    tasks at all, which is why the service verifies every id belongs to the same
    organization before writing.
    """
    project = await load_project(auth, project_id, scope=auth.scope)
    before = [m["user_id"] for m in await project_service.member_summaries(auth.db, project.id)]

    resulting = await project_service.set_members(
        auth.db,
        project=project,
        user_ids=payload.user_ids,
        organization_id=project.organization_id,
        actor_id=auth.user.id,
    )

    await audit.record(
        auth.db,
        action="project.members_changed",
        resource_type="project",
        resource_id=project.id,
        organization_id=project.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"member_ids": sorted(str(u) for u in before)},
        after={"member_ids": sorted(str(u) for u in resulting)},
        ip_address=auth.meta.ip_address,
        user_agent=auth.meta.user_agent,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    rows = await project_service.member_summaries(auth.db, project.id)
    return [MemberSummary(**r) for r in rows]


# ---------------------------------------------------------------------------
# Board columns
# ---------------------------------------------------------------------------
@router.get(
    "/{project_id}/states",
    response_model=list[WorkflowStateRead],
    summary="List the project's board columns",
)
async def list_states(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.READ)],
) -> list[WorkflowStateRead]:
    project = await load_project(auth, project_id, scope=auth.scope)
    states = await project_service.get_states(auth.db, project.id)
    return [WorkflowStateRead.model_validate(s) for s in states]


@router.post(
    "/{project_id}/states",
    response_model=WorkflowStateRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a board column",
)
async def create_state(
    project_id: uuid.UUID,
    payload: WorkflowStateCreate,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.MANAGE)],
) -> WorkflowStateRead:
    project = await load_project(auth, project_id, scope=auth.scope)
    slug = _slugify_state(payload.name)

    clash = await auth.db.scalar(
        select(func.count())
        .select_from(WorkflowState)
        .where(WorkflowState.project_id == project.id, WorkflowState.slug == slug)
    )
    if clash:
        raise Conflict("A column with that name already exists.", code="duplicate_state")

    position = payload.position
    if position is None:
        highest = await auth.db.scalar(
            select(func.max(WorkflowState.position)).where(WorkflowState.project_id == project.id)
        )
        position = int(highest or 0) + 1

    state = WorkflowState(
        organization_id=project.organization_id,
        project_id=project.id,
        slug=slug,
        name=payload.name,
        category=payload.category,
        position=position,
        wip_limit=payload.wip_limit,
    )
    if payload.color:
        state.color = payload.color
    auth.db.add(state)

    await audit.record(
        auth.db,
        action="project.state_created",
        resource_type="workflow_state",
        resource_id=state.id,
        organization_id=project.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={"project": project.key, "name": state.name, "category": state.category.value},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    return WorkflowStateRead.model_validate(state)


@router.patch(
    "/{project_id}/states/{state_id}",
    response_model=WorkflowStateRead,
    summary="Rename, recategorise, reorder or WIP-limit a column",
)
async def update_state(
    project_id: uuid.UUID,
    state_id: uuid.UUID,
    payload: WorkflowStateUpdate,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.MANAGE)],
) -> WorkflowStateRead:
    await load_project(auth, project_id, scope=auth.scope)
    state = await load_state(auth, state_id, project_id=project_id)
    before = audit.snapshot(state, ("name", "category", "position", "wip_limit", "color"))

    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        if value is not None:
            setattr(state, field, value)
    if payload.wip_limit == 0:
        state.wip_limit = None

    await audit.record(
        auth.db,
        action="project.state_updated",
        resource_type="workflow_state",
        resource_id=state.id,
        organization_id=state.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(state, ("name", "category", "position", "wip_limit", "color")),
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return WorkflowStateRead.model_validate(state)


@router.delete(
    "/{project_id}/states/{state_id}",
    response_model=MessageResponse,
    summary="Remove a board column",
)
async def delete_state(
    project_id: uuid.UUID,
    state_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.PROJECT, Action.MANAGE)],
) -> MessageResponse:
    project = await load_project(auth, project_id, scope=auth.scope)
    state = await load_state(auth, state_id, project_id=project_id)

    occupied = await auth.db.scalar(
        select(func.count()).select_from(Task).where(Task.state_id == state.id)
    )
    if occupied:
        # The FK is ON DELETE RESTRICT, so this would fail at the database
        # anyway - but as an opaque 409. Say what to do instead.
        raise Conflict(
            f"{occupied} task(s) are still in this column. Move them first.",
            code="state_in_use",
            details={"task_count": occupied},
        )

    remaining = await auth.db.scalar(
        select(func.count())
        .select_from(WorkflowState)
        .where(WorkflowState.project_id == project.id)
    )
    if remaining is not None and remaining <= 1:
        raise Conflict("A project must keep at least one board column.", code="last_state")

    await audit.record(
        auth.db,
        action="project.state_deleted",
        resource_type="workflow_state",
        resource_id=state.id,
        organization_id=state.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"name": state.name, "category": state.category.value},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.db.delete(state)
    await auth.commit()
    return MessageResponse(message=f"Column '{state.name}' removed.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _slugify_state(name: str) -> str:
    import re

    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug[:40] or "column"


async def _detail(auth: Authorized, project: Project) -> ProjectDetail:
    members = await project_service.member_summaries(auth.db, project.id)
    states = await project_service.get_states(auth.db, project.id)
    total, open_count = await project_service.task_counts(auth.db, project.id)

    lead = None
    if project.lead_user_id:
        lead_row = next((m for m in members if m["user_id"] == project.lead_user_id), None)
        if lead_row is None:
            user = await auth.db.get(User, project.lead_user_id)
            if user is not None:
                lead_row = {
                    "user_id": user.id,
                    "full_name": user.full_name,
                    "email": user.email,
                    "job_title": user.job_title,
                    "avatar_url": user.avatar_url,
                    "added_at": None,
                }
        lead = MemberSummary(**lead_row) if lead_row else None

    return ProjectDetail(
        **ProjectRead.model_validate(project).model_dump(),
        members=[MemberSummary(**m) for m in members],
        states=[WorkflowStateRead.model_validate(s) for s in states],
        lead=lead,
        task_count=total,
        open_task_count=open_count,
        is_member=any(m["user_id"] == auth.user.id for m in members),
    )
