"""Planlayıcının tarih ve saat dili: Türkçe tarih ifadelerini çözer, tarihleri okunur biçimde yazar."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

MONTHS_TR = [
    "ocak",
    "şubat",
    "mart",
    "nisan",
    "mayıs",
    "haziran",
    "temmuz",
    "ağustos",
    "eylül",
    "ekim",
    "kasım",
    "aralık",
]
MONTH_LABELS = [m[0].upper() + m[1:] for m in MONTHS_TR]
DAY_LABELS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def tr_capitalize(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    first = "İ" if text[0] == "i" else text[0].upper()
    return first + text[1:]


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(d: date, months: int) -> date:
    index = d.year * 12 + (d.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def anchor_for(scope: str, d: date) -> date:
    if scope == "week":
        return week_start(d)
    if scope == "month":
        return month_start(d)
    return d


def format_day(d: date, today: date) -> str:
    delta = (d - today).days
    base = f"{d.day} {MONTH_LABELS[d.month - 1]} {DAY_LABELS[d.weekday()]}"
    if delta == 0:
        return f"Bugün · {base}"
    if delta == 1:
        return f"Yarın · {base}"
    if delta == -1:
        return f"Dün · {base}"
    return base


def describe_target(scope: str, d: date, today: date) -> str:
    """Eklenen görevin zamanını kullanıcıya doğal dille anlatır."""
    if scope == "day":
        return format_day(d, today)
    if scope == "week":
        start = week_start(d)
        end = start + timedelta(days=6)
        if start.month == end.month:
            rng = f"{start.day}–{end.day} {MONTH_LABELS[end.month - 1]}"
        else:
            rng = f"{start.day} {MONTH_LABELS[start.month - 1]} – {end.day} {MONTH_LABELS[end.month - 1]}"
        if start == week_start(today):
            return f"Bu hafta ({rng})"
        if start == week_start(today) + timedelta(days=7):
            return f"Gelecek hafta ({rng})"
        return f"{rng} haftası"
    if d.year == today.year and d.month == today.month:
        return f"Bu ay ({MONTH_LABELS[d.month - 1]})"
    return f"{MONTH_LABELS[d.month - 1]} {d.year}"


_HHMM_VALID_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_TIME_RANGE_RE = re.compile(
    r"(?:saat\s+)?(?<!\d)([01]?\d|2[0-3])[:.]([0-5]\d)\s*(?:-|–|—|ile)\s*([01]?\d|2[0-3])[:.]([0-5]\d)(?:\s*(?:arası\w*|['’]?(?:da|de|ta|te|a|e)))?(?!\d)",
    re.IGNORECASE,
)
_SINGLE_TIME_RE = re.compile(
    r"(?:saat(?:i|ini)?\s+)(?<!\d)([01]?\d|2[0-3])(?:[:.]([0-5]\d))?(?:\s*['’]?(?:da|de|ta|te|ya|ye|a|e|dan|den)(?!\w))?(?!\d)"
    r"|(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?:\s*['’]?(?:da|de|ta|te|ya|ye|a|e)(?!\w))?(?!\d)",
    re.IGNORECASE,
)


def _fmt_hhmm(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def add_minutes_hhmm(hhmm: str, minutes: int = 60) -> str:
    m = _HHMM_VALID_RE.match(hhmm)
    if not m:
        return hhmm
    total = int(m.group(1)) * 60 + int(m.group(2)) + minutes
    total = min(total, 23 * 60 + 59)
    return _fmt_hhmm(total // 60, total % 60)


def extract_time_range(text: str) -> tuple[str | None, str | None, str]:
    """Metindeki saat veya saat aralığını çıkarır; (start_hhmm, end_hhmm, kalan_metin) döner."""
    m = _TIME_RANGE_RE.search(text)
    if m:
        s_h, s_m, e_h, e_m = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        start_str = _fmt_hhmm(s_h, s_m)
        end_str = _fmt_hhmm(e_h, e_m)
        if end_str <= start_str:
            end_str = add_minutes_hhmm(start_str, 60)
        rest = (text[: m.start()] + " " + text[m.end() :]).strip()
        return start_str, end_str, rest

    m2 = _SINGLE_TIME_RE.search(text)
    if m2:
        if m2.group(1) is not None:
            h, mn = int(m2.group(1)), int(m2.group(2) or 0)
        else:
            h, mn = int(m2.group(3)), int(m2.group(4) or 0)
        start_str = _fmt_hhmm(h, mn)
        end_str = add_minutes_hhmm(start_str, 60)
        rest = (text[: m2.start()] + " " + text[m2.end() :]).strip()
        return start_str, end_str, rest

    return None, None, text


_WEEKDAY_PATTERNS = [
    (0, r"pazartesi\w*"),
    (1, r"salı\w*"),
    (2, r"çarşamba\w*"),
    (3, r"perşembe\w*"),
    (5, r"cumartesi\w*"),
    (4, r"cuma(?!rtesi)\w*"),
    (6, r"pazar(?!tesi)\w*"),
]
# Ünsüz yumuşaması: "6 aralığa", "3 ocağa" da ay adıdır
_SOFTENED_MONTHS = {"aralığ": "aralık", "ocağ": "ocak"}
_MONTH_RE = "|".join([*MONTHS_TR, *_SOFTENED_MONTHS])
_NEXT_WEEK_WORDS = r"(?:haftaya|gelecek hafta|önümüzdeki hafta|haftaya ait)"


@dataclass
class WhenMatch:
    scope: str
    day: date
    span: tuple[int, int]


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_when(norm: str, today: date) -> WhenMatch | None:
    # 0) "ayın 28'ine" / "ayın 28 inde" / "ayın 6'sı"
    m_ay = re.search(
        r"(?<!\w)ayın\s+(\d{1,2})\s*['’]?(?:i|ı|u|ü|si|sı|su|sü|ine|ına|una|üne|inde|ında|unda|ünde|ne|na)?(?!\w)",
        norm,
    )
    if m_ay:
        day_num = int(m_ay.group(1))
        d = _safe_date(today.year, today.month, day_num)
        if d:
            if d < today:
                next_m = add_months(today, 1)
                d = _safe_date(next_m.year, next_m.month, day_num) or d
            return WhenMatch("day", d, m_ay.span())

    # 1) "12 aralık [2026]"
    m = re.search(rf"(?<!\d)(\d{{1,2}})\s*({_MONTH_RE})\w*(?:\s+(\d{{4}}))?", norm)
    if m:
        month = MONTHS_TR.index(_SOFTENED_MONTHS.get(m.group(2), m.group(2))) + 1
        year = int(m.group(3)) if m.group(3) else today.year
        d = _safe_date(year, month, int(m.group(1)))
        if d:
            if not m.group(3) and d < today:
                d = _safe_date(year + 1, month, int(m.group(1))) or d
            return WhenMatch("day", d, m.span())

    # 2) "12/12", "12/12/2026", "12.12.2026"
    m = re.search(
        r"(?<![\d.])(\d{1,2})(?:/(\d{1,2})(?:/(\d{2,4}))?|\.(\d{1,2})\.(\d{2,4}))(?![\d])", norm
    )
    if m:
        dd = int(m.group(1))
        mm = int(m.group(2) or m.group(4))
        yy_raw = m.group(3) or m.group(5)
        year = int(yy_raw) + (2000 if yy_raw and len(yy_raw) == 2 else 0) if yy_raw else today.year
        d = _safe_date(year, mm, dd)
        if d:
            if not yy_raw and d < today:
                d = _safe_date(year + 1, mm, dd) or d
            return WhenMatch("day", d, m.span())

    # 3) Hafta günü ("cuma", "haftaya salı")
    for idx, pattern in _WEEKDAY_PATTERNS:
        m = re.search(rf"(?:(?<!\w)({_NEXT_WEEK_WORDS})\s+)?(?<!\w){pattern}", norm)
        if m:
            if m.group(1):
                d = week_start(today) + timedelta(days=7 + idx)
            else:
                d = today + timedelta(days=(idx - today.weekday()) % 7)
            # "cuma günü" gibi kalıpta "günü" kelimesini de başlıktan çıkar
            end = m.end()
            tail = re.match(r"\s+(?:günü|gunu|gün)\b", norm[end:])
            if tail:
                end += tail.end()
            return WhenMatch("day", d, (m.start(), end))

    simple: list[tuple[str, str, int]] = [
        (r"(?<!\w)(?:yarından sonra|öbür gün|obur gün|ertesi gün)", "day", 2),
        (r"(?<!\w)yarın\w*", "day", 1),
        (r"(?<!\w)(?:bugün|bu gün)\w*", "day", 0),
    ]
    for pattern, scope, offset in simple:
        m = re.search(pattern, norm)
        if m:
            return WhenMatch(scope, today + timedelta(days=offset), m.span())

    m = re.search(r"(?<!\w)bu hafta\w*", norm)
    if m:
        return WhenMatch("week", week_start(today), m.span())
    m = re.search(rf"(?<!\w){_NEXT_WEEK_WORDS}", norm)
    if m:
        return WhenMatch("week", week_start(today) + timedelta(days=7), m.span())
    m = re.search(r"(?<!\w)bu ay\w*", norm)
    if m:
        return WhenMatch("month", month_start(today), m.span())
    m = re.search(r"(?<!\w)(?:gelecek ay|önümüzdeki ay|haftaya ay)\w*", norm)
    if m:
        return WhenMatch("month", add_months(month_start(today), 1), m.span())
    return None
