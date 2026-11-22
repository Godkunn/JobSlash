"""CLI entrypoint for JobSlash live incremental job synchronization."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.db.database import dispose_engine  # noqa: E402
from app.db.init_db import init_db  # noqa: E402
from app.services.ingestion import sync_jobs  # noqa: E402


async def _cli_main(limit: int, run_init_db: bool) -> dict[str, Any]:
    try:
        if run_init_db:
            try:
                await init_db()
            except Exception:
                pass
        summary = await sync_jobs(limit=limit)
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
    args = parser.parse_args()
    result = asyncio.run(_cli_main(limit=args.limit, run_init_db=args.init_db))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
