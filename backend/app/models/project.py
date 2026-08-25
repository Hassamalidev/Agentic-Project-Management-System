"""Projects, membership, and the per-project board configuration.

Membership is what gives ``Scope.PROJECT`` meaning: a Project Manager holds
``task:update`` at project scope, and *which* projects is decided here rather
than in the permission matrix.

Membership is deliberately binary - you are a member or you are not. A user's
organization-level role governs *what* they can do; membership governs *where*.
The alternative (a role override per project, so someone can be PM on one
project and a developer on another) means effective permissions stop being a
per-request constant and become per-row, which is a substantially more expensive
checker. If that requirement arrives, the migration is a nullable ``role_id`` on
``project_members`` plus a project-aware branch in the checker - the tables here
do not change.
"""

from __future__ import annotations

import enum
from datetime import date, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.palette import CINNAMON, CLAY, DEFAULT_PROJECT_COLOR, OLIVE, SAND, STONE

if TYPE_CHECKING:
    from app.models.task import Task


class ProjectStatus(enum.StrEnum):
    PLANNING = "planning"
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    ARCHIVED = "archived"


project_status_enum = Enum(
    ProjectStatus,
    name="project_status",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)


class StateCategory(enum.StrEnum):
    """What a board column *means*, independent of what it is called.

    A team may rename "In Progress" to "Building" or add "Code Review", but
    burndown, cycle time and "is this finished" all need to know which columns
    count as started and which count as done. Categorising the column keeps
    those calculations working across arbitrary board layouts.
    """

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"


state_category_enum = Enum(
    StateCategory,
    name="state_category",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("organization_id", "key", name="uq_projects_organization_id_key"),
        Index("ix_projects_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Short uppercase code used to build task keys: "PAY" -> PAY-1, PAY-2.
    key: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ProjectStatus] = mapped_column(
        project_status_enum, nullable=False, server_default=text("'planning'")
    )

    lead_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Client-facing projects surface in the Phase 3 client portal. Nullable
    # because most internal projects have no external stakeholder.
    client_name: Mapped[str | None] = mapped_column(String(200), nullable=True)

    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    color: Mapped[str] = mapped_column(
        String(7), nullable=False, server_default=text(f"'{DEFAULT_PROJECT_COLOR}'")
    )

    # Monotonic per-project counter behind task keys. Incremented with
    # UPDATE ... RETURNING so concurrent task creation cannot collide.
    task_counter: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    members: Mapped[list[ProjectMember]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    states: Mapped[list[WorkflowState]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="WorkflowState.position"
    )
    tasks: Mapped[list[Task]] = relationship(back_populates="project")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Project {self.key}>"


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (Index("ix_project_members_user", "user_id"),)

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Denormalised so membership can be joined without reaching through
    # projects, and so the RLS policy has a local column to compare.
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    added_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    project: Mapped[Project] = relationship(back_populates="members", foreign_keys=[project_id])


class WorkflowState(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One column on a project's Kanban board."""

    __tablename__ = "workflow_states"
    __table_args__ = (
        UniqueConstraint("project_id", "slug", name="uq_workflow_states_project_id_slug"),
        Index("ix_workflow_states_project_position", "project_id", "position"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slug: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    category: Mapped[StateCategory] = mapped_column(state_category_enum, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    color: Mapped[str] = mapped_column(String(7), nullable=False, server_default=text(f"'{SAND}'"))
    # Soft work-in-progress limit. Exceeding it warns rather than blocks: a hard
    # block tends to get worked around by mislabelling columns, which destroys
    # the flow data the limit existed to protect.
    wip_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)

    project: Mapped[Project] = relationship(back_populates="states")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<WorkflowState {self.slug}>"


# Seeded onto every new project. Teams reorder, rename or add columns from here.
# Sand -> stone -> clay -> cinnamon -> olive: one warm progression, so the row
# of column dots reads as a pipeline rather than as five unrelated tags.
DEFAULT_WORKFLOW_STATES: tuple[tuple[str, str, StateCategory, str], ...] = (
    ("backlog", "Backlog", StateCategory.TODO, SAND),
    ("todo", "To Do", StateCategory.TODO, STONE),
    ("in_progress", "In Progress", StateCategory.IN_PROGRESS, CLAY),
    ("in_review", "In Review", StateCategory.IN_PROGRESS, CINNAMON),
    ("done", "Done", StateCategory.DONE, OLIVE),
)
