"""SmartRetriever birim testleri: kaynak çıkarımı, takip sorusu, bağlam biçimi ve hibrit arama yolları."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from langchain_core.documents import Document

from rag_assistant.core.settings import Settings
from rag_assistant.rag.query_analysis import focus_query, infer_source_types, rewrite_followup_query
from rag_assistant.rag.retriever import SmartRetriever
from rag_assistant.rag.sources import extract_sources
from rag_assistant.schemas import ChatHistoryItem


def _doc(
    filename: str,
    text: str,
    *,
    source_type: str = "gmail",
    date: str = "2026-12-05T10:00:00Z",
    content_hash: str | None = None,
    chunk_index: int = 0,
    **extra: Any,
) -> Document:
    return Document(
        page_content=text,
        metadata={
            "source_type": source_type,
            "category": "genel",
            "filename": filename,
            "upload_date": date,
            "content_hash": content_hash or f"hash-{filename}",
            "chunk_index": chunk_index,
            **extra,
        },
    )


class _Store:
    """Arama çağrılarını kaydeden, sonuçları test tarafından belirlenen sahte vektör deposu."""

    def __init__(
        self,
        docs: list[Document],
        dense: dict[str | None, list[tuple[Document, float]]] | None = None,
    ) -> None:
        self._docs = docs
        self.dense = dense or {}
        self.corpus_version = 1
        self.search_calls: list[dict[str, Any]] = []
        self.corpus_loads = 0

    def similarity_search_with_score(
        self, query, k, source_type=None, category=None, max_distance=None
    ):
        self.search_calls.append(
            {
                "query": query,
                "k": k,
                "source_type": source_type,
                "category": category,
                "max_distance": max_distance,
            }
        )
        return list(self.dense.get(source_type, []))

    def get_documents_filtered(self, *, source_types=None, category=None):
        self.corpus_loads += 1
        docs = self._docs
        if source_types:
            docs = [d for d in docs if d.metadata.get("source_type") in source_types]
        if category:
            docs = [d for d in docs if d.metadata.get("category") == category]
        return list(docs)


@pytest.fixture()
def cfg(temp_settings: Settings) -> Settings:
    """Okunaklı sayılar: eşikleri YAML'dan bağımsız sabitler."""
    return temp_settings.model_copy(
        update={
            "DEFAULT_MAX_DISTANCE": 0.5,
            "BROAD_MAX_DISTANCE": 1.0,
            "GENERAL_RETRIEVAL_K": 2,
            "DOC_HINT_RETRIEVAL_K": 5,
            "MAX_CONTEXT_CHARS_PER_CHUNK": 20,
        }
    )


def _retriever(store: _Store, cfg: Settings) -> SmartRetriever:
    return SmartRetriever(vector_store=store, app_settings=cfg)  # type: ignore[arg-type]


def _fillers(n: int = 5) -> list[Document]:
    """BM25 IDF'inin anlamlı olması için ilgisiz dolgu belgeleri."""
    return [_doc(f"Dolgu {i}", f"alakasız içerik numara {i} hakkında bilgi") for i in range(n)]


# ---------------------------------------------------------------------------
# extract_sources
# ---------------------------------------------------------------------------


def test_extract_sources_dedupes_by_hash_page_and_chunk() -> None:
    a0 = _doc("A", "x", content_hash="h1", chunk_index=0)
    a0_dup = _doc("A", "y", content_hash="h1", chunk_index=0)
    a1 = _doc("A", "z", content_hash="h1", chunk_index=1)

    sources = extract_sources([a0, a0_dup, a1])

    assert [(s.content_hash, s.chunk_index) for s in sources] == [("h1", 0), ("h1", 1)]


def test_extract_sources_fills_defaults_and_converts_numbers() -> None:
    bare = Document(page_content="x", metadata={"page": "3", "chunk_index": "2"})

    (source,) = extract_sources([bare])

    assert source.source_type == "local_file"
    assert source.category == "genel"
    assert source.filename == "unknown"
    assert source.page == 3
    assert source.chunk_index == 2


# ---------------------------------------------------------------------------
# infer_source_types
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "explicit", "expected"),
    [
        ("gmail'deki kargo bildirimi", None, ["gmail"]),
        ("outlook maillerim", None, ["outlook"]),
        ("gmail ve outlook faturaları", None, ["gmail", "outlook"]),
        ("son mailim ne?", None, ["gmail", "outlook"]),
        ("drive'daki rapor", None, ["google_drive"]),
        ("masaüstündeki not", None, ["desktop"]),
        ("linkedin bağlantılarım", None, ["linkedin"]),
        ("kuantum çekim teorisi", None, None),
        ("gmail", "  pdf ", ["pdf"]),  # açık filtre ipuçlarını geçersiz kılar, boşluk kırpılır
        ("gmail", "   ", ["gmail"]),  # boş açık filtre yok sayılır
    ],
)
def test_infer_source_types(query: str, explicit: str | None, expected: list[str] | None) -> None:
    assert infer_source_types(query, explicit) == expected


# ---------------------------------------------------------------------------
# rewrite_followup_query
# ---------------------------------------------------------------------------


def _history() -> list[ChatHistoryItem]:
    return [
        ChatHistoryItem(role="user", content="Kargo mailini göster"),
        ChatHistoryItem(role="assistant", content="Kargonuz yarın gelecek."),
    ]


def test_rewrite_without_history_returns_query_unchanged() -> None:
    assert rewrite_followup_query("bunu kim atmış?", None) == "bunu kim atmış?"
    assert rewrite_followup_query("bunu kim atmış?", []) == "bunu kim atmış?"


def test_rewrite_leaves_long_standalone_questions_alone() -> None:
    query = "geçen hafta gelen faturanın tutarı kaç lira olmuş"
    assert rewrite_followup_query(query, _history()) == query


def test_rewrite_short_followup_gets_previous_turn_as_context() -> None:
    rewritten = rewrite_followup_query("bunu kim atmış?", _history())

    assert rewritten.startswith("bunu kim atmış? | Bağlam:")
    assert "Kargo mailini göster" in rewritten
    assert "Kargonuz yarın gelecek." in rewritten


def test_rewrite_explicit_reference_wins_even_for_long_queries() -> None:
    query = "bu mailin göndereni kimdi ve ne zaman yollamıştı acaba"
    assert "| Bağlam:" in rewrite_followup_query(query, _history())


def test_rewrite_truncates_history_context_to_180_chars() -> None:
    history = [ChatHistoryItem(role="user", content="x" * 300)]

    rewritten = rewrite_followup_query("bunu ver", history)

    assert "x" * 180 in rewritten
    assert "x" * 181 not in rewritten


# ---------------------------------------------------------------------------
# format_context
# ---------------------------------------------------------------------------


def test_format_context_builds_headers_and_separators(cfg: Settings) -> None:
    docs = [
        _doc("Kargo", "kısa", sender="kargo@ornek.com", page=2),
        _doc("Fatura", "başka", source_type="outlook"),
    ]

    context = _retriever(_Store([]), cfg).format_context(docs)

    first, second = context.split("\n\n---\n\n")
    assert first.startswith("[Kaynak [1]: Kargo | Tür: gmail | Tarih: 2026-12-05 10:00")
    assert "Gönderen: kargo@ornek.com" in first
    assert "Sayfa: 2" in first
    assert first.endswith("kısa")
    assert second.startswith("[Kaynak [2]: Fatura | Tür: outlook")
    assert "Gönderen" not in second
    assert "Sayfa" not in second


def test_format_context_truncates_long_chunks(cfg: Settings) -> None:
    context = _retriever(_Store([]), cfg).format_context([_doc("Uzun", "a" * 50)])

    assert context.endswith("a" * 20 + "…")
    assert "a" * 21 not in context


def test_format_context_handles_missing_metadata(cfg: Settings) -> None:
    context = _retriever(_Store([]), cfg).format_context([Document(page_content="metin")])

    assert context == "[Kaynak [1]: bilinmeyen_kaynak]\nmetin"


# ---------------------------------------------------------------------------
# retrieve: filtreler, küçük sohbet, tam döküm
# ---------------------------------------------------------------------------


def test_small_talk_skips_every_search(cfg: Settings) -> None:
    store = _Store(_fillers())

    result = _retriever(store, cfg).retrieve("selam")

    assert result.skipped_small_talk is True
    assert result.documents == []
    assert store.search_calls == []
    assert store.corpus_loads == 0


def test_explicit_filter_disables_small_talk_shortcut(cfg: Settings) -> None:
    store = _Store(_fillers())

    result = _retriever(store, cfg).retrieve("selam", source_type=" gmail ", category=" iş ")

    assert result.skipped_small_talk is False
    assert result.filters_applied == {"source_type": "gmail", "category": "iş"}
    assert store.search_calls[0]["source_type"] == "gmail"
    assert store.search_calls[0]["category"] == "iş"


@pytest.mark.parametrize(
    ("query", "expected"),
    [("kargo mailini önüme dök", True), ("kargo ne zaman gelecek", False)],
)
def test_full_dump_flag(cfg: Settings, query: str, expected: bool) -> None:
    result = _retriever(_Store(_fillers()), cfg).retrieve(query)

    assert result.wants_full_dump is expected


def test_inferred_source_is_recorded_and_used_for_search(cfg: Settings) -> None:
    gmail = _doc("Kargo", "kargo bildirimi")
    store = _Store([gmail], dense={"gmail": [(gmail, 0.4)]})

    result = _retriever(store, cfg).retrieve("gmail'deki kargo bildirimi")

    assert result.filters_applied == {"inferred_source": "gmail"}
    assert [c["source_type"] for c in store.search_calls] == ["gmail"]
    assert result.documents == [gmail]


def test_falls_back_to_all_sources_when_inferred_source_has_no_records(cfg: Settings) -> None:
    gmail_only = _doc("Kargo", "kargo bildirimi")
    store = _Store([gmail_only], dense={None: [(gmail_only, 0.4)]})

    result = _retriever(store, cfg).retrieve("outlook maillerimde kargo bildirimi")

    assert "inferred_source" not in result.filters_applied
    assert store.search_calls[0]["source_type"] is None
    assert result.documents == [gmail_only]


def test_gmail_and_outlook_are_searched_separately_and_merged(cfg: Settings) -> None:
    g = _doc("Gmail fatura", "fatura", source_type="gmail")
    o = _doc("Outlook fatura", "fatura", source_type="outlook")
    store = _Store([g, o], dense={"gmail": [(g, 0.5)], "outlook": [(o, 0.3)]})

    result = _retriever(store, cfg).retrieve("fatura mail")

    assert sorted(c["source_type"] for c in store.search_calls) == ["gmail", "outlook"]
    assert {d.metadata["filename"] for d in result.documents} == {"Gmail fatura", "Outlook fatura"}


# ---------------------------------------------------------------------------
# retrieve: mesafe eşiği ve k seçimi
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "kwargs", "max_distance", "fetch_k"),
    [
        ("kuantum çekim teorisi", {}, 0.5, 8),  # genel soru: sıkı eşik, k=2 -> max(4, 8)
        ("rapor kuantum", {}, 1.0, 10),  # belge ipucu: geniş eşik, k=5 -> 10
        ("kuantum", {"category": "iş"}, 1.0, 10),  # açık filtre belge ipucu gibi davranır
        ("kargo son 20 mail", {}, 1.0, 24),  # sayı en fazla 12'ye sınırlanır -> k=12 -> 24
    ],
)
def test_distance_threshold_and_k_selection(
    cfg: Settings, query: str, kwargs: dict[str, str], max_distance: float, fetch_k: int
) -> None:
    store = _Store(_fillers())

    _retriever(store, cfg).retrieve(query, **kwargs)

    # Birden çok kaynak çıkarılırsa ilk çağrı yine de aynı eşik ve k ile yapılır.
    assert store.search_calls[0]["max_distance"] == max_distance
    assert store.search_calls[0]["k"] == fetch_k


# ---------------------------------------------------------------------------
# retrieve: BM25, RRF ve tarih sıralaması
# ---------------------------------------------------------------------------


def test_bm25_rescues_exact_keyword_when_vector_search_finds_nothing(cfg: Settings) -> None:
    target = _doc("Takip", "paket takip numarası TR998877 yolda")
    store = _Store([*_fillers(), target], dense={})

    result = _retriever(store, cfg).retrieve("tr998877")

    assert result.documents == [target]


def test_rrf_ranks_document_found_by_both_searches_first(cfg: Settings) -> None:
    keyword_doc = _doc("A", "özel kod ZX9000 içerir")
    vector_only = _doc("B", "anlamsal olarak benzer ama kod yok")
    store = _Store(
        [*_fillers(), keyword_doc, vector_only],
        dense={None: [(vector_only, 0.3), (keyword_doc, 0.4)]},
    )

    result = _retriever(store, cfg).retrieve("zx9000 konusu")

    assert result.documents[0] is keyword_doc
    assert {d.metadata["filename"] for d in result.documents} == {"A", "B"}


def test_latest_mail_query_skips_vector_search_and_sorts_newest_first(cfg: Settings) -> None:
    docs = [
        _doc("Eski", "eski", date="2026-03-01T08:00:00Z"),
        _doc("Yeni", "yeni", date="2026-12-05T19:30:00Z"),
        _doc("Orta", "orta", date="2026-08-01T08:00:00Z"),
    ]
    store = _Store(docs)

    result = _retriever(store, cfg).retrieve("son 2 mail")

    assert result.used_recency_sort is True
    assert [d.metadata["filename"] for d in result.documents] == ["Yeni", "Orta"]
    assert store.search_calls == []


def test_latest_n_mail_query_works_for_two_digit_counts(cfg: Settings) -> None:
    """Regresyon: 'son 12 mail' eskiden sayıyı konu sanıp doğrudan tarih yolunu atlıyordu."""
    docs = [_doc(f"Mail {i}", "x", date=f"2026-12-{i + 1:02d}T08:00:00Z") for i in range(3)]
    store = _Store(docs)

    result = _retriever(store, cfg).retrieve("son 12 mail")

    assert result.used_recency_sort is True
    assert store.search_calls == []
    assert [d.metadata["filename"] for d in result.documents] == ["Mail 2", "Mail 1", "Mail 0"]


def test_count_phrase_does_not_hide_a_real_topic(cfg: Settings) -> None:
    kargo = _doc("Kargo", "kargo bildirimi", date="2026-12-05T08:00:00Z")
    store = _Store([kargo], dense={"gmail": [(kargo, 0.4)]})

    result = _retriever(store, cfg).retrieve("son 12 mail kargo")

    assert store.search_calls  # konu var: doğrudan tarih yolu değil, normal arama
    assert result.documents == [kargo]


def test_topic_with_recency_keeps_only_topic_matches_newest_first(cfg: Settings) -> None:
    other = _doc("Toplantı", "toplantı notları", date="2026-12-09T08:00:00Z")
    old = _doc("Kargo eski", "kargo bildirimi", date="2026-03-01T08:00:00Z")
    new = _doc("Kargo yeni", "kargo bildirimi", date="2026-12-05T08:00:00Z")
    store = _Store([other, old, new], dense={"gmail": [(other, 0.3), (old, 0.4), (new, 0.5)]})

    result = _retriever(store, cfg).retrieve("kargo ile ilgili son mailler")

    assert result.used_recency_sort is True
    assert [d.metadata["filename"] for d in result.documents] == ["Kargo yeni", "Kargo eski"]


def test_regular_query_does_not_use_recency_sort(cfg: Settings) -> None:
    doc = _doc("Kargo", "kargo bildirimi")
    store = _Store([doc], dense={None: [(doc, 0.4)]})

    result = _retriever(store, cfg).retrieve("kargo bildirimi nerede")

    assert result.used_recency_sort is False


# ---------------------------------------------------------------------------
# retrieve: tarih ifadeleri ("geçen hafta", "mart ayında")
# ---------------------------------------------------------------------------

TODAY = date(2026, 12, 9)  # geçen hafta: 30 Kasım - 6 Aralık


def test_date_only_query_lists_documents_from_that_period_newest_first(cfg: Settings) -> None:
    docs = [
        _doc("A", "x", date="2026-12-01T08:00:00Z"),
        _doc("B", "x", date="2026-12-03T08:00:00Z"),
        _doc("Bu hafta", "x", date="2026-12-08T08:00:00Z"),
        _doc("Eski", "x", date="2026-03-01T08:00:00Z"),
        _doc("Tarihsiz", "x", date=""),
    ]
    store = _Store(docs)

    result = _retriever(store, cfg).retrieve("geçen hafta gelen mailler", today=TODAY)

    assert [d.metadata["filename"] for d in result.documents] == ["B", "A"]
    assert result.filters_applied["date_range"] == "2026-11-30..2026-12-06"
    assert result.used_recency_sort is True
    assert store.search_calls == []


def test_date_phrase_is_removed_from_the_search_text_and_filters_results(cfg: Settings) -> None:
    mart = _doc("Kargo mart", "kargo bildirimi", date="2026-03-10T08:00:00Z")
    aralik = _doc("Kargo aralık", "kargo bildirimi", date="2026-12-05T08:00:00Z")
    store = _Store([mart, aralik], dense={None: [(aralik, 0.3), (mart, 0.4)]})

    result = _retriever(store, cfg).retrieve("mart ayındaki kargo", today=TODAY)

    assert result.documents == [mart]
    call = store.search_calls[0]
    assert call["query"] == "kargo"  # "mart ayındaki" aramayı kirletmiyor
    assert call["max_distance"] == 1.0  # tarih sorusu belge sorusu gibi geniş eşik kullanır
    assert call["k"] == 40  # süzgeç sonradan uygulandığı için aday sayısı 4 katına çıkar


def test_returns_nothing_when_no_document_falls_in_the_period(cfg: Settings) -> None:
    aralik = _doc("Kargo", "kargo bildirimi", date="2026-12-05T08:00:00Z")
    store = _Store([aralik], dense={None: [(aralik, 0.3)]})

    result = _retriever(store, cfg).retrieve("mart ayındaki kargo", today=TODAY)

    assert result.documents == []
    assert result.filters_applied["date_range"] == "2026-03-01..2026-03-31"


def test_query_without_date_phrase_has_no_date_filter(cfg: Settings) -> None:
    doc = _doc("Kargo", "kargo bildirimi", date="2020-01-01T08:00:00Z")
    store = _Store([doc], dense={None: [(doc, 0.3)]})

    result = _retriever(store, cfg).retrieve("kargo bildirimi nerede", today=TODAY)

    assert "date_range" not in result.filters_applied
    assert result.documents == [doc]


# ---------------------------------------------------------------------------
# retrieve: takip sorusu ve BM25 önbelleği
# ---------------------------------------------------------------------------


def test_followup_query_is_rewritten_before_searching(cfg: Settings) -> None:
    store = _Store(_fillers())

    result = _retriever(store, cfg).retrieve("bunu kim atmış?", history=_history())

    assert "| Bağlam:" in result.search_query
    assert store.search_calls[0]["query"] == result.search_query


def test_bm25_index_is_cached_per_corpus_version(cfg: Settings) -> None:
    store = _Store(_fillers())
    retriever = _retriever(store, cfg)

    retriever.retrieve("kuantum çekim teorisi")
    retriever.retrieve("başka bir konu hakkında soru")
    assert store.corpus_loads == 1

    store.corpus_version = 2  # yeni belge eklendi
    retriever.retrieve("kuantum çekim teorisi")
    assert store.corpus_loads == 2


# ---------------------------------------------------------------------------
# "Son e-postalarımda önemli bir şey var mı?": dolgu kelimeler konu sayılmamalı
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "Son e-postalarımda önemli bir şey var mı?",
        "son maillerimde önemli bir şey var mı",
        "Son e-postalarıma bak, yeni bir şey var mı?",
    ],
)
def test_filler_words_do_not_block_the_newest_first_path(cfg: Settings, query: str) -> None:
    newest = _doc("Yeni toplantı daveti", "yarın toplantı var", date="2026-12-09T08:00:00Z")
    older = _doc("Eski bülten", "indirim fırsatı", date="2026-09-05T08:00:00Z")
    # Anlamsal olarak 'önemli' kelimesine yakın ama ESKİ bir reklam: eskiden bu seçiliyordu.
    lookalike = _doc("ÖNEMLİ!!! fırsat", "önemli kampanya", date="2026-11-14T08:00:00Z")
    store = _Store(
        [newest, older, lookalike, *_fillers()],
        dense={None: [(lookalike, 0.2)], "gmail": [(lookalike, 0.2)]},
    )

    result = _retriever(store, cfg).retrieve(query, today=date(2026, 12, 9))

    assert result.used_recency_sort is True
    assert result.documents[0].metadata["filename"] == "Yeni toplantı daveti"
    assert store.search_calls == []  # konu yok: vektör aramasına hiç gerek kalmadı


def test_real_topic_is_still_searched_with_recency(cfg: Settings) -> None:
    """'son kargo maili' içindeki 'kargo' gerçek bir konudur: konudan bağımsız yola düşmemeli."""
    kargo = _doc("Kargo bildirimi", "kargonuz yola çıktı", date="2026-12-01T08:00:00Z")
    store = _Store([kargo, *_fillers()], dense={"gmail": [(kargo, 0.2)]})

    result = _retriever(store, cfg).retrieve("son kargo mailim ne", today=date(2026, 12, 9))

    assert store.search_calls, "gerçek konu varken vektör araması yapılmalı"
    assert result.documents[0].metadata["filename"] == "Kargo bildirimi"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("stack nedir ders notlarima gore", "stack nedir"),
        ("stack nedir, ders notlarıma göre anlat", "stack nedir"),
        ("bana anlat", "bana anlat"),
        ("Mart faturası ne kadar", "Mart faturası ne kadar"),
    ],
)
def test_filler_phrases_are_removed_before_searching(query: str, expected: str) -> None:
    assert focus_query(query) == expected
