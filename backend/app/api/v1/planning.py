"""Epics and sprints.

Both hang off a project and are two independent ways of organising the same
tasks: an epic groups scope, a sprint groups time.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Query, status
from sqlalchemy import func, select, update

from app.api.deps import Authorized, require
from app.api.loaders import load_epic, load_project, load_sprint
from app.core.errors import Conflict, ValidationError
from app.core.security import utcnow
from app.models.planning import Epic, EpicStatus, Sprint, SprintStatus
from app.models.project import StateCategory, WorkflowState
from app.models.task import Task
from app.permissions.registry import Action, Resource
from app.schemas.common import ErrorResponse, MessageResponse
from app.schemas.task import (
    EpicCreate,
    EpicProgress,
    EpicRead,
    EpicUpdate,
    SprintCompleteRequest,
    SprintCreate,
    SprintRead,
    SprintStats,
    SprintUpdate,
)
from app.services import audit
from app.services import tasks as task_service

log = structlog.get_logger(__name__)

router = APIRouter(
    tags=["planning"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
        404: {"model": ErrorResponse, "description": "Not found"},
    },
)


# ---------------------------------------------------------------------------
# Epics
# ---------------------------------------------------------------------------
@router.get(
    "/projects/{project_id}/epics",
    response_model=list[EpicProgress],
    summary="List a project's epics with roll-up progress",
)
async def list_epics(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.EPIC, Action.LIST)],
) -> list[EpicProgress]:
    project = await load_project(auth, project_id)
    epics = list(
        await auth.db.scalars(
            select(Epic)
            .where(Epic.project_id == project.id)
            .order_by(Epic.position, Epic.created_at)
        )
    )
    if not epics:
        return []

    # One grouped query for every epic's roll-up rather than N queries. On a
    # sleeping free-tier database the difference between 1 and N round trips is
    # the difference between a snappy page and a visible stall.
    rows = (
        await auth.db.execute(
            select(
                Task.epic_id,
                func.count(Task.id),
                func.count(Task.id).filter(WorkflowState.category == StateCategory.DONE),
                func.sum(Task.story_points),
                func.sum(Task.story_points).filter(WorkflowState.category == StateCategory.DONE),
            )
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(Task.epic_id.in_([e.id for e in epics]), Task.archived_at.is_(None))
            .group_by(Task.epic_id)
        )
    ).all()
    stats = {r[0]: r for r in rows}

    out: list[EpicProgress] = []
    for epic in epics:
        row = stats.get(epic.id)
        out.append(
            EpicProgress(
                **EpicRead.model_validate(epic).model_dump(),
                task_count=int(row[1]) if row else 0,
                done_task_count=int(row[2]) if row else 0,
                total_points=row[3] if row else None,
                done_points=row[4] if row else None,
            )
        )
    return out


@router.post(
    "/projects/{project_id}/epics",
    response_model=EpicRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an epic",
)
async def create_epic(
    project_id: uuid.UUID,
    payload: EpicCreate,
    auth: Annotated[Authorized, require(Resource.EPIC, Action.CREATE)],
) -> EpicRead:
    project = await load_project(auth, project_id)

    count = await auth.db.scalar(
        select(func.count()).select_from(Epic).where(Epic.project_id == project.id)
    )
    epic = Epic(
        organization_id=project.organization_id,
        project_id=project.id,
        key=f"{project.key}-E{int(count or 0) + 1}",
        name=payload.name,
        description=payload.description,
        status=payload.status,
        start_date=payload.start_date,
        target_date=payload.target_date,
        owner_user_id=payload.owner_user_id,
        position=int(count or 0),
    )
    if payload.color:
        epic.color = payload.color
    auth.db.add(epic)
    await auth.db.flush()

    await audit.record(
        auth.db,
        action="epic.created",
        resource_type="epic",
        resource_id=epic.id,
        organization_id=epic.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={"key": epic.key, "name": epic.name, "project": project.key},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    return EpicRead.model_validate(epic)


@router.patch("/epics/{epic_id}", response_model=EpicRead, summary="Update an epic")
async def update_epic(
    epic_id: uuid.UUID,
    payload: EpicUpdate,
    auth: Annotated[Authorized, require(Resource.EPIC, Action.UPDATE)],
) -> EpicRead:
    epic = await load_epic(auth, epic_id, scope=auth.scope)
    fields = ("name", "description", "status", "color", "start_date", "target_date", "position")
    before = audit.snapshot(epic, fields)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(epic, field, value)

    await audit.record(
        auth.db,
        action="epic.updated",
        resource_type="epic",
        resource_id=epic.id,
        organization_id=epic.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(epic, fields),
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return EpicRead.model_validate(epic)


@router.delete("/epics/{epic_id}", response_model=MessageResponse, summary="Delete an epic")
async def delete_epic(
    epic_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.EPIC, Action.DELETE)],
) -> MessageResponse:
    """Deleting an epic ungroups its tasks; it never deletes them.

    ``tasks.epic_id`` is ON DELETE SET NULL precisely so that removing a
    planning artefact cannot destroy delivery work.
    """
    epic = await load_epic(auth, epic_id, scope=auth.scope)
    affected = await auth.db.scalar(
        select(func.count()).select_from(Task).where(Task.epic_id == epic.id)
    )

    await audit.record(
        auth.db,
        action="epic.deleted",
        resource_type="epic",
        resource_id=epic.id,
        organization_id=epic.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"key": epic.key, "name": epic.name},
        context={"tasks_ungrouped": int(affected or 0)},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.db.delete(epic)
    await auth.commit()
    return MessageResponse(
        message=f"Epic {epic.key} deleted. {int(affected or 0)} task(s) are now ungrouped."
    )


# ---------------------------------------------------------------------------
# Sprints
# ---------------------------------------------------------------------------
@router.get(
    "/projects/{project_id}/sprints",
    response_model=list[SprintStats],
    summary="List a project's sprints",
)
async def list_sprints(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.SPRINT, Action.LIST)],
    status_filter: Annotated[SprintStatus | None, Query(alias="status")] = None,
) -> list[SprintStats]:
    project = await load_project(auth, project_id)
    stmt = select(Sprint).where(Sprint.project_id == project.id)
    if status_filter:
        stmt = stmt.where(Sprint.status == status_filter)

    sprints = list(
        await auth.db.scalars(
            stmt.order_by(Sprint.start_date.desc().nullslast(), Sprint.created_at.desc())
        )
    )
    if not sprints:
        return []

    rows = (
        await auth.db.execute(
            select(
                Task.sprint_id,
                func.count(Task.id),
                func.count(Task.id).filter(WorkflowState.category == StateCategory.DONE),
                func.sum(Task.story_points),
                func.sum(Task.story_points).filter(WorkflowState.category == StateCategory.DONE),
            )
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(Task.sprint_id.in_([s.id for s in sprints]), Task.archived_at.is_(None))
            .group_by(Task.sprint_id)
        )
    ).all()
    stats = {r[0]: r for r in rows}

    return [
        SprintStats(
            **SprintRead.model_validate(s).model_dump(),
            task_count=int(stats[s.id][1]) if s.id in stats else 0,
            done_task_count=int(stats[s.id][2]) if s.id in stats else 0,
            total_points=stats[s.id][3] if s.id in stats else None,
            done_points=stats[s.id][4] if s.id in stats else None,
        )
        for s in sprints
    ]


@router.post(
    "/projects/{project_id}/sprints",
    response_model=SprintRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a sprint",
)
async def create_sprint(
    project_id: uuid.UUID,
    payload: SprintCreate,
    auth: Annotated[Authorized, require(Resource.SPRINT, Action.CREATE)],
) -> SprintRead:
    project = await load_project(auth, project_id)
    sprint = Sprint(
        organization_id=project.organization_id,
        project_id=project.id,
        name=payload.name,
        goal=payload.goal,
        start_date=payload.start_date,
        end_date=payload.end_date,
    )
    auth.db.add(sprint)
    await auth.db.flush()

    await audit.record(
        auth.db,
        action="sprint.created",
        resource_type="sprint",
        resource_id=sprint.id,
        organization_id=sprint.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={"name": sprint.name, "project": project.key},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    return SprintRead.model_validate(sprint)


@router.patch("/sprints/{sprint_id}", response_model=SprintRead, summary="Update a sprint")
async def update_sprint(
    sprint_id: uuid.UUID,
    payload: SprintUpdate,
    auth: Annotated[Authorized, require(Resource.SPRINT, Action.UPDATE)],
) -> SprintRead:
    sprint = await load_sprint(auth, sprint_id, scope=auth.scope)
    fields = ("name", "goal", "status", "start_date", "end_date")
    before = audit.snapshot(sprint, fields)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(sprint, field, value)
    if sprint.start_date and sprint.end_date and sprint.end_date < sprint.start_date:
        raise ValidationError("End date cannot be before the start date.")

    await audit.record(
        auth.db,
        action="sprint.updated",
        resource_type="sprint",
        resource_id=sprint.id,
        organization_id=sprint.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(sprint, fields),
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
    )
    await auth.commit()
    return SprintRead.model_validate(sprint)


@router.post("/sprints/{sprint_id}/start", response_model=SprintRead, summary="Start a sprint")
async def start_sprint(
    sprint_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.SPRINT, Action.MANAGE)],
) -> SprintRead:
    """Begin a sprint and snapshot its commitment.

    ``committed_points`` is captured now so the burndown has a fixed baseline.
    Without it, adding scope mid-sprint would move the ideal line and the chart
    would always look on track.
    """
    sprint = await load_sprint(auth, sprint_id, scope=auth.scope)
    if sprint.status == SprintStatus.ACTIVE:
        return SprintRead.model_validate(sprint)
    if sprint.status == SprintStatus.COMPLETED:
        raise Conflict("This sprint has already been completed.", code="sprint_completed")

    active = await auth.db.scalar(
        select(Sprint).where(
            Sprint.project_id == sprint.project_id, Sprint.status == SprintStatus.ACTIVE
        )
    )
    if active is not None:
        raise Conflict(
            f"'{active.name}' is already running. Complete it before starting another.",
            code="sprint_already_active",
            details={"active_sprint_id": str(active.id)},
        )

    count, _done, points, _done_points = await task_service.points_summary(
        auth.db, where=Task.sprint_id == sprint.id
    )
    sprint.status = SprintStatus.ACTIVE
    sprint.started_at = utcnow()
    sprint.committed_task_count = count
    sprint.committed_points = int(points) if points is not None else 0
    if sprint.start_date is None:
        sprint.start_date = sprint.started_at.date()

    await audit.record(
        auth.db,
        action="sprint.started",
        resource_type="sprint",
        resource_id=sprint.id,
        organization_id=sprint.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={
            "status": sprint.status.value,
            "committed_points": sprint.committed_points,
            "committed_task_count": sprint.committed_task_count,
        },
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    log.info("sprint_started", sprint=sprint.name, committed_points=sprint.committed_points)
    return SprintRead.model_validate(sprint)


@router.post(
    "/sprints/{sprint_id}/complete", response_model=SprintRead, summary="Complete a sprint"
)
async def complete_sprint(
    sprint_id: uuid.UUID,
    payload: SprintCompleteRequest,
    auth: Annotated[Authorized, require(Resource.SPRINT, Action.MANAGE)],
) -> SprintRead:
    """Close a sprint and rehome whatever did not finish.

    Unfinished work moves to a named sprint or back to the backlog. Leaving it
    attached to a completed sprint would corrupt velocity, which is measured as
    points *completed* per sprint.
    """
    sprint = await load_sprint(auth, sprint_id, scope=auth.scope)
    if sprint.status == SprintStatus.COMPLETED:
        raise Conflict("This sprint is already completed.", code="sprint_completed")

    target_id: uuid.UUID | None = None
    if payload.move_unfinished_to_sprint_id:
        target = await load_sprint(auth, payload.move_unfinished_to_sprint_id, scope=auth.scope)
        if target.project_id != sprint.project_id:
            raise ValidationError(
                "The destination sprint belongs to a different project.",
                code="cross_project_sprint",
            )
        if target.id == sprint.id:
            raise ValidationError(
                "Unfinished work cannot be moved into the sprint being completed.",
                code="invalid_destination",
            )
        target_id = target.id

    unfinished_ids = list(
        await auth.db.scalars(
            select(Task.id)
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(
                Task.sprint_id == sprint.id,
                Task.archived_at.is_(None),
                WorkflowState.category != StateCategory.DONE,
            )
        )
    )
    if unfinished_ids:
        await auth.db.execute(
            update(Task).where(Task.id.in_(unfinished_ids)).values(sprint_id=target_id)
        )

    done_count, _, done_points = await _completed_summary(auth, sprint.id)

    sprint.status = SprintStatus.COMPLETED
    sprint.completed_at = utcnow()
    if sprint.end_date is None:
        sprint.end_date = sprint.completed_at.date()

    await audit.record(
        auth.db,
        action="sprint.completed",
        resource_type="sprint",
        resource_id=sprint.id,
        organization_id=sprint.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={"status": sprint.status.value},
        context={
            "completed_tasks": done_count,
            "completed_points": float(done_points) if done_points is not None else 0,
            "carried_over": len(unfinished_ids),
            "carried_to": str(target_id) if target_id else "backlog",
        },
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    log.info(
        "sprint_completed",
        sprint=sprint.name,
        completed=done_count,
        carried_over=len(unfinished_ids),
    )
    return SprintRead.model_validate(sprint)


@router.delete("/sprints/{sprint_id}", response_model=MessageResponse, summary="Delete a sprint")
async def delete_sprint(
    sprint_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.SPRINT, Action.DELETE)],
) -> MessageResponse:
    sprint = await load_sprint(auth, sprint_id, scope=auth.scope)
    if sprint.status == SprintStatus.ACTIVE:
        raise Conflict(
            "Complete the sprint before deleting it, so its tasks are rehomed deliberately.",
            code="sprint_active",
        )

    affected = await auth.db.scalar(
        select(func.count()).select_from(Task).where(Task.sprint_id == sprint.id)
    )
    await audit.record(
        auth.db,
        action="sprint.deleted",
        resource_type="sprint",
        resource_id=sprint.id,
        organization_id=sprint.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"name": sprint.name, "status": sprint.status.value},
        context={"tasks_returned_to_backlog": int(affected or 0)},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    # tasks.sprint_id is ON DELETE SET NULL, so the work returns to the backlog.
    await auth.db.delete(sprint)
    await auth.commit()
    return MessageResponse(
        message=f"Sprint deleted. {int(affected or 0)} task(s) returned to the backlog."
    )


async def _completed_summary(auth: Authorized, sprint_id: uuid.UUID):
    row = (
        await auth.db.execute(
            select(
                func.count(Task.id).filter(WorkflowState.category == StateCategory.DONE),
                func.count(Task.id),
                func.sum(Task.story_points).filter(WorkflowState.category == StateCategory.DONE),
            )
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(Task.sprint_id == sprint_id, Task.archived_at.is_(None))
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0), row[2]


# EpicStatus is referenced by the schemas; re-exported so the router module is a
# single import point for planning concerns.
__all__ = ["router", "EpicStatus"]
