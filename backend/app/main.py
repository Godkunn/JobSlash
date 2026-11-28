"""FastAPI application entrypoint with CORS, dual-mode lifespan bootstrap, health checks & 9 REST routes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.chat import router as chat_router
from app.api.hunter import router as hunter_router
from app.api.jobs import router as jobs_router
from app.api.memory import router as memory_router
from app.api.resume import router as resume_router
from app.api.system import router as system_router
from app.config import get_settings
from app.db.database import dispose_engine
from app.db.in_memory import get_in_memory_store


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure in-memory benchmark store is ready and dispose async database engine on shutdown."""
    get_in_memory_store()
    try:
        yield
    finally:
        await dispose_engine()


def create_app() -> FastAPI:
    """Construct and configure the JobSlash FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="JobSlash API",
        description="Conversational AI Job Search, Hybrid pgvector + FTS Retrieval, and Persistent Memory Engine",
        version="1.0.0",
        lifespan=lifespan,
    )

    origins = settings.cors_origin_list or ["*"]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/health", tags=["health"])
    async def health_check() -> dict[str, Any]:
        curr = get_settings()
        return {
            "status": "ok",
            "service": "JobSlash",
            "mock_mode": bool(curr.MOCK_MODE),
        }

    @application.get("/api/health", tags=["health"])
    async def api_health_check() -> dict[str, Any]:
        curr = get_settings()
        return {
            "status": "ok",
            "service": "JobSlash",
            "mock_mode": bool(curr.MOCK_MODE),
        }

    application.include_router(chat_router)
    application.include_router(jobs_router)
    application.include_router(memory_router)
    application.include_router(system_router)
    application.include_router(resume_router)
    application.include_router(hunter_router)

    return application


app = create_app()
