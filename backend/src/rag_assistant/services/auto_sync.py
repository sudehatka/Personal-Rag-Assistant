"""Bağlı Gmail / Outlook / Google Drive hesaplarını periyodik olarak arka planda senkronlar.

Kişisel asistanın yeni gelen e-posta ve belgeleri kendiliğinden bilmesi için her aralıkta
`SyncJobManager.start_job(source="all")` çağrılır. Yeni öğeler ID bazlı tekrar önleme sayesinde
yalnızca bir kez indekslenir; zaten çalışan bir iş varsa yenisi başlatılmaz.
"""

from __future__ import annotations

import logging
import threading

from rag_assistant.core.settings import Settings, settings
from rag_assistant.schemas import SyncJobStartRequest, SyncJobState
from rag_assistant.services.sync_jobs import SyncJobManager, get_sync_job_manager

logger = logging.getLogger(__name__)

MIN_INTERVAL_MINUTES = 1


class AutoSyncScheduler:
    """Daemon thread ile belirli aralıkta tüm bağlı kaynakları senkronlar."""

    def __init__(
        self,
        app_settings: Settings = settings,
        manager: SyncJobManager | None = None,
    ) -> None:
        self._interval_seconds = (
            max(MIN_INTERVAL_MINUTES, app_settings.AUTO_SYNC_INTERVAL_MINUTES) * 60.0
        )
        self._initial_delay_seconds = max(0.0, float(app_settings.AUTO_SYNC_INITIAL_DELAY_SECONDS))
        self._manager = manager
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _get_manager(self) -> SyncJobManager:
        return self._manager or get_sync_job_manager()

    def tick(self) -> SyncJobState | None:
        """Bağlı kaynak varsa bir 'all' senkron işi başlatır; yoksa hiçbir şey yapmaz."""
        manager = self._get_manager()
        if not manager.has_connected_sources():
            logger.debug("Otomatik senkron: bağlı hesap yok, atlandı.")
            return None
        state = manager.start_job(SyncJobStartRequest(source="all"))
        logger.info("Otomatik senkron tetiklendi (is: %s, durum: %s).", state.job_id, state.status)
        return state

    def _safe_tick(self) -> None:
        try:
            self.tick()
        except Exception:
            # Geçici bir hata (ağ, token) döngünün tamamen durmasına yol açmamalı.
            logger.warning(
                "Otomatik senkron turu basarisiz, sonraki aralikta denenecek.", exc_info=True
            )

    def _loop(self) -> None:
        if self._stop.wait(self._initial_delay_seconds):
            return
        while not self._stop.is_set():
            self._safe_tick()
            if self._stop.wait(self._interval_seconds):
                return

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="auto-sync", daemon=True)
        self._thread.start()
        logger.info("Otomatik senkron aktif (her %d dk).", int(self._interval_seconds // 60))

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
