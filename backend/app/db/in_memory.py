"""In-memory relational & vector store mirroring PostgreSQL schema for offline/CI execution."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from scripts.seed_benchmark import get_benchmark_jobs


def _deterministic_job_uuid(source: str, external_id: str) -> UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"jobslash://{source}/{external_id}")


class InMemoryStore:
    """Process-wide in-memory mirror of the 7 PostgreSQL tables, pre-seeded with 60 benchmark jobs."""

    def __init__(self) -> None:
        self.jobs: dict[UUID, dict[str, Any]] = {}
        self.jobs_by_source_ext: dict[tuple[str, str], UUID] = {}
        self.users: dict[UUID, datetime] = {}
        self.user_preferences: dict[UUID, dict[str, Any]] = {}
        self.conversations: dict[UUID, dict[str, Any]] = {}
        self.messages: dict[UUID, list[dict[str, Any]]] = {}
        self.interaction_events: list[dict[str, Any]] = []
        self.sync_runs: list[dict[str, Any]] = []
        self._seed_initial_benchmark()

    def _seed_initial_benchmark(self) -> None:
        now = datetime.now(timezone.utc)
        for job in get_benchmark_jobs():
            jid = _deterministic_job_uuid(job["source"], job["external_id"])
            row = {
                "id": jid,
                "external_id": job["external_id"],
                "source": job["source"],
                "title": job["title"],
                "company": job["company"],
                "location": job["location"],
                "is_remote": bool(job["is_remote"]),
                "role_type": job["role_type"],
                "experience_level": job["experience_level"],
                "salary_min_inr": job.get("salary_min_inr"),
                "salary_max_inr": job.get("salary_max_inr"),
                "salary_raw": job.get("salary_raw"),
                "skills": list(job.get("skills", [])),
                "description": job.get("description", ""),
                "apply_url": job.get("apply_url", ""),
                "content_hash": job["content_hash"],
                "embedding": list(job["embedding"]),
                "is_active": bool(job.get("is_active", True)),
                "posted_at": job.get("posted_at") or now,
                "last_seen_at": now,
                "expired_at": None,
                "created_at": now,
            }
            self.jobs[jid] = row
            self.jobs_by_source_ext[(row["source"], row["external_id"])] = jid

    def ensure_user(self, user_id: UUID) -> None:
        if user_id not in self.users:
            self.users[user_id] = datetime.now(timezone.utc)


_STORE: InMemoryStore | None = None


def get_in_memory_store() -> InMemoryStore:
    """Return the singleton InMemoryStore (survives service/API module reloads in tests)."""
    global _STORE
    if _STORE is None:
        _STORE = InMemoryStore()
    return _STORE


def reset_in_memory_store() -> InMemoryStore:
    """Reset and re-seed the singleton InMemoryStore."""
    global _STORE
    _STORE = InMemoryStore()
    return _STORE
