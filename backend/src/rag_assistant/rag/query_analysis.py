"""Soru çözümleme (routing + rewrite): kaynak, tarih, konu ve gösterim niyetini çıkarır."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from langchain_core.documents import Document

from rag_assistant.rag.hybrid import tokenize
from rag_assistant.rag.prompts import PromptRegistry
from rag_assistant.rag.sources import MAIL_TYPES
from rag_assistant.rag.temporal import DateRange, parse_date_range
from rag_assistant.rag.text_utils import fold, fold_words, stem
from rag_assistant.rag.transactions import asks_price
from rag_assistant.schemas import ChatHistoryItem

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
_SUFFIX_RE = re.compile(r"['’]\w+")

FOLLOWUP_REF_RE = re.compile(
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


def infer_source_types(query: str, explicit_source_type: str | None) -> list[str] | None:
    """Açık filtre yoksa sorudan Gmail/Outlook/Drive/Desktop/LinkedIn niyetini çıkarır."""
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


def rewrite_followup_query(query: str, history: list[ChatHistoryItem] | None) -> str:
    """'bunu kim atmış?', 'o maili önüme dök' gibi takip sorularını önceki turla zenginleştirir."""
    if not history:
        return query
    # Kısa ama kendi başına anlamlı sorular ("kar yağışı var mı") önceki konuyla karışmasın
    if not FOLLOWUP_REF_RE.search(query):
        return query

    recent_user = [item.content.strip() for item in reversed(history[-6:]) if item.role == "user"]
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


def topic_words(text: str) -> list[str]:
    """Sorudaki konu kelimelerini (dolgu, fiil ve kaynak adları hariç) sade biçimde döner."""
    tokens = _drop_generic_tokens(
        tokenize(_COUNT_RE.sub(" ", text), drop_stopwords=True, fallback_if_empty=False)
    )
    words = [w for token in tokens for w in fold_words(token)]
    return [w for w in words if stem(w) not in _VERB_NOISE and len(w) >= 2]


_NARRATIVE_RE = re.compile(r"özet|cevap|yanıt|bahsed|anlat", re.IGNORECASE)
_OWN_PLURAL_RE = re.compile(r"l[ae]r[ıi]m")


@dataclass(slots=True)
class QueryPlan:
    """Sorudan çıkarılan arama planı: ne aranacak, nerede, hangi tarihte ve nasıl gösterilecek."""

    query: str
    topic_query: str
    effective_query: str
    search_text: str
    source_type: str | None
    category: str | None
    inferred_sources: list[str] | None
    date_range: DateRange | None
    requested_count: int | None
    topic_tokens: list[str]
    filters: dict[str, str]
    steps: list[str]
    has_explicit_filter: bool
    has_doc_hint: bool
    about_mail: bool
    wants_full_dump: bool
    wants_recency: bool
    wants_important: bool
    shows_single: bool

    @property
    def wants_narrative(self) -> bool:
        """Liste değil, özet veya anlatım isteniyor."""
        return bool(_NARRATIVE_RE.search(self.query))

    @property
    def asks_for_all_records(self) -> bool:
        """ "Faturalarım neler" gibi, tek kayıt yerine kayıtların hepsini isteyen soru."""
        return bool(_OWN_PLURAL_RE.search(self.effective_query.lower())) and not asks_price(
            self.effective_query
        )

    def in_date_range(self, documents: list[Document]) -> list[Document]:
        if self.date_range is None:
            return documents
        return [d for d in documents if self.date_range.contains(d.metadata.get("upload_date"))]


def analyze_query(
    query: str,
    prompts: PromptRegistry,
    *,
    source_type: str | None = None,
    category: str | None = None,
    history: list[ChatHistoryItem] | None = None,
    today: date | None = None,
) -> QueryPlan:
    """Routing ve rewrite adımları: soruyu bir `QueryPlan` nesnesine çevirir."""
    filters: dict[str, str] = {}
    if source_type:
        filters["source_type"] = source_type
    if category:
        filters["category"] = category

    # Tarih ifadesi arama metnini kirletmesin ("geçen", "hafta" konu sanılmasın): ayrı tutulur
    date_range = parse_date_range(query, today or date.today())
    topic_query = date_range.strip_from(query) if date_range else query
    if date_range:
        filters["date_range"] = f"{date_range.start.isoformat()}..{date_range.end.isoformat()}"

    topic_query = _SUFFIX_RE.sub("", topic_query)  # Outlook'taki -> Outlook
    effective_query = rewrite_followup_query(topic_query or query, history)
    search_text = focus_query(effective_query)
    inferred = infer_source_types(effective_query, source_type)
    if inferred and not source_type:
        filters["inferred_source"] = ",".join(inferred)

    # "son 12 mail" içindeki sayı bir konu değil adet belirtir: konu çıkarımından önce atılır
    count = _COUNT_RE.search(query)
    tokens = _drop_generic_tokens(
        tokenize(_COUNT_RE.sub(" ", topic_query), drop_stopwords=True, fallback_if_empty=False)
    )
    about_mail = bool(inferred) and set(inferred) <= MAIL_TYPES
    shows_one = bool(_SHOW_RE.search(query)) and not _PLURAL_RE.search(query)
    return QueryPlan(
        query=query,
        topic_query=topic_query,
        effective_query=effective_query,
        search_text=search_text,
        source_type=source_type,
        category=category,
        inferred_sources=inferred,
        date_range=date_range,
        requested_count=max(1, min(int(count.group(1)), 12)) if count else None,
        topic_tokens=[t for t in tokens if stem(fold(t)) not in _VERB_NOISE],
        filters=filters,
        steps=["routing", "rewrite"] if search_text != query else ["routing"],
        has_explicit_filter=bool(source_type or category),
        has_doc_hint=(
            prompts.has_doc_hint(effective_query) or bool(inferred) or date_range is not None
        ),
        about_mail=about_mail,
        wants_full_dump=bool(_DUMP_HINT_RE.search(query)),
        wants_recency=bool(_RECENCY_HINT_RE.search(query)),
        wants_important=about_mail and bool(_IMPORTANT_RE.search(query)),
        shows_single=shows_one or bool(_SINGLE_LATEST_RE.search(query)),
    )
