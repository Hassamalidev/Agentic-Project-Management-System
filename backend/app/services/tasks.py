"""Task creation, board ranking, state transitions and dependency integrity."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from uuid import UUID

import structlog
from sqlalchemy import Select, func, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import Conflict, NotFound, ValidationError
from app.core.security import utcnow
from app.models.project import Project, StateCategory, WorkflowState
from app.models.task import (
    DependencyType,
    Label,
    Task,
    TaskAssignee,
    TaskDependency,
    TaskLabel,
)
from app.models.user import User, UserStatus

log = structlog.get_logger(__name__)

# New cards land this far apart, leaving room for midpoint insertions between
# any two neighbours without immediately exhausting float precision.
POSITION_STEP = 1024.0
# Below this gap a midpoint would start losing precision, so the column is
# renumbered instead. In practice this needs ~50 consecutive splits in one gap.
MIN_POSITION_GAP = 1e-6


async def next_task_number(session: AsyncSession, project_id: UUID) -> int:
    """Atomically allocate the next task number for a project.

    `UPDATE ... RETURNING` on the project row is a single statement, so two
    concurrent creates serialise on the row lock and cannot produce the same
    key. Reading a MAX() and adding one would race.
    """
    number = await session.scalar(
        update(Project)
        .where(Project.id == project_id)
        .values(task_counter=Project.task_counter + 1)
        .returning(Project.task_counter)
    )
    if number is None:  # pragma: no cover - project existence is checked earlier
        raise NotFound("Project not found.")
    return int(number)


async def position_for_append(session: AsyncSession, *, state_id: UUID) -> float:
    highest = await session.scalar(
        select(func.max(Task.position)).where(Task.state_id == state_id, Task.archived_at.is_(None))
    )
    return float(highest or 0.0) + POSITION_STEP


async def compute_position(
    session: AsyncSession,
    *,
    state_id: UUID,
    previous_task_id: UUID | None,
    next_task_id: UUID | None,
    moving_task_id: UUID | None = None,
) -> float:
    """Rank a card between its two neighbours in a column.

    `previous_task_id` is the card immediately **above** the drop point and
    `next_task_id` the one immediately **below**; either may be None for the top
    or bottom of the column. The names are spelled this way deliberately -
    "before"/"after" read in opposite directions depending on whether you are
    thinking about list order or visual position, and getting it backwards
    silently inverts the board.
    """
    previous_pos: float | None = None
    next_pos: float | None = None

    if previous_task_id:
        above = await session.get(Task, previous_task_id)
        if above is not None and above.state_id == state_id:
            previous_pos = float(above.position)
    if next_task_id:
        below = await session.get(Task, next_task_id)
        if below is not None and below.state_id == state_id:
            next_pos = float(below.position)

    if previous_pos is None and next_pos is None:
        # Empty column, or neither neighbour resolved: append.
        return await position_for_append(session, state_id=state_id)

    if previous_pos is None:
        # Dropped at the very top. Sit above whatever is currently lowest, so a
        # stale next_task_id from a concurrent move still lands at the top.
        lowest = await session.scalar(
            select(func.min(Task.position)).where(
                Task.state_id == state_id,
                Task.archived_at.is_(None),
                Task.id != moving_task_id if moving_task_id else true(),
            )
        )
        floor = float(lowest) if lowest is not None else next_pos
        return min(floor, next_pos) - POSITION_STEP

    if next_pos is None:
        return previous_pos + POSITION_STEP

    if previous_pos > next_pos:
        # The client's idea of the order disagrees with ours (someone else moved
        # a card first). Use the pair as an interval regardless.
        previous_pos, next_pos = next_pos, previous_pos
    return (previous_pos + next_pos) / 2.0


async def rebalance_column(session: AsyncSession, state_id: UUID) -> None:
    """Renumber a column onto clean multiples of the step.

    Only runs when consecutive midpoint insertions have squeezed the gap below
    float resolution, rare, but a board that hits it would otherwise start
    silently mis-ordering cards.
    """
    tasks = list(
        await session.scalars(
            select(Task)
            .where(Task.state_id == state_id, Task.archived_at.is_(None))
            .order_by(Task.position, Task.number)
        )
    )
    for index, task in enumerate(tasks, start=1):
        task.position = index * POSITION_STEP
    await session.flush()
    log.info("board_column_rebalanced", state_id=str(state_id), tasks=len(tasks))


async def column_needs_rebalance(session: AsyncSession, state_id: UUID) -> bool:
    rows = list(
        await session.scalars(
            select(Task.position)
            .where(Task.state_id == state_id, Task.archived_at.is_(None))
            .order_by(Task.position)
        )
    )
    return any((b - a) < MIN_POSITION_GAP for a, b in zip(rows, rows[1:], strict=False))


async def apply_state_transition(
    session: AsyncSession, *, task: Task, new_state: WorkflowState
) -> None:
    """Move a task to a column and maintain the timestamps reports depend on.

    `started_at` and `completed_at` are derived here rather than inferred later
    from the column, because column names and categories change over time while
    history should not.
    """
    previous = task.state
    task.state_id = new_state.id
    task.state = new_state
    now = utcnow()

    if new_state.category == StateCategory.DONE:
        if task.completed_at is None:
            task.completed_at = now
        # A task dragged straight from To Do to Done never "started"; record the
        # same instant so cycle time is zero rather than null.
        if task.started_at is None:
            task.started_at = now
    else:
        # Moved back out of Done: it is not finished any more.
        task.completed_at = None
        if new_state.category == StateCategory.IN_PROGRESS and task.started_at is None:
            task.started_at = now

    if previous is not None and previous.id != new_state.id:
        log.info(
            "task_state_changed",
            task_id=str(task.id),
            from_state=previous.slug,
            to_state=new_state.slug,
        )


async def resolve_assignees(
    session: AsyncSession, *, user_ids: list[UUID], organization_id: UUID, project_id: UUID
) -> list[UUID]:
    """Validate assignees are active users in this organization.

    Project membership is *not* required: teams routinely assign a specialist
    who is not formally on the project. Organization membership is required,
    because assigning across tenants would be a boundary violation.
    """
    if not user_ids:
        return []
    unique = list(dict.fromkeys(user_ids))
    valid = set(
        (
            await session.scalars(
                select(User.id).where(
                    User.id.in_(unique),
                    User.organization_id == organization_id,
                    User.status != UserStatus.DEACTIVATED,
                )
            )
        ).all()
    )
    if invalid := [u for u in unique if u not in valid]:
        raise ValidationError(
            "Some assignees are not active members of this organization.",
            code="invalid_assignee",
            details={"invalid_user_ids": [str(u) for u in invalid]},
        )
    return [u for u in unique if u in valid]


async def set_assignees(
    session: AsyncSession, *, task: Task, user_ids: list[UUID], actor_id: UUID
) -> list[UUID]:
    resolved = await resolve_assignees(
        session,
        user_ids=user_ids,
        organization_id=task.organization_id,
        project_id=task.project_id,
    )
    existing = set(
        (
            await session.scalars(
                select(TaskAssignee.user_id).where(TaskAssignee.task_id == task.id)
            )
        ).all()
    )
    wanted = set(resolved)

    for user_id in existing - wanted:
        row = await session.get(TaskAssignee, {"task_id": task.id, "user_id": user_id})
        if row is not None:
            await session.delete(row)
    for user_id in wanted - existing:
        session.add(
            TaskAssignee(
                task_id=task.id,
                user_id=user_id,
                organization_id=task.organization_id,
                assigned_by_user_id=actor_id,
            )
        )
    await session.flush()
    return resolved


async def set_labels(session: AsyncSession, *, task: Task, label_ids: list[UUID]) -> list[UUID]:
    if label_ids:
        valid = set(
            (
                await session.scalars(
                    select(Label.id).where(
                        Label.id.in_(label_ids), Label.project_id == task.project_id
                    )
                )
            ).all()
        )
        if invalid := [x for x in label_ids if x not in valid]:
            raise ValidationError(
                "Some labels do not belong to this project.",
                code="invalid_label",
                details={"invalid_label_ids": [str(x) for x in invalid]},
            )
    wanted = set(label_ids)

    existing = set(
        (
            await session.scalars(select(TaskLabel.label_id).where(TaskLabel.task_id == task.id))
        ).all()
    )
    for label_id in existing - wanted:
        row = await session.get(TaskLabel, {"task_id": task.id, "label_id": label_id})
        if row is not None:
            await session.delete(row)
    for label_id in wanted - existing:
        session.add(
            TaskLabel(task_id=task.id, label_id=label_id, organization_id=task.organization_id)
        )
    await session.flush()
    return sorted(wanted, key=str)


# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------
async def would_create_cycle(
    session: AsyncSession, *, source_id: UUID, target_id: UUID
) -> list[UUID] | None:
    """Detect whether adding "source blocks target" closes a loop.

    Walks the existing blocks-graph forward from `target`; if it can reach
    `source`, the new link would complete a cycle. Without this check,
    A blocks B blocks C blocks A is accepted happily and then nothing in that
    chain can ever start, with no way for the UI to explain why.

    Breadth-first rather than a recursive CTE: the graph is small (dependencies
    within a project), and tracking parents lets the error name the actual cycle
    instead of just refusing. Returns the path source -> ... -> source, or None.
    """
    if source_id == target_id:
        return [source_id, source_id]

    parents: dict[UUID, UUID] = {}
    frontier: list[UUID] = [target_id]
    seen: set[UUID] = {target_id}

    while frontier:
        edges = (
            await session.execute(
                select(TaskDependency.source_task_id, TaskDependency.target_task_id).where(
                    TaskDependency.source_task_id.in_(frontier),
                    TaskDependency.type == DependencyType.BLOCKS,
                )
            )
        ).all()

        next_frontier: list[UUID] = []
        for parent, child in edges:
            if child in seen:
                continue
            parents[child] = parent
            if child == source_id:
                # Reconstruct target -> ... -> source, then close the loop.
                path = [child]
                cursor = child
                while cursor in parents:
                    cursor = parents[cursor]
                    path.append(cursor)
                path.reverse()
                return [source_id, *path]
            seen.add(child)
            next_frontier.append(child)

        frontier = next_frontier
    return None


async def add_dependency(
    session: AsyncSession,
    *,
    source: Task,
    target: Task,
    dep_type: DependencyType,
    actor_id: UUID,
) -> TaskDependency:
    if source.id == target.id:
        raise ValidationError("A task cannot depend on itself.", code="self_dependency")
    if source.organization_id != target.organization_id:
        raise ValidationError("Tasks belong to different organizations.", code="cross_tenant")

    existing = await session.scalar(
        select(TaskDependency).where(
            TaskDependency.source_task_id == source.id,
            TaskDependency.target_task_id == target.id,
            TaskDependency.type == dep_type,
        )
    )
    if existing is not None:
        raise Conflict("That link already exists.", code="duplicate_dependency")

    if dep_type == DependencyType.BLOCKS:
        if cycle := await would_create_cycle(session, source_id=source.id, target_id=target.id):
            raise ValidationError(
                "That link would create a circular dependency, leaving every task "
                "in the loop permanently blocked.",
                code="dependency_cycle",
                details={"cycle_task_ids": [str(t) for t in cycle]},
            )

    row = TaskDependency(
        organization_id=source.organization_id,
        source_task_id=source.id,
        target_task_id=target.id,
        type=dep_type,
        created_by_user_id=actor_id,
    )
    session.add(row)
    await session.flush()
    return row


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------
def task_query() -> Select:
    """Base SELECT with the relationships every card render needs eagerly loaded."""
    return select(Task).options(
        selectinload(Task.assignees),
        selectinload(Task.labels).selectinload(TaskLabel.label),
    )


async def blocked_counts(session: AsyncSession, task_ids: list[UUID]) -> dict[UUID, int]:
    """How many *unfinished* tasks block each of these.

    A dependency on something already done is not a blocker, so the join filters
    on state category rather than counting raw links, since otherwise every finished
    prerequisite would keep showing a card as blocked forever.
    """
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(TaskDependency.target_task_id, func.count(TaskDependency.id))
            .join(Task, Task.id == TaskDependency.source_task_id)
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(
                TaskDependency.target_task_id.in_(task_ids),
                TaskDependency.type == DependencyType.BLOCKS,
                WorkflowState.category != StateCategory.DONE,
                Task.archived_at.is_(None),
            )
            .group_by(TaskDependency.target_task_id)
        )
    ).all()
    return {r[0]: int(r[1]) for r in rows}


async def subtask_counts(
    session: AsyncSession, parent_ids: list[UUID]
) -> dict[UUID, tuple[int, int]]:
    """(total, done) subtask counts, one grouped query for the whole board."""
    if not parent_ids:
        return {}
    rows = (
        await session.execute(
            select(
                Task.parent_id,
                func.count(Task.id),
                func.count(Task.id).filter(WorkflowState.category == StateCategory.DONE),
            )
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(Task.parent_id.in_(parent_ids), Task.archived_at.is_(None))
            .group_by(Task.parent_id)
        )
    ).all()
    return {r[0]: (int(r[1]), int(r[2])) for r in rows}


async def assignee_summaries(session: AsyncSession, task_ids: list[UUID]) -> dict[UUID, list[dict]]:
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(TaskAssignee.task_id, User.id, User.full_name, User.email, User.avatar_url)
            .join(User, User.id == TaskAssignee.user_id)
            .where(TaskAssignee.task_id.in_(task_ids))
            .order_by(User.full_name)
        )
    ).all()
    out: dict[UUID, list[dict]] = defaultdict(list)
    for task_id, user_id, full_name, email, avatar in rows:
        out[task_id].append(
            {"user_id": user_id, "full_name": full_name, "email": email, "avatar_url": avatar}
        )
    return out


async def label_summaries(session: AsyncSession, task_ids: list[UUID]) -> dict[UUID, list[dict]]:
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(TaskLabel.task_id, Label.id, Label.project_id, Label.name, Label.color)
            .join(Label, Label.id == TaskLabel.label_id)
            .where(TaskLabel.task_id.in_(task_ids))
            .order_by(Label.name)
        )
    ).all()
    out: dict[UUID, list[dict]] = defaultdict(list)
    for task_id, label_id, project_id, name, color in rows:
        out[task_id].append(
            {"id": label_id, "project_id": project_id, "name": name, "color": color}
        )
    return out


async def points_summary(
    session: AsyncSession, *, where
) -> tuple[int, int, Decimal | None, Decimal | None]:
    """(task_count, done_count, total_points, done_points) for a filtered set."""
    row = (
        await session.execute(
            select(
                func.count(Task.id),
                func.count(Task.id).filter(WorkflowState.category == StateCategory.DONE),
                func.sum(Task.story_points),
                func.sum(Task.story_points).filter(WorkflowState.category == StateCategory.DONE),
            )
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(where, Task.archived_at.is_(None))
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0), row[2], row[3]


def build_task_key(project_key: str, number: int) -> str:
    return f"{project_key}-{number}"


async def project_keys(session: AsyncSession, project_ids: list[UUID]) -> dict[UUID, str]:
    if not project_ids:
        return {}
    rows = (
        await session.execute(select(Project.id, Project.key).where(Project.id.in_(project_ids)))
    ).all()
    return {r[0]: r[1] for r in rows}


def search_filter(term: str):
    """Match a task by title or by its numeric key ("PAY-42" or just "42")."""
    like = f"%{term.strip()}%"
    conditions = [Task.title.ilike(like)]
    digits = "".join(ch for ch in term if ch.isdigit())
    if digits:
        conditions.append(Task.number == int(digits))
    return or_(*conditions)
