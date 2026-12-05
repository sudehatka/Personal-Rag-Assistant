"""Akilli belge getirici (SmartRetriever): small-talk atlama + mesafe esikli ChromaDB aramasi."""

from __future__ import annotations

import time
from dataclasses import dataclass

from langchain_core.documents import Document

from rag_assistant.core.metrics import RAG_RETRIEVAL_DURATION_SECONDS
from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.prompts import PromptRegistry, get_prompt_registry
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import SourceMetadata


@dataclass(slots=True)
class RetrievalResult:
    """Vektor arama sonucu, kaynak listesi ve uygulanan filtreler."""

    documents: list[Document]
    sources: list[SourceMetadata]
    filters_applied: dict[str, str]
    skipped_small_talk: bool = False


class SmartRetriever:
    """Sorgu niyetine gore belge aramasini optimize eden getirici katman."""

    def __init__(
        self,
        vector_store: VectorStoreManager | None = None,
        prompts: PromptRegistry | None = None,
        app_settings: Settings = settings,
    ) -> None:
        self._vector_store = vector_store or get_vector_store_manager()
        self._prompts = prompts or get_prompt_registry()
        self._settings = app_settings

    @staticmethod
    def extract_sources(documents: list[Document]) -> list[SourceMetadata]:
        """Kullanilan dokuman parcalarindan tekillestirilmis SourceMetadata listesi uretir."""
        sources: list[SourceMetadata] = []
        seen: set[tuple[str, int | None, int | None]] = set()

        for doc in documents:
            meta = doc.metadata or {}
            content_hash = str(meta.get("content_hash", ""))
            page = int(meta["page"]) if meta.get("page") is not None else None
            chunk_index = int(meta["chunk_index"]) if meta.get("chunk_index") is not None else None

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

    def format_context(self, documents: list[Document]) -> str:
        """Cekilen parcalari LLM icin kompakt ve kaynakca dostu baglama donusturur."""
        max_chars = self._settings.MAX_CONTEXT_CHARS_PER_CHUNK
        blocks: list[str] = []
        for idx, doc in enumerate(documents, start=1):
            meta = doc.metadata or {}
            filename = meta.get("filename", "bilinmeyen_kaynak")
            page = meta.get("page")
            header = f"Belge {idx}: {filename}" + (f" (Sayfa {page})" if page is not None else "")
            content = doc.page_content.strip()
            if len(content) > max_chars:
                content = content[:max_chars].rstrip() + "…"
            blocks.append(f"[{header}]\n{content}")
        return "\n\n---\n\n".join(blocks)

    def retrieve(
        self,
        query: str,
        *,
        source_type: str | None = None,
        category: str | None = None,
    ) -> RetrievalResult:
        """Gerektiginde ChromaDB'den alaka esigini gecen en alakali parcalari ceker."""
        cleaned_query = query.strip()
        norm_source = source_type.strip() if source_type else None
        norm_category = category.strip() if category else None

        filters_applied: dict[str, str] = {}
        if norm_source:
            filters_applied["source_type"] = norm_source
        if norm_category:
            filters_applied["category"] = norm_category

        has_explicit_filter = bool(norm_source or norm_category)
        if not has_explicit_filter and self._prompts.is_small_talk(cleaned_query):
            return RetrievalResult(
                documents=[],
                sources=[],
                filters_applied=filters_applied,
                skipped_small_talk=True,
            )

        explicit_doc_hint = self._prompts.has_doc_hint(cleaned_query)
        max_dist = (
            self._settings.BROAD_MAX_DISTANCE
            if (has_explicit_filter or explicit_doc_hint)
            else self._settings.DEFAULT_MAX_DISTANCE
        )
        top_k = (
            self._settings.DOC_HINT_RETRIEVAL_K
            if (has_explicit_filter or explicit_doc_hint)
            else self._settings.GENERAL_RETRIEVAL_K
        )

        t0 = time.perf_counter()
        scored = self._vector_store.similarity_search_with_score(
            query=cleaned_query,
            k=top_k,
            source_type=norm_source,
            category=norm_category,
            max_distance=max_dist,
        )
        RAG_RETRIEVAL_DURATION_SECONDS.observe(time.perf_counter() - t0)

        docs = [doc for doc, _ in scored]
        return RetrievalResult(
            documents=docs,
            sources=self.extract_sources(docs),
            filters_applied=filters_applied,
            skipped_small_talk=False,
        )
