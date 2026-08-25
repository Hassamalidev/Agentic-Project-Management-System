"""Project, membership and board-column schemas."""

from __future__ import annotations

import re
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.project import ProjectStatus, StateCategory
from app.models.user import UserStatus

KEY_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _validate_color(v: str | None) -> str | None:
    if v is not None and not HEX_COLOR_RE.match(v):
        raise ValueError("Colour must be a 6-digit hex value such as #2563eb.")
    return v


class MemberSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    full_name: str
    email: str
    job_title: str | None = None
    avatar_url: str | None = None
    added_at: datetime | None = None
    # Surfaced so the team list can flag members who have not accepted their
    # invitation yet - they are legitimate members but cannot sign in.
    status: UserStatus = UserStatus.ACTIVE


class WorkflowStateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    slug: str
    name: str
    category: StateCategory
    position: int
    color: str
    wip_limit: int | None


class WorkflowStateCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=60)
    category: StateCategory
    position: int | None = Field(
        default=None, ge=0, description="Appended to the end of the board when omitted."
    )
    color: str | None = Field(default=None, max_length=7)
    wip_limit: int | None = Field(default=None, ge=1, le=999)

    _check_color = field_validator("color")(_validate_color)


class WorkflowStateUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=60)
    category: StateCategory | None = None
    position: int | None = Field(default=None, ge=0)
    color: str | None = Field(default=None, max_length=7)
    wip_limit: int | None = Field(default=None, ge=0, le=999)

    _check_color = field_validator("color")(_validate_color)


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    key: str
    name: str
    description: str | None
    status: ProjectStatus
    lead_user_id: UUID | None
    client_name: str | None
    start_date: date | None
    target_date: date | None
    color: str
    archived_at: datetime | None
    created_at: datetime


class ProjectDetail(ProjectRead):
    """Everything the project page needs in one round trip.

    Render's free tier makes each request expensive (cold starts, and Neon may
    be waking up), so the detail endpoint returns members, board columns and
    counts together rather than making the client fan out.
    """

    members: list[MemberSummary] = Field(default_factory=list)
    states: list[WorkflowStateRead] = Field(default_factory=list)
    lead: MemberSummary | None = None
    task_count: int = 0
    open_task_count: int = 0
    is_member: bool = True


class ProjectCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=200, examples=["Payments Platform"])
    key: str | None = Field(
        default=None,
        max_length=10,
        description=(
            "Uppercase short code used in task keys (PAY-1). Derived from the name if omitted."
        ),
        examples=["PAY"],
    )
    description: str | None = Field(default=None, max_length=5000)
    status: ProjectStatus = ProjectStatus.PLANNING
    lead_user_id: UUID | None = None
    client_name: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    target_date: date | None = None
    color: str | None = Field(default=None, max_length=7)
    member_user_ids: list[UUID] = Field(
        default_factory=list,
        max_length=200,
        description="Initial members. The creator and the lead are always included.",
    )

    _check_color = field_validator("color")(_validate_color)

    @field_validator("key")
    @classmethod
    def _key_shape(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip().upper()
        if not KEY_RE.match(v):
            raise ValueError(
                "Key must be 2-10 characters, start with a letter, and use only A-Z and 0-9."
            )
        return v

    @model_validator(mode="after")
    def _dates_ordered(self) -> ProjectCreate:
        if self.start_date and self.target_date and self.target_date < self.start_date:
            raise ValueError("Target date cannot be before the start date.")
        return self


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: ProjectStatus | None = None
    lead_user_id: UUID | None = None
    client_name: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    target_date: date | None = None
    color: str | None = Field(default=None, max_length=7)

    _check_color = field_validator("color")(_validate_color)


class MembershipUpdate(BaseModel):
    user_ids: list[UUID] = Field(
        max_length=200, description="Replaces the project's member list entirely."
    )
