"""Yapılacaklar listesinin yerel JSON deposu (`data/planner/tasks.json`)."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from datetime import date, datetime
from typing import Any

from rag_assistant.core.safe_io import quarantine_corrupt_file
from rag_assistant.core.settings import settings
from rag_assistant.planner.dates import add_minutes_hhmm, anchor_for, extract_time_range, tr_lower
from rag_assistant.schemas.planner import EventColor

logger = logging.getLogger(__name__)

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


def infer_event_color(title: str) -> EventColor:
    for color, pattern in _COLOR_RULES:
        if pattern.search(title):
            return color
    return "sky"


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
