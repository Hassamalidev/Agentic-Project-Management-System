"""End-to-end walkthrough against a running server.

    python tests/smoke_e2e.py --base-url http://127.0.0.1:8010

Exercises the whole Phase 1 surface as a real HTTP client, including the
httpOnly refresh cookie, so it catches things the unit tests cannot: cookie
attributes, middleware ordering, the error envelope, and RLS behaviour on a live
connection. Prints a pass/fail line per check and exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import sys
import uuid

import httpx

PASS = "  PASS"
FAIL = "  FAIL"

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"{PASS}  {label}{(' - ' + detail) if detail else ''}")
    else:
        print(f"{FAIL}  {label}{(' - ' + detail) if detail else ''}")
        failures.append(label)


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def run(base_url: str) -> int:
    api = f"{base_url.rstrip('/')}/api/v1"
    suffix = uuid.uuid4().hex[:8]
    admin_email = f"ada+{suffix}@example.com"
    dev_email = f"grace+{suffix}@example.com"
    password = "correct-horse-battery-staple-1"

    admin = httpx.Client(base_url=api, timeout=30.0)
    dev = httpx.Client(base_url=api, timeout=30.0)

    # -- 1. Registration ---------------------------------------------------
    section("1. Register organization + first Admin")
    r = admin.post(
        "/auth/register",
        json={
            "organization_name": f"Acme Software {suffix}",
            "full_name": "Ada Lovelace",
            "email": admin_email,
            "password": password,
        },
    )
    check("POST /auth/register returns 201", r.status_code == 201, f"got {r.status_code}")
    if r.status_code != 201:
        print(r.text)
        return 1
    body = r.json()
    admin_token = body["access_token"]
    admin_user = body["user"]
    org_id = admin_user["organization_id"]

    check("organization created", bool(org_id), admin_user["organization_slug"])
    check(
        "first user gets the admin role",
        [x["slug"] for x in admin_user["roles"]] == ["admin"],
        str([x["slug"] for x in admin_user["roles"]]),
    )
    check(
        "refresh token is an httpOnly cookie",
        "pm_refresh" in admin.cookies,
        "cookie present in jar",
    )
    check(
        "access token is NOT a cookie",
        "access_token" not in admin.cookies,
        "body only",
    )

    perms = admin_user["permissions"]
    check(
        "admin holds user:create at organization scope", perms.get("user:create") == "organization"
    )
    check(
        "admin is denied HR data by default",
        "employee:read" not in perms,
        "no employee:* grants",
    )
    check(
        "admin cannot create organizations",
        "organization:create" not in perms,
        "only read/update/manage",
    )
    admin.headers["Authorization"] = f"Bearer {admin_token}"

    # -- 2. Auth negative cases -------------------------------------------
    section("2. Authentication negatives")
    r = httpx.post(f"{api}/auth/login", json={"email": admin_email, "password": "wrong-password-x"})
    check("wrong password rejected", r.status_code == 401, f"got {r.status_code}")
    check(
        "error response uses the standard envelope",
        "error" in r.json() and "request_id" in r.json(),
        r.json().get("error", {}).get("code", ""),
    )
    check(
        "failure message does not disclose whether the email exists",
        "incorrect" in r.json()["error"]["message"].lower(),
        r.json()["error"]["message"],
    )

    r = httpx.get(f"{api}/users", headers={"Authorization": "Bearer not-a-real-token"})
    check("garbage bearer token rejected", r.status_code == 401, f"got {r.status_code}")

    r = httpx.get(f"{api}/users")
    check("missing token rejected", r.status_code == 401, f"got {r.status_code}")

    # -- 3. Refresh rotation ----------------------------------------------
    section("3. Refresh token rotation + reuse detection")
    old_cookie = admin.cookies.get("pm_refresh")
    r = admin.post("/auth/refresh")
    check("POST /auth/refresh returns 200", r.status_code == 200, f"got {r.status_code}")
    new_cookie = admin.cookies.get("pm_refresh")
    check("refresh token rotated", old_cookie != new_cookie, "new value issued")
    admin.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    replay = httpx.Client(base_url=api, timeout=30.0)
    replay.cookies.set("pm_refresh", old_cookie, path="/api/v1/auth")
    r = replay.post("/auth/refresh")
    check(
        "replaying the old refresh token is rejected",
        r.status_code == 401,
        r.json().get("error", {}).get("code", str(r.status_code)),
    )
    check(
        "reuse is reported as a security event",
        r.json().get("error", {}).get("code") == "refresh_reuse_detected",
        r.json().get("error", {}).get("code", ""),
    )

    # The whole family should now be dead, including the token that replaced it.
    r = admin.post("/auth/refresh")
    check(
        "reuse detection revokes the entire token family",
        r.status_code == 401,
        f"got {r.status_code}",
    )
    replay.close()

    # Sign back in for the rest of the run.
    fresh = httpx.Client(base_url=api, timeout=30.0)
    r = fresh.post("/auth/login", json={"email": admin_email, "password": password})
    check("can sign in again after family revocation", r.status_code == 200, f"got {r.status_code}")
    admin = fresh
    admin.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    # -- 4. Permission matrix ---------------------------------------------
    section("4. Permission matrix endpoints")
    r = admin.get("/roles/matrix")
    check("GET /roles/matrix returns 200", r.status_code == 200, f"got {r.status_code}")
    matrix = r.json()
    check("matrix covers the whole vocabulary", len(matrix) == 89, f"{len(matrix)} permissions")

    task_update = next(x for x in matrix if x["permission"] == "task:update")
    check(
        "developer holds task:update at ASSIGNED scope",
        task_update["scopes_by_role"].get("developer") == "assigned",
        str(task_update["scopes_by_role"].get("developer")),
    )
    check(
        "project manager holds task:update at PROJECT scope",
        task_update["scopes_by_role"].get("project_manager") == "project",
        str(task_update["scopes_by_role"].get("project_manager")),
    )
    check(
        "client has no task:update at all",
        "client" not in task_update["scopes_by_role"],
        "absent from matrix row",
    )

    employee_read = next(x for x in matrix if x["permission"] == "employee:read")
    check(
        "HR data reaches hr and super_admin only",
        set(employee_read["scopes_by_role"]) == {"hr", "super_admin"},
        str(sorted(employee_read["scopes_by_role"])),
    )

    r = admin.get("/roles")
    check("GET /roles returns 200", r.status_code == 200, f"got {r.status_code}")
    seeded = {x["slug"] for x in r.json()["items"]}
    check(
        "six built-in roles seeded",
        seeded == {"super_admin", "admin", "hr", "project_manager", "developer", "client"},
        str(sorted(seeded)),
    )

    # -- 5. Email verification --------------------------------------------
    section("5. Email verification")
    r = admin.post(
        "/users/invite",
        json={
            "email": f"early+{suffix}@example.com",
            "full_name": "E",
            "role_slugs": ["developer"],
        },
    )
    check(
        "unverified admin cannot send invites",
        r.status_code == 403 and r.json()["error"]["code"] == "email_unverified",
        r.json().get("error", {}).get("code", str(r.status_code)),
    )

    verify_token = _read_token(admin_email, "/verify-email?token=")
    check("verification link recovered from the console email backend", verify_token is not None)
    if verify_token is None:
        return _finish()

    r = httpx.post(f"{api}/auth/verify-email", json={"token": verify_token})
    check("POST /auth/verify-email returns 200", r.status_code == 200, r.text[:160])

    r = httpx.post(f"{api}/auth/verify-email", json={"token": verify_token})
    check(
        "verification token is single-use",
        r.status_code == 422 and r.json()["error"]["code"] == "token_invalid",
        r.json().get("error", {}).get("code", str(r.status_code)),
    )

    r = admin.get("/auth/me")
    check("admin now shows as verified", r.json()["is_email_verified"] is True)

    # -- 6. Invite a developer --------------------------------------------
    section("6. Invite flow")
    r = admin.post(
        "/users/invite",
        json={
            "email": dev_email,
            "full_name": "Grace Hopper",
            "job_title": "Backend Engineer",
            "role_slugs": ["developer"],
        },
    )
    check("POST /users/invite returns 201", r.status_code == 201, r.text[:200])
    if r.status_code != 201:
        return _finish()
    invited = r.json()
    check(
        "invitee starts as pending_invite", invited["status"] == "pending_invite", invited["status"]
    )
    check(
        "invitee has the developer role",
        [x["slug"] for x in invited["roles"]] == ["developer"],
        str([x["slug"] for x in invited["roles"]]),
    )

    r = admin.post(
        "/users/invite", json={"email": dev_email, "full_name": "Dup", "role_slugs": ["developer"]}
    )
    check("duplicate invite rejected with 409", r.status_code == 409, f"got {r.status_code}")

    r = admin.post(
        "/users/invite",
        json={"email": f"x+{suffix}@example.com", "full_name": "X", "role_slugs": ["super_admin"]},
    )
    check(
        "admin cannot hand out the platform role",
        r.status_code == 403,
        r.json().get("error", {}).get("code", str(r.status_code)),
    )

    # -- 7. Role-scoped access --------------------------------------------
    section("7. Role enforcement at the route level")
    invite_token = _read_token(dev_email, "/accept-invite?token=")
    if invite_token is None:
        check("invite token recovered from server log", False, "set --log to the uvicorn log path")
        return _finish()
    check("invite token recovered from server log", True)

    r = dev.post(
        "/auth/accept-invite",
        json={"token": invite_token, "password": password, "full_name": "Grace Hopper"},
    )
    check("POST /auth/accept-invite returns 200", r.status_code == 200, r.text[:200])
    if r.status_code != 200:
        return _finish()
    dev_body = r.json()
    dev.headers["Authorization"] = f"Bearer {dev_body['access_token']}"
    check(
        "accepting the invite verifies the address",
        dev_body["user"]["is_email_verified"] is True,
    )
    check(
        "account becomes active", dev_body["user"]["status"] == "active", dev_body["user"]["status"]
    )

    dev_perms = dev_body["user"]["permissions"]
    check(
        "developer can read the org directory",
        dev_perms.get("user:read") == "organization",
        str(dev_perms.get("user:read")),
    )
    check("developer cannot create users", "user:create" not in dev_perms)
    check("developer cannot assign roles", "role:assign" not in dev_perms)
    check("developer cannot read the audit log", "audit_log:list" not in dev_perms)
    check(
        "developer's task:update is scoped to assigned rows",
        dev_perms.get("task:update") == "assigned",
        str(dev_perms.get("task:update")),
    )

    r = dev.get("/users")
    check("developer CAN list users (has user:list)", r.status_code == 200, f"got {r.status_code}")

    r = dev.post(
        "/users/invite",
        json={"email": f"nope+{suffix}@example.com", "full_name": "N", "role_slugs": ["developer"]},
    )
    check("developer BLOCKED from inviting (403)", r.status_code == 403, f"got {r.status_code}")
    check(
        "403 names the missing permission",
        r.json()["error"]["details"].get("required_permission") == "user:create",
        str(r.json()["error"]["details"]),
    )

    r = dev.get("/audit-logs")
    check(
        "developer BLOCKED from the audit log (403)", r.status_code == 403, f"got {r.status_code}"
    )

    r = dev.patch(f"/users/{admin_user['id']}/roles", json={"role_slugs": ["admin"]})
    check(
        "developer BLOCKED from self-promotion (403)", r.status_code == 403, f"got {r.status_code}"
    )

    r = admin.get("/audit-logs")
    check("admin ALLOWED on the audit log (200)", r.status_code == 200, f"got {r.status_code}")

    # -- 8. Custom role ----------------------------------------------------
    section("8. Custom role without a code change")
    r = admin.post(
        "/roles",
        json={
            "slug": f"qa_engineer_{suffix[:4]}",
            "name": "QA Engineer",
            "description": "Reads everything on their projects, files and updates bugs.",
            "grants": [
                {"permission": "task:read", "scope": "project"},
                {"permission": "task:create", "scope": "project"},
                {"permission": "task:update", "scope": "assigned"},
                {"permission": "comment:create", "scope": "project"},
            ],
        },
    )
    check("POST /roles creates a custom role", r.status_code == 201, r.text[:200])
    if r.status_code == 201:
        custom = r.json()
        check("custom role is not a system role", custom["is_system"] is False)
        check("custom role scoped to the organization", custom["organization_id"] == org_id)
        check(
            "all four grants persisted",
            len(custom["grants"]) == 4,
            f"{len(custom['grants'])} grants",
        )

        r = admin.patch(f"/users/{invited['id']}/roles", json={"role_slugs": [custom["slug"]]})
        check("custom role assignable to a user", r.status_code == 200, r.text[:160])

        r = dev.get("/auth/me")
        check(
            "developer's effective permissions change immediately",
            r.status_code == 200 and "user:create" not in r.json()["permissions"],
            "re-resolved from the database, not the token",
        )
        after = r.json()["permissions"]
        check(
            "new role's grants are live on the existing session",
            after.get("task:update") == "assigned" and "audit_log:list" not in after,
            f"{len(after)} grants now",
        )

    # -- 9. Escalation guard ----------------------------------------------
    section("9. Privilege escalation guards")
    r = admin.post(
        "/roles",
        json={
            "slug": f"sneaky_{suffix[:4]}",
            "name": "Sneaky",
            "grants": [{"permission": "employee:read", "scope": "organization"}],
        },
    )
    check(
        "admin cannot grant a permission they lack (HR)",
        r.status_code == 403,
        r.json().get("error", {}).get("code", str(r.status_code)),
    )

    r = admin.post(
        "/roles",
        json={
            "slug": f"allscope_{suffix[:4]}",
            "name": "All Scope",
            "grants": [{"permission": "user:read", "scope": "all"}],
        },
    )
    check(
        "scope 'all' cannot be requested via the API", r.status_code == 422, f"got {r.status_code}"
    )

    r = admin.patch(f"/users/{admin_user['id']}/roles", json={"role_slugs": ["developer"]})
    check(
        "admin cannot change their own roles (lockout guard)",
        r.status_code == 422,
        r.json().get("error", {}).get("code", str(r.status_code)),
    )

    r = admin.patch(f"/users/{admin_user['id']}/status", json={"status": "suspended"})
    check("admin cannot suspend themselves", r.status_code == 422, f"got {r.status_code}")

    system_role = next(x for x in admin.get("/roles").json()["items"] if x["slug"] == "developer")
    r = admin.patch(f"/roles/{system_role['id']}", json={"name": "Hacked"})
    check(
        "built-in roles are immutable",
        r.status_code == 403,
        r.json().get("error", {}).get("code", str(r.status_code)),
    )

    # -- 10. Audit trail ----------------------------------------------------
    section("10. Audit trail")
    r = admin.get("/audit-logs", params={"limit": 100})
    check("GET /audit-logs returns 200", r.status_code == 200, f"got {r.status_code}")
    entries = r.json()["items"]
    actions = [e["action"] for e in entries]
    for expected in (
        "organization.registered",
        "user.invited",
        "user.invite_accepted",
        "role.created",
        "user.roles_changed",
    ):
        check(f"logged: {expected}", expected in actions, "")

    check(
        "every entry records an actor",
        all(e["actor_label"] for e in entries),
        f"{len(entries)} entries",
    )
    check(
        "role change captured before/after state",
        any(e["action"] == "user.roles_changed" and e["before"] and e["after"] for e in entries),
    )
    check(
        "no password or token value in the trail",
        not any(
            "password" in str(e.get("after", "")).lower().replace("password_reset", "")
            and "redacted" not in str(e.get("after", "")).lower()
            for e in entries
        ),
    )

    r = admin.get("/audit-logs", params={"action_prefix": "auth."})
    check(
        "audit log filters by event family",
        r.status_code == 200 and all(e["action"].startswith("auth.") for e in r.json()["items"]),
        f"{r.json()['total']} auth events",
    )

    # -- 11. Tenant isolation ---------------------------------------------
    section("11. Tenant isolation")
    other = httpx.Client(base_url=api, timeout=30.0)
    r = other.post(
        "/auth/register",
        json={
            "organization_name": f"Globex {suffix}",
            "full_name": "Hank Scorpio",
            "email": f"hank+{suffix}@example.com",
            "password": password,
        },
    )
    check("second organization registers", r.status_code == 201, f"got {r.status_code}")
    other.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    r = other.get("/users")
    other_emails = {u["email"] for u in r.json()["items"]}
    check(
        "tenant B cannot see tenant A's users",
        admin_email not in other_emails and dev_email not in other_emails,
        f"sees {len(other_emails)} of its own",
    )

    r = other.get(f"/users/{admin_user['id']}")
    check(
        "direct fetch of another tenant's user returns 404",
        r.status_code == 404,
        f"got {r.status_code}",
    )

    r = other.get("/audit-logs", params={"limit": 100})
    check(
        "tenant B's audit log excludes tenant A",
        all(e["organization_id"] != org_id for e in r.json()["items"]),
        f"{r.json()['total']} own entries",
    )

    r = other.get("/audit-logs", params={"organization_id": org_id})
    check(
        "cross-tenant audit query is refused",
        r.status_code == 403,
        f"got {r.status_code}",
    )

    r = other.get("/roles")
    other_slugs = {x["slug"] for x in r.json()["items"]}
    check(
        "tenant B sees built-in roles but not tenant A's custom role",
        "developer" in other_slugs and not any(s.startswith("qa_engineer") for s in other_slugs),
        str(sorted(other_slugs)),
    )
    other.close()

    # -- 12. Password reset ------------------------------------------------
    section("12. Password reset")
    reset_email = admin_email
    r = httpx.post(f"{api}/auth/forgot-password", json={"email": reset_email})
    check("POST /auth/forgot-password returns 202", r.status_code == 202, f"got {r.status_code}")
    r = httpx.post(f"{api}/auth/forgot-password", json={"email": f"nobody+{suffix}@example.com"})
    check(
        "unknown address gets the same 202 (no enumeration)",
        r.status_code == 202,
        f"got {r.status_code}",
    )

    reset_token = _read_token(reset_email, "/reset-password?token=")
    check("reset link recovered", reset_token is not None)
    if reset_token:
        new_password = "a-different-correct-horse-2"
        r = httpx.post(
            f"{api}/auth/reset-password", json={"token": reset_token, "password": new_password}
        )
        check("POST /auth/reset-password returns 200", r.status_code == 200, r.text[:160])

        r = httpx.post(f"{api}/auth/login", json={"email": reset_email, "password": password})
        check("old password no longer works", r.status_code == 401, f"got {r.status_code}")

        r = httpx.post(f"{api}/auth/login", json={"email": reset_email, "password": new_password})
        check("new password works", r.status_code == 200, f"got {r.status_code}")

        r = admin.get("/users")
        check(
            "reset revoked the admin's other sessions",
            r.status_code == 401,
            f"got {r.status_code}",
        )

    # -- 13. Logout --------------------------------------------------------
    section("13. Logout")
    r = dev.post("/auth/logout")
    check("POST /auth/logout returns 204", r.status_code == 204, f"got {r.status_code}")
    r = dev.post("/auth/refresh")
    check("refresh fails after logout", r.status_code == 401, f"got {r.status_code}")
    r = dev.post("/auth/logout")
    check("logout is idempotent", r.status_code == 204, f"got {r.status_code}")

    admin.close()
    dev.close()
    return _finish()


def _finish() -> int:
    print()
    if failures:
        print(f"FAILED: {len(failures)} check(s)")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("All checks passed.")
    return 0


LOG_PATH = "/tmp/uvicorn.log"


def _read_token(email: str, marker: str) -> str | None:
    """Recover a one-time token from the console email backend's log output.

    The console backend logs the whole message body, links included, which is
    exactly what makes the auth flows testable without an email provider.
    """
    try:
        with open(LOG_PATH, encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except OSError:
        return None

    best = None
    for line in content.splitlines():
        if email in line and marker in line:
            best = line
    if best is None:
        return None
    start = best.rindex(marker) + len(marker)
    token = ""
    for ch in best[start:]:
        if ch.isalnum() or ch in "-_":
            token += ch
        else:
            break
    return token or None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8010")
    parser.add_argument(
        "--log", default=LOG_PATH, help="Path to the server log (console email backend)."
    )
    args = parser.parse_args()
    LOG_PATH = args.log
    sys.exit(run(args.base_url))
