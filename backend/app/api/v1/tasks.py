"""Tasks, subtasks, assignment, dependencies, labels and the Kanban board."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated

import structlog
from fastapi import APIRouter, Query, status
from sqlalchemy import func, select

from app.api.deps import Authorized, PaginationDep, require
from app.api.loaders import (
    load_epic,
    load_project,
    load_sprint,
    load_state,
    load_task,
    load_task_for_write,
    scope_of,
    task_query,
)
from app.core.errors import Conflict, NotFound, ValidationError
from app.models.planning import Epic, Sprint
from app.models.project import Project, StateCategory, WorkflowState
from app.models.task import (
    DependencyType,
    Label,
    Task,
    TaskDependency,
    TaskPriority,
    TaskType,
)
from app.permissions.registry import Action, Resource, Scope
from app.schemas.common import ErrorResponse, MessageResponse, Page
from app.schemas.project import WorkflowStateRead
from app.schemas.task import (
    AssigneeSummary,
    AssigneeUpdate,
    BoardColumn,
    BoardResponse,
    DependencyCreate,
    DependencyRead,
    EpicRead,
    LabelAssignment,
    LabelCreate,
    LabelRead,
    SprintRead,
    TaskCreate,
    TaskDependencies,
    TaskDetail,
    TaskMoveRequest,
    TaskRead,
    TaskUpdate,
)
from app.services import audit
from app.services import projects as project_service
from app.services import tasks as task_service

log = structlog.get_logger(__name__)

router = APIRouter(
    tags=["tasks"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
        404: {"model": ErrorResponse, "description": "Not found"},
    },
)

AUDITED_TASK_FIELDS = (
    "title",
    "type",
    "priority",
    "state_id",
    "epic_id",
    "sprint_id",
    "parent_id",
    "story_points",
    "estimate_minutes",
    "start_date",
    "due_date",
)


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------
async def _serialize_tasks(auth: Authorized, tasks: list[Task]) -> list[TaskRead]:
    """Turn task rows into cards, batching every lookup.

    Assignees, labels, subtask counts and blocker counts are each one grouped
    query for the whole page rather than per card. A board with 60 cards would
    otherwise issue 240 round trips - fine locally, ruinous against a Neon
    instance that may be waking from suspend.
    """
    if not tasks:
        return []
    ids = [t.id for t in tasks]

    assignees = await task_service.assignee_summaries(auth.db, ids)
    labels = await task_service.label_summaries(auth.db, ids)
    subtasks = await task_service.subtask_counts(auth.db, ids)
    blockers = await task_service.blocked_counts(auth.db, ids)
    keys = await task_service.project_keys(auth.db, list({t.project_id for t in tasks}))

    # Task.state is lazy="joined", so it is already loaded.
    out: list[TaskRead] = []
    for task in tasks:
        sub_total, sub_done = subtasks.get(task.id, (0, 0))
        blocked = blockers.get(task.id, 0)
        out.append(
            TaskRead(
                id=task.id,
                project_id=task.project_id,
                key=task_service.build_task_key(keys.get(task.project_id, "?"), task.number),
                number=task.number,
                title=task.title,
                type=task.type,
                priority=task.priority,
                state_id=task.state_id,
                state_slug=task.state.slug,
                state_category=task.state.category.value,
                epic_id=task.epic_id,
                sprint_id=task.sprint_id,
                parent_id=task.parent_id,
                reporter_id=task.reporter_id,
                story_points=task.story_points,
                estimate_minutes=task.estimate_minutes,
                start_date=task.start_date,
                due_date=task.due_date,
                position=task.position,
                started_at=task.started_at,
                completed_at=task.completed_at,
                created_at=task.created_at,
                updated_at=task.updated_at,
                assignees=[AssigneeSummary(**a) for a in assignees.get(task.id, [])],
                labels=[LabelRead(**x) for x in labels.get(task.id, [])],
                subtask_count=sub_total,
                done_subtask_count=sub_done,
                blocked_by_count=blocked,
                is_blocked=blocked > 0,
            )
        )
    return out


async def _serialize_detail(auth: Authorized, task: Task) -> TaskDetail:
    [card] = await _serialize_tasks(auth, [task])

    epic = await auth.db.get(Epic, task.epic_id) if task.epic_id else None
    sprint = await auth.db.get(Sprint, task.sprint_id) if task.sprint_id else None

    read_scope = scope_of(auth, Resource.TASK, Action.READ)
    subtask_rows = list(
        await auth.db.scalars(
            task_query(auth, read_scope)
            .where(Task.parent_id == task.id, Task.archived_at.is_(None))
            .order_by(Task.number)
        )
    )

    return TaskDetail(
        **card.model_dump(),
        description=task.description,
        epic=EpicRead.model_validate(epic) if epic else None,
        sprint=SprintRead.model_validate(sprint) if sprint else None,
        subtasks=await _serialize_tasks(auth, subtask_rows),
        dependencies=await _dependencies(auth, task),
        can_edit=await _can_edit(auth, task),
    )


async def _can_edit(auth: Authorized, task: Task) -> bool:
    """Would `PATCH /tasks/{id}` succeed for this caller on this row?

    Answered here so the UI can disable controls instead of surfacing a 403
    after the user has typed something.
    """
    write_scope = scope_of(auth, Resource.TASK, Action.UPDATE)
    if write_scope == Scope.NONE:
        return False
    found = await auth.db.scalar(
        task_query(auth, write_scope).where(Task.id == task.id).with_only_columns(Task.id)
    )
    return found is not None


async def _dependencies(auth: Authorized, task: Task) -> TaskDependencies:
    rows = (
        await auth.db.execute(
            select(TaskDependency, Task, WorkflowState, Project.key)
            .join(
                Task,
                Task.id
                == func.coalesce(
                    func.nullif(TaskDependency.source_task_id, task.id),
                    TaskDependency.target_task_id,
                ),
            )
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .join(Project, Project.id == Task.project_id)
            .where(
                (TaskDependency.source_task_id == task.id)
                | (TaskDependency.target_task_id == task.id)
            )
        )
    ).all()

    result = TaskDependencies()
    for dep, other, state, project_key in rows:
        entry = DependencyRead(
            id=dep.id,
            type=dep.type,
            task_id=other.id,
            task_key=task_service.build_task_key(project_key, other.number),
            task_title=other.title,
            task_state=state.name,
            is_done=state.category == StateCategory.DONE,
        )
        if dep.type != DependencyType.BLOCKS:
            result.related.append(entry)
        elif dep.source_task_id == task.id:
            result.blocks.append(entry)
        else:
            result.blocked_by.append(entry)
    return result


# ---------------------------------------------------------------------------
# Board
# ---------------------------------------------------------------------------
@router.get(
    "/projects/{project_id}/board",
    response_model=BoardResponse,
    summary="The Kanban board: columns and their cards in one request",
)
async def get_board(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.TASK, Action.LIST)],
    sprint_id: Annotated[
        uuid.UUID | None, Query(description="Restrict to one sprint. Omit for all open work.")
    ] = None,
    epic_id: Annotated[uuid.UUID | None, Query()] = None,
    assignee_id: Annotated[uuid.UUID | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    include_subtasks: Annotated[
        bool, Query(description="Subtasks are hidden by default; they render on their parent.")
    ] = False,
) -> BoardResponse:
    project = await load_project(auth, project_id)
    states = await project_service.get_states(auth.db, project.id)

    stmt = task_query(auth, auth.scope).where(
        Task.project_id == project.id, Task.archived_at.is_(None)
    )
    if sprint_id is not None:
        stmt = stmt.where(Task.sprint_id == sprint_id)
    if epic_id is not None:
        stmt = stmt.where(Task.epic_id == epic_id)
    if assignee_id is not None:
        from app.models.task import TaskAssignee

        stmt = stmt.where(
            Task.id.in_(select(TaskAssignee.task_id).where(TaskAssignee.user_id == assignee_id))
        )
    if search:
        stmt = stmt.where(task_service.search_filter(search))
    if not include_subtasks:
        stmt = stmt.where(Task.parent_id.is_(None))

    rows = list(await auth.db.scalars(stmt.order_by(Task.position, Task.number)))
    cards = await _serialize_tasks(auth, rows)

    by_state: dict[uuid.UUID, list[TaskRead]] = {s.id: [] for s in states}
    for card in cards:
        by_state.setdefault(card.state_id, []).append(card)

    columns: list[BoardColumn] = []
    for state in states:
        items = by_state.get(state.id, [])
        # None rather than 0 when nothing in the column is estimated, so the UI
        # can distinguish "no estimates yet" from "estimated at zero".
        scored = [c.story_points for c in items if c.story_points is not None]
        points = sum(scored, Decimal(0)) if scored else None
        columns.append(
            BoardColumn(
                state=WorkflowStateRead.model_validate(state),
                tasks=items,
                task_count=len(items),
                total_points=points,
                over_wip_limit=bool(state.wip_limit and len(items) > state.wip_limit),
            )
        )

    return BoardResponse(
        project_id=project.id,
        sprint_id=sprint_id,
        columns=columns,
        total_tasks=len(cards),
    )


# ---------------------------------------------------------------------------
# Task CRUD
# ---------------------------------------------------------------------------
@router.get("/tasks", response_model=Page[TaskRead], summary="Search tasks across projects")
async def list_tasks(
    pagination: PaginationDep,
    auth: Annotated[Authorized, require(Resource.TASK, Action.LIST)],
    project_id: Annotated[uuid.UUID | None, Query()] = None,
    sprint_id: Annotated[uuid.UUID | None, Query()] = None,
    epic_id: Annotated[uuid.UUID | None, Query()] = None,
    assignee_id: Annotated[uuid.UUID | None, Query()] = None,
    type_filter: Annotated[TaskType | None, Query(alias="type")] = None,
    priority: Annotated[TaskPriority | None, Query()] = None,
    state_category: Annotated[StateCategory | None, Query()] = None,
    backlog_only: Annotated[
        bool, Query(description="Only tasks not attached to any sprint.")
    ] = False,
    search: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[TaskRead]:
    stmt = task_query(auth, auth.scope).where(Task.archived_at.is_(None))

    if project_id is not None:
        await load_project(auth, project_id)
        stmt = stmt.where(Task.project_id == project_id)
    if sprint_id is not None:
        stmt = stmt.where(Task.sprint_id == sprint_id)
    if epic_id is not None:
        stmt = stmt.where(Task.epic_id == epic_id)
    if backlog_only:
        stmt = stmt.where(Task.sprint_id.is_(None))
    if type_filter is not None:
        stmt = stmt.where(Task.type == type_filter)
    if priority is not None:
        stmt = stmt.where(Task.priority == priority)
    if state_category is not None:
        stmt = stmt.where(
            Task.state_id.in_(
                select(WorkflowState.id).where(WorkflowState.category == state_category)
            )
        )
    if assignee_id is not None:
        from app.models.task import TaskAssignee

        stmt = stmt.where(
            Task.id.in_(select(TaskAssignee.task_id).where(TaskAssignee.user_id == assignee_id))
        )
    if search:
        stmt = stmt.where(task_service.search_filter(search))

    total = await auth.db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = list(
        await auth.db.scalars(
            stmt.order_by(Task.updated_at.desc()).limit(pagination.limit).offset(pagination.offset)
        )
    )
    return Page[TaskRead](
        items=await _serialize_tasks(auth, rows),
        total=total or 0,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "/tasks",
    response_model=TaskDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create a task or subtask",
)
async def create_task(
    payload: TaskCreate,
    auth: Annotated[Authorized, require(Resource.TASK, Action.CREATE)],
) -> TaskDetail:
    project = await load_project(auth, payload.project_id)

    state = (
        await load_state(auth, payload.state_id, project_id=project.id)
        if payload.state_id
        else await project_service.default_state(auth.db, project.id)
    )

    epic = await load_epic(auth, payload.epic_id) if payload.epic_id else None
    if epic and epic.project_id != project.id:
        raise ValidationError("That epic belongs to a different project.", code="cross_project")

    sprint = await load_sprint(auth, payload.sprint_id) if payload.sprint_id else None
    if sprint and sprint.project_id != project.id:
        raise ValidationError("That sprint belongs to a different project.", code="cross_project")

    parent = None
    if payload.parent_id:
        parent = await load_task(auth, payload.parent_id)
        if parent.project_id != project.id:
            raise ValidationError(
                "A subtask must live in the same project as its parent.", code="cross_project"
            )
        if parent.parent_id is not None:
            # One level only. Arbitrary nesting makes roll-ups, boards and
            # burndown ambiguous, and every tool that allowed it regrets it.
            raise ValidationError(
                "Subtasks cannot have their own subtasks.", code="nesting_too_deep"
            )

    number = await task_service.next_task_number(auth.db, project.id)
    task = Task(
        organization_id=project.organization_id,
        project_id=project.id,
        number=number,
        title=payload.title,
        description=payload.description,
        type=payload.type,
        priority=payload.priority,
        state_id=state.id,
        epic_id=epic.id if epic else None,
        sprint_id=sprint.id if sprint else None,
        parent_id=parent.id if parent else None,
        reporter_id=auth.user.id,
        story_points=payload.story_points,
        estimate_minutes=payload.estimate_minutes,
        start_date=payload.start_date,
        due_date=payload.due_date,
        position=await task_service.position_for_append(auth.db, state_id=state.id),
    )
    task.state = state
    if state.category != StateCategory.TODO:
        await task_service.apply_state_transition(auth.db, task=task, new_state=state)

    auth.db.add(task)
    await auth.db.flush()

    if payload.assignee_ids:
        await task_service.set_assignees(
            auth.db, task=task, user_ids=payload.assignee_ids, actor_id=auth.user.id
        )
    if payload.label_ids:
        await task_service.set_labels(auth.db, task=task, label_ids=payload.label_ids)

    await audit.record(
        auth.db,
        action="task.created",
        resource_type="task",
        resource_id=task.id,
        organization_id=task.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={
            "key": task_service.build_task_key(project.key, number),
            "title": task.title,
            "type": task.type.value,
            "priority": task.priority.value,
        },
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()

    fresh = await load_task(auth, task.id)
    return await _serialize_detail(auth, fresh)


@router.get("/tasks/{task_id}", response_model=TaskDetail, summary="Read one task")
async def read_task(
    task_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.TASK, Action.READ)],
) -> TaskDetail:
    task = await load_task(auth, task_id, scope=auth.scope)
    return await _serialize_detail(auth, task)


@router.patch("/tasks/{task_id}", response_model=TaskDetail, summary="Update a task")
async def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    auth: Annotated[Authorized, require(Resource.TASK, Action.UPDATE)],
) -> TaskDetail:
    """Partial update.

    Absent fields are untouched; an explicit null clears the field. That is what
    lets `{"sprint_id": null}` move a task to the backlog while `{}` is a no-op.
    """
    task = await load_task_for_write(auth, task_id, action=Action.UPDATE)
    before = audit.snapshot(task, AUDITED_TASK_FIELDS)
    data = payload.model_dump(exclude_unset=True)

    if "state_id" in data and data["state_id"] is not None:
        state = await load_state(auth, data.pop("state_id"), project_id=task.project_id)
        await task_service.apply_state_transition(auth.db, task=task, new_state=state)
        task.position = await task_service.position_for_append(auth.db, state_id=state.id)

    if "epic_id" in data:
        epic_id = data.pop("epic_id")
        if epic_id is not None:
            epic = await load_epic(auth, epic_id)
            if epic.project_id != task.project_id:
                raise ValidationError("That epic belongs to a different project.")
            task.epic_id = epic.id
        else:
            task.epic_id = None

    if "sprint_id" in data:
        sprint_id = data.pop("sprint_id")
        if sprint_id is not None:
            sprint = await load_sprint(auth, sprint_id)
            if sprint.project_id != task.project_id:
                raise ValidationError("That sprint belongs to a different project.")
            task.sprint_id = sprint.id
        else:
            task.sprint_id = None

    if "parent_id" in data:
        parent_id = data.pop("parent_id")
        if parent_id is not None:
            if parent_id == task.id:
                raise ValidationError("A task cannot be its own parent.", code="self_parent")
            parent = await load_task(auth, parent_id)
            if parent.project_id != task.project_id:
                raise ValidationError("A subtask must share its parent's project.")
            if parent.parent_id is not None:
                raise ValidationError(
                    "Subtasks cannot have their own subtasks.", code="nesting_too_deep"
                )
            has_children = await auth.db.scalar(
                select(func.count()).select_from(Task).where(Task.parent_id == task.id)
            )
            if has_children:
                raise ValidationError(
                    "This task has subtasks of its own, so it cannot become a subtask.",
                    code="nesting_too_deep",
                )
            task.parent_id = parent.id
        else:
            task.parent_id = None

    for field, value in data.items():
        setattr(task, field, value)

    if task.start_date and task.due_date and task.due_date < task.start_date:
        raise ValidationError("Due date cannot be before the start date.")

    await audit.record(
        auth.db,
        action="task.updated",
        resource_type="task",
        resource_id=task.id,
        organization_id=task.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(task, AUDITED_TASK_FIELDS),
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
    )
    await auth.commit()

    fresh = await load_task(auth, task.id)
    return await _serialize_detail(auth, fresh)


@router.post(
    "/tasks/{task_id}/move",
    response_model=TaskRead,
    summary="Move a card on the board (drag and drop)",
)
async def move_task(
    task_id: uuid.UUID,
    payload: TaskMoveRequest,
    auth: Annotated[Authorized, require(Resource.TASK, Action.UPDATE)],
) -> TaskRead:
    """Reposition a task, optionally into a different column or sprint.

    The client sends the two neighbours rather than a computed rank, so it never
    has to know how ordering works and a concurrent move by someone else merely
    reorders instead of landing the card in the wrong place.
    """
    task = await load_task_for_write(auth, task_id, action=Action.UPDATE)
    before = audit.snapshot(task, ("state_id", "sprint_id", "position"))

    state = await load_state(auth, payload.state_id, project_id=task.project_id)
    changed_column = state.id != task.state_id
    if changed_column:
        await task_service.apply_state_transition(auth.db, task=task, new_state=state)

    if payload.sprint_id is not None:
        sprint = await load_sprint(auth, payload.sprint_id)
        if sprint.project_id != task.project_id:
            raise ValidationError("That sprint belongs to a different project.")
        task.sprint_id = sprint.id

    if await task_service.column_needs_rebalance(auth.db, state.id):
        await task_service.rebalance_column(auth.db, state.id)

    task.position = await task_service.compute_position(
        auth.db,
        state_id=state.id,
        previous_task_id=payload.previous_task_id,
        next_task_id=payload.next_task_id,
        moving_task_id=task.id,
    )

    await audit.record(
        auth.db,
        action="task.moved",
        resource_type="task",
        resource_id=task.id,
        organization_id=task.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before=before,
        after=audit.snapshot(task, ("state_id", "sprint_id", "position")),
        context={"to_column": state.name} if changed_column else None,
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
    )
    await auth.commit()

    fresh = await load_task(auth, task.id)
    [card] = await _serialize_tasks(auth, [fresh])
    return card


@router.delete("/tasks/{task_id}", response_model=MessageResponse, summary="Archive a task")
async def archive_task(
    task_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.TASK, Action.DELETE)],
) -> MessageResponse:
    task = await load_task_for_write(auth, task_id, action=Action.DELETE)
    if task.archived_at is not None:
        return MessageResponse(message="Task is already archived.")

    from app.core.security import utcnow

    task.archived_at = utcnow()
    await audit.record(
        auth.db,
        action="task.archived",
        resource_type="task",
        resource_id=task.id,
        organization_id=task.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"title": task.title},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()
    return MessageResponse(message="Task archived.")


# ---------------------------------------------------------------------------
# Assignees, labels, dependencies
# ---------------------------------------------------------------------------
@router.put(
    "/tasks/{task_id}/assignees",
    response_model=TaskDetail,
    summary="Replace a task's assignees",
)
async def set_assignees(
    task_id: uuid.UUID,
    payload: AssigneeUpdate,
    auth: Annotated[Authorized, require(Resource.TASK, Action.ASSIGN)],
) -> TaskDetail:
    task = await load_task_for_write(auth, task_id, action=Action.ASSIGN)
    before = [
        str(a["user_id"])
        for a in (await task_service.assignee_summaries(auth.db, [task.id])).get(task.id, [])
    ]

    resolved = await task_service.set_assignees(
        auth.db, task=task, user_ids=payload.user_ids, actor_id=auth.user.id
    )
    await audit.record(
        auth.db,
        action="task.assignees_changed",
        resource_type="task",
        resource_id=task.id,
        organization_id=task.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"assignee_ids": sorted(before)},
        after={"assignee_ids": sorted(str(u) for u in resolved)},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
    )
    await auth.commit()

    fresh = await load_task(auth, task.id)
    return await _serialize_detail(auth, fresh)


@router.put("/tasks/{task_id}/labels", response_model=TaskDetail, summary="Replace a task's labels")
async def set_labels(
    task_id: uuid.UUID,
    payload: LabelAssignment,
    auth: Annotated[Authorized, require(Resource.TASK, Action.UPDATE)],
) -> TaskDetail:
    task = await load_task_for_write(auth, task_id, action=Action.UPDATE)
    await task_service.set_labels(auth.db, task=task, label_ids=payload.label_ids)
    await auth.commit()
    fresh = await load_task(auth, task.id)
    return await _serialize_detail(auth, fresh)


@router.post(
    "/tasks/{task_id}/dependencies",
    response_model=TaskDependencies,
    status_code=status.HTTP_201_CREATED,
    summary="Link this task to another (blocks / relates to / duplicates)",
    responses={409: {"model": ErrorResponse, "description": "Link already exists"}},
)
async def add_dependency(
    task_id: uuid.UUID,
    payload: DependencyCreate,
    auth: Annotated[Authorized, require(Resource.TASK, Action.UPDATE)],
) -> TaskDependencies:
    source = await load_task_for_write(auth, task_id, action=Action.UPDATE)
    target = await load_task(auth, payload.target_task_id)

    await task_service.add_dependency(
        auth.db, source=source, target=target, dep_type=payload.type, actor_id=auth.user.id
    )
    await audit.record(
        auth.db,
        action="task.dependency_added",
        resource_type="task",
        resource_id=source.id,
        organization_id=source.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        after={"type": payload.type.value, "target_task_id": str(target.id)},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()

    fresh = await load_task(auth, source.id)
    return await _dependencies(auth, fresh)


@router.delete(
    "/tasks/{task_id}/dependencies/{dependency_id}",
    response_model=TaskDependencies,
    summary="Remove a link",
)
async def remove_dependency(
    task_id: uuid.UUID,
    dependency_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.TASK, Action.UPDATE)],
) -> TaskDependencies:
    task = await load_task_for_write(auth, task_id, action=Action.UPDATE)
    dep = await auth.db.get(TaskDependency, dependency_id)
    if dep is None or task.id not in (dep.source_task_id, dep.target_task_id):
        raise NotFound("Link not found on this task.")
    if dep.organization_id != task.organization_id:  # pragma: no cover - RLS also blocks this
        raise NotFound("Link not found on this task.")

    await auth.db.delete(dep)
    await audit.record(
        auth.db,
        action="task.dependency_removed",
        resource_type="task",
        resource_id=task.id,
        organization_id=task.organization_id,
        actor_user_id=auth.user.id,
        actor_email=auth.user.email,
        before={"type": dep.type.value, "dependency_id": str(dep.id)},
        ip_address=auth.meta.ip_address,
        request_id=auth.meta.request_id,
        only_changes=False,
    )
    await auth.commit()

    fresh = await load_task(auth, task.id)
    return await _dependencies(auth, fresh)


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------
@router.get(
    "/projects/{project_id}/labels", response_model=list[LabelRead], summary="List project labels"
)
async def list_labels(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.TASK, Action.LIST)],
) -> list[LabelRead]:
    project = await load_project(auth, project_id)
    rows = await auth.db.scalars(
        select(Label).where(Label.project_id == project.id).order_by(Label.name)
    )
    return [LabelRead.model_validate(r) for r in rows]


@router.post(
    "/projects/{project_id}/labels",
    response_model=LabelRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a label",
)
async def create_label(
    project_id: uuid.UUID,
    payload: LabelCreate,
    auth: Annotated[Authorized, require(Resource.TASK, Action.CREATE)],
) -> LabelRead:
    project = await load_project(auth, project_id)
    clash = await auth.db.scalar(
        select(func.count())
        .select_from(Label)
        .where(Label.project_id == project.id, func.lower(Label.name) == payload.name.lower())
    )
    if clash:
        raise Conflict("A label with that name already exists.", code="duplicate_label")

    label = Label(organization_id=project.organization_id, project_id=project.id, name=payload.name)
    if payload.color:
        label.color = payload.color
    auth.db.add(label)
    await auth.commit()
    return LabelRead.model_validate(label)


@router.delete(
    "/projects/{project_id}/labels/{label_id}",
    response_model=MessageResponse,
    summary="Delete a label",
)
async def delete_label(
    project_id: uuid.UUID,
    label_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.TASK, Action.DELETE)],
) -> MessageResponse:
    project = await load_project(auth, project_id)
    label = await auth.db.get(Label, label_id)
    if label is None or label.project_id != project.id:
        raise NotFound("Label not found on this project.")
    await auth.db.delete(label)
    await auth.commit()
    return MessageResponse(message=f"Label '{label.name}' deleted.")
