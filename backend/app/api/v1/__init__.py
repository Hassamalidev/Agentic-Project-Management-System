"""Version 1 of the HTTP API."""

from fastapi import APIRouter

from app.api.v1 import audit, auth, health, organizations, roles, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(organizations.router)
api_router.include_router(audit.router)

# Health probes live outside the versioned prefix; see app.main.
health_router = health.router

__all__ = ["api_router", "health_router"]
