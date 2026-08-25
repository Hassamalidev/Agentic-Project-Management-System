"""Task, epic, sprint and board schemas."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.planning import EpicStatus, SprintStatus
from app.models.task import DependencyType, TaskPriority, TaskType
from app.schemas.project import HEX_COLOR_RE, WorkflowStateRead

MAX_STORY_POINTS = Decimal("999")


def _validate_color(v: str | None) -> str | None:
    if v is not None and not HEX_COLOR_RE.match(v):
        raise ValueError("Colour must be a 6-digit hex value such as #825e34.")
    return v


# ---------------------------------------------------------------------------
# Epics
# ---------------------------------------------------------------------------
class EpicRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    key: str
    name: str
    description: str | None
    status: EpicStatus
    color: str
    start_date: date | None
    target_date: date | None
    owner_user_id: UUID | None
    position: int
    created_at: datetime


class EpicProgress(EpicRead):
    """An epic with its roll-up. Cheap: one grouped query over tasks."""

    task_count: int = 0
    done_task_count: int = 0
    total_points: Decimal | None = None
    done_points: Decimal | None = None


class EpicCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: EpicStatus = EpicStatus.OPEN
    color: str | None = Field(default=None, max_length=7)
    start_date: date | None = None
    target_date: date | None = None
    owner_user_id: UUID | None = None

    _check_color = field_validator("color")(_validate_color)


class EpicUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: EpicStatus | None = None
    color: str | None = Field(default=None, max_length=7)
    start_date: date | None = None
    target_date: date | None = None
    owner_user_id: UUID | None = None
    position: int | None = Field(default=None, ge=0)

    _check_color = field_validator("color")(_validate_color)


# ---------------------------------------------------------------------------
# Sprints
# ---------------------------------------------------------------------------
class SprintRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    name: str
    goal: str | None
    status: SprintStatus
    start_date: date | None
    end_date: date | None
    started_at: datetime | None
    completed_at: datetime | None
    committed_points: int | None
    committed_task_count: int | None
    created_at: datetime


class SprintStats(SprintRead):
    task_count: int = 0
    done_task_count: int = 0
    total_points: Decimal | None = None
    done_points: Decimal | None = None


class SprintCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120, examples=["Sprint 14"])
    goal: str | None = Field(default=None, max_length=2000)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def _dates_ordered(self) -> SprintCreate:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("End date cannot be before the start date.")
        return self


class SprintUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    goal: str | None = Field(default=None, max_length=2000)
    start_date: date | None = None
    end_date: date | None = None


class SprintCompleteRequest(BaseModel):
    move_unfinished_to_sprint_id: UUID | None = Field(
        default=None,
        description=("Where unfinished tasks go. Omit to return them to the backlog."),
    )


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
class AssigneeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    full_name: str
    email: str
    avatar_url: str | None = None


class LabelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    name: str
    color: str


class LabelCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=40)
    color: str | None = Field(default=None, max_length=7)

    _check_color = field_validator("color")(_validate_color)


class DependencyRead(BaseModel):
    id: UUID
    type: DependencyType
    task_id: UUID
    task_key: str
    task_title: str
    task_state: str
    is_done: bool


class TaskDependencies(BaseModel):
    """Both directions, derived from the same one-way rows."""

    blocks: list[DependencyRead] = Field(default_factory=list)
    blocked_by: list[DependencyRead] = Field(default_factory=list)
    related: list[DependencyRead] = Field(default_factory=list)


class TaskRead(BaseModel):
    """The card shape. Everything a board or list needs, nothing more."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    key: str = Field(description="Human-facing identifier, e.g. PAY-42.")
    number: int
    title: str
    type: TaskType
    priority: TaskPriority
    state_id: UUID
    state_slug: str
    state_category: str
    epic_id: UUID | None
    sprint_id: UUID | None
    parent_id: UUID | None
    reporter_id: UUID | None
    story_points: Decimal | None
    estimate_minutes: int | None
    start_date: date | None
    due_date: date | None
    position: float
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    assignees: list[AssigneeSummary] = Field(default_factory=list)
    labels: list[LabelRead] = Field(default_factory=list)
    subtask_count: int = 0
    done_subtask_count: int = 0
    blocked_by_count: int = 0
    is_blocked: bool = False


class TaskDetail(TaskRead):
    description: str | None = None
    epic: EpicRead | None = None
    sprint: SprintRead | None = None
    subtasks: list[TaskRead] = Field(default_factory=list)
    dependencies: TaskDependencies = Field(default_factory=TaskDependencies)
    can_edit: bool = Field(
        default=False,
        description="Whether the caller's own permissions allow editing this task.",
    )


class TaskCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    project_id: UUID
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=50_000)
    type: TaskType = TaskType.TASK
    priority: TaskPriority = TaskPriority.MEDIUM
    state_id: UUID | None = Field(
        default=None, description="Defaults to the first column on the board."
    )
    epic_id: UUID | None = None
    sprint_id: UUID | None = None
    parent_id: UUID | None = Field(default=None, description="Set to create a subtask.")
    assignee_ids: list[UUID] = Field(default_factory=list, max_length=20)
    label_ids: list[UUID] = Field(default_factory=list, max_length=20)
    story_points: Decimal | None = Field(default=None, ge=0, le=MAX_STORY_POINTS)
    estimate_minutes: int | None = Field(default=None, ge=0, le=60 * 24 * 365)
    start_date: date | None = None
    due_date: date | None = None

    @model_validator(mode="after")
    def _dates_ordered(self) -> TaskCreate:
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("Due date cannot be before the start date.")
        return self


class TaskUpdate(BaseModel):
    """Partial update. Absent fields are untouched; explicit nulls clear a field.

    `model_fields_set` is what distinguishes "not mentioned" from "set to null",
    so `{"sprint_id": null}` moves a task to the backlog while `{}` leaves it
    where it is.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=50_000)
    type: TaskType | None = None
    priority: TaskPriority | None = None
    state_id: UUID | None = None
    epic_id: UUID | None = None
    sprint_id: UUID | None = None
    parent_id: UUID | None = None
    story_points: Decimal | None = Field(default=None, ge=0, le=MAX_STORY_POINTS)
    estimate_minutes: int | None = Field(default=None, ge=0, le=60 * 24 * 365)
    start_date: date | None = None
    due_date: date | None = None


class TaskMoveRequest(BaseModel):
    """A drag on the board: which column, and between which two cards."""

    state_id: UUID
    # The service writes the midpoint of these two positions. Sending ids rather
    # than a numeric position keeps the client from having to know how ranking
    # works, and makes a concurrent move by someone else merely reorder rather
    # than land in the wrong place.
    previous_task_id: UUID | None = Field(
        default=None, description="The card immediately ABOVE the drop point. Null = top."
    )
    next_task_id: UUID | None = Field(
        default=None, description="The card immediately BELOW the drop point. Null = bottom."
    )
    sprint_id: UUID | None = Field(
        default=None, description="Also move into this sprint (used by backlog drags)."
    )


class AssigneeUpdate(BaseModel):
    user_ids: list[UUID] = Field(
        max_length=20, description="Replaces the task's assignee list entirely."
    )


class LabelAssignment(BaseModel):
    label_ids: list[UUID] = Field(max_length=20)


class DependencyCreate(BaseModel):
    target_task_id: UUID = Field(description="The task that this one blocks or relates to.")
    type: DependencyType = DependencyType.BLOCKS


# ---------------------------------------------------------------------------
# Board
# ---------------------------------------------------------------------------
class BoardColumn(BaseModel):
    state: WorkflowStateRead
    tasks: list[TaskRead]
    task_count: int
    total_points: Decimal | None = None
    over_wip_limit: bool = False


class BoardResponse(BaseModel):
    """One request renders the whole board.

    Returning columns and cards together matters on Render's free tier: a board
    that fanned out one request per column would multiply the cold-start cost by
    the number of columns.
    """

    project_id: UUID
    sprint_id: UUID | None = None
    columns: list[BoardColumn]
    total_tasks: int
