# AI-native project management for software houses

Multi-tenant project management with an RBAC foundation built for custom roles,
tenant isolation enforced at two layers, and an audit trail from day one.

**Phase 1 (foundation & auth) is complete and verified.** Phases 2–5 are not
started — see [the roadmap](#roadmap).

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
.venv/Scripts/python -m uvicorn app.main:app --port 8010 --reload

cd ../frontend && npm install && npm run dev           # http://localhost:5173
```

Register at http://localhost:5173/register. `EMAIL_BACKEND=console` prints
verification, reset and invite links to the backend's stdout — no email provider
needed to exercise the full flow.

> **Windows:** `--reload` is required. uvicorn only selects the event loop
> psycopg's async mode accepts when it is supervising a subprocess. Render runs
> Linux, so this is a development-only quirk.

---

## What Phase 1 does

**Authentication.** Argon2id passwords, 15-minute access tokens held in memory,
7-day refresh tokens in an httpOnly cookie. Rotation on every refresh with
family-based replay detection: presenting an already-rotated token revokes the
whole family. Email verification, password reset and invitations, all
single-use and expiring. Account lockout after repeated failures.

**Authorization.** 89 permissions as `resource:action`, each granted at a
*scope* that answers "over which rows?". Six built-in roles. Enforced at the
route, not in the UI — the UI mirrors the same check only to avoid offering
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

---

## Verifying it

```bash
cd backend
.venv/Scripts/python -m pytest tests/test_permissions.py -q
#  31 passed — permission matrix design guarantees, no database needed

.venv/Scripts/python tests/smoke_e2e.py --base-url http://127.0.0.1:8010 --log <server.log>
#  74 checks — registration, rotation, replay detection, invites, custom roles,
#  escalation guards, audit trail, tenant isolation, reset, logout
```

Browser-level, both roles, with screenshots (`npx playwright install chromium` once):

```bash
cd frontend && node e2e/ui-flow.mjs ./shots <server.log>
```

Direct proof that RLS is not decorative:

```bash
docker exec -i pm_db psql -U pm_app -d pm_dev -c "SELECT count(*) FROM users;"
# 0 — no tenant context set, so the policy matches nothing
```

---

## Documentation

| | |
|---|---|
| [001-architecture.md](docs/001-architecture.md) | Every decision, with the reasoning and the accepted costs |
| [002-erd.md](docs/002-erd.md) | Schema, ERD, and how row-level security is wired |
| [003-permission-matrix.md](docs/003-permission-matrix.md) | The matrix, where it is enforced, how to add a custom role |
| [004-deployment.md](docs/004-deployment.md) | Neon + Render + Vercel, and exactly where the free tiers bite |

Interactive API docs at `/docs` in development (disabled in production).

---

## Free-tier reality

The stack targets Neon + Render + Vercel free tiers. The consequences are
designed around rather than discovered:

- **Render sleeps after ~15 min idle** → 30–60s cold start. No free fix.
- **Neon compute suspends after ~5 min idle** → several-second first query.
  These two stack: the first request after a quiet period can take close to a
  minute.
- **512 MB RAM** → single worker; Argon2 tuned to 19 MiB per hash (OWASP floor)
  rather than the 64 MiB default, which would OOM under concurrent logins.
- **No background workers or cron** → email is a best-effort `BackgroundTask`.
  Phase 5's scheduled agents will need an external trigger.
- **Ephemeral filesystem** → Phase 2 attachments cannot use local disk.

Details and mitigations in [004-deployment.md](docs/004-deployment.md).

---

## Roadmap

- [x] **Phase 1** — Foundation & auth: RBAC, tenancy, audit log
- [ ] **Phase 2** — Projects, sprints, tasks, Kanban, time tracking, comments
- [ ] **Phase 3** — HR module, admin console, client portal
- [ ] **Phase 4** — Burndown, velocity, cumulative flow, workload heatmap
- [ ] **Phase 5** — Workflow automation agents (no LLM required; pluggable
      interface so Ollama can be added later without rewriting the logic)

Phase 1 reserved the vocabulary Phases 2–4 need, so those phases add grant
**rows**, not enum migrations.
