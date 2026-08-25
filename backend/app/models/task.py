"""Tasks, subtasks, assignment, dependencies and labels."""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.palette import DEFAULT_LABEL_COLOR

if TYPE_CHECKING:
    from app.models.project import Project, WorkflowState


class TaskType(enum.StrEnum):
    TASK = "task"
    BUG = "bug"
    STORY = "story"
    CHORE = "chore"
    SPIKE = "spike"


class TaskPriority(enum.StrEnum):
    LOWEST = "lowest"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


task_type_enum = Enum(
    TaskType,
    name="task_type",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)
task_priority_enum = Enum(
    TaskPriority,
    name="task_priority",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)

# Ordering for sorting and for the "priority" filter, highest first.
PRIORITY_RANK: dict[TaskPriority, int] = {
    TaskPriority.URGENT: 4,
    TaskPriority.HIGH: 3,
    TaskPriority.MEDIUM: 2,
    TaskPriority.LOW: 1,
    TaskPriority.LOWEST: 0,
}


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_tasks_project_id_number"),
        # The board query: one project, grouped by column, ordered by position.
        Index("ix_tasks_board", "project_id", "state_id", "position"),
        Index("ix_tasks_sprint", "sprint_id"),
        Index("ix_tasks_epic", "epic_id"),
        Index("ix_tasks_parent", "parent_id"),
        Index("ix_tasks_org_updated", "organization_id", "updated_at"),
        CheckConstraint("story_points IS NULL OR story_points >= 0", name="story_points_positive"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="no_self_parent"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Human-facing identifier, rendered as "<project.key>-<number>". Stored as a
    # number rather than the formatted string so renaming a project's key does
    # not require rewriting every task row.
    number: Mapped[int] = mapped_column(Integer, nullable=False)

    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[TaskType] = mapped_column(
        task_type_enum, nullable=False, server_default=text("'task'")
    )
    priority: Mapped[TaskPriority] = mapped_column(
        task_priority_enum, nullable=False, server_default=text("'medium'")
    )

    state_id: Mapped[UUID] = mapped_column(
        ForeignKey("workflow_states.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # The two independent planning dimensions. Both nullable: no sprint means
    # backlog, no epic means ungrouped.
    epic_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("epics.id", ondelete="SET NULL"), nullable=True
    )
    sprint_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("sprints.id", ondelete="SET NULL"), nullable=True
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True
    )

    reporter_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Half points are common enough (0.5 for trivia) that an integer column
    # would force teams into a workaround.
    story_points: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    estimate_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Fractional rank within a board column. Dropping a card between two others
    # writes the midpoint of their positions, so a reorder is one UPDATE instead
    # of renumbering the column. Doubles run out of precision after roughly 50
    # consecutive midpoint splits in the same gap, so the service rebalances a
    # column when the gap gets too small.
    position: Mapped[float] = mapped_column(Float, nullable=False, server_default=text("0"))

    # Set when the task first enters a DONE-category column, cleared if it moves
    # back out. Cycle-time and burndown read this rather than inferring from the
    # column, because column names change and history should not.
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # First transition into an IN_PROGRESS column. Together with completed_at
    # this gives cycle time; created_at to completed_at gives lead time.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship(back_populates="tasks")
    state: Mapped[WorkflowState] = relationship(lazy="joined")
    assignees: Mapped[list[TaskAssignee]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    labels: Mapped[list[TaskLabel]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Task #{self.number} {self.title[:30]}>"


class TaskAssignee(Base):
    """Many-to-many: the spec calls for assignee(s), plural.

    This table is also what ``Scope.ASSIGNED`` resolves against - a Developer's
    ``task:update`` reaches exactly the rows joined here to their user id.
    """

    __tablename__ = "task_assignees"
    __table_args__ = (Index("ix_task_assignees_user", "user_id"),)

    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assigned_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    task: Mapped[Task] = relationship(back_populates="assignees")


class DependencyType(enum.StrEnum):
    BLOCKS = "blocks"
    RELATES_TO = "relates_to"
    DUPLICATES = "duplicates"


dependency_type_enum = Enum(
    DependencyType,
    name="dependency_type",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)


class TaskDependency(UUIDPrimaryKeyMixin, Base):
    """Directed link: ``source`` blocks ``target``.

    Stored one-way. "blocked by" is the same rows read from the other end, which
    keeps a single source of truth - storing both directions invites them to
    disagree.
    """

    __tablename__ = "task_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "source_task_id", "target_task_id", "type", name="uq_task_dependencies_pair"
        ),
        CheckConstraint("source_task_id <> target_task_id", name="no_self_dependency"),
        Index("ix_task_dependencies_target", "target_task_id"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[DependencyType] = mapped_column(
        dependency_type_enum, nullable=False, server_default=text("'blocks'")
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Label(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "labels"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_labels_project_id_name"),)

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    color: Mapped[str] = mapped_column(
        String(7), nullable=False, server_default=text(f"'{DEFAULT_LABEL_COLOR}'")
    )


class TaskLabel(Base):
    __tablename__ = "task_labels"

    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    label_id: Mapped[UUID] = mapped_column(
        ForeignKey("labels.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )

    task: Mapped[Task] = relationship(back_populates="labels")
    label: Mapped[Label] = relationship(lazy="joined")
