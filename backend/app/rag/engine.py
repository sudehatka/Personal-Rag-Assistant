"""Doğal sohbet + belge tabanlı RAG motoru (hızlı akışlı yanıt / streaming destekli)."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from functools import lru_cache
from typing import Any

from langchain_core.documents import Document
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from app.core.config import Settings, settings
from app.models.schemas import ChatRequest, ChatResponse, SourceMetadata
from app.rag.vector_store import VectorStoreManager, get_vector_store_manager

SYSTEM_PROMPT_GENERAL = (
    "Sen samimi, hızlı ve yardımsever kişisel Türkçe asistansın. "
    "Kısa, doğal ve akıcı cevap ver."
)

SYSTEM_PROMPT_WITH_DOCS = (
    "Sen samimi ve yardımsever kişisel Türkçe asistansın. "
    "Soru BELGELER ile ilgiliyse cevabı belgelere dayandır ve kaynak adını kısaca belirt. "
    "İlgisizse belgeleri karıştırmadan doğal sohbet et. Kısa ve net ol."
)

# Kısa selamlaşma ve günlük sohbet kalıpları (embedding beklemeden anında yanıtlanır)
_SMALL_TALK_RE = re.compile(
    r"^(?:(?:"
    r"selam\w*|merhaba\w*|mrb|slm|hey|hi|hello|günaydın|iyi günler|iyi akşamlar|iyi geceler"
    r"|nasılsın\w*|naber|ne haber|ne var ne yok|keyifler nasıl|kanka|dostum|canım"
    r"|teşekkür\w*|sağ ol\w*|sağol\w*|eyvallah|tamam\w*|ok|olur|harika|süper|güzel|görüşürüz|hoşça kal"
    r"|kimsin|sen kimsin|adın ne|ne yapabilirsin|neler yapabilirsin"
    r")[\s!?.,]*){1,4}$",
    re.IGNORECASE,
)

# Kullanıcının açıkça belgelerini/e-postalarını kastettiğini gösteren ipuçları
_DOC_HINT_RE = re.compile(
    r"\b(?:belge\w*|dosya\w*|doküman\w*|pdf|word|notlar\w*|e-?posta\w*|mail\w*|"
    r"gmail|outlook|drive|linkedin|özetle\w*|yükledi\w*|ekledi\w*|kaynak\w*|rapor\w*|sınav\w*)\b",
    re.IGNORECASE,
)

# bge-m3 L2 mesafe eşikleri (düşük = daha alakalı)
DEFAULT_MAX_DISTANCE = 0.86
BROAD_MAX_DISTANCE = 1.08


def _is_small_talk(query: str) -> bool:
    cleaned = query.strip()
    if not cleaned:
        return True
    if _SMALL_TALK_RE.match(cleaned):
        return True
    return False


class RAGEngine:
    """Doğal sohbet ile belge tabanlı RAG yanıt üretimini birleştiren akışlı (streaming) motor."""

    def __init__(
        self,
        vector_store_manager: VectorStoreManager | None = None,
        app_settings: Settings = settings,
    ) -> None:
        self._settings = app_settings
        self._vector_store = vector_store_manager or get_vector_store_manager()
        self._llm = ChatOllama(
            model=self._settings.LLM_MODEL,
            base_url=self._settings.OLLAMA_BASE_URL,
            temperature=max(self._settings.LLM_TEMPERATURE, 0.3),
            num_ctx=2048,
            keep_alive="30m",
        )

    @staticmethod
    def _format_context(documents: list[Document]) -> str:
        """Çekilen parçaları LLM için kompakt ve okunaklı bir bağlam metnine dönüştürür."""
        blocks: list[str] = []
        for idx, doc in enumerate(documents, start=1):
            meta = doc.metadata or {}
            filename = meta.get("filename", "bilinmeyen_kaynak")
            page = meta.get("page")

            header = f"Belge {idx}: {filename}" + (f" (Sayfa {page})" if page is not None else "")
            content = doc.page_content.strip()
            if len(content) > 700:
                content = content[:700].rstrip() + "…"
            blocks.append(f"[{header}]\n{content}")

        return "\n\n---\n\n".join(blocks)

    @staticmethod
    def _extract_sources(documents: list[Document]) -> list[SourceMetadata]:
        """Kullanılan doküman parçalarından tekilleştirilmiş SourceMetadata listesi oluşturur."""
        sources: list[SourceMetadata] = []
        seen: set[tuple[str, int | None, int | None]] = set()

        for doc in documents:
            meta = doc.metadata or {}
            content_hash = str(meta.get("content_hash", ""))
            page = int(meta["page"]) if meta.get("page") is not None else None
            chunk_index = (
                int(meta["chunk_index"]) if meta.get("chunk_index") is not None else None
            )

            dedup_key = (content_hash, page, chunk_index)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            sources.append(
                SourceMetadata(
                    source_type=str(meta.get("source_type", "local_file")),
                    category=str(meta.get("category", "genel")),
                    filename=str(meta.get("filename", "unknown")),
                    upload_date=str(meta.get("upload_date", "")),
                    content_hash=content_hash,
                    page=page,
                    chunk_index=chunk_index,
                )
            )

        return sources

    def prepare_turn(
        self, request: ChatRequest
    ) -> tuple[list[BaseMessage], list[SourceMetadata], int, dict[str, str]]:
        """Sorguyu analiz eder, gerekiyorsa ilgili belgeleri çeker ve LLM mesaj dizisini hazırlar."""
        query = request.query.strip()
        source_type = request.source_type.strip() if request.source_type else None
        category = request.category.strip() if request.category else None

        filters_applied: dict[str, str] = {}
        if source_type:
            filters_applied["source_type"] = source_type
        if category:
            filters_applied["category"] = category

        has_explicit_filter = bool(source_type or category)
        explicit_doc_hint = bool(_DOC_HINT_RE.search(query))

        retrieved_docs: list[Document] = []
        if has_explicit_filter or not _is_small_talk(query):
            max_dist = (
                BROAD_MAX_DISTANCE
                if (has_explicit_filter or explicit_doc_hint)
                else DEFAULT_MAX_DISTANCE
            )
            top_k = 3 if (has_explicit_filter or explicit_doc_hint) else 2
            scored = self._vector_store.similarity_search_with_score(
                query=query,
                k=top_k,
                source_type=source_type,
                category=category,
                max_distance=max_dist,
            )
            retrieved_docs = [doc for doc, _ in scored]

        messages: list[BaseMessage] = [
            SystemMessage(
                content=SYSTEM_PROMPT_WITH_DOCS if retrieved_docs else SYSTEM_PROMPT_GENERAL
            )
        ]

        # Son 6 sohbet mesajını bağlama ekle (doğal çok turlu sohbet)
        for item in request.history[-6:]:
            text = item.content.strip()
            if not text:
                continue
            if item.role == "user":
                messages.append(HumanMessage(content=text))
            else:
                messages.append(AIMessage(content=text))

        if retrieved_docs:
            context_text = self._format_context(retrieved_docs)
            messages.append(
                HumanMessage(
                    content=f"BELGELER:\n{context_text}\n\nKULLANICI MESAJI:\n{query}"
                )
            )
        else:
            messages.append(HumanMessage(content=query))

        sources = self._extract_sources(retrieved_docs)
        return messages, sources, len(retrieved_docs), filters_applied

    def answer(self, request: ChatRequest) -> ChatResponse:
        """Tam yanıtı senkron olarak üretir (/api/chat için)."""
        messages, sources, retrieved_count, filters_applied = self.prepare_turn(request)
        ai_msg = self._llm.invoke(messages)
        answer_text = str(ai_msg.content or "").strip()

        return ChatResponse(
            answer=answer_text,
            sources=sources,
            retrieved_chunks=retrieved_count,
            filters_applied=filters_applied,
        )

    def stream_answer(self, request: ChatRequest) -> Iterator[dict[str, Any]]:
        """İlk token üretildiği anda NDJSON olayları olarak akışlı yanıt üretir."""
        messages, sources, retrieved_count, filters_applied = self.prepare_turn(request)

        yield {
            "type": "meta",
            "sources": [s.model_dump() for s in sources],
            "retrieved_chunks": retrieved_count,
            "filters_applied": filters_applied,
            "planner_updated": False,
            "kind": "rag",
        }

        for chunk in self._llm.stream(messages):
            piece = str(chunk.content or "")
            if piece:
                yield {"type": "token", "content": piece}

        yield {"type": "done"}

    async def astream_answer(self, request: ChatRequest) -> AsyncIterator[dict[str, Any]]:
        """Asenkron olarak ilk token üretildiği anda anlık akış (zero-buffering) döner."""
        from fastapi.concurrency import run_in_threadpool

        messages, sources, retrieved_count, filters_applied = await run_in_threadpool(
            self.prepare_turn, request
        )

        yield {
            "type": "meta",
            "sources": [s.model_dump() for s in sources],
            "retrieved_chunks": retrieved_count,
            "filters_applied": filters_applied,
            "planner_updated": False,
            "kind": "rag",
        }

        async for chunk in self._llm.astream(messages):
            piece = str(chunk.content or "")
            if piece:
                yield {"type": "token", "content": piece}

        yield {"type": "done"}


@lru_cache
def get_rag_engine() -> RAGEngine:
    """Paylaşılan RAGEngine tekil örneğini döner."""
    return RAGEngine()
