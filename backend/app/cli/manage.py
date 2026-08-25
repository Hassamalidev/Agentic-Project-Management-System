"""Operational commands.

    python -m app.cli.manage seed
    python -m app.cli.manage seed-demo
    python -m app.cli.manage create-superadmin --email you@example.com
    python -m app.cli.manage grant-role --email x@y.z --role project_manager
    python -m app.cli.manage show-matrix

``seed`` is idempotent and is what the Render start command runs after
``alembic upgrade head``.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from app.cli import demo as demo_seed
from app.core.compat import run_async
from app.core.db import session_scope
from app.core.logging import configure_logging
from app.core.security import hash_password, utcnow
from app.models.rbac import Role, UserRole
from app.models.user import User, UserStatus
from app.permissions.registry import ROLE_DEFINITIONS, SUPER_ADMIN
from app.permissions.seed import seed_system_roles
from app.schemas.common import validate_password_strength
from app.services import audit


async def cmd_seed() -> int:
    async with session_scope(bypass_rls=True) as session:
        roles = await seed_system_roles(session)
    print(f"Seeded {len(roles)} built-in roles: {', '.join(sorted(roles))}")
    return 0


async def cmd_seed_demo(reset: bool) -> int:
    """Create a demo organization with one account per role."""
    async with session_scope(bypass_rls=True) as session:
        await seed_system_roles(session)

        existing = await demo_seed.demo_exists(session)
        if existing is not None:
            if not reset:
                print(
                    f"The demo organization '{demo_seed.DEMO_SLUG}' already exists. "
                    "Re-run with --reset to delete it and its projects, tasks and "
                    "users, then recreate it.",
                    file=sys.stderr,
                )
                return 1
            await demo_seed.wipe_demo(session, existing)

        await demo_seed.seed_demo(session)

    print(demo_seed.describe())
    return 0


async def cmd_create_superadmin(email: str, full_name: str, password: str | None) -> int:
    """Create the platform operator account.

    Super Admin has no organization: it exists above every tenant, which is why
    this cannot be done through the API - there is no organization context in
    which to authorize the request.
    """
    email = email.strip().lower()
    if password is None:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Confirm password: "):
            print("Passwords do not match.", file=sys.stderr)
            return 1
    try:
        validate_password_strength(password)
    except ValueError as exc:
        print(f"Weak password: {exc}", file=sys.stderr)
        return 1
    if len(password) < 12:
        print("Password must be at least 12 characters.", file=sys.stderr)
        return 1

    async with session_scope(bypass_rls=True) as session:
        await seed_system_roles(session)

        if await session.scalar(select(User).where(User.email == email)):
            print(f"A user with email {email} already exists.", file=sys.stderr)
            return 1

        role = await session.scalar(
            select(Role).where(Role.slug == SUPER_ADMIN, Role.organization_id.is_(None))
        )
        if role is None:  # pragma: no cover - seeding failure
            print("Super Admin role missing after seed.", file=sys.stderr)
            return 1

        user = User(
            organization_id=None,
            email=email,
            password_hash=hash_password(password),
            full_name=full_name,
            status=UserStatus.ACTIVE,
            is_email_verified=True,
            email_verified_at=utcnow(),
        )
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role.id))

        await audit.record(
            session,
            action="user.superadmin_created",
            resource_type="user",
            resource_id=user.id,
            actor_label="cli",
            after={"email": email, "full_name": full_name},
            context={"source": "cli"},
            only_changes=False,
        )
    print(f"Super Admin created: {email}")
    return 0


async def cmd_grant_role(email: str, role_slug: str) -> int:
    async with session_scope(bypass_rls=True) as session:
        user = await session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            print(f"No user with email {email}.", file=sys.stderr)
            return 1

        role = await session.scalar(
            select(Role).where(
                Role.slug == role_slug,
                Role.organization_id.in_([user.organization_id]) | Role.organization_id.is_(None),
            )
        )
        if role is None:
            print(f"No role '{role_slug}' visible to that user's organization.", file=sys.stderr)
            return 1

        exists = await session.scalar(
            select(UserRole).where(UserRole.user_id == user.id, UserRole.role_id == role.id)
        )
        if exists:
            print(f"{email} already holds '{role_slug}'.")
            return 0

        session.add(UserRole(user_id=user.id, role_id=role.id))
        await audit.record(
            session,
            action="user.roles_changed",
            resource_type="user",
            resource_id=user.id,
            organization_id=user.organization_id,
            actor_label="cli",
            after={"granted_role": role_slug},
            context={"source": "cli"},
            only_changes=False,
        )
    print(f"Granted '{role_slug}' to {email}.")
    return 0


async def cmd_show_matrix() -> int:
    """Print the permission matrix from the code registry as a table."""
    slugs = [r.slug for r in ROLE_DEFINITIONS]
    permissions: dict[str, dict[str, str]] = {}
    for definition in ROLE_DEFINITIONS:
        for permission, scope in definition.grants:
            permissions.setdefault(permission.key, {})[definition.slug] = scope.value

    width = max(len(k) for k in permissions) + 2
    col = 14
    print("permission".ljust(width) + "".join(s[: col - 1].ljust(col) for s in slugs))
    print("-" * (width + col * len(slugs)))
    for key in sorted(permissions):
        row = permissions[key]
        print(key.ljust(width) + "".join((row.get(s, "-"))[: col - 1].ljust(col) for s in slugs))
    return 0


def main() -> int:
    configure_logging()
    parser = argparse.ArgumentParser(prog="manage", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("seed", help="Seed permissions and built-in roles (idempotent).")

    sa = sub.add_parser("create-superadmin", help="Create the platform operator account.")
    sa.add_argument("--email", required=True)
    sa.add_argument("--full-name", default="Super Admin")
    sa.add_argument(
        "--password",
        default=None,
        help="Omit to be prompted (which keeps it out of your shell history).",
    )

    gr = sub.add_parser("grant-role", help="Grant a role to an existing user.")
    gr.add_argument("--email", required=True)
    gr.add_argument("--role", required=True)

    sd = sub.add_parser("seed-demo", help="Create a demo organization with one account per role.")
    sd.add_argument(
        "--reset",
        action="store_true",
        help="Delete an existing demo organization (and all its data) first.",
    )

    sub.add_parser("show-matrix", help="Print the role/permission matrix.")

    args = parser.parse_args()

    if args.command == "seed":
        return run_async(cmd_seed())
    if args.command == "seed-demo":
        return run_async(cmd_seed_demo(args.reset))
    if args.command == "create-superadmin":
        return run_async(cmd_create_superadmin(args.email, args.full_name, args.password))
    if args.command == "grant-role":
        return run_async(cmd_grant_role(args.email, args.role))
    if args.command == "show-matrix":
        return run_async(cmd_show_matrix())
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
