"""Async SQLAlchemy engine/session plus tenant scoping.

Tenant isolation is enforced at two independent layers:

1. Application layer (primary) - every tenant-scoped query filters on
   ``organization_id``; see ``app.api.deps``.
2. Postgres row-level security (defense in depth) - policies compare
   ``organization_id`` against the ``app.current_org`` session variable, which
   is set per-request from the authenticated principal.

RLS fails CLOSED: an unscoped session matches zero rows, because
``current_setting('app.current_org', true)`` returns NULL and ``col = NULL`` is
never true. A small number of operations legitimately need to read across
tenants (login by email, Super Admin queries, migrations). Those must opt in
explicitly via ``bypass_rls=True``, which flips the ``app.bypass_rls`` session
variable. Every such call site should be obvious in review - that is the point.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_recycle=settings.db_pool_recycle,
    # Neon's compute auto-suspends when idle; pre_ping discards connections that
    # died during suspension instead of surfacing them as request errors.
    pool_pre_ping=True,
    connect_args={
        # Without a bound, an unreachable database makes every request hang on
        # the OS TCP timeout instead of failing. The exception handler turns a
        # refusal into a 503 immediately, which is a far better answer than a
        # request that never returns. Generous enough for a Neon compute that
        # is waking from suspend, short enough that a genuinely dead host is
        # reported rather than waited on.
        "connect_timeout": settings.db_connect_timeout,
    },
)

SessionLocal = async_sessionmaker(
    bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)


async def apply_tenant_context(
    session: AsyncSession, *, organization_id: UUID | None, bypass_rls: bool = False
) -> None:
    """Bind the current tenant to the session's transaction.

    ``set_config(..., is_local => true)`` is the parameterisable form of
    ``SET LOCAL``: it is scoped to the surrounding transaction and therefore
    safe with transaction-mode connection pooling (which is what Neon's pooled
    endpoint uses).
    """
    if not settings.enable_rls:
        return
    await session.execute(
        text("SELECT set_config('app.current_org', :org, true)"),
        {"org": str(organization_id) if organization_id else ""},
    )
    await session.execute(
        text("SELECT set_config('app.bypass_rls', :flag, true)"),
        {"flag": "on" if bypass_rls else "off"},
    )


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: an unscoped session (RLS sees nothing until scoped).

    Route handlers should normally depend on ``get_scoped_db`` from
    ``app.api.deps``, which layers the authenticated tenant on top of this.
    """
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope(
    *, organization_id: UUID | None = None, bypass_rls: bool = False
) -> AsyncIterator[AsyncSession]:
    """Standalone session for CLI commands, seeds and tests."""
    async with SessionLocal() as session:
        await apply_tenant_context(session, organization_id=organization_id, bypass_rls=bypass_rls)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
