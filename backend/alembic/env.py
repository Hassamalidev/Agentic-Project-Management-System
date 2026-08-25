"""Alembic environment.

Migrations run against a *direct* (non-pooled) connection. Neon's pooled endpoint
is transaction-mode PgBouncer, which cannot execute the session-level DDL and
advisory locks Alembic relies on. If DATABASE_URL points at a ``-pooler`` host,
the URL is rewritten here to the direct endpoint automatically.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.compat import run_async
from app.core.config import settings
from app.models import Base  # noqa: F401 - imports every model into the metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _migration_url() -> str:
    # MIGRATION_DATABASE_URL is the schema owner; DATABASE_URL is the reduced
    # runtime role, which has no DDL rights.
    url = settings.alembic_url
    if "-pooler." in url:
        # PgBouncer in transaction mode breaks Alembic's locking; use the direct
        # endpoint for DDL and let the app keep using the pooled one at runtime.
        url = url.replace("-pooler.", ".")
    return url


config.set_main_option("sqlalchemy.url", _migration_url().replace("%", "%%"))


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """Keep autogenerate from trying to manage things it did not create."""
    if type_ == "table" and name in {"spatial_ref_sys"}:
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=_migration_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        # Migrations run as the table owner, and the RLS policies use FORCE ROW
        # LEVEL SECURITY - which applies to the owner too. Without this, a future
        # data backfill would silently match zero rows.
        await connection.execute(text("SELECT set_config('app.bypass_rls', 'on', false)"))
        await connection.run_sync(do_run_migrations)
        # That set_config opened a transaction, so Alembic's own
        # begin_transaction() became a no-op and will not commit for us. The
        # commit has to happen here or every migration silently rolls back.
        await connection.commit()
    await connectable.dispose()


def run_migrations_online() -> None:
    run_async(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
