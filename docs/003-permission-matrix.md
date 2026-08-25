# Phase 1 — Permission matrix

## The shape

A **permission** is a `(resource, action)` pair, written `task:update`. There are
89 of them. The full vocabulary lives in `backend/app/permissions/registry.py`.

A **grant** is a permission plus a **scope**, which answers *over which rows?*

| Scope | Meaning |
|---|---|
| `own` | Rows whose subject is the actor — their own profile, their own leave request |
| `assigned` | Rows the actor is assigned to or participates in |
| `project` | Rows belonging to projects the actor is a member of |
| `organization` | Any row in the actor's own organization |
| `all` | Across every organization. Platform level. |

Scope is what makes one permission serve six roles. A Developer and a Project
Manager both hold `task:update` — at `assigned` and `project` respectively. The
alternative would be a vocabulary of `task:update_own`, `task:update_project`,
`task:update_any`, and route handlers back to branching on role names.

When a user holds several roles, the **widest scope wins**.

## Where it is enforced

Three places, in this order:

1. **Route level (the boundary).** Every endpoint declares what it needs:

   ```python
   @router.patch("/{user_id}/roles")
   async def update_user_roles(
       auth: Annotated[Authorized, require(Resource.ROLE, Action.ASSIGN,
                                          min_scope=Scope.ORGANIZATION)],
   ) -> UserRead:
   ```

   An under-privileged caller never reaches the function body. The 403 names the
   permission that was missing, which turns "it says forbidden" into an
   actionable bug report:

   ```json
   {"error": {"code": "permission_denied",
              "message": "This action requires the 'user:create' permission.",
              "details": {"required_permission": "user:create",
                          "required_scope": "organization",
                          "granted_scope": "none"}}}
   ```

2. **Query level (the rows).** `require(...)` hands back the scope actually
   granted, and the handler narrows its query with it. `Scope.ALL` sees every
   organization; anything narrower is pinned to the caller's own.

3. **Database level (the backstop).** Postgres RLS — see
   [002-erd.md](./002-erd.md#row-level-security).

The UI's `can()` helper mirrors the same comparison so a control is hidden
exactly when the server would refuse it. That is a usability affordance, not a
control: bypassing it in devtools reveals a button that returns 403.

## Resolution is per-request, not per-token

The access token carries role *slugs*, but the backend never trusts them for
authorization. Effective permissions are recomputed from the database on every
request — one indexed three-table join.

That buys immediate revocation: removing a role takes effect on the user's very
next call rather than whenever their 15-minute token happens to expire. If this
ever shows up in profiling, the fix is a short TTL cache keyed on
`(user_id, roles_updated_at)` — **not** moving grants into the JWT, which would
reintroduce exactly the staleness this avoids.

## Adding a custom role

This is the requirement that ruled out `if role == "admin"` checks. Creating a
role is an INSERT, not a deploy:

```http
POST /api/v1/roles
{
  "slug": "qa_engineer",
  "name": "QA Engineer",
  "grants": [
    {"permission": "task:read",      "scope": "project"},
    {"permission": "task:create",    "scope": "project"},
    {"permission": "task:update",    "scope": "assigned"},
    {"permission": "comment:create", "scope": "project"}
  ]
}
```

It takes effect on the assignee's next request. Two guards apply:

- **You cannot grant what you do not hold**, at a scope wider than your own.
  Without this, `role:create` would be equivalent to Super Admin. An Admin
  attempting to grant `employee:read` gets 403 `privilege_escalation` — because
  Admin has no HR access to give away.
- **`scope: "all"` is rejected with 422.** It crosses tenant boundaries and is
  seeded onto the built-in Super Admin role only.

## Design choices behind the built-in roles

**Admin has no HR access.** `employee:*`, `leave_request:*`, `attendance:*` and
`performance_review:*` are absent from the Admin grant list. An organization that
wants an HR-capable administrator assigns both roles to that person. Defaulting
the other way would make the Phase 3 isolation requirement unenforceable.

**HR has no delivery access.** No `project`, `epic`, `sprint`, `task`, `comment`
or `time_entry` grants at all.

**Developers keep `own`-scope leave and attendance.** That is self-service — a
developer filing their own leave request — not HR visibility. The unit tests
assert `<= own` for delivery roles on HR resources rather than "absent", so this
distinction is explicit rather than accidental.

**Client is read-only apart from commenting.** No `time_entry`, no user
directory, no audit log, and nothing above `project` scope. Whether a specific
comment is client-visible is a row-level concern for Phase 2's comment service —
the matrix decides *whether* they can read comments, not *which*.

**Admin cannot create or delete organizations.** Only `read`, `update` and
`manage` on their own. Tenant creation is self-service signup or a Super Admin
action.

**Super Admin is enumerated, not special-cased.** It holds all 89 permissions at
`all` scope as ordinary rows. There is no `if user.is_super_admin: return True`
anywhere in the checker, so the code path exercised for ordinary users is the
same one that runs for the most privileged. `is_platform_admin` is derived from
*holding an ALL-scoped grant*, not from a role name — so a custom platform role
behaves identically.

## Guard rails against lockout

- An Admin cannot change **their own** roles. Otherwise they could drop
  `admin` and leave the organization with nobody able to manage users.
- An Admin cannot suspend, deactivate or delete **their own** account.
- Deleting a role still assigned to users returns 409 with the count, rather
  than cascading the assignments away and silently stripping access.

## The matrix

Generated from the code registry with `python -m app.cli.manage show-matrix`,
and served live at `GET /api/v1/roles/matrix`. A dash means no grant at all.

```
permission                 super_admin   admin         hr            project_manag developer     client        
---------------------------------------------------------------------------------------------------------------
attachment:create          all           organization  -             project       project       -             
attachment:delete          all           organization  -             project       own           -             
attachment:list            all           organization  -             project       project       project       
attachment:read            all           organization  -             project       project       project       
attendance:approve         all           -             organization  -             -             -             
attendance:create          all           -             organization  -             own           -             
attendance:delete          all           -             organization  -             -             -             
attendance:list            all           -             organization  -             own           -             
attendance:read            all           -             organization  -             own           -             
attendance:update          all           -             organization  -             -             -             
audit_log:export           all           organization  -             -             -             -             
audit_log:list             all           organization  -             -             -             -             
audit_log:read             all           organization  -             -             -             -             
comment:create             all           organization  -             project       project       project       
comment:delete             all           organization  -             project       own           -             
comment:list               all           organization  -             project       project       project       
comment:read               all           organization  -             project       project       project       
comment:update             all           organization  -             project       own           -             
employee:create            all           -             organization  -             -             -             
employee:delete            all           -             organization  -             -             -             
employee:list              all           -             organization  -             -             -             
employee:manage            all           -             organization  -             -             -             
employee:read              all           -             organization  -             -             -             
employee:update            all           -             organization  -             -             -             
epic:create                all           organization  -             project       -             -             
epic:delete                all           organization  -             project       -             -             
epic:list                  all           organization  -             project       project       project       
epic:read                  all           organization  -             project       project       project       
epic:update                all           organization  -             project       -             -             
leave_request:approve      all           -             organization  -             -             -             
leave_request:create       all           -             organization  -             own           -             
leave_request:delete       all           -             organization  -             -             -             
leave_request:list         all           -             organization  -             own           -             
leave_request:read         all           -             organization  -             own           -             
leave_request:update       all           -             organization  -             own           -             
organization:create        all           -             -             -             -             -             
organization:delete        all           -             -             -             -             -             
organization:list          all           -             -             -             -             -             
organization:manage        all           organization  -             -             -             -             
organization:read          all           organization  -             -             -             -             
organization:update        all           organization  -             -             -             -             
performance_review:create  all           -             organization  -             -             -             
performance_review:delete  all           -             organization  -             -             -             
performance_review:list    all           -             organization  -             -             -             
performance_review:read    all           -             organization  -             -             -             
performance_review:update  all           -             organization  -             -             -             
permission:list            all           organization  -             -             -             -             
permission:read            all           organization  -             -             -             -             
project:create             all           organization  -             organization  -             -             
project:delete             all           organization  -             -             -             -             
project:list               all           organization  -             project       project       project       
project:manage             all           organization  -             project       -             -             
project:read               all           organization  -             project       project       project       
project:update             all           organization  -             project       -             -             
report:export              all           organization  organization  project       -             -             
report:list                all           organization  organization  project       -             project       
report:read                all           organization  organization  project       -             project       
role:assign                all           organization  -             -             -             -             
role:create                all           organization  -             -             -             -             
role:delete                all           organization  -             -             -             -             
role:list                  all           organization  -             -             -             -             
role:read                  all           organization  -             -             -             -             
role:update                all           organization  -             -             -             -             
sprint:create              all           organization  -             project       -             -             
sprint:delete              all           organization  -             project       -             -             
sprint:list                all           organization  -             project       project       project       
sprint:manage              all           organization  -             project       -             -             
sprint:read                all           organization  -             project       project       project       
sprint:update              all           organization  -             project       -             -             
system:manage              all           -             -             -             -             -             
system:read                all           organization  -             -             -             -             
task:assign                all           organization  -             project       -             -             
task:create                all           organization  -             project       project       -             
task:delete                all           organization  -             project       -             -             
task:list                  all           organization  -             project       project       project       
task:read                  all           organization  -             project       project       project       
task:update                all           organization  -             project       assigned      -             
time_entry:approve         all           organization  -             project       -             -             
time_entry:create          all           organization  -             own           own           -             
time_entry:delete          all           organization  -             own           own           -             
time_entry:list            all           organization  -             project       own           -             
time_entry:read            all           organization  -             project       own           -             
time_entry:update          all           organization  -             own           own           -             
user:create                all           organization  -             -             -             -             
user:delete                all           organization  -             -             -             -             
user:list                  all           organization  organization  organization  organization  -             
user:manage                all           organization  -             -             -             -             
user:read                  all           organization  organization  organization  organization  -             
user:update                all           organization  -             -             -             -
```

## Guarding the design

`backend/tests/test_permissions.py` asserts these claims directly — HR isolation,
client read-only, ALL-scope exclusivity, registry integrity, widest-scope
resolution. 31 tests, no database required. They exist because a one-line edit to
the registry can quietly widen access in a way no manual click-through would
catch.
