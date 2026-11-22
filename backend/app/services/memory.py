"""User preferences, feedback events, conversation persistence & >12-message sliding-window summarizer."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.database import get_session_factory
from app.db.in_memory import get_in_memory_store
from app.models.schemas import (
    ConversationDetail,
    FeedbackAction,
    FeedbackResponse,
    MessageRecord,
    UserPreferences,
    UserPreferencesUpdate,
)
from app.services.llm_client import LLMClient

SUMMARY_MESSAGE_THRESHOLD = 12
SLIDING_WINDOW_SIZE = 10

_DB_REACHABILITY_CACHE: dict[str, bool] = {}


def _current_db_cache_key() -> str:
    raw_url = (os.environ.get("DATABASE_URL") or get_settings().DATABASE_URL).strip()
    test_url = (os.environ.get("TEST_DATABASE_URL") or "").strip()
    return f"{raw_url}|{test_url}"


def _session_usable(session: AsyncSession | None) -> bool:
    if session is None:
        return False
    return _DB_REACHABILITY_CACHE.get(_current_db_cache_key()) is not False


async def _safe_rollback(session: AsyncSession | None) -> None:
    _DB_REACHABILITY_CACHE[_current_db_cache_key()] = False
    if session is not None:
        try:
            await session.rollback()
        except Exception:
            pass


async def get_optional_db() -> AsyncIterator[AsyncSession | None]:
    """FastAPI dependency yielding an AsyncSession when Postgres is reachable, or None for instant fallback."""
    cache_key = _current_db_cache_key()
    if _DB_REACHABILITY_CACHE.get(cache_key) is False:
        yield None
        return

    session_factory = get_session_factory()
    async with session_factory() as session:
        if cache_key not in _DB_REACHABILITY_CACHE:
            try:
                await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=0.35)
                _DB_REACHABILITY_CACHE[cache_key] = True
            except Exception:
                await _safe_rollback(session)
                yield None
                return

        try:
            yield session
        except Exception:
            await _safe_rollback(session)
            raise


class MemoryService:
    """Dual-mode (PostgreSQL + In-Memory store) long-term user memory and short-term conversation manager."""

    def __init__(
        self,
        llm_client: LLMClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or LLMClient(settings=self.settings)

    async def ensure_user_exists(
        self,
        session: AsyncSession | None,
        user_id: UUID,
    ) -> None:
        """Auto-upsert user_id in both the in-memory store and PostgreSQL users table."""
        store = get_in_memory_store()
        store.ensure_user(user_id)

        if _session_usable(session) and session is not None:
            try:
                await session.execute(
                    text("INSERT INTO users (id) VALUES (CAST(:uid AS uuid)) ON CONFLICT (id) DO NOTHING"),
                    {"uid": str(user_id)},
                )
                await session.commit()
            except Exception:
                await _safe_rollback(session)

    async def get_preferences(
        self,
        session: AsyncSession | None,
        user_id: UUID,
    ) -> UserPreferences:
        """Auto-upsert user and return stored UserPreferences (or default empty preferences)."""
        await self.ensure_user_exists(session, user_id)
        store = get_in_memory_store()

        if _session_usable(session) and session is not None:
            try:
                result = await session.execute(
                    text(
                        """
                        SELECT
                            user_id,
                            target_roles,
                            skills,
                            preferred_locations,
                            prefer_remote,
                            min_salary_inr,
                            experience_level,
                            excluded_keywords,
                            excluded_companies,
                            notes,
                            updated_at
                        FROM user_preferences
                        WHERE user_id = CAST(:uid AS uuid)
                        """
                    ),
                    {"uid": str(user_id)},
                )
                row = result.mappings().first()
                if row is not None:
                    prefs = UserPreferences(
                        user_id=row["user_id"],
                        target_roles=list(row["target_roles"] or []),
                        skills=list(row["skills"] or []),
                        preferred_locations=list(row["preferred_locations"] or []),
                        prefer_remote=row["prefer_remote"],
                        min_salary_inr=row["min_salary_inr"],
                        experience_level=row["experience_level"],
                        excluded_keywords=list(row["excluded_keywords"] or []),
                        excluded_companies=list(row["excluded_companies"] or []),
                        notes=row["notes"] or "",
                        updated_at=row["updated_at"],
                    )
                    store.user_preferences[user_id] = prefs.model_dump()
                    return prefs
                if user_id not in store.user_preferences:
                    return UserPreferences(user_id=user_id)
            except Exception:
                await _safe_rollback(session)

        cached = store.user_preferences.get(user_id)
        if cached is not None:
            return UserPreferences.model_validate(cached)
        return UserPreferences(user_id=user_id)

    async def update_preferences(
        self,
        session: AsyncSession | None,
        user_id: UUID,
        update: UserPreferencesUpdate,
    ) -> UserPreferences:
        """Apply partial or full preference updates (supporting explicit prefer_remote=None)."""
        current = await self.get_preferences(session, user_id)
        now = datetime.now(timezone.utc)
        data = current.model_dump()
        fields_set = update.model_fields_set

        list_fields = (
            "target_roles",
            "skills",
            "preferred_locations",
            "excluded_keywords",
            "excluded_companies",
        )
        for field in list_fields:
            if field in fields_set:
                val = getattr(update, field)
                if val is None:
                    data[field] = []
                else:
                    cleaned: list[str] = []
                    seen_low: set[str] = set()
                    for item in val:
                        s = str(item).strip()
                        if s and s.lower() not in seen_low:
                            cleaned.append(s)
                            seen_low.add(s.lower())
                    data[field] = cleaned

        if "prefer_remote" in fields_set:
            data["prefer_remote"] = update.prefer_remote

        if "min_salary_inr" in fields_set:
            data["min_salary_inr"] = update.min_salary_inr

        if "experience_level" in fields_set:
            data["experience_level"] = update.experience_level

        if "notes" in fields_set:
            data["notes"] = update.notes if update.notes is not None else ""

        data["updated_at"] = now
        updated = UserPreferences.model_validate(data)

        store = get_in_memory_store()
        store.user_preferences[user_id] = updated.model_dump()

        if _session_usable(session) and session is not None:
            try:
                await session.execute(
                    text(
                        """
                        INSERT INTO user_preferences (
                            user_id,
                            target_roles,
                            skills,
                            preferred_locations,
                            prefer_remote,
                            min_salary_inr,
                            experience_level,
                            excluded_keywords,
                            excluded_companies,
                            notes,
                            updated_at
                        ) VALUES (
                            CAST(:user_id AS uuid),
                            :target_roles,
                            :skills,
                            :preferred_locations,
                            :prefer_remote,
                            :min_salary_inr,
                            :experience_level,
                            :excluded_keywords,
                            :excluded_companies,
                            :notes,
                            :updated_at
                        )
                        ON CONFLICT (user_id) DO UPDATE SET
                            target_roles = EXCLUDED.target_roles,
                            skills = EXCLUDED.skills,
                            preferred_locations = EXCLUDED.preferred_locations,
                            prefer_remote = EXCLUDED.prefer_remote,
                            min_salary_inr = EXCLUDED.min_salary_inr,
                            experience_level = EXCLUDED.experience_level,
                            excluded_keywords = EXCLUDED.excluded_keywords,
                            excluded_companies = EXCLUDED.excluded_companies,
                            notes = EXCLUDED.notes,
                            updated_at = EXCLUDED.updated_at
                        """
                    ),
                    {
                        "user_id": str(user_id),
                        "target_roles": updated.target_roles,
                        "skills": updated.skills,
                        "preferred_locations": updated.preferred_locations,
                        "prefer_remote": updated.prefer_remote,
                        "min_salary_inr": updated.min_salary_inr,
                        "experience_level": updated.experience_level,
                        "excluded_keywords": updated.excluded_keywords,
                        "excluded_companies": updated.excluded_companies,
                        "notes": updated.notes,
                        "updated_at": now,
                    },
                )
                await session.commit()
            except Exception:
                await _safe_rollback(session)

        return updated

    async def delete_preferences(
        self,
        session: AsyncSession | None,
        user_id: UUID,
    ) -> UserPreferences:
        """Reset user preferences to empty defaults while preserving the user row in users."""
        await self.ensure_user_exists(session, user_id)
        now = datetime.now(timezone.utc)
        reset_prefs = UserPreferences(user_id=user_id, updated_at=now)

        store = get_in_memory_store()
        store.user_preferences.pop(user_id, None)

        if _session_usable(session) and session is not None:
            try:
                await session.execute(
                    text("DELETE FROM user_preferences WHERE user_id = CAST(:uid AS uuid)"),
                    {"uid": str(user_id)},
                )
                await session.commit()
            except Exception:
                await _safe_rollback(session)

        return reset_prefs

    async def record_feedback(
        self,
        session: AsyncSession | None,
        user_id: UUID,
        job_id: UUID,
        action: FeedbackAction,
    ) -> FeedbackResponse:
        """Record a user-job interaction event (view, save, dismiss, apply_click); 404 if job missing."""
        store = get_in_memory_store()
        job_exists = job_id in store.jobs

        if _session_usable(session) and session is not None:
            try:
                res = await session.execute(
                    text("SELECT 1 FROM jobs WHERE id = CAST(:jid AS uuid)"),
                    {"jid": str(job_id)},
                )
                if res.first() is not None:
                    job_exists = True
            except Exception:
                await _safe_rollback(session)

        if not job_exists:
            raise HTTPException(status_code=404, detail="Job not found")

        await self.ensure_user_exists(session, user_id)
        now = datetime.now(timezone.utc)
        event_id = uuid.uuid4()

        store.interaction_events.append(
            {
                "id": event_id,
                "user_id": user_id,
                "job_id": job_id,
                "action": action,
                "created_at": now,
            }
        )

        if _session_usable(session) and session is not None:
            try:
                await session.execute(
                    text(
                        """
                        INSERT INTO interaction_events (id, user_id, job_id, action, created_at)
                        VALUES (
                            CAST(:id AS uuid),
                            CAST(:user_id AS uuid),
                            CAST(:job_id AS uuid),
                            :action,
                            :created_at
                        )
                        """
                    ),
                    {
                        "id": str(event_id),
                        "user_id": str(user_id),
                        "job_id": str(job_id),
                        "action": action,
                        "created_at": now,
                    },
                )
                await session.commit()
            except Exception:
                await _safe_rollback(session)

        return FeedbackResponse(
            status="ok",
            user_id=user_id,
            job_id=job_id,
            action=action,
            created_at=now,
        )

    async def get_or_create_conversation(
        self,
        session: AsyncSession | None,
        user_id: UUID,
        conversation_id: UUID | None = None,
        title: str = "New Search",
    ) -> dict[str, Any]:
        """Fetch an existing conversation or create a new one for user_id."""
        await self.ensure_user_exists(session, user_id)
        store = get_in_memory_store()
        now = datetime.now(timezone.utc)

        if conversation_id is not None:
            if _session_usable(session) and session is not None:
                try:
                    res = await session.execute(
                        text(
                            """
                            SELECT id, user_id, title, summary, created_at, updated_at
                            FROM conversations
                            WHERE id = CAST(:cid AS uuid)
                            """
                        ),
                        {"cid": str(conversation_id)},
                    )
                    row = res.mappings().first()
                    if row is not None:
                        conv_dict = {
                            "id": row["id"],
                            "user_id": row["user_id"],
                            "title": row["title"] or "New Search",
                            "summary": row["summary"] or "",
                            "created_at": row["created_at"],
                            "updated_at": row["updated_at"],
                        }
                        store.conversations[conversation_id] = conv_dict
                        store.messages.setdefault(conversation_id, [])
                        return conv_dict
                except Exception:
                    await _safe_rollback(session)

            existing = store.conversations.get(conversation_id)
            if existing is not None:
                return existing

            cid = conversation_id
        else:
            cid = uuid.uuid4()

        conv_dict = {
            "id": cid,
            "user_id": user_id,
            "title": (title or "New Search")[:120],
            "summary": "",
            "created_at": now,
            "updated_at": now,
        }
        store.conversations[cid] = conv_dict
        store.messages.setdefault(cid, [])

        if _session_usable(session) and session is not None:
            try:
                await session.execute(
                    text(
                        """
                        INSERT INTO conversations (id, user_id, title, summary, created_at, updated_at)
                        VALUES (
                            CAST(:id AS uuid),
                            CAST(:user_id AS uuid),
                            :title,
                            :summary,
                            :created_at,
                            :updated_at
                        )
                        ON CONFLICT (id) DO NOTHING
                        """
                    ),
                    {
                        "id": str(cid),
                        "user_id": str(user_id),
                        "title": conv_dict["title"],
                        "summary": conv_dict["summary"],
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                await session.commit()
            except Exception:
                await _safe_rollback(session)

        return conv_dict

    async def append_message(
        self,
        session: AsyncSession | None,
        conversation_id: UUID,
        role: Literal["user", "assistant", "system", "tool"],
        content: str,
        trace_json: dict[str, Any] | None = None,
    ) -> MessageRecord:
        """Append a message to a conversation in both the in-memory store and PostgreSQL."""
        now = datetime.now(timezone.utc)
        mid = uuid.uuid4()
        record = MessageRecord(
            id=mid,
            conversation_id=conversation_id,
            role=role,
            content=content,
            trace_json=trace_json,
            created_at=now,
        )

        store = get_in_memory_store()
        store.messages.setdefault(conversation_id, []).append(record.model_dump())
        if conversation_id in store.conversations:
            store.conversations[conversation_id]["updated_at"] = now

        if _session_usable(session) and session is not None:
            try:
                trace_str = json.dumps(trace_json) if trace_json is not None else None
                await session.execute(
                    text(
                        """
                        INSERT INTO messages (id, conversation_id, role, content, trace_json, created_at)
                        VALUES (
                            CAST(:id AS uuid),
                            CAST(:conversation_id AS uuid),
                            :role,
                            :content,
                            CAST(:trace_json AS jsonb),
                            :created_at
                        )
                        """
                    ),
                    {
                        "id": str(mid),
                        "conversation_id": str(conversation_id),
                        "role": role,
                        "content": content,
                        "trace_json": trace_str,
                        "created_at": now,
                    },
                )
                await session.execute(
                    text(
                        """
                        UPDATE conversations
                        SET updated_at = :updated_at
                        WHERE id = CAST(:cid AS uuid)
                        """
                    ),
                    {"updated_at": now, "cid": str(conversation_id)},
                )
                await session.commit()
            except Exception:
                await _safe_rollback(session)

        return record

    async def get_conversation_detail(
        self,
        session: AsyncSession | None,
        conversation_id: UUID,
    ) -> ConversationDetail:
        """Return full chronological conversation detail or raise 404 if not found."""
        store = get_in_memory_store()

        if _session_usable(session) and session is not None:
            try:
                conv_res = await session.execute(
                    text(
                        """
                        SELECT id, user_id, title, summary, created_at, updated_at
                        FROM conversations
                        WHERE id = CAST(:cid AS uuid)
                        """
                    ),
                    {"cid": str(conversation_id)},
                )
                conv_row = conv_res.mappings().first()
                if conv_row is not None:
                    msg_res = await session.execute(
                        text(
                            """
                            SELECT id, conversation_id, role, content, trace_json, created_at
                            FROM messages
                            WHERE conversation_id = CAST(:cid AS uuid)
                            ORDER BY created_at ASC
                            """
                        ),
                        {"cid": str(conversation_id)},
                    )
                    msg_rows = msg_res.mappings().all()
                    messages = [
                        MessageRecord(
                            id=m["id"],
                            conversation_id=m["conversation_id"],
                            role=m["role"],
                            content=m["content"],
                            trace_json=(
                                json.loads(m["trace_json"])
                                if isinstance(m["trace_json"], str)
                                else m["trace_json"]
                            ),
                            created_at=m["created_at"],
                        )
                        for m in msg_rows
                    ]
                    detail = ConversationDetail(
                        id=conv_row["id"],
                        user_id=conv_row["user_id"],
                        title=conv_row["title"] or "New Search",
                        summary=conv_row["summary"] or "",
                        created_at=conv_row["created_at"],
                        updated_at=conv_row["updated_at"],
                        messages=messages,
                    )
                    store.conversations[conversation_id] = {
                        "id": detail.id,
                        "user_id": detail.user_id,
                        "title": detail.title,
                        "summary": detail.summary,
                        "created_at": detail.created_at,
                        "updated_at": detail.updated_at,
                    }
                    store.messages[conversation_id] = [m.model_dump() for m in messages]
                    return detail
            except Exception:
                await _safe_rollback(session)

        conv_mem = store.conversations.get(conversation_id)
        if conv_mem is None:
            raise HTTPException(status_code=404, detail="Conversation not found")

        raw_msgs = store.messages.get(conversation_id, [])
        messages = [MessageRecord.model_validate(m) for m in raw_msgs]
        return ConversationDetail(
            id=conv_mem["id"],
            user_id=conv_mem["user_id"],
            title=conv_mem.get("title") or "New Search",
            summary=conv_mem.get("summary") or "",
            created_at=conv_mem["created_at"],
            updated_at=conv_mem["updated_at"],
            messages=messages,
        )

    async def summarize_if_needed(
        self,
        session: AsyncSession | None,
        conversation_id: UUID,
        llm_client: LLMClient | None = None,
    ) -> str:
        """Keep summary empty when total messages <= 12; summarize older turns when > 12."""
        client = llm_client or self.llm_client
        detail = await self.get_conversation_detail(session, conversation_id)
        all_msgs = detail.messages

        if len(all_msgs) <= SUMMARY_MESSAGE_THRESHOLD:
            return ""

        # If the latest message is the current user turn, keep the last 10 prior messages in window
        if all_msgs and all_msgs[-1].role == "user":
            prior_msgs = all_msgs[:-1]
            older_msgs = prior_msgs[:-SLIDING_WINDOW_SIZE]
        else:
            older_msgs = all_msgs[:-SLIDING_WINDOW_SIZE]

        if not older_msgs:
            older_msgs = all_msgs[:2]

        older_lines = [f"{m.role.upper()}: {m.content}" for m in older_msgs]
        older_text = "\n".join(older_lines)

        summary_text = ""
        if not client.is_mock:
            try:
                resp = await client.chat_completion(
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "Summarize the earlier conversation turns concisely, "
                                "capturing key job search skills, locations, and preferences."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Summarize these earlier conversation messages:\n{older_text}",
                        },
                    ],
                    tools=None,
                )
                summary_text = (resp.get("content") or "").strip()
            except Exception:
                summary_text = ""

        if not summary_text:
            user_points = [
                m.content.strip()
                for m in older_msgs
                if m.role == "user" and m.content.strip()
            ]
            joined_points = " | ".join(user_points[:6])
            summary_text = f"Earlier turns summary: User requested {joined_points}"

        now = datetime.now(timezone.utc)
        store = get_in_memory_store()
        if conversation_id in store.conversations:
            store.conversations[conversation_id]["summary"] = summary_text
            store.conversations[conversation_id]["updated_at"] = now

        if _session_usable(session) and session is not None:
            try:
                await session.execute(
                    text(
                        """
                        UPDATE conversations
                        SET summary = :summary, updated_at = :updated_at
                        WHERE id = CAST(:cid AS uuid)
                        """
                    ),
                    {
                        "summary": summary_text,
                        "updated_at": now,
                        "cid": str(conversation_id),
                    },
                )
                await session.commit()
            except Exception:
                await _safe_rollback(session)

        return summary_text


__all__ = [
    "MemoryService",
    "SUMMARY_MESSAGE_THRESHOLD",
    "SLIDING_WINDOW_SIZE",
    "get_optional_db",
]
