"""FastAPI routes for conversational job search (/api/chat) and conversation history (/api/conversations/{id})."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import ChatRequest, ChatResponse, ConversationDetail
from app.services.agent import AgentService
from app.services.memory import MemoryService, get_optional_db

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
async def post_chat(
    payload: ChatRequest,
    session: AsyncSession | None = Depends(get_optional_db),
) -> ChatResponse:
    """Execute a conversational job search turn with tool calling, memory, and trace telemetry."""
    agent = AgentService()
    return await agent.chat(session, payload)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: UUID,
    session: AsyncSession | None = Depends(get_optional_db),
) -> ConversationDetail:
    """Fetch chronological messages and rolling summary for a conversation UUID."""
    memory = MemoryService()
    return await memory.get_conversation_detail(session, conversation_id)
