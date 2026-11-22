"""Async SQLAlchemy engine & session management with Neon PgBouncer & SSL support."""

from __future__ import annotations

import asyncio
import os
import ssl
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

_engine: AsyncEngine | None = None
_engine_connect_key: tuple[Any, ...] | None = None
_engine_loop: asyncio.AbstractEventLoop | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_session_factory_engine: AsyncEngine | None = None


def normalize_database_url(raw_url: str) -> tuple[str, dict[str, Any]]:
    """Normalize a PostgreSQL URL for asyncpg + Neon PgBouncer transaction mode.

    - Rewrites ``postgres://``, ``postgresql://``, and ``postgres+asyncpg://`` schemes
      to ``postgresql+asyncpg://``.
    - Sets ``statement_cache_size=0`` in ``connect_args`` for ``postgresql+asyncpg`` URLs.
    - Extracts ``sslmode`` and ``sslrootcert``, maps ``sslmode`` (or standalone
      ``sslrootcert``, treated as ``verify-ca``) into ``connect_args["ssl"]`` using
      ``ssl.SSLContext`` where appropriate (avoiding ``asyncpg`` missing-root.crt errors),
      and strips ``sslmode``, ``channel_binding``, and ``sslrootcert`` from the URL query string.
    """
    parts = urlsplit(raw_url.strip())
    scheme = parts.scheme
    if scheme in ("postgres", "postgresql", "postgres+asyncpg"):
        scheme = "postgresql+asyncpg"

    is_asyncpg_postgres = scheme == "postgresql+asyncpg" or scheme.startswith("postgresql+asyncpg")
    connect_args: dict[str, Any] = {}
    query_str = parts.query

    if is_asyncpg_postgres:
        connect_args["statement_cache_size"] = 0
        raw_pairs = parse_qsl(parts.query, keep_blank_values=True)
        sslmode: str | None = None
        sslrootcert: str | None = None
        filtered_pairs: list[tuple[str, str]] = []

        for key, value in raw_pairs:
            lowered = key.lower()
            if lowered == "sslmode":
                sslmode = value.strip().lower() or None
            elif lowered == "sslrootcert":
                sslrootcert = value.strip() or None
            elif lowered == "channel_binding":
                continue
            else:
                filtered_pairs.append((key, value))

        query_str = urlencode(filtered_pairs, doseq=True)

        if sslmode is None and sslrootcert is not None:
            sslmode = "verify-ca"

        if sslmode is not None:
            if sslmode == "disable":
                connect_args["ssl"] = False
            elif sslmode in ("allow", "prefer"):
                connect_args["ssl"] = sslmode
            elif sslmode == "require":
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                connect_args["ssl"] = ctx
            elif sslmode == "verify-ca":
                ctx = ssl.create_default_context(cafile=sslrootcert)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_REQUIRED
                connect_args["ssl"] = ctx
            elif sslmode == "verify-full":
                ctx = ssl.create_default_context(cafile=sslrootcert)
                ctx.check_hostname = True
                ctx.verify_mode = ssl.CERT_REQUIRED
                connect_args["ssl"] = ctx
            else:
                raise ValueError(f"Unsupported sslmode: {sslmode!r}")

    normalized_url = urlunsplit((scheme, parts.netloc, parts.path, query_str, parts.fragment))
    return normalized_url, connect_args


def _extract_ssl_signature(raw_url: str, connect_args: dict[str, Any]) -> tuple[Any, ...]:
    """Build a comparable signature for SSL / asyncpg connect_args stripped from the URL."""
    sslmode: str | None = None
    sslrootcert: str | None = None
    parts = urlsplit(raw_url.strip())
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered == "sslmode":
            sslmode = value.strip().lower() or None
        elif lowered == "sslrootcert":
            sslrootcert = value.strip() or None

    if sslmode is None and sslrootcert is not None:
        sslmode = "verify-ca"

    ssl_val = connect_args.get("ssl")
    if isinstance(ssl_val, ssl.SSLContext):
        ssl_sig: Any = (
            "SSLContext",
            int(ssl_val.verify_mode),
            bool(ssl_val.check_hostname),
            sslrootcert,
        )
    else:
        ssl_sig = ssl_val

    return (
        connect_args.get("statement_cache_size"),
        sslmode,
        sslrootcert,
        ssl_sig,
    )


def get_engine(database_url: str | None = None) -> AsyncEngine:
    """Return a cached AsyncEngine, recreating safely if the URL, SSL config, or event loop changed."""
    global _engine, _engine_connect_key, _engine_loop, _session_factory, _session_factory_engine

    raw_url = (
        (database_url or "").strip()
        or (os.environ.get("DATABASE_URL") or "").strip()
        or get_settings().DATABASE_URL
    )
    normalized_url, connect_args = normalize_database_url(raw_url)
    connect_key = (normalized_url, _extract_ssl_signature(raw_url, connect_args))

    try:
        current_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if _engine is not None:
        config_changed = connect_key != _engine_connect_key
        loop_changed = (
            current_loop is not None
            and _engine_loop is not None
            and (current_loop is not _engine_loop or _engine_loop.is_closed())
        )
        if config_changed or loop_changed:
            _engine.sync_engine.dispose(close=False)
            _engine = None
            _engine_connect_key = None
            _engine_loop = None
            _session_factory = None
            _session_factory_engine = None
        elif _engine_loop is None and current_loop is not None:
            _engine_loop = current_loop

    if _engine is None:
        engine_kwargs: dict[str, Any] = {}
        if normalized_url.startswith("postgresql"):
            engine_kwargs.update(
                pool_pre_ping=True,
                pool_size=5,
                max_overflow=5,
                pool_recycle=300,
            )
        _engine = create_async_engine(
            normalized_url,
            connect_args=connect_args,
            **engine_kwargs,
        )
        _engine_connect_key = connect_key
        _engine_loop = current_loop

    return _engine


def get_session_factory(
    database_url: str | None = None,
) -> async_sessionmaker[AsyncSession]:
    """Return an async_sessionmaker bound to the active AsyncEngine."""
    global _session_factory, _session_factory_engine

    engine = get_engine(database_url)
    if _session_factory is None or _session_factory_engine is not engine:
        _session_factory = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        _session_factory_engine = engine
    return _session_factory


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an AsyncSession with rollback on unhandled exceptions."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    """Dispose the active AsyncEngine and clear cached engine/session state."""
    global _engine, _engine_connect_key, _engine_loop, _session_factory, _session_factory_engine

    engine = _engine
    engine_loop = _engine_loop
    _engine = None
    _engine_connect_key = None
    _engine_loop = None
    _session_factory = None
    _session_factory_engine = None

    if engine is not None:
        try:
            current_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        if engine_loop is None or (
            current_loop is not None and not engine_loop.is_closed() and engine_loop is current_loop
        ):
            await engine.dispose(close=True)
        else:
            engine.sync_engine.dispose(close=False)
