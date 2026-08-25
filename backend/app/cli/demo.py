"""Seed a realistic demo organization.

    python -m app.cli.manage seed-demo

Creates one organization with an account for each role, a project with a
populated board, two sprints and two epics. The point is to make the *role
differences* explorable: sign in as the Developer and the Client and compare
what the same board looks like.

Everything goes through the same service functions the API uses, so the demo
data cannot drift from what the application would actually produce.
"""

from __future__ import annotations

from datetime import date, timedelta

import structlog
from sqlalchemy import delete, select

from app.core.security import hash_password, utcnow
from app.models.organization import Organization
from app.models.planning import Epic, Sprint, SprintStatus
from app.models.project import ProjectStatus, StateCategory
from app.models.rbac import Role, UserRole
from app.models.task import DependencyType, Label, Task, TaskLabel, TaskPriority, TaskType
from app.models.user import User, UserStatus
from app.services import projects as project_service
from app.services import tasks as task_service

log = structlog.get_logger(__name__)

DEMO_SLUG = "northwind-demo"
DEMO_PASSWORD = "demo-password-2026"

PEOPLE: tuple[tuple[str, str, str, str], ...] = (
    ("admin@example.com", "Ada Lovelace", "Engineering Director", "admin"),
    ("pm@example.com", "Grace Hopper", "Delivery Lead", "project_manager"),
    ("dev@example.com", "Alan Turing", "Senior Engineer", "developer"),
    ("dev2@example.com", "Katherine Johnson", "Engineer", "developer"),
    ("hr@example.com", "Mary Jackson", "People Operations", "hr"),
    ("client@example.com", "Hank Scorpio", "Northwind Bank", "client"),
)

# (title, type, priority, points, column, assignee key, epic index, due in days)
# Due offsets are relative to today: negatives are already overdue, which is
# what makes the "needs attention" grouping on My work show real content.
TASKS: tuple[
    tuple[str, TaskType, TaskPriority, int | None, str, str | None, int, int | None], ...
] = (
    ("Card capture endpoint", TaskType.STORY, TaskPriority.HIGH, 5, "done", "dev", 0, -12),
    ("Tokenise PANs at rest", TaskType.STORY, TaskPriority.URGENT, 8, "done", "dev2", 0, -9),
    ("3DS challenge flow", TaskType.STORY, TaskPriority.HIGH, 8, "in_review", "dev", 0, 2),
    (
        "Retry policy for gateway timeouts",
        TaskType.TASK,
        TaskPriority.MEDIUM,
        3,
        "in_progress",
        "dev2",
        0,
        1,
    ),
    (
        "Webhook signature verification",
        TaskType.TASK,
        TaskPriority.HIGH,
        5,
        "in_progress",
        "dev",
        0,
        -1,
    ),
    (
        "Refund API returns 500 on partial",
        TaskType.BUG,
        TaskPriority.URGENT,
        2,
        "todo",
        "dev2",
        1,
        -2,
    ),
    (
        "Partial refund calculation",
        TaskType.STORY,
        TaskPriority.MEDIUM,
        5,
        "todo",
        "project_manager",
        1,
        5,
    ),
    ("Refund audit trail", TaskType.TASK, TaskPriority.LOW, 3, "backlog", None, 1, None),
    (
        "Settlement reconciliation report",
        TaskType.STORY,
        TaskPriority.MEDIUM,
        13,
        "backlog",
        None,
        1,
        None,
    ),
    ("Upgrade payment SDK to v4", TaskType.CHORE, TaskPriority.LOW, 2, "backlog", None, -1, None),
    (
        "Spike: Apple Pay feasibility",
        TaskType.SPIKE,
        TaskPriority.LOWEST,
        3,
        "backlog",
        "project_manager",
        -1,
        14,
    ),
    (
        "Rate-limit the capture endpoint",
        TaskType.TASK,
        TaskPriority.MEDIUM,
        3,
        "backlog",
        "dev",
        0,
        None,
    ),
)

SUBTASKS: tuple[tuple[int, str], ...] = (
    (2, "Write 3DS integration tests"),
    (2, "Handle the frictionless path"),
    (4, "Document the signing scheme"),
)

LABELS: tuple[tuple[str, str], ...] = (
    ("security", "#dc2626"),
    ("compliance", "#7c3aed"),
    ("tech-debt", "#ea580c"),
)


async def demo_exists(session) -> Organization | None:
    return await session.scalar(select(Organization).where(Organization.slug == DEMO_SLUG))


async def wipe_demo(session, org: Organization) -> None:
    """Remove the demo organization and everything under it.

    Only ever touches the one organization created by this command; the
    foreign keys cascade the rest.
    """
    await session.execute(delete(Organization).where(Organization.id == org.id))
    await session.flush()
    log.info("demo_organization_removed", slug=DEMO_SLUG)


async def seed_demo(session) -> dict[str, str]:
    """Build the demo organization. Returns the credentials to print."""
    org = Organization(name="Northwind Software", slug=DEMO_SLUG)
    session.add(org)
    await session.flush()

    roles = {
        r.slug: r
        for r in (await session.scalars(select(Role).where(Role.organization_id.is_(None)))).all()
    }
    missing = {slug for _, _, _, slug in PEOPLE} - set(roles)
    if missing:  # pragma: no cover - seeding order guard
        raise RuntimeError(f"Built-in roles missing: {sorted(missing)}. Run 'seed' first.")

    password_hash = hash_password(DEMO_PASSWORD)
    users: dict[str, User] = {}
    for email, full_name, job_title, role_slug in PEOPLE:
        user = User(
            organization_id=org.id,
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            job_title=job_title,
            status=UserStatus.ACTIVE,
            is_email_verified=True,
            email_verified_at=utcnow(),
        )
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=roles[role_slug].id))
        users[role_slug if role_slug != "developer" else email.split("@")[0]] = user
    users["developer"] = users["dev"]

    # Everyone except HR is on the project. HR deliberately is not: their role
    # grants no project permissions at all, so membership would be meaningless.
    members = [
        users["admin"].id,
        users["project_manager"].id,
        users["dev"].id,
        users["dev2"].id,
        users["client"].id,
    ]
    project = await project_service.create_project(
        session,
        organization_id=org.id,
        creator_id=users["project_manager"].id,
        name="Payments Platform",
        key="PAY",
        description=("Card capture, 3-D Secure and refunds for the Northwind Bank integration."),
        status=ProjectStatus.ACTIVE,
        lead_user_id=users["project_manager"].id,
        client_name="Northwind Bank",
        start_date=date.today() - timedelta(days=40),
        target_date=date.today() + timedelta(days=50),
        member_user_ids=members,
    )

    states = {s.slug: s for s in await project_service.get_states(session, project.id)}

    label_rows = []
    for name, color in LABELS:
        label = Label(organization_id=org.id, project_id=project.id, name=name, color=color)
        session.add(label)
        label_rows.append(label)
    await session.flush()

    epics = []
    for index, (name, description, color) in enumerate(
        (
            ("Card payments", "Authorise, capture and secure card transactions.", "#2563eb"),
            ("Refunds", "Full and partial refunds with a reconcilable audit trail.", "#16a34a"),
        )
    ):
        epic = Epic(
            organization_id=org.id,
            project_id=project.id,
            key=f"{project.key}-E{index + 1}",
            name=name,
            description=description,
            color=color,
            position=index,
            target_date=date.today() + timedelta(days=30 * (index + 1)),
            owner_user_id=users["project_manager"].id,
        )
        session.add(epic)
        epics.append(epic)
    await session.flush()

    # Sprint 4 completed, Sprint 5 running, Sprint 6 planned - enough history
    # for the Phase 2b burndown to have something to draw.
    today = date.today()
    sprints = []
    for name, status, start_offset, length in (
        ("Sprint 4", SprintStatus.COMPLETED, -28, 14),
        ("Sprint 5", SprintStatus.ACTIVE, -7, 14),
        ("Sprint 6", SprintStatus.PLANNED, 7, 14),
    ):
        sprint = Sprint(
            organization_id=org.id,
            project_id=project.id,
            name=name,
            goal=f"{name} delivery goal",
            status=status,
            start_date=today + timedelta(days=start_offset),
            end_date=today + timedelta(days=start_offset + length),
        )
        if status != SprintStatus.PLANNED:
            sprint.started_at = utcnow() - timedelta(days=abs(start_offset))
        if status == SprintStatus.COMPLETED:
            sprint.completed_at = utcnow() - timedelta(days=14)
        session.add(sprint)
        sprints.append(sprint)
    await session.flush()

    active_sprint = sprints[1]

    created: list[Task] = []
    for title, task_type, priority, points, column, assignee_key, epic_index, due_in in TASKS:
        state = states[column]
        number = await task_service.next_task_number(session, project.id)
        task = Task(
            organization_id=org.id,
            project_id=project.id,
            number=number,
            title=title,
            type=task_type,
            priority=priority,
            state_id=state.id,
            epic_id=epics[epic_index].id if epic_index >= 0 else None,
            # Backlog columns stay out of the sprint, which is what makes the
            # backlog view non-empty.
            sprint_id=None if column == "backlog" else active_sprint.id,
            reporter_id=users["project_manager"].id,
            story_points=points,
            due_date=date.today() + timedelta(days=due_in) if due_in is not None else None,
            position=await task_service.position_for_append(session, state_id=state.id),
        )
        task.state = state
        await task_service.apply_state_transition(session, task=task, new_state=state)
        session.add(task)
        await session.flush()

        if assignee_key:
            await task_service.set_assignees(
                session,
                task=task,
                user_ids=[users[assignee_key].id],
                actor_id=users["project_manager"].id,
            )
        created.append(task)

    for parent_index, title in SUBTASKS:
        parent = created[parent_index]
        number = await task_service.next_task_number(session, project.id)
        state = states["todo"]
        subtask = Task(
            organization_id=org.id,
            project_id=project.id,
            number=number,
            title=title,
            type=TaskType.TASK,
            priority=TaskPriority.MEDIUM,
            state_id=state.id,
            parent_id=parent.id,
            epic_id=parent.epic_id,
            sprint_id=parent.sprint_id,
            reporter_id=users["dev"].id,
            position=await task_service.position_for_append(session, state_id=state.id),
        )
        subtask.state = state
        session.add(subtask)
    await session.flush()

    # A couple of labels and one live blocker, so the board shows the states
    # that only appear with real relationships.
    for task, label in zip(created[:3], label_rows, strict=False):
        session.add(TaskLabel(task_id=task.id, label_id=label.id, organization_id=org.id))
    await task_service.add_dependency(
        session,
        source=created[6],  # Partial refund calculation
        target=created[5],  # blocks the refund bug
        dep_type=DependencyType.BLOCKS,
        actor_id=users["project_manager"].id,
    )

    # Snapshot the running sprint's commitment, exactly as POST /sprints/{id}/start does.
    count, _done, points_total, _dp = await task_service.points_summary(
        session, where=Task.sprint_id == active_sprint.id
    )
    active_sprint.committed_task_count = count
    active_sprint.committed_points = int(points_total or 0)

    done_states = [s for s in states.values() if s.category == StateCategory.DONE]
    log.info(
        "demo_seeded",
        organization=org.slug,
        users=len(PEOPLE),
        tasks=len(created) + len(SUBTASKS),
        done_columns=len(done_states),
    )
    return {email: DEMO_PASSWORD for email, _, _, _ in PEOPLE}


def describe(project_key: str = "PAY") -> str:
    """The credentials block printed after seeding."""
    lines = [
        "",
        "  Demo organization: Northwind Software",
        f"  Password for every account: {DEMO_PASSWORD}",
        "",
        "  ROLE               EMAIL                 WHAT THEY SEE",
        "  " + "-" * 74,
    ]
    notes = {
        "admin": "everything in the org, no HR data",
        "project_manager": "runs the project; can plan sprints and staff the team",
        "developer": "reads the whole board, edits only their own cards",
        "hr": "no projects at all - HR data is isolated by the matrix",
        "client": "read-only, their project only, no costs or directory",
    }
    seen: set[str] = set()
    for email, _name, _title, role in PEOPLE:
        note = notes.get(role, "")
        if role in seen:
            note = "second developer, for workload comparisons"
        seen.add(role)
        lines.append(f"  {role:<18} {email:<21} {note}")
    lines += [
        "",
        f"  Project {project_key} has 2 epics, 3 sprints (one running), a populated",
        "  board, a blocked task and subtasks.",
        "",
    ]
    return "\n".join(lines)
