"""Tum harici veri kaynagi baglayicilari (LinkedIn, Outlook, Google, Gmail, Drive, Desktop) router'i."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import queue
from collections.abc import AsyncIterator

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, StreamingResponse

from rag_assistant.connectors.desktop import get_desktop_watcher_service
from rag_assistant.connectors.gmail import GmailConnector
from rag_assistant.connectors.google_auth import get_google_auth_manager
from rag_assistant.connectors.google_drive import GoogleDriveConnector
from rag_assistant.connectors.outlook import get_outlook_connector
from rag_assistant.core.settings import settings
from rag_assistant.rag.vector_store import get_vector_store_manager
from rag_assistant.schemas import (
    DesktopConfigUpdateRequest,
    DesktopStatusResponse,
    DesktopSyncRequest,
    DesktopSyncResponse,
    GmailSyncRequest,
    GmailSyncResponse,
    GoogleAuthStartRequest,
    GoogleAuthStartResponse,
    GoogleDisconnectRequest,
    GoogleDisconnectResponse,
    GoogleDriveSyncRequest,
    GoogleDriveSyncResponse,
    GoogleStatusResponse,
    OutlookAuthStartRequest,
    OutlookAuthStartResponse,
    OutlookStatusResponse,
    OutlookSyncRequest,
    OutlookSyncResponse,
    SyncJobStartRequest,
    SyncJobState,
    UploadResponse,
)
from rag_assistant.services.ingestion import get_ingestion_service
from rag_assistant.services.sync import get_sync_service
from rag_assistant.services.sync_jobs import get_sync_job_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/connectors", tags=["Connectors"])


def _render_oauth_callback_html(success: bool, message: str) -> str:
    safe_msg = html.escape(message)
    title = "Google Bağlantısı Tamamlandı" if success else "Google Yetkilendirme Hatası"
    badge = "Salt-Okunur OAuth 2.0 + PKCE" if success else "İşlem Tamamlanamadı"
    accent = "#34d399" if success else "#fb7185"
    auto_close = "<script>setTimeout(() => window.close(), 2200);</script>" if success else ""
    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title} · Personal RAG Assistant</title>
  <style>
    body {{
      margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
      background: #09090b; color: #f4f4f5; font-family: system-ui, -apple-system, sans-serif;
      padding: 24px;
    }}
    .card {{
      max-width: 440px; width: 100%; border-radius: 16px; padding: 28px;
      border: 1px solid rgba(255,255,255,0.12); background: rgba(24,24,27,0.85);
      box-shadow: 0 24px 60px rgba(0,0,0,0.6); text-align: center;
    }}
    .badge {{
      display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 11px;
      font-weight: 600; color: {accent}; border: 1px solid {accent}44; background: {accent}14;
      margin-bottom: 14px;
    }}
    h1 {{ margin: 0 0 10px; font-size: 18px; }}
    p {{ margin: 0 0 18px; font-size: 13px; line-height: 1.6; color: #a1a1aa; }}
    .hint {{ font-size: 12px; color: #71717a; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">{badge}</div>
    <h1>{title}</h1>
    <p>{safe_msg}</p>
    <div class="hint">Bu sekmeyi kapatıp Kişisel Asistan uygulamasına dönebilirsiniz.</div>
  </div>
  {auto_close}
</body>
</html>"""


# --- LinkedIn ---


@router.post(
    "/linkedin/upload", response_model=UploadResponse, summary="LinkedIn ZIP/CSV arsivini yukle"
)
async def upload_linkedin_archive(
    file: UploadFile = File(...),
    category: str = Form(default=settings.LINKEDIN_DEFAULT_CATEGORY),
) -> UploadResponse:
    return await get_ingestion_service().ingest_linkedin_upload(file=file, category=category)


# --- Outlook ---


@router.get("/outlook/status", response_model=OutlookStatusResponse)
async def outlook_status() -> OutlookStatusResponse:
    return await run_in_threadpool(get_outlook_connector().get_status)


@router.post("/outlook/auth/start", response_model=OutlookAuthStartResponse)
async def outlook_auth_start(
    request: OutlookAuthStartRequest | None = None,
) -> OutlookAuthStartResponse:
    client_id = request.client_id if request else None
    try:
        return await run_in_threadpool(get_outlook_connector().start_device_flow, client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Outlook Device Code hatasi: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Microsoft kimlik doğrulaması başlatılamadı: {exc}",
        ) from exc


@router.post("/outlook/sync", response_model=OutlookSyncResponse)
async def outlook_sync(request: OutlookSyncRequest | None = None) -> OutlookSyncResponse:
    return await get_sync_service().sync_outlook(request or OutlookSyncRequest())


# --- Google OAuth + Gmail + Google Drive ---


@router.get("/google/status", response_model=GoogleStatusResponse)
async def google_status() -> GoogleStatusResponse:
    return await run_in_threadpool(get_google_auth_manager().get_status)


@router.post("/google/auth/start", response_model=GoogleAuthStartResponse)
async def google_auth_start(
    request: GoogleAuthStartRequest | None = None,
) -> GoogleAuthStartResponse:
    payload = request or GoogleAuthStartRequest()
    try:
        return await run_in_threadpool(
            get_google_auth_manager().start_oauth_flow,
            payload.include_gmail,
            payload.include_drive,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Google OAuth baslatilamadi: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Google yetkilendirmesi başlatılamadı: {exc}",
        ) from exc


@router.get("/google/auth/callback", response_class=HTMLResponse)
async def google_auth_callback(
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> HTMLResponse:
    success, message = await run_in_threadpool(
        get_google_auth_manager().handle_oauth_callback,
        state,
        code,
        error,
    )
    return HTMLResponse(
        content=_render_oauth_callback_html(success, message),
        status_code=status.HTTP_200_OK if success else status.HTTP_400_BAD_REQUEST,
    )


@router.post("/google/disconnect", response_model=GoogleDisconnectResponse)
async def google_disconnect(
    request: GoogleDisconnectRequest | None = None,
) -> GoogleDisconnectResponse:
    payload = request or GoogleDisconnectRequest()
    revoked_remote, local_deleted = await run_in_threadpool(
        get_google_auth_manager().disconnect,
        payload.revoke_remote,
    )
    purged_chunks = 0
    if payload.purge_gmail_data or payload.purge_drive_data:
        manager = get_vector_store_manager()
        if payload.purge_gmail_data:
            purged_chunks += await run_in_threadpool(
                manager.delete_by_source_type, GmailConnector.source_type
            )
        if payload.purge_drive_data:
            purged_chunks += await run_in_threadpool(
                manager.delete_by_source_type, GoogleDriveConnector.source_type
            )

    parts = ["Google bağlantısı sonlandırıldı"]
    if revoked_remote:
        parts.append("token Google sunucusundan iptal edildi")
    if local_deleted:
        parts.append("yerel token.json güvenli biçimde silindi")
    if purged_chunks > 0:
        parts.append(f"{purged_chunks} indekslenmiş vektör parçası kalıcı olarak kaldırıldı")

    return GoogleDisconnectResponse(
        status="disconnected",
        revoked_remote=revoked_remote,
        local_token_deleted=local_deleted,
        purged_chunks=purged_chunks,
        message=", ".join(parts) + ".",
    )


@router.post("/gmail/sync", response_model=GmailSyncResponse)
async def gmail_sync(request: GmailSyncRequest | None = None) -> GmailSyncResponse:
    return await get_sync_service().sync_gmail(request or GmailSyncRequest())


@router.post("/google-drive/sync", response_model=GoogleDriveSyncResponse)
async def google_drive_sync(
    request: GoogleDriveSyncRequest | None = None,
) -> GoogleDriveSyncResponse:
    return await get_sync_service().sync_google_drive(request or GoogleDriveSyncRequest())


# --- Desktop Folder Watcher ---


@router.get("/desktop/status", response_model=DesktopStatusResponse)
async def desktop_status() -> DesktopStatusResponse:
    return DesktopStatusResponse(
        **(await run_in_threadpool(get_desktop_watcher_service().get_status))
    )


@router.put("/desktop/config", response_model=DesktopStatusResponse)
async def desktop_update_config(request: DesktopConfigUpdateRequest) -> DesktopStatusResponse:
    try:
        updated = await run_in_threadpool(
            get_desktop_watcher_service().update_config,
            folders=request.folders,
            auto_watch=request.auto_watch,
            recursive=request.recursive,
            category=request.category,
            redact_pii=request.redact_pii,
        )
        return DesktopStatusResponse(**updated)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/desktop/sync", response_model=DesktopSyncResponse)
async def desktop_sync(request: DesktopSyncRequest | None = None) -> DesktopSyncResponse:
    return await get_sync_service().sync_desktop(request or DesktopSyncRequest())


@router.get("/desktop/events")
async def desktop_events() -> StreamingResponse:
    service = get_desktop_watcher_service()

    async def _event_stream() -> AsyncIterator[str]:
        sub = service.subscribe()
        idle_ticks = 0
        try:
            yield f"data: {json.dumps({'type': 'connected'}, ensure_ascii=False)}\n\n"
            while True:
                try:
                    event = sub.get_nowait()
                    idle_ticks = 0
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    await asyncio.sleep(0.5)
                    idle_ticks += 1
                    if idle_ticks >= 40:
                        idle_ticks = 0
                        yield ": keepalive\n\n"
        finally:
            service.unsubscribe(sub)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# --- Arka Plan Toplu Senkronizasyon Isleri (Gmail / Outlook / Google Drive) ---


@router.post("/jobs/start", response_model=SyncJobState)
async def start_sync_job(request: SyncJobStartRequest) -> SyncJobState:
    return get_sync_job_manager().start_job(request)


@router.get("/jobs", response_model=list[SyncJobState])
async def list_sync_jobs() -> list[SyncJobState]:
    return get_sync_job_manager().list_jobs()


@router.get("/jobs/{job_id}", response_model=SyncJobState)
async def get_sync_job(job_id: str) -> SyncJobState:
    job = get_sync_job_manager().get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Senkronizasyon işi bulunamadı."
        )
    return job


@router.post("/jobs/{job_id}/cancel", response_model=SyncJobState)
async def cancel_sync_job(job_id: str) -> SyncJobState:
    job = get_sync_job_manager().cancel_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Senkronizasyon işi bulunamadı."
        )
    return job
