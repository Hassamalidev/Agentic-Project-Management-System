"""Epics and sprints.

These are two independent dimensions on a task, not a hierarchy:

* an **epic** groups scope - "Payments v2" - and typically outlives any single
  sprint;
* a **sprint** is a time box - "Sprint 14, 3-17 March" - and typically contains
  work from several epics.

Nesting them (sprint belongs to epic) makes the ordinary case impossible: an
epic that spans four sprints. So ``tasks.epic_id`` and ``tasks.sprint_id`` are
separate nullable foreign keys, and either may be null - a task with no sprint
is backlog, a task with no epic is simply ungrouped.
"""

from __future__ import annotations

import enum
from datetime import date, datetime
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.palette import DEFAULT_EPIC_COLOR


class EpicStatus(enum.StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class SprintStatus(enum.StrEnum):
    PLANNED = "planned"
    ACTIVE = "active"
    COMPLETED = "completed"


epic_status_enum = Enum(
    EpicStatus,
    name="epic_status",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)
sprint_status_enum = Enum(
    SprintStatus,
    name="sprint_status",
    native_enum=False,
    values_callable=lambda e: [m.value for m in e],
)


class Epic(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "epics"
    __table_args__ = (
        UniqueConstraint("project_id", "key", name="uq_epics_project_id_key"),
        Index("ix_epics_project_status", "project_id", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[EpicStatus] = mapped_column(
        epic_status_enum, nullable=False, server_default=text("'open'")
    )
    color: Mapped[str] = mapped_column(
        String(7), nullable=False, server_default=text(f"'{DEFAULT_EPIC_COLOR}'")
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    owner_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Epic {self.key}>"


class Sprint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sprints"
    __table_args__ = (
        # At most one active sprint per project. A partial unique index is the
        # only way to express "one row matching a predicate" in Postgres, and
        # enforcing it here rather than in the service means a concurrent
        # "start sprint" cannot slip two through.
        Index(
            "uq_sprints_one_active_per_project",
            "project_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_sprints_project_status", "project_id", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[SprintStatus] = mapped_column(
        sprint_status_enum, nullable=False, server_default=text("'planned'")
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Captured when the sprint starts, so a burndown chart has a fixed baseline
    # even after scope is added or removed mid-sprint. Without this snapshot the
    # ideal line moves whenever the plan does, and the chart stops meaning
    # anything. Phase 2b's burndown reads it.
    committed_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    committed_task_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Sprint {self.name}>"
