"""row-level security for the Phase 2a tables

Extends the tenant-isolation policy from ``a1b2c3d4e5f6`` to everything Phase 2a
added. Same shape as before:

    bypass is on  OR  organization_id = app.current_org

Every one of these tables carries ``organization_id`` directly - including the
join tables, which is exactly why it was denormalised onto them. A policy that
had to reach through ``tasks`` to find the tenant would mean a correlated
subquery on every row read of ``task_assignees``, which the board query touches
constantly.

Revision ID: d4e5f6a7b8c9
Revises: cddc400e5ba1
Create Date: 2026-08-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "cddc400e5ba1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BYPASS = "current_setting('app.bypass_rls', true) = 'on'"
CURRENT_ORG = "NULLIF(current_setting('app.current_org', true), '')::uuid"

TABLES = (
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


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # FORCE is what makes the policy bind the table owner too. Without it,
        # a deployment where the app connects as the owner (the default on Neon)
        # would have policies that look enabled and do nothing.
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING ({BYPASS} OR organization_id = {CURRENT_ORG})
            WITH CHECK ({BYPASS} OR organization_id = {CURRENT_ORG})
            """
        )


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
