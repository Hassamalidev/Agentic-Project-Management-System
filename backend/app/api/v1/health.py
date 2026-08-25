"""Health and readiness endpoints.

``/health/live`` answers "is the process up" and never touches the database.
``/health/ready`` answers "can it serve traffic" and does hit the database - which
on Neon's free tier means it will also *wake* a suspended compute. Point uptime
monitors at ``/health/live``; poll ``/health/ready`` sparingly.
"""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db

router = APIRouter(tags=["health"])

_STARTED_AT = time.time()


@router.get("/health/live", summary="Liveness probe (no database access)")
async def liveness() -> dict[str, Any]:
    return {
        "status": "ok",
        "environment": settings.environment,
        "uptime_seconds": round(time.time() - _STARTED_AT, 1),
    }


@router.get("/health/ready", summary="Readiness probe (verifies database connectivity)")
async def readiness(
    response: Response, session: Annotated[AsyncSession, Depends(get_db)]
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        await session.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "status": "ok",
            "database": {"reachable": True, "latency_ms": latency_ms},
            "environment": settings.environment,
        }
    except SQLAlchemyError as exc:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "degraded",
            "database": {"reachable": False, "error": type(exc).__name__},
            "environment": settings.environment,
        }


@router.get("/health", summary="Alias for the liveness probe")
async def health() -> dict[str, Any]:
    return await liveness()
