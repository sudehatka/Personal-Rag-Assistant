"""Bozuk JSON depolarında veri kaybı yaşanmadığını doğrulayan testler."""

from __future__ import annotations

import pytest

from rag_assistant.core.chat_store import ChatHistoryStore
from rag_assistant.core.safe_io import quarantine_corrupt_file
from rag_assistant.core.settings import Settings, settings
from rag_assistant.planner.tasks import TaskStore


def test_corrupt_chat_file_is_backed_up_before_being_overwritten(temp_settings: Settings) -> None:
    store = ChatHistoryStore(temp_settings)
    path = temp_settings.chats_storage_path
    path.write_text('[{"id": "eski", "title": "Önemli sohbet"', encoding="utf-8")  # yarım JSON

    store.upsert_session({"id": "yeni", "title": "Yeni"})

    backups = list(path.parent.glob("chats.json.corrupt-*"))
    assert len(backups) == 1
    assert "Önemli sohbet" in backups[0].read_text(encoding="utf-8")
    assert [s["id"] for s in store.list_sessions()] == ["yeni"]


def test_corrupt_tasks_file_is_backed_up(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    settings.ensure_directories()
    path = settings.planner_data_dir / "tasks.json"
    path.write_text("{bozuk", encoding="utf-8")

    assert TaskStore().all() == []

    assert len(list(path.parent.glob("tasks.json.corrupt-*"))) == 1


def test_quarantine_does_not_create_duplicate_backups(tmp_path) -> None:
    path = tmp_path / "chats.json"
    path.write_text("bozuk", encoding="utf-8")

    first = quarantine_corrupt_file(path)
    second = quarantine_corrupt_file(path)

    assert first == second
    assert len(list(tmp_path.glob("chats.json.corrupt-*"))) == 1


def test_valid_file_is_not_backed_up(temp_settings: Settings) -> None:
    store = ChatHistoryStore(temp_settings)
    store.upsert_session({"id": "a", "title": "A"})

    assert [s["id"] for s in store.list_sessions()] == ["a"]
    assert not list(temp_settings.chats_storage_path.parent.glob("*.corrupt-*"))
