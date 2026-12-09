"""Bagli Gmail / Outlook / Google Drive hesaplarini periyodik olarak arka planda senkronlar.

Kisisel asistanin yeni gelen e-posta ve belgeleri kendiliginden bilmesi icin her aralikta
`SyncJobManager.start_job(source="all")` cagrilir. Yeni ogeler ID bazli tekrar onleme sayesinde
yalnizca bir kez indekslenir; zaten calisan bir is varsa yenisi baslatilmaz.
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
    """Daemon thread ile belirli aralikta tum bagli kaynaklari senkronlar."""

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
        """Bagli kaynak varsa bir 'all' senkron isi baslatir; yoksa hicbir sey yapmaz."""
        manager = self._get_manager()
        if not manager.has_connected_sources():
            logger.debug("Otomatik senkron: bagli hesap yok, atlandi.")
            return None
        state = manager.start_job(SyncJobStartRequest(source="all"))
        logger.info("Otomatik senkron tetiklendi (is: %s, durum: %s).", state.job_id, state.status)
        return state

    def _safe_tick(self) -> None:
        try:
            self.tick()
        except Exception:
            # Gecici bir hata (ag, token) dongunun tamamen durmasina yol acmamali.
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
