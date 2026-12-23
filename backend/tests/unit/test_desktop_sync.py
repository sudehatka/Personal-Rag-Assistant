"""Masaüstü taraması: ekleme, değişme, silinme ve okunamayan dosya davranışı."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from rag_assistant.connectors import desktop
from rag_assistant.core.settings import Settings


class _FakeManager:
    def __init__(self) -> None:
        self.sources: dict[str, dict[str, Any]] = {}

    def has_content_hash(self, content_hash: str) -> bool:
        return content_hash in self.sources

    def add_documents(self, documents: list[Any]) -> tuple[bool, int]:
        meta = documents[0].metadata
        self.sources[meta["content_hash"]] = dict(meta)
        return True, len(documents)

    def update_source_metadata(self, content_hash: str, fields: dict[str, Any]) -> int:
        self.sources[content_hash].update(fields)
        return 1

    def get_source_content(self, content_hash: str) -> dict[str, Any] | None:
        return self.sources.get(content_hash)

    def delete_by_content_hash(self, content_hash: str) -> int:
        return 1 if self.sources.pop(content_hash, None) else 0

    def get_existing_metadata_values(self, source_type: str, key: str) -> set[str]:
        return {s[key] for s in self.sources.values() if s["source_type"] == source_type}

    def names(self) -> list[str]:
        return sorted(s["filename"] for s in self.sources.values())


@pytest.fixture()
def setup(temp_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    folder = tmp_path / "masaustu"
    folder.mkdir()
    manager = _FakeManager()
    monkeypatch.setattr(desktop, "get_vector_store_manager", lambda: manager)
    monkeypatch.setattr(desktop, "detect_default_desktop_path", lambda: folder)
    return desktop.DesktopWatcherService(temp_settings), folder, manager


def test_new_file_is_indexed_with_its_full_path(setup) -> None:
    service, folder, manager = setup
    (folder / "not.txt").write_text("Yarın toplantı var", encoding="utf-8")

    assert service.sync_now()["indexed_count"] == 1
    assert [s["file_path"] for s in manager.sources.values()] == [str(folder / "not.txt")]


def test_deleted_and_changed_files_leave_no_old_entry(setup) -> None:
    service, folder, manager = setup
    (folder / "a.txt").write_text("birinci sürüm", encoding="utf-8")
    (folder / "b.txt").write_text("silinecek", encoding="utf-8")
    service.sync_now()

    (folder / "a.txt").write_text("ikinci sürüm daha uzun", encoding="utf-8")
    (folder / "b.txt").unlink()
    service.sync_now()

    assert manager.names() == ["a.txt"]


def test_entries_of_other_sources_are_never_removed(setup) -> None:
    service, folder, manager = setup
    manager.sources["mail"] = {
        "content_hash": "mail",
        "source_type": "gmail",
        "filename": "Fatura",
    }
    (folder / "a.txt").write_text("içerik", encoding="utf-8")
    service.sync_now()

    assert "mail" in manager.sources


def test_nothing_is_removed_when_the_folder_is_unreachable(setup) -> None:
    service, folder, manager = setup
    (folder / "a.txt").write_text("içerik", encoding="utf-8")
    service.sync_now()
    folder.rename(folder.with_name("tasindi"))
    service.sync_now()

    assert manager.names() == ["a.txt"]


def test_file_without_text_is_skipped_once(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    service, folder, _ = setup
    (folder / "bos.txt").write_text("   ", encoding="utf-8")
    assert service.sync_now()["skipped_count"] == 1

    monkeypatch.setattr(
        service._connector, "load", lambda **_: pytest.fail("aynı dosya yeniden okunmamalı")
    )
    assert service.sync_now()["skipped_count"] == 1
