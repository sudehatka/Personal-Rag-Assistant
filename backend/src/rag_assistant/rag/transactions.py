"""Sipariş, fatura, ödeme gibi kayıt sorularını reklam mailleri yerine gerçek kayıtlara yönlendirir."""

from __future__ import annotations

import re

from langchain_core.documents import Document

from rag_assistant.rag.text_utils import fold, fold_words, stem

# Sorudaki "benim siparişim/faturam" ifadesi -> kaydın mail konusunda geçen kelimeler (sade harflerle)
_KINDS: list[tuple[re.Pattern[str], re.Pattern[str]]] = [
    (
        re.compile(r"\bsiparis(?:im|ler?im)"),
        re.compile(r"siparis\w* (?:onay|al)|siparisin\w*|order|odeme bildirimi"),
    ),
    (re.compile(r"\bfatura(?:m|larim)"), re.compile(r"fatura|invoice|makbuz|receipt")),
    (
        re.compile(r"\bodeme(?:m|lerim)|\bmakbuz(?:um|larim)"),
        re.compile(r"odeme|payment|dekont|makbuz|receipt"),
    ),
    (
        re.compile(r"\babonelig(?:im|imin)|\babonelikler?im"),
        re.compile(r"abonelig|abonelik|subscription|makbuz|receipt"),
    ),
    (
        re.compile(r"\bkargo(?:m|larim)"),
        re.compile(r"kargo|yola cik|yolda|teslim|shipped|delivery"),
    ),
]
_PROMO_SUBJECT_RE = re.compile(
    r"daha hizli teslim|indirim|firsat|kampanya|hediye|kazan|kupon|sepet|unuttun|son \d+ (?:saat|gun)|% ?\d|\d ?%"
)
# Gönderilemeyen e-posta bildirimleri "delivery" geçse de kargo kaydı değildir
_BOUNCE_RE = re.compile(r"delivery status|mailer-daemon|undeliver|teslim edilemedi")
_PRICE_QUESTION_RE = re.compile(
    r"tutar|fiyat|ucret|ne kadar|kac (?:tl|lira|para)|kaca (?:mal|geldi|aldim)"
)
_AMOUNT_RE = re.compile(
    r"(?:tutar|toplam|fiyat|ucret|total|amount|yenilen)[^\d₺]{0,60}?(?:₺\s*)?\d[\d.,]*(?:\s*(?:tl|₺))?"
)
_COMMON = {
    stem(w)
    for w in [
        *["son", "yeni", "tuttu", "tutuyor", "durumda", "nerede", "verdigim", "aldigim", "listele"],
        "siparis",
        "siparisim",
        "fatura",
        "odeme",
        "makbuz",
        "abonelik",
        "aboneligim",
        "kargo",
        "tutar",
        "fiyat",
        "ucret",
        "para",
        "kadar",
        "toplam",
        "yenilenecek",
        "onay",
        "gelen",
        "tarih",
    ]
}


def asks_price(query: str) -> bool:
    return bool(_PRICE_QUESTION_RE.search(fold(query)))


def has_amount(text: str) -> bool:
    return bool(_AMOUNT_RE.search(fold(text)))


def find_records(query: str, topic_words: list[str], documents: list[Document]) -> list[Document]:
    """Soruya uyan kayıt maillerini (mail başına bir parça) en yeniden eskiye döner."""
    question = fold(query)
    subject_re = next((subject for asked, subject in _KINDS if asked.search(question)), None)
    if subject_re is None:
        return []
    mails: dict[str, list[Document]] = {}
    for doc in documents:
        meta = doc.metadata or {}
        if meta.get("source_type") not in ("gmail", "outlook") or not meta.get("content_hash"):
            continue
        subject = fold(str(meta.get("filename", "")))
        sender = fold(str(meta.get("sender", "")))
        if _BOUNCE_RE.search(f"{subject} {sender}"):
            continue
        if subject_re.search(subject) and not _PROMO_SUBJECT_RE.search(subject):
            mails.setdefault(str(meta["content_hash"]), []).append(doc)

    names = [w for w in topic_words if len(w) >= 3 and stem(w) not in _COMMON]
    if names and mails:
        vocabulary = {
            key: {
                stem(w)
                for part in parts
                for w in fold_words(
                    f"{part.metadata.get('filename', '')} {part.metadata.get('sender', '')} "
                    f"{part.page_content}"
                )
            }
            for key, parts in mails.items()
        }
        hits = {key: sum(stem(n) in words for n in names) for key, words in vocabulary.items()}
        best = max(hits.values())
        if best == 0:
            return []  # soruda adı geçen satıcının kaydı yok; olağan aramaya devam
        mails = {key: parts for key, parts in mails.items() if hits[key] == best}

    first = [min(p, key=lambda d: int(d.metadata.get("chunk_index") or 0)) for p in mails.values()]
    return sorted(first, key=lambda d: str(d.metadata.get("upload_date", "")), reverse=True)
