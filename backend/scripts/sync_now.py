"""CLI entrypoint for JobSlash live incremental job synchronization."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import text

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.config import Settings, get_settings  # noqa: E402
from app.db.database import dispose_engine, get_session_factory  # noqa: E402
from app.db.init_db import init_db  # noqa: E402
from app.services.ingestion import sync_extended_jobs, sync_jobs  # noqa: E402


async def _probe_db(timeout_seconds: float = 2.5) -> tuple[bool, str | None]:
    """Check whether the configured PostgreSQL database accepts connections."""
    try:
        session_factory = get_session_factory()

        async def _ping() -> None:
            async with session_factory() as session:
                await session.execute(text("SELECT 1"))

        await asyncio.wait_for(_ping(), timeout=timeout_seconds)
        return True, None
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _resolve_effective_settings(settings: Settings) -> Settings:
    """Fall back to MOCK_MODE=true when no embedding API key is configured for CLI runs."""
    if not settings.MOCK_MODE and not settings.effective_embedding_api_key:
        print(
            "[sync_now] LLM_API_KEY/EMBEDDING_API_KEY not configured; using MOCK_MODE=true for embeddings.",
            file=sys.stderr,
        )
        return settings.model_copy(update={"MOCK_MODE": True})
    return settings


async def _cli_main(
    limit: int,
    run_init_db: bool,
    strict_db: bool = False,
    extended: bool = False,
) -> dict[str, Any]:
    settings = _resolve_effective_settings(get_settings())
    sync_fn = sync_extended_jobs if extended else sync_jobs

    try:
        if strict_db:
            db_ok, db_err = await _probe_db()
            if not db_ok:
                raise RuntimeError(
                    f"PostgreSQL database is unreachable (--strict-db): {db_err}"
                )
            if run_init_db:
                await init_db()
            summary = await sync_fn(limit=limit, settings=settings, strict_db=True)
            return summary.model_dump(mode="json")

        if run_init_db:
            db_ok, db_err = await _probe_db()
            if db_ok:
                try:
                    await init_db()
                except Exception as exc:
                    print(
                        f"[sync_now] init_db() failed ({exc}); continuing with graceful fallback.",
                        file=sys.stderr,
                    )
            else:
                print(
                    f"[sync_now] PostgreSQL unreachable ({db_err}); skipping init_db() and running in-memory fallback.",
                    file=sys.stderr,
                )

        summary = await sync_fn(limit=limit, settings=settings)
        return summary.model_dump(mode="json")
    finally:
        await dispose_engine()


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="Synchronize live tech jobs from Remotive, Arbeitnow, and Greenhouse boards."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=settings.INGESTION_DEFAULT_LIMIT,
        help="Maximum jobs to ingest per source (default: INGESTION_DEFAULT_LIMIT=40).",
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Run idempotent schema init_db() before syncing.",
    )
    parser.add_argument(
        "--strict-db",
        action="store_true",
        help="Exit non-zero if PostgreSQL is unreachable or schema initialization fails.",
    )
    parser.add_argument(
        "--extended",
        action="store_true",
        help="Include extended zero-auth ATS feeds (Lever, Ashby, extra Greenhouse boards).",
    )
    args = parser.parse_args()
    try:
        result = asyncio.run(
            _cli_main(
                limit=args.limit,
                run_init_db=args.init_db,
                strict_db=args.strict_db,
                extended=args.extended,
            )
        )
    except Exception as exc:
        print(f"[sync_now] Error: {exc}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
