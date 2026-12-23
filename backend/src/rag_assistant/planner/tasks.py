"""Yapılacaklar listesi: yerel JSON depolama, görünümler ve Türkçe doğal dil komutları.

Veriler yalnızca cihazdaki `./data/planner/tasks.json` dosyasında tutulur.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from rag_assistant.core.safe_io import quarantine_corrupt_file
from rag_assistant.core.settings import settings
from rag_assistant.schemas.planner import (
    CalendarRangeResponse,
    EventColor,
    PlannerGroup,
    PlannerTask,
    PlannerTasksResponse,
)

logger = logging.getLogger(__name__)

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


# ---------------------------------------------------------------------------
# Tarih yardımcıları
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Saat ayrıştırma ve renk çıkarımı (Google Calendar desteği)
# ---------------------------------------------------------------------------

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
_COLOR_RULES: list[tuple[EventColor, re.Pattern[str]]] = [
    (
        "rose",
        re.compile(
            r"sınav|final|vize|teslim|deadline|acil|ödev|quiz|sunum",
            re.IGNORECASE,
        ),
    ),
    (
        "emerald",
        re.compile(
            r"spor|gym|koşu|yüzme|pilates|yoga|yürüyüş|doktor|hastane|diş|randevu|sağlık",
            re.IGNORECASE,
        ),
    ),
    (
        "indigo",
        re.compile(
            r"ders|calculus|matematik|fizik|kimya|çalış|proje|rapor|toplantı|lab|staj|kod",
            re.IGNORECASE,
        ),
    ),
    (
        "amber",
        re.compile(
            r"doğum günü|buluş|kahve|yemek|arkadaş|sinema|konser|tatil|alışveriş|market",
            re.IGNORECASE,
        ),
    ),
]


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


def infer_event_color(title: str) -> EventColor:
    for color, pattern in _COLOR_RULES:
        if pattern.search(title):
            return color
    return "sky"


# ---------------------------------------------------------------------------
# Depolama
# ---------------------------------------------------------------------------


class TaskStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @property
    def _path(self):
        settings.ensure_directories()
        return settings.planner_data_dir / "tasks.json"

    @staticmethod
    def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
        item = dict(raw)
        title = str(item.get("title", "")).strip()
        start_time = item.get("start_time")
        end_time = item.get("end_time")

        # Eski görevlerde başlık içinde saat varsa ("saat 17:00 da") takvimde otomatik saat bloğuna yerleştir
        if start_time is None and "all_day" not in item and title:
            parsed_start, parsed_end, _ = extract_time_range(title)
            if parsed_start:
                start_time = parsed_start
                end_time = parsed_end

        all_day = item.get("all_day")
        if all_day is None:
            all_day = start_time is None
        if all_day:
            start_time = None
            end_time = None
        elif start_time and not end_time:
            end_time = add_minutes_hhmm(start_time, 60)

        color = item.get("color") or infer_event_color(title)
        if color not in ("indigo", "emerald", "amber", "rose", "sky", "violet"):
            color = "sky"

        item.setdefault("scope", "day")
        item.setdefault("done", False)
        item.setdefault("created_at", "")
        item["start_time"] = start_time
        item["end_time"] = end_time
        item["all_day"] = bool(all_day)
        item["color"] = color
        item["notes"] = str(item.get("notes") or "")
        return item

    def _read(self) -> list[dict[str, Any]]:
        path = self._path
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Boş liste dönüp sonraki yazmada dosyayı ezmek tüm görevleri silerdi: önce yedekle.
            logger.exception("Görev dosyası okunamadı: %s", path)
            quarantine_corrupt_file(path)
            return []
        if not isinstance(data, list):
            logger.error("Görev dosyası beklenen formatta değil (liste değil): %s", path)
            quarantine_corrupt_file(path)
            return []
        return [self._normalize(item) for item in data if isinstance(item, dict)]

    def _write(self, items: list[dict[str, Any]]) -> None:
        path = self._path
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read()

    def add(
        self,
        title: str,
        scope: str,
        when: date,
        *,
        start_time: str | None = None,
        end_time: str | None = None,
        all_day: bool | None = None,
        color: EventColor | None = None,
        notes: str = "",
    ) -> tuple[dict[str, Any], bool]:
        anchor = anchor_for(scope, when).isoformat()
        norm_title = tr_lower(title).strip()
        is_all_day = (start_time is None) if all_day is None else bool(all_day)
        if is_all_day:
            start_time = None
            end_time = None
        elif start_time and not end_time:
            end_time = add_minutes_hhmm(start_time, 60)

        with self._lock:
            items = self._read()
            for item in items:
                if (
                    not item.get("done")
                    and item.get("scope") == scope
                    and item.get("date") == anchor
                    and item.get("start_time") == start_time
                    and tr_lower(item.get("title", "")).strip() == norm_title
                ):
                    return item, False
            task = self._normalize(
                {
                    "id": uuid.uuid4().hex[:12],
                    "title": title.strip(),
                    "scope": scope,
                    "date": anchor,
                    "start_time": start_time,
                    "end_time": end_time,
                    "all_day": is_all_day,
                    "color": color or infer_event_color(title),
                    "notes": notes.strip(),
                    "done": False,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                }
            )
            items.append(task)
            self._write(items)
            return task, True

    def update(self, task_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            items = self._read()
            for idx, item in enumerate(items):
                if item.get("id") != task_id:
                    continue
                if fields.get("title") is not None:
                    item["title"] = str(fields["title"]).strip()
                if fields.get("done") is not None:
                    item["done"] = bool(fields["done"])
                if fields.get("color") is not None:
                    item["color"] = fields["color"]
                if fields.get("notes") is not None:
                    item["notes"] = str(fields["notes"]).strip()

                if "all_day" in fields and fields["all_day"] is not None:
                    item["all_day"] = bool(fields["all_day"])
                    if item["all_day"]:
                        item["start_time"] = None
                        item["end_time"] = None

                if "start_time" in fields and fields["start_time"] is not None:
                    item["start_time"] = fields["start_time"] or None
                    if item["start_time"]:
                        item["all_day"] = False
                if "end_time" in fields and fields["end_time"] is not None:
                    item["end_time"] = fields["end_time"] or None

                if item.get("start_time") and not item.get("end_time"):
                    item["end_time"] = add_minutes_hhmm(item["start_time"], 60)

                new_scope = fields.get("scope") or item["scope"]
                new_date = fields.get("date")
                if fields.get("scope") or new_date:
                    base = (
                        date.fromisoformat(new_date)
                        if new_date
                        else date.fromisoformat(item["date"])
                    )
                    item["scope"] = new_scope
                    item["date"] = anchor_for(new_scope, base).isoformat()

                items[idx] = self._normalize(item)
                self._write(items)
                return items[idx]
        return None

    def delete(self, task_id: str) -> bool:
        with self._lock:
            items = self._read()
            kept = [i for i in items if i.get("id") != task_id]
            if len(kept) == len(items):
                return False
            self._write(kept)
            return True


_store = TaskStore()


def get_store() -> TaskStore:
    return _store


# ---------------------------------------------------------------------------
# Görünümler (panel ve sohbet aynı mantığı kullanır)
# ---------------------------------------------------------------------------


def _sorted(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        tasks,
        key=lambda t: (
            bool(t.get("done")),
            t.get("date", ""),
            0 if t.get("all_day", True) else 1,
            t.get("start_time") or "99:99",
            t.get("created_at", ""),
        ),
    )


def list_calendar_range(start_day: date, end_day: date) -> CalendarRangeResponse:
    """Belirli tarih aralığındaki tüm etkinlik ve görevleri takvim sırasıyla döner."""
    s_iso = start_day.isoformat()
    e_iso = end_day.isoformat()
    matched = [t for t in get_store().all() if s_iso <= str(t.get("date", "")) <= e_iso]
    matched.sort(
        key=lambda t: (
            t.get("date", ""),
            0 if t.get("all_day", True) else 1,
            t.get("start_time") or "99:99",
            t.get("created_at", ""),
        )
    )
    return CalendarRangeResponse(
        start=s_iso,
        end=e_iso,
        events=[PlannerTask(**t) for t in matched],
    )


def _group(key: str, label: str, tasks: list[dict[str, Any]]) -> PlannerGroup | None:
    if not tasks:
        return None
    return PlannerGroup(
        key=key,
        label=label,
        tasks=[PlannerTask(**t) for t in _sorted(tasks)],
    )


def build_view(view: str, today: date, target: date | None = None) -> PlannerTasksResponse:
    items = get_store().all()
    day_tasks = [t for t in items if t["scope"] == "day"]
    week_tasks = [t for t in items if t["scope"] == "week"]
    month_tasks = [t for t in items if t["scope"] == "month"]

    groups: list[PlannerGroup | None] = []
    label = ""

    if view in ("today", "tomorrow", "date"):
        day = (
            today
            if view == "today"
            else today + timedelta(days=1)
            if view == "tomorrow"
            else (target or today)
        )
        iso = day.isoformat()
        label = format_day(day, today)
        if view == "today":
            overdue = [t for t in day_tasks if t["date"] < iso and not t["done"]]
            groups.append(_group("overdue", "Geciken", overdue))
        groups.append(
            _group(
                "day",
                "Bugün" if view == "today" else format_day(day, today),
                [t for t in day_tasks if t["date"] == iso],
            )
        )
        if view == "today":
            groups.append(
                _group(
                    "week_goals",
                    "Bu haftanın hedefleri",
                    [t for t in week_tasks if t["date"] == week_start(today).isoformat()],
                )
            )
            groups.append(
                _group(
                    "month_goals",
                    "Bu ayın hedefleri",
                    [t for t in month_tasks if t["date"] == month_start(today).isoformat()],
                )
            )

    elif view in ("week", "nextweek"):
        start = week_start(today) + timedelta(days=7 if view == "nextweek" else 0)
        end = start + timedelta(days=6)
        label = describe_target("week", start, today)
        groups.append(
            _group(
                "week_goals",
                "Haftalık hedefler",
                [t for t in week_tasks if t["date"] == start.isoformat()],
            )
        )
        for offset in range(7):
            day = start + timedelta(days=offset)
            groups.append(
                _group(
                    day.isoformat(),
                    format_day(day, today),
                    [t for t in day_tasks if t["date"] == day.isoformat()],
                )
            )
        _ = end

    elif view in ("month", "nextmonth"):
        start = add_months(month_start(today), 1 if view == "nextmonth" else 0)
        next_start = add_months(start, 1)
        label = f"{MONTH_LABELS[start.month - 1]} {start.year}"
        groups.append(
            _group(
                "month_goals",
                "Aylık hedefler",
                [t for t in month_tasks if t["date"] == start.isoformat()],
            )
        )
        groups.append(
            _group(
                "week_goals",
                "Haftalık hedefler",
                [t for t in week_tasks if start.isoformat() <= t["date"] < next_start.isoformat()],
            )
        )
        day_iso_start, day_iso_end = start.isoformat(), next_start.isoformat()
        by_day: dict[str, list[dict[str, Any]]] = {}
        for t in day_tasks:
            if day_iso_start <= t["date"] < day_iso_end:
                by_day.setdefault(t["date"], []).append(t)
        for iso in sorted(by_day):
            groups.append(_group(iso, format_day(date.fromisoformat(iso), today), by_day[iso]))

    else:  # all
        label = "Tümü"
        groups.append(_group("pending", "Bekleyenler", [t for t in items if not t["done"]]))

    final = [g for g in groups if g]
    total = sum(len(g.tasks) for g in final)
    pending = sum(1 for g in final for t in g.tasks if not t.done)
    return PlannerTasksResponse(
        view=view, label=label, groups=final, pending_count=pending, total_count=total
    )


def format_view_markdown(resp: PlannerTasksResponse, title: str) -> str:
    if resp.total_count == 0:
        return (
            f"**{title}** · {resp.label}\n\n"
            "Bu dönem için kayıtlı bir yapılacak yok. 🎉\n\n"
            "Eklemek için örneğin _“yarın saat 15:00’te doktora gitmem lazım”_ yazabilirsin."
        )
    lines = [f"**{title}** · {resp.label}", ""]
    for group in resp.groups:
        lines.append(f"**{group.label}**")
        lines.append("")
        for t in group.tasks:
            mark = "✅" if t.done else ("⏳" if group.key == "overdue" else "⬜")
            time_badge = (
                f"`{t.start_time}–{t.end_time}` "
                if t.start_time and t.end_time
                else (f"`{t.start_time}` " if t.start_time else "")
            )
            text = f"~~{t.title}~~" if t.done else t.title
            lines.append(f"- {mark} {time_badge}{text}")
        lines.append("")
    summary = f"{resp.pending_count} bekleyen" if resp.pending_count else "Hepsi tamamlandı 🎉"
    lines.append(f"_{summary}_")
    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# Doğal dil: tarih çözümleme
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Doğal dil: komut tespiti
# ---------------------------------------------------------------------------

_LIST_SUBJECT = re.compile(
    r"yapılacak|yapacağım|yapacaklarım|görevlerim|planım|programım|takvim\w*|etkinlik\w*|listem|işlerim|ajandam|yapmam gereken|yapmam lazım"
)
_LIST_QUERY = re.compile(
    r"(?<!\w)ne(?!\w)|neler|nedir|listele|göster|çıkar|söyle|sırala|var mı|\?|oku|say"
)
_NE_VAR = re.compile(r"(?<!\w)(?:ne|neler)\s+var")
_NE_YAPACAGIM = re.compile(
    r"(?<!\w)(?:ne|neler)\s+(?:yapaca[ğg][ıi]m|yapmam|yapmal[ıi]y[ıi]m|yapaca[ğg][ıi]z)"
)
_EXPLICIT_ADD = re.compile(
    r"(?<!\w)(?:ekle(?!n|me(?!ni|m))\w*|not al\w*|not et\w*|kaydet\w*|listeye al\w*|hatırlat\w*|unutma\w*)"
)
_IMPLICIT_ADD = re.compile(
    r"\w+(?:acağım|eceğim|acağız|eceğiz)|\w+m[ae]m\s+(?:lazım|gerek\w*)|\w+mal[ıi]y[ıi]m|\w+meliyim|\w+(?:ım|im|um|üm|m)\s+var\s*$"
)
_COMPLETE = re.compile(
    r"^(.*?)\s*(?:görevini|işini|işi)?\s*(?:yaptım|bitirdim|tamamladım|hallettim)(?!\w)"
)
_WEATHER = re.compile(
    r"hava\s+(?:durumu|nasıl|kaç derece|nasıl olacak|ne olacak|tahmin\w*|rapor\w*)"
    r"|(?:haftalık|7\s*günlük|saatlik|yarınki|bugünkü)\s+hava"
    r"|(?:yağmur|kar)\s+yağacak\s+mı|şemsiye\s+alayım\s+mı"
    r"|dışarısı\s+kaç\s+derece|kaç\s+derece(?:\s+olacak)?"
    r"|gün\s*(?:doğumu|batımı)\s+kaçta|uv\s+indeksi"
    r"|(?<!\w)(?:kar|yağmur|dolu)\s+(?:yağışı|yağar|yağıyor|yağacak|var|bekleniyor)|yağış\s+(?:var|bekleniyor|olacak)"
    r"|(?<!\w)hava\s+(?:kaç|soğuk|sıcak|yağmurlu|karlı)"
)
_EDIT = re.compile(r"(?<!\w)(?:düzelt|değiştir|güncelle|ertele|taşı)\w*")
_DELETE = re.compile(
    r"(?<!\w)(?:sil|kaldır|çıkar|iptal\s+et)(?:er\s+misin|ir\s+misin|in|iver)?\s*[.!?]*$"
)
_QUESTION = re.compile(r"\?|(?<!\w)(?:m[ıiuü]|ne|neler|nedir|hangi|kim|kaç|nerede|nasıl)(?!\w)")
_INFO_QUESTION = re.compile(
    r"(?<!\w)(?:nere\w*|nas[ıi]l|neden|niye|nedir|hangi\w*|kim\w*|kaç)(?!\w)"
)
_POLITE_REQUEST = re.compile(r"m[ıi]s[ıi]n|musun|müsün")
_NOT_PLANNER = re.compile(
    r"e-?posta|(?<!\w)mail|gmail|outlook|drive|masaüstü|belge|dosya|rapor(?:u|da|um)|pdf|metn|cevab"
)

_PERIOD_WORDS = re.compile(
    r"bugün|bu gün|yarın|bu hafta|haftaya|gelecek hafta|önümüzdeki hafta|bu ay|gelecek ay|önümüzdeki ay"
)


@dataclass
class PlannerReply:
    answer: str
    updated: bool = False
    kind: str = "planner"


def _detect_view(norm: str) -> str:
    if re.search(r"(?<!\w)yarın", norm):
        return "tomorrow"
    if re.search(r"gelecek hafta|önümüzdeki hafta|haftaya", norm):
        return "nextweek"
    if re.search(r"bu hafta|haftalık|hafta", norm):
        return "week"
    if re.search(r"gelecek ay|önümüzdeki ay", norm):
        return "nextmonth"
    if re.search(r"bu ay|aylık|(?<!\w)ay(?!\w)", norm):
        return "month"
    when = parse_when(norm, date.today())
    if when and when.scope == "day" and when.day != date.today():
        return "date"
    return "today"


_VIEW_TITLES = {
    "today": "Bugünün yapılacakları",
    "tomorrow": "Yarının yapılacakları",
    "week": "Bu haftanın planı",
    "nextweek": "Gelecek haftanın planı",
    "month": "Bu ayın planı",
    "nextmonth": "Gelecek ayın planı",
    "date": "Yapılacaklar",
}


def _is_list_intent(norm: str) -> bool:
    if re.search(r"(?:akademik|sınav)\s+takvim|takvim\w*\s+göre", norm):
        return False  # kişisel takvim değil, belgede aranacak bir takvim
    if _NE_YAPACAGIM.search(norm):
        return True
    if _NE_VAR.search(norm) and _PERIOD_WORDS.search(norm):
        return True
    return bool(
        _LIST_SUBJECT.search(norm) and _LIST_QUERY.search(norm) and not _EXPLICIT_ADD.search(norm)
    )


_NOISE_RE = re.compile(
    r"(?:diye|olarak)?\s*(?<!\w)(?:bir\s+)?not(?:u|umu)?(?=\s+(?:ekle|al|düş|et|yaz))|(?<!\w)olarak(?!\w)|(?<!\w)diye(?:\s+not)?(?!\w)|"
    r"(?<!\w)takv\w*|yapılacaklar?\s+listem\w*|yapılacaklara|yapılacaklar\s+listesine|yapılacak\s+listesine|"
    r"görev\s+olarak|etkinlik\s+olarak|takvim\w*|listeme|listeye|"
    r"(?<!\w)(?:tarihine|tarihinde|tarihli|gününe|gününde|saatine|saatinde|için)(?!\w)|"
    r"(?<!\w)ekle\w*|ekler misin|ekleyebilir misin|not al\w*|not et\w*|kaydet\w*|hatırlat\w*|"
    r"unutma\w*|lütfen|(?<!\w)bana(?!\w)|(?<!\w)bunu(?!\w)|(?<!\w)şunu(?!\w)|(?<!\w)ki(?!\w)"
)


def _infinitive(stem: str, back: bool) -> str:
    stem = {"gid": "git", "ed": "et"}.get(stem, stem)
    if len(stem) > 2 and stem.endswith("y") and stem[-2] in "aeıioöuü":
        stem = stem[:-1]
    return stem + ("mak" if back else "mek")


def extract_title(norm: str) -> str:
    text = norm
    text = re.sub(
        r"(\w+?)(acağım|eceğim|acağız|eceğiz)",
        lambda m: _infinitive(m.group(1), m.group(2).startswith("a")),
        text,
    )
    text = re.sub(
        r"(\w+?)m([ae])m\s+(?:lazım|gerek\w*)",
        lambda m: _infinitive(m.group(1), m.group(2) == "a"),
        text,
    )
    text = re.sub(
        r"(\w+?)(?:malıyım|meliyim)",
        lambda m: _infinitive(m.group(1), "malıyım" in m.group(0)),
        text,
    )
    text = re.sub(r"\s+var\s*$", "", text)
    text = _NOISE_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" \t:;,.-–—!?\"'`")
    text = re.sub(r"^(?:ve|ile|için)\s+", "", text).strip(" :;,.-")
    return tr_capitalize(text)


def parse_add_with_time(
    raw: str, today: date, default_scope: str = "day", default_day: date | None = None
) -> tuple[str, str, date, bool, str | None, str | None]:
    """(başlık, kapsam, tarih, tarih_bulundu, start_time, end_time) döner."""
    norm = tr_lower(raw).strip()
    start_time, end_time, without_time = extract_time_range(norm)
    when = parse_when(without_time, today)
    if when:
        scope, day = when.scope, when.day
        without = (without_time[: when.span[0]] + " " + without_time[when.span[1] :]).strip()
    else:
        scope, day = default_scope, default_day or today
        without = without_time
    title = extract_title(without)
    return title, scope, day, bool(when), start_time, end_time


def parse_add(
    raw: str, today: date, default_scope: str = "day", default_day: date | None = None
) -> tuple[str, str, date, bool]:
    """(başlık, kapsam, tarih, tarih_ifadesi_bulundu) döner."""
    title, scope, day, found, _, _ = parse_add_with_time(raw, today, default_scope, default_day)
    return title, scope, day, found


def _significant_tokens(text: str) -> list[str]:
    return [w[:4] for w in re.findall(r"\w+", tr_lower(text)) if len(w) >= 4]


def _try_complete(raw: str) -> PlannerReply | None:
    norm = tr_lower(raw).strip()
    m = _COMPLETE.match(norm)
    if not m or not m.group(1).strip():
        return None
    spoken = set(_significant_tokens(m.group(1)))
    if not spoken:
        return None

    best: tuple[float, dict[str, Any]] | None = None
    for task in get_store().all():
        if task["done"]:
            continue
        tokens = _significant_tokens(task["title"])
        if not tokens:
            continue
        score = sum(1 for tok in tokens if tok in spoken) / len(tokens)
        if score >= 0.5 and (best is None or score > best[0]):
            best = (score, task)
    if not best:
        return None

    updated = get_store().update(best[1]["id"], done=True)
    if not updated:
        return None
    return PlannerReply(
        f"Harika! ✅ **{updated['title']}** tamamlandı olarak işaretlendi.", updated=True
    )


def _tasks_mentioned(norm: str, today: date) -> tuple[list[dict[str, Any]], WhenMatch | None]:
    """Mesajda tarihi veya adı geçen bekleyen kayıtları bulur."""
    _, _, without_time = extract_time_range(norm)
    when = parse_when(without_time, today)
    rest = without_time
    pool = [t for t in get_store().all() if not t["done"]]
    if when:
        rest = without_time[: when.span[0]] + " " + without_time[when.span[1] :]
        on_day = [
            t
            for t in pool
            if t["scope"] == when.scope
            and t["date"] == anchor_for(when.scope, when.day).isoformat()
        ]
        pool = on_day or pool
    spoken = set(_significant_tokens(rest))
    scored = []
    for task in pool:
        tokens = _significant_tokens(task["title"])
        score = sum(tok in spoken for tok in tokens) / len(tokens) if tokens else 0.0
        scored.append((score, task))
    best = max((s for s, _ in scored), default=0.0)
    if best >= 0.5:
        return [t for s, t in scored if s == best], when
    return (
        pool if when and len(pool) == 1 and pool[0]["date"] == when.day.isoformat() else []
    ), when


def _describe(task: dict[str, Any], today: date) -> str:
    when_text = describe_target(task["scope"], date.fromisoformat(task["date"]), today)
    clock = f" · 🕒 {task['start_time']}–{task['end_time']}" if task.get("start_time") else ""
    return f"📅 {when_text}{clock}"


def _ask_which(tasks: list[dict[str, Any]], today: date) -> PlannerReply:
    lines = [f"- **{t['title']}** · {_describe(t, today)}" for t in tasks[:8]]
    return PlannerReply(
        "Birden fazla kayıt buldum, hangisini kastettiğini tarihiyle yazar mısın?\n\n"
        + "\n".join(lines)
    )


def _try_edit_or_delete(text: str, today: date) -> PlannerReply | None:
    """ "6 aralıktaki notu X olarak düzelt" ve "X'i takvimden sil" komutları."""
    norm = tr_lower(text)
    deleting = bool(_DELETE.search(norm))
    if (not deleting and not _EDIT.search(norm)) or _NOT_PLANNER.search(norm):
        return None
    matches, when = _tasks_mentioned(norm, today)
    mentions_calendar = bool(re.search(r"takvim|etkinlik|görev|plan|(?<!\w)not", norm))
    if not matches:
        if when or mentions_calendar:
            return PlannerReply(
                "Takviminde buna uyan bir kayıt bulamadım, hiçbir şeyi değiştirmedim."
            )
        return None
    # Aynı kayıt birden çok kez eklenmişse (başlık ve gün aynı) tek kayıt say
    distinct = {(tr_lower(t["title"]), t["date"], t["start_time"]) for t in matches}
    if len(distinct) > 1:
        return _ask_which(matches, today)

    if deleting:
        for task in matches:
            get_store().delete(task["id"])
        return PlannerReply(
            f"🗑️ Takvimden silindi: **{matches[0]['title']}**\n\n{_describe(matches[0], today)}",
            updated=True,
        )

    task = matches[0]
    fields: dict[str, Any] = {}
    start_time, end_time, without_time = extract_time_range(norm)
    if start_time:
        fields.update(start_time=start_time, end_time=end_time)
    found = parse_when(without_time, today)
    rest = without_time
    if found:
        rest = without_time[: found.span[0]] + " " + without_time[found.span[1] :]
        new_day = anchor_for(found.scope, found.day).isoformat()
        if new_day != task["date"]:
            fields.update(date=new_day, scope=found.scope)
    renamed = re.search(
        r"^(?:\W|(?:taki|teki|daki|deki|ki)(?!\w)|\w*(?:not|kay[ıi]t|kayd|etkinli|görev)\w*)*(.+?)\s+(?:olarak|diye)\s+\w*\s*(?:düzelt|değiştir|güncelle)",
        rest,
    )
    if renamed and not fields:
        title = extract_title(renamed.group(1))
        if title:
            fields["title"] = title
    if not fields:
        return PlannerReply(
            f"**{task['title']}** kaydını buldum ama neyi değiştireceğimi anlayamadım. "
            "Örneğin: _“6 aralıktaki notu çamaşır günü olarak düzelt”_"
        )
    updated = get_store().update(task["id"], **fields)
    if not updated:
        return None
    return PlannerReply(
        f"✏️ Takvim kaydı güncellendi: **{updated['title']}**\n\n{_describe(updated, today)}",
        updated=True,
    )


def handle_planner_message(raw: str, today: date | None = None) -> PlannerReply | None:
    """Mesaj bir planlayıcı komutuysa yanıtı döner; değilse None (normal RAG sohbetine devam)."""
    text = (raw or "").strip()
    if not text or len(text) > 400:
        return None
    today = today or date.today()
    norm = tr_lower(text)

    if _WEATHER.search(norm) and not _NOT_PLANNER.search(norm):
        from rag_assistant.planner.weather import weather_chat_summary

        try:
            return PlannerReply(weather_chat_summary(query=text), kind="weather")
        except Exception:
            return PlannerReply(
                "Hava durumuna şu an ulaşamadım. İnternet bağlantını kontrol edip tekrar dener misin?",
                kind="weather",
            )

    if _is_list_intent(norm):
        view = _detect_view(norm)
        target = None
        if view == "date":
            when = parse_when(norm, today)
            target = when.day if when else today
        resp = build_view(view, today, target)
        return PlannerReply(format_view_markdown(resp, _VIEW_TITLES[view]))

    complete = _try_complete(text)
    if complete:
        return complete

    changed = _try_edit_or_delete(text, today)
    if changed:
        return changed

    explicit = bool(_EXPLICIT_ADD.search(norm))
    if explicit and _INFO_QUESTION.search(norm) and not _POLITE_REQUEST.search(norm):
        explicit = False  # "listeye eleman nasıl eklenir" bir bilgi sorusudur, komut değildir
    implicit = bool(_IMPLICIT_ADD.search(norm)) and "?" not in norm
    if implicit and not explicit and not _PERIOD_WORDS.search(norm) and not parse_when(norm, today):
        # Tarih belirtilmeyen "…yapacağım" cümleleri belge sorusu olabilir; yalnızca açıkça kısa ifadeleri al
        implicit = len(norm.split()) <= 8

    # "bugüne kahvaltı yap saat 12:00 de": gün ve saat verilen kısa buyruk da bir ekleme komutudur
    if not explicit and not implicit and len(norm.split()) <= 10 and not _QUESTION.search(norm):
        clock, _, without_clock = extract_time_range(norm)
        implicit = bool(clock and parse_when(without_clock, today)) and not _NOT_PLANNER.search(
            norm
        )

    if explicit or implicit:
        title, scope, day, _, start_time, end_time = parse_add_with_time(text, today)
        if not title:
            return PlannerReply(
                "Neyi eklemem gerektiğini anlayamadım. Örneğin: _“yarın 15:00-16:00 doktora gitmem lazım”_ yazabilirsin."
            )
        task, created = get_store().add(
            title,
            scope,
            day,
            start_time=start_time,
            end_time=end_time,
            all_day=start_time is None,
        )
        when_text = describe_target(scope, day, today)
        time_part = (
            f" · 🕒 {task['start_time']}–{task['end_time']}" if task.get("start_time") else ""
        )
        if created:
            return PlannerReply(
                f"🗓️ Takvime eklendi: **{task['title']}**\n\n📅 {when_text}{time_part}",
                updated=True,
            )
        return PlannerReply(
            f"**{task['title']}** zaten takviminde var.\n\n📅 {when_text}{time_part}"
        )

    return None
