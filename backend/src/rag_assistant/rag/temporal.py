"""Türkçe göreli tarih ifadelerini ("geçen hafta", "mart ayında", "son 7 gün") tarih aralığına çevirir.

Kişisel asistan sorularının büyük kısmı zamanla ilgilidir ("geçen hafta gelen faturalar").
Bu modül yalnızca saf fonksiyonlar içerir; bugünün tarihi dışarıdan verilir, böylece
davranış deterministik ve test edilebilirdir.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from rag_assistant.rag.hybrid import tr_lower

_MONTHS: dict[str, int] = {
    "ocak": 1,
    "şubat": 2,
    "mart": 3,
    "nisan": 4,
    "mayıs": 5,
    "haziran": 6,
    "temmuz": 7,
    "ağustos": 8,
    "eylül": 9,
    "ekim": 10,
    "kasım": 11,
    "aralık": 12,
}
_MONTH_ALT = "|".join(_MONTHS)

_LAST_N_RE = re.compile(r"\bson\s+(\d{1,3})\s+(gün|hafta|ay)\b")
_RELATIVE_RE = re.compile(r"\b(geçen|önceki|bu)\s+(hafta|ay|yıl|sene)\w*")
_TODAY_RE = re.compile(r"\bbugün(?:kü|ün)?\b")
_YESTERDAY_RE = re.compile(r"\bdün(?:kü|ün)?\b")
_MONTH_YEAR_RE = re.compile(rf"\b({_MONTH_ALT})\s+(?:ayı\w*\s+)?(\d{{4}})\b")
_MONTH_NAMED_RE = re.compile(rf"\b({_MONTH_ALT})\s+ay\w*")
_YEAR_RE = re.compile(r"\b(20\d{2})\s+(?:yıl|sene)\w*")


@dataclass(frozen=True, slots=True)
class DateRange:
    """Kapsayıcı (başlangıç ve bitiş dahil) tarih aralığı ve sorgudaki eşleşen ifade."""

    start: date
    end: date
    span: tuple[int, int]  # sorgu metnindeki eşleşen ifadenin (başlangıç, bitiş) indeksleri

    def contains(self, iso_datetime: object) -> bool:
        """ISO tarih/saat metninin (ör. 2026-12-05T10:00:00Z) aralıkta olup olmadığını döner."""
        text = str(iso_datetime or "")[:10]
        try:
            day = date.fromisoformat(text)
        except ValueError:
            return False
        return self.start <= day <= self.end

    def strip_from(self, query: str) -> str:
        """Tarih ifadesini sorgudan çıkarır; kalan metin konu araması için kullanılır."""
        return f"{query[: self.span[0]]} {query[self.span[1] :]}".strip()


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _month_range(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _week_range(day: date) -> tuple[date, date]:
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def _relative_range(which: str, unit: str, today: date) -> tuple[date, date]:
    previous = which in ("geçen", "önceki")
    if unit == "hafta":
        start, end = _week_range(today - timedelta(days=7) if previous else today)
    elif unit == "ay":
        anchor = _add_months(today, -1) if previous else today
        start, end = _month_range(anchor.year, anchor.month)
    else:  # yıl / sene
        year = today.year - 1 if previous else today.year
        start, end = date(year, 1, 1), date(year, 12, 31)
    return start, end


def parse_date_range(query: str, today: date) -> DateRange | None:
    """Sorgudaki ilk Türkçe tarih ifadesini aralığa çevirir; yoksa None döner."""
    lowered = tr_lower(query)  # tr_lower karakter sayısını korur: indeksler orijinalle aynı hizada

    if m := _LAST_N_RE.search(lowered):
        n, unit = int(m.group(1)), m.group(2)
        if n <= 0:
            return None
        if unit == "gün":
            start = today - timedelta(days=n - 1)
        elif unit == "hafta":
            start = today - timedelta(days=7 * n - 1)
        else:
            start = _add_months(today, -n) + timedelta(days=1)
        return DateRange(start, today, m.span())

    if m := _RELATIVE_RE.search(lowered):
        start, end = _relative_range(m.group(1), m.group(2), today)
        return DateRange(start, end, m.span())

    if m := _TODAY_RE.search(lowered):
        return DateRange(today, today, m.span())

    if m := _YESTERDAY_RE.search(lowered):
        yesterday = today - timedelta(days=1)
        return DateRange(yesterday, yesterday, m.span())

    if m := _MONTH_YEAR_RE.search(lowered):
        start, end = _month_range(int(m.group(2)), _MONTHS[m.group(1)])
        return DateRange(start, end, m.span())

    if m := _MONTH_NAMED_RE.search(lowered):
        month = _MONTHS[m.group(1)]
        # Yılsız ay adı: bugüne kadar gelmiş en yakın o ay (gelecek aya bakılmaz).
        year = today.year if month <= today.month else today.year - 1
        start, end = _month_range(year, month)
        return DateRange(start, end, m.span())

    if m := _YEAR_RE.search(lowered):
        year = int(m.group(1))
        return DateRange(date(year, 1, 1), date(year, 12, 31), m.span())

    return None
