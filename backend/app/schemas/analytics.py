"""Shapes for the project insights payload.

Points are `float` here rather than `Decimal`. Everywhere else in the API a
money-adjacent quantity stays exact and serialises as a string, because a story
point that reads `"3.50"` must round-trip unchanged. These numbers never round
trip: they are read once, plotted, and thrown away. Handing the browser a string
it would have to `parseFloat` before it could scale an axis buys nothing.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel

from app.models.planning import SprintStatus
from app.models.project import StateCategory
from app.models.task import TaskPriority, TaskType


class InsightsSummary(BaseModel):
    """The headline numbers, all derived from the same filtered task set."""

    total_tasks: int
    done_tasks: int
    in_progress_tasks: int
    todo_tasks: int
    backlog_tasks: int
    blocked_tasks: int
    overdue_tasks: int
    due_soon_tasks: int
    unestimated_tasks: int
    unassigned_tasks: int

    total_points: float
    done_points: float

    completed_last_7: int
    completed_prior_7: int
    created_last_7: int

    #: Wall-clock days from first entering an in-progress column to done.
    median_cycle_days: float | None
    #: Days from creation to done. Always >= cycle time; the gap is queue time.
    median_lead_days: float | None
    #: Completions per week, averaged over the trend window.
    weekly_throughput: float


class StateSlice(BaseModel):
    """One board column's share of the work."""

    state_id: UUID
    name: str
    category: StateCategory
    color: str
    position: int
    task_count: int
    points: float


class CategorySlice(BaseModel):
    category: StateCategory
    label: str
    task_count: int
    points: float


class TypeSlice(BaseModel):
    type: TaskType
    label: str
    task_count: int
    done_count: int


class PrioritySlice(BaseModel):
    priority: TaskPriority
    label: str
    task_count: int
    done_count: int
    overdue_count: int


class AssigneeLoad(BaseModel):
    """`user_id` is null for the unassigned bucket, which is worth seeing."""

    user_id: UUID | None
    full_name: str
    todo_count: int
    in_progress_count: int
    done_count: int
    overdue_count: int
    points: float


class EpicSlice(BaseModel):
    """`epic_id` is null for the "no epic" bucket - ungrouped scope is a finding."""

    epic_id: UUID | None
    key: str
    name: str
    color: str
    task_count: int
    done_count: int
    points: float
    done_points: float


class VelocityPoint(BaseModel):
    """One sprint's commitment against what it actually delivered."""

    sprint_id: UUID
    name: str
    status: SprintStatus
    committed_points: float
    completed_points: float
    committed_tasks: int
    completed_tasks: int
    ended_on: date | None


class BurndownPoint(BaseModel):
    day: date
    #: None for days after today - the actual line stops at the present.
    remaining_points: float | None
    remaining_tasks: int | None
    ideal_points: float


class Burndown(BaseModel):
    sprint_id: UUID
    sprint_name: str
    status: SprintStatus
    start_day: date
    end_day: date
    committed_points: float
    scope_points: float
    days: list[BurndownPoint]


class TrendPoint(BaseModel):
    week_start: date
    created: int
    completed: int


class ActivityDay(BaseModel):
    day: date
    completed: int


class CycleBucket(BaseModel):
    label: str
    task_count: int


class ProjectInsights(BaseModel):
    project_id: UUID
    generated_at: datetime
    #: Subtasks are excluded throughout; they roll up to their parent card.
    summary: InsightsSummary
    by_state: list[StateSlice]
    by_category: list[CategorySlice]
    by_type: list[TypeSlice]
    by_priority: list[PrioritySlice]
    by_assignee: list[AssigneeLoad]
    by_epic: list[EpicSlice]
    velocity: list[VelocityPoint]
    burndown: Burndown | None
    trend: list[TrendPoint]
    activity: list[ActivityDay]
    cycle_time: list[CycleBucket]
