"""The only colours the application assigns.

Anywhere the system picks a colour on someone's behalf — a project, a board
column, an epic, a label — it picks from here.

The first pass seeded whatever looked reasonable in isolation: a Tailwind blue
for projects, a purple for epics, a red/purple/orange trio for labels. Each was
defensible alone; together on one board they produced seven competing hues and
the interface stopped reading as one product. These are all derived from the
brand four, so a board with a dozen labels still looks like a single palette.

Deliberately small. A ninth swatch would mean nine things claiming attention,
which is the problem this file exists to prevent.
"""

from __future__ import annotations

from typing import Final

# --- The brand four, for reference ---
CREAM: Final = "#fdfbd4"
AMBER: Final = "#d47e30"
CINNAMON: Final = "#8d5a2b"
CLOVE: Final = "#825e34"

# --- Derived working swatches ---
SAND: Final = "#a08d6b"  # faint, for backlog and low-emphasis marks
STONE: Final = "#8d7a58"  # muted neutral
CLAY: Final = "#b0703a"  # warm mid, between amber and cinnamon
OLIVE: Final = "#6f7a3f"  # the only green; means "finished"
BRICK: Final = "#a8563f"  # the only red; means "wrong" or "urgent"
BARK: Final = "#6f5330"  # deep, for contrast against the lighter warms

#: Offered wherever a colour is chosen. Ordered light to dark so a picker reads
#: as a ramp rather than a scatter.
SWATCHES: Final[tuple[str, ...]] = (
    SAND,
    STONE,
    AMBER,
    CLAY,
    CINNAMON,
    CLOVE,
    BARK,
    OLIVE,
    BRICK,
)

#: What a board column's dot means, keyed by category. The progression sand →
#: clay → olive reads as "not started, working, done" without a legend.
STATE_COLORS: Final[dict[str, str]] = {
    "todo": SAND,
    "in_progress": CLAY,
    "done": OLIVE,
}

DEFAULT_PROJECT_COLOR: Final = CINNAMON
DEFAULT_EPIC_COLOR: Final = CLOVE
DEFAULT_LABEL_COLOR: Final = STONE


def swatch_for(index: int) -> str:
    """Pick a swatch deterministically, for seeding sets of things."""
    return SWATCHES[index % len(SWATCHES)]
