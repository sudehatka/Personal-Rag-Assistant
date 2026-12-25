"""Masaüstü ve seçili yerel klasörleri gerçek zamanlı izleyen & indeksleyen connector.

Özellikler:
- Windows aktif Masaüstü klasörünü (OneDrive/Masaüstü dahil) otomatik algılar.
- PDF, DOCX, PPTX, XLSX, TXT, MD ve CSV belgelerini kopyalamadan doğrudan yerinden okur.
- `watchfiles` ile arka planda gerçek zamanlı izleme yapar; Masaüstüne yeni belge atıldığında
  saniyeler içinde otomatik indeksler.
- SHA-256 tekrar önleme ve isteğe bağlı PII (hassas veri) maskeleme destekler.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import queue
import threading
import time
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from watchfiles import Change, watch

from rag_assistant.connectors.local import LocalFileConnector
from rag_assistant.core.privacy import redact_sensitive_text
from rag_assistant.core.settings import BACKEND_DIR, Settings, settings
from rag_assistant.rag.vector_store import get_vector_store_manager

logger = logging.getLogger(__name__)

# Geçici/sistem dosyalarını atlamak için önek/uzantı kuralları
_IGNORED_PREFIXES = ("~$", ".", "__")
_IGNORED_DIR_NAMES = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".next",
    "$recycle.bin",
    # Derleme çıktıları: kullanıcı belgesi değil, arama sonuçlarını kirletir
    "bin",
    "obj",
    "dist",
    "build",
    "site-packages",
}
# Asistanın kendi kaynak klasörü (ve yedekleri) kullanıcı belgesi olarak indekslenmez
_OWN_PROJECT_DIR = BACKEND_DIR.parent.name.lower()
# O an okunamayan dosya (kopyalanıyor, başka programda açık, Ollama kapalı) yeniden denenir
_RETRY_SECONDS = 10.0
_MAX_RETRIES = 30


def _is_ignored_dir(name: str) -> bool:
    lowered = name.lower()
    return (
        lowered in _IGNORED_DIR_NAMES
        or lowered.endswith(".egg-info")
        or lowered.startswith(_OWN_PROJECT_DIR)
    )


def _known_desktop_paths() -> tuple[Path, ...]:
    """Masaüstünün bulunabileceği yerler (OneDrive yedeklemesi açık veya kapalı)."""
    home = Path.home()
    return (
        home / "OneDrive" / "Masaüstü",
        home / "OneDrive" / "Desktop",
        home / "Desktop",
        home / "Masaüstü",
    )


def relocate_moved_folder(folder: str) -> str:
    """Masaüstü taşındıysa (ör. OneDrive'dan çıkarıldı) kayıtlı klasörün yeni yerini döner."""
    path = Path(folder)
    if path.is_dir():
        return folder
    for old_desktop in _known_desktop_paths():
        if path.is_relative_to(old_desktop):
            moved = detect_default_desktop_path() / path.relative_to(old_desktop)
            if moved.is_dir():
                return str(moved)
    return folder


def detect_default_desktop_path() -> Path:
    """İşletim sisteminin aktif Masaüstü klasörünü (OneDrive yönlendirmesi dahil) bulur."""
    if os.name == "nt":
        try:
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_DESKTOPDIRECTORY = 0x0010
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0:
                candidate = Path(buf.value)
                if candidate.exists() and candidate.is_dir():
                    return candidate
        except Exception:
            logger.warning(
                "Windows Masaüstü klasörü algılanamadı, varsayılana düşülüyor.", exc_info=True
            )

    for candidate in _known_desktop_paths():
        if candidate.exists() and candidate.is_dir():
            return candidate
    return Path.home() / "Desktop"


class DesktopFolderConnector(LocalFileConnector):
    """Masaüstü ve izlenen klasörlerdeki belgeleri `source_type='desktop'` ile ayrıştıran connector."""

    source_type: str = "desktop"


class DesktopWatcherService:
    """Seçili klasörleri (varsayılan: Masaüstü) tarayan ve gerçek zamanlı izleyen servis."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings
        self._settings.ensure_directories()
        self._connector = DesktopFolderConnector()
        self._lock = threading.RLock()
        self._sync_lock = threading.Lock()

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._sub_lock = threading.Lock()

        self._config: dict[str, Any] = self._load_config()
        self._seen_files: dict[str, list[Any]] = self._load_seen_files()
        self._unread_files: set[Path] = set()  # taramada okunamayanlar, izleyici yeniden dener
        self._last_sync_at: str | None = None
        self._last_indexed_file: str | None = None
        self._last_error: str | None = None

    # ------------------------------------------------------------------
    # Yapılandırma
    # ------------------------------------------------------------------

    def _default_config(self) -> dict[str, Any]:
        desktop = detect_default_desktop_path()
        return {
            "folders": [str(desktop)],
            "auto_watch": True,
            "recursive": True,
            "category": self._settings.DESKTOP_DEFAULT_CATEGORY,
            "redact_pii": True,
        }

    def _load_config(self) -> dict[str, Any]:
        cfg_path = self._settings.desktop_config_path
        default_cfg = self._default_config()
        if not cfg_path.exists():
            self._save_config_unlocked(default_cfg)
            return default_cfg
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return default_cfg
            folders = raw.get("folders")
            if not isinstance(folders, list) or not folders:
                folders = default_cfg["folders"]
            saved = [str(f).strip() for f in folders if str(f).strip()]
            current = list(dict.fromkeys(relocate_moved_folder(f) for f in saved))
            if current != saved:
                logger.info("Masaüstü taşınmış, izlenen klasör güncellendi: %s", current)
                self._save_config_unlocked({**default_cfg, **raw, "folders": current})
            return {
                "folders": current,
                "auto_watch": bool(raw.get("auto_watch", True)),
                "recursive": bool(raw.get("recursive", True)),
                "category": str(
                    raw.get("category") or self._settings.DESKTOP_DEFAULT_CATEGORY
                ).strip()
                or self._settings.DESKTOP_DEFAULT_CATEGORY,
                "redact_pii": bool(raw.get("redact_pii", True)),
            }
        except Exception as exc:
            logger.warning("Desktop yapılandırması okunamadı, varsayılan kullanılıyor: %s", exc)
            return default_cfg

    def _save_config_unlocked(self, cfg: dict[str, Any]) -> None:
        self._settings.ensure_directories()
        cfg_path = self._settings.desktop_config_path
        tmp_path = cfg_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(cfg_path)

    @property
    def _seen_files_path(self) -> Path:
        return self._settings.desktop_data_dir / "seen_files.json"

    def _load_seen_files(self) -> dict[str, list[Any]]:
        path = self._seen_files_path
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                # [mtime_ns, boyut, içerik özeti]; özeti olmayan eski kayıtlar yeniden taranır
                return {
                    str(k): [int(v[0]), int(v[1]), str(v[2])]
                    for k, v in raw.items()
                    if isinstance(v, list) and len(v) == 3
                }
        except Exception:
            # Yalnızca önbellek: bozuksa boş başlamak güvenli (dosyalar yeniden taranır).
            logger.warning("Görülen dosyalar önbelleği okunamadı: %s", path, exc_info=True)
        return {}

    def _save_seen_files(self) -> None:
        try:
            self._settings.ensure_directories()
            tmp = self._seen_files_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self._seen_files, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(self._seen_files_path)
        except Exception:
            logger.warning(
                "Görülen dosyalar önbelleği kaydedilemedi: %s", self._seen_files_path, exc_info=True
            )

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        """Gerçek zamanlı indeksleme olayları için yeni bir dinleyici kuyruğu kaydeder."""
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
        with self._sub_lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _emit_event(self, event: dict[str, Any]) -> None:
        with self._sub_lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            folders = list(self._config["folders"])
            existing_folders = [f for f in folders if Path(f).exists() and Path(f).is_dir()]
            return {
                "folders": folders,
                "existing_folders": existing_folders,
                "auto_watch": bool(self._config["auto_watch"]),
                "watcher_running": bool(self._thread and self._thread.is_alive()),
                "recursive": bool(self._config["recursive"]),
                "category": str(self._config["category"]),
                "redact_pii": bool(self._config["redact_pii"]),
                "supported_extensions": list(self._settings.ALLOWED_EXTENSIONS),
                "last_sync_at": self._last_sync_at,
                "last_indexed_file": self._last_indexed_file,
                "last_error": self._last_error,
            }

    def update_config(
        self,
        *,
        folders: list[str] | None = None,
        auto_watch: bool | None = None,
        recursive: bool | None = None,
        category: str | None = None,
        redact_pii: bool | None = None,
    ) -> dict[str, Any]:
        restart_needed = False
        with self._lock:
            cfg = dict(self._config)
            if folders is not None:
                cleaned: list[str] = []
                for raw in folders:
                    p = Path(raw.strip()).expanduser()
                    if not p.exists() or not p.is_dir():
                        raise ValueError(f"Klasör bulunamadı: {raw}")
                    resolved = str(p.resolve())
                    if resolved not in cleaned:
                        cleaned.append(resolved)
                if not cleaned:
                    raise ValueError("En az bir geçerli klasör seçilmelidir.")
                if cleaned != cfg["folders"]:
                    cfg["folders"] = cleaned
                    restart_needed = True

            if auto_watch is not None and bool(auto_watch) != cfg["auto_watch"]:
                cfg["auto_watch"] = bool(auto_watch)
                restart_needed = True
            if recursive is not None and bool(recursive) != cfg["recursive"]:
                cfg["recursive"] = bool(recursive)
                restart_needed = True
            if category is not None and category.strip():
                cfg["category"] = category.strip()
            if redact_pii is not None:
                cfg["redact_pii"] = bool(redact_pii)

            self._config = cfg
            self._save_config_unlocked(cfg)

        if restart_needed:
            self.stop_watcher()
            if self._config["auto_watch"]:
                self.start_watcher()

        return self.get_status()

    # ------------------------------------------------------------------
    # Dosya Filtreleme ve Tekil İndeksleme
    # ------------------------------------------------------------------

    def _is_eligible_file(self, path: Path) -> bool:
        if not path.is_file():
            return False
        name = path.name
        if not name or name.startswith(_IGNORED_PREFIXES):
            return False
        if path.suffix.lower() not in self._settings.ALLOWED_EXTENSIONS:
            return False
        return not any(_is_ignored_dir(part) for part in path.parts[:-1])

    def _iter_folder_files(self, folder: Path, recursive: bool) -> list[Path]:
        results: list[Path] = []
        if not folder.exists() or not folder.is_dir():
            return results

        if recursive:
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if not d.startswith(".") and not _is_ignored_dir(d)]
                root_path = Path(root)
                for fname in files:
                    fpath = root_path / fname
                    if self._is_eligible_file(fpath):
                        results.append(fpath)
        else:
            for fpath in folder.iterdir():
                if self._is_eligible_file(fpath):
                    results.append(fpath)

        return sorted(results, key=lambda p: p.stat().st_mtime, reverse=True)

    def index_single_file(
        self,
        file_path: Path,
        *,
        category: str | None = None,
        redact_pii: bool | None = None,
    ) -> tuple[str, int, int]:
        """Tek bir yerel dosyayı indeksler.

        Returns:
            (status, chunks_added, redactions_count)
            status: 'indexed' | 'duplicate' | 'skipped'
        """
        if not self._is_eligible_file(file_path):
            return "skipped", 0, 0

        try:
            stat = file_path.stat()
        except OSError:
            return "skipped", 0, 0

        max_bytes = self._settings.DESKTOP_MAX_FILE_MB * 1024 * 1024
        if stat.st_size <= 0 or stat.st_size > max_bytes:
            return "skipped", 0, 0

        # Değişmemiş dosyaları diskten tekrar okumadan anında atla (sıfır I/O yükü)
        cache_key = str(file_path)
        sig = [int(stat.st_mtime_ns), int(stat.st_size)]
        with self._lock:
            previous = self._seen_files.get(cache_key)
        if previous is not None and previous[:2] == sig:
            # Boş özet: dosyada okunabilir metin yok (ör. taranmış PDF)
            return ("duplicate" if previous[2] else "skipped"), 0, 0

        with self._lock:
            resolved_cat = (
                category or self._config["category"]
            ).strip() or self._settings.DESKTOP_DEFAULT_CATEGORY
            use_redaction = self._config["redact_pii"] if redact_pii is None else bool(redact_pii)

        try:
            raw_bytes = file_path.read_bytes()
        except OSError:
            return "skipped", 0, 0

        if not raw_bytes:
            return "skipped", 0, 0

        content_hash = DesktopFolderConnector.compute_sha256(raw_bytes)
        manager = get_vector_store_manager()
        if manager.has_content_hash(content_hash):
            self._point_source_to(content_hash, file_path)
            self._remember_file(cache_key, sig, content_hash, previous)
            self._emit_event({"type": "updated", "filename": file_path.name})
            return "duplicate", 0, 0

        mtime_iso = datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat()
        try:
            documents = self._connector.load(
                file_path=file_path,
                category=resolved_cat,
                filename=file_path.name,
                content_hash=content_hash,
                upload_date=mtime_iso,
                extra_metadata={
                    "folder_name": file_path.parent.name,
                    "file_path": str(file_path),
                    "pii_redacted": use_redaction,
                },
            )
        except ValueError:
            self._remember_file(cache_key, sig, "", previous)
            return "skipped", 0, 0

        redactions = 0
        final_docs: list[Document] = []
        for doc in documents:
            text = doc.page_content
            if use_redaction:
                res = redact_sensitive_text(text)
                text = res.text
                redactions += res.total_redactions
            final_docs.append(Document(page_content=text, metadata=dict(doc.metadata)))

        logger.info("Dosya indeksleniyor: %s (%d bölüm)", file_path.name, len(final_docs))
        indexed, chunks_added = manager.add_documents(final_docs)
        if not indexed:
            return "duplicate", 0, 0

        self._remember_file(cache_key, sig, content_hash, previous)
        with self._lock:
            self._last_sync_at = datetime.now(UTC).isoformat()
            self._last_indexed_file = file_path.name
            self._last_error = None
        self._save_seen_files()

        self._emit_event(
            {
                "type": "indexed",
                "filename": file_path.name,
                "category": resolved_cat,
                "chunks": chunks_added,
            }
        )

        return "indexed", chunks_added, redactions

    def _remember_file(
        self, cache_key: str, sig: list[int], content_hash: str, previous: list[Any] | None
    ) -> None:
        """Dosyanın son hâlini kaydeder; içerik değiştiyse eski sürümü indeksten çıkarır."""
        with self._lock:
            self._seen_files[cache_key] = [*sig, content_hash]
            in_use = {entry[2] for entry in self._seen_files.values()}
        old_hash = previous[2] if previous else ""
        if old_hash and old_hash not in in_use:
            self._delete_desktop_source(old_hash)

    def _point_source_to(self, content_hash: str, file_path: Path) -> None:
        """Taşınan veya adı değişen dosyanın kaynakçadaki yolunu ve adını günceller."""
        manager = get_vector_store_manager()
        content = manager.get_source_content(content_hash)
        fields = {"file_path": str(file_path), "folder_name": file_path.parent.name}
        if content and content["source_type"] == DesktopFolderConnector.source_type:
            fields["filename"] = file_path.name
        manager.update_source_metadata(content_hash, fields)

    @staticmethod
    def _clear_location(content_hash: str) -> None:
        """Yüklenen veya mailden gelen belge kalır; masaüstünden silinen kopyanın yolu gösterilmez."""
        get_vector_store_manager().update_source_metadata(
            content_hash, {"file_path": "", "folder_name": ""}
        )

    def _drop_entries(self, gone: set[str]) -> list[str]:
        """Kayıtları unutur; başka kopyası kalan içeriği o kopyaya bağlar.

        Hiçbir kopyası kalmayan içeriklerin özetlerini döner.
        """
        with self._lock:
            dropped = {self._seen_files.pop(k)[2] for k in gone if k in self._seen_files} - {""}
            remaining = {entry[2]: path for path, entry in self._seen_files.items()}
        for content_hash in dropped & remaining.keys():
            self._point_source_to(content_hash, Path(remaining[content_hash]))
        return sorted(dropped - remaining.keys())

    def _forget_deleted_path(self, raw_path: str) -> int:
        """Silinen dosyayı, klasörse içindeki tüm dosyaları indeksten çıkarır."""
        prefix = raw_path.rstrip("\\/") + os.sep
        with self._lock:
            known = [k for k in self._seen_files if k == raw_path or k.startswith(prefix)]
        gone = {k for k in known if not Path(k).exists()}
        if not gone:
            return 0
        removed = sum(self._delete_desktop_source(h) for h in self._drop_entries(gone))
        self._save_seen_files()
        self._emit_event({"type": "removed", "count": removed})
        return removed

    def _delete_desktop_source(
        self, content_hash: str, keep_names: frozenset[str] = frozenset()
    ) -> bool:
        manager = get_vector_store_manager()
        content = manager.get_source_content(content_hash)
        if content is None:
            return False
        if content["source_type"] != DesktopFolderConnector.source_type:
            self._clear_location(content_hash)
            return False
        if content["filename"] in keep_names:
            return False
        return manager.delete_by_content_hash(content_hash) > 0

    def _forget_missing_files(self, folders: list[Path], present: set[str]) -> int:
        """Silinen, taşınan veya artık kapsam dışı kalan dosyaları indeksten çıkarır.

        Yalnızca indeks kaydı silinir, diskteki dosyalara dokunulmaz. Klasörlerden biri
        okunamıyorsa (ör. masaüstü taşındı) hiçbir şey silinmez.
        """
        if not present or not all(folder.is_dir() for folder in folders):
            return 0
        with self._lock:
            # O an okunamayan (ör. başka programda açık) dosyaların eski kaydı korunur
            unread = {Path(path).name for path in present if path not in self._seen_files}
            gone = self._seen_files.keys() - present
        self._drop_entries(gone)
        with self._lock:
            valid = {entry[2] for entry in self._seen_files.values() if entry[2]}
        manager = get_vector_store_manager()
        indexed = manager.get_existing_metadata_values(
            DesktopFolderConnector.source_type, "content_hash"
        )
        outdated = {
            str(doc.metadata.get("content_hash") or "")
            for doc in manager.get_documents_filtered()
            if doc.metadata.get("source_type") != DesktopFolderConnector.source_type
            and doc.metadata.get("file_path")
            and doc.metadata["file_path"] not in present
        }
        for content_hash in outdated - valid - {""}:
            self._clear_location(content_hash)
        keep = frozenset(unread)
        return sum(self._delete_desktop_source(stale, keep) for stale in indexed - valid)

    def sync_now(
        self,
        *,
        category: str | None = None,
        redact_pii: bool | None = None,
    ) -> dict[str, Any]:
        """İzlenen tüm klasörleri tarayıp yeni veya güncellenmiş belgeleri indeksler."""
        with self._sync_lock:
            with self._lock:
                folders = [Path(f) for f in self._config["folders"]]
                recursive = bool(self._config["recursive"])
                resolved_cat = (
                    category or self._config["category"]
                ).strip() or self._settings.DESKTOP_DEFAULT_CATEGORY
                use_redaction = (
                    self._config["redact_pii"] if redact_pii is None else bool(redact_pii)
                )

            scanned = 0
            indexed_count = 0
            duplicate_count = 0
            skipped_count = 0
            redacted_items_count = 0
            total_chunks = 0
            readable: set[str] = set()
            max_bytes = self._settings.DESKTOP_MAX_FILE_MB * 1024 * 1024

            for folder in folders:
                files = self._iter_folder_files(folder, recursive=recursive)
                for fpath in files:
                    scanned += 1
                    try:
                        if 0 < fpath.stat().st_size <= max_bytes:
                            readable.add(str(fpath))
                        st, chunks, redactions = self.index_single_file(
                            fpath,
                            category=resolved_cat,
                            redact_pii=use_redaction,
                        )
                        if st == "indexed":
                            indexed_count += 1
                            total_chunks += chunks
                            if redactions > 0:
                                redacted_items_count += 1
                        elif st == "duplicate":
                            duplicate_count += 1
                        else:
                            skipped_count += 1
                    except Exception as exc:
                        logger.warning(
                            "Masaüstü dosyası indekslenemedi (%s): %s",
                            fpath.name,
                            type(exc).__name__,
                        )
                        skipped_count += 1
                    with self._lock:
                        if str(fpath) in readable and str(fpath) not in self._seen_files:
                            self._unread_files.add(fpath)

            removed_count = self._forget_missing_files(folders, readable) if recursive else 0
            if removed_count:
                logger.info("Artık bulunmayan %d dosya indeksten çıkarıldı.", removed_count)
                self._emit_event({"type": "removed", "count": removed_count})
            with self._lock:
                self._last_sync_at = datetime.now(UTC).isoformat()
                no_text = sorted(Path(k).name for k, v in self._seen_files.items() if not v[2])
            if no_text:
                logger.info("Metin içermeyen %d dosya atlandı: %s", len(no_text), no_text[:10])
            self._save_seen_files()

            if indexed_count == 0:
                msg = (
                    "Masaüstünde desteklenen yeni belge bulunamadı."
                    if scanned == 0
                    else f"{scanned} belge kontrol edildi; tümü zaten güncel."
                )
                status_val = "no_new_files"
            else:
                notes: list[str] = []
                if duplicate_count:
                    notes.append(f"{duplicate_count} mevcut atlandı")
                if redacted_items_count:
                    notes.append(f"{redacted_items_count} belgede hassas veri maskelendi")
                suffix = f" ({', '.join(notes)})." if notes else "."
                msg = f"{indexed_count} yeni masaüstü belgesi '{resolved_cat}' kategorisinde indekslendi{suffix}"
                status_val = "synced"

            return {
                "status": status_val,
                "message": msg,
                "category": resolved_cat,
                "source_type": DesktopFolderConnector.source_type,
                "scanned_count": scanned,
                "indexed_count": indexed_count,
                "duplicate_count": duplicate_count,
                "skipped_count": skipped_count,
                "redacted_items_count": redacted_items_count,
                "chunks_added": total_chunks,
            }

    # ------------------------------------------------------------------
    # Gerçek Zamanlı Klasör İzleyici (Arka Plan Thread)
    # ------------------------------------------------------------------

    def start_watcher(self) -> None:
        with self._lock:
            if not self._config.get("auto_watch", True):
                return
            if self._thread and self._thread.is_alive():
                return
            watch_dirs = [
                f for f in self._config["folders"] if Path(f).exists() and Path(f).is_dir()
            ]
            if not watch_dirs:
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._watch_loop,
                args=(watch_dirs,),
                daemon=True,
                name="desktop-folder-watcher",
            )
            self._thread.start()
            logger.info("Masaüstü otomatik izleyici başlatıldı: %s", watch_dirs)

    def stop_watcher(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def _initial_scan(self) -> None:
        """Uygulama kapalıyken eklenen, değişen veya silinen dosyaları yakalar."""
        try:
            self.sync_now()
        except Exception:
            logger.warning("Açılış klasör taraması tamamlanamadı.", exc_info=True)

    def _files_to_index(self, path: Path) -> list[Path]:
        """Yeni gelen yol dosyaysa kendisini, klasörse içindeki belgeleri döner."""
        if path.is_dir():
            if not self._config.get("recursive", True) or _is_ignored_dir(path.name):
                return []
            return self._iter_folder_files(path, recursive=True)
        return [path] if self._is_eligible_file(path) else []

    def _index_changed_file(self, fpath: Path) -> bool:
        """Tek dosyayı indeksler; dosya henüz okunamadıysa yeniden denenmesi için False döner."""
        try:
            with self._sync_lock:
                status, chunks, _ = self.index_single_file(fpath)
        except Exception as exc:
            with self._lock:
                self._last_error = f"{fpath.name}: {exc}"
            logger.warning("Otomatik indeksleme hatası (%s): %s", fpath.name, type(exc).__name__)
            return False
        if status == "indexed":
            logger.info(
                "Masaüstüne eklenen belge otomatik indekslendi: %s (%d parça)", fpath.name, chunks
            )
        elif status == "duplicate":
            self._save_seen_files()
        try:
            size = fpath.stat().st_size
        except OSError:
            return True  # Bu arada silinmiş veya taşınmış
        if not 0 < size <= self._settings.DESKTOP_MAX_FILE_MB * 1024 * 1024:
            return True
        with self._lock:
            return str(fpath) in self._seen_files

    def _apply_changes(self, changes: set[tuple[Change, str]], retries: dict[Path, int]) -> None:
        """Yalnızca değişen dosyaları işler; masaüstünün geri kalanı yeniden taranmaz."""
        incoming: dict[Path, None] = {}
        for change_type, raw_path in changes:
            path = Path(raw_path)
            # Klasörün "değişti" olayı içindeki her değişiklikte gelir; yalnızca yeni klasör okunur
            if change_type == Change.added or (
                change_type == Change.modified and not path.is_dir()
            ):
                incoming.update(dict.fromkeys(self._files_to_index(path)))
        for path in incoming:
            if self._stop_event.is_set():
                return
            if self._index_changed_file(path):
                retries.pop(path, None)
            else:
                retries.setdefault(path, 0)

        # Eklenenlerden sonra: taşınan dosya yeni yerine bağlanır, baştan okunmaz
        if not all(Path(f).is_dir() for f in self._config["folders"]):
            return
        for change_type, raw_path in changes:
            if change_type == Change.deleted:
                with self._sync_lock:
                    self._forget_deleted_path(raw_path)

    def _queue_unread(self, retries: dict[Path, int]) -> None:
        """Tam taramada okunamayan dosyaları yeniden deneme sırasına alır."""
        with self._lock:
            unread, self._unread_files = self._unread_files, set()
        for path in unread:
            retries.setdefault(path, 0)

    def _retry_unread(self, retries: dict[Path, int]) -> None:
        for path in list(retries):
            retries[path] += 1
            if self._index_changed_file(path) or retries[path] >= _MAX_RETRIES:
                del retries[path]

    def _watch_loop(self, watch_dirs: list[str]) -> None:
        # Açılış taraması ayrı yürür: tarama sürerken gelen dosyalar da kaçırılmaz
        threading.Thread(
            target=self._initial_scan, daemon=True, name="desktop-initial-scan"
        ).start()

        retries: dict[Path, int] = {}
        last_retry = time.monotonic()
        try:
            for changes in watch(
                *watch_dirs,
                stop_event=self._stop_event,
                debounce=1500,
                step=500,
                rust_timeout=1000,
                yield_on_timeout=True,
                recursive=bool(self._config.get("recursive", True)),
            ):
                if self._stop_event.is_set():
                    break
                if changes:
                    self._apply_changes(changes, retries)
                self._queue_unread(retries)
                if retries and time.monotonic() - last_retry >= _RETRY_SECONDS:
                    self._retry_unread(retries)
                    last_retry = time.monotonic()
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
            logger.warning("Masaüstü izleyici durdu: %s", exc)


@lru_cache
def get_desktop_watcher_service() -> DesktopWatcherService:
    """Paylaşılan DesktopWatcherService tekil örneğini döner."""
    return DesktopWatcherService()
