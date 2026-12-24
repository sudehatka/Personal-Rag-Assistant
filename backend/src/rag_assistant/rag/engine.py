"""Sıkıca kaynağa dayalı (strict-grounding) + akışlı (streaming) Advanced RAG motoru."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from functools import lru_cache
from typing import Any

from fastapi.concurrency import run_in_threadpool
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from rag_assistant.connectors.desktop import get_desktop_watcher_service
from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.citations import NOT_FOUND_REPLY, ground_citations
from rag_assistant.rag.listing import answer_listing
from rag_assistant.rag.prompts import PromptRegistry, get_prompt_registry
from rag_assistant.rag.query_analysis import FOLLOWUP_REF_RE
from rag_assistant.rag.reranker import get_reranker
from rag_assistant.rag.retriever import RetrievalResult, SmartRetriever
from rag_assistant.rag.sources import extract_sources
from rag_assistant.rag.text_utils import clean_for_reading, display_title, mail_body, mail_preview
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import ChatRequest, ChatResponse, SourceMetadata

logger = logging.getLogger(__name__)

_DRAFT_OR_REWRITE_RE = re.compile(
    r"(?:cevap\s+(?:yaz|taslağ|hazırla)|yanıt\s+(?:yaz|taslağ|hazırla)|mail\s+(?:yaz|taslağ|hazırla)|metin\s+(?:yaz|hazırla)|düzelt|çevir|ingilizceye|türkçeye|özetle|kısalt|genişlet)",
    re.IGNORECASE,
)

NO_EVIDENCE_REPLY = NOT_FOUND_REPLY
_MODEL_NOT_FOUND = "Bu bilgi kaynaklarda bulunamadı."


def visible_piece(pieces: list[str], shown: int) -> str:
    """Ekrana gönderilecek yeni metin; model "bulunamadı" kalıbını yazıyorsa bekletir.

    Kalıp, son denetimde kısa cevaba çevrilir; böylece kullanıcı cümlenin değiştiğini görmez.
    """
    text = "".join(pieces)
    return "" if _MODEL_NOT_FOUND.startswith(text.strip()) else text[shown:]


_DUMP_LIMIT = 3500


def _local_time(iso: str) -> str:
    """UTC kayıt tarihini bilgisayarın yerel saatine göre okunur biçime çevirir."""
    try:
        return (
            datetime.fromisoformat(iso.replace("Z", "+00:00"))
            .astimezone()
            .strftime("%d.%m.%Y %H:%M")
        )
    except ValueError:
        return iso[:16].replace("T", " ")


def _drop_echoed_question(answer: str) -> str:
    """Model cevaba soruyu tekrar ederek başladıysa o ilk satırı atar."""
    first, _, rest = answer.strip().partition("\n")
    return rest.strip() if rest.strip() and first.rstrip(" *").endswith("?") else answer


class RAGEngine:
    """SmartRetriever, PromptRegistry ve yerel ChatOllama'yı birleştiren çekirdek motor."""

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
            # Testlerde sahte depo verildiğinde ağır model yüklenmez
            reranker=get_reranker() if vector_store_manager is None else None,
        )
        self._lists_real_folders = vector_store_manager is None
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
            num_gpu=self._settings.LLM_NUM_GPU,
            repeat_penalty=1.1,
            num_predict=700,
            keep_alive=self._settings.LLM_KEEP_ALIVE,
        )
        self._llm_cache[target] = instance
        return instance

    def _build_full_dump_reply(self, retrieval: RetrievalResult) -> str | None:
        """Kullanıcı 'belgeyi/maili önüme dök' dediğinde en alakalı kaynağın tam metnini döner."""
        if not retrieval.wants_full_dump or not retrieval.sources:
            return None
        if not hasattr(self._vector_store, "get_source_content"):
            return None
        top_source = retrieval.sources[0]
        full = self._vector_store.get_source_content(top_source.content_hash)
        if not full:
            return None

        source_type = str(full["source_type"])
        title = display_title(str(full["filename"]), source_type)
        meta_parts = []
        if full.get("sender"):
            meta_parts.append(f"**Gönderen:** {full['sender']}")
        if full.get("upload_date"):
            meta_parts.append(f"**Tarih:** {_local_time(str(full['upload_date']))}")
        if top_source.location and source_type == "desktop":
            meta_parts.append(f"**Konum:** {top_source.location}")

        content = clean_for_reading(str(full["content"]))
        if source_type in ("gmail", "outlook"):
            content = mail_body(content)
        if len(content) > _DUMP_LIMIT:
            content = (
                content[:_DUMP_LIMIT].rstrip()
                + "…\n\n_Metnin tamamı için aşağıdaki kaynağa tıklayıp "
                "**Tam İçeriği Görüntüle** düğmesini kullanabilirsin._"
            )
        return f"### {title} [1]\n\n" + " · ".join(meta_parts) + f"\n\n---\n\n{content}"

    @staticmethod
    def _build_mail_list_reply(retrieval: RetrievalResult) -> str | None:
        """ "Son 5 mailim ne?" gibi soruları LLM'siz, birebir kayıtlardan listeler."""
        if not retrieval.list_only or not retrieval.documents:
            return None
        count = len(retrieval.documents)
        heading = (
            f"Evet, son günlerde öne çıkan {count} e-posta var:"
            if retrieval.important_only
            else f"En yeni {count} e-posta:"
        )
        lines = [heading, ""]
        for number, doc in enumerate(retrieval.documents, start=1):
            meta = doc.metadata or {}
            title = display_title(str(meta.get("filename", "")), str(meta.get("source_type", "")))
            sender = re.sub(r"\s*<[^>]+>", "", str(meta.get("sender") or "")).strip(' "')
            preview = mail_preview(doc.page_content)
            detail = " · ".join(p for p in (sender, _local_time(str(meta.get("upload_date")))) if p)
            lines.append(f"{number}. **{title}** [{number}]  \n   {detail}")
            if preview:
                lines.append(f"   \n   {preview}")
        return "\n".join(lines)

    @staticmethod
    def _is_conversational_draft_followup(request: ChatRequest) -> bool:
        """Önceki mesajlarda zaten belge/mail bağlamı varsa 'buna cevap yaz' gibi istekleri izinli say."""
        return bool(request.history) and bool(_DRAFT_OR_REWRITE_RE.search(request.query))

    def prepare_turn(
        self, request: ChatRequest
    ) -> tuple[list[BaseMessage], RetrievalResult, str | None]:
        """Sorgu için ilgili belgeleri çeker; kesin yanıt (refusal/dump) veya LLM mesaj dizisi döner."""
        query = request.query.strip()
        if self._lists_real_folders and not request.source_type and not request.category:
            folders = get_desktop_watcher_service().get_status()["folders"]
            listing = answer_listing(query, self._vector_store, folders)
            if listing is not None:
                routed = RetrievalResult(
                    documents=[],
                    sources=listing.sources,
                    filters_applied={},
                    steps=["routing"],
                )
                return [], routed, listing.answer

        retrieval = self._retriever.retrieve(
            query,
            source_type=request.source_type,
            category=request.category,
            history=request.history,
        )

        # 1) Tam belge/mail dökümü istendiyse direkt eksiksiz metni göster
        dump_reply = self._build_full_dump_reply(retrieval)
        if dump_reply is not None:
            retrieval.sources = retrieval.sources[:1]
            return [], retrieval, dump_reply

        list_reply = self._build_mail_list_reply(retrieval)
        if list_reply is not None:
            return [], retrieval, list_reply

        # 2) Sıkıca kaynağa bağlı RAG: small-talk ve geçmişe dayalı taslak yazımı haricinde
        # belge bulunamazsa uydurmak yerine açıkça reddet!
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

        # Kural 9: Bağımsız yeni belge/e-posta sorularına önceki cevapları taşıma;
        # yalnızca açık takip sorusu, taslak yazımı veya small-talk durumunda geçmişi dahil et.
        include_history = (
            not retrieval.documents
            or bool(FOLLOWUP_REF_RE.search(query))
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
                        "Yalnızca yukarıdaki kaynaklara dayanarak Türkçe cevap ver. "
                        "Her cümlenin sonuna bilgiyi aldığın kaynağın numarasını [1] biçiminde ekle. "
                        "Cevap kaynaklarda yoksa sadece 'Bu bilgi kaynaklarda bulunamadı.' yaz."
                    )
                )
            )
        else:
            messages.append(HumanMessage(content=query))

        return messages, retrieval, None

    # ------------------------------------------------------------------
    # answer / stream_answer / astream_answer'in paylaştığı yardımcılar
    # ------------------------------------------------------------------

    def _resolve_llm(self, request: ChatRequest) -> tuple[str, Any]:
        """İstekteki model adını (boş ise varsayılanı) çözer ve ilgili LLM'i döner."""
        model_name = (request.model or "").strip() or self._settings.LLM_MODEL
        return model_name, self._get_or_create_llm(model_name)

    @staticmethod
    def _meta_event(retrieval: RetrievalResult) -> dict[str, Any]:
        """Akışın ilk olayı: kaynaklar, parça sayısı ve uygulanan filtreler."""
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
        """LLM'siz (ret / tam döküm) yanıt için token + done olayları."""
        return [{"type": "token", "content": direct_reply}, {"type": "done"}]

    @staticmethod
    def _log_first_token(model_name: str, started_at: float) -> None:
        logger.info("Ilk kelime %.1f sn (%s).", time.perf_counter() - started_at, model_name)

    def warm_up(self) -> None:
        self._retriever.warm_up()

    def _finalize(
        self, answer: str, retrieval: RetrievalResult
    ) -> tuple[str, list[SourceMetadata]]:
        """Kaynakçayı denetler: yalnızca cevabı gerçekten destekleyen kaynaklar kalır."""
        if not retrieval.documents:
            return answer.strip(), []
        text, used = ground_citations(
            _drop_echoed_question(answer), retrieval.documents, self._retriever.meaning_scorer()
        )
        return text, extract_sources([retrieval.documents[i] for i in used])

    def _final_event(self, answer: str, retrieval: RetrievalResult) -> dict[str, Any] | None:
        """Akış bittiğinde denetlenmiş metni ve kaynakçayı arayüze bildirir."""
        text, sources = self._finalize(answer, retrieval)
        if text == answer.strip() and sources == retrieval.sources:
            return None
        return {"type": "final", "content": text, "sources": [s.model_dump() for s in sources]}

    def answer(self, request: ChatRequest) -> ChatResponse:
        """Tam yanıtı senkron olarak üretir (/api/chat)."""
        t0 = time.perf_counter()
        messages, retrieval, direct_reply = self.prepare_turn(request)
        if direct_reply is not None:
            answer_text = direct_reply
        else:
            model_name, llm = self._resolve_llm(request)
            ai_msg = llm.invoke(messages)
            self._log_first_token(model_name, t0)
            answer_text, retrieval.sources = self._finalize(str(ai_msg.content or ""), retrieval)

        return ChatResponse(
            answer=answer_text,
            sources=retrieval.sources,
            retrieved_chunks=len(retrieval.documents),
            filters_applied=retrieval.filters_applied,
        )

    def stream_answer(self, request: ChatRequest) -> Iterator[dict[str, Any]]:
        """Senkron akışlı yanıt üretir."""
        messages, retrieval, direct_reply = self.prepare_turn(request)
        yield self._meta_event(retrieval)
        if direct_reply is not None:
            yield from self._direct_reply_events(direct_reply)
            return

        model_name, llm = self._resolve_llm(request)
        t0 = time.perf_counter()
        first_seen = False
        pieces: list[str] = []
        shown = 0
        for chunk in llm.stream(messages):
            piece = str(chunk.content or "")
            if piece:
                pieces.append(piece)
                if not first_seen:
                    first_seen = True
                    self._log_first_token(model_name, t0)
                visible = visible_piece(pieces, shown)
                if visible:
                    shown += len(visible)
                    yield {"type": "token", "content": visible}
        final = self._final_event("".join(pieces), retrieval)
        if final is not None:
            yield final
        yield {"type": "done"}

    async def astream_answer(self, request: ChatRequest) -> AsyncIterator[dict[str, Any]]:
        """Asenkron, sıfır tamponlu (zero-buffering) token akışı üretir."""
        messages, retrieval, direct_reply = await run_in_threadpool(self.prepare_turn, request)
        yield self._meta_event(retrieval)
        if direct_reply is not None:
            for event in self._direct_reply_events(direct_reply):
                yield event
            return

        model_name, llm = self._resolve_llm(request)
        t0 = time.perf_counter()
        first_seen = False
        pieces: list[str] = []
        shown = 0
        async for chunk in llm.astream(messages):
            piece = str(chunk.content or "")
            if piece:
                pieces.append(piece)
                if not first_seen:
                    first_seen = True
                    self._log_first_token(model_name, t0)
                visible = visible_piece(pieces, shown)
                if visible:
                    shown += len(visible)
                    yield {"type": "token", "content": visible}
        final = await asyncio.to_thread(self._final_event, "".join(pieces), retrieval)
        if final is not None:
            yield final
        yield {"type": "done"}


@lru_cache
def get_rag_engine() -> RAGEngine:
    """Paylaşılan RAGEngine tekil örneğini döner."""
    return RAGEngine()
