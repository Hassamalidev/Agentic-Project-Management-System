# Deployment & free-tier constraints

Everything here runs on free tiers. This document is mostly about where those
tiers bite, so decisions get made deliberately rather than discovered in
production.

## Topology

```
Browser
   │  (one origin, cookies are first-party)
   ▼
Vercel  app.vercel.app
   ├── /            → static SPA build
   └── /api/*       → rewrite → Render
                              │
                       Render  pm-api.onrender.com
                              │
                              ▼
                       Neon  ep-xxx-pooler.neon.tech
```

The Vercel rewrite is load-bearing. Without it the browser talks to two origins,
the refresh cookie becomes third-party, and it must be `SameSite=None`, at which
point Safari's ITP and Brave block it by default and a slice of users silently
lose their session. The rewrite costs one edge hop (~20–40 ms) and buys
first-party cookies plus no CORS preflight on every mutation.

---

## What will bite you

### Render free tier sleeps after ~15 minutes idle

The next request pays **30–60 seconds** of cold start. There is no free fix.
Options, honestly ranked:

1. Accept it. For internal tooling with a known user base this is usually fine.
2. Ping `/health/live` every 10 minutes from an external free scheduler
   (GitHub Actions cron, UptimeRobot). Against the spirit of the free tier and
   Render may throttle it, but it works.
3. Pay $7/month. This is the only clean fix.

`/health/live` never touches the database, so a keep-alive pinger does not also
keep Neon awake; point uptime monitors there, not at `/health/ready`.

### Neon compute auto-suspends after ~5 minutes idle

First query after a suspend takes several seconds. Mitigations in place:

- `pool_pre_ping=True` discards connections killed during suspension instead of
  surfacing them as request errors.
- `DB_POOL_RECYCLE=280` keeps connections below the idle cutoff.
- Small pool (`5 + 5`) because Neon's free tier caps connections.

A cold Render instance hitting a suspended Neon compute means the first request
after a quiet period can take close to a minute. This is the single worst
free-tier experience in the stack, and it is a stacking of two independent
sleeps.

### Neon free tier: 0.5 GB storage

`audit_logs` is the table that grows fastest, and Phase 2a added delivery events
to it (task moves, sprint transitions). It stores only changed fields, not whole
rows, which is the main reason this is not already a problem. A retention policy
(archive or delete entries older than N months) should land before the log
outgrows the tier.

### The Insights tab is the heaviest page on a cold stack

`GET /projects/{id}/insights` runs about a dozen grouped aggregates in one
request. That is deliberate, and far cheaper than a request per panel, but it
still means the first Insights load after a quiet period pays the Render cold
start *and* the Neon wake *and* twelve aggregates against a cold cache. Warm, it
is unremarkable.

Nothing needs doing about this today; if it ever does, the fix is a
`sprint_snapshots` table written when a sprint completes, so velocity and
burndown read rows instead of recomputing history. Not worth the write path
until measurement says so.

### Render free tier: 512 MB RAM, shared CPU

- `--workers 1`. A second worker roughly doubles the memory floor.
- Argon2 at 19 MiB per hash rather than the 64 MiB default. Ten concurrent
  logins at the default would be 640 MB, an instant OOM.

### No background workers, no cron

Render's free plan has neither. Consequences for later phases:

| Feature | Status on free tier |
|---|---|
| Transactional email | Works, via `BackgroundTask`, best-effort (Phase 1) |
| Notifications (Phase 2b) | **Needs an external trigger.** A GitHub Actions cron hitting an authenticated endpoint is the free option |
| Sprint burndown (Phase 2b) | Compute on request from `sprints.committed_points` and task timestamps, no scheduled job needed |
| Materialised view refresh (Phase 4) | Same. Prefer indexed queries over materialised views until measurement says otherwise |

### Ephemeral filesystem

Anything written to disk disappears on the next deploy, so attachments cannot
use local disk. **Decided: Cloudflare R2** (10 GB free, no egress fees) with
presigned uploads; the browser PUTs directly to R2 and the backend stores only
metadata, so file bytes never pass through the 512 MB instance. Implemented in
Phase 2b.

---

## Setting it up

### 1. Neon

Create a project. You get a connection string like:

```
postgresql://user:pass@ep-xxx-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require
```

Convert it for SQLAlchemy by inserting the driver:

```
postgresql+psycopg://user:pass@ep-xxx-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require
```

Use the **pooled** host (with `-pooler`). Alembic rewrites it to the direct
endpoint automatically, because transaction-mode PgBouncer cannot run the
session-level locks migrations need.

**Row-level security on Neon.** Neon's default role is not a superuser but *is*
the table owner, and `FORCE ROW LEVEL SECURITY` (set by the migration) does bind
the owner, so RLS works with a single role. Startup will log
`rls_enforced role=<your role> tables=14`.

For a stronger separation, create a reduced role in Neon's SQL editor:

```sql
CREATE ROLE pm_app WITH LOGIN PASSWORD '<generate one>' NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO pm_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO pm_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO pm_app;
-- So tables added in later phases are granted automatically:
ALTER DEFAULT PRIVILEGES FOR ROLE <owner> IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pm_app;
ALTER DEFAULT PRIVILEGES FOR ROLE <owner> IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO pm_app;
```

Then set `DATABASE_URL` to `pm_app` and `MIGRATION_DATABASE_URL` to the owner.

### 2. Render

Two routes, and the Blueprint is the better one.

**Blueprint (recommended).** New → Blueprint → point at the repo. The dashboard asks for **three values, and
only three**. Everything else is decided in `render.yaml`, generated by Render,
or derived from these:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Neon pooled URL with `+psycopg` inserted |
| `CORS_ORIGINS` | Your Vercel URL. Comma-separated for several |
| `CORS_REGEX` | Optional. A pattern for preview deployments, or blank |

`backend/tests/test_deploy_config.py` asserts that set, so a fourth required
setting cannot be added without someone deciding to.

**`FRONTEND_BASE_URL` is derived from the first `CORS_ORIGINS` entry.** It is
what builds the links inside emails, and in every deployment this app has, that
host is the same one the API is told to trust. Set it explicitly only if the two
genuinely differ.

**`CORS_REGEX` exists for preview deployments.** Vercel gives every branch its
own hostname, which a literal list cannot enumerate:

```
^https://pm-[a-z0-9-]+\.vercel\.app$
```

Starlette full-matches it against the whole `Origin` header, so a suffix like
`https://pm-x.vercel.app.evil.example` is refused with or without the anchors.
The mistake that does bite is a pattern that is too broad: `.*\.vercel\.app`
admits every project on Vercel, not just yours. Leave it blank if you do not
deploy previews.

**Email is off by default, and that is what makes three variables enough.** The
app boots, logs `email_delivery_disabled`, and the flows that need delivery
decline honestly rather than claiming a message is on its way:

| Flow | Without a provider |
|---|---|
| Password reset | "This server is not set up to send email." Identical for a real and an unknown address, so it still reveals nothing |
| Email verification | Same |
| Invitations | The account is created and the activation link is returned to the administrator who asked for it, to pass on by hand |

To turn delivery on, add `EMAIL_BACKEND` (`resend` or `brevo`), the matching API
key, and `EMAIL_FROM` as a verified sender. A backend named without its key
**refuses to boot** rather than dropping mail quietly.

**Or a Docker service.** `Dockerfile` sits at the repository root, which is
where Render (and Railway, Fly, and DigitalOcean's App Platform) looks by
default, so a Docker service needs no path settings. It builds only `backend/`;
`.dockerignore` keeps the context at a few hundred KB rather than shipping
`frontend/node_modules` to the daemon, and keeps every `.env` out of the image.

**A Docker service does not read `render.yaml`**, and that costs you a fourth
variable. `SECRET_KEY` is declared there as `generateValue: true`, so a
Blueprint deploy creates and persists one for you; a Docker service never sees
that line and the app will refuse to start without it. So on Docker, set:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Neon pooled URL with `+psycopg` |
| `CORS_ORIGINS` | Your Vercel URL |
| `CORS_REGEX` | Optional preview pattern |
| `SECRET_KEY` | `python -c "import secrets; print(secrets.token_urlsafe(64))"` |

Set it once and leave it. It signs every access token, so changing it signs
everyone out. This is the main reason to prefer the Blueprint: it is three
variables there and four here, and the fourth is the one you must not lose.

`SECRET_KEY` is generated by Render and persists across deploys. **Rotating it
invalidates every access token in circulation.**

Migrations and seeding run in the start command, not at build; Render's build
step has no database access. Seeding is idempotent.

### 3. Vercel

New Project → point at the repo → root directory `frontend`. It detects Vite.

**No environment variables.** Nothing under `frontend/src` reads
`import.meta.env`; the API base is the relative literal `/api/v1`, and the built
bundle contains no backend hostname at all. There is no `VITE_API_URL` to set,
and setting one has no effect. The single `VITE_BACKEND_ORIGIN` in
`vite.config.ts` configures `server.proxy`, which is the dev server, so it is a
no-op under `vite build` too.

**Edit `vercel.json` first** and put your Render hostname in the rewrite
destination. Getting this wrong is the most likely deployment failure: the SPA
loads, every API call 404s, and nothing in the browser console explains why.

That rewrite is why there is no API URL variable. It keeps the browser on one
origin, so the refresh cookie stays first-party; point the SPA straight at Render
and the cookie needs `SameSite=None`, which Safari and Brave drop by default.
The host is committed rather than configured because Vercel does not interpolate
environment variables into `vercel.json`.

**Do not put comments in `vercel.json`.** JSON has no comment syntax, and Vercel
validates the file against a closed schema: a `comment` key on a rewrite is
rejected outright with `rewrites[0] should NOT have additional property
comment`, and the deployment refuses to build. Explanations belong here.

### 3b. A showcase deployment, with demo logins

For a deployment whose purpose is to be clicked through, the sign-in page can
offer one-click roles instead of asking a visitor to register. Two steps, both
required; either alone does nothing.

**1. Put the demo data in the database.** The start command runs `seed`, which
creates the permissions and the six built-in roles and no users at all. The demo
organization comes from a different command, run once from your machine against
the deployed database:

```bash
cd backend
DATABASE_URL="<your neon url>" .venv/Scripts/python -m app.cli.manage seed-demo
# PowerShell: $env:DATABASE_URL="<url>"; .venv/Scripts/python -m app.cli.manage seed-demo
```

An environment variable beats the `.env` file, so this reaches Neon and not your
local database. Pass `--reset` to rebuild it later; that deletes only the
organization the seeder created.

**2. Let the API publish the logins.** Set `ALLOW_DEMO_ACCOUNTS=true`. Without
it, `GET /auth/demo-accounts` answers `enabled: false` in production and the
sign-in page shows nothing, however much demo data is in the database.

The flag exists so this is a decision rather than a consequence of the
environment. It is off in `render.yaml`, it is off by default in code, and a
deployment that turns it on says so in its startup logs
(`demo_accounts_published`). What you are agreeing to is six accounts with a
published password, reachable by anyone with the URL: everything any visitor
types is visible to every other visitor, and the database should hold nothing
you would mind losing.

To turn it off again, unset the flag. The accounts remain until you delete them.

---

### 4. Create the platform account

Super Admin has no organization, so there is no organization context in which to
authorize creating it; it cannot be done through the API. Run it against the
production database from your machine:

```bash
cd backend
DATABASE_URL="<neon url>" python -m app.cli.manage create-superadmin --email you@example.com
```

Omitting `--password` prompts, which keeps it out of shell history.

---

## Local development

```bash
# 1. Database (host port 5433: 5432 is often taken by a local Postgres install)
docker compose up -d db

# 2. Backend
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # POSIX: .venv/bin/python
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(64))"   # paste into SECRET_KEY
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m app.cli.manage seed
.venv/Scripts/python -m app.cli.manage seed-demo   # optional worked example
.venv/Scripts/python -m uvicorn app.main:app --port 8010 --reload --reload-dir app

# 3. Frontend
cd ../frontend
npm install
npm run dev            # http://localhost:5173
```

Open http://localhost:5173 and register. `EMAIL_BACKEND=console` prints
verification, reset and invite links to the backend's stdout; copy them from
there.

### The demo organization

`seed-demo` builds one organization with an account per role and a project with
a populated board, so the permission model can be compared side by side rather
than reasoned about. Every account uses the password `demo-password-2026`;
`admin@example.com`, `pm@example.com`, `dev@example.com`, `client@example.com`
and `hr@example.com` each see a different application.

It refuses to run if the demo organization already exists; pass `--reset` to
delete and rebuild it. That deletion is scoped to the one organization the
command created; the cascade takes its projects, tasks and users with it and
touches nothing else.

**Think before running it against a deployed database.** The accounts it creates
are ordinary users with real roles and a published password, so any database it
touches gains six known-password logins. That is unacceptable on a deployment
holding anything real, and exactly the point on a showcase deployment holding
nothing. See "A showcase deployment" below for the deliberate version.

**On Windows, `--reload` is required.** uvicorn selects `SelectorEventLoop` only
when supervising a subprocess, and psycopg's async mode refuses the Windows
default `ProactorEventLoop`. Without `--reload` every request fails with a
psycopg interface error. Render runs Linux, so this is development-only.

### Verifying it works

```bash
cd backend
.venv/Scripts/python -m pytest tests/ -q                        # 96 unit tests
.venv/Scripts/python tests/smoke_e2e.py --base-url http://127.0.0.1:8010 \
    --log /path/to/server.log                                   # 90 live checks
```

The smoke test reads verification and invite tokens out of the server log, so
point `--log` at wherever you redirected uvicorn's stdout.

Browser-level flow (needs `npx playwright install chromium` once):

```bash
cd frontend
node e2e/ui-flow.mjs ./shots /path/to/server.log
```

It registers, invites a developer, signs in as both, and screenshots each role's
view, including a Developer being refused at `/audit`.

---

## Health endpoints

| Path | Touches DB | Use for |
|---|---|---|
| `/health/live` | No | Uptime monitors, Render health check, keep-alive pings |
| `/health/ready` | Yes | Deploy verification. Reports DB latency, and **wakes a suspended Neon compute**, so poll it sparingly |
| `/health` | No | Alias for `/health/live` |

---

## Operational notes

- **Logs.** `LOG_JSON=true` in production; Render captures stdout. Every line
  carries a `request_id`, echoed to clients in the `X-Request-ID` header and in
  every error body; a user reporting "it failed" can hand over one string that
  finds the exact request.
- **`/docs` is disabled in production** (`docs_url=None` when
  `ENVIRONMENT=production`). `/openapi.json` stays available.
- **Startup aborts in production if RLS is not enforced.** If Render will not
  boot and the log says `Row-level security is not enforced`, the app is
  connecting as a superuser or `BYPASSRLS` role. Fix the role, or set
  `ENABLE_RLS=false` to consciously accept application-level isolation only.
