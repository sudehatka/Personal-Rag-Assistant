"""Planlayici dogal dil komutlari ve gorev deposu birim testleri."""

from __future__ import annotations

from datetime import date

import pytest

from rag_assistant.core.settings import settings
from rag_assistant.planner.tasks import build_view, handle_planner_message, parse_add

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
