"""Sikica kaynaga dayali (strict-grounding) + akisli (streaming) Advanced RAG motoru."""

from __future__ import annotations

import re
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
from rag_assistant.rag.retriever import _FOLLOWUP_REF_RE, RetrievalResult, SmartRetriever
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import ChatRequest, ChatResponse

_DRAFT_OR_REWRITE_RE = re.compile(
    r"(?:cevap\s+(?:yaz|taslağ|hazırla)|yanıt\s+(?:yaz|taslağ|hazırla)|mail\s+(?:yaz|taslağ|hazırla)|metin\s+(?:yaz|hazırla)|düzelt|çevir|ingilizceye|türkçeye|özetle|kısalt|genişlet)",
    re.IGNORECASE,
)

NO_EVIDENCE_REPLY = (
    "Yüklü belgelerin ve e-postaların arasında bu konuyla ilgili bir kayıt bulamadım. "
    "Bilgi uydurmamak için tahmin yürütmüyorum.\n\n"
    "İlgili e-postayı (**Gmail / Outlook**) veya belgeyi (**Drive / Masaüstü / Yerel Dosya**) "
    "senkronize ettikten sonra tekrar sorabilirsin."
)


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
        self._injected_llm = llm
        self._llm_cache: dict[str, Any] = {}
        self._llm = llm or self._get_or_create_llm(self._settings.LLM_MODEL)

    def _get_or_create_llm(self, model_name: str | None) -> Any:
        if self._injected_llm is not None:
            return self._injected_llm
        target = (model_name or "").strip() or self._settings.LLM_MODEL
        cached = self._llm_cache.get(target)
        if cached is not None:
            return cached
        instance = ChatOllama(
            model=target,
            base_url=self._settings.OLLAMA_BASE_URL,
            temperature=self._settings.LLM_TEMPERATURE,
            num_ctx=self._settings.LLM_NUM_CTX,
            repeat_penalty=1.15,
            keep_alive=self._settings.LLM_KEEP_ALIVE,
        )
        self._llm_cache[target] = instance
        return instance

    def _build_full_dump_reply(self, retrieval: RetrievalResult) -> str | None:
        """Kullanici 'belgeyi/maili onume dok' dediginde en alakali kaynagin tam metnini doner."""
        if not retrieval.wants_full_dump or not retrieval.sources:
            return None
        if not hasattr(self._vector_store, "get_source_content"):
            return None
        top_source = retrieval.sources[0]
        full = self._vector_store.get_source_content(top_source.content_hash)
        if not full:
            return None

        meta_parts = [f"**Kaynak:** {full['filename']}", f"**Tür:** `{full['source_type']}`"]
        if full.get("upload_date"):
            meta_parts.append(f"**Tarih:** {str(full['upload_date'])[:16].replace('T', ' ')}")
        if full.get("sender"):
            meta_parts.append(f"**Gönderen:** {full['sender']}")

        return (
            f"### 📄 {full['filename']}\n\n"
            + " · ".join(meta_parts)
            + f"\n\n---\n\n{full['content']}"
        )

    @staticmethod
    def _is_conversational_draft_followup(request: ChatRequest) -> bool:
        """Onceki mesajlarda zaten belge/mail baglami varsa 'buna cevap yaz' gibi istekleri izinli say."""
        return bool(request.history) and bool(_DRAFT_OR_REWRITE_RE.search(request.query))

    def prepare_turn(
        self, request: ChatRequest
    ) -> tuple[list[BaseMessage], RetrievalResult, str | None]:
        """Sorgu icin ilgili belgeleri ceker; kesin yanit (refusal/dump) veya LLM mesaj dizisi doner."""
        query = request.query.strip()
        retrieval = self._retriever.retrieve(
            query,
            source_type=request.source_type,
            category=request.category,
            history=request.history,
        )

        # 1) Tam belge/mail dokumu istendiyse direkt eksiksiz metni goster
        dump_reply = self._build_full_dump_reply(retrieval)
        if dump_reply is not None:
            return [], retrieval, dump_reply

        # 2) Sikica kaynaga bagli RAG: small-talk ve gecmise dayali taslak yazimi haricinde
        # belge bulunamazsa uydurmak yerine acikca reddet!
        if (
            not retrieval.documents
            and not retrieval.skipped_small_talk
            and not self._is_conversational_draft_followup(request)
        ):
            return [], retrieval, NO_EVIDENCE_REPLY

        system_prompt = (
            self._prompts.with_docs_system if retrieval.documents else self._prompts.general_system
        )
        messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]

        # Kural 9: Bagimsiz yeni belge/e-posta sorularina onceki cevaplari tasima;
        # yalnizca acik takip sorusu, taslak yazimi veya small-talk durumunda gecmisi dahil et.
        include_history = (
            not retrieval.documents
            or bool(_FOLLOWUP_REF_RE.search(query))
            or self._is_conversational_draft_followup(request)
        )
        if include_history:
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
            recency_note = (
                "\nNOT: Kaynaklar gönderim/yüklenme tarihine göre EN YENİDEN ESKİYE sıralanmıştır."
                if retrieval.used_recency_sort
                else ""
            )
            messages.append(
                HumanMessage(
                    content=(
                        f"CONTEXT (SAĞLANAN KAYNAKLAR):{recency_note}\n{context_text}\n\n"
                        f"KULLANICI SORUSU:\n{query}\n\n"
                        "SADECE SAĞLANAN CONTEXT'E DAYAN. Kaynak ID'lerini ([1], [2], ...) değiştirme. "
                        "Cevabın yalnızca soruya verilen yanıt olsun; kaynak listesi veya talimat yazma."
                    )
                )
            )
        else:
            messages.append(HumanMessage(content=query))

        return messages, retrieval, None

    # ------------------------------------------------------------------
    # answer / stream_answer / astream_answer'in paylastigi yardimcilar
    # ------------------------------------------------------------------

    def _resolve_llm(self, request: ChatRequest) -> tuple[str, Any]:
        """Istekteki model adini (bos ise varsayilani) cozer ve ilgili LLM'i doner."""
        model_name = (request.model or "").strip() or self._settings.LLM_MODEL
        return model_name, self._get_or_create_llm(model_name)

    @staticmethod
    def _meta_event(retrieval: RetrievalResult) -> dict[str, Any]:
        """Akisin ilk olayi: kaynaklar, parca sayisi ve uygulanan filtreler."""
        return {
            "type": "meta",
            "sources": [s.model_dump() for s in retrieval.sources],
            "retrieved_chunks": len(retrieval.documents),
            "filters_applied": retrieval.filters_applied,
            "planner_updated": False,
            "kind": "rag",
        }

    @staticmethod
    def _direct_reply_events(direct_reply: str) -> list[dict[str, Any]]:
        """LLM'siz (ret / tam dokum) yanit icin token + done olaylari."""
        return [{"type": "token", "content": direct_reply}, {"type": "done"}]

    @staticmethod
    def _observe_ttft(model_name: str, started_at: float) -> None:
        LLM_TTFT_SECONDS.labels(model=model_name).observe(time.perf_counter() - started_at)

    def answer(self, request: ChatRequest) -> ChatResponse:
        """Tam yaniti senkron olarak uretir (/api/chat)."""
        t0 = time.perf_counter()
        messages, retrieval, direct_reply = self.prepare_turn(request)
        if direct_reply is not None:
            answer_text = direct_reply
        else:
            model_name, llm = self._resolve_llm(request)
            ai_msg = llm.invoke(messages)
            self._observe_ttft(model_name, t0)
            answer_text = str(ai_msg.content or "").strip()

        return ChatResponse(
            answer=answer_text,
            sources=retrieval.sources,
            retrieved_chunks=len(retrieval.documents),
            filters_applied=retrieval.filters_applied,
        )

    def stream_answer(self, request: ChatRequest) -> Iterator[dict[str, Any]]:
        """Senkron akisli yanit uretir."""
        messages, retrieval, direct_reply = self.prepare_turn(request)
        yield self._meta_event(retrieval)
        if direct_reply is not None:
            yield from self._direct_reply_events(direct_reply)
            return

        model_name, llm = self._resolve_llm(request)
        t0 = time.perf_counter()
        first_seen = False
        for chunk in llm.stream(messages):
            piece = str(chunk.content or "")
            if piece:
                if not first_seen:
                    first_seen = True
                    self._observe_ttft(model_name, t0)
                yield {"type": "token", "content": piece}
        yield {"type": "done"}

    async def astream_answer(self, request: ChatRequest) -> AsyncIterator[dict[str, Any]]:
        """Asenkron, sifir tamponlu (zero-buffering) token akisi uretir."""
        messages, retrieval, direct_reply = await run_in_threadpool(self.prepare_turn, request)
        yield self._meta_event(retrieval)
        if direct_reply is not None:
            for event in self._direct_reply_events(direct_reply):
                yield event
            return

        model_name, llm = self._resolve_llm(request)
        t0 = time.perf_counter()
        first_seen = False
        async for chunk in llm.astream(messages):
            piece = str(chunk.content or "")
            if piece:
                if not first_seen:
                    first_seen = True
                    self._observe_ttft(model_name, t0)
                yield {"type": "token", "content": piece}
        yield {"type": "done"}


@lru_cache
def get_rag_engine() -> RAGEngine:
    """Paylasilan RAGEngine tekil ornegini doner."""
    return RAGEngine()
