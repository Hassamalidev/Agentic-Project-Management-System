# ADR 001 — Phase 1 foundation

Decisions taken while building authentication, RBAC and the audit trail, with
the reasoning that would otherwise be lost. Each has a **status** so a future
reader knows what is settled and what was accepted under protest.

---

## 1. Multi-tenant, shared database

**Status:** decided (you chose this)

One Neon database. Every tenant-scoped table carries `organization_id`, enforced
by an application-level filter and Postgres RLS.

Schema-per-tenant was rejected for free-tier reasons: Alembic would have to run
`upgrade head` once per schema on every deploy, and Render's free build/start
window makes that fragile as tenants accumulate.

Single-tenant was rejected because it makes the Super Admin role meaningless and
retrofitting tenancy later means altering ~25 tables, backfilling, and re-auditing
every query.

**Cost accepted:** one extra FK and index per table, and the discipline of
filtering on it in every Phase 2 query.

---

## 2. Access token in memory, refresh token in an httpOnly cookie

**Status:** decided

- Access token: 15 minutes, returned in the response body, held in a JavaScript
  module variable. Never in `localStorage`. An XSS payload cannot read it out of
  storage, and it dies with the tab.
- Refresh token: 7 days, `httpOnly`, `Secure`, `SameSite=Lax`, scoped to
  `Path=/api/v1/auth` so it is not attached to ordinary API calls.

A page reload has no access token but still has the cookie, so the app silently
re-authenticates on mount. That is why reload does not log you out despite
nothing being persisted in storage.

Concurrent 401s share a single in-flight refresh. Without that, ten parallel
requests would fire ten refreshes, and since tokens rotate, nine would look like
replays and log the user out — a self-inflicted denial of service.

---

## 3. Refresh token rotation with family-based replay detection

**Status:** decided

Every refresh issues a new token and revokes the presented one. Tokens from one
login share a `family_id`.

If an already-revoked token is presented, either the client raced itself or a
stolen token is being replayed. **These are indistinguishable**, so the entire
family is revoked and the user signs in again. Choosing safety over convenience
here is deliberate; the audit log records `auth.refresh_reuse_detected` so a real
attack is visible afterwards.

---

## 4. Access tokens are checked against their session

**Status:** decided during implementation, after a test caught the gap

A stateless JWT stays valid until it expires. That meant logout and password
reset left the current access token usable for up to 15 minutes — so "sign out
everywhere" was not true.

The JWT carries its refresh family id (`sid`). `get_principal` verifies the
family still has a live token, and rejects with `session_revoked` otherwise. Cost
is one indexed lookup per request, on top of the permission join already being
done.

This is the classic stateless-JWT trade. Given that permissions are already
resolved per-request, keeping the token stateless bought nothing and cost
correctness.

---

## 5. Permissions are `(resource, action)` + scope, stored in the database

**Status:** decided

See [003-permission-matrix.md](./003-permission-matrix.md). The short version:
roles and grants are rows, so adding a custom role is an INSERT rather than a
deploy, and scope is what lets one permission mean different things to different
roles.

---

## 6. Argon2id with OWASP-minimum parameters

**Status:** decided, and this is a free-tier compromise worth knowing about

`argon2-cffi` directly, not `passlib` (semi-abandoned, and bcrypt 4.x broke its
backend detection).

Parameters: **19 MiB, t=2, p=1** — OWASP's floor. The library default of 64 MiB
per hash would let a handful of concurrent logins exhaust Render's 512 MB
instance. If you move to a paid instance, raise `ARGON2_MEMORY_KIB`; stored
hashes are upgraded transparently on next login via `check_needs_rehash`.

---

## 7. Rate limiting is an in-database account lockout

**Status:** accepted limitation

Eight consecutive failures locks an account for 15 minutes; success resets the
counter.

Proper rate limiting needs shared state, which means Redis, which is not
available on the free tiers chosen. This covers credential stuffing against a
single account. It does **not** cover a distributed attack spread across many
accounts. If that becomes a concern, Cloudflare in front of Vercel is the
free-tier answer.

---

## 8. Email is a pluggable interface, sent from a background task

**Status:** decided (you chose the pluggable option)

`EmailSender` protocol with `console`, `resend` and `brevo` implementations
selected by `EMAIL_BACKEND`. The console backend logs the whole message —
including the link — so the full auth flow is testable with no provider account.
It is **refused in production**, because silently dropping every password reset
is worse than failing to boot.

Delivery happens in a FastAPI `BackgroundTask` after the response is sent, so a
slow provider cannot stall signup. **This is best-effort:** on Render's free tier
the worker is the same process, so if the instance spins down mid-flight the mail
is lost. The UI offers a resend action rather than pretending otherwise. A real
queue needs a worker process, which the free tier does not provide.

---

## 9. Account enumeration: deliberately inconsistent

**Status:** decided, with the inconsistency intentional

- `/auth/forgot-password` and `/auth/resend-verification` always answer `202`,
  whether or not the address exists.
- `/auth/login` returns one message for both wrong-email and wrong-password, and
  burns the same hashing time on a missing account so timing does not leak.
- **`/auth/register` does disclose** that an address is taken (409).

The alternative for registration is pretending to succeed, which strands the real
owner with an account they cannot access and no explanation. For a B2B signup
flow that trade is not worth it. The disclosure is documented rather than
accidental.

---

## 10. Audit log is append-only, stores deltas, redacts secrets

**Status:** decided

One entry point, `app/services/audit.record()`, so there is exactly one place
that decides what an entry looks like and one place that redacts. Entries join
the caller's transaction — an action that rolls back leaves no log claiming it
happened.

Only changed fields are stored. Whole-row dumps are unreadable and would consume
Neon's 0.5 GB quickly. Secrets are stripped by field name before write; the smoke
test asserts no password or token value appears in the trail.

No update or delete endpoint exists. **This is a convention, not a database
constraint** — the app role holds `UPDATE` and `DELETE` on the table. Making it
truly immutable needs a trigger or a revoked grant, which is worth doing if the
log ever becomes compliance evidence.

---

## 11. `VARCHAR + CHECK` instead of Postgres `ENUM`

**Status:** decided

Adding a value to a real Postgres enum is restricted inside a transaction and
makes Alembic downgrades awkward. A CHECK constraint is a plain `ALTER`. Phase 2
and 3 will add task statuses, priorities and leave types — this will pay for
itself.

---

## 12. Two database roles

**Status:** decided during implementation, after discovering the layer was inert

`pm_app` (application, non-superuser, `NOBYPASSRLS`) and `pm` (owner, Alembic
only).

This was not the original design. Docker's `POSTGRES_USER` is a **superuser**,
and superusers bypass RLS unconditionally — `FORCE ROW LEVEL SECURITY` binds only
the table *owner*. The policies were present, enabled, and doing nothing, while
every endpoint returned correct-looking data because the application filter still
worked.

`app/core/rls_check.py` now verifies enforcement at startup and **refuses to boot
in production** if the guarantee is not real. A silent security regression is
worse than a loud failure.

---

## 13. psycopg 3, not asyncpg

**Status:** decided

Better wheel availability on new Python versions, first-class SQLAlchemy 2.0
async support, and it handles Neon's pooler cleanly.

One Windows wrinkle: psycopg's async mode refuses `ProactorEventLoop`, which is
the Windows default. `app/core/compat.py` requests `SelectorEventLoop` for CLI
and Alembic entry points, and uvicorn must be run with `--reload` locally (uvicorn
picks `SelectorEventLoop` only when supervising a subprocess). Render runs Linux,
so this is a development-only concern.

---

## What Phase 2 inherits

- `Resource` already reserves `project`, `epic`, `sprint`, `task`, `comment`,
  `attachment`, `time_entry`. Phase 2 adds **grant rows**, not enum migrations.
- New tenant-scoped tables need `organization_id`, an RLS policy in a migration,
  and the `ALTER DEFAULT PRIVILEGES` grant to `pm_app` is already in place.
- `Scope.PROJECT` and `Scope.ASSIGNED` are defined and returned by `require(...)`
  but nothing consumes them yet — there are no projects. Phase 2's first job is a
  `scoped_query` helper that turns a scope into a `WHERE` clause once, rather than
  per handler.
- **Always commit through `Principal.commit()`.** Tenant scoping is
  transaction-local and a bare `db.commit()` silently unscopes the session.
- **Never touch a lazily-loaded relationship in async code.** Use an explicit
  query (`load_roles` is the pattern). This produced three separate bugs during
  Phase 1.
