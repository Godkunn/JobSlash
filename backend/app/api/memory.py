"""FastAPI routes for user preferences CRUD (/api/users/{user_id}/preferences)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import UserPreferences, UserPreferencesUpdate
from app.services.memory import MemoryService, get_optional_db

router = APIRouter(prefix="/api/users", tags=["preferences"])


@router.get("/{user_id}/preferences", response_model=UserPreferences)
async def get_user_preferences(
    user_id: UUID,
    session: AsyncSession | None = Depends(get_optional_db),
) -> UserPreferences:
    """Auto-upsert user and return their saved preferences (or empty defaults)."""
    service = MemoryService()
    return await service.get_preferences(session, user_id)


@router.put("/{user_id}/preferences", response_model=UserPreferences)
async def put_user_preferences(
    user_id: UUID,
    payload: UserPreferencesUpdate,
    session: AsyncSession | None = Depends(get_optional_db),
) -> UserPreferences:
    """Update user preferences (partial or full, preserving tri-state prefer_remote)."""
    service = MemoryService()
    return await service.update_preferences(session, user_id, payload)


@router.delete("/{user_id}/preferences", response_model=UserPreferences)
async def delete_user_preferences(
    user_id: UUID,
    session: AsyncSession | None = Depends(get_optional_db),
) -> UserPreferences:
    """Reset user preferences to empty defaults while retaining the user record."""
    service = MemoryService()
    return await service.delete_preferences(session, user_id)
