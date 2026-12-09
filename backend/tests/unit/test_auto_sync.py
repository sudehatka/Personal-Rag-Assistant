"""Otomatik periyodik senkron zamanlayıcısı ve SyncJobManager yardımcıları testleri."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

import pytest

from rag_assistant.core.settings import Settings
from rag_assistant.services import sync_jobs
from rag_assistant.services.auto_sync import AutoSyncScheduler
from rag_assistant.services.sync_jobs import MAX_KEPT_FINISHED_JOBS, SyncJobManager


class _FakeManager:
    def __init__(self, *, connected: bool = True, fail: bool = False) -> None:
        self.connected = connected
        self.fail = fail
        self.started: list[Any] = []
        self.two_ticks = threading.Event()

    def has_connected_sources(self) -> bool:
        return self.connected

    def start_job(self, request):
        if self.fail:
            raise RuntimeError("ağ hatası")
        self.started.append(request)
        if len(self.started) >= 2:
            self.two_ticks.set()
        return SimpleNamespace(job_id=f"job{len(self.started)}", status="queued")


def _scheduler(cfg: Settings, manager: _FakeManager, **overrides: int) -> AutoSyncScheduler:
    settings_ = cfg.model_copy(
        update={"AUTO_SYNC_INITIAL_DELAY_SECONDS": 0, "AUTO_SYNC_INTERVAL_MINUTES": 1, **overrides}
    )
    return AutoSyncScheduler(settings_, manager)  # type: ignore[arg-type]


def test_tick_starts_an_all_sources_job_when_an_account_is_connected(
    temp_settings: Settings,
) -> None:
    manager = _FakeManager(connected=True)

    state = _scheduler(temp_settings, manager).tick()

    assert state is not None
    assert [r.source for r in manager.started] == ["all"]


def test_tick_does_nothing_without_connected_accounts(temp_settings: Settings) -> None:
    manager = _FakeManager(connected=False)

    assert _scheduler(temp_settings, manager).tick() is None
    assert manager.started == []


def test_a_failing_tick_never_raises_out_of_the_loop(temp_settings: Settings) -> None:
    scheduler = _scheduler(temp_settings, _FakeManager(fail=True))

    scheduler._safe_tick()  # istisna fırlatırsa test düşer


def test_scheduler_ticks_repeatedly_and_stops_cleanly(temp_settings: Settings) -> None:
    manager = _FakeManager()
    scheduler = _scheduler(temp_settings, manager)
    scheduler._interval_seconds = 0.01  # test için 60 sn beklemeyelim

    scheduler.start()
    assert manager.two_ticks.wait(timeout=3.0)
    thread = scheduler._thread
    scheduler.stop()

    assert thread is not None
    assert not thread.is_alive()
    assert len(manager.started) >= 2


def test_stop_during_initial_delay_prevents_any_sync(temp_settings: Settings) -> None:
    manager = _FakeManager()
    scheduler = _scheduler(temp_settings, manager, AUTO_SYNC_INITIAL_DELAY_SECONDS=30)

    scheduler.start()
    scheduler.stop()

    assert manager.started == []


def test_interval_has_a_one_minute_floor(temp_settings: Settings) -> None:
    scheduler = _scheduler(temp_settings, _FakeManager(), AUTO_SYNC_INTERVAL_MINUTES=0)

    assert scheduler._interval_seconds == 60.0


def test_start_twice_does_not_spawn_a_second_thread(temp_settings: Settings) -> None:
    scheduler = _scheduler(temp_settings, _FakeManager(), AUTO_SYNC_INITIAL_DELAY_SECONDS=30)

    scheduler.start()
    first = scheduler._thread
    scheduler.start()
    try:
        assert scheduler._thread is first
    finally:
        scheduler.stop()


# ---------------------------------------------------------------------------
# SyncJobManager yardımcıları
# ---------------------------------------------------------------------------


def _patch_google(monkeypatch: pytest.MonkeyPatch, *, gmail: bool, drive: bool) -> None:
    status = SimpleNamespace(
        connected=gmail or drive, gmail_authorized=gmail, drive_authorized=drive
    )
    monkeypatch.setattr(
        sync_jobs, "get_google_auth_manager", lambda: SimpleNamespace(get_status=lambda: status)
    )


def _outlook(connected: bool) -> Any:
    return SimpleNamespace(get_status=lambda: SimpleNamespace(connected=connected))


@pytest.mark.parametrize(
    ("gmail", "drive", "outlook", "expected"),
    [
        (False, False, False, False),
        (True, False, False, True),
        (False, True, False, True),
        (False, False, True, True),
    ],
)
def test_has_connected_sources(
    monkeypatch: pytest.MonkeyPatch, gmail: bool, drive: bool, outlook: bool, expected: bool
) -> None:
    _patch_google(monkeypatch, gmail=gmail, drive=drive)
    manager = SyncJobManager(outlook_connector=_outlook(outlook))

    assert manager.has_connected_sources() is expected


def test_old_finished_jobs_are_pruned_but_running_jobs_are_kept() -> None:
    manager = SyncJobManager()

    def job(i: int, status: str) -> dict[str, Any]:
        return {"job_id": f"j{i:03d}", "status": status, "started_at": f"2026-12-09T10:{i:02d}:00"}

    total = MAX_KEPT_FINISHED_JOBS + 5
    for i in range(total):
        manager._jobs[f"j{i:03d}"] = job(i, "completed")
    manager._jobs["running"] = {**job(0, "running"), "job_id": "running"}

    manager._prune_finished_jobs_unlocked()

    finished = [j for j in manager._jobs.values() if j["status"] == "completed"]
    assert len(finished) == MAX_KEPT_FINISHED_JOBS
    assert "j000" not in manager._jobs  # en eski silindi
    assert f"j{total - 1:03d}" in manager._jobs  # en yeni korundu
    assert "running" in manager._jobs


# ---------------------------------------------------------------------------
# Uygulama yaşam döngüsüne bağlantı
# ---------------------------------------------------------------------------


class _Recorder:
    def __init__(self, events: list[str], name: str) -> None:
        self._events = events
        self._name = name

    def start(self) -> None:
        self._events.append(f"{self._name}:start")

    def stop(self) -> None:
        self._events.append(f"{self._name}:stop")

    start_watcher = start
    stop_watcher = stop


def _run_app(monkeypatch: pytest.MonkeyPatch, cfg: Settings, *, background: bool) -> list[str]:
    from fastapi.testclient import TestClient

    from rag_assistant import main

    events: list[str] = []
    monkeypatch.setattr(main, "AutoSyncScheduler", lambda _cfg: _Recorder(events, "auto_sync"))
    monkeypatch.setattr(main, "get_desktop_watcher_service", lambda: _Recorder(events, "desktop"))

    with TestClient(main.create_app(cfg, enable_background_tasks=background)):
        pass
    return events


def test_app_starts_and_stops_auto_sync_with_the_lifespan(
    monkeypatch: pytest.MonkeyPatch, temp_settings: Settings
) -> None:
    events = _run_app(monkeypatch, temp_settings, background=True)

    assert "auto_sync:start" in events
    assert events.index("auto_sync:start") < events.index("auto_sync:stop")


def test_auto_sync_can_be_disabled(
    monkeypatch: pytest.MonkeyPatch, temp_settings: Settings
) -> None:
    cfg = temp_settings.model_copy(update={"AUTO_SYNC_ENABLED": False})

    assert not any(e.startswith("auto_sync") for e in _run_app(monkeypatch, cfg, background=True))


def test_no_auto_sync_when_background_tasks_are_off(
    monkeypatch: pytest.MonkeyPatch, temp_settings: Settings
) -> None:
    assert _run_app(monkeypatch, temp_settings, background=False) == []
