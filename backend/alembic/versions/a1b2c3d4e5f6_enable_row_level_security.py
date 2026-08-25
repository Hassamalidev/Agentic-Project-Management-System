"""enable row level security for tenant isolation

Defense in depth behind the application's own ``organization_id`` filtering. If a
future query in Phase 2+ forgets its tenant filter, Postgres returns zero rows
rather than another tenant's data.

How it works
------------
``app.api.deps.get_principal`` sets two transaction-local variables on every
authenticated request:

    app.current_org  -> the caller's organization id (empty for platform users)
    app.bypass_rls   -> 'on' only for platform-scoped principals

Each policy below is::

    bypass is on  OR  organization_id = app.current_org

``current_setting(..., true)`` returns NULL when a variable was never set, and
``col = NULL`` is never true - so an unscoped connection sees nothing. The
failure mode is "no data", never "everyone's data".

FORCE ROW LEVEL SECURITY is required because the application connects as the
table owner (both in local Docker and on Neon), and owners are exempt from RLS
unless it is forced. That exemption is what would otherwise make these policies
decorative.

Consequence for migrations: Alembic also connects as the owner, so ``env.py``
sets ``app.bypass_rls = on`` for the migration connection. Any future data
backfill would otherwise silently touch zero rows.

Revision ID: a1b2c3d4e5f6
Revises: 6f7fec4122dc
Create Date: 2026-08-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "6f7fec4122dc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


BYPASS = "current_setting('app.bypass_rls', true) = 'on'"
CURRENT_ORG = "NULLIF(current_setting('app.current_org', true), '')::uuid"

# table -> the predicate that decides whether a row belongs to the current tenant
POLICIES: dict[str, str] = {
    # A tenant sees only its own users. Platform accounts (organization_id IS
    # NULL) are deliberately invisible to tenants.
    "users": f"organization_id = {CURRENT_ORG}",
    "organizations": f"id = {CURRENT_ORG}",
    "audit_logs": f"organization_id = {CURRENT_ORG}",
    # Built-in roles are shared: organization_id IS NULL means "available to
    # every tenant", so they must remain readable from inside any tenant.
    "roles": f"organization_id IS NULL OR organization_id = {CURRENT_ORG}",
}

# Not covered here: permissions (a global vocabulary with no tenant column),
# and refresh_tokens / verification_tokens / user_roles / role_permissions,
# which carry no organization_id and are only ever reached through an already
# tenant-checked user or role. Adding policies there would mean a correlated
# subquery on every row read - real cost for no additional isolation.


def upgrade() -> None:
    for table, predicate in POLICIES.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING ({BYPASS} OR ({predicate}))
            WITH CHECK ({BYPASS} OR ({predicate}))
            """
        )


def downgrade() -> None:
    for table in POLICIES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
