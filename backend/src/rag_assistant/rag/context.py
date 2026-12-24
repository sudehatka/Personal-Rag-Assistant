"""Bağlam genişletme (küçük parçayla ara, geniş bölümle cevapla) ve bağlam bütçesi."""

from __future__ import annotations

from langchain_core.documents import Document

from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.passages import best_passage
from rag_assistant.rag.query_analysis import topic_words
from rag_assistant.rag.sources import MAIL_TYPES
from rag_assistant.rag.tables import TABLE_ROW_RE, matching_date_rows
from rag_assistant.rag.text_utils import clean_for_reading, mail_body
from rag_assistant.rag.transactions import asks_price
from rag_assistant.rag.vector_store import VectorStoreManager

MAIL_PASSAGE_CHARS = 1000
# Modelin okuyacağı toplam metin: her 100 karakter ilk kelimeyi yaklaşık yarım saniye geciktirir
CONTEXT_BUDGET_CHARS = 3000


class ContextExpander:
    """Arama parçalarını, cevabı gerçekten taşıyan bölümlerle değiştirir."""

    def __init__(self, vector_store: VectorStoreManager, app_settings: Settings = settings) -> None:
        self._vector_store = vector_store
        self._settings = app_settings

    def with_full_mail(self, documents: list[Document]) -> list[Document]:
        """İlk parça yalnızca üst bilgi olabilir: e-postayı bütün gövdesiyle okutur."""
        if not hasattr(self._vector_store, "get_source_content"):
            return documents
        complete: list[Document] = []
        for doc in documents:
            meta = doc.metadata or {}
            full = (
                self._vector_store.get_source_content(str(meta.get("content_hash", "")))
                if meta.get("source_type") in MAIL_TYPES
                else None
            )
            body = mail_body(str(full["content"])).strip() if full else ""
            complete.append(Document(page_content=body, metadata=meta) if body else doc)
        return complete

    def mail_passages(
        self, query: str, documents: list[Document], limit: int = MAIL_PASSAGE_CHARS
    ) -> list[Document]:
        """E-posta parçalarını mail başına tek, soruyla en ilgili bölüme dönüştürür.

        Üst bilgi ve gövde ayrı parçalara düştüğü için tek parça çoğu zaman cevabı taşımaz.
        """
        reads_full = hasattr(self._vector_store, "get_source_content")
        words = [*topic_words(query), *(["tutar"] if asks_price(query) else [])]
        result: list[Document] = []
        done: set[str] = set()
        for doc in documents:
            chash = str(doc.metadata.get("content_hash", ""))
            if doc.metadata.get("source_type") not in MAIL_TYPES or not chash or not reads_full:
                result.append(doc)
                continue
            if chash in done:
                continue
            done.add(chash)
            full = self._vector_store.get_source_content(chash)
            body = clean_for_reading(mail_body(str(full["content"]))) if full else ""
            passage = best_passage(body, words, limit)
            result.append(
                Document(page_content=passage, metadata={**doc.metadata, "is_passage": True})
                if passage
                else doc
            )
        return result

    def with_table_rows(self, query: str, documents: list[Document]) -> list[Document]:
        """Tarih tablosu parçalarını, sayfanın soruyla ilgili satırlarıyla değiştirir.

        Parça sınırı satırı dönem başlığından (GÜZ/BAHAR) ayırabildiği için tüm tablo okunur.
        """
        if not hasattr(self._vector_store, "get_source_content"):
            return documents
        result: list[Document] = []
        done: set[str] = set()
        for doc in documents:
            chash = str(doc.metadata.get("content_hash", ""))
            if len(TABLE_ROW_RE.findall(doc.page_content)) < 4 or not chash:
                result.append(doc)
                continue
            if chash in done:
                continue
            full = self._vector_store.get_source_content(chash)
            rows = matching_date_rows(str(full["content"]), topic_words(query)) if full else ""
            if rows:
                done.add(chash)
                result.append(Document(page_content=rows, metadata=doc.metadata))
            else:
                result.append(doc)
        return result

    def fit_budget(self, documents: list[Document]) -> list[Document]:
        """En alakalı kaynakları toplam metin sınırına kadar tutar; ilk kaynak hep kalır."""
        kept: list[Document] = []
        used = 0
        for doc in documents:
            size = len(doc.page_content)
            if not doc.metadata.get("is_passage"):
                size = min(size, self._settings.MAX_CONTEXT_CHARS_PER_CHUNK)
            if kept and used + size > CONTEXT_BUDGET_CHARS:
                continue
            kept.append(doc)
            used += size
        return kept
