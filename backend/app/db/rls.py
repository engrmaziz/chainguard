"""PostgreSQL Row-Level Security (RLS) setup and FastAPI tenant-scoped dependency.

Compatible with both local PostgreSQL (strict non-superuser role `chainguard_app`)
and Neon Free (where `neondb_owner` may not have CREATEROLE privileges).
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import AsyncGenerator

from fastapi import Header, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.config import get_settings
from app.db.session import get_session_factory

logger = logging.getLogger(__name__)

TENANT_SCOPED_TABLES: tuple[str, ...] = (
    "suppliers",
    "backup_suppliers",
    "skus",
    "purchase_orders",
    "disruption_events",
    "audit_logs",
)

RLS_ROLE_NAME = "chainguard_app"

_rls_role_available: bool | None = None


async def init_rls(engine: AsyncEngine) -> None:
    """Create non-superuser RLS role when permitted, and enforce RLS policies on all tenant tables."""
    global _rls_role_available
    async with engine.begin() as conn:
        # Attempt to create non-superuser role for strict RLS enforcement (gracefully skipped on Neon Free)
        await conn.execute(
            text(
                f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RLS_ROLE_NAME}') THEN
                        CREATE ROLE {RLS_ROLE_NAME} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                    END IF;
                EXCEPTION WHEN insufficient_privilege THEN
                    RAISE NOTICE 'Skipping role creation for {RLS_ROLE_NAME} due to insufficient privilege';
                END
                $$;
                """
            )
        )

        role_exists = bool(
            (
                await conn.execute(
                    text("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = :r)"),
                    {"r": RLS_ROLE_NAME},
                )
            ).scalar()
        )

        if role_exists:
            try:
                await conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {RLS_ROLE_NAME}"))
                await conn.execute(
                    text(
                        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {RLS_ROLE_NAME}"
                    )
                )
                await conn.execute(
                    text(
                        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {RLS_ROLE_NAME}"
                    )
                )
                await conn.execute(
                    text(
                        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {RLS_ROLE_NAME}"
                    )
                )
                _rls_role_available = True
            except Exception as exc:
                logger.info("Skipping GRANT to %s (%s)", RLS_ROLE_NAME, exc)
                _rls_role_available = False
        else:
            _rls_role_available = False

        for table in TENANT_SCOPED_TABLES:
            await conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
            await conn.execute(
                text(f"DROP POLICY IF EXISTS tenant_isolation_policy ON {table}")
            )
            await conn.execute(
                text(
                    f"""
                    CREATE POLICY tenant_isolation_policy ON {table}
                    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                    """
                )
            )


async def _check_rls_role_available(session: AsyncSession) -> bool:
    """Check once whether current_user can assume chainguard_app (skipped on Vercel)."""
    global _rls_role_available
    if os.getenv("VERCEL") == "1":
        return False
    if _rls_role_available is not None:
        return _rls_role_available
    res = await session.execute(
        text(
            """
            SELECT CASE
                WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :r)
                THEN pg_has_role(current_user, :r, 'MEMBER')
                ELSE false
            END
            """
        ),
        {"r": RLS_ROLE_NAME},
    )
    _rls_role_available = bool(res.scalar())
    return _rls_role_available


async def set_tenant_context(session: AsyncSession, tenant_id: uuid.UUID | str) -> None:
    """Set transaction-local app.current_tenant_id and assume chainguard_app only when permitted."""
    parsed = str(uuid.UUID(str(tenant_id)))
    if os.getenv("VERCEL") != "1" and await _check_rls_role_available(session):
        await session.execute(text(f"SET LOCAL ROLE {RLS_ROLE_NAME}"))
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": parsed},
    )


def resolve_tenant_id(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> uuid.UUID:
    """Extract X-Tenant-ID header or fall back to the seeded Demo Tenant UUID."""
    settings = get_settings()
    raw = (x_tenant_id or "").strip() or settings.default_tenant_id
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid X-Tenant-ID UUID: {raw}",
        ) from exc


async def get_tenant_db(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> AsyncGenerator[tuple[AsyncSession, uuid.UUID], None]:
    """FastAPI dependency providing an RLS-enforced AsyncSession scoped to X-Tenant-ID."""
    tenant_id = resolve_tenant_id(x_tenant_id)
    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(session, tenant_id)
            yield session, tenant_id
