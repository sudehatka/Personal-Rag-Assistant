"""Gelismis hibrit getirici (SmartRetriever): BM25 + Vektor RRF, tarih/kaynak farkindaligi, takip sorusu cozucu."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date

from langchain_core.documents import Document

from rag_assistant.core.metrics import RAG_RETRIEVAL_DURATION_SECONDS
from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.hybrid import (
    BM25Index,
    dedupe_by_source_latest,
    reciprocal_rank_fusion,
    tokenize,
    tr_lower,
)
from rag_assistant.rag.prompts import PromptRegistry, get_prompt_registry
from rag_assistant.rag.temporal import parse_date_range
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import ChatHistoryItem, SourceMetadata

_GMAIL_HINT_RE = re.compile(r"\bgmail\w*\b", re.IGNORECASE)
_OUTLOOK_HINT_RE = re.compile(r"\boutlook\w*\b", re.IGNORECASE)
_ANY_MAIL_HINT_RE = re.compile(
    r"\b(?:e-?posta\w*|mail\w*|gelen\s+kutu\w*|ileti\w*)\b", re.IGNORECASE
)
_DRIVE_HINT_RE = re.compile(r"\b(?:google\s+drive|drive)\w*\b", re.IGNORECASE)
_DESKTOP_HINT_RE = re.compile(r"\b(?:masaüstü\w*|desktop)\b", re.IGNORECASE)
_LINKEDIN_HINT_RE = re.compile(r"\blinkedin\w*\b", re.IGNORECASE)

_RECENCY_HINT_RE = re.compile(
    r"\b(?:son\s+gelen|en\s+son|son\s+atılan|son\s+mail\w*|son\s+e-?posta\w*|en\s+yeni|en\s+güncel|son\s+\d+\s+(?:mail|e-?posta|belge|dosya))\b",
    re.IGNORECASE,
)
_DUMP_HINT_RE = re.compile(
    r"(?:önüme\s+dök|tamamını\s+(?:göster|dök|yaz|oku|ver)|tam\s+metnini|olduğu\s+gibi\s+(?:göster|yaz|dök)|aynen\s+(?:göster|yaz))",
    re.IGNORECASE,
)
_FOLLOWUP_REF_RE = re.compile(
    r"\b(?:bu\s+(?:mail\w*|belge\w*|dosya\w*|konu\w*|ders\w*|mesaj\w*)|o\s+(?:mail\w*|belge\w*|dosya\w*)|bunu|bunun|buna|bunları|ondan|ona|kim\s+(?:göndermiş|atmış|yazmış))\b",
    re.IGNORECASE,
)
_COUNT_RE = re.compile(r"\bson\s+(\d{1,2})\s+(?:mail|e-?posta|belge|dosya)", re.IGNORECASE)

# "Son e-postalarımda önemli bir şey var mı?" gibi sorularda bunlar bir KONU değil dolgudur.
# Kök eşleşmesi ek alan biçimleri yakalar ("postalarımda", "maillerimde"); riskli kısa kelimeler
# ("yeni" -> "yenileme" gibi gerçek konuları ezmesin diye) yalnızca tam eşleşir.
_GENERIC_TOKEN_PREFIXES = ("posta", "eposta", "mail", "belge", "dosya", "önemli", "özet", "kontrol")
_GENERIC_TOKENS = frozenset({"şey", "şeyler", "yeni", "yeniler", "güncel", "bak", "bakar", "göz"})


def _drop_generic_tokens(tokens: list[str]) -> list[str]:
    """Konu taşımayan dolgu belirteçlerini ayıklar; geriye gerçek konu kelimeleri kalır."""
    return [
        t for t in tokens if t not in _GENERIC_TOKENS and not t.startswith(_GENERIC_TOKEN_PREFIXES)
    ]


@dataclass(slots=True)
class RetrievalResult:
    """Hibrit arama sonucu, kaynak listesi, uygulanan filtreler ve tam döküm bayrağı."""

    documents: list[Document]
    sources: list[SourceMetadata]
    filters_applied: dict[str, str]
    skipped_small_talk: bool = False
    wants_full_dump: bool = False
    used_recency_sort: bool = False
    search_query: str = ""


class SmartRetriever:
    """Vektor + BM25 RRF hibrit arama, tarih sirali son mail ve kaynak farkindalik katmani."""

    def __init__(
        self,
        vector_store: VectorStoreManager | None = None,
        prompts: PromptRegistry | None = None,
        app_settings: Settings = settings,
    ) -> None:
        self._vector_store = vector_store or get_vector_store_manager()
        self._prompts = prompts or get_prompt_registry()
        self._settings = app_settings
        self._bm25_cache: dict[
            tuple[int, tuple[str, ...], str | None], tuple[list[Document], BM25Index]
        ] = {}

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

    @staticmethod
    def infer_source_types(query: str, explicit_source_type: str | None) -> list[str] | None:
        """Acik filtre yoksa sorudan Gmail/Outlook/Drive/Desktop/LinkedIn niyetini cikarir."""
        if explicit_source_type and explicit_source_type.strip():
            return [explicit_source_type.strip()]
        has_gmail = bool(_GMAIL_HINT_RE.search(query))
        has_outlook = bool(_OUTLOOK_HINT_RE.search(query))
        if has_gmail and has_outlook:
            return ["gmail", "outlook"]
        if has_gmail:
            return ["gmail"]
        if has_outlook:
            return ["outlook"]
        if _ANY_MAIL_HINT_RE.search(query):
            return ["gmail", "outlook"]
        if _DRIVE_HINT_RE.search(query):
            return ["google_drive"]
        if _DESKTOP_HINT_RE.search(query):
            return ["desktop"]
        if _LINKEDIN_HINT_RE.search(query):
            return ["linkedin"]
        return None

    @staticmethod
    def rewrite_followup_query(query: str, history: list[ChatHistoryItem] | None) -> str:
        """'bunu kim atmis?', 'o maili onume dok' gibi takip sorularini onceki turla zenginlestirir."""
        if not history:
            return query
        if not _FOLLOWUP_REF_RE.search(query) and len(query.split()) >= 5:
            return query

        recent_user = [
            item.content.strip() for item in reversed(history[-6:]) if item.role == "user"
        ]
        recent_assistant = [
            item.content.strip() for item in reversed(history[-4:]) if item.role == "assistant"
        ]
        context_pieces: list[str] = []
        if recent_user:
            context_pieces.append(recent_user[0][:180])
        if recent_assistant:
            context_pieces.append(recent_assistant[0][:180])
        if not context_pieces:
            return query
        return f"{query} | Bağlam: {' '.join(context_pieces)}"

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

        # Eski surum onbelleklerini temizle
        if len(self._bm25_cache) > 12:
            self._bm25_cache.clear()

        docs = self._vector_store.get_documents_filtered(
            source_types=source_types,
            category=category,
        )
        index = BM25Index(docs)
        self._bm25_cache[key] = (docs, index)
        return docs, index

    def format_context(self, documents: list[Document]) -> str:
        """Cekilen parcalari LLM icin kaynak, tarih ve gonderen bilgisiyle bicimlendirir."""
        max_chars = self._settings.MAX_CONTEXT_CHARS_PER_CHUNK
        blocks: list[str] = []
        for idx, doc in enumerate(documents, start=1):
            meta = doc.metadata or {}
            filename = meta.get("filename", "bilinmeyen_kaynak")
            source_type = meta.get("source_type", "")
            upload_date = str(meta.get("upload_date") or "")[:16].replace("T", " ")
            sender = meta.get("sender")
            page = meta.get("page")

            header_parts = [f"Kaynak [{idx}]: {filename}"]
            if source_type:
                header_parts.append(f"Tür: {source_type}")
            if upload_date:
                header_parts.append(f"Tarih: {upload_date}")
            if sender:
                header_parts.append(f"Gönderen: {sender}")
            if page is not None:
                header_parts.append(f"Sayfa: {page}")

            content = doc.page_content.strip()
            if len(content) > max_chars:
                content = content[:max_chars].rstrip() + "…"
            blocks.append(f"[{' | '.join(header_parts)}]\n{content}")
        return "\n\n---\n\n".join(blocks)

    def retrieve(
        self,
        query: str,
        *,
        source_type: str | None = None,
        category: str | None = None,
        history: list[ChatHistoryItem] | None = None,
        today: date | None = None,
    ) -> RetrievalResult:
        """Hibrit BM25 + Vektor RRF, tarih sirali son mail ve tam belge dokumu destegiyle getirir.

        'geçen hafta', 'mart ayında', 'son 7 gün' gibi tarih ifadeleri `upload_date` alanina
        gore sonuclari suzer (`today` verilmezse bugunun tarihi kullanilir).
        """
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
                search_query=cleaned_query,
            )

        wants_full_dump = bool(_DUMP_HINT_RE.search(cleaned_query))
        wants_recency = bool(_RECENCY_HINT_RE.search(cleaned_query))

        # Tarih ifadesi arama metnini kirletmesin ("gecen", "hafta" konu sanilmasin): ayri tut.
        date_range = parse_date_range(cleaned_query, today or date.today())
        topic_query = date_range.strip_from(cleaned_query) if date_range else cleaned_query
        if date_range:
            filters_applied["date_range"] = (
                f"{date_range.start.isoformat()}..{date_range.end.isoformat()}"
            )

        effective_query = self.rewrite_followup_query(topic_query or cleaned_query, history)
        inferred_sources = self.infer_source_types(effective_query, norm_source)

        if inferred_sources and not norm_source:
            filters_applied["inferred_source"] = ",".join(inferred_sources)

        count_match = _COUNT_RE.search(cleaned_query)
        requested_count = min(int(count_match.group(1)), 12) if count_match else None

        explicit_doc_hint = (
            self._prompts.has_doc_hint(effective_query)
            or bool(inferred_sources)
            or date_range is not None
        )
        max_dist = (
            self._settings.BROAD_MAX_DISTANCE
            if (has_explicit_filter or explicit_doc_hint or wants_recency)
            else self._settings.DEFAULT_MAX_DISTANCE
        )
        top_k = requested_count or (
            self._settings.DOC_HINT_RETRIEVAL_K
            if (has_explicit_filter or explicit_doc_hint)
            else self._settings.GENERAL_RETRIEVAL_K
        )

        t0 = time.perf_counter()

        # 1) "Son gelen 5 mailim nedir?" gibi konudan bagimsiz dogrudan tarih sirali sorgular
        # "son 12 mail" icindeki sayi bir konu degil adet belirtir: konu cikarimindan once at.
        meaningful_topic_tokens = _drop_generic_tokens(
            tokenize(_COUNT_RE.sub(" ", topic_query), drop_stopwords=True, fallback_if_empty=False)
        )
        bm25_bundle = self._get_bm25(inferred_sources, norm_category)

        # Eger kaynak turu filtrelendiyse ama o turde hic kayit yoksa fallback olarak tum kaynaklarda ara
        if bm25_bundle is not None and not bm25_bundle[0] and inferred_sources and not norm_source:
            inferred_sources = None
            filters_applied.pop("inferred_source", None)
            bm25_bundle = self._get_bm25(None, norm_category)

        if (
            (wants_recency or date_range is not None)
            and not meaningful_topic_tokens
            and bm25_bundle is not None
        ):
            pool = bm25_bundle[0]
            if date_range is not None:
                pool = [d for d in pool if date_range.contains(d.metadata.get("upload_date"))]
            latest_docs = dedupe_by_source_latest(pool, limit=top_k)
            RAG_RETRIEVAL_DURATION_SECONDS.observe(time.perf_counter() - t0)
            return RetrievalResult(
                documents=latest_docs,
                sources=self.extract_sources(latest_docs),
                filters_applied=filters_applied,
                skipped_small_talk=False,
                wants_full_dump=wants_full_dump,
                used_recency_sort=True,
                search_query=effective_query,
            )

        # 2) Yogun Vektor Aramasi (bge-m3 via ChromaDB)
        dense_docs: list[Document] = []
        # Tarih suzgeci sonradan uygulandigi icin daha fazla aday cek (araliktakiler elenmesin).
        fetch_k = max(top_k * 2, 8) * (4 if date_range is not None else 1)
        if inferred_sources and len(inferred_sources) > 1:
            # Gmail + Outlook birlikte istendiyse her iki kaynaktan ayri cekip birlestir
            per_src: list[tuple[Document, float]] = []
            for st in inferred_sources:
                per_src.extend(
                    self._vector_store.similarity_search_with_score(
                        query=effective_query,
                        k=fetch_k,
                        source_type=st,
                        category=norm_category,
                        max_distance=max_dist,
                    )
                )
            per_src.sort(key=lambda pair: pair[1])
            dense_docs = [doc for doc, _ in per_src[:fetch_k]]
        else:
            single_src = inferred_sources[0] if inferred_sources else norm_source
            scored = self._vector_store.similarity_search_with_score(
                query=effective_query,
                k=fetch_k,
                source_type=single_src,
                category=norm_category,
                max_distance=max_dist,
            )
            dense_docs = [doc for doc, _ in scored]

        # 3) Seyrek Anahtar Kelime Aramasi (Okapi BM25 — ozel isimler, sirket/kisi/kod eslesmeleri)
        bm25_docs: list[Document] = []
        if bm25_bundle is not None:
            _, bm25_index = bm25_bundle
            bm25_hits = bm25_index.search(effective_query, k=fetch_k)
            # Anlamli anahtar kelime eslesmelerini al (en az 1.2 BM25 skoru veya tek kelime eslesmesi)
            bm25_docs = [doc for doc, score in bm25_hits if score >= 0.8]

        if date_range is not None:
            dense_docs = [
                d for d in dense_docs if date_range.contains(d.metadata.get("upload_date"))
            ]
            bm25_docs = [d for d in bm25_docs if date_range.contains(d.metadata.get("upload_date"))]

        # 4) RRF (Reciprocal Rank Fusion) ile hibrit birlestirme
        if dense_docs and bm25_docs:
            fused = reciprocal_rank_fusion(
                [dense_docs, bm25_docs],
                weights=[1.0, 1.15],
                top_k=max(top_k * 2, 10) if wants_recency else top_k,
            )
        elif dense_docs:
            fused = dense_docs[: (max(top_k * 2, 10) if wants_recency else top_k)]
        elif bm25_docs:
            # Vektor mesafe esiginden kacan ama birebir ozel isim/dosya adi iceren eslesmeler
            fused = bm25_docs[: (max(top_k * 2, 10) if wants_recency else top_k)]
        else:
            fused = []

        # 5) "X ile ilgili son gelen mail" ise eslesen kaynaklari upload_date'e gore en yeniden eskiye sirala
        used_recency = False
        if wants_recency and fused:
            # Konu token'lari varsa gercekten o konuyu icerenleri one al, sonra tarihe gore sirala
            if meaningful_topic_tokens:
                topic_matched = [
                    d
                    for d in fused
                    if any(
                        tok in tr_lower(f"{d.metadata.get('filename', '')} {d.page_content}")
                        for tok in meaningful_topic_tokens
                    )
                ]
                pool = topic_matched or fused
            else:
                pool = fused
            fused = dedupe_by_source_latest(pool, limit=top_k)
            used_recency = True

        RAG_RETRIEVAL_DURATION_SECONDS.observe(time.perf_counter() - t0)
        return RetrievalResult(
            documents=fused,
            sources=self.extract_sources(fused),
            filters_applied=filters_applied,
            skipped_small_talk=False,
            wants_full_dump=wants_full_dump,
            used_recency_sort=used_recency,
            search_query=effective_query,
        )
