"""Masaüstü taraması: ekleme, değişme, silinme ve okunamayan dosya davranışı."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.documents import Document
from watchfiles import Change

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

    def get_documents_filtered(self) -> list[Any]:
        return [Document(page_content="metin", metadata=dict(s)) for s in self.sources.values()]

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


def _apply(service, *changes) -> dict[Path, int]:
    retries: dict[Path, int] = {}
    service._apply_changes({(kind, str(path)) for kind, path in changes}, retries)
    return retries


def test_new_file_is_added_without_a_full_scan(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    service, folder, manager = setup
    monkeypatch.setattr(service, "sync_now", lambda **_: pytest.fail("tam tarama yapılmamalı"))
    events = service.subscribe()
    new = folder / "yeni.txt"
    new.write_text("yeni belge", encoding="utf-8")

    _apply(service, (Change.added, new))

    assert manager.names() == ["yeni.txt"]
    assert events.get_nowait()["type"] == "indexed"


def test_folder_dropped_on_the_desktop_is_read_and_removed_as_a_whole(setup) -> None:
    service, folder, manager = setup
    sub = folder / "ders" / "hafta1"
    sub.mkdir(parents=True)
    (sub / "konu.txt").write_text("ağaçlar", encoding="utf-8")
    _apply(service, (Change.added, folder / "ders"))
    assert manager.names() == ["konu.txt"]

    (sub / "konu.txt").unlink()
    sub.rmdir()
    (folder / "ders").rmdir()
    _apply(service, (Change.deleted, folder / "ders"))
    assert manager.names() == []


def test_moved_and_renamed_file_is_cited_with_its_new_path(setup) -> None:
    service, folder, manager = setup
    old = folder / "eski.txt"
    old.write_text("içerik", encoding="utf-8")
    service.sync_now()
    (folder / "arsiv").mkdir()
    new = old.rename(folder / "arsiv" / "yeni.txt")
    _apply(service, (Change.deleted, old), (Change.added, new))

    assert [(s["filename"], s["file_path"]) for s in manager.sources.values()] == [
        ("yeni.txt", str(new))
    ]


def test_deleting_one_copy_points_the_citation_to_the_other(setup) -> None:
    service, folder, manager = setup
    first, second = folder / "a.txt", folder / "b.txt"
    for path in (first, second):
        path.write_text("aynı içerik", encoding="utf-8")
        _apply(service, (Change.added, path))
    second.unlink()
    _apply(service, (Change.deleted, second))

    assert [s["file_path"] for s in manager.sources.values()] == [str(first)]


def test_file_that_cannot_be_read_yet_is_retried(setup, monkeypatch: pytest.MonkeyPatch) -> None:
    service, folder, manager = setup
    path = folder / "kilitli.txt"
    path.write_text("içerik", encoding="utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", lambda _: (_ for _ in ()).throw(PermissionError()))
        retries = _apply(service, (Change.added, path))
    assert path in retries

    service._retry_unread(retries)
    assert retries == {}
    assert manager.names() == ["kilitli.txt"]


def test_saved_folder_follows_the_desktop_when_it_moves(
    temp_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, new = tmp_path / "OneDrive" / "Masaüstü", tmp_path / "Desktop"
    new.mkdir()
    monkeypatch.setattr(desktop, "_known_desktop_paths", lambda: (old, new))
    monkeypatch.setattr(desktop, "detect_default_desktop_path", lambda: new)
    temp_settings.ensure_directories()
    temp_settings.desktop_config_path.write_text(
        json.dumps({"folders": [str(old)], "category": "genel"}), encoding="utf-8"
    )

    assert desktop.DesktopWatcherService(temp_settings).get_status()["folders"] == [str(new)]
    saved = json.loads(temp_settings.desktop_config_path.read_text(encoding="utf-8"))
    assert saved["folders"] == [str(new)]


@pytest.mark.parametrize("full_scan", [True, False])
def test_uploaded_copy_does_not_keep_the_path_of_a_deleted_file(setup, full_scan: bool) -> None:
    service, folder, manager = setup
    (folder / "kalan.txt").write_text("başka", encoding="utf-8")
    path = folder / "odev.txt"
    path.write_text("ödev", encoding="utf-8")
    content_hash = desktop.DesktopFolderConnector.compute_sha256(path.read_bytes())
    manager.sources[content_hash] = {
        "content_hash": content_hash,
        "source_type": "local_file",
        "filename": "odev.txt",
    }
    service.sync_now()
    assert manager.sources[content_hash]["file_path"] == str(path)

    path.unlink()
    if full_scan:
        service.sync_now()
    else:
        _apply(service, (Change.deleted, path))
    assert manager.sources[content_hash]["file_path"] == ""


def test_file_that_fails_in_the_startup_scan_is_retried(
    setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, folder, manager = setup
    path = folder / "ders.txt"
    path.write_text("içerik", encoding="utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(manager, "has_content_hash", lambda _: 1 / 0)
        service.sync_now()
    assert manager.names() == []

    retries: dict[Path, int] = {}
    service._queue_unread(retries)
    service._retry_unread(retries)
    assert manager.names() == ["ders.txt"]
