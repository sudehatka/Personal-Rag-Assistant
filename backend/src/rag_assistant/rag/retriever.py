"""Hibrit getirici: BM25 + vektör araması, RRF birleştirme ve cross-encoder yeniden sıralama."""

from __future__ import annotations

import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from langchain_core.documents import Document

from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.context import ContextExpander
from rag_assistant.rag.hybrid import (
    BM25Index,
    dedupe_by_source_latest,
    reciprocal_rank_fusion,
)
from rag_assistant.rag.mail_selection import find_own_address, received_only, select_important
from rag_assistant.rag.matching import drop_duplicate_passages, match_filenames, match_topic
from rag_assistant.rag.prompts import PromptRegistry, get_prompt_registry
from rag_assistant.rag.query_analysis import (
    QueryPlan,
    analyze_query,
    comparison_sides,
    topic_words,
)
from rag_assistant.rag.reranker import CrossEncoderReranker
from rag_assistant.rag.sources import extract_sources, format_context, is_mail
from rag_assistant.rag.text_utils import clean_for_reading
from rag_assistant.rag.transactions import asks_price, find_records, has_amount
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import ChatHistoryItem, SourceMetadata

logger = logging.getLogger(__name__)

# RRF ağırlıkları: adı soruda geçen dosya en güçlü sinyaldir
_DENSE_WEIGHT, _BM25_WEIGHT, _FILENAME_WEIGHT = 1.0, 1.15, 1.6
_MIN_BM25_SCORE = 0.8
_MIN_TOPIC_PAGE_CHARS = 60  # yalnızca başlık içeren slaytlar elenir
_MAX_RECORDS = 12
_LISTED_RECORDS = 8
_ANSWER_RECORDS = 2

Corpus = tuple[list[Document], BM25Index]


@dataclass(slots=True)
class RetrievalResult:
    """Arama sonucu: belgeler, kaynakça, uygulanan filtreler ve gösterim bayrakları."""

    documents: list[Document]
    sources: list[SourceMetadata]
    filters_applied: dict[str, str]
    skipped_small_talk: bool = False
    wants_full_dump: bool = False
    used_recency_sort: bool = False
    search_query: str = ""
    list_only: bool = False
    important_only: bool = False
    steps: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _Candidates:
    """Aynı soru için bağımsız üç aramanın sıralı sonuçları."""

    dense: list[Document]
    keyword: list[Document]
    filename: list[Document]
    exact_filename: bool


class SmartRetriever:
    """Soruyu çözümler, uygun arama yolunu seçer ve cevaba dayanak olacak parçaları döner."""

    def __init__(
        self,
        vector_store: VectorStoreManager | None = None,
        prompts: PromptRegistry | None = None,
        app_settings: Settings = settings,
        reranker: CrossEncoderReranker | None = None,
    ) -> None:
        self._vector_store = vector_store or get_vector_store_manager()
        self._prompts = prompts or get_prompt_registry()
        self._settings = app_settings
        self._reranker = reranker
        self._context = ContextExpander(self._vector_store, app_settings)
        self._token_cache: dict[str, Counter[str]] = {}
        self._own_address: tuple[int, str] | None = None
        self._bm25_cache: dict[tuple[int, tuple[str, ...], str | None], Corpus] = {}

    @property
    def _advanced(self) -> bool:
        return self._settings.RAG_MODE != "naive"

    @property
    def _uses_reranker(self) -> bool:
        return self._advanced and self._reranker is not None and self._settings.RERANK_ENABLED

    def warm_up(self) -> None:
        """İlk soruda bekletmemek için anahtar kelime indeksini ve reranker'ı hazırlar."""
        for types in (None, ["gmail", "outlook"], ["desktop"], ["google_drive"]):
            self._get_bm25(types, None)
        if self._reranker is not None and self._settings.RERANK_ENABLED:
            self._reranker.warm_up()

    def format_context(self, documents: list[Document]) -> str:
        return format_context(documents, self._settings.MAX_CONTEXT_CHARS_PER_CHUNK)

    def meaning_scorer(self):
        """Kaynakça denetiminin kullandığı anlam puanlayıcı; reranker kapalıysa None."""
        return self._reranker.score if self._uses_reranker else None

    # ------------------------------------------------------------------
    # Arama hattı
    # ------------------------------------------------------------------

    def retrieve(
        self,
        query: str,
        *,
        source_type: str | None = None,
        category: str | None = None,
        history: list[ChatHistoryItem] | None = None,
        today: date | None = None,
    ) -> RetrievalResult:
        """routing -> rewrite -> retrieve -> fusion -> rerank adımlarını çalıştırır.

        'geçen hafta', 'mart ayında', 'son 7 gün' gibi tarih ifadeleri `upload_date` alanına
        göre sonuçları süzer (`today` verilmezse bugünün tarihi kullanılır).
        """
        started = time.perf_counter()
        query = query.strip()
        source_type = source_type.strip() if source_type else None
        category = category.strip() if category else None
        if not source_type and not category and self._prompts.is_small_talk(query):
            return RetrievalResult([], [], {}, skipped_small_talk=True, search_query=query)

        plan = analyze_query(
            query,
            self._prompts,
            source_type=source_type,
            category=category,
            history=history,
            today=today,
        )
        compared = self._compare_topics(plan, today)
        if compared is not None:
            return compared

        corpus = self._load_corpus(plan)
        latest = self._latest_sources(plan, corpus)
        if latest is not None:
            return latest

        found = self._search(plan, corpus)
        if found.filename and found.exact_filename and (plan.shows_single or plan.wants_full_dump):
            # Tek bir dosyanın kendisi istendi ("final raporumu göster"): en güncel sürümü açılır
            newest = dedupe_by_source_latest(found.filename, limit=1)
            return self._result(plan, newest, wants_full_dump=True, steps=[*plan.steps, "retrieve"])

        steps = [*plan.steps, "retrieve"]
        documents = self._fuse(plan, found, steps)
        wants_full_dump = plan.wants_full_dump
        used_recency = False

        records = self._transaction_records(plan, corpus)
        if records:
            if plan.asks_for_all_records:
                # "Faturalarım neler": kayıtlar olduğu gibi listelenir, model yorumlamaz
                return self._result(
                    plan,
                    records[:_LISTED_RECORDS],
                    used_recency_sort=True,
                    list_only=True,
                    steps=[*plan.steps, "retrieve"],
                )
            documents, used_recency = records[:_ANSWER_RECORDS], True
        else:
            about_topic = self._latest_about_topic(plan, corpus)
            if about_topic:
                documents, used_recency = about_topic, True
                if plan.shows_single and plan.about_mail:
                    documents, wants_full_dump = documents[:1], True

        if documents and not used_recency:
            documents = self._select_passages(plan, documents, steps)
            if plan.wants_recency and documents:
                documents = dedupe_by_source_latest(documents, limit=self._top_k(plan))
                used_recency = True

        logger.info(
            "Arama adımları: %s (%d parça, %.1f sn)",
            " -> ".join(steps),
            len(documents),
            time.perf_counter() - started,
        )
        if not wants_full_dump and self._advanced:
            documents = self._context.fit_budget(documents)
        return self._result(
            plan,
            documents,
            wants_full_dump=wants_full_dump,
            used_recency_sort=used_recency,
            steps=steps,
        )

    @staticmethod
    def _result(plan: QueryPlan, documents: list[Document], **flags) -> RetrievalResult:
        flags.setdefault("search_query", plan.search_text)
        return RetrievalResult(
            documents=documents,
            sources=extract_sources(documents),
            filters_applied=plan.filters,
            **flags,
        )

    def _top_k(self, plan: QueryPlan) -> int:
        if plan.requested_count:
            return plan.requested_count
        if plan.has_explicit_filter or plan.has_doc_hint:
            return self._settings.DOC_HINT_RETRIEVAL_K
        return self._settings.GENERAL_RETRIEVAL_K

    # ------------------------------------------------------------------
    # Özel yollar: karşılaştırma, en yeni kayıtlar, işlem kayıtları
    # ------------------------------------------------------------------

    def _compare_topics(self, plan: QueryPlan, today: date | None) -> RetrievalResult | None:
        """ "X ile Y farkı": tek arama iki konuyu da anlatan sayfayı kaçırır, konular ayrı aranır."""
        if not self._advanced or plan.inferred_sources or plan.date_range is not None:
            return None
        sides = comparison_sides(plan.effective_query)
        if sides is None:
            return None
        per_side = []
        for side in sides:
            found = self.retrieve(
                f"{side} nedir, temel işlemleri nelerdir",
                source_type=plan.source_type,
                category=plan.category,
                today=today,
            )
            per_side.append(
                [
                    doc
                    for doc in found.documents
                    if len(clean_for_reading(doc.page_content)) >= _MIN_TOPIC_PAGE_CHARS
                ][:2]
            )
        if not all(per_side):
            return None
        merged = drop_duplicate_passages([doc for docs in per_side for doc in docs])
        return self._result(
            plan, merged, steps=["routing", "rewrite", "retrieve", "fusion", "rerank"]
        )

    def _latest_sources(self, plan: QueryPlan, corpus: Corpus | None) -> RetrievalResult | None:
        """Konu belirtmeyen "son 5 mailim" ve "önemli maillerim" gibi soruları tarihe göre cevaplar."""
        by_date = plan.wants_recency or plan.date_range is not None or plan.wants_important
        if not by_date or plan.topic_tokens or corpus is None:
            return None
        pool = plan.in_date_range(corpus[0])
        if plan.about_mail:
            pool = received_only(pool, self._own_mail_address(pool))
        wants_full_dump = plan.wants_full_dump
        if plan.wants_important:
            latest = select_important(pool)
        else:
            latest = dedupe_by_source_latest(pool, limit=self._top_k(plan))
            if plan.shows_single and plan.about_mail and latest:
                latest, wants_full_dump = latest[:1], True
        return self._result(
            plan,
            self._context.with_full_mail(latest),
            wants_full_dump=wants_full_dump,
            used_recency_sort=True,
            search_query=plan.effective_query,
            important_only=plan.wants_important,
            list_only=plan.about_mail and not plan.wants_narrative,
            steps=[*plan.steps, "retrieve"],
        )

    def _transaction_records(self, plan: QueryPlan, corpus: Corpus | None) -> list[Document]:
        """ "Siparişimin tutarı", "faturam": reklamlar yerine gerçek kayıt mailleri."""
        if not self._advanced or corpus is None:
            return []
        records = find_records(
            plan.effective_query, topic_words(plan.search_text), plan.in_date_range(corpus[0])
        )
        records = self._context.mail_passages(plan.search_text, records[:_MAX_RECORDS])
        if asks_price(plan.effective_query):
            records = [d for d in records if has_amount(d.page_content)]
        return records

    def _latest_about_topic(self, plan: QueryPlan, corpus: Corpus | None) -> list[Document]:
        """ "X ile ilgili son mail": konuyu gerçekten içeren kaynaklar, en yeniden eskiye."""
        if not (self._advanced and plan.wants_recency and plan.topic_tokens) or corpus is None:
            return []
        matched = match_topic(plan.topic_query, plan.in_date_range(corpus[0]))
        return self._context.with_full_mail(
            dedupe_by_source_latest(matched, limit=self._top_k(plan))
        )

    # ------------------------------------------------------------------
    # Retrieve: vektör, anahtar kelime ve dosya adı aramaları
    # ------------------------------------------------------------------

    def _load_corpus(self, plan: QueryPlan) -> Corpus | None:
        corpus = self._get_bm25(plan.inferred_sources, plan.category)
        # Sorudan çıkarılan kaynakta hiç kayıt yoksa bütün kaynaklarda aranır
        if corpus is not None and not corpus[0] and plan.inferred_sources and not plan.source_type:
            plan.inferred_sources = None
            plan.filters.pop("inferred_source", None)
            corpus = self._get_bm25(None, plan.category)
        return corpus

    def _search(self, plan: QueryPlan, corpus: Corpus | None) -> _Candidates:
        # Tarih süzgeci sonradan uygulandığı için daha fazla aday çekilir
        fetch_k = max(self._top_k(plan) * 2, 8) * (4 if plan.date_range is not None else 1)
        dense = self._dense_search(plan, fetch_k)
        keyword: list[Document] = []
        named: list[Document] = []
        exact = False
        if corpus is not None and self._advanced:
            hits = corpus[1].search(plan.search_text, k=fetch_k)
            keyword = [doc for doc, score in hits if score >= _MIN_BM25_SCORE]
            if not plan.about_mail:
                named, exact = self._filename_search(plan, corpus, fetch_k)
        return _Candidates(
            dense=plan.in_date_range(dense),
            keyword=plan.in_date_range(keyword),
            filename=plan.in_date_range(named),
            exact_filename=exact,
        )

    def _dense_search(self, plan: QueryPlan, fetch_k: int) -> list[Document]:
        broad = plan.has_explicit_filter or plan.has_doc_hint or plan.wants_recency
        max_distance = (
            self._settings.BROAD_MAX_DISTANCE if broad else self._settings.DEFAULT_MAX_DISTANCE
        )
        # Gmail + Outlook birlikte istendiyse her kaynaktan ayrı çekilip uzaklığa göre birleştirilir
        scored: list[tuple[Document, float]] = []
        for source in plan.inferred_sources or [plan.source_type]:
            scored.extend(
                self._vector_store.similarity_search_with_score(
                    query=plan.search_text,
                    k=fetch_k,
                    source_type=source,
                    category=plan.category,
                    max_distance=max_distance,
                )
            )
        if len(plan.inferred_sources or []) > 1:
            scored = sorted(scored, key=lambda pair: pair[1])[:fetch_k]
        return [doc for doc, _ in scored]

    @staticmethod
    def _filename_search(
        plan: QueryPlan, corpus: Corpus, fetch_k: int
    ) -> tuple[list[Document], bool]:
        """Adı soruda geçen dosyaların en ilgili parçaları ve adın tam eşleşip eşleşmediği."""
        documents, index = corpus
        hashes, exact = match_filenames(plan.topic_query, documents)
        if not hashes:
            return [], exact
        ranks = {
            id(doc): rank
            for rank, (doc, _) in enumerate(index.search(plan.search_text, k=len(documents)))
        }
        named = [d for d in documents if d.metadata.get("content_hash") in hashes]
        named.sort(key=lambda d: (ranks.get(id(d), 10**6), int(d.metadata.get("chunk_index") or 0)))
        return named[:fetch_k], exact

    def _get_bm25(
        self,
        source_types: list[str] | None,
        category: str | None,
    ) -> tuple[list[Document], BM25Index] | None:
        if not hasattr(self._vector_store, "get_documents_filtered"):
            return None
        version = int(getattr(self._vector_store, "corpus_version", 0))
        key = (version, tuple(sorted(source_types or [])), category)
        cached = self._bm25_cache.get(key)
        if cached is not None:
            return cached

        # Eski sürümlerin indeksleri artık kullanılmaz; bellekte birikmesin
        for old in [k for k in list(self._bm25_cache) if k[0] != version]:
            self._bm25_cache.pop(old, None)

        docs = self._vector_store.get_documents_filtered(
            source_types=source_types,
            category=category,
        )
        index = BM25Index(docs, token_cache=self._token_cache)
        self._bm25_cache[key] = (docs, index)
        return docs, index

    def _own_mail_address(self, mails: list[Document]) -> str:
        version = int(getattr(self._vector_store, "corpus_version", 0))
        if self._own_address is None or self._own_address[0] != version:
            self._own_address = (version, find_own_address(mails))
        return self._own_address[1]

    # ------------------------------------------------------------------
    # Fusion ve rerank
    # ------------------------------------------------------------------

    def _pool_size(self, plan: QueryPlan) -> int:
        top_k = self._top_k(plan)
        if self._uses_reranker:
            return max(self._settings.RERANK_CANDIDATES, top_k)
        return max(top_k * 2, 10) if plan.wants_recency else top_k

    def _fuse(self, plan: QueryPlan, found: _Candidates, steps: list[str]) -> list[Document]:
        """Sıralamaları Reciprocal Rank Fusion ile birleştirir."""
        pool_size = self._pool_size(plan)
        ranked = [
            (documents, weight)
            for documents, weight in (
                (found.dense, _DENSE_WEIGHT),
                (found.keyword, _BM25_WEIGHT),
                (found.filename, _FILENAME_WEIGHT),
            )
            if documents
        ]
        if len(ranked) < 2:
            return ranked[0][0][:pool_size] if ranked else []
        steps.append("fusion")
        return reciprocal_rank_fusion(
            [documents for documents, _ in ranked],
            weights=[weight for _, weight in ranked],
            top_k=pool_size * 3 if self._uses_reranker else pool_size,
        )

    def _select_passages(
        self, plan: QueryPlan, documents: list[Document], steps: list[str]
    ) -> list[Document]:
        """Rerank: soru ile parçayı birlikte okuyan cross-encoder en ilgili adayları seçer."""
        top_k = self._top_k(plan)
        if not self._advanced:
            return documents[:top_k]
        text = plan.search_text
        documents = [d for d in documents if re.search(r"\w{2}", clean_for_reading(d.page_content))]
        documents = self._context.mail_passages(text, documents, self._settings.CHUNK_SIZE)
        documents = drop_duplicate_passages(documents)[: self._pool_size(plan)]
        reranked = self._rerank(text, documents, top_k)
        if reranked is not None:
            steps.append("rerank")
            documents = reranked
        documents = self._context.with_table_rows(text, documents[:top_k])
        return self._context.mail_passages(text, documents)

    def _rerank(self, query: str, candidates: list[Document], top_n: int) -> list[Document] | None:
        """Adayları cross-encoder ile yeniden puanlar; reranker yoksa None."""
        if self._reranker is None or not self._settings.RERANK_ENABLED or not candidates:
            return None
        pool = candidates[: self._settings.RERANK_CANDIDATES]
        scores = self._reranker.score(query, pool)
        if scores is None:
            return None
        ranked = sorted(zip(scores, range(len(pool)), strict=True), key=lambda p: (-p[0], p[1]))
        best = ranked[0][0]
        floor = max(self._settings.RERANK_MIN_SCORE, best * 0.08)
        kept = [(value, pool[i]) for value, i in ranked if value >= floor]
        # Benzer puanlı maillerden ("siparişim", "faturam") yeni olan öne geçsin
        dates = sorted({str(d.metadata.get("upload_date", "")) for _, d in kept if is_mail(d)})
        if len(dates) > 1:
            bonus = {day: 0.15 * best * i / (len(dates) - 1) for i, day in enumerate(dates)}
            kept.sort(
                key=lambda p: (
                    -p[0]
                    - (bonus[str(p[1].metadata.get("upload_date", ""))] if is_mail(p[1]) else 0.0)
                )
            )
        return [doc for _, doc in kept][:top_n]
