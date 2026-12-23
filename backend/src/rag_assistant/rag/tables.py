"""Tarih tablolarını (ör. akademik takvim) soruya uygun, okunaklı satırlara çevirir."""

from __future__ import annotations

import re

from rag_assistant.rag.text_utils import fold_words, stem

_DATE = r"\d{1,2}[./]\d{1,2}[./]\d{4}"
TABLE_ROW_RE = re.compile(rf"^({_DATE})(?: \| ({_DATE}))? \| (.+)$", re.MULTILINE)


def matching_date_rows(text: str, words: list[str]) -> str:
    """Soruyla en çok örtüşen satırları, ait oldukları bölüm başlığıyla birlikte döner."""
    wanted = {stem(w) for w in words}
    heading = ""
    scored: list[tuple[int, str]] = []
    for line in dict.fromkeys(raw.strip() for raw in text.splitlines()):
        row = TABLE_ROW_RE.match(line)
        if row is None:
            if line and "|" not in line and not re.search(r"\d", line):
                heading = line
            continue
        start, end, label = row.groups()
        hits = len(wanted & {stem(w) for w in fold_words(label)})
        # Takvimdeki resmî ad ile öğrencinin kullandığı "final" kelimesini eşleştirir
        label = re.sub(r"(?i)\b(dönem sonu) (?=sınav)", r"\1 (final) ", label)
        when = f"{start} - {end} tarihleri arası" if end else start
        scored.append((hits, f"{heading}: {label.strip()}: {when}".lstrip(": ")))
    best = max((hits for hits, _ in scored), default=0)
    if best == 0:
        return ""
    return "\n".join(line for hits, line in scored if hits >= (best - 1 if best > 2 else best))
