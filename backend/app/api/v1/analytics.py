"""Project insights: everything the charts on the Insights tab are drawn from.

**Why this asks for `task:list` and not `report:read`.** The `report` resource is
reserved for Phase 4's cross-project reporting, and is deliberately *not* granted
to Developers. But this endpoint invents no information: every number on it is a
`COUNT` or `SUM` over exactly the task rows the caller could already fetch from
`GET /projects/{id}/board`, narrowed by the same scope predicate. Gating it
behind a permission the board does not need would hide a developer's own
burndown from them while leaving the underlying rows one request away - security
theatre that costs a real feature. So the rule is the honest one: if you may list
the tasks, you may see their totals.

One request, not twelve. A dashboard that fired a request per chart would spend
its whole budget on round trips, and the panels would disagree with each other
while they arrived. Every panel here is computed from one snapshot at one
instant.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Query
from sqlalchemy import and_

from app.api.deps import Authorized, require
from app.api.loaders import load_project
from app.core.security import utcnow
from app.models.task import Task
from app.permissions import scoping
from app.permissions.registry import Action, Resource
from app.schemas.analytics import (
    ActivityDay,
    AssigneeLoad,
    Burndown,
    BurndownPoint,
    CategorySlice,
    CycleBucket,
    EpicSlice,
    InsightsSummary,
    PrioritySlice,
    ProjectInsights,
    StateSlice,
    TrendPoint,
    TypeSlice,
    VelocityPoint,
)
from app.schemas.common import ErrorResponse
from app.services import analytics
from app.services import projects as project_service

log = structlog.get_logger(__name__)

router = APIRouter(
    tags=["insights"],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Permission denied"},
        404: {"model": ErrorResponse, "description": "Not found"},
    },
)


@router.get(
    "/projects/{project_id}/insights",
    response_model=ProjectInsights,
    summary="Every chart on the project's Insights tab, in one snapshot",
)
async def project_insights(
    project_id: uuid.UUID,
    auth: Annotated[Authorized, require(Resource.TASK, Action.LIST)],
    sprint_id: Annotated[
        uuid.UUID | None,
        Query(description="Narrow the breakdowns to one sprint. Time series stay project-wide."),
    ] = None,
    epic_id: Annotated[uuid.UUID | None, Query(description="Narrow to one epic.")] = None,
) -> ProjectInsights:
    project = await load_project(auth, project_id)
    states = await project_service.get_states(auth.db, project.id)

    now = utcnow()
    today = now.date()

    # The same predicate the board builds, plus the two exclusions that make a
    # roll-up meaningful: archived work is gone, and a subtask is part of its
    # parent rather than a card of its own.
    base = and_(
        scoping.task_filter(
            auth.scope, user_id=auth.user.id, organization_id=auth.organization_id
        ),
        Task.project_id == project.id,
        Task.archived_at.is_(None),
        Task.parent_id.is_(None),
    )

    where = base
    if sprint_id is not None:
        where = and_(where, Task.sprint_id == sprint_id)
    if epic_id is not None:
        where = and_(where, Task.epic_id == epic_id)

    summary = await analytics.summary_row(auth.db, where=where, today=today, now=now)
    summary["blocked_tasks"] = await analytics.blocked_count(auth.db, where=where)

    cycle_buckets, median_cycle, median_lead = await analytics.cycle_time(
        auth.db, where=where, now=now
    )
    summary["median_cycle_days"] = median_cycle
    summary["median_lead_days"] = median_lead

    # Trend, activity and burndown read history, so they always run against the
    # whole project: a sprint filter would truncate the very window they exist to
    # show, and a "last 12 weeks" chart that only covers the current sprint is
    # worse than no chart.
    trend = await analytics.trend(auth.db, where=base, today=today)
    completed_in_window = sum(point["completed"] for point in trend)
    summary["weekly_throughput"] = round(completed_in_window / max(len(trend), 1), 2)

    burndown_raw = await analytics.burndown(
        auth.db, where=base, project_id=project.id, today=today
    )

    payload = ProjectInsights(
        project_id=project.id,
        generated_at=now,
        summary=InsightsSummary(**summary),
        by_state=[
            StateSlice(**slice_)
            for slice_ in await analytics.by_state(auth.db, where=where, states=states)
        ],
        by_category=[
            CategorySlice(**slice_)
            for slice_ in await analytics.by_category(auth.db, where=where)
        ],
        by_type=[
            TypeSlice(**slice_) for slice_ in await analytics.by_type(auth.db, where=where)
        ],
        by_priority=[
            PrioritySlice(**slice_)
            for slice_ in await analytics.by_priority(auth.db, where=where, today=today)
        ],
        by_assignee=[
            AssigneeLoad(**row)
            for row in await analytics.by_assignee(auth.db, where=where, today=today)
        ],
        by_epic=[EpicSlice(**row) for row in await analytics.by_epic(auth.db, where=where)],
        velocity=[
            VelocityPoint(**row)
            for row in await analytics.velocity(auth.db, where=base, project_id=project.id)
        ],
        burndown=_burndown(burndown_raw),
        trend=[TrendPoint(**point) for point in trend],
        activity=[
            ActivityDay(**day)
            for day in await analytics.activity(auth.db, where=base, today=today)
        ],
        cycle_time=[CycleBucket(**bucket) for bucket in cycle_buckets],
    )

    log.debug(
        "insights_served",
        project=project.key,
        scope=auth.scope.value,
        tasks=payload.summary.total_tasks,
    )
    return payload


def _burndown(raw: dict | None) -> Burndown | None:
    if raw is None:
        return None
    return Burndown(
        sprint_id=raw["sprint_id"],
        sprint_name=raw["sprint_name"],
        status=raw["status"],
        start_day=raw["start_day"],
        end_day=raw["end_day"],
        committed_points=raw["committed_points"],
        scope_points=raw["scope_points"],
        days=[BurndownPoint(**day) for day in raw["days"]],
    )


__all__ = ["router"]
