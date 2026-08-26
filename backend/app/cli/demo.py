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

from datetime import UTC, date, datetime, time, timedelta

import structlog
from sqlalchemy import delete, select

from app.core.security import hash_password, utcnow
from app.demo import DEMO_ORG_NAME, DEMO_PASSWORD, DEMO_PEOPLE, DEMO_SLUG
from app.models.organization import Organization
from app.models.planning import Epic, Sprint, SprintStatus
from app.models.project import ProjectStatus, StateCategory
from app.models.rbac import Role, UserRole
from app.models.task import DependencyType, Label, Task, TaskLabel, TaskPriority, TaskType
from app.models.user import User, UserStatus
from app.palette import BRICK, CINNAMON, CLAY, CLOVE
from app.services import projects as project_service
from app.services import tasks as task_service

log = structlog.get_logger(__name__)

# Re-exported so existing callers keep working; defined in app.demo.
PEOPLE = tuple((p.email, p.full_name, p.job_title, p.role_slug) for p in DEMO_PEOPLE)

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

# (name, status, start offset in days from today, length in days)
# Four sprints already behind us: velocity is a trend, not a number, and one
# sprint's worth of history would draw a single bar.
# A contiguous fortnightly cadence back from the running sprint. Contiguous
# matters: a gap between two sprints shows up on the weekly flow chart as a dead
# week, which reads as a bug in the chart rather than as a quiet fortnight.
SPRINT_PLAN: tuple[tuple[str, SprintStatus, int, int], ...] = (
    ("Sprint 1", SprintStatus.COMPLETED, -77, 14),
    ("Sprint 2", SprintStatus.COMPLETED, -63, 14),
    ("Sprint 3", SprintStatus.COMPLETED, -49, 14),
    ("Sprint 4", SprintStatus.COMPLETED, -35, 14),
    ("Sprint 5", SprintStatus.COMPLETED, -21, 14),
    ("Sprint 6", SprintStatus.ACTIVE, -7, 14),
    ("Sprint 7", SprintStatus.PLANNED, 7, 14),
)

# Delivered work, generated rather than listed. Forty hand-written titles would
# be forty lines of noise; what the charts actually need is the *shape* of the
# history - a spread of cycle times with a believable tail, a velocity that
# wobbles, weeks that are busier than others. So the shape is described here and
# the titles are assembled from a small vocabulary.
#
# Everything is deterministic. Seeding twice must produce the same demo, or the
# screenshots in the docs would drift every time someone re-ran the command.
HISTORY_VERBS: tuple[str, ...] = (
    "Harden",
    "Instrument",
    "Migrate",
    "Document",
    "Refactor",
    "Backfill",
    "Optimise",
    "Retire",
)
HISTORY_SUBJECTS: tuple[str, ...] = (
    "the capture endpoint",
    "refund webhooks",
    "settlement export",
    "chargeback intake",
    "the payout ledger",
    "fraud scoring",
    "receipt delivery",
    "gateway failover",
    "the idempotency cache",
    "PCI evidence collection",
    "the reconciliation job",
)
#: Points, cycle length in days, and how many days after the sprint opened the
#: work was picked up. Cycled per sprint, offset by the sprint index, so no two
#: sprints deliver the same pattern.
HISTORY_SHAPE: tuple[tuple[int, float, int], ...] = (
    (3, 1.4, 0),
    (5, 3.2, 1),
    (2, 0.5, 0),
    (8, 6.8, 2),
    (1, 0.3, 3),
    (5, 2.1, 4),
    (3, 11.5, 1),
    (13, 8.0, 0),
    (2, 1.1, 6),
    (5, 4.5, 3),
    (8, 2.7, 5),
)
HISTORY_TYPES: tuple[TaskType, ...] = (
    TaskType.STORY,
    TaskType.TASK,
    TaskType.BUG,
    TaskType.STORY,
    TaskType.CHORE,
    TaskType.TASK,
    TaskType.STORY,
)
HISTORY_PRIORITIES: tuple[TaskPriority, ...] = (
    TaskPriority.MEDIUM,
    TaskPriority.HIGH,
    TaskPriority.MEDIUM,
    TaskPriority.LOW,
    TaskPriority.URGENT,
    TaskPriority.MEDIUM,
    TaskPriority.HIGH,
)
#: Points committed but not delivered, per completed sprint. A velocity chart
#: where every bar matches its commitment exactly is a chart nobody believes.
HISTORY_SHORTFALL: tuple[int, ...] = (5, 0, 8, 3, 2)

SUBTASKS: tuple[tuple[int, str], ...] = (
    (2, "Write 3DS integration tests"),
    (2, "Handle the frictionless path"),
    (4, "Document the signing scheme"),
)

LABELS: tuple[tuple[str, str], ...] = (
    ("security", BRICK),
    ("compliance", CLOVE),
    ("tech-debt", CLAY),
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
    org = Organization(name=DEMO_ORG_NAME, slug=DEMO_SLUG)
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
            ("Card payments", "Authorise, capture and secure card transactions.", CINNAMON),
            ("Refunds", "Full and partial refunds with a reconcilable audit trail.", CLAY),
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

    # Four completed sprints, one running, one planned. The finished ones exist
    # so the Insights tab has real history to draw: velocity needs several
    # sprints to be a trend rather than a number, and cycle time, weekly flow
    # and the completion heatmap all read a quarter back.
    today = date.today()
    sprints = []
    for name, status, start_offset, length in SPRINT_PLAN:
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
            sprint.completed_at = utcnow() + timedelta(days=start_offset + length)
        session.add(sprint)
        sprints.append(sprint)
    await session.flush()

    active_sprint = next(s for s in sprints if s.status == SprintStatus.ACTIVE)

    created: list[Task] = []
    for index, (
        title,
        task_type,
        priority,
        points,
        column,
        assignee_key,
        epic_index,
        due_in,
    ) in enumerate(TASKS):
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
        # Raised over the past fortnight rather than all in the same second.
        # Twelve cards created at one instant put a cliff on the weekly intake
        # chart that says more about the seeder than about the project.
        task.created_at = utcnow() - timedelta(days=1 + (index * 5) % 15, hours=index % 7)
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

    await _seed_delivery_history(
        session,
        org=org,
        project=project,
        states=states,
        sprints=sprints,
        users=users,
        epics=epics,
    )

    done_states = [s for s in states.values() if s.category == StateCategory.DONE]
    log.info(
        "demo_seeded",
        organization=org.slug,
        users=len(PEOPLE),
        tasks=len(created) + len(SUBTASKS),
        done_columns=len(done_states),
    )
    return {email: DEMO_PASSWORD for email, _, _, _ in PEOPLE}


async def _seed_delivery_history(
    session,
    *,
    org,
    project,
    states,
    sprints,
    users,
    epics,
) -> int:
    """Fill the completed sprints with work that was actually delivered.

    The board alone cannot feed the Insights tab. Velocity needs several sprints
    that each committed something and delivered something slightly different;
    cycle time needs a spread of durations with a believable long tail; the
    weekly flow and the completion heatmap read a full quarter back. None of
    that exists in a board seeded entirely at ``now``.

    Timestamps are written directly rather than through
    ``apply_state_transition``, which is the one place in this file that
    bypasses a service. It has to: that function stamps ``utcnow()`` by design,
    precisely so history cannot be rewritten through the API. Backdating is the
    demo seeder's business and nobody else's.
    """
    done_state = next(s for s in states.values() if s.category == StateCategory.DONE)
    completed = [s for s in sprints if s.status == SprintStatus.COMPLETED]
    assignees = ("dev", "dev2", "project_manager")
    now = utcnow()
    made = 0

    for sprint_index, sprint in enumerate(completed):
        opened = datetime.combine(sprint.start_date, time(9, 0), tzinfo=UTC)
        closes = datetime.combine(sprint.end_date, time(18, 0), tzinfo=UTC)
        delivered_points = 0

        # Two fewer items each sprint back, so the recent weeks look busier than
        # the old ones - a project warming up rather than a flat wall.
        count = 6 + sprint_index
        for item in range(count):
            shape_index = (sprint_index * 3 + item) % len(HISTORY_SHAPE)
            points, cycle_days, pickup = HISTORY_SHAPE[shape_index]

            started = opened + timedelta(days=pickup, hours=item % 5)
            finished = min(started + timedelta(days=cycle_days), closes)
            if finished > now:
                continue

            number = await task_service.next_task_number(session, project.id)
            title = (
                f"{HISTORY_VERBS[(sprint_index + item) % len(HISTORY_VERBS)]} "
                f"{HISTORY_SUBJECTS[(sprint_index * 4 + item) % len(HISTORY_SUBJECTS)]}"
            )
            task = Task(
                organization_id=org.id,
                project_id=project.id,
                number=number,
                title=title,
                type=HISTORY_TYPES[(sprint_index + item) % len(HISTORY_TYPES)],
                priority=HISTORY_PRIORITIES[(sprint_index * 2 + item) % len(HISTORY_PRIORITIES)],
                state_id=done_state.id,
                epic_id=epics[item % len(epics)].id,
                sprint_id=sprint.id,
                reporter_id=users["project_manager"].id,
                story_points=points,
                position=await task_service.position_for_append(session, state_id=done_state.id),
                # Raised a few days before the sprint opened: the intake line on
                # the weekly flow chart has to lead the throughput line.
                created_at=opened - timedelta(days=2 + (item * 3) % 13),
                updated_at=finished,
                started_at=started,
                completed_at=finished,
            )
            task.state = done_state
            session.add(task)
            await session.flush()

            await task_service.set_assignees(
                session,
                task=task,
                user_ids=[users[assignees[(sprint_index + item) % len(assignees)]].id],
                actor_id=users["project_manager"].id,
            )
            delivered_points += points
            made += 1

        # What the sprint set out to do. Higher than what landed, by a fixed
        # amount per sprint: the shortfall is the work that was carried out when
        # the sprint closed, exactly as POST /sprints/{id}/complete would leave
        # it.
        sprint.committed_points = delivered_points + HISTORY_SHORTFALL[
            sprint_index % len(HISTORY_SHORTFALL)
        ]
        sprint.committed_task_count = count + 1

    log.info("demo_history_seeded", tasks=made, sprints=len(completed))
    return made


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
        f"  Project {project_key} has 2 epics, 7 sprints (one running), a populated",
        "  board, a blocked task, subtasks, and a quarter of delivered work",
        "  behind it so the Insights tab has real history to chart.",
        "",
    ]
    return "\n".join(lines)
