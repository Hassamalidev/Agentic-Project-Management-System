"""recolour seeded defaults onto the warm palette

The first pass seeded off-palette colours: a Tailwind blue for projects and the
in-progress column, a purple for epics and in-review, a green for done. Each was
fine alone; together they gave one board seven competing hues.

Two separate jobs here, and missing either leaves the job half done:

1. **Existing rows** holding those exact defaults are rewritten. Nothing else is
   touched — a colour someone chose is theirs, and a migration that overwrote
   deliberate choices to enforce a house style would be the wrong kind of tidy.
   Matching the precise old default separates "never customised" from
   "customised to something we happen not to like".

2. **The column defaults themselves.** Changing ``server_default`` on the model
   does not alter the database; Postgres keeps the DEFAULT it was created with.
   Without the ALTER statements below, every *newly* created project would keep
   coming out blue no matter what the model says — which is exactly what
   happened on the first attempt at this migration.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-08-25
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "e5f6a7b8c9d0"
down_revision: str | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# table -> (old column default, new column default)
COLUMN_DEFAULTS = {
    "projects": ("#2563eb", "#8d5a2b"),
    "workflow_states": ("#94a3b8", "#a08d6b"),
    "epics": ("#7c3aed", "#825e34"),
    "labels": ("#64748b", "#8d7a58"),
}

# old default -> new swatch
STATE_RECOLOUR = {
    "#94a3b8": "#a08d6b",  # slate  -> sand
    "#64748b": "#8d7a58",  # slate  -> stone
    "#2563eb": "#b0703a",  # blue   -> clay
    "#a855f7": "#8d5a2b",  # purple -> cinnamon
    "#16a34a": "#6f7a3f",  # green  -> olive
}


def upgrade() -> None:
    conn = op.get_bind()

    for old, new in STATE_RECOLOUR.items():
        conn.execute(
            text("UPDATE workflow_states SET color = :new WHERE color = :old"),
            {"old": old, "new": new},
        )

    conn.execute(
        text("UPDATE projects SET color = :new WHERE color = :old"),
        {"old": "#2563eb", "new": "#8d5a2b"},
    )
    conn.execute(
        text("UPDATE epics SET color = :new WHERE color = :old"),
        {"old": "#7c3aed", "new": "#825e34"},
    )
    conn.execute(
        text("UPDATE labels SET color = :new WHERE color = :old"),
        {"old": "#64748b", "new": "#8d7a58"},
    )

    # The model's server_default is only a description of what the table should
    # have; this is what actually changes it.
    for table, (_old, new) in COLUMN_DEFAULTS.items():
        op.execute(f"ALTER TABLE {table} ALTER COLUMN color SET DEFAULT '{new}'")


def downgrade() -> None:
    conn = op.get_bind()

    for old, new in STATE_RECOLOUR.items():
        conn.execute(
            text("UPDATE workflow_states SET color = :old WHERE color = :new"),
            {"old": old, "new": new},
        )
    conn.execute(
        text("UPDATE projects SET color = :old WHERE color = :new"),
        {"old": "#2563eb", "new": "#8d5a2b"},
    )
    conn.execute(
        text("UPDATE epics SET color = :old WHERE color = :new"),
        {"old": "#7c3aed", "new": "#825e34"},
    )
    conn.execute(
        text("UPDATE labels SET color = :old WHERE color = :new"),
        {"old": "#64748b", "new": "#8d7a58"},
    )
    for table, (old, _new) in COLUMN_DEFAULTS.items():
        op.execute(f"ALTER TABLE {table} ALTER COLUMN color SET DEFAULT '{old}'")
