"""Sohbet geçmişini yerel diskte (./data/chats.json) kalıcı olarak saklayan depo."""

from __future__ import annotations

import json
import logging
import threading
from functools import lru_cache
from typing import Any

from rag_assistant.core.safe_io import quarantine_corrupt_file
from rag_assistant.core.settings import Settings, settings

logger = logging.getLogger(__name__)

MAX_STORED_SESSIONS = 60


class ChatHistoryStore:
    """Thread-safe, atomik yerel JSON sohbet geçmişi yöneticisi."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings
        self._lock = threading.RLock()

    def _read_all_unlocked(self) -> list[dict[str, Any]]:
        path = self._settings.chats_storage_path
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Boş liste dönüp sonraki yazmada dosyayı ezmek tüm geçmişi silerdi: önce yedekle.
            logger.exception("Sohbet geçmişi okunamadı: %s", path)
            quarantine_corrupt_file(path)
            return []
        if not isinstance(raw, list):
            logger.error("Sohbet geçmişi beklenen formatta değil (liste değil): %s", path)
            quarantine_corrupt_file(path)
            return []
        return [item for item in raw if isinstance(item, dict) and item.get("id")]

    def _write_all_unlocked(self, sessions: list[dict[str, Any]]) -> None:
        self._settings.ensure_directories()
        path = self._settings.chats_storage_path
        tmp = path.with_suffix(".tmp")
        ordered = sorted(
            sessions,
            key=lambda s: str(s.get("updatedAt") or ""),
            reverse=True,
        )[:MAX_STORED_SESSIONS]
        tmp.write_text(json.dumps(ordered, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read_all_unlocked()

    def upsert_session(self, session_data: dict[str, Any]) -> dict[str, Any]:
        sid = str(session_data.get("id") or "").strip()
        if not sid:
            raise ValueError("Geçerli bir sohbet kimliği gerekli.")

        with self._lock:
            sessions = [s for s in self._read_all_unlocked() if s.get("id") != sid]
            sessions.insert(0, session_data)
            self._write_all_unlocked(sessions)
            return session_data

    def rename_session(self, session_id: str, new_title: str) -> dict[str, Any] | None:
        cleaned = new_title.strip()
        if not cleaned:
            raise ValueError("Başlık boş olamaz.")

        with self._lock:
            sessions = self._read_all_unlocked()
            target: dict[str, Any] | None = None
            for item in sessions:
                if item.get("id") == session_id:
                    item["title"] = cleaned[:80]
                    target = item
                    break
            if target is None:
                return None
            self._write_all_unlocked(sessions)
            return target

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            sessions = self._read_all_unlocked()
            remaining = [s for s in sessions if s.get("id") != session_id]
            if len(remaining) == len(sessions):
                return False
            self._write_all_unlocked(remaining)
            return True


@lru_cache
def get_chat_history_store() -> ChatHistoryStore:
    """Paylaşılan ChatHistoryStore tekil örneğini döner."""
    return ChatHistoryStore()
