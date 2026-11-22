"""Idempotent PostgreSQL schema bootstrapper using asyncpg Simple Query Protocol."""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path

from sqlalchemy.util import greenlet_spawn

from app.db.database import dispose_engine, get_engine

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


async def init_db(database_url: str | None = None) -> None:
    """Execute schema.sql idempotently against PostgreSQL via asyncpg Simple Query Protocol."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    engine = get_engine(database_url)
    raw_conn = await engine.raw_connection()
    try:
        driver_conn = getattr(raw_conn, "driver_connection", None)
        if driver_conn is None:
            raise RuntimeError("Database raw connection has no driver_connection")
        await driver_conn.execute(schema_sql)
    finally:
        close_fn = getattr(raw_conn, "close", None)
        if callable(close_fn):
            if inspect.iscoroutinefunction(close_fn):
                await close_fn()
            else:
                maybe_awaitable = await greenlet_spawn(close_fn)
                if inspect.isawaitable(maybe_awaitable):
                    await maybe_awaitable


async def _main() -> None:
    try:
        await init_db()
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(_main())
