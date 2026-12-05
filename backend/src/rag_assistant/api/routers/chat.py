"""Sohbet (/api/chat) ve akisli sohbet (/api/chat/stream) router'i."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from rag_assistant.schemas import ChatRequest, ChatResponse
from rag_assistant.services.chat import get_chat_service

router = APIRouter(tags=["Chat"])


@router.post("/chat", response_model=ChatResponse, summary="Kaynakcali RAG sohbet sorgusu")
async def chat(request: ChatRequest) -> ChatResponse:
    return await get_chat_service().answer(request)


@router.post("/chat/stream", summary="Akisli (streaming) dogal sohbet ve RAG yaniti")
async def chat_stream(request: ChatRequest) -> StreamingResponse:
    return StreamingResponse(
        get_chat_service().stream_ndjson(request),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
