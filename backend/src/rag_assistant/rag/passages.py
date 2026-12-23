"""Uzun bir e-postanın soruyla en ilgili bölümünü seçer (küçük parçayla ara, geniş bölümle cevapla)."""

from __future__ import annotations

import re

from rag_assistant.rag.text_utils import fold_words, stem, stem_variants

_MONEY_RE = re.compile(
    r"(?:₺|TL|USD|EUR|\$|€)\s*\d|\d[\d.,]*\s*(?:₺|TL|USD|EUR|\$|€)", re.IGNORECASE
)
_PRICE_STEMS = {"tutar", "fiyat", "ucret", "para", "odedi", "borc"}
_PRICE_LABEL_STEMS = {"tutar", "topla", "fiyat", "ucret", "total", "amoun"}


def best_passage(text: str, words: list[str], limit: int) -> str:
    """Soru kelimelerini en çok içeren, en fazla `limit` karakterlik satır bloğunu döner."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    joined = "\n".join(lines)
    if len(joined) <= limit:
        return joined
    wanted = [set(stem_variants(w)) for w in dict.fromkeys(words)]
    asks_price = any(stem(w) in _PRICE_STEMS for w in words)

    line_stems = [{stem(w) for w in fold_words(line)} for line in lines]
    best_score, best_start, best_end = -1.0, 0, 1
    start = 0
    size = 0
    for end, line in enumerate(lines, start=1):
        size += len(line) + 1
        while size > limit and start < end - 1:
            size -= len(lines[start]) + 1
            start += 1
        found = set().union(*line_stems[start:end])
        score = float(sum(bool(variants & found) for variants in wanted))
        if (
            asks_price
            and found & _PRICE_LABEL_STEMS
            and _MONEY_RE.search("\n".join(lines[start:end]))
        ):
            score += 2.0
        if score > best_score:
            best_score, best_start, best_end = score, start, end
    # Aynı puanda en erken blok seçilir; kalan yer sonraki satırlarla doldurulur
    size = sum(len(line) + 1 for line in lines[best_start:best_end])
    while best_end < len(lines) and size + len(lines[best_end]) + 1 <= limit:
        size += len(lines[best_end]) + 1
        best_end += 1
    return "\n".join(lines[best_start:best_end])[:limit]
