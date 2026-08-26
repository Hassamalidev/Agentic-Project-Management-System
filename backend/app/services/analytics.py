"""The aggregate queries behind the project insights charts.

Two rules shape every function here.

**One grouped query per chart, never a loop.** A chart is a summary; computing it
by fetching rows and counting them in Python would ship the whole project over
the wire to produce twelve numbers. Every breakdown below is a single
``GROUP BY`` that returns at most a few dozen rows.

**The caller's scope is the caller's scope.** Each function takes a ``where``
predicate built from the same :mod:`app.permissions.scoping` filter the board
uses, so an insights page can never total up work its reader is not allowed to
list. The aggregate is exactly the aggregate of the rows they can already see.

Subtasks are excluded throughout (the predicate the router builds pins
``parent_id IS NULL``), matching the board: a subtask is a checklist item on its
parent, and counting both would inflate every total.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.planning import Epic, Sprint, SprintStatus
from app.models.project import StateCategory, WorkflowState
from app.models.task import (
    DependencyType,
    Task,
    TaskAssignee,
    TaskDependency,
    TaskPriority,
    TaskType,
)
from app.models.user import User

#: How far back the trend, activity and cycle-time windows look.
TREND_WEEKS = 12
ACTIVITY_DAYS = 91  # 13 columns of 7, so the heatmap grid comes out square-ish
CYCLE_WINDOW_DAYS = 90
#: A due date inside this many days counts as "due soon" rather than merely open.
DUE_SOON_DAYS = 7

_DONE = WorkflowState.category == StateCategory.DONE
_NOT_DONE = WorkflowState.category != StateCategory.DONE

CATEGORY_LABEL: dict[StateCategory, str] = {
    StateCategory.TODO: "To do",
    StateCategory.IN_PROGRESS: "In progress",
    StateCategory.DONE: "Done",
}

TYPE_LABEL: dict[TaskType, str] = {
    TaskType.TASK: "Task",
    TaskType.BUG: "Bug",
    TaskType.STORY: "Story",
    TaskType.CHORE: "Chore",
    TaskType.SPIKE: "Spike",
}

PRIORITY_LABEL: dict[TaskPriority, str] = {
    TaskPriority.URGENT: "Urgent",
    TaskPriority.HIGH: "High",
    TaskPriority.MEDIUM: "Medium",
    TaskPriority.LOW: "Low",
    TaskPriority.LOWEST: "Lowest",
}

#: Upper bound (in days) of each cycle-time bucket; the last one is open-ended.
#: Labels stay short because they are x-axis ticks: "11-20 days" does not fit a
#: histogram bar's band and would be truncated to "11-20 d...". The card's own
#: heading and note say the unit is days.
CYCLE_BUCKETS: tuple[tuple[str, float | None], ...] = (
    ("<1d", 1),
    ("1-2d", 2),
    ("3-5d", 5),
    ("6-10d", 10),
    ("11-20d", 20),
    ("20d+", None),
)


def _points(value: Decimal | float | None) -> float:
    return float(value) if value is not None else 0.0


def _agg(where: ColumnElement[bool], *columns) -> Select:
    """Aggregate over the caller's task rows, joined to their board column.

    Every breakdown needs the join (category lives on the column, not the task),
    so it is written once here.
    """
    return (
        select(*columns)
        .select_from(Task)
        .join(WorkflowState, WorkflowState.id == Task.state_id)
        .where(where)
    )


def _midnight(day: date) -> datetime:
    """Start of ``day`` in UTC - the timestamp columns are timezone-aware."""
    return datetime.combine(day, time.min, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Headline numbers
# ---------------------------------------------------------------------------
async def summary_row(
    session: AsyncSession, *, where: ColumnElement[bool], today: date, now: datetime
) -> dict:
    """Every headline count in one pass.

    Sixteen filtered aggregates over a single scan beats sixteen queries; on a
    sleeping free-tier database that is the difference between a page that opens
    and a page that hangs.
    """
    week_ago = now - timedelta(days=7)
    fortnight_ago = now - timedelta(days=14)
    soon = today + timedelta(days=DUE_SOON_DAYS)

    row = (
        await session.execute(
            _agg(
                where,
                func.count(Task.id),
                func.count(Task.id).filter(_DONE),
                func.count(Task.id).filter(WorkflowState.category == StateCategory.IN_PROGRESS),
                func.count(Task.id).filter(WorkflowState.category == StateCategory.TODO),
                func.count(Task.id).filter(_NOT_DONE, Task.sprint_id.is_(None)),
                func.count(Task.id).filter(_NOT_DONE, Task.due_date < today),
                func.count(Task.id).filter(
                    _NOT_DONE, Task.due_date >= today, Task.due_date <= soon
                ),
                func.count(Task.id).filter(Task.story_points.is_(None)),
                func.coalesce(func.sum(Task.story_points), 0),
                func.coalesce(func.sum(Task.story_points).filter(_DONE), 0),
                func.count(Task.id).filter(Task.completed_at >= week_ago),
                func.count(Task.id).filter(
                    Task.completed_at >= fortnight_ago, Task.completed_at < week_ago
                ),
                func.count(Task.id).filter(Task.created_at >= week_ago),
            )
        )
    ).one()

    unassigned = await session.scalar(
        _agg(where, func.count(Task.id)).where(
            ~Task.id.in_(select(TaskAssignee.task_id)), _NOT_DONE
        )
    )

    return {
        "total_tasks": int(row[0] or 0),
        "done_tasks": int(row[1] or 0),
        "in_progress_tasks": int(row[2] or 0),
        "todo_tasks": int(row[3] or 0),
        "backlog_tasks": int(row[4] or 0),
        "overdue_tasks": int(row[5] or 0),
        "due_soon_tasks": int(row[6] or 0),
        "unestimated_tasks": int(row[7] or 0),
        "total_points": _points(row[8]),
        "done_points": _points(row[9]),
        "completed_last_7": int(row[10] or 0),
        "completed_prior_7": int(row[11] or 0),
        "created_last_7": int(row[12] or 0),
        "unassigned_tasks": int(unassigned or 0),
    }


async def blocked_count(session: AsyncSession, *, where: ColumnElement[bool]) -> int:
    """Open tasks with at least one unfinished blocker.

    Mirrors :func:`app.services.tasks.blocked_counts`: a dependency on something
    already done is not a blocker, or every finished prerequisite would keep a
    card flagged forever.

    The subquery walks the same two tables as the outer aggregate, so both are
    aliased - without that, SQLAlchemy correlates them to the outer query and
    the predicate quietly becomes "blocked by itself".
    """
    blocker = aliased(Task)
    blocker_state = aliased(WorkflowState)
    blockers = (
        select(TaskDependency.target_task_id)
        .select_from(TaskDependency)
        .join(blocker, blocker.id == TaskDependency.source_task_id)
        .join(blocker_state, blocker_state.id == blocker.state_id)
        .where(
            TaskDependency.type == DependencyType.BLOCKS,
            blocker_state.category != StateCategory.DONE,
            blocker.archived_at.is_(None),
        )
    )
    return int(
        await session.scalar(
            _agg(where, func.count(Task.id)).where(_NOT_DONE, Task.id.in_(blockers))
        )
        or 0
    )


# ---------------------------------------------------------------------------
# Breakdowns
# ---------------------------------------------------------------------------
async def by_state(
    session: AsyncSession, *, where: ColumnElement[bool], states: list[WorkflowState]
) -> list[dict]:
    """Work per board column, in board order.

    Columns with nothing in them are kept: an empty "In Review" is information,
    and dropping it would make the chart's shape change as work moves.
    """
    rows = (
        await session.execute(
            _agg(
                where,
                Task.state_id,
                func.count(Task.id),
                func.coalesce(func.sum(Task.story_points), 0),
            ).group_by(Task.state_id)
        )
    ).all()
    counts = {r[0]: (int(r[1] or 0), _points(r[2])) for r in rows}

    return [
        {
            "state_id": s.id,
            "name": s.name,
            "category": s.category,
            "color": s.color,
            "position": s.position,
            "task_count": counts.get(s.id, (0, 0.0))[0],
            "points": counts.get(s.id, (0, 0.0))[1],
        }
        for s in states
    ]


async def by_category(session: AsyncSession, *, where: ColumnElement[bool]) -> list[dict]:
    rows = (
        await session.execute(
            _agg(
                where,
                WorkflowState.category,
                func.count(Task.id),
                func.coalesce(func.sum(Task.story_points), 0),
            ).group_by(WorkflowState.category)
        )
    ).all()
    found = {r[0]: (int(r[1] or 0), _points(r[2])) for r in rows}

    # Fixed order, always all three: the donut must not reshuffle its slices as
    # work moves between categories.
    return [
        {
            "category": category,
            "label": CATEGORY_LABEL[category],
            "task_count": found.get(category, (0, 0.0))[0],
            "points": found.get(category, (0, 0.0))[1],
        }
        for category in (StateCategory.TODO, StateCategory.IN_PROGRESS, StateCategory.DONE)
    ]


async def by_type(session: AsyncSession, *, where: ColumnElement[bool]) -> list[dict]:
    rows = (
        await session.execute(
            _agg(
                where,
                Task.type,
                func.count(Task.id),
                func.count(Task.id).filter(_DONE),
            ).group_by(Task.type)
        )
    ).all()
    found = {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in rows}

    out = [
        {
            "type": t,
            "label": TYPE_LABEL[t],
            "task_count": found.get(t, (0, 0))[0],
            "done_count": found.get(t, (0, 0))[1],
        }
        for t in TaskType
    ]
    # Types are nominal, so magnitude order is the useful one - unlike priority,
    # which has a meaning attached to its sequence.
    out.sort(key=lambda r: (-r["task_count"], r["label"]))
    return out


async def by_priority(
    session: AsyncSession, *, where: ColumnElement[bool], today: date
) -> list[dict]:
    rows = (
        await session.execute(
            _agg(
                where,
                Task.priority,
                func.count(Task.id),
                func.count(Task.id).filter(_DONE),
                func.count(Task.id).filter(_NOT_DONE, Task.due_date < today),
            ).group_by(Task.priority)
        )
    ).all()
    found = {r[0]: (int(r[1] or 0), int(r[2] or 0), int(r[3] or 0)) for r in rows}

    return [
        {
            "priority": p,
            "label": PRIORITY_LABEL[p],
            "task_count": found.get(p, (0, 0, 0))[0],
            "done_count": found.get(p, (0, 0, 0))[1],
            "overdue_count": found.get(p, (0, 0, 0))[2],
        }
        for p in (
            TaskPriority.URGENT,
            TaskPriority.HIGH,
            TaskPriority.MEDIUM,
            TaskPriority.LOW,
            TaskPriority.LOWEST,
        )
    ]


async def by_assignee(
    session: AsyncSession, *, where: ColumnElement[bool], today: date, limit: int = 12
) -> list[dict]:
    """Load per person, plus an explicit unassigned bucket.

    A task with two assignees counts once for each of them. That is the right
    answer for "how loaded is this person", which is what the chart is for, and
    it is why these bars do not sum to the project total.
    """
    rows = (
        await session.execute(
            select(
                TaskAssignee.user_id,
                User.full_name,
                func.count(Task.id).filter(WorkflowState.category == StateCategory.TODO),
                func.count(Task.id).filter(WorkflowState.category == StateCategory.IN_PROGRESS),
                func.count(Task.id).filter(_DONE),
                func.count(Task.id).filter(_NOT_DONE, Task.due_date < today),
                func.coalesce(func.sum(Task.story_points).filter(_NOT_DONE), 0),
            )
            .select_from(Task)
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .outerjoin(TaskAssignee, TaskAssignee.task_id == Task.id)
            .outerjoin(User, User.id == TaskAssignee.user_id)
            .where(where)
            .group_by(TaskAssignee.user_id, User.full_name)
        )
    ).all()

    out = [
        {
            "user_id": r[0],
            "full_name": r[1] or "Unassigned",
            "todo_count": int(r[2] or 0),
            "in_progress_count": int(r[3] or 0),
            "done_count": int(r[4] or 0),
            "overdue_count": int(r[5] or 0),
            "points": _points(r[6]),
        }
        for r in rows
    ]
    # Busiest first, but unassigned always last: it is a gap to fill, not a
    # teammate to compare against.
    out.sort(
        key=lambda r: (
            r["user_id"] is None,
            -(r["todo_count"] + r["in_progress_count"]),
            -r["done_count"],
        )
    )
    return out[:limit]


async def by_epic(
    session: AsyncSession, *, where: ColumnElement[bool], limit: int = 10
) -> list[dict]:
    rows = (
        await session.execute(
            select(
                Task.epic_id,
                Epic.key,
                Epic.name,
                Epic.color,
                Epic.position,
                func.count(Task.id),
                func.count(Task.id).filter(_DONE),
                func.coalesce(func.sum(Task.story_points), 0),
                func.coalesce(func.sum(Task.story_points).filter(_DONE), 0),
            )
            .select_from(Task)
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .outerjoin(Epic, Epic.id == Task.epic_id)
            .where(where)
            .group_by(Task.epic_id, Epic.key, Epic.name, Epic.color, Epic.position)
            .order_by(Epic.position.nullslast())
        )
    ).all()

    return [
        {
            "epic_id": r[0],
            "key": r[1] or "-",
            "name": r[2] or "No epic",
            # The ungrouped bucket has no colour of its own; the chart paints it
            # from the neutral ramp so it never impersonates a real epic.
            "color": r[3] or "",
            "task_count": int(r[5] or 0),
            "done_count": int(r[6] or 0),
            "points": _points(r[7]),
            "done_points": _points(r[8]),
        }
        for r in rows
    ][:limit]


# ---------------------------------------------------------------------------
# Time series
# ---------------------------------------------------------------------------
async def velocity(
    session: AsyncSession,
    *,
    where: ColumnElement[bool],
    project_id: UUID,
    limit: int = 8,
) -> list[dict]:
    """Committed against completed, for the most recent sprints.

    Planned sprints are excluded: a sprint that has not started has no
    commitment snapshot yet, so plotting it would draw a bar of zero next to
    real history and read as a crash in velocity.
    """
    sprints = list(
        await session.scalars(
            select(Sprint)
            .where(
                Sprint.project_id == project_id,
                Sprint.status.in_([SprintStatus.ACTIVE, SprintStatus.COMPLETED]),
            )
            .order_by(
                Sprint.started_at.desc().nullslast(),
                Sprint.start_date.desc().nullslast(),
                Sprint.created_at.desc(),
            )
            .limit(limit)
        )
    )
    if not sprints:
        return []

    rows = (
        await session.execute(
            _agg(
                where,
                Task.sprint_id,
                func.count(Task.id).filter(_DONE),
                func.coalesce(func.sum(Task.story_points).filter(_DONE), 0),
            )
            .where(Task.sprint_id.in_([s.id for s in sprints]))
            .group_by(Task.sprint_id)
        )
    ).all()
    done = {r[0]: (int(r[1] or 0), _points(r[2])) for r in rows}

    out = [
        {
            "sprint_id": s.id,
            "name": s.name,
            "status": s.status,
            "committed_points": float(s.committed_points or 0),
            "completed_points": done.get(s.id, (0, 0.0))[1],
            "committed_tasks": int(s.committed_task_count or 0),
            "completed_tasks": done.get(s.id, (0, 0.0))[0],
            "ended_on": s.end_date or (s.completed_at.date() if s.completed_at else None),
        }
        for s in sprints
    ]
    out.reverse()  # oldest first: time runs left to right
    return out


async def burndown(
    session: AsyncSession,
    *,
    where: ColumnElement[bool],
    project_id: UUID,
    today: date,
) -> dict | None:
    """Day-by-day remaining work for the sprint currently in flight.

    There is no historical snapshot table, so "remaining on day D" is computed
    as *today's* sprint scope minus everything completed on or before D. Scope
    added mid-sprint is therefore counted from day one, which understates the
    early days rather than pretending the commitment moved - the honest
    direction to be wrong in, and the reason the committed baseline is drawn
    from ``Sprint.committed_points`` rather than from the current total.
    """
    sprint = await session.scalar(
        select(Sprint)
        .where(Sprint.project_id == project_id, Sprint.status == SprintStatus.ACTIVE)
        .limit(1)
    )
    if sprint is None:
        return None

    start = sprint.start_date or (sprint.started_at.date() if sprint.started_at else today)
    # A sprint with no planned end still needs an x-axis. Two weeks is the
    # common cadence and is only used to draw the ideal line.
    end = sprint.end_date or (start + timedelta(days=14))
    if end < start:
        end = start
    end = min(end, start + timedelta(days=90))

    rows = (
        await session.execute(
            _agg(
                where,
                Task.story_points,
                Task.completed_at,
            ).where(Task.sprint_id == sprint.id)
        )
    ).all()

    scope_points = sum(_points(r[0]) for r in rows)
    scope_tasks = len(rows)
    committed = float(sprint.committed_points or 0) or scope_points

    span = max((end - start).days, 1)
    days: list[dict] = []
    for offset in range(span + 1):
        day = start + timedelta(days=offset)
        ideal = committed * (1 - offset / span)
        if day > today:
            days.append(
                {
                    "day": day,
                    "remaining_points": None,
                    "remaining_tasks": None,
                    "ideal_points": round(max(ideal, 0.0), 2),
                }
            )
            continue

        cutoff = day + timedelta(days=1)
        remaining_points = sum(
            _points(pts)
            for pts, completed_at in rows
            if completed_at is None or completed_at.date() >= cutoff
        )
        remaining_tasks = sum(
            1 for _, completed_at in rows if completed_at is None or completed_at.date() >= cutoff
        )
        days.append(
            {
                "day": day,
                "remaining_points": round(remaining_points, 2),
                "remaining_tasks": remaining_tasks,
                "ideal_points": round(max(ideal, 0.0), 2),
            }
        )

    return {
        "sprint_id": sprint.id,
        "sprint_name": sprint.name,
        "status": sprint.status,
        "start_day": start,
        "end_day": end,
        "committed_points": committed,
        "scope_points": scope_points,
        "days": days,
        "_scope_tasks": scope_tasks,
    }


async def trend(
    session: AsyncSession, *, where: ColumnElement[bool], today: date
) -> list[dict]:
    """Created against completed, bucketed by ISO week.

    Buckets are built in Python from two grouped queries rather than one
    ``FULL OUTER JOIN``, because a week in which nothing was created and nothing
    completed must still appear - a gap in a trend line is a lie about the
    cadence.
    """
    first_week = _week_start(today) - timedelta(weeks=TREND_WEEKS - 1)
    since = _midnight(first_week)

    created_rows = (
        await session.execute(
            _agg(where, func.date(Task.created_at), func.count(Task.id))
            .where(Task.created_at >= since)
            .group_by(func.date(Task.created_at))
        )
    ).all()
    completed_rows = (
        await session.execute(
            _agg(where, func.date(Task.completed_at), func.count(Task.id))
            .where(Task.completed_at >= since)
            .group_by(func.date(Task.completed_at))
        )
    ).all()

    created: dict[date, int] = defaultdict(int)
    completed: dict[date, int] = defaultdict(int)
    for day, count in created_rows:
        created[_week_start(_as_date(day))] += int(count or 0)
    for day, count in completed_rows:
        completed[_week_start(_as_date(day))] += int(count or 0)

    return [
        {
            "week_start": week,
            "created": created.get(week, 0),
            "completed": completed.get(week, 0),
        }
        for week in (first_week + timedelta(weeks=i) for i in range(TREND_WEEKS))
    ]


async def activity(
    session: AsyncSession, *, where: ColumnElement[bool], today: date
) -> list[dict]:
    """Completions per day, one entry per day including the zeroes.

    The zeroes are the point of a heatmap - the quiet days are what give the
    busy ones their shape - so the range is filled here rather than left to the
    client to reconstruct.
    """
    first = today - timedelta(days=ACTIVITY_DAYS - 1)
    since = _midnight(first)

    rows = (
        await session.execute(
            _agg(where, func.date(Task.completed_at), func.count(Task.id))
            .where(Task.completed_at >= since)
            .group_by(func.date(Task.completed_at))
        )
    ).all()
    counts = {_as_date(r[0]): int(r[1] or 0) for r in rows}

    return [
        {"day": day, "completed": counts.get(day, 0)}
        for day in (first + timedelta(days=i) for i in range(ACTIVITY_DAYS))
    ]


async def cycle_time(
    session: AsyncSession, *, where: ColumnElement[bool], now: datetime
) -> tuple[list[dict], float | None, float | None]:
    """Cycle-time histogram, plus median cycle and lead times.

    Returns ``(buckets, median_cycle_days, median_lead_days)``. Cycle time runs
    from the first move into an in-progress column; lead time from creation. The
    gap between them is queue time, which is usually where the delay actually
    lives.

    Medians, not means: one task that sat for eight months drags a mean far
    enough to make the number useless.
    """
    since = now - timedelta(days=CYCLE_WINDOW_DAYS)
    day = 86400.0

    rows = (
        await session.execute(
            _agg(
                where,
                func.extract("epoch", Task.completed_at - Task.started_at) / day,
                func.extract("epoch", Task.completed_at - Task.created_at) / day,
            ).where(Task.completed_at >= since, Task.completed_at.is_not(None))
        )
    ).all()

    cycles = sorted(float(r[0]) for r in rows if r[0] is not None and float(r[0]) >= 0)
    leads = sorted(float(r[1]) for r in rows if r[1] is not None and float(r[1]) >= 0)

    counts = [0] * len(CYCLE_BUCKETS)
    for value in cycles:
        for index, (_, upper) in enumerate(CYCLE_BUCKETS):
            if upper is None or value < upper:
                counts[index] += 1
                break

    buckets = [
        {"label": label, "task_count": counts[index]}
        for index, (label, _) in enumerate(CYCLE_BUCKETS)
    ]
    return buckets, _median(cycles), _median(leads)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _median(values: list[float]) -> float | None:
    if not values:
        return None
    middle = len(values) // 2
    if len(values) % 2:
        return round(values[middle], 2)
    return round((values[middle - 1] + values[middle]) / 2, 2)


def _week_start(day: date) -> date:
    """Monday of the week containing ``day``."""
    return day - timedelta(days=day.weekday())


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


__all__ = [
    "ACTIVITY_DAYS",
    "CYCLE_BUCKETS",
    "TREND_WEEKS",
    "activity",
    "blocked_count",
    "burndown",
    "by_assignee",
    "by_category",
    "by_epic",
    "by_priority",
    "by_state",
    "by_type",
    "cycle_time",
    "summary_row",
    "trend",
    "velocity",
]
