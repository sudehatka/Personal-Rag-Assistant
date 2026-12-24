"""Sohbet orkestrasyon servisi: planlayıcı komutları + RAG senkron/streaming akışı."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import HTTPException, status
from fastapi.concurrency import run_in_threadpool

from rag_assistant.core.activity import answering
from rag_assistant.core.settings import Settings, settings
from rag_assistant.planner.commands import handle_planner_message
from rag_assistant.rag.engine import get_rag_engine
from rag_assistant.schemas import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)


class ChatService:
    """Planlayıcı/hava komutlarını ve RAG akışını tek noktadan yönetir."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings

    async def answer(self, request: ChatRequest) -> ChatResponse:
        planner_reply = await run_in_threadpool(handle_planner_message, request.query)
        if planner_reply is not None:
            return ChatResponse(
                answer=planner_reply.answer,
                sources=[],
                retrieved_chunks=0,
                filters_applied={},
                planner_updated=planner_reply.updated,
                kind=planner_reply.kind,
            )

        engine = get_rag_engine()
        try:
            with answering():
                return await run_in_threadpool(engine.answer, request)
        except Exception as exc:
            logger.exception("Sohbet yanıtı üretilirken hata oluştu: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Yanıt üretilemedi. Yerel Ollama servisinin çalıştığından ve "
                    f"'{self._settings.LLM_MODEL}' ile '{self._settings.EMBEDDING_MODEL}' "
                    f"modellerinin kurulu olduğundan emin olun. Hata: {exc}"
                ),
            ) from exc

    async def stream_ndjson(self, request: ChatRequest) -> AsyncIterator[str]:
        planner_reply = await run_in_threadpool(handle_planner_message, request.query)
        if planner_reply is not None:
            yield (
                json.dumps(
                    {
                        "type": "meta",
                        "sources": [],
                        "retrieved_chunks": 0,
                        "filters_applied": {},
                        "planner_updated": planner_reply.updated,
                        "kind": planner_reply.kind,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            yield (
                json.dumps(
                    {"type": "token", "content": planner_reply.answer},
                    ensure_ascii=False,
                )
                + "\n"
            )
            yield json.dumps({"type": "done"}, ensure_ascii=False) + "\n"
            return

        engine = get_rag_engine()
        try:
            with answering():
                async for event in engine.astream_answer(request):
                    yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception as exc:
            logger.exception("Akışlı sohbet hatası: %s", exc)
            yield (
                json.dumps(
                    {
                        "type": "error",
                        "detail": (
                            "Yanıt üretilemedi. Yerel yapay zeka servisinin açık olduğundan "
                            f"emin olun. ({exc})"
                        ),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )


def get_chat_service() -> ChatService:
    return ChatService()
