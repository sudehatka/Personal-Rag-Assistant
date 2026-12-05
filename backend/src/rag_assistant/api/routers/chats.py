"""Yerel disk sohbet gecmisi (./data/chats.json) CRUD router'i."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.concurrency import run_in_threadpool

from rag_assistant.core.chat_store import get_chat_history_store
from rag_assistant.schemas import ChatRenameRequest, StoredChatSession

router = APIRouter(prefix="/chats", tags=["Chats"])


@router.get("", response_model=list[StoredChatSession], summary="Kayitli sohbetleri listele")
async def list_chat_sessions() -> list[StoredChatSession]:
    store = get_chat_history_store()
    raw = await run_in_threadpool(store.list_sessions)
    return [StoredChatSession(**item) for item in raw]


@router.put("/{session_id}", response_model=StoredChatSession, summary="Sohbet oturumunu kaydet")
async def save_chat_session(
    session_id: str,
    session: StoredChatSession,
) -> StoredChatSession:
    if session.id != session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Oturum kimliği eşleşmiyor."
        )
    store = get_chat_history_store()
    saved = await run_in_threadpool(store.upsert_session, session.model_dump())
    return StoredChatSession(**saved)


@router.patch("/{session_id}", response_model=StoredChatSession, summary="Sohbet basligini duzenle")
async def rename_chat_session(
    session_id: str,
    request: ChatRenameRequest,
) -> StoredChatSession:
    store = get_chat_history_store()
    try:
        updated = await run_in_threadpool(store.rename_session, session_id, request.title)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sohbet bulunamadı.")
    return StoredChatSession(**updated)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Sohbeti sil")
async def delete_chat_session(session_id: str) -> None:
    store = get_chat_history_store()
    await run_in_threadpool(store.delete_session, session_id)
