"""Gelismis hibrit getirici (SmartRetriever): BM25 + Vektor RRF, tarih/kaynak farkindaligi, takip sorusu cozucu."""

from __future__ import annotations

import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from langchain_core.documents import Document

from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.hybrid import (
    BM25Index,
    dedupe_by_source_latest,
    reciprocal_rank_fusion,
    tokenize,
)
from rag_assistant.rag.passages import best_passage
from rag_assistant.rag.prompts import PromptRegistry, get_prompt_registry
from rag_assistant.rag.reranker import CrossEncoderReranker
from rag_assistant.rag.tables import TABLE_ROW_RE, matching_date_rows
from rag_assistant.rag.temporal import parse_date_range
from rag_assistant.rag.text_utils import (
    clean_for_reading,
    display_title,
    fold,
    fold_words,
    mail_body,
    stem,
    stem_variants,
)
from rag_assistant.rag.transactions import asks_price, find_records, has_amount
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import ChatHistoryItem, SourceMetadata

logger = logging.getLogger(__name__)

_GMAIL_HINT_RE = re.compile(r"\bgmail\w*\b", re.IGNORECASE)
_OUTLOOK_HINT_RE = re.compile(r"\boutlook\w*\b", re.IGNORECASE)
_ANY_MAIL_HINT_RE = re.compile(
    r"\b(?:e-?posta\w*|mail\w*|gelen\s+kutu\w*|ileti\w*)\b", re.IGNORECASE
)
_DRIVE_HINT_RE = re.compile(r"\b(?:google\s+drive|drive)\w*\b", re.IGNORECASE)
_DESKTOP_HINT_RE = re.compile(r"\b(?:masaüstü\w*|desktop)\b", re.IGNORECASE)
_LINKEDIN_HINT_RE = re.compile(r"\blinkedin\w*\b", re.IGNORECASE)

_RECENCY_HINT_RE = re.compile(
    r"\b(?:son\s+gelen\w*|en\s+son|son\s+atılan|son\s+mail\w*|son\s+e-?posta\w*|son\s+zamanlarda\w*|en\s+yeni|en\s+güncel|son\s+\d+\s+(?:mail|e-?posta|belge|dosya)\w*)\b",
    re.IGNORECASE,
)
_DUMP_HINT_RE = re.compile(
    r"(?:önüme\s+dök|tamamını\s+(?:göster|dök|yaz|oku|ver)|tam\s+metnini|olduğu\s+gibi\s+(?:göster|yaz|dök)|aynen\s+(?:göster|yaz))",
    re.IGNORECASE,
)
# "X belgesini göster", "maili aç": tek bir kaynağın kendisi isteniyor
_SHOW_RE = re.compile(r"\b(?:göster|aç|oku|getir|görüntüle)(?:\w{0,4})\b", re.IGNORECASE)
_SINGLE_LATEST_RE = re.compile(
    r"\bson\s+(?:gelen\s+|atılan\s+)?(?:mail|e-?posta)(?:i|im|imi|imin|m|mı|mi|yı|yi)?\b",
    re.IGNORECASE,
)
_PLURAL_RE = re.compile(
    r"\b(?:mailler|e-?postalar|belgeler|dosyalar|hangi|listele|neler)\w*|\bson\s+\d+", re.IGNORECASE
)
_IMPORTANT_RE = re.compile(r"\b(?:önemli|acil|kritik|kaçırdığım|dikkat)\w*", re.IGNORECASE)
_FILLER_RE = re.compile(
    r"\b(?:(?:ders|kendi|benim)\s+)?(?:notlar|belgeler|dosyalar|mailler|e-?postalar|kaynaklar)"
    r"[ıi]m[ae]?\s+g[öo]re\b"
    r"|\b(?:bana|lütfen|lutfen|kısaca|kisaca|detaylı|detayli)\b"
    r"|\b(?:anlat|açıkla|acikla|söyle|soyle|özetle|ozetle)(?:r|yabilir)?\b(?:\s*m[ıi]s[ıi]n\b)?",
    re.IGNORECASE,
)
_FINAL_EXAM_RE = re.compile(r"\bfinal\w*\s+s[ıi]nav|\bfinaller", re.IGNORECASE)
_VERB_NOISE = {
    stem(w)
    for w in [
        "goster",
        "gosterir",
        "misin",
        "istiyorum",
        "istedigim",
        "bulur",
        "gorur",
        "goruyor",
        "gorebiliyor",
        "musun",
        "ver",
        "verir",
        "acar",
        "okur",
        "anlat",
        "anlatir",
        "ozet",
        "ozetle",
        "ozetler",
        "yazan",
        "yaziyo",
        "geciyor",
        "geliyor",
        "geldi",
        "gelmis",
        "gonderen",
        "gonderdi",
        "gonderdigi",
        "atti",
        "attigi",
        "hangi",
        "nedir",
        "nelerdir",
        "bahset",
        "bilgi",
        "icerik",
        "icerigi",
        "icindeki",
        "konusu",
        "adli",
        "isimli",
        "kisaca",
        "tamamini",
        "metnini",
        "tarih",
        "tarihi",
        "lutfen",
        "bilgisayarimda",
        "bilgisayarimdaki",
        "pc",
        "pdf",
        "docx",
        "word",
        "excel",
    ]
}
_PERSONAL_SENDER_RE = re.compile(r"@(?:gmail|hotmail|outlook|icloud|yahoo|live)\.|\.edu(?:\.tr)?\b")
_PROMO_RE = re.compile(
    r"indirim|fırsat|wrapped|kampanya|hediye|kazan|kupon|hemen|festival|bülten|%\s?\d|\d\s?%|\bTL\b|"
    r"[\U0001F300-\U0001FAFF]",
    re.IGNORECASE,
)
# Toplu gonderim adresinden gelse bile kacirilmamasi gereken konular
_MUST_SEE_RE = re.compile(
    r"güvenlik|şifre|fatura|makbuz|ödeme|son ödeme|borç|sınav|quiz|ödev|teslim|toplantı|randevu|"
    r"başvuru|mülakat|staj|burs|yurt(?!\s*(?:içi|dışı))|iptal|gecikme|onay|security alert|invoice|receipt|exam|"
    r"assignment|deadline|meeting|interview",
    re.IGNORECASE,
)
_SUFFIX_RE = re.compile(r"['’]\w+")
_ADDRESS_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_MAIL_TYPES = frozenset({"gmail", "outlook"})
_IMPORTANT_WINDOW_DAYS = 14
_IMPORTANT_LIMIT = 8
_MAIL_PASSAGE_CHARS = 1000
# Modelin okuyacağı toplam metin: her 100 karakter ilk kelimeyi yaklaşık yarım saniye geciktirir
_CONTEXT_BUDGET_CHARS = 3000

_FOLLOWUP_REF_RE = re.compile(
    r"\b(?:bu\s+(?:mail\w*|belge\w*|dosya\w*|konu\w*|ders\w*|mesaj\w*)|o\s+(?:mail\w*|belge\w*|dosya\w*)|bunu|bunun|buna|bunları|ondan|ona|kim\s+(?:göndermiş|atmış|yazmış))\b",
    re.IGNORECASE,
)
_COUNT_RE = re.compile(
    r"\bson\s+(?:gelen\s+)?(\d{1,2})\s+(?:mail|e-?posta|belge|dosya)\w*", re.IGNORECASE
)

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


_COMPARISON_RE = re.compile(
    r"^(?P<left>.{2,40}?)\s+(?:ile|ve|vs\.?)\s+(?P<right>.{2,40}?)\s+"
    r"(?:aras[ıi]nda(?:ki)?\s+)?(?:temel\s+|ana\s+)?(?:fark|kar[şs][ıi]la[şs]t[ıi]r)",
    re.IGNORECASE,
)


def comparison_sides(query: str) -> tuple[str, str] | None:
    """ "Stack ile queue arasındaki fark ne" -> ("stack", "queue"); karşılaştırma değilse None."""
    match = _COMPARISON_RE.search(query.strip())
    if match is None:
        return None
    left, right = (re.sub(r"['’]\w+$", "", match[k]).strip() for k in ("left", "right"))
    return (left, right) if left and right else None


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
    list_only: bool = False
    important_only: bool = False
    steps: list[str] = field(default_factory=list)


class SmartRetriever:
    """Vektor + BM25 RRF hibrit arama, tarih sirali son mail ve kaynak farkindalik katmani."""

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
        self._token_cache: dict[str, Counter[str]] = {}
        self._own_address: tuple[int, str] | None = None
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
                    **SmartRetriever._citation_details(doc),
                )
            )

        return sources

    @staticmethod
    def _citation_details(doc: Document) -> dict[str, str | None]:
        """Kaynakcada gosterilecek baslik, gonderen, konum, baglanti ve dayanak metin."""
        meta = doc.metadata or {}
        source_type = str(meta.get("source_type", ""))
        url = None
        if source_type == "gmail" and meta.get("gmail_id"):
            url = f"https://mail.google.com/mail/u/0/#all/{meta['gmail_id']}"
        elif source_type == "google_drive" and meta.get("drive_file_id"):
            url = f"https://drive.google.com/open?id={meta['drive_file_id']}"
        location = meta.get("file_path") or meta.get("folder_name")
        return {
            "title": display_title(str(meta.get("filename", "unknown")), source_type),
            "sender": str(meta["sender"]) if meta.get("sender") else None,
            "location": str(location) if location else None,
            "url": url,
            "snippet": clean_for_reading(doc.page_content)[:400] or None,
        }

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
    def focus_query(query: str) -> str:
        """Rewrite: 'ders notlarıma göre anlat' gibi konu taşımayan kalıpları aramadan çıkarır.

        Bu kalıplar embedding ve reranker puanını belirgin düşürür.
        """
        if _FINAL_EXAM_RE.search(query) and "dönem sonu" not in query.lower():
            query = f"{query} (dönem sonu sınavları)"  # akademik takvimlerdeki resmî adı
        if not _FILLER_RE.search(query):
            return query
        focused = re.sub(r"\s+", " ", _FILLER_RE.sub(" ", query)).strip(" ,.;:")
        return focused if len(re.findall(r"\w{3,}", focused)) >= 1 else query

    @staticmethod
    def rewrite_followup_query(query: str, history: list[ChatHistoryItem] | None) -> str:
        """'bunu kim atmis?', 'o maili onume dok' gibi takip sorularini onceki turla zenginlestirir."""
        if not history:
            return query
        # Kisa ama kendi basina anlamli sorular ("kar yagisi var mi") onceki konuyla karismasin
        if not _FOLLOWUP_REF_RE.search(query):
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

        # Eski surumlerin indeksleri artik kullanilmaz; bellekte birikmesin
        for old in [k for k in list(self._bm25_cache) if k[0] != version]:
            self._bm25_cache.pop(old, None)

        docs = self._vector_store.get_documents_filtered(
            source_types=source_types,
            category=category,
        )
        index = BM25Index(docs, token_cache=self._token_cache)
        self._bm25_cache[key] = (docs, index)
        return docs, index

    def format_context(self, documents: list[Document]) -> str:
        """Cekilen parcalari LLM icin kaynak, tarih ve gonderen bilgisiyle bicimlendirir."""
        max_chars = self._settings.MAX_CONTEXT_CHARS_PER_CHUNK
        blocks: list[str] = []
        for idx, doc in enumerate(documents, start=1):
            meta = doc.metadata or {}
            source_type = str(meta.get("source_type", ""))
            filename = display_title(str(meta.get("filename", "bilinmeyen_kaynak")), source_type)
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

            content = clean_for_reading(doc.page_content)
            if len(content) > max_chars and not meta.get("is_passage"):
                content = content[:max_chars].rstrip() + "…"
            blocks.append(f"[{' | '.join(header_parts)}]\n{content}")
        return "\n\n---\n\n".join(blocks)

    # ------------------------------------------------------------------
    # Yardimci moduller: dosya adi eslesmesi, e-posta suzgeci, yeniden siralama
    # ------------------------------------------------------------------

    def warm_up(self) -> None:
        """Ilk soruda bekletmemek icin anahtar kelime indeksini ve reranker'i hazirlar."""
        for types in (None, ["gmail", "outlook"], ["desktop"], ["google_drive"]):
            self._get_bm25(types, None)
        if self._reranker is not None and self._settings.RERANK_ENABLED:
            self._reranker.warm_up()

    @staticmethod
    def _topic_words(text: str) -> list[str]:
        """Sorudaki konu kelimelerini (dolgu, fiil ve kaynak adlari haric) sade bicimde doner."""
        tokens = _drop_generic_tokens(
            tokenize(_COUNT_RE.sub(" ", text), drop_stopwords=True, fallback_if_empty=False)
        )
        words = [w for token in tokens for w in fold_words(token)]
        return [w for w in words if stem(w) not in _VERB_NOISE and len(w) >= 2]

    @classmethod
    def match_filenames(cls, query: str, documents: list[Document]) -> tuple[set[str], bool]:
        """Adi soruda gecen dosyalari bulur: (content_hash kumesi, tam eslesme mi)."""
        words = [w for w in cls._topic_words(query) if len(w) >= 3 or any(c.isdigit() for c in w)]
        if not words or max(len(w) for w in words) < 4:
            return set(), False
        names: dict[str, str] = {}
        for doc in documents:
            meta = doc.metadata or {}
            if meta.get("source_type") not in _MAIL_TYPES and meta.get("content_hash"):
                name = re.sub(r"\.\w{2,4}$", "", str(meta.get("filename", "")))
                names[str(meta["content_hash"])] = "".join(fold_words(name))
        scored: dict[str, float] = {}
        for chash, name in names.items():
            hits = sum(any(v in name for v in stem_variants(w)) for w in words)
            if hits:
                scored[chash] = hits / len(words)
        best = max(scored.values(), default=0.0)
        if best < 0.5 or (len(words) > 1 and best * len(words) < 2):
            return set(), False
        winners = {h for h, value in scored.items() if value == best}
        return (winners if len(winners) <= 12 else set()), best == 1.0

    @classmethod
    def _topic_matches(cls, topic: str, documents: list[Document]) -> list[Document]:
        """Konunun tum kelimelerini iceren parcalar; once basliginda/gondereninde gecenler."""
        words = cls._topic_words(topic)
        if not words:
            return []
        phrase = " ".join(stem(w) for w in words)
        tiers: list[list[Document]] = [[], [], []]
        for doc in documents:
            meta = doc.metadata or {}
            head = f"{meta.get('filename', '')} {meta.get('sender', '')}"
            head_stems = {stem(w) for w in fold_words(head)}
            if all(any(v in head_stems for v in stem_variants(w)) for w in words):
                tiers[0].append(doc)
                continue
            body_words = [stem(w) for w in fold_words(doc.page_content)]
            body_stems = set(body_words)
            if all(any(v in body_stems for v in stem_variants(w)) for w in words):
                tiers[1 if phrase in " ".join(body_words) else 2].append(doc)
        return next((tier for tier in tiers if tier), [])

    def _with_full_mail(self, documents: list[Document]) -> list[Document]:
        """Ilk parca yalnizca ust bilgi olabilir: e-postayi butun govdesiyle okutur."""
        if not hasattr(self._vector_store, "get_source_content"):
            return documents
        complete: list[Document] = []
        for doc in documents:
            meta = doc.metadata or {}
            full = (
                self._vector_store.get_source_content(str(meta.get("content_hash", "")))
                if meta.get("source_type") in _MAIL_TYPES
                else None
            )
            body = mail_body(str(full["content"])).strip() if full else ""
            complete.append(Document(page_content=body, metadata=meta) if body else doc)
        return complete

    def _mail_passages(self, query: str, documents: list[Document], limit: int) -> list[Document]:
        """E-posta parçalarını mail başına tek, soruyla en ilgili bölüme dönüştürür.

        Üst bilgi ve gövde ayrı parçalara düştüğü için tek parça çoğu zaman cevabı taşımaz.
        """
        reads_full = hasattr(self._vector_store, "get_source_content")
        words = [*self._topic_words(query), *(["tutar"] if asks_price(query) else [])]
        result: list[Document] = []
        done: set[str] = set()
        for doc in documents:
            chash = str(doc.metadata.get("content_hash", ""))
            if doc.metadata.get("source_type") not in _MAIL_TYPES or not chash or not reads_full:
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

    def _with_table_rows(self, query: str, documents: list[Document]) -> list[Document]:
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
            rows = (
                matching_date_rows(str(full["content"]), self._topic_words(query)) if full else ""
            )
            if rows:
                done.add(chash)
                result.append(Document(page_content=rows, metadata=doc.metadata))
            else:
                result.append(doc)
        return result

    def _own_mail_address(self, mails: list[Document]) -> str:
        """Kullanicinin kendi adresi: alici satirlarinda en sik gecen adres."""
        version = int(getattr(self._vector_store, "corpus_version", 0))
        if self._own_address and self._own_address[0] == version:
            return self._own_address[1]
        counts: Counter[str] = Counter()
        for doc in mails:
            line = re.search(r"^Alıcılar: (.+)$", doc.page_content[:1500], re.MULTILINE)
            if line:
                counts.update(a.lower() for a in _ADDRESS_RE.findall(line.group(1)))
        address = counts.most_common(1)[0][0] if counts else ""
        self._own_address = (version, address)
        return address

    def _received_only(self, mails: list[Document]) -> list[Document]:
        """Kullanicinin kendi gonderdigi e-postalari "gelen" listesinden cikarir."""
        own = self._own_mail_address(mails)
        if not own:
            return mails
        received = [d for d in mails if own not in str(d.metadata.get("sender", "")).lower()]
        return received or mails

    @staticmethod
    def _important_candidates(mails: list[Document], limit: int) -> list[Document]:
        """Son gunlerin kisisel postalarini ve kacirilmamasi gereken bildirimlerini secer."""

        def is_important(doc: Document) -> bool:
            sender = str(doc.metadata.get("sender", "")).lower()
            subject = str(doc.metadata.get("filename", ""))
            if "linkedin" in sender or "mailer-daemon" in sender or _PROMO_RE.search(subject):
                return False
            if _MUST_SEE_RE.search(subject):
                return True
            return doc.metadata.get("source_type") == "outlook" or bool(
                _PERSONAL_SENDER_RE.search(sender)
            )

        personal = [d for d in mails if is_important(d)]
        latest = dedupe_by_source_latest(personal, limit=80)
        if not latest:
            return []
        try:
            newest = datetime.fromisoformat(
                str(latest[0].metadata.get("upload_date", "")).replace("Z", "+00:00")
            )
            floor = (newest - timedelta(days=_IMPORTANT_WINDOW_DAYS)).date().isoformat()
        except ValueError:
            floor = ""
        chosen: list[Document] = []
        seen_subjects: set[str] = set()
        for doc in latest:
            if str(doc.metadata.get("upload_date", ""))[:10] < floor:
                break
            subject = fold(display_title(str(doc.metadata.get("filename", "")), "gmail"))
            subject = re.sub(r"^(?:(?:re|fwd?|ynt|ilt)\s*:\s*)+", "", subject)
            if subject in seen_subjects:
                continue
            seen_subjects.add(subject)
            chosen.append(doc)
            if len(chosen) >= limit:
                break
        return chosen

    @staticmethod
    def _drop_duplicate_passages(documents: list[Document]) -> list[Document]:
        """Ayni metnin PDF/DOCX/Drive kopyalari baglami doldurmasin."""
        unique: list[Document] = []
        seen: list[set[str]] = []
        for doc in documents:
            words = set(fold_words(doc.page_content))
            if len(words) >= 8 and any(
                other and len(words & other) / min(len(words), len(other)) > 0.9 for other in seen
            ):
                continue
            seen.append(words)
            unique.append(doc)
        return unique

    def _rerank(self, query: str, candidates: list[Document], top_n: int) -> list[Document] | None:
        """Adaylari cross-encoder ile yeniden puanlar; reranker yoksa None."""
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
        dates = sorted(
            {str(d.metadata.get("upload_date", "")) for _, d in kept if self._is_mail(d)}
        )
        if len(dates) > 1:
            bonus = {day: 0.15 * best * i / (len(dates) - 1) for i, day in enumerate(dates)}
            kept.sort(
                key=lambda p: (
                    -p[0]
                    - (
                        bonus[str(p[1].metadata.get("upload_date", ""))]
                        if self._is_mail(p[1])
                        else 0.0
                    )
                )
            )
        return [doc for _, doc in kept][:top_n]

    def meaning_scorer(self):
        """Kaynakça denetiminin kullandığı anlam puanlayıcı; reranker kapalıysa None."""
        if (
            self._reranker is None
            or not self._settings.RERANK_ENABLED
            or self._settings.RAG_MODE == "naive"
        ):
            return None
        return self._reranker.score

    def _fit_context_budget(self, documents: list[Document]) -> list[Document]:
        """En alakalı kaynakları toplam metin sınırına kadar tutar; ilk kaynak hep kalır."""
        kept: list[Document] = []
        used = 0
        for doc in documents:
            size = len(doc.page_content)
            if not doc.metadata.get("is_passage"):
                size = min(size, self._settings.MAX_CONTEXT_CHARS_PER_CHUNK)
            if kept and used + size > _CONTEXT_BUDGET_CHARS:
                continue
            kept.append(doc)
            used += size
        return kept

    @staticmethod
    def _is_mail(doc: Document) -> bool:
        return doc.metadata.get("source_type") in _MAIL_TYPES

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

        topic_query = _SUFFIX_RE.sub("", topic_query)  # Outlook'taki -> Outlook
        effective_query = self.rewrite_followup_query(topic_query or cleaned_query, history)
        search_text = self.focus_query(effective_query)
        inferred_sources = self.infer_source_types(effective_query, norm_source)

        if inferred_sources and not norm_source:
            filters_applied["inferred_source"] = ",".join(inferred_sources)

        count_match = _COUNT_RE.search(cleaned_query)
        requested_count = max(1, min(int(count_match.group(1)), 12)) if count_match else None
        steps = ["routing", "rewrite"] if search_text != cleaned_query else ["routing"]
        advanced = self._settings.RAG_MODE != "naive"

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

        # Karşılaştırmada tek arama iki konuyu da anlatan sayfayı kaçırır: soru iki soruya çevrilir
        sides = comparison_sides(effective_query) if advanced and not inferred_sources else None
        if sides is not None and date_range is None:
            per_side = [
                [
                    doc
                    for doc in self.retrieve(
                        f"{side} nedir, temel işlemleri nelerdir",
                        source_type=source_type,
                        category=category,
                        today=today,
                    ).documents
                    if len(clean_for_reading(doc.page_content)) >= 60  # yalnızca başlık olan sayfa
                ][:2]
                for side in sides
            ]
            if all(per_side):
                merged = self._drop_duplicate_passages([d for docs in per_side for d in docs])
                return RetrievalResult(
                    documents=merged,
                    sources=self.extract_sources(merged),
                    filters_applied=filters_applied,
                    search_query=search_text,
                    steps=["routing", "rewrite", "retrieve", "fusion", "rerank"],
                )

        # 1) "Son gelen 5 mailim nedir?" gibi konudan bagimsiz dogrudan tarih sirali sorgular
        # "son 12 mail" icindeki sayi bir konu degil adet belirtir: konu cikarimindan once at.
        meaningful_topic_tokens = _drop_generic_tokens(
            tokenize(_COUNT_RE.sub(" ", topic_query), drop_stopwords=True, fallback_if_empty=False)
        )
        meaningful_topic_tokens = [
            t for t in meaningful_topic_tokens if stem(fold(t)) not in _VERB_NOISE
        ]
        about_mail = bool(inferred_sources) and set(inferred_sources) <= _MAIL_TYPES
        wants_important = about_mail and bool(_IMPORTANT_RE.search(cleaned_query))
        shows_single = bool(_SHOW_RE.search(cleaned_query)) and not _PLURAL_RE.search(cleaned_query)
        shows_single = shows_single or bool(_SINGLE_LATEST_RE.search(cleaned_query))
        bm25_bundle = self._get_bm25(inferred_sources, norm_category)

        # Eger kaynak turu filtrelendiyse ama o turde hic kayit yoksa fallback olarak tum kaynaklarda ara
        if bm25_bundle is not None and not bm25_bundle[0] and inferred_sources and not norm_source:
            inferred_sources = None
            filters_applied.pop("inferred_source", None)
            bm25_bundle = self._get_bm25(None, norm_category)

        if (
            (wants_recency or date_range is not None or wants_important)
            and not meaningful_topic_tokens
            and bm25_bundle is not None
        ):
            pool = bm25_bundle[0]
            if date_range is not None:
                pool = [d for d in pool if date_range.contains(d.metadata.get("upload_date"))]
            if about_mail:
                pool = self._received_only(pool)
            shows_single = shows_single and not wants_important
            if wants_important:
                latest_docs = self._important_candidates(pool, _IMPORTANT_LIMIT)
            else:
                latest_docs = dedupe_by_source_latest(pool, limit=top_k)
                if shows_single and about_mail and latest_docs:
                    latest_docs, wants_full_dump = latest_docs[:1], True
            latest_docs = self._with_full_mail(latest_docs)
            return RetrievalResult(
                documents=latest_docs,
                sources=self.extract_sources(latest_docs),
                filters_applied=filters_applied,
                skipped_small_talk=False,
                wants_full_dump=wants_full_dump,
                used_recency_sort=True,
                search_query=effective_query,
                important_only=wants_important,
                list_only=about_mail
                and not re.search(r"özet|cevap|yanıt|bahsed|anlat", cleaned_query, re.IGNORECASE),
                steps=[*steps, "retrieve"],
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
                        query=search_text,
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
                query=search_text,
                k=fetch_k,
                source_type=single_src,
                category=norm_category,
                max_distance=max_dist,
            )
            dense_docs = [doc for doc, _ in scored]

        # 3) Seyrek Anahtar Kelime Aramasi (Okapi BM25 — ozel isimler, sirket/kisi/kod eslesmeleri)
        bm25_docs: list[Document] = []
        name_docs: list[Document] = []
        exact_name = False
        if bm25_bundle is not None and advanced:
            _, bm25_index = bm25_bundle
            bm25_hits = bm25_index.search(search_text, k=fetch_k)
            # Anlamli anahtar kelime eslesmelerini al (en az 1.2 BM25 skoru veya tek kelime eslesmesi)
            bm25_docs = [doc for doc, score in bm25_hits if score >= 0.8]

            # Dosya adi soruda geciyorsa o dosyanin en ilgili parcalarini ayri bir liste yap
            if not about_mail:
                name_hashes, exact_name = self.match_filenames(topic_query, bm25_bundle[0])
                if name_hashes:
                    in_named = [
                        d for d in bm25_bundle[0] if d.metadata.get("content_hash") in name_hashes
                    ]
                    order = {
                        id(d): rank
                        for rank, (d, _) in enumerate(
                            bm25_index.search(search_text, k=len(bm25_bundle[0]))
                        )
                    }
                    in_named.sort(
                        key=lambda d: (
                            order.get(id(d), 10**6),
                            int(d.metadata.get("chunk_index") or 0),
                        )
                    )
                    name_docs = in_named[:fetch_k]

        if date_range is not None:
            dense_docs = [
                d for d in dense_docs if date_range.contains(d.metadata.get("upload_date"))
            ]
            bm25_docs = [d for d in bm25_docs if date_range.contains(d.metadata.get("upload_date"))]
            name_docs = [d for d in name_docs if date_range.contains(d.metadata.get("upload_date"))]

        # Tek bir dosyanin kendisi istendi ("final raporumu goster"): en guncel surumunu ac
        if name_docs and exact_name and (shows_single or wants_full_dump):
            newest = dedupe_by_source_latest(name_docs, limit=1)
            return RetrievalResult(
                documents=newest,
                sources=self.extract_sources(newest),
                filters_applied=filters_applied,
                wants_full_dump=True,
                search_query=search_text,
                steps=[*steps, "retrieve"],
            )

        # 4) Fusion: vektor, anahtar kelime ve dosya adi siralamalarini RRF ile birlestir
        steps.append("retrieve")
        uses_reranker = advanced and self._reranker is not None and self._settings.RERANK_ENABLED
        pool_size = (
            max(self._settings.RERANK_CANDIDATES, top_k)
            if uses_reranker
            else (max(top_k * 2, 10) if wants_recency else top_k)
        )
        ranked_lists = [
            (docs, weight)
            for docs, weight in ((dense_docs, 1.0), (bm25_docs, 1.15), (name_docs, 1.6))
            if docs
        ]
        if len(ranked_lists) > 1:
            steps.append("fusion")
            fused = reciprocal_rank_fusion(
                [docs for docs, _ in ranked_lists],
                weights=[weight for _, weight in ranked_lists],
                top_k=pool_size * 3 if uses_reranker else pool_size,
            )
        else:
            fused = ranked_lists[0][0][:pool_size] if ranked_lists else []

        used_recency = False
        # "Siparişimin tutarı", "faturam": reklamlar yerine kayıt maillerinden cevapla
        if advanced and bm25_bundle is not None:
            corpus = bm25_bundle[0]
            if date_range is not None:
                corpus = [d for d in corpus if date_range.contains(d.metadata.get("upload_date"))]
            records = self._mail_passages(
                search_text,
                find_records(effective_query, self._topic_words(search_text), corpus)[:12],
                _MAIL_PASSAGE_CHARS,
            )
            if asks_price(effective_query):
                records = [d for d in records if has_amount(d.page_content)]
            if records:
                used_recency = True
                several = re.search(r"l[ae]r[ıi]m", effective_query.lower())
                if several and not asks_price(effective_query):
                    # "Faturalarım neler": kayıtlar olduğu gibi listelenir, model yorumlamaz
                    listed = records[:8]
                    return RetrievalResult(
                        documents=listed,
                        sources=self.extract_sources(listed),
                        filters_applied=filters_applied,
                        used_recency_sort=True,
                        search_query=search_text,
                        list_only=True,
                        steps=[*steps, "retrieve"],
                    )
                fused = records[:2]

        # 5) "X ile ilgili son mail": konuyu gercekten iceren kaynaklari en yeniden eskiye sirala
        if (
            not used_recency
            and wants_recency
            and meaningful_topic_tokens
            and advanced
            and bm25_bundle is not None
        ):
            corpus = bm25_bundle[0]
            if date_range is not None:
                corpus = [d for d in corpus if date_range.contains(d.metadata.get("upload_date"))]
            matched = self._topic_matches(topic_query, corpus)
            if matched:
                used_recency = True
                fused = self._with_full_mail(dedupe_by_source_latest(matched, limit=top_k))
                if shows_single and about_mail:
                    fused, wants_full_dump = fused[:1], True

        # 6) Rerank: soru ile parcayi birlikte okuyan cross-encoder en ilgili adaylari secer
        if fused and not used_recency:
            if advanced:
                fused = [d for d in fused if re.search(r"\w{2}", clean_for_reading(d.page_content))]
                fused = self._mail_passages(search_text, fused, self._settings.CHUNK_SIZE)
                fused = self._drop_duplicate_passages(fused)[:pool_size]
            reranked = self._rerank(search_text, fused, top_k) if advanced else None
            if reranked is not None:
                steps.append("rerank")
                fused = reranked
            fused = fused[:top_k]
            if advanced:
                fused = self._with_table_rows(search_text, fused)
                fused = self._mail_passages(search_text, fused, _MAIL_PASSAGE_CHARS)
            if wants_recency and fused:
                fused = dedupe_by_source_latest(fused, limit=top_k)
                used_recency = True

        logger.info(
            "Arama adimlari: %s (%d parca, %.1f sn)",
            " -> ".join(steps),
            len(fused),
            time.perf_counter() - t0,
        )
        if not wants_full_dump and advanced:
            fused = self._fit_context_budget(fused)
        return RetrievalResult(
            documents=fused,
            sources=self.extract_sources(fused),
            filters_applied=filters_applied,
            skipped_small_talk=False,
            wants_full_dump=wants_full_dump,
            used_recency_sort=used_recency,
            search_query=search_text,
            steps=steps,
        )
