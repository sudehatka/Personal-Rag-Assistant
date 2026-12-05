"""Dogal sohbet + belge tabanli akisli (streaming) RAG motoru."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Iterator
from functools import lru_cache
from typing import Any

from fastapi.concurrency import run_in_threadpool
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from rag_assistant.core.metrics import LLM_TTFT_SECONDS
from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.prompts import PromptRegistry, get_prompt_registry
from rag_assistant.rag.retriever import RetrievalResult, SmartRetriever
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import ChatRequest, ChatResponse


class RAGEngine:
    """SmartRetriever, PromptRegistry ve yerel ChatOllama'yi birlestiren cekirdek motor."""

    def __init__(
        self,
        vector_store_manager: VectorStoreManager | None = None,
        retriever: SmartRetriever | None = None,
        prompts: PromptRegistry | None = None,
        app_settings: Settings = settings,
        llm: Any | None = None,
    ) -> None:
        self._settings = app_settings
        self._prompts = prompts or get_prompt_registry()
        self._vector_store = vector_store_manager or get_vector_store_manager()
        self._retriever = retriever or SmartRetriever(
            vector_store=self._vector_store,
            prompts=self._prompts,
            app_settings=self._settings,
        )
        self._llm = llm or ChatOllama(
            model=self._settings.LLM_MODEL,
            base_url=self._settings.OLLAMA_BASE_URL,
            temperature=self._settings.LLM_TEMPERATURE,
            num_ctx=self._settings.LLM_NUM_CTX,
            keep_alive=self._settings.LLM_KEEP_ALIVE,
        )

    def prepare_turn(self, request: ChatRequest) -> tuple[list[BaseMessage], RetrievalResult]:
        """Sorgu icin ilgili belgeleri ceker ve LLM mesaj dizisini hazirlar."""
        query = request.query.strip()
        retrieval = self._retriever.retrieve(
            query,
            source_type=request.source_type,
            category=request.category,
        )

        system_prompt = (
            self._prompts.with_docs_system if retrieval.documents else self._prompts.general_system
        )
        messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]

        max_history = self._settings.HISTORY_MAX_MESSAGES
        for item in request.history[-max_history:]:
            text = item.content.strip()
            if not text:
                continue
            if item.role == "user":
                messages.append(HumanMessage(content=text))
            else:
                messages.append(AIMessage(content=text))

        if retrieval.documents:
            context_text = self._retriever.format_context(retrieval.documents)
            messages.append(
                HumanMessage(content=f"BELGELER:\n{context_text}\n\nKULLANICI MESAJI:\n{query}")
            )
        else:
            messages.append(HumanMessage(content=query))

        return messages, retrieval

    def answer(self, request: ChatRequest) -> ChatResponse:
        """Tam yaniti senkron olarak uretir (/api/chat)."""
        t0 = time.perf_counter()
        messages, retrieval = self.prepare_turn(request)
        ai_msg = self._llm.invoke(messages)
        LLM_TTFT_SECONDS.labels(model=self._settings.LLM_MODEL).observe(time.perf_counter() - t0)
        answer_text = str(ai_msg.content or "").strip()

        return ChatResponse(
            answer=answer_text,
            sources=retrieval.sources,
            retrieved_chunks=len(retrieval.documents),
            filters_applied=retrieval.filters_applied,
        )

    def stream_answer(self, request: ChatRequest) -> Iterator[dict[str, Any]]:
        """Senkron akisli yanit uretir."""
        messages, retrieval = self.prepare_turn(request)
        yield {
            "type": "meta",
            "sources": [s.model_dump() for s in retrieval.sources],
            "retrieved_chunks": len(retrieval.documents),
            "filters_applied": retrieval.filters_applied,
            "planner_updated": False,
            "kind": "rag",
        }
        t0 = time.perf_counter()
        first_seen = False
        for chunk in self._llm.stream(messages):
            piece = str(chunk.content or "")
            if piece:
                if not first_seen:
                    first_seen = True
                    LLM_TTFT_SECONDS.labels(model=self._settings.LLM_MODEL).observe(
                        time.perf_counter() - t0
                    )
                yield {"type": "token", "content": piece}
        yield {"type": "done"}

    async def astream_answer(self, request: ChatRequest) -> AsyncIterator[dict[str, Any]]:
        """Asenkron, sifir tamponlu (zero-buffering) token akisi uretir."""
        messages, retrieval = await run_in_threadpool(self.prepare_turn, request)
        yield {
            "type": "meta",
            "sources": [s.model_dump() for s in retrieval.sources],
            "retrieved_chunks": len(retrieval.documents),
            "filters_applied": retrieval.filters_applied,
            "planner_updated": False,
            "kind": "rag",
        }
        t0 = time.perf_counter()
        first_seen = False
        async for chunk in self._llm.astream(messages):
            piece = str(chunk.content or "")
            if piece:
                if not first_seen:
                    first_seen = True
                    LLM_TTFT_SECONDS.labels(model=self._settings.LLM_MODEL).observe(
                        time.perf_counter() - t0
                    )
                yield {"type": "token", "content": piece}
        yield {"type": "done"}


@lru_cache
def get_rag_engine() -> RAGEngine:
    """Paylasilan RAGEngine tekil ornegini doner."""
    return RAGEngine()
