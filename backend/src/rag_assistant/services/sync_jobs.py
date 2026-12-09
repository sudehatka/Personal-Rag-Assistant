"""Arka plan akis tabanli toplu senkronizasyon (Gmail, Outlook, Google Drive) yoneticisi."""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from rag_assistant.connectors.gmail import GmailConnector, get_gmail_connector
from rag_assistant.connectors.google_auth import get_google_auth_manager
from rag_assistant.connectors.google_drive import GoogleDriveConnector, get_google_drive_connector
from rag_assistant.connectors.outlook import OutlookConnector, get_outlook_connector
from rag_assistant.core.metrics import DOCUMENTS_INGESTED_TOTAL, PII_REDACTIONS_TOTAL
from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.vector_store import VectorStoreManager, get_vector_store_manager
from rag_assistant.schemas import SyncJobSource, SyncJobStartRequest, SyncJobState

logger = logging.getLogger(__name__)

MAX_KEPT_FINISHED_JOBS = 50


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SyncJobManager:
    """Buyuk hacimli Gmail/Outlook/Drive cekimlerini artirimli ve iptal edilebilir arka plan isi olarak yurutur."""

    def __init__(
        self,
        *,
        app_settings: Settings = settings,
        vector_store: VectorStoreManager | None = None,
        gmail_connector: GmailConnector | None = None,
        outlook_connector: OutlookConnector | None = None,
        drive_connector: GoogleDriveConnector | None = None,
    ) -> None:
        self._settings = app_settings
        self._vector_store = vector_store
        self._gmail = gmail_connector
        self._outlook = outlook_connector
        self._drive = drive_connector
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._cancel_flags: dict[str, threading.Event] = {}

    def _get_manager(self) -> VectorStoreManager:
        return self._vector_store or get_vector_store_manager()

    def _get_gmail(self) -> GmailConnector:
        return self._gmail or get_gmail_connector()

    def _get_outlook(self) -> OutlookConnector:
        return self._outlook or get_outlook_connector()

    def _get_drive(self) -> GoogleDriveConnector:
        return self._drive or get_google_drive_connector()

    def _snapshot(self, job_id: str) -> SyncJobState:
        with self._lock:
            return SyncJobState(**self._jobs[job_id])

    def list_jobs(self, limit: int = 20) -> list[SyncJobState]:
        with self._lock:
            ordered = sorted(
                self._jobs.values(),
                key=lambda item: item["started_at"],
                reverse=True,
            )
            return [SyncJobState(**item) for item in ordered[:limit]]

    def get_job(self, job_id: str) -> SyncJobState | None:
        with self._lock:
            item = self._jobs.get(job_id)
            return SyncJobState(**item) if item else None

    def cancel_job(self, job_id: str) -> SyncJobState | None:
        with self._lock:
            item = self._jobs.get(job_id)
            if not item:
                return None
            flag = self._cancel_flags.get(job_id)
            if flag:
                flag.set()
            if item["status"] in ("queued", "running"):
                item["message"] = "Durdurma isteği alındı; mevcut parti tamamlanıyor…"
            return SyncJobState(**item)

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            item = self._jobs.get(job_id)
            if item is not None:
                item.update(fields)

    def _inc(self, job_id: str, **deltas: int) -> None:
        with self._lock:
            item = self._jobs.get(job_id)
            if item is not None:
                for key, delta in deltas.items():
                    if delta:
                        item[key] = int(item.get(key, 0)) + int(delta)

    def start_job(self, request: SyncJobStartRequest) -> SyncJobState:
        with self._lock:
            # Ayni kaynak (veya 'all') zaten calisiyorsa mevcut isi don
            for existing in self._jobs.values():
                if existing["status"] in ("queued", "running") and (
                    existing["source"] == request.source
                    or existing["source"] == "all"
                    or request.source == "all"
                ):
                    return SyncJobState(**existing)

            job_id = uuid.uuid4().hex[:12]
            cancel_event = threading.Event()
            self._cancel_flags[job_id] = cancel_event
            self._jobs[job_id] = {
                "job_id": job_id,
                "source": request.source,
                "status": "queued",
                "phase": "queued",
                "message": "Senkronizasyon başlatılıyor…",
                "total_discovered": 0,
                "processed": 0,
                "indexed": 0,
                "duplicates": 0,
                "skipped": 0,
                "redacted": 0,
                "chunks_added": 0,
                "current_item": "",
                "started_at": _utc_now_iso(),
                "finished_at": None,
                "error": None,
            }
            self._prune_finished_jobs_unlocked()

            thread = threading.Thread(
                target=self._run_job_safe,
                args=(job_id, request, cancel_event),
                name=f"sync-job-{job_id}",
                daemon=True,
            )
            thread.start()
            return SyncJobState(**self._jobs[job_id])

    def has_connected_sources(self) -> bool:
        """En az bir bagli Gmail / Outlook / Google Drive hesabi var mi (otomatik senkron icin)."""
        return bool(self._resolve_sources_for_all())

    def _prune_finished_jobs_unlocked(self) -> None:
        """Otomatik senkron her aralikta is actigi icin bitmis is kayitlari sinirsiz birikmesin."""
        finished = sorted(
            (j for j in self._jobs.values() if j["status"] not in ("queued", "running")),
            key=lambda item: item["started_at"],
        )
        for old in finished[: max(0, len(finished) - MAX_KEPT_FINISHED_JOBS)]:
            self._jobs.pop(old["job_id"], None)
            self._cancel_flags.pop(old["job_id"], None)

    def _resolve_sources_for_all(self) -> list[SyncJobSource]:
        sources: list[SyncJobSource] = []
        try:
            g_status = get_google_auth_manager().get_status()
            if g_status.connected and g_status.gmail_authorized:
                sources.append("gmail")
            if g_status.connected and g_status.drive_authorized:
                drive_after_outlook = True
            else:
                drive_after_outlook = False
        except Exception:
            logger.warning(
                "Google bağlantı durumu alınamadı, Gmail/Drive atlanıyor.", exc_info=True
            )
            drive_after_outlook = False

        try:
            o_status = self._get_outlook().get_status()
            if o_status.connected:
                sources.append("outlook")
        except Exception:
            logger.warning("Outlook bağlantı durumu alınamadı, Outlook atlanıyor.", exc_info=True)

        if drive_after_outlook:
            sources.append("google_drive")
        return sources

    def _run_job_safe(
        self,
        job_id: str,
        request: SyncJobStartRequest,
        cancel_event: threading.Event,
    ) -> None:
        self._update(job_id, status="running", phase="fetch", message="Kaynaklar taranıyor…")
        try:
            if request.source == "all":
                targets = self._resolve_sources_for_all()
                if not targets:
                    self._update(
                        job_id,
                        status="failed",
                        phase="error",
                        error="Bağlı Gmail, Outlook veya Google Drive hesabı bulunamadı.",
                        message="Önce Gmail, Outlook veya Google Drive hesabı bağlayın.",
                        finished_at=_utc_now_iso(),
                    )
                    return
            else:
                targets = [request.source]

            for src in targets:
                if cancel_event.is_set():
                    break
                if src == "gmail":
                    self._run_gmail(job_id, request, cancel_event)
                elif src == "outlook":
                    self._run_outlook(job_id, request, cancel_event)
                elif src == "google_drive":
                    self._run_drive(job_id, request, cancel_event)

            snap = self._snapshot(job_id)
            if cancel_event.is_set():
                self._update(
                    job_id,
                    status="cancelled",
                    phase="cancelled",
                    message=(
                        f"Durduruldu · {snap.indexed} yeni öğe ({snap.chunks_added} parça) "
                        "güvenle kaydedildi."
                    ),
                    finished_at=_utc_now_iso(),
                )
            else:
                self._update(
                    job_id,
                    status="completed",
                    phase="completed",
                    message=(
                        f"Tamamlandı · {snap.indexed} yeni öğe ({snap.chunks_added} parça) "
                        f"indekslendi, {snap.duplicates} mükerrer atlandı."
                    ),
                    current_item="",
                    finished_at=_utc_now_iso(),
                )
        except PermissionError as exc:
            self._update(
                job_id,
                status="failed",
                phase="error",
                error=str(exc),
                message=str(exc),
                finished_at=_utc_now_iso(),
            )
        except Exception as exc:
            logger.exception("Arka plan senkronizasyon hatasi (%s): %s", job_id, type(exc).__name__)
            self._update(
                job_id,
                status="failed",
                phase="error",
                error=str(exc),
                message=f"Senkronizasyon hatası: {exc}",
                finished_at=_utc_now_iso(),
            )

    def _run_gmail(
        self,
        job_id: str,
        request: SyncJobStartRequest,
        cancel_event: threading.Event,
    ) -> None:
        manager = self._get_manager()
        connector = self._get_gmail()
        existing_ids = manager.get_existing_metadata_values(GmailConnector.source_type, "gmail_id")
        category = (request.category or "").strip() or self._settings.GMAIL_DEFAULT_CATEGORY

        self._update(job_id, phase="fetch", message="Gmail gelen kutusu ve bildirimler taranıyor…")

        def on_progress(info: dict[str, Any]) -> None:
            if "total_discovered" in info:
                self._inc(job_id, total_discovered=int(info["total_discovered"]))
            if "duplicates_pre" in info:
                pre = int(info["duplicates_pre"])
                self._inc(job_id, duplicates=pre, processed=pre)
            if info.get("current_item"):
                self._update(
                    job_id,
                    phase="index",
                    current_item=str(info["current_item"]),
                    message="Gmail e-postaları işlenip vektör veritabanına ekleniyor…",
                )
            if "batch_skipped" in info:
                self._inc(job_id, skipped=int(info["batch_skipped"]))
            if "batch_redacted" in info:
                red = int(info["batch_redacted"])
                self._inc(job_id, redacted=red)
                if red:
                    PII_REDACTIONS_TOTAL.labels(source_type="gmail").inc(red)

        for docs_batch in connector.iter_document_batches(
            limit=request.limit,
            category=category,
            query=request.query,
            exclude_promotions=request.exclude_promotions,
            exclude_security_emails=request.exclude_security_emails,
            redact_pii=request.redact_pii,
            existing_message_ids=existing_ids,
            batch_size=25,
            should_cancel=cancel_event.is_set,
            on_progress=on_progress,
        ):
            if cancel_event.is_set():
                break
            indexed, chunks_added, dupes = manager.add_document_groups(
                [[doc] for doc in docs_batch],
                embed_batch_size=96,
            )
            self._inc(
                job_id,
                processed=len(docs_batch),
                indexed=indexed,
                duplicates=dupes,
                chunks_added=chunks_added,
            )
            if indexed:
                DOCUMENTS_INGESTED_TOTAL.labels(source_type="gmail", status="indexed").inc(indexed)

    def _run_outlook(
        self,
        job_id: str,
        request: SyncJobStartRequest,
        cancel_event: threading.Event,
    ) -> None:
        manager = self._get_manager()
        connector = self._get_outlook()
        existing_ids = manager.get_existing_metadata_values(
            OutlookConnector.source_type, "email_id"
        )
        category = (request.category or "").strip() or self._settings.OUTLOOK_DEFAULT_CATEGORY

        self._update(job_id, phase="fetch", message="Outlook e-postaları ve bildirimler taranıyor…")

        def on_progress(info: dict[str, Any]) -> None:
            if "duplicates_pre" in info:
                dupes = int(info["duplicates_pre"])
                self._inc(job_id, total_discovered=dupes, duplicates=dupes, processed=dupes)
            if info.get("current_item"):
                self._update(
                    job_id,
                    phase="index",
                    current_item=str(info["current_item"]),
                    message="Outlook e-postaları işlenip vektör veritabanına ekleniyor…",
                )
            if "batch_fetched" in info:
                self._inc(job_id, total_discovered=int(info["batch_fetched"]))
            if "batch_redacted" in info:
                red = int(info["batch_redacted"])
                self._inc(job_id, redacted=red)
                if red:
                    PII_REDACTIONS_TOTAL.labels(source_type="outlook").inc(red)

        for docs_batch in connector.iter_document_batches(
            limit=request.limit,
            category=category,
            query=request.query,
            redact_pii=request.redact_pii,
            existing_message_ids=existing_ids,
            batch_size=25,
            should_cancel=cancel_event.is_set,
            on_progress=on_progress,
        ):
            if cancel_event.is_set():
                break
            indexed, chunks_added, dupes = manager.add_document_groups(
                [[doc] for doc in docs_batch],
                embed_batch_size=96,
            )
            self._inc(
                job_id,
                processed=len(docs_batch),
                indexed=indexed,
                duplicates=dupes,
                chunks_added=chunks_added,
            )
            if indexed:
                DOCUMENTS_INGESTED_TOTAL.labels(source_type="outlook", status="indexed").inc(
                    indexed
                )

    def _run_drive(
        self,
        job_id: str,
        request: SyncJobStartRequest,
        cancel_event: threading.Event,
    ) -> None:
        manager = self._get_manager()
        connector = self._get_drive()
        existing_ids = manager.get_existing_metadata_values(
            GoogleDriveConnector.source_type, "drive_file_id"
        )
        category = (request.category or "").strip() or self._settings.GOOGLE_DRIVE_DEFAULT_CATEGORY

        self._update(job_id, phase="fetch", message="Google Drive belgeleri taranıyor…")

        def on_progress(info: dict[str, Any]) -> None:
            if "total_discovered" in info:
                self._inc(job_id, total_discovered=int(info["total_discovered"]))
            if "duplicates_pre" in info:
                pre = int(info["duplicates_pre"])
                self._inc(job_id, duplicates=pre, processed=pre)
            if "batch_skipped" in info:
                sk = int(info["batch_skipped"])
                self._inc(job_id, skipped=sk, processed=sk)
            if "batch_redacted" in info:
                red = int(info["batch_redacted"])
                self._inc(job_id, redacted=red)
                if red:
                    PII_REDACTIONS_TOTAL.labels(source_type="google_drive").inc(red)
            if info.get("current_item"):
                self._update(
                    job_id,
                    phase="index",
                    current_item=str(info["current_item"]),
                    message="Google Drive dosyaları RAM'de ayrıştırılıp indeksleniyor…",
                )

        for file_groups in connector.iter_document_batches(
            limit=request.limit,
            category=category,
            query=request.query,
            only_owned=request.only_owned,
            redact_pii=request.redact_pii,
            existing_file_ids=existing_ids,
            batch_size=10,
            should_cancel=cancel_event.is_set,
            on_progress=on_progress,
        ):
            if cancel_event.is_set():
                break
            indexed, chunks_added, dupes = manager.add_document_groups(
                file_groups,
                embed_batch_size=96,
            )
            self._inc(
                job_id,
                processed=len(file_groups),
                indexed=indexed,
                duplicates=dupes,
                chunks_added=chunks_added,
            )
            if indexed:
                DOCUMENTS_INGESTED_TOTAL.labels(source_type="google_drive", status="indexed").inc(
                    indexed
                )


@lru_cache
def get_sync_job_manager() -> SyncJobManager:
    """Paylasilan SyncJobManager tekil ornegini doner."""
    return SyncJobManager()
