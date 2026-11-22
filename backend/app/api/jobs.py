"""FastAPI routes for listing/searching jobs, recording feedback, and triggering ingestion sync."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import (
    ExperienceLevel,
    FeedbackRequest,
    FeedbackResponse,
    JobListResponse,
    RoleType,
    SearchQuery,
    SyncRunSummary,
)
from app.services.memory import MemoryService, get_optional_db
from app.services.search import SearchService

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("", response_model=JobListResponse)
async def list_or_search_jobs(
    q: str = Query(default="", description="Optional search query"),
    user_id: Optional[UUID] = Query(default=None, description="Optional user UUID for personalization"),
    is_remote: Optional[bool] = Query(default=None),
    experience_level: Optional[ExperienceLevel] = Query(default=None),
    role_type: Optional[RoleType] = Query(default=None),
    min_salary_inr: Optional[int] = Query(default=None, ge=0),
    location: Optional[str] = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession | None = Depends(get_optional_db),
) -> JobListResponse:
    """List active jobs or execute hybrid search with personalization and filters."""
    user_skills: list[str] = []
    if user_id is not None:
        prefs = await MemoryService().get_preferences(session, user_id)
        user_skills = list(prefs.skills)

    search_params = SearchQuery(
        query=q,
        user_id=user_id,
        is_remote=is_remote,
        experience_level=experience_level,
        role_type=role_type,
        min_salary_inr=min_salary_inr,
        location=location,
        user_skills=user_skills,
        limit=limit,
        search_mode="hybrid",
    )
    res = await SearchService().search(session, search_params)
    return JobListResponse(
        jobs=res.jobs,
        total=res.total,
        latency_ms=res.latency_ms,
    )


@router.post("/sync", response_model=SyncRunSummary)
async def trigger_jobs_sync(
    limit: int = Query(default=40, ge=1, le=200),
    session: AsyncSession | None = Depends(get_optional_db),
) -> SyncRunSummary:
    """Trigger an incremental multi-source job ingestion sync run."""
    from app.services.ingestion import IngestionService

    service = IngestionService()
    if hasattr(service, "sync_all"):
        return await service.sync_all(session, limit=limit)
    if hasattr(service, "sync"):
        return await service.sync(session, limit=limit)
    return await service.run_sync(session, limit=limit)


@router.post("/{job_id}/feedback", response_model=FeedbackResponse)
async def post_job_feedback(
    job_id: UUID,
    payload: FeedbackRequest,
    session: AsyncSession | None = Depends(get_optional_db),
) -> FeedbackResponse:
    """Record a user-job interaction event (view, save, dismiss, apply_click)."""
    service = MemoryService()
    return await service.record_feedback(
        session=session,
        user_id=payload.user_id,
        job_id=job_id,
        action=payload.action,
    )
