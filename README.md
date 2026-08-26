# AI-native project management for software houses

Multi-tenant project management with an RBAC foundation built for custom roles,
tenant isolation enforced at two layers, and an audit trail from day one.

**Phase 1 (auth & RBAC) and Phase 2a (delivery) are complete and verified.**
See [the roadmap](#roadmap).

```
/backend    FastAPI · SQLAlchemy 2 · Alembic · Postgres
/frontend   React 18 · Vite · TypeScript · TanStack Query
/docs       Architecture decisions, ERD, permission matrix, deployment
```

---

## Quick start

```bash
docker compose up -d db                    # Postgres on host port 5433

cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"        # POSIX: .venv/bin/python
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(64))"    # → SECRET_KEY
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m app.cli.manage seed
.venv/Scripts/python -m app.cli.manage seed-demo        # optional, see below
.venv/Scripts/python -m uvicorn app.main:app --port 8010 --reload --reload-dir app

cd ../frontend && npm install && npm run dev           # http://localhost:5173
```

### Signing in

`seed-demo` creates a worked example: one organization, an account per role,
and a project with a populated board, two epics and three sprints. Password for
every account is `demo-password-2026`:

| Sign in as | What that role sees |
|---|---|
| `admin@example.com` | Everything in the organization, but **no HR data** |
| `pm@example.com` | Runs the project: plans sprints, staffs the team |
| `dev@example.com` | Reads the whole board, can move only **their own** cards |
| `client@example.com` | Read-only, their project only, no directory or costs |
| `hr@example.com` | **No projects at all**. HR is isolated by the matrix |

The sign-in page offers these directly: **Use a demo account** lists all six and
signs you in with one click. That panel is served by
`GET /auth/demo-accounts`, which returns nothing when the demo organization has
not been seeded **and refuses outright in production**, so a real deployment can
never advertise them.

Signing in as the Developer and then the Client on the same board is the fastest
way to see the permission model doing real work. Re-run with `--reset` to
rebuild the demo organization from scratch.

Prefer starting empty? Register at http://localhost:5173/register instead.
`EMAIL_BACKEND=console` prints verification, reset and invite links to the
backend's stdout, so no email provider is needed to exercise the full flow.

**Forgotten passwords in development.** With the console backend selected, and
only outside production, `POST /auth/forgot-password` returns the reset URL in
its own response and the page renders it under a "Development only" heading. The
whole flow is then clickable with nothing configured and nothing leaving the
machine. Two independent conditions gate it, either of which closes it: the
environment must not be production, *and* the console backend must be the one
selected, so a real provider is never shadowed by a second copy of a live
credential. See `backend/tests/test_password_reset.py`, which fails if either
condition is weakened.

> `--reload-dir app` keeps the reloader off `tests/`. Without it, running the
> test suite restarts the dev server mid-run and drops in-flight requests.
>
> **Windows:** `--reload` is required. uvicorn only selects the event loop
> psycopg's async mode accepts when it is supervising a subprocess. Render runs
> Linux, so this is a development-only quirk.

---

## What is built

### Phase 2a: delivery

**Projects.** Membership-based access, per-project board configuration, and a
short key (`PAY`) behind human-readable task keys (`PAY-42`).

**Epics and sprints as independent dimensions.** A task optionally belongs to
one epic (*what*) and one sprint (*when*). An epic can span four sprints; a
sprint can pull from three epics. No sprint means backlog.

**Kanban board** with real drag-and-drop (dnd-kit), fractional card ranking,
per-column WIP limits, and optimistic moves that roll back with an explanation.

**Tasks** with types, priorities, story points, due dates, multiple assignees,
labels, one level of subtasks, and blocks/blocked-by dependencies with cycle
detection.

**Sprint lifecycle**: start (snapshots the commitment for burndown), complete
(rehomes unfinished work), one active sprint per project enforced in the schema.

**Insights**: eleven panels per project from a single `GET
/projects/{id}/insights`: a KPI row, two donuts (status and priority), the
delivery pipeline, sprint burndown against the ideal line, velocity as committed
versus delivered, weekly intake against throughput, work by type, cycle-time
distribution, team load, epic progress and a quarter-long completion heatmap.
Every aggregate runs through the same scope predicate the board uses, so a
roll-up can never total work its reader is not allowed to list.

### Phase 1: auth & RBAC

**Authentication.** Argon2id passwords, 15-minute access tokens held in memory,
7-day refresh tokens in an httpOnly cookie. Rotation on every refresh with
family-based replay detection: presenting an already-rotated token revokes the
whole family. Email verification, password reset and invitations, all
single-use and expiring. Account lockout after repeated failures.

**Authorization.** 89 permissions as `resource:action`, each granted at a
*scope* that answers "over which rows?". Six built-in roles. Enforced at the
route, not in the UI; the UI mirrors the same check only to avoid offering
buttons that would 403. Roles and grants live in the database, so adding a
custom role is an INSERT, not a deploy.

**Tenant isolation.** Application-level `organization_id` filtering, backed by
Postgres row-level security that fails closed. Startup verifies RLS is genuinely
in force and refuses to boot in production if it is not.

**Audit trail.** Every state-changing action with actor, timestamp, before/after
deltas, IP and request id. Append-only, secrets redacted, joins the caller's
transaction so a rolled-back action leaves no entry.

### The six roles

| Role | Reach |
|---|---|
| **Super Admin** | Every permission at `all` scope, across organizations. Created via CLI only |
| **Admin** | Owns one organization: users, roles, projects, settings. **No HR access** |
| **HR** | Employee records, leave, attendance, performance. **No project or task visibility** |
| **Project Manager** | Projects, sprints and delivery for projects they belong to |
| **Developer** | Reads their projects, updates tasks **assigned** to them |
| **Client** | Read-only, restricted to their projects. No time entries, costs or directory |

Full matrix: [docs/003-permission-matrix.md](docs/003-permission-matrix.md).

### The interface

Built on the **Spiced chai** palette: `#FDFBD4`, `#D47E30`, `#8D5A2B`,
`#825E34`, with warm neutrals derived from it rather than a generic grey ramp.
Fraunces for display, Instrument Sans for the interface, JetBrains Mono for task
keys, all self-hosted, no third-party font request. White surfaces with the
warmth kept in the ink and the accents. Light by default, with dark and
match-system in the toggle.

- **Command palette**: `⌘K` (or `/`) searches tasks and projects. Results are
  scope-filtered by the API, so search cannot leak across tenants.
- **My work**: the landing page, showing what is assigned to you, grouped into blocked,
  overdue, in progress and up next, across every project.
- **Kanban board**: drag-and-drop with optimistic moves; cards you cannot move
  are drawn locked rather than looking identical to ones you can.
- **Account settings**: edit your profile and change your password; the API had
  both since Phase 1 with no way to reach them.
- **Board filters**: search, "only mine", sprint and epic, all resolved
  server-side so a large board is never shipped in full and then discarded.
- **Insights**: charts drawn as inline SVG, no charting library. The board's
  own column colours fail the colour-blindness checks inside a chart (clay and
  olive collapse to ΔE 0.9 under protanopia), so the charts encode order as
  *lightness* on a single amber ramp instead of hue, and every panel carries a
  table view for the values.
- **Keyboard shortcuts**: `?` for the sheet, `g w` / `g p` to navigate.
- **Toasts, breadcrumbs, light/dark/system** throughout.

Design rationale and extension rules: [docs/006-design-system.md](docs/006-design-system.md).

---

## Verifying it

```bash
cd backend
.venv/Scripts/python -m pytest tests/ -q
#  96 passed: permission matrix guarantees, scope-to-SQL translation and the
#  gate on the development-only reset link. No database needed

.venv/Scripts/python tests/smoke_e2e.py    --base-url http://127.0.0.1:8010 --log <server.log>
#  90 checks: registration, rotation, replay detection, invites, custom roles,
#  escalation guards, audit trail, tenant isolation, reset, logout

.venv/Scripts/python tests/smoke_phase2.py --base-url http://127.0.0.1:8010 --log <server.log>
#  115 checks: projects, membership scope, epics/sprints as independent
#  dimensions, board, dependency cycles, sprint lifecycle, tenant isolation
```

Browser-level, with screenshots (`npx playwright install chromium` once):

```bash
cd frontend
npm run e2e:auth     -- <server.log>   # auth + RBAC, Admin vs Developer
npm run e2e:delivery -- <server.log>   # board, real drag-and-drop, scope enforcement
npm run e2e:demo                       # all five demo roles side by side
```

Direct proof that RLS is not decorative:

```bash
docker exec -i pm_db psql -U pm_app -d pm_dev -c "SELECT count(*) FROM users;"
# 0: no tenant context set, so the policy matches nothing
```

---

## Documentation

| | |
|---|---|
| [001-architecture.md](docs/001-architecture.md) | Every decision, with the reasoning and the accepted costs |
| [002-erd.md](docs/002-erd.md) | Schema, ERD, and how row-level security is wired |
| [003-permission-matrix.md](docs/003-permission-matrix.md) | The matrix, where it is enforced, how to add a custom role |
| [006-design-system.md](docs/006-design-system.md) | The Spiced chai palette, type, icons, and the rules that keep it coherent |
| [004-deployment.md](docs/004-deployment.md) | Neon + Render + Vercel, and exactly where the free tiers bite |
| [005-delivery-model.md](docs/005-delivery-model.md) | Projects, epics/sprints, the board, and what PROJECT/ASSIGNED scope means in SQL |

Interactive API docs at `/docs` in development (disabled in production).

---

## Free-tier reality

The stack targets Neon + Render + Vercel free tiers. The consequences are
designed around rather than discovered:

- **Render sleeps after ~15 min idle** → 30–60s cold start. No free fix.
- **Neon compute suspends after ~5 min idle** → several-second first query.
  These two stack: the first request after a quiet period can take close to a
  minute.
- **512 MB RAM** → single worker, Argon2 tuned to 19 MiB per hash (OWASP floor)
  rather than the 64 MiB default, which would OOM under concurrent logins.
- **No background workers or cron** → email is a best-effort `BackgroundTask`.
  Anything scheduled (Phase 2b notifications) needs an external trigger, such as
  a GitHub Actions cron hitting an authenticated endpoint.
- **Ephemeral filesystem** → Phase 2b attachments use Cloudflare R2 with
  presigned uploads, so file bytes never pass through Render.

Details and mitigations in [004-deployment.md](docs/004-deployment.md).

---

## Roadmap

- [x] **Phase 1**: foundation and auth, RBAC, tenancy, audit log
- [x] **Phase 2a**: Projects, epics, sprints, tasks, dependencies, Kanban board
- [ ] **Phase 2b**: Time tracking, comments with @mentions, notifications,
      attachments (Cloudflare R2), sprint burndown
- [ ] **Phase 3**: HR module, admin console, client portal
- [ ] **Phase 4**: Burndown, velocity, cumulative flow, workload heatmap

Phase 5 (agentic automation) is out of scope by decision.

Phase 1 reserved the permission vocabulary Phases 2–4 need, so later phases add
grant **rows**, not enum migrations.
#   A g e n t i c - P r o j e c t - M a n a g e m e n t - S y s t e m  
 