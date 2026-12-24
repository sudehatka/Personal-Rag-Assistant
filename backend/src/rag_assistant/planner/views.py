"""Planlayıcı görünümleri: günlük, haftalık ve aylık listeler; panel ve sohbet aynı mantığı kullanır."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from rag_assistant.planner.dates import (
    MONTH_LABELS,
    add_months,
    describe_target,
    format_day,
    month_start,
    week_start,
)
from rag_assistant.planner.store import get_store
from rag_assistant.schemas.planner import (
    CalendarRangeResponse,
    PlannerGroup,
    PlannerTask,
    PlannerTasksResponse,
)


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
