# Phase 2a — Delivery model

Projects, epics, sprints, tasks and the board, plus the piece Phase 1 designed
but could not exercise: what `PROJECT` and `ASSIGNED` scope actually mean.

## Hierarchy

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ PROJECTS : owns
    PROJECTS ||--o{ PROJECT_MEMBERS : "staffed by"
    USERS     ||--o{ PROJECT_MEMBERS : "member of"
    PROJECTS ||--o{ WORKFLOW_STATES : "board columns"
    PROJECTS ||--o{ EPICS   : "groups scope"
    PROJECTS ||--o{ SPRINTS : "groups time"
    PROJECTS ||--o{ TASKS   : contains
    PROJECTS ||--o{ LABELS  : defines

    EPICS   ||--o{ TASKS : "optionally groups"
    SPRINTS ||--o{ TASKS : "optionally schedules"
    WORKFLOW_STATES ||--o{ TASKS : "column"
    TASKS   ||--o{ TASKS : "parent of (one level)"
    TASKS   ||--o{ TASK_ASSIGNEES : "assigned to"
    USERS   ||--o{ TASK_ASSIGNEES : "assigned"
    TASKS   ||--o{ TASK_DEPENDENCIES : "blocks / relates to"
    TASKS   ||--o{ TASK_LABELS : tagged
    LABELS  ||--o{ TASK_LABELS : applied
```

### Epics and sprints are independent, not nested

This is the decision that shapes everything else. A task carries two nullable
foreign keys:

```
tasks.epic_id    -> what body of work is this part of?
tasks.sprint_id  -> when are we doing it?
```

Nesting them (a sprint belonging to an epic) makes the ordinary case impossible:
an epic that spans four sprints, or a sprint pulling work from three epics. Both
of those are asserted directly in `tests/smoke_phase2.py`.

Nullability carries meaning: **no sprint means backlog**, **no epic means
ungrouped**. Neither is an error state.

### Subtasks are one level deep

`tasks.parent_id` exists, but a subtask cannot itself have subtasks — enforced
on create and on update. Arbitrary nesting makes roll-ups, boards and burndown
ambiguous, and the tools that allowed it regret it.

### Task keys

Rendered as `<project.key>-<number>`, e.g. `PAY-42`. The number is stored, not
the formatted string, so renaming a project's key does not require rewriting
every task row.

Numbers come from a per-project counter allocated atomically:

```sql
UPDATE projects SET task_counter = task_counter + 1
WHERE id = :project RETURNING task_counter
```

One statement, so concurrent creates serialise on the row lock. Reading `MAX()`
and adding one would race.

### Board columns are data, not an enum

`workflow_states` is per-project, seeded with Backlog → To Do → In Progress →
In Review → Done. Teams rename, reorder, add and remove columns.

Each column carries a **category** (`todo` / `in_progress` / `done`). Burndown,
cycle time and "is this finished" all need to know which columns count as
started and which count as done, and column *names* change. The category is what
keeps those calculations working across arbitrary board layouts.

`tasks.started_at` and `tasks.completed_at` are written when a task first enters
an in-progress or done column, and `completed_at` is cleared if it moves back
out. Storing the timestamps rather than inferring them later means history stays
correct even after a column is renamed or recategorised.

### Card ordering

`tasks.position` is a float. Dropping a card between two others writes the
midpoint of their positions — one `UPDATE`, not a renumbering of the column.

Doubles run out of precision after roughly 50 consecutive splits in the same
gap, so `column_needs_rebalance()` checks before each move and
`rebalance_column()` renumbers onto clean multiples when needed.

The client sends the **two neighbours**, not an index or a computed rank:

```json
{ "state_id": "...", "previous_task_id": "...", "next_task_id": "..." }
```

`previous` is the card immediately above the drop point, `next` the one below.
Those names are deliberate: "before"/"after" read in opposite directions
depending on whether you are thinking about list order or visual position, and
an earlier iteration of this API had the schema description and the
implementation disagreeing about which was which.

Sending neighbours also means a concurrent move by a teammate merely reorders
the card rather than landing it somewhere random.

### Dependencies

Stored one-way (`source blocks target`). "Blocked by" is the same rows read from
the other end — storing both directions invites them to disagree.

Adding a `blocks` link runs a breadth-first walk of the existing graph; if it
would close a loop the request is refused with the offending path in
`details.cycle_task_ids`. Without that check, A blocks B blocks C blocks A is
accepted happily and then nothing in the chain can ever start, with no way for
the UI to explain why.

A task is only "blocked" by **unfinished** prerequisites. Counting raw links
would leave a card flagged as blocked forever once its prerequisite was done.

## What scope means, concretely

Phase 1 defined `PROJECT` and `ASSIGNED` but had no rows to apply them to.
`app/permissions/scoping.py` is where they become SQL — one file, so the
translation is written once rather than re-derived per handler.

| Scope | Projects | Tasks |
|---|---|---|
| `all` | every organization | every organization |
| `organization` | every project in the tenant | every task in the tenant |
| `project` | projects you are a member of | tasks on those projects |
| `assigned` | (collapses to membership) | tasks assigned to you **or reported by you** |
| `own` | (collapses to membership) | tasks you reported |
| `none` | nothing | nothing |

Two rules hold throughout:

1. **Every filter names `organization_id` explicitly.** RLS is the backstop, not
   the mechanism. `tests/test_scoping.py` asserts this for every resource and
   every scope.
2. **An unrecognised or absent scope yields `false()`.** The failure mode is
   always "sees nothing", never "sees everything". A tenant-scoped grant held by
   an account with no organization matches nothing rather than falling through.

### The reporter clause

`ASSIGNED` includes `reporter_id = me`. Without it, a Developer who files a bug
is locked out of their own task the moment they create it, because nobody has
picked it up yet.

### Read scope and write scope differ

A Developer holds `task:read` at `project` and `task:update` at `assigned`. A
naive implementation loads the row under the write scope and returns 404 for a
card the user can plainly see on their board — which reads as a bug.

So `load_task_for_write` loads under the caller's **read** scope, then tests the
**write** scope separately and returns a 403 that says exactly what is missing:

```json
{"error": {"code": "out_of_scope",
           "message": "Your 'task:update' permission is limited to assigned tasks.",
           "details": {"required_permission": "task:update",
                       "granted_scope": "assigned"}}}
```

`GET /tasks/{id}` also returns `can_edit`, computed by running the caller's own
write scope against that exact row. The UI disables controls from it, so a
Developer sees a read-only panel for a teammate's card and a full editor for
their own — without reimplementing scope rules client-side.

The board does the same per card: `canMoveTask()` mirrors `task_filter`'s
`ASSIGNED` case, so a card that would be refused is not draggable at all rather
than draggable-then-403.

## Project membership

Membership is what makes project scope concrete. It is deliberately **binary** —
you are a member or you are not.

A user's organization-level role governs *what* they can do; membership governs
*where*. The alternative (a role override per project, so someone is PM on one
project and a Developer on another) means effective permissions stop being a
per-request constant and become per-row, which is a substantially more expensive
checker. If that requirement arrives, the migration is a nullable `role_id` on
`project_members` plus a project-aware branch in the checker — the tables do not
change.

Two consequences worth knowing:

- **The creator and the lead are always members.** Otherwise a Project Manager
  could create a project and immediately lose sight of it, since their access is
  project-scoped.
- **Membership is verified against the organization.** `set_members` refuses any
  user id from another tenant. This is the one place where membership could
  otherwise be used to hand out cross-tenant access.

## Sprints

At most one active sprint per project, enforced by a partial unique index rather
than a service-layer check — so two concurrent "start sprint" calls cannot slip
both through:

```sql
CREATE UNIQUE INDEX uq_sprints_one_active_per_project
    ON sprints (project_id) WHERE status = 'active';
```

**Starting** a sprint snapshots `committed_points` and `committed_task_count`.
Burndown needs a fixed baseline; without the snapshot, adding scope mid-sprint
moves the ideal line and the chart always looks on track.

**Completing** a sprint rehomes unfinished work to a named sprint or back to the
backlog. Leaving it attached to a closed sprint would corrupt velocity, which is
measured as points *completed* per sprint.

## Deletion is soft where history matters

| Action | Effect |
|---|---|
| Delete project | Archived. A hard delete would cascade away every task and the history velocity and cycle time are built from |
| Delete task | Archived (`archived_at`) |
| Delete epic | Deleted; its tasks are **ungrouped**, not deleted (`epic_id` is `ON DELETE SET NULL`) |
| Delete sprint | Deleted; its tasks **return to the backlog**. Refused while active |
| Delete board column | Refused with a count while tasks are in it, and refused for the last column |

## Row-level security

All ten new tables carry a `tenant_isolation` policy — including the join
tables, which is why `organization_id` is denormalised onto them. A policy that
had to reach through `tasks` to find the tenant would mean a correlated subquery
on every row read of `task_assignees`, which the board query touches constantly.

`app/core/rls_check.py` now verifies 14 tables at startup and still refuses to
boot in production if the guarantee is not real.

## Free-tier shaping

- **The board is one request.** Columns and cards come back together; a board
  that fanned out per column would multiply Render's cold-start cost by the
  number of columns.
- **Every per-card lookup is batched.** Assignees, labels, subtask counts and
  blocker counts are one grouped query each for the whole page. A 60-card board
  would otherwise issue 240 round trips — fine locally, ruinous against a Neon
  instance waking from suspend.
- **Epic and sprint roll-ups are one grouped query**, not N.
- **Moves are optimistic in the UI.** The card repositions immediately and rolls
  back with an explanation if the server refuses. A board that froze for a
  second on every drag after a cold start would be unusable.

## Verifying it

```bash
cd backend
.venv/Scripts/python -m pytest tests/ -q                    # 80 unit tests
.venv/Scripts/python tests/smoke_phase2.py --base-url http://127.0.0.1:8010 \
    --log <server.log>                                       # 103 live checks

cd ../frontend
node e2e/delivery-flow.mjs ./shots <server.log>              # 17 browser steps
```

The browser run is the one that matters for the board: dnd-kit needs real
pointer events with intermediate moves, so the script simulates them and then
reloads the page to prove the move was persisted rather than merely optimistic.

## What Phase 2b inherits

- `time_entry`, `comment` and `attachment` permissions are already in the
  registry with scopes assigned; 2b adds tables and routes, not grants.
- `sprints.committed_points` is captured and waiting for the burndown.
- `tasks.started_at` / `completed_at` are maintained and waiting for cycle-time
  and lead-time distributions.
- `WorkflowState.category` is what those charts should group on — never the
  column name.
- Attachments will use Cloudflare R2 with presigned uploads, so file bytes never
  pass through Render's 512 MB instance.
