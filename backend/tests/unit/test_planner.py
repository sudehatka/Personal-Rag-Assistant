"""Planlayıcı doğal dil komutları ve görev deposu birim testleri."""

from __future__ import annotations

from datetime import date

import pytest

from rag_assistant.core.settings import settings
from rag_assistant.planner.commands import (
    handle_planner_message,
    parse_add,
    parse_add_with_time,
)
from rag_assistant.planner.dates import extract_time_range
from rag_assistant.planner.store import get_store
from rag_assistant.planner.views import build_view, list_calendar_range

TODAY = date(2026, 12, 5)


def test_parse_add_dates() -> None:
    title, scope, day, found = parse_add("yarın saat 15:00'te doktora gitmem lazım", TODAY)
    assert found is True
    assert scope == "day"
    assert day == date(2026, 12, 6)
    assert "doktora" in title.lower()

    _, w_scope, _, w_found = parse_add("bu hafta tez özetini bitireceğim", TODAY)
    assert w_found is True
    assert w_scope == "week"

    _, m_scope, _, m_found = parse_add("bu ay faturaları öde ekle", TODAY)
    assert m_found is True
    assert m_scope == "month"


def test_planner_add_list_complete_cycle(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    settings.ensure_directories()

    r_add = handle_planner_message("bugün ödevi bitireceğim", TODAY)
    assert r_add is not None and r_add.updated is True

    r_list = handle_planner_message("bugün ne yapacağım", TODAY)
    assert r_list is not None
    assert "ödevi" in r_list.answer.lower()

    r_done = handle_planner_message("ödevi bitirdim", TODAY)
    assert r_done is not None and r_done.updated is True

    view = build_view("today", TODAY)
    assert view.pending_count == 0
    assert view.total_count == 1


def test_extract_time_range_and_parse_add_with_time() -> None:
    s1, e1, rest1 = extract_time_range("yarın 17:00-18:30 spora gideceğim")
    assert s1 == "17:00"
    assert e1 == "18:30"
    assert "spora" in rest1

    s2, e2, _ = extract_time_range("saat 20:00 da calculus çalışacağım")
    assert s2 == "20:00"
    assert e2 == "21:00"

    title, scope, day, found, st, et = parse_add_with_time(
        "yarın 14:30-16:00 calculus çalışacağım", TODAY
    )
    assert found is True
    assert scope == "day"
    assert day == date(2026, 12, 6)
    assert st == "14:30"
    assert et == "16:00"
    assert "calculus" in title.lower()


def test_calendar_range_and_legacy_time_normalization(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    settings.ensure_directories()

    # Eski formatlı (all_day/start_time olmayan) görevlerin başlığından saat otomatik ayrışmalı
    legacy_path = settings.planner_data_dir / "tasks.json"
    legacy_path.write_text(
        '[{"id":"old1","title":"Spora gitmek saat 17:00 da","scope":"day","date":"2026-12-06","done":false}]',
        encoding="utf-8",
    )

    store = get_store()
    store.add(
        "Final sınavı",
        "day",
        date(2026, 12, 10),
        all_day=True,
        color="rose",
        notes="Amfi B1",
    )

    cal = list_calendar_range(date(2026, 12, 1), date(2026, 12, 31))
    assert len(cal.events) == 2

    gym = cal.events[0]
    assert gym.id == "old1"
    assert gym.all_day is False
    assert gym.start_time == "17:00"
    assert gym.end_time == "18:00"
    assert gym.color == "emerald"

    exam = cal.events[1]
    assert exam.all_day is True
    assert exam.color == "rose"
    assert exam.notes == "Amfi B1"


def test_parse_add_with_time_strips_turkish_date_noise() -> None:
    title, scope, day, found, st, et = parse_add_with_time(
        "saat 20:00 6 aralık tarihine yazılım çalış ekle", TODAY
    )
    assert found is True
    assert scope == "day"
    assert day == date(2026, 12, 6)
    assert st == "20:00"
    assert et == "21:00"
    assert title == "Yazılım çalış"

    t2, _, d2, f2, _, _ = parse_add_with_time("ayın 28 ine finaller başlıyor ekle", TODAY)
    assert f2 is True
    assert d2 == date(2026, 12, 28)
    assert t2 == "Finaller başlıyor"
