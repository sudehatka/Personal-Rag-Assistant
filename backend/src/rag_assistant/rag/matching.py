"""Kelime düzeyinde eşleştirme: dosya adı, konu ve aynı metnin kopyaları."""

from __future__ import annotations

import re

from langchain_core.documents import Document

from rag_assistant.rag.query_analysis import topic_words
from rag_assistant.rag.sources import MAIL_TYPES
from rag_assistant.rag.text_utils import fold_words, stem, stem_variants


def match_filenames(query: str, documents: list[Document]) -> tuple[set[str], bool]:
    """Adı soruda geçen dosyaları bulur: (content_hash kümesi, tam eşleşme mi)."""
    words = [w for w in topic_words(query) if len(w) >= 3 or any(c.isdigit() for c in w)]
    if not words or max(len(w) for w in words) < 4:
        return set(), False
    names: dict[str, str] = {}
    for doc in documents:
        meta = doc.metadata or {}
        if meta.get("source_type") not in MAIL_TYPES and meta.get("content_hash"):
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


def match_topic(topic: str, documents: list[Document]) -> list[Document]:
    """Konunun tüm kelimelerini içeren parçalar; önce başlığında/göndereninde geçenler."""
    words = topic_words(topic)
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


def drop_duplicate_passages(documents: list[Document]) -> list[Document]:
    """Aynı metnin PDF/DOCX/Drive kopyaları bağlamı doldurmasın."""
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
