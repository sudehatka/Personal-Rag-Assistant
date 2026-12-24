"""E-posta seçimi: gelen/giden ayrımı ve önemli postaların tanıtım postalarından ayrılması."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta

from langchain_core.documents import Document

from rag_assistant.rag.hybrid import dedupe_by_source_latest
from rag_assistant.rag.text_utils import display_title, fold

_PERSONAL_SENDER_RE = re.compile(r"@(?:gmail|hotmail|outlook|icloud|yahoo|live)\.|\.edu(?:\.tr)?\b")
_PROMO_RE = re.compile(
    r"indirim|fırsat|wrapped|kampanya|hediye|kazan|kupon|hemen|festival|bülten|%\s?\d|\d\s?%|\bTL\b|"
    r"[\U0001F300-\U0001FAFF]",
    re.IGNORECASE,
)
# Toplu gönderim adresinden gelse bile kaçırılmaması gereken konular
_MUST_SEE_RE = re.compile(
    r"güvenlik|şifre|fatura|makbuz|ödeme|son ödeme|borç|sınav|quiz|ödev|teslim|toplantı|randevu|"
    r"başvuru|mülakat|staj|burs|yurt(?!\s*(?:içi|dışı))|iptal|gecikme|onay|security alert|invoice|receipt|exam|"
    r"assignment|deadline|meeting|interview",
    re.IGNORECASE,
)
_ADDRESS_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IMPORTANT_WINDOW_DAYS = 14
_IMPORTANT_LIMIT = 8


def find_own_address(mails: list[Document]) -> str:
    """Kullanıcının kendi adresi: alıcı satırlarında en sık geçen adres."""
    counts: Counter[str] = Counter()
    for doc in mails:
        line = re.search(r"^Alıcılar: (.+)$", doc.page_content[:1500], re.MULTILINE)
        if line:
            counts.update(a.lower() for a in _ADDRESS_RE.findall(line.group(1)))
    return counts.most_common(1)[0][0] if counts else ""


def received_only(mails: list[Document], own_address: str) -> list[Document]:
    """Kullanıcının kendi gönderdiği e-postaları "gelen" listesinden çıkarır."""
    if not own_address:
        return mails
    received = [d for d in mails if own_address not in str(d.metadata.get("sender", "")).lower()]
    return received or mails


def select_important(mails: list[Document], limit: int = _IMPORTANT_LIMIT) -> list[Document]:
    """Son günlerin kişisel postalarını ve kaçırılmaması gereken bildirimlerini seçer."""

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
