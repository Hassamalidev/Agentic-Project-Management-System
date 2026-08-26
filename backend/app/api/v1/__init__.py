"""Version 1 of the HTTP API."""

from fastapi import APIRouter

from app.api.v1 import (
    analytics,
    audit,
    auth,
    health,
    organizations,
    planning,
    projects,
    roles,
    tasks,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(organizations.router)
api_router.include_router(audit.router)
# Phase 2: delivery. planning and tasks declare their own full paths because
# their routes span both /projects/{id}/... and top-level /tasks, /sprints.
api_router.include_router(projects.router)
api_router.include_router(planning.router)
api_router.include_router(tasks.router)
api_router.include_router(analytics.router)

# Health probes live outside the versioned prefix; see app.main.
health_router = health.router

__all__ = ["api_router", "health_router"]
