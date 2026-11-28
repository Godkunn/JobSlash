"""FastAPI routes for Safe Multi-Platform Job Hunter & Application Tracker (/api/hunter/*)."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import (
    AutoPrepareRequest,
    AutoPrepareResponse,
    HunterScanRequest,
    HunterScanResponse,
    TrackerCreateRequest,
    TrackerDeleteResponse,
    TrackerItem,
    TrackerListResponse,
    TrackerUpdateRequest,
)
from app.services.job_hunter import JobHunterService
from app.services.memory import get_optional_db

router = APIRouter(prefix="/api/hunter", tags=["hunter"])


@router.post("/scan", response_model=HunterScanResponse)
async def scan_jobs_and_platforms(
    payload: HunterScanRequest,
    session: AsyncSession | None = Depends(get_optional_db),
) -> HunterScanResponse:
    """Search active jobs/internships (plus optional zero-auth live feeds) and return safe hunt URLs."""
    return await JobHunterService().scan(session, payload)


@router.post("/auto-prepare", response_model=AutoPrepareResponse)
async def auto_prepare_applications(
    payload: AutoPrepareRequest,
    session: AsyncSession | None = Depends(get_optional_db),
) -> AutoPrepareResponse:
    """Batch-tailor sanitized LaTeX resume + cover notes for top N matching jobs into tracker."""
    return await JobHunterService().auto_prepare(session, payload)


@router.get("/tracker", response_model=TrackerListResponse)
async def get_tracker_items(
    user_id: UUID = Query(..., description="User UUID owning the application tracker"),
    session: AsyncSession | None = Depends(get_optional_db),
) -> TrackerListResponse:
    """List all tracked applications for user_id (auto-upserts user_id)."""
    return await JobHunterService().list_tracker(session, user_id)


@router.post("/tracker", response_model=TrackerItem)
async def create_tracker_item(
    payload: TrackerCreateRequest,
    session: AsyncSession | None = Depends(get_optional_db),
) -> TrackerItem:
    """Save or upsert an application entry in the user's Application Tracker."""
    return await JobHunterService().create_tracker_item(session, payload)


@router.patch("/tracker/{item_id}", response_model=TrackerItem)
async def update_tracker_item(
    item_id: UUID,
    payload: TrackerUpdateRequest,
    session: AsyncSession | None = Depends(get_optional_db),
) -> TrackerItem:
    """Update status, notes, tailored LaTeX, or cover note for a tracked application."""
    return await JobHunterService().update_tracker_item(session, item_id, payload)


@router.delete("/tracker/{item_id}", response_model=TrackerDeleteResponse)
async def delete_tracker_item(
    item_id: UUID,
    user_id: Optional[UUID] = Query(default=None, description="Optional user UUID ownership check"),
) -> TrackerDeleteResponse:
    """Delete an application entry from the tracker by item UUID."""
    return await JobHunterService().delete_tracker_item(item_id, user_id=user_id)
