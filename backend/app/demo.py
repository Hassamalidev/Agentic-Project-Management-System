"""Definition of the demo organization.

Single source of truth, shared by two consumers that must never disagree:

* ``app.cli.demo`` seeds it;
* ``app.api.v1.auth`` offers the credentials on the sign-in page.

If these drifted apart, the sign-in page would advertise accounts that do not
exist — so the constants live here rather than in either consumer.
"""

from __future__ import annotations

from dataclasses import dataclass

DEMO_SLUG = "northwind-demo"
DEMO_ORG_NAME = "Northwind Software"

# Deliberately weak and deliberately published: this exists to be handed out.
# The endpoint that serves it refuses to run in production, and the seeder is
# documented as development-only.
DEMO_PASSWORD = "demo-password-2026"


@dataclass(frozen=True, slots=True)
class DemoPerson:
    email: str
    full_name: str
    job_title: str
    role_slug: str
    role_name: str
    #: One line explaining what signing in as this person demonstrates. The
    #: point of the demo is the *differences* between roles, so each entry says
    #: what you would go and look at.
    summary: str


DEMO_PEOPLE: tuple[DemoPerson, ...] = (
    DemoPerson(
        "admin@example.com",
        "Ada Lovelace",
        "Engineering Director",
        "admin",
        "Admin",
        "Everything in the organization — but no HR data at all.",
    ),
    DemoPerson(
        "pm@example.com",
        "Grace Hopper",
        "Delivery Lead",
        "project_manager",
        "Project Manager",
        "Runs the project: plans sprints, staffs the team, moves any card.",
    ),
    DemoPerson(
        "dev@example.com",
        "Alan Turing",
        "Senior Engineer",
        "developer",
        "Developer",
        "Reads the whole board, can move only the cards assigned to them.",
    ),
    DemoPerson(
        "dev2@example.com",
        "Katherine Johnson",
        "Engineer",
        "developer",
        "Developer",
        "A second developer, useful for comparing workloads.",
    ),
    DemoPerson(
        "hr@example.com",
        "Mary Jackson",
        "People Operations",
        "hr",
        "HR",
        "No projects whatsoever — HR is isolated by the permission matrix.",
    ),
    DemoPerson(
        "client@example.com",
        "Hank Scorpio",
        "Northwind Bank",
        "client",
        "Client",
        "Read-only, their project only. No directory, no costs, nothing draggable.",
    ),
)

DEMO_EMAILS = frozenset(p.email for p in DEMO_PEOPLE)
