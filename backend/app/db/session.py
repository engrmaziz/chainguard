"""Async SQLAlchemy engine and session factory with Neon PostgreSQL & Vercel NullPool support."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.db.models import Base

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None

LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "postgres", "::1"}


def normalize_database_url(raw_url: str) -> tuple[str, dict[str, Any]]:
    """
    Normalize PostgreSQL URLs for asyncpg + Neon Free compatibility:
    - Convert postgresql:// or postgres:// -> postgresql+asyncpg://
    - Strip sslmode and channel_binding query parameters (unsupported by asyncpg URLs)
    - Enable SSL + statement_cache_size=0 for remote/Neon hosts or when sslmode=require
    """
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    parts = urlsplit(url)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)

    ssl_required = False
    filtered_pairs: list[tuple[str, str]] = []
    for key, val in query_pairs:
        k_lower = key.lower()
        if k_lower == "sslmode":
            if val.lower() in ("require", "verify-ca", "verify-full"):
                ssl_required = True
            continue
        if k_lower == "channel_binding":
            continue
        filtered_pairs.append((key, val))

    host = (parts.hostname or "").lower()
    is_remote = bool(host) and host not in LOCAL_DB_HOSTS

    clean_url = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(filtered_pairs), parts.fragment)
    )

    connect_args: dict[str, Any] = {}
    if is_remote or ssl_required:
        connect_args["ssl"] = True
        connect_args["statement_cache_size"] = 0

    return clean_url, connect_args


def get_engine() -> AsyncEngine:
    """Return singleton async SQLAlchemy engine tuned for local Docker or Vercel+Neon."""
    global _engine
    if _engine is None:
        settings = get_settings()
        clean_url, connect_args = normalize_database_url(settings.database_url)
        is_vercel = os.getenv("VERCEL") == "1"

        engine_kwargs: dict[str, Any] = {
            "echo": False,
            "pool_pre_ping": True,
            "connect_args": connect_args,
        }
        if is_vercel:
            engine_kwargs["poolclass"] = NullPool
        else:
            engine_kwargs["pool_size"] = 10
            engine_kwargs["max_overflow"] = 20

        _engine = create_async_engine(clean_url, **engine_kwargs)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return singleton async session maker."""
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    """Dispose the global async engine (useful for test teardown)."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def init_db() -> None:
    """Enable required PostgreSQL extensions and create tables if needed."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        await conn.run_sync(Base.metadata.create_all)


async def get_raw_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an unscoped async DB session (for admin/tenant-list routes)."""
    factory = get_session_factory()
    async with factory() as session:
        yield session
