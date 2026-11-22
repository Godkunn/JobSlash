"""FastAPI route for system telemetry, index statistics, sync history, and eval report (/api/system/stats)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.in_memory import get_in_memory_store
from app.models.schemas import SyncRunSummary, SystemStatsResponse
from app.services.memory import get_optional_db

router = APIRouter(prefix="/api/system", tags=["system"])


def _load_eval_report() -> dict[str, Any] | None:
    """Read eval_report JSON dynamically from settings.eval_report_abs_path; return None if missing."""
    settings = get_settings()
    report_path = settings.eval_report_abs_path
    if not report_path.is_file():
        return None
    try:
        raw = report_path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


@router.get("/stats", response_model=SystemStatsResponse)
async def get_system_stats(
    session: AsyncSession | None = Depends(get_optional_db),
) -> SystemStatsResponse:
    """Return index health counters, user count, recent sync runs, and latest evaluation report."""
    eval_report = _load_eval_report()
    store = get_in_memory_store()

    if session is not None:
        try:
            counts_res = await session.execute(
                text(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM jobs WHERE is_active = TRUE) AS active_jobs,
                        (SELECT COUNT(*) FROM jobs) AS total_jobs,
                        (SELECT COUNT(*) FROM jobs WHERE is_active = FALSE) AS expired_jobs,
                        (SELECT COUNT(*) FROM users) AS total_users,
                        (SELECT COUNT(*) FROM conversations) AS total_conversations,
                        (SELECT COALESCE(SUM(embedding_calls_saved), 0) FROM sync_runs) AS emb_saved
                    """
                )
            )
            c_row = counts_res.mappings().one()

            src_res = await session.execute(
                text(
                    """
                    SELECT source, COUNT(*) AS cnt
                    FROM jobs
                    WHERE is_active = TRUE
                    GROUP BY source
                    ORDER BY source ASC
                    """
                )
            )
            sources_breakdown = {r["source"]: int(r["cnt"]) for r in src_res.mappings().all()}

            sync_res = await session.execute(
                text(
                    """
                    SELECT
                        id, started_at, finished_at, status,
                        sources_attempted, sources_succeeded, sources_failed,
                        jobs_fetched, jobs_inserted, jobs_updated,
                        jobs_unchanged, jobs_expired,
                        embedding_calls_made, embedding_calls_saved,
                        error_summary
                    FROM sync_runs
                    ORDER BY started_at DESC
                    LIMIT 5
                    """
                )
            )
            recent_syncs = [
                SyncRunSummary(
                    id=r["id"],
                    started_at=r["started_at"],
                    finished_at=r["finished_at"],
                    status=r["status"],
                    sources_attempted=list(r["sources_attempted"] or []),
                    sources_succeeded=list(r["sources_succeeded"] or []),
                    sources_failed=list(r["sources_failed"] or []),
                    jobs_fetched=int(r["jobs_fetched"] or 0),
                    jobs_inserted=int(r["jobs_inserted"] or 0),
                    jobs_updated=int(r["jobs_updated"] or 0),
                    jobs_unchanged=int(r["jobs_unchanged"] or 0),
                    jobs_expired=int(r["jobs_expired"] or 0),
                    embedding_calls_made=int(r["embedding_calls_made"] or 0),
                    embedding_calls_saved=int(r["embedding_calls_saved"] or 0),
                    error_summary=r["error_summary"],
                )
                for r in sync_res.mappings().all()
            ]
            # Fallback to in-memory sync_runs if DB had none but store recorded runs
            if not recent_syncs and store.sync_runs:
                recent_syncs = [
                    SyncRunSummary.model_validate(sr) for sr in reversed(store.sync_runs[-5:])
                ]

            active_db = int(c_row["active_jobs"] or 0)
            total_db = int(c_row["total_jobs"] or 0)
            users_db = int(c_row["total_users"] or 0)

            # Use max with in-memory store if DB is empty or partially synced
            mem_active = sum(1 for j in store.jobs.values() if j.get("is_active", True))
            mem_total = len(store.jobs)
            mem_users = len(store.users)

            return SystemStatsResponse(
                status="ok",
                active_jobs_count=active_db if total_db > 0 else mem_active,
                total_jobs_count=total_db if total_db > 0 else mem_total,
                expired_jobs_count=int(c_row["expired_jobs"] or 0)
                if total_db > 0
                else (mem_total - mem_active),
                total_users_count=max(users_db, mem_users),
                total_conversations_count=max(
                    int(c_row["total_conversations"] or 0),
                    len(store.conversations),
                ),
                embedding_calls_saved_total=max(
                    int(c_row["emb_saved"] or 0),
                    sum(int(s.get("embedding_calls_saved", 0)) for s in store.sync_runs),
                ),
                sources_breakdown=sources_breakdown,
                last_sync=recent_syncs[0] if recent_syncs else None,
                recent_syncs=recent_syncs,
                eval_report=eval_report,
            )
        except Exception:
            try:
                await session.rollback()
            except Exception:
                pass

    active_jobs = [j for j in store.jobs.values() if j.get("is_active", True)]
    total_jobs = len(store.jobs)
    expired_jobs = total_jobs - len(active_jobs)
    sources_breakdown: dict[str, int] = {}
    for j in active_jobs:
        src = str(j.get("source") or "unknown")
        sources_breakdown[src] = sources_breakdown.get(src, 0) + 1

    recent_syncs_mem = [
        SyncRunSummary.model_validate(sr) for sr in reversed(store.sync_runs[-5:])
    ]
    emb_saved_total = sum(s.embedding_calls_saved for s in recent_syncs_mem)

    return SystemStatsResponse(
        status="ok",
        active_jobs_count=len(active_jobs),
        total_jobs_count=total_jobs,
        expired_jobs_count=expired_jobs,
        total_users_count=len(store.users),
        total_conversations_count=len(store.conversations),
        embedding_calls_saved_total=emb_saved_total,
        sources_breakdown=sources_breakdown,
        last_sync=recent_syncs_mem[0] if recent_syncs_mem else None,
        recent_syncs=recent_syncs_mem,
        eval_report=eval_report,
    )
