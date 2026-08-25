"""Startup verification that row-level security is actually in force.

This exists because of a failure mode that is invisible in testing: RLS policies
can be present, enabled, and completely inert. A role with SUPERUSER or
BYPASSRLS ignores every policy, and ``FORCE ROW LEVEL SECURITY`` binds only the
table *owner* - so pointing the application at the wrong role silently removes
the database half of tenant isolation while every endpoint keeps returning
correct-looking data (the application-level filter still works).

The check runs at startup, reports what it found, and refuses to boot in
production if the guarantee is not real.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

# Every table carrying a tenant_isolation policy. Kept in sync with the
# migrations by the smoke test, which fails if a tenant-scoped table is missing
# from this list - otherwise a new Phase 3 table could quietly go unprotected
# while startup still reported "rls_enforced".
PROTECTED_TABLES = (
    # Phase 1
    "users",
    "organizations",
    "audit_logs",
    "roles",
    # Phase 2a
    "projects",
    "project_members",
    "workflow_states",
    "epics",
    "sprints",
    "tasks",
    "task_assignees",
    "task_dependencies",
    "labels",
    "task_labels",
)


@dataclass(frozen=True, slots=True)
class RLSStatus:
    role: str
    is_superuser: bool
    bypasses_rls: bool
    tables_without_policy: tuple[str, ...]
    enforced: bool
    reason: str


async def check_rls(engine: AsyncEngine) -> RLSStatus:
    async with engine.connect() as conn:
        role_row = (
            await conn.execute(
                text(
                    "SELECT current_user, rolsuper, rolbypassrls "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
        role, is_superuser, bypasses = role_row

        rows = (
            await conn.execute(
                text(
                    """
                    SELECT c.relname,
                           c.relrowsecurity,
                           c.relforcerowsecurity,
                           count(p.polname) AS policies,
                           pg_get_userbyid(c.relowner) AS owner
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    LEFT JOIN pg_policy p ON p.polrelid = c.oid
                    WHERE n.nspname = 'public' AND c.relname = ANY(:tables)
                    GROUP BY c.relname, c.relrowsecurity, c.relforcerowsecurity, c.relowner
                    """
                ),
                {"tables": list(PROTECTED_TABLES)},
            )
        ).all()

    by_table = {r[0]: r for r in rows}
    missing: list[str] = []
    for table in PROTECTED_TABLES:
        row = by_table.get(table)
        if row is None:
            missing.append(f"{table} (table absent)")
            continue
        _, enabled, forced, policies, owner = row
        if not enabled or policies == 0:
            missing.append(f"{table} (rls={'on' if enabled else 'off'}, policies={policies})")
        elif owner == role and not forced:
            # The connecting role owns the table, and owners are exempt unless
            # RLS is forced. This is the subtle case the migration guards.
            missing.append(f"{table} (owned by {role} without FORCE)")

    if is_superuser:
        reason = f"role '{role}' is a SUPERUSER, which bypasses every RLS policy"
    elif bypasses:
        reason = f"role '{role}' has BYPASSRLS"
    elif missing:
        reason = "policies missing or unenforced on: " + ", ".join(missing)
    else:
        reason = f"enforced for role '{role}' on {len(PROTECTED_TABLES)} tables"

    return RLSStatus(
        role=role,
        is_superuser=bool(is_superuser),
        bypasses_rls=bool(bypasses),
        tables_without_policy=tuple(missing),
        enforced=not (is_superuser or bypasses or missing),
        reason=reason,
    )


async def verify_rls_or_fail(engine: AsyncEngine) -> RLSStatus:
    """Log the RLS status; abort startup in production when it is not real."""
    if not settings.enable_rls:
        log.warning(
            "rls_disabled_by_configuration",
            detail=(
                "ENABLE_RLS=false. Tenant isolation now rests entirely on "
                "application-level filtering."
            ),
        )
        return RLSStatus("-", False, False, (), False, "disabled by configuration")

    status = await check_rls(engine)
    if status.enforced:
        log.info("rls_enforced", role=status.role, tables=len(PROTECTED_TABLES))
        return status

    if settings.is_production:
        raise RuntimeError(
            f"Row-level security is not enforced: {status.reason}. "
            "Point DATABASE_URL at a role that is neither SUPERUSER nor "
            "BYPASSRLS, or set ENABLE_RLS=false to accept application-level "
            "isolation only."
        )

    log.warning(
        "rls_not_enforced",
        reason=status.reason,
        detail=(
            "Database-level tenant isolation is inactive. Application-level "
            "filtering still applies, but the second layer is not doing anything. "
            "This would abort startup in production."
        ),
    )
    return status
