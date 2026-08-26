"""End-to-end walkthrough of Phase 2a against a running server.

    python tests/smoke_phase2.py --base-url http://127.0.0.1:8010 --log <server.log>

The point of this suite is the scope enforcement: it signs in as an Admin, a
Project Manager and a Developer and checks that each one sees and can change
exactly what the permission matrix says they should - including the cases that
are easy to get subtly wrong, like a Developer reading a card they cannot edit,
or a PM being unable to see a project they are not a member of.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from typing import Any

import httpx

failures: list[str] = []
LOG_PATH = "/tmp/uvicorn.log"
PASSWORD = "correct-horse-battery-staple-1"


def check(label: str, condition: bool, detail: str = "") -> None:
    prefix = "  PASS" if condition else "  FAIL"
    print(f"{prefix}  {label}{(' - ' + detail) if detail else ''}")
    if not condition:
        failures.append(label)


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def read_token(email: str, marker: str) -> str | None:
    try:
        with open(LOG_PATH, encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except OSError:
        return None
    lines = [ln for ln in content.splitlines() if email in ln and marker in ln]
    if not lines:
        return None
    tail = lines[-1]
    start = tail.rindex(marker) + len(marker)
    token = ""
    for ch in tail[start:]:
        if ch.isalnum() or ch in "-_":
            token += ch
        else:
            break
    return token or None


class Client:
    """Thin API wrapper that keeps the access token and surfaces status codes."""

    def __init__(self, api: str) -> None:
        self._http = httpx.Client(base_url=api, timeout=60.0)
        self.user: dict[str, Any] = {}

    def auth(self, token: str) -> None:
        self._http.headers["Authorization"] = f"Bearer {token}"

    def request(self, method: str, path: str, **kw) -> httpx.Response:
        return self._http.request(method, path, **kw)

    def get(self, path: str, **kw) -> httpx.Response:
        return self._http.get(path, **kw)

    def post(self, path: str, json: Any = None, **kw) -> httpx.Response:
        return self._http.post(path, json=json, **kw)

    def patch(self, path: str, json: Any = None) -> httpx.Response:
        return self._http.patch(path, json=json)

    def put(self, path: str, json: Any = None) -> httpx.Response:
        return self._http.put(path, json=json)

    def delete(self, path: str) -> httpx.Response:
        return self._http.delete(path)

    def close(self) -> None:
        self._http.close()


def code_of(response: httpx.Response) -> str:
    try:
        return response.json().get("error", {}).get("code", str(response.status_code))
    except Exception:
        return str(response.status_code)


def run(base_url: str) -> int:
    api = f"{base_url.rstrip('/')}/api/v1"
    suffix = uuid.uuid4().hex[:8]

    admin = Client(api)
    pm = Client(api)
    dev = Client(api)

    # -- Setup: an organization with an Admin, a PM and a Developer ---------
    section("0. Set up an organization with three roles")
    admin_email = f"ada.{suffix}@example.com"
    r = admin.post(
        "/auth/register",
        {
            "organization_name": f"Delivery Co {suffix}",
            "full_name": "Ada Lovelace",
            "email": admin_email,
            "password": PASSWORD,
        },
    )
    check("admin registered", r.status_code == 201, str(r.status_code))
    if r.status_code != 201:
        print(r.text)
        return 1
    admin.auth(r.json()["access_token"])
    admin.user = r.json()["user"]

    verify = read_token(admin_email, "/verify-email?token=")
    if verify:
        httpx.post(f"{api}/auth/verify-email", json={"token": verify}, timeout=30)
    check("admin email verified", verify is not None)

    people = {}
    for role, name, email_prefix in (
        ("project_manager", "Grace Hopper", "grace"),
        ("developer", "Alan Turing", "alan"),
    ):
        email = f"{email_prefix}.{suffix}@example.com"
        r = admin.post("/users/invite", {"email": email, "full_name": name, "role_slugs": [role]})
        check(f"invited {role}", r.status_code == 201, r.text[:120])
        token = read_token(email, "/accept-invite?token=")
        client = pm if role == "project_manager" else dev
        r = httpx.post(
            f"{api}/auth/accept-invite",
            json={"token": token, "password": PASSWORD},
            timeout=30,
        )
        check(f"{role} accepted invite", r.status_code == 200, str(r.status_code))
        client.auth(r.json()["access_token"])
        client.user = r.json()["user"]
        people[role] = client.user

    # -- 1. Project creation -----------------------------------------------
    section("1. Projects")
    r = pm.post("/projects", {"name": "Payments Platform", "member_user_ids": []})
    check("PM can create a project", r.status_code == 201, r.text[:160])
    if r.status_code != 201:
        return finish()
    project = r.json()
    check("project key derived from the name", project["key"] == "PP", project["key"])
    check(
        "default board seeded with 5 columns",
        len(project["states"]) == 5,
        ", ".join(s["slug"] for s in project["states"]),
    )
    check(
        "board columns carry categories",
        [s["category"] for s in project["states"]]
        == ["todo", "todo", "in_progress", "in_progress", "done"],
        str([s["category"] for s in project["states"]]),
    )
    check(
        "creator is automatically a member",
        any(m["user_id"] == pm.user["id"] for m in project["members"]),
        "otherwise a PM would lose sight of their own project",
    )
    pid = project["id"]
    states = {s["slug"]: s["id"] for s in project["states"]}

    r = dev.get("/projects")
    check(
        "developer cannot see a project they are not on",
        all(p["id"] != pid for p in r.json()["items"]),
        f"{r.json()['total']} visible",
    )
    r = dev.get(f"/projects/{pid}")
    check(
        "direct fetch of a non-member project is 404, not 403",
        r.status_code == 404,
        "404 avoids leaking which project ids exist",
    )

    r = admin.get(f"/projects/{pid}")
    check(
        "admin sees it without membership (organization scope)",
        r.status_code == 200,
        str(r.status_code),
    )

    r = pm.put(f"/projects/{pid}/members", {"user_ids": [pm.user["id"], dev.user["id"]]})
    check("PM adds the developer to the project", r.status_code == 200, r.text[:120])
    r = dev.get(f"/projects/{pid}")
    check("developer can now see the project", r.status_code == 200, str(r.status_code))

    # Cross-tenant membership must be impossible.
    other = Client(api)
    r = other.post(
        "/auth/register",
        {
            "organization_name": f"Globex {suffix}",
            "full_name": "Hank Scorpio",
            "email": f"hank.{suffix}@example.com",
            "password": PASSWORD,
        },
    )
    other.auth(r.json()["access_token"])
    other.user = r.json()["user"]
    r = pm.put(
        f"/projects/{pid}/members", {"user_ids": [pm.user["id"], dev.user["id"], other.user["id"]]}
    )
    check(
        "cannot add a user from another tenant as a member",
        r.status_code == 422 and code_of(r) == "invalid_member",
        code_of(r),
    )

    # -- 2. Epics and sprints are independent ------------------------------
    section("2. Epics and sprints as independent dimensions")
    r = pm.post(f"/projects/{pid}/epics", {"name": "Card payments"})
    check("epic created", r.status_code == 201, r.text[:120])
    epic_a = r.json()
    r = pm.post(f"/projects/{pid}/epics", {"name": "Refunds"})
    epic_b = r.json()

    sprints = []
    for n in (1, 2):
        r = pm.post(f"/projects/{pid}/sprints", {"name": f"Sprint {n}"})
        check(f"sprint {n} created", r.status_code == 201, r.text[:120])
        sprints.append(r.json())

    # -- 3. Tasks ----------------------------------------------------------
    section("3. Tasks, subtasks and keys")

    def new_task(client: Client, **kw) -> httpx.Response:
        body = {"project_id": pid, "title": "Untitled"} | kw
        return client.post("/tasks", body)

    r = new_task(
        pm,
        title="Implement card capture",
        epic_id=epic_a["id"],
        sprint_id=sprints[0]["id"],
        story_points=5,
    )
    check("task created", r.status_code == 201, r.text[:160])
    t1 = r.json()
    check("task key uses the project key", t1["key"] == "PP-1", t1["key"])
    check("task landed in the first column", t1["state_slug"] == "backlog", t1["state_slug"])
    check("reporter recorded", t1["reporter_id"] == pm.user["id"])

    r = new_task(
        pm,
        title="Handle 3DS challenge",
        epic_id=epic_a["id"],
        sprint_id=sprints[1]["id"],
        story_points=3,
    )
    t2 = r.json()
    check("keys increment per project", t2["key"] == "PP-2", t2["key"])
    check(
        "one epic spans two sprints",
        t1["epic_id"] == t2["epic_id"] and t1["sprint_id"] != t2["sprint_id"],
        "the shape a nested hierarchy could not express",
    )

    r = new_task(
        pm, title="Refund API", epic_id=epic_b["id"], sprint_id=sprints[0]["id"], story_points=8
    )
    t3 = r.json()
    check(
        "one sprint spans two epics",
        t1["sprint_id"] == t3["sprint_id"] and t1["epic_id"] != t3["epic_id"],
        "also impossible under strict nesting",
    )

    r = new_task(pm, title="Write capture tests", parent_id=t1["id"])
    check("subtask created", r.status_code == 201, r.text[:120])
    sub = r.json()
    check("subtask points at its parent", sub["parent_id"] == t1["id"])

    r = new_task(pm, title="Too deep", parent_id=sub["id"])
    check(
        "subtasks cannot nest further",
        r.status_code == 422 and code_of(r) == "nesting_too_deep",
        code_of(r),
    )

    r = pm.get(f"/tasks/{t1['id']}")
    check("parent reports its subtasks", len(r.json()["subtasks"]) == 1)
    check("parent reports subtask counts", r.json()["subtask_count"] == 1)

    # -- 4. The board ------------------------------------------------------
    section("4. Kanban board")
    r = pm.get(f"/projects/{pid}/board")
    check("board returns 200", r.status_code == 200, str(r.status_code))
    board = r.json()
    check("board has one entry per column", len(board["columns"]) == 5)
    check(
        "subtasks are hidden from the board by default",
        board["total_tasks"] == 3,
        f"{board['total_tasks']} cards for 3 top-level tasks",
    )
    backlog = next(c for c in board["columns"] if c["state"]["slug"] == "backlog")
    check("cards land in the right column", backlog["task_count"] == 3)
    check(
        "column rolls up story points",
        str(backlog["total_points"]) in ("16", "16.00"),
        str(backlog["total_points"]),
    )

    r = pm.get(f"/projects/{pid}/board", params={"sprint_id": sprints[0]["id"]})
    check(
        "board filters by sprint",
        r.json()["total_tasks"] == 2,
        f"{r.json()['total_tasks']} in sprint 1",
    )
    r = pm.get(f"/projects/{pid}/board", params={"epic_id": epic_a["id"]})
    check(
        "board filters by epic",
        r.json()["total_tasks"] == 2,
        f"{r.json()['total_tasks']} in epic A",
    )

    # Drag t1 into In Progress.
    r = pm.post(f"/tasks/{t1['id']}/move", {"state_id": states["in_progress"]})
    check("card moves between columns", r.status_code == 200, r.text[:120])
    moved = r.json()
    check("started_at set on entering in-progress", moved["started_at"] is not None)
    check("completed_at still empty", moved["completed_at"] is None)

    r = pm.post(f"/tasks/{t1['id']}/move", {"state_id": states["done"]})
    check("completed_at set on entering done", r.json()["completed_at"] is not None)

    r = pm.post(f"/tasks/{t1['id']}/move", {"state_id": states["todo"]})
    check(
        "completed_at cleared on moving back out of done",
        r.json()["completed_at"] is None,
        "otherwise burndown would count it as finished forever",
    )

    # Ordering within a column.
    # Drop PP-3 above PP-2: PP-2 becomes the card below the drop point.
    r = pm.post(
        f"/tasks/{t3['id']}/move",
        {"state_id": states["backlog"], "next_task_id": t2["id"]},
    )
    check("reorder within a column returns 200", r.status_code == 200, r.text[:120])
    r = pm.get(f"/projects/{pid}/board")
    backlog = next(c for c in r.json()["columns"] if c["state"]["slug"] == "backlog")
    order = [t["key"] for t in backlog["tasks"]]
    check(
        "cards come back in position order", order.index("PP-3") < order.index("PP-2"), str(order)
    )

    # -- 5. Scope enforcement ---------------------------------------------
    section("5. Scope enforcement: PROJECT vs ASSIGNED")
    r = dev.get(f"/projects/{pid}/board")
    check("developer can read the whole board", r.status_code == 200, str(r.status_code))
    check(
        "developer sees every card on it",
        r.json()["total_tasks"] == 3,
        "task:read is project-scoped",
    )

    r = dev.patch(f"/tasks/{t2['id']}", {"title": "Hijacked"})
    check(
        "developer BLOCKED from editing an unassigned task",
        r.status_code == 403 and code_of(r) == "out_of_scope",
        code_of(r),
    )
    check(
        "the 403 explains the scope limit rather than 404-ing",
        "assigned" in r.json()["error"]["details"].get("granted_scope", ""),
        str(r.json()["error"]["details"]),
    )

    r = pm.put(f"/tasks/{t2['id']}/assignees", {"user_ids": [dev.user["id"]]})
    check("PM assigns the task to the developer", r.status_code == 200, r.text[:120])

    r = dev.patch(f"/tasks/{t2['id']}", {"title": "Handle 3DS challenge properly"})
    check(
        "developer CAN edit once assigned",
        r.status_code == 200,
        "this is ASSIGNED scope working",
    )

    r = dev.patch(f"/tasks/{t2['id']}", {"story_points": 5})
    check("developer can change fields on their own task", r.status_code == 200, r.text[:120])

    r = dev.post("/tasks", {"project_id": pid, "title": "Developer-raised bug", "type": "bug"})
    check("developer can create a task", r.status_code == 201, r.text[:120])
    dev_task = r.json()
    r = dev.patch(f"/tasks/{dev_task['id']}", {"priority": "high"})
    check(
        "developer can edit a task they reported but is unassigned",
        r.status_code == 200,
        "reporter clause in ASSIGNED scope",
    )

    r = dev.post("/projects", {"name": "Shadow project"})
    check(
        "developer BLOCKED from creating projects",
        r.status_code == 403,
        code_of(r),
    )
    r = dev.put(f"/projects/{pid}/members", {"user_ids": [dev.user["id"]]})
    check("developer BLOCKED from managing membership", r.status_code == 403, code_of(r))
    r = dev.post(f"/projects/{pid}/sprints", {"name": "Rogue sprint"})
    check("developer BLOCKED from creating sprints", r.status_code == 403, code_of(r))

    r = dev.get(f"/tasks/{t3['id']}")
    check("developer reads a task they cannot edit", r.status_code == 200)
    check(
        "can_edit tells the UI to disable the form",
        r.json()["can_edit"] is False,
        "so the user is not offered a control that would 403",
    )
    r = dev.get(f"/tasks/{t2['id']}")
    check("can_edit true on their assigned task", r.json()["can_edit"] is True)

    # -- 6. Dependencies ---------------------------------------------------
    section("6. Dependencies and cycle detection")
    r = pm.post(f"/tasks/{t1['id']}/dependencies", {"target_task_id": t2["id"], "type": "blocks"})
    check("dependency created", r.status_code == 201, r.text[:160])
    check("stored one-way, read from the source", len(r.json()["blocks"]) == 1)

    r = pm.get(f"/tasks/{t2['id']}")
    check("the other end sees it as blocked_by", len(r.json()["dependencies"]["blocked_by"]) == 1)
    check("blocked task is flagged", r.json()["is_blocked"] is True, "blocked_by_count > 0")

    r = pm.post(f"/tasks/{t2['id']}/dependencies", {"target_task_id": t1["id"], "type": "blocks"})
    check(
        "a two-node cycle is refused",
        r.status_code == 422 and code_of(r) == "dependency_cycle",
        code_of(r),
    )

    r = pm.post(f"/tasks/{t2['id']}/dependencies", {"target_task_id": t3["id"], "type": "blocks"})
    check("chain A->B->C accepted", r.status_code == 201, code_of(r))
    r = pm.post(f"/tasks/{t3['id']}/dependencies", {"target_task_id": t1["id"], "type": "blocks"})
    check(
        "a three-node cycle is refused",
        r.status_code == 422 and code_of(r) == "dependency_cycle",
        code_of(r),
    )
    check(
        "the error names the cycle",
        len(r.json()["error"]["details"].get("cycle_task_ids", [])) >= 3,
        str(len(r.json()["error"]["details"].get("cycle_task_ids", []))),
    )

    r = pm.post(f"/tasks/{t1['id']}/dependencies", {"target_task_id": t1["id"], "type": "blocks"})
    check(
        "self-dependency refused",
        r.status_code == 422 and code_of(r) == "self_dependency",
        code_of(r),
    )

    r = pm.post(f"/tasks/{t1['id']}/dependencies", {"target_task_id": t2["id"], "type": "blocks"})
    check("duplicate link refused with 409", r.status_code == 409, code_of(r))

    # A dependency on a completed task should stop counting as a blocker.
    r = pm.post(f"/tasks/{t1['id']}/move", {"state_id": states["done"]})
    check("blocker moved to done", r.status_code == 200)
    r = pm.get(f"/tasks/{t2['id']}")
    check(
        "a finished prerequisite no longer blocks",
        r.json()["is_blocked"] is False,
        "counting raw links would keep it blocked forever",
    )

    # -- 7. Sprint lifecycle ----------------------------------------------
    section("7. Sprint lifecycle")
    r = pm.post(f"/sprints/{sprints[0]['id']}/start")
    check("sprint starts", r.status_code == 200, r.text[:160])
    started = r.json()
    check(
        "commitment snapshotted at start",
        started["committed_points"] is not None and started["committed_task_count"] == 2,
        f"points={started['committed_points']} tasks={started['committed_task_count']}",
    )

    r = pm.post(f"/sprints/{sprints[1]['id']}/start")
    check(
        "a second concurrent sprint is refused",
        r.status_code == 409 and code_of(r) == "sprint_already_active",
        code_of(r),
    )

    r = pm.delete(f"/sprints/{sprints[0]['id']}")
    check(
        "an active sprint cannot be deleted out from under its tasks",
        r.status_code == 409 and code_of(r) == "sprint_active",
        code_of(r),
    )

    r = pm.post(
        f"/sprints/{sprints[0]['id']}/complete",
        {"move_unfinished_to_sprint_id": sprints[1]["id"]},
    )
    check("sprint completes", r.status_code == 200, r.text[:160])
    r = pm.get(f"/tasks/{t3['id']}")
    check(
        "unfinished work carried to the next sprint",
        r.json()["sprint_id"] == sprints[1]["id"],
        "leaving it on a closed sprint would corrupt velocity",
    )
    r = pm.get(f"/tasks/{t1['id']}")
    check("finished work stays on the completed sprint", r.json()["sprint_id"] == sprints[0]["id"])

    r = pm.post(f"/sprints/{sprints[1]['id']}/start")
    check("the next sprint can now start", r.status_code == 200, code_of(r))

    # -- 8. Board column configuration ------------------------------------
    section("8. Board configuration")
    r = pm.post(
        f"/projects/{pid}/states", {"name": "Blocked", "category": "in_progress", "wip_limit": 2}
    )
    check("column added", r.status_code == 201, r.text[:160])
    blocked_state = r.json()
    check("slug derived from the name", blocked_state["slug"] == "blocked", blocked_state["slug"])

    r = pm.delete(f"/projects/{pid}/states/{states['backlog']}")
    check(
        "a column holding tasks cannot be removed",
        r.status_code == 409 and code_of(r) == "state_in_use",
        code_of(r),
    )

    r = pm.delete(f"/projects/{pid}/states/{blocked_state['id']}")
    check("an empty column can be removed", r.status_code == 200, code_of(r))

    r = dev.post(f"/projects/{pid}/states", {"name": "Sneaky", "category": "todo"})
    check("developer BLOCKED from reconfiguring the board", r.status_code == 403, code_of(r))

    # -- 8b. Insights ------------------------------------------------------
    section("8b. Insights roll-ups agree with the board")
    r = pm.get(f"/projects/{pid}/insights")
    check("insights fetched", r.status_code == 200, r.text[:160])
    insights = r.json() if r.status_code == 200 else {}

    board = pm.get(f"/projects/{pid}/board").json()
    board_cards = board["total_tasks"]
    check(
        "total matches the board, so the two views cannot disagree",
        insights.get("summary", {}).get("total_tasks") == board_cards,
        f"insights {insights.get('summary', {}).get('total_tasks')} vs board {board_cards}",
    )
    check(
        "the three state categories always come back, in order",
        [c["category"] for c in insights.get("by_category", [])]
        == ["todo", "in_progress", "done"],
        str([c["category"] for c in insights.get("by_category", [])]),
    )
    check(
        "column breakdown keeps empty columns",
        len(insights.get("by_state", [])) == len(board["columns"]),
        f"{len(insights.get('by_state', []))} states",
    )
    check(
        "category counts sum to the total",
        sum(c["task_count"] for c in insights.get("by_category", []))
        == insights.get("summary", {}).get("total_tasks"),
    )
    check(
        "the trend window is fully populated, zero weeks included",
        len(insights.get("trend", [])) == 12,
        f"{len(insights.get('trend', []))} weeks",
    )
    check(
        "the activity window is fully populated, quiet days included",
        len(insights.get("activity", [])) == 91,
        f"{len(insights.get('activity', []))} days",
    )

    # A Developer holds task:list at PROJECT scope, so they see the same
    # roll-up as the PM. Hiding a developer's own burndown behind a reporting
    # permission would be theatre - the rows are one board request away.
    r = dev.get(f"/projects/{pid}/insights")
    check("developer can read insights for their own project", r.status_code == 200, code_of(r))
    check(
        "and gets the same totals as the PM, because the scope is the same",
        r.status_code == 200
        and r.json()["summary"]["total_tasks"] == insights["summary"]["total_tasks"],
    )

    r = pm.get(f"/projects/{pid}/insights", params={"sprint_id": sprints[1]["id"]})
    check("insights accept a sprint filter", r.status_code == 200, code_of(r))
    check(
        "the filter genuinely narrows the breakdowns",
        r.status_code == 200
        and r.json()["summary"]["total_tasks"] <= insights["summary"]["total_tasks"],
    )
    check(
        "but never the history window - a 12-week trend is not sprint-scoped",
        r.status_code == 200 and len(r.json()["trend"]) == 12,
    )

    # -- 9. Tenant isolation ----------------------------------------------
    section("9. Tenant isolation on delivery data")
    r = other.get("/projects")
    check(
        "tenant B sees none of tenant A's projects",
        all(p["id"] != pid for p in r.json()["items"]),
        f"{r.json()['total']} own projects",
    )
    r = other.get(f"/projects/{pid}")
    check("direct project fetch across tenants is 404", r.status_code == 404, str(r.status_code))
    r = other.get(f"/tasks/{t1['id']}")
    check("direct task fetch across tenants is 404", r.status_code == 404, str(r.status_code))
    r = other.get(f"/projects/{pid}/board")
    check("board fetch across tenants is 404", r.status_code == 404, str(r.status_code))
    r = other.post("/tasks", {"project_id": pid, "title": "Injected"})
    check(
        "cannot create a task in another tenant's project", r.status_code == 404, str(r.status_code)
    )

    # -- 10. Audit trail ---------------------------------------------------
    section("10. Audit trail covers delivery actions")
    r = admin.get("/audit-logs", params={"limit": 100})
    actions = [e["action"] for e in r.json()["items"]]
    for expected in (
        "project.created",
        "project.members_changed",
        "epic.created",
        "sprint.created",
        "sprint.started",
        "sprint.completed",
        "task.created",
        "task.updated",
        "task.moved",
        "task.assignees_changed",
        "task.dependency_added",
    ):
        check(f"logged: {expected}", expected in actions)

    moved_entry = next((e for e in r.json()["items"] if e["action"] == "task.moved"), None)
    check(
        "task.moved records the before/after column",
        moved_entry is not None and moved_entry["before"] is not None,
        "so a board history is reconstructable",
    )

    admin.close()
    pm.close()
    dev.close()
    other.close()
    return finish()


def finish() -> int:
    print()
    if failures:
        print(f"FAILED: {len(failures)} check(s)")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8010")
    parser.add_argument("--log", default=LOG_PATH)
    args = parser.parse_args()
    LOG_PATH = args.log
    sys.exit(run(args.base_url))
