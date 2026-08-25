"""Project provisioning, membership and board columns."""

from __future__ import annotations

import re
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, ValidationError
from app.core.security import utcnow
from app.models.project import (
    DEFAULT_WORKFLOW_STATES,
    Project,
    ProjectMember,
    WorkflowState,
)
from app.models.task import Task
from app.models.user import User, UserStatus

log = structlog.get_logger(__name__)

RESERVED_KEYS = frozenset({"API", "WWW", "NEW", "ALL"})


def derive_key(name: str) -> str:
    """Build a project key from its name: "Payments Platform" -> "PAY".

    Initials for multi-word names, otherwise the leading letters. The caller can
    always override; this only has to produce something plausible.
    """
    words = [w for w in re.split(r"[^A-Za-z0-9]+", name) if w]
    if not words:
        return "PRJ"
    if len(words) >= 2:
        candidate = "".join(w[0] for w in words[:4]).upper()
    else:
        candidate = words[0][:4].upper()
    candidate = re.sub(r"[^A-Z0-9]", "", candidate)
    if not candidate or not candidate[0].isalpha():
        return "PRJ"
    return candidate[:10] if len(candidate) >= 2 else (candidate + "X")


async def allocate_key(session: AsyncSession, *, organization_id: UUID, base: str) -> str:
    """Find a free project key, appending a digit if the base is taken."""
    base = base.upper()[:10]
    taken = set(
        (
            await session.scalars(
                select(Project.key).where(Project.organization_id == organization_id)
            )
        ).all()
    )
    if base not in taken and base not in RESERVED_KEYS:
        return base
    for n in range(2, 100):
        candidate = f"{base[: 10 - len(str(n))]}{n}"
        if candidate not in taken:
            return candidate
    raise Conflict("Could not allocate a unique project key. Choose one explicitly.")


async def create_project(
    session: AsyncSession,
    *,
    organization_id: UUID,
    creator_id: UUID,
    name: str,
    key: str | None,
    description: str | None = None,
    status=None,
    lead_user_id: UUID | None = None,
    client_name: str | None = None,
    start_date=None,
    target_date=None,
    color: str | None = None,
    member_user_ids: list[UUID] | None = None,
) -> Project:
    """Create a project with its default board and initial membership.

    The creator and the lead are always members. Without that, a Project Manager
    could create a project and immediately lose sight of it, because their
    permissions are project-scoped and scope resolves through membership.
    """
    resolved_key = (
        await allocate_key(session, organization_id=organization_id, base=key)
        if key
        else await allocate_key(session, organization_id=organization_id, base=derive_key(name))
    )

    project = Project(
        organization_id=organization_id,
        key=resolved_key,
        name=name.strip(),
        description=description,
        lead_user_id=lead_user_id,
        client_name=client_name,
        start_date=start_date,
        target_date=target_date,
    )
    if status is not None:
        project.status = status
    if color:
        project.color = color
    session.add(project)
    await session.flush()

    for position, (slug, state_name, category, state_color) in enumerate(DEFAULT_WORKFLOW_STATES):
        session.add(
            WorkflowState(
                organization_id=organization_id,
                project_id=project.id,
                slug=slug,
                name=state_name,
                category=category,
                position=position,
                color=state_color,
            )
        )

    wanted = {creator_id, *(member_user_ids or [])}
    if lead_user_id:
        wanted.add(lead_user_id)
    await set_members(
        session,
        project=project,
        user_ids=list(wanted),
        organization_id=organization_id,
        actor_id=creator_id,
        always_keep={creator_id},
    )

    await session.flush()
    log.info("project_created", key=project.key, members=len(wanted))
    return project


async def set_members(
    session: AsyncSession,
    *,
    project: Project,
    user_ids: list[UUID],
    organization_id: UUID,
    actor_id: UUID,
    always_keep: set[UUID] | None = None,
) -> list[UUID]:
    """Replace the member list. Returns the resulting membership.

    Every id is verified to belong to the same organization first. Without that
    check, a crafted request could add a user from another tenant and hand them
    project-scoped access across the boundary — the one place where membership
    could be used to defeat tenant isolation.
    """
    wanted = set(user_ids) | (always_keep or set())
    if not wanted:
        wanted = set()

    if wanted:
        valid = set(
            (
                await session.scalars(
                    select(User.id).where(
                        User.id.in_(wanted),
                        User.organization_id == organization_id,
                        User.status != UserStatus.DEACTIVATED,
                    )
                )
            ).all()
        )
        if invalid := wanted - valid:
            raise ValidationError(
                "Some users are not active members of this organization.",
                code="invalid_member",
                details={"invalid_user_ids": [str(u) for u in sorted(invalid, key=str)]},
            )
        wanted = valid

    existing = set(
        (
            await session.scalars(
                select(ProjectMember.user_id).where(ProjectMember.project_id == project.id)
            )
        ).all()
    )

    for user_id in existing - wanted:
        member = await session.get(ProjectMember, {"project_id": project.id, "user_id": user_id})
        if member is not None:
            await session.delete(member)

    for user_id in wanted - existing:
        session.add(
            ProjectMember(
                project_id=project.id,
                user_id=user_id,
                organization_id=organization_id,
                added_by_user_id=actor_id,
            )
        )

    await session.flush()
    return sorted(wanted, key=str)


async def member_summaries(session: AsyncSession, project_id: UUID) -> list[dict]:
    rows = (
        await session.execute(
            select(
                User.id,
                User.full_name,
                User.email,
                User.job_title,
                User.avatar_url,
                User.status,
                ProjectMember.added_at,
            )
            .join(ProjectMember, ProjectMember.user_id == User.id)
            .where(ProjectMember.project_id == project_id)
            .order_by(User.full_name)
        )
    ).all()
    return [
        {
            "user_id": r.id,
            "full_name": r.full_name,
            "email": r.email,
            "job_title": r.job_title,
            "avatar_url": r.avatar_url,
            "status": r.status,
            "added_at": r.added_at,
        }
        for r in rows
    ]


async def is_member(session: AsyncSession, *, project_id: UUID, user_id: UUID) -> bool:
    return bool(
        await session.scalar(
            select(func.count())
            .select_from(ProjectMember)
            .where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        )
    )


async def task_counts(session: AsyncSession, project_id: UUID) -> tuple[int, int]:
    """(total, open) task counts for a project, in one grouped query."""
    from app.models.project import StateCategory

    row = (
        await session.execute(
            select(
                func.count(Task.id),
                func.count(Task.id).filter(WorkflowState.category != StateCategory.DONE),
            )
            .join(WorkflowState, WorkflowState.id == Task.state_id)
            .where(Task.project_id == project_id, Task.archived_at.is_(None))
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0)


async def get_states(session: AsyncSession, project_id: UUID) -> list[WorkflowState]:
    return list(
        await session.scalars(
            select(WorkflowState)
            .where(WorkflowState.project_id == project_id)
            .order_by(WorkflowState.position, WorkflowState.name)
        )
    )


async def default_state(session: AsyncSession, project_id: UUID) -> WorkflowState:
    state = await session.scalar(
        select(WorkflowState)
        .where(WorkflowState.project_id == project_id)
        .order_by(WorkflowState.position)
        .limit(1)
    )
    if state is None:  # pragma: no cover - a project always seeds its board
        raise NotFound("This project has no board columns configured.")
    return state


async def archive_project(session: AsyncSession, project: Project) -> None:
    from app.models.project import ProjectStatus

    project.status = ProjectStatus.ARCHIVED
    project.archived_at = utcnow()
