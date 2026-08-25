"""Writing the audit trail.

One entry point, :func:`record`, so there is exactly one place that decides what
an audit row looks like and exactly one place that redacts secrets. Callers pass
model instances or dicts; the diffing and redaction happen here.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog

log = structlog.get_logger(__name__)

# Never write these into the audit trail, whatever the caller passes.
REDACTED_FIELDS = frozenset(
    {
        "password",
        "password_hash",
        "new_password",
        "current_password",
        "token",
        "token_hash",
        "access_token",
        "refresh_token",
        "secret_key",
        "api_key",
    }
)
REDACTION_MARKER = "[redacted]"


def redact(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if data is None:
        return None
    return {
        k: (REDACTION_MARKER if k.lower() in REDACTED_FIELDS else _jsonable(v))
        for k, v in data.items()
    }


def _jsonable(value: Any) -> Any:
    """Coerce values JSONB cannot store directly (UUID, datetime, Enum)."""
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def snapshot(obj: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    """Pull a named subset of attributes off a model for before/after capture."""
    return redact({f: getattr(obj, f, None) for f in fields}) or {}


def diff(
    before: dict[str, Any] | None, after: dict[str, Any] | None
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Reduce a before/after pair to only the keys that actually changed.

    Storing whole rows makes the log unreadable and inflates Neon's 0.5 GB free
    tier fast. Only deltas are worth keeping.
    """
    if before is None or after is None:
        return before, after
    changed = [k for k in set(before) | set(after) if before.get(k) != after.get(k)]
    if not changed:
        return None, None
    return {k: before.get(k) for k in changed}, {k: after.get(k) for k in changed}


async def record(
    session: AsyncSession,
    *,
    action: str,
    resource_type: str,
    resource_id: str | UUID | None = None,
    organization_id: UUID | None = None,
    actor_user_id: UUID | None = None,
    actor_email: str | None = None,
    actor_label: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    request_id: str | None = None,
    only_changes: bool = True,
) -> AuditLog:
    """Append one audit entry to the current transaction.

    The row is added, not committed: it shares the caller's transaction, so an
    action that later rolls back does not leave a log entry claiming it happened.
    """
    b, a = redact(before), redact(after)
    if only_changes:
        b, a = diff(b, a)

    entry = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        actor_email=actor_email,
        actor_label=actor_label or (actor_email or "system"),
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        before=b,
        after=a,
        context=redact(context),
        ip_address=ip_address,
        user_agent=user_agent[:400] if user_agent else None,
        request_id=request_id,
    )
    session.add(entry)
    log.info(
        "audit",
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        actor=actor_email or "system",
        organization_id=str(organization_id) if organization_id else None,
    )
    return entry
