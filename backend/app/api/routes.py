"""FastAPI endpoint'leri: /health, /upload, /chat, /sources."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import queue
import re
from collections import OrderedDict
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, StreamingResponse
from langchain_core.documents import Document

from app.connectors.desktop import get_desktop_watcher_service
from app.connectors.gmail import GmailConnector, get_gmail_connector
from app.connectors.google_auth import get_google_auth_manager
from app.connectors.google_drive import GoogleDriveConnector, get_google_drive_connector
from app.connectors.linkedin import LinkedInConnector
from app.connectors.local_file import LocalFileConnector
from app.connectors.outlook import OutlookConnector, get_outlook_connector
from app.core.chat_store import get_chat_history_store
from app.core.config import settings
from app.models.schemas import (
    ChatRenameRequest,
    ChatRequest,
    ChatResponse,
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
    HealthResponse,
    OllamaHealthStatus,
    OutlookAuthStartRequest,
    OutlookAuthStartResponse,
    OutlookStatusResponse,
    OutlookSyncRequest,
    OutlookSyncResponse,
    SourceCategoryUpdateRequest,
    SourceCategoryUpdateResponse,
    SourceDeleteResponse,
    SourcesResponse,
    StoredChatSession,
    UploadResponse,
)
from app.planner.tasks import handle_planner_message
from app.rag.engine import get_rag_engine
from app.rag.vector_store import get_vector_store_manager

logger = logging.getLogger(__name__)
router = APIRouter(tags=["RAG Assistant"])


def _sanitize_filename(filename: str) -> str:
    """Path traversal riskini önlemek için dosya adını güvenli hale getirir."""
    base_name = Path(filename).name.strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base_name)
    return cleaned or "uploaded_file"


def _is_model_installed(target_model: str, installed_models: list[str]) -> bool:
    """Ollama model adının (etiketli veya :latest) kurulu modeller arasında olup olmadığını kontrol eder."""
    target = target_model.strip().lower()
    normalized = {m.strip().lower() for m in installed_models}
    if target in normalized:
        return True
    if ":" not in target and f"{target}:latest" in normalized:
        return True
    return False


async def _check_ollama_health() -> OllamaHealthStatus:
    """Yerel Ollama API bağlantısını ve gerekli LLM/embedding modellerini denetler."""
    tags_url = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(tags_url)
            response.raise_for_status()
            payload = response.json()

        installed = [
            str(model.get("name", ""))
            for model in payload.get("models", [])
            if model.get("name")
        ]
        return OllamaHealthStatus(
            connected=True,
            base_url=settings.OLLAMA_BASE_URL,
            available_models=sorted(installed),
            llm_model=settings.LLM_MODEL,
            llm_model_ready=_is_model_installed(settings.LLM_MODEL, installed),
            embedding_model=settings.EMBEDDING_MODEL,
            embedding_model_ready=_is_model_installed(settings.EMBEDDING_MODEL, installed),
            error=None,
        )
    except Exception as exc:
        logger.warning("Ollama sağlık kontrolü başarısız: %s", exc)
        return OllamaHealthStatus(
            connected=False,
            base_url=settings.OLLAMA_BASE_URL,
            available_models=[],
            llm_model=settings.LLM_MODEL,
            llm_model_ready=False,
            embedding_model=settings.EMBEDDING_MODEL,
            embedding_model_ready=False,
            error=str(exc),
        )


@router.get("/health", response_model=HealthResponse, summary="Sistem ve Ollama durum kontrolü")
async def health_check() -> HealthResponse:
    """Backend, ChromaDB ve yerel Ollama bağlantı/model durumunu döner."""
    ollama_status = await _check_ollama_health()

    vector_store_ready = False
    indexed_chunks = 0
    try:
        manager = get_vector_store_manager()
        indexed_chunks = await run_in_threadpool(manager.count_chunks)
        vector_store_ready = True
    except Exception as exc:
        logger.exception("ChromaDB sağlık kontrolü hatası: %s", exc)

    overall_ok = (
        ollama_status.connected
        and ollama_status.llm_model_ready
        and ollama_status.embedding_model_ready
        and vector_store_ready
    )

    return HealthResponse(
        status="ok" if overall_ok else "degraded",
        app=settings.APP_NAME,
        version=settings.APP_VERSION,
        ollama=ollama_status,
        vector_store_ready=vector_store_ready,
        indexed_chunks=indexed_chunks,
    )


@router.post("/upload", response_model=UploadResponse, summary="Yerel dosya yükle ve indeksle")
async def upload_file(
    file: UploadFile = File(..., description="PDF, TXT, MD veya DOCX dosyası"),
    category: str = Form(default=settings.DEFAULT_CATEGORY, description="Dosya kategorisi"),
) -> UploadResponse:
    """Dosyayı ./data klasörüne kaydeder, hash kontrolü yapar ve ChromaDB'ye indeksler."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Geçerli bir dosya adı sağlanmalıdır.",
        )

    safe_name = _sanitize_filename(file.filename)
    extension = Path(safe_name).suffix.lower()
    if extension not in settings.ALLOWED_EXTENSIONS:
        supported = ", ".join(settings.ALLOWED_EXTENSIONS)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Desteklenmeyen dosya türü: '{extension}'. Desteklenen uzantılar: {supported}",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Boş dosya yüklenemez.",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Dosya boyutu {settings.MAX_UPLOAD_SIZE_MB} MB sınırını aşıyor.",
        )

    normalized_category = category.strip() or settings.DEFAULT_CATEGORY
    content_hash = LocalFileConnector.compute_sha256(raw_bytes)
    upload_date = LocalFileConnector.utc_now_iso()

    manager = get_vector_store_manager()

    # Aynı içerik daha önce indekslendiyse kopya oluşturma
    already_exists = await run_in_threadpool(manager.has_content_hash, content_hash)
    if already_exists:
        return UploadResponse(
            status="duplicate",
            message="Bu dosya içeriği veritabanında zaten mevcut; tekrar kayıt oluşturulmadı.",
            filename=safe_name,
            category=normalized_category,
            source_type=LocalFileConnector.source_type,
            content_hash=content_hash,
            chunks_added=0,
            upload_date=upload_date,
        )

    # ./data klasörüne güvenli kayıt (aynı isimli farklı içerikleri ezmemek için çakışma kontrolü)
    settings.ensure_directories()
    target_path = settings.DATA_DIR / safe_name
    if target_path.exists():
        stem = Path(safe_name).stem
        target_path = settings.DATA_DIR / f"{stem}_{content_hash[:8]}{extension}"

    target_path.write_bytes(raw_bytes)

    connector = LocalFileConnector()
    try:
        documents = await run_in_threadpool(
            connector.load,
            file_path=target_path,
            category=normalized_category,
            filename=safe_name,
            content_hash=content_hash,
            upload_date=upload_date,
        )
        indexed, chunks_added = await run_in_threadpool(manager.add_documents, documents)
    except ValueError as exc:
        target_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        target_path.unlink(missing_ok=True)
        logger.exception("Dosya indeksleme sırasında hata oluştu: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Dosya indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                f"'{settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                f"Hata: {exc}"
            ),
        ) from exc

    if not indexed:
        target_path.unlink(missing_ok=True)
        return UploadResponse(
            status="duplicate",
            message="Bu dosya içeriği veritabanında zaten mevcut; tekrar kayıt oluşturulmadı.",
            filename=safe_name,
            category=normalized_category,
            source_type=LocalFileConnector.source_type,
            content_hash=content_hash,
            chunks_added=0,
            upload_date=upload_date,
        )

    return UploadResponse(
        status="indexed",
        message=f"'{safe_name}' başarıyla kaydedildi ve {chunks_added} parça halinde indekslendi.",
        filename=safe_name,
        category=normalized_category,
        source_type=LocalFileConnector.source_type,
        content_hash=content_hash,
        chunks_added=chunks_added,
        upload_date=upload_date,
    )


@router.post(
    "/connectors/linkedin/upload",
    response_model=UploadResponse,
    summary="LinkedIn ZIP/CSV veri arşivini yükle ve indeksle",
)
async def upload_linkedin_archive(
    file: UploadFile = File(..., description="LinkedIn ZIP arşivi veya tekil CSV dosyası"),
    category: str = Form(
        default=settings.LINKEDIN_DEFAULT_CATEGORY,
        description="Opsiyonel kategori (varsayılan: iş)",
    ),
) -> UploadResponse:
    """LinkedIn ZIP veya CSV dosyasını ./data/linkedin/ altına kaydedip ChromaDB'ye indeksler."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Geçerli bir dosya adı sağlanmalıdır.",
        )

    safe_name = _sanitize_filename(file.filename)
    extension = Path(safe_name).suffix.lower()
    if extension not in settings.LINKEDIN_ALLOWED_EXTENSIONS:
        supported = ", ".join(settings.LINKEDIN_ALLOWED_EXTENSIONS)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Desteklenmeyen LinkedIn dosya türü: '{extension}'. "
                f"Desteklenen uzantılar: {supported}"
            ),
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Boş dosya yüklenemez.",
        )

    max_bytes = settings.MAX_LINKEDIN_UPLOAD_SIZE_MB * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"LinkedIn arşivi {settings.MAX_LINKEDIN_UPLOAD_SIZE_MB} MB sınırını aşıyor.",
        )

    normalized_category = category.strip() or settings.LINKEDIN_DEFAULT_CATEGORY
    content_hash = LinkedInConnector.compute_sha256(raw_bytes)
    upload_date = LinkedInConnector.utc_now_iso()

    manager = get_vector_store_manager()

    # Aynı content_hash daha önce indekslendiyse kopya oluşturma
    already_exists = await run_in_threadpool(manager.has_content_hash, content_hash)
    if already_exists:
        return UploadResponse(
            status="duplicate",
            message="Bu LinkedIn verisi daha önce indekslenmiş; mükerrer kayıt oluşturulmadı.",
            filename=safe_name,
            category=normalized_category,
            source_type=LinkedInConnector.source_type,
            content_hash=content_hash,
            chunks_added=0,
            upload_date=upload_date,
        )

    # ./data/linkedin/ klasörüne güvenli kayıt
    settings.ensure_directories()
    linkedin_dir = settings.linkedin_data_dir
    linkedin_dir.mkdir(parents=True, exist_ok=True)
    target_path = linkedin_dir / safe_name
    if target_path.exists():
        stem = Path(safe_name).stem
        target_path = linkedin_dir / f"{stem}_{content_hash[:8]}{extension}"

    target_path.write_bytes(raw_bytes)

    connector = LinkedInConnector()
    try:
        documents = await run_in_threadpool(
            connector.load,
            file_path=target_path,
            category=normalized_category,
            filename=safe_name,
            content_hash=content_hash,
            upload_date=upload_date,
        )
        indexed, chunks_added = await run_in_threadpool(manager.add_documents, documents)
    except ValueError as exc:
        target_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        target_path.unlink(missing_ok=True)
        logger.exception("LinkedIn arşivi indekslenirken hata oluştu: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "LinkedIn arşivi indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                f"'{settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                f"Hata: {exc}"
            ),
        ) from exc

    if not indexed:
        target_path.unlink(missing_ok=True)
        return UploadResponse(
            status="duplicate",
            message="Bu LinkedIn verisi daha önce indekslenmiş; mükerrer kayıt oluşturulmadı.",
            filename=safe_name,
            category=normalized_category,
            source_type=LinkedInConnector.source_type,
            content_hash=content_hash,
            chunks_added=0,
            upload_date=upload_date,
        )

    return UploadResponse(
        status="indexed",
        message=(
            f"LinkedIn verisi '{safe_name}' başarıyla ayrıştırıldı ve "
            f"{chunks_added} parça halinde indekslendi."
        ),
        filename=safe_name,
        category=normalized_category,
        source_type=LinkedInConnector.source_type,
        content_hash=content_hash,
        chunks_added=chunks_added,
        upload_date=upload_date,
    )


@router.get(
    "/connectors/outlook/status",
    response_model=OutlookStatusResponse,
    summary="Outlook bağlantı ve hesap durumu",
)
async def outlook_status() -> OutlookStatusResponse:
    """Yerel MSAL token önbelleği üzerinden Outlook bağlantı durumunu döner."""
    connector = get_outlook_connector()
    return await run_in_threadpool(connector.get_status)


@router.post(
    "/connectors/outlook/auth/start",
    response_model=OutlookAuthStartResponse,
    summary="Outlook MSAL Device Code kimlik doğrulamasını başlat",
)
async def outlook_auth_start(
    request: OutlookAuthStartRequest | None = None,
) -> OutlookAuthStartResponse:
    """Microsoft Device Code Flow başlatır ve arka planda token beklemesini yürütür."""
    connector = get_outlook_connector()
    client_id = request.client_id if request else None
    try:
        return await run_in_threadpool(connector.start_device_flow, client_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Outlook Device Code akışı başlatılamadı: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Microsoft kimlik doğrulaması başlatılamadı: {exc}",
        ) from exc


@router.post(
    "/connectors/outlook/sync",
    response_model=OutlookSyncResponse,
    summary="Outlook e-postalarını Microsoft Graph üzerinden senkronize et",
)
async def outlook_sync(
    request: OutlookSyncRequest | None = None,
) -> OutlookSyncResponse:
    """Son N Outlook e-postasını çeker, HTML içeriğini temizler ve ChromaDB'ye indeksler."""
    payload = request or OutlookSyncRequest()
    normalized_category = payload.category.strip() or settings.OUTLOOK_DEFAULT_CATEGORY

    connector = get_outlook_connector()
    manager = get_vector_store_manager()

    try:
        documents = await run_in_threadpool(
            connector.load,
            limit=payload.limit,
            category=normalized_category,
            query=payload.query,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Outlook e-postaları çekilirken hata oluştu: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Microsoft Graph üzerinden e-postalar alınamadı: {exc}",
        ) from exc

    fetched_count = len(documents)
    indexed_count = 0
    duplicate_count = 0
    total_chunks_added = 0

    try:
        for doc in documents:
            content_hash = str(doc.metadata.get("content_hash", ""))
            if content_hash and await run_in_threadpool(manager.has_content_hash, content_hash):
                duplicate_count += 1
                continue

            indexed, chunks_added = await run_in_threadpool(manager.add_documents, [doc])
            if indexed:
                indexed_count += 1
                total_chunks_added += chunks_added
            else:
                duplicate_count += 1
    except Exception as exc:
        logger.exception("Outlook e-postaları indekslenirken hata oluştu: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Outlook e-postaları indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                f"'{settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                f"Hata: {exc}"
            ),
        ) from exc

    if indexed_count == 0:
        msg = (
            "Gelen kutusunda işlenecek e-posta bulunamadı."
            if fetched_count == 0
            else f"{fetched_count} e-posta kontrol edildi; tümü zaten veritabanında mevcut."
        )
        return OutlookSyncResponse(
            status="no_new_emails",
            message=msg,
            category=normalized_category,
            source_type=OutlookConnector.source_type,
            fetched_count=fetched_count,
            indexed_count=0,
            duplicate_count=duplicate_count,
            chunks_added=0,
        )

    return OutlookSyncResponse(
        status="synced",
        message=(
            f"{indexed_count} yeni Outlook e-postası ({total_chunks_added} parça) "
            f"'{normalized_category}' kategorisinde indekslendi"
            + (f", {duplicate_count} mükerrer atlandı." if duplicate_count else ".")
        ),
        category=normalized_category,
        source_type=OutlookConnector.source_type,
        fetched_count=fetched_count,
        indexed_count=indexed_count,
        duplicate_count=duplicate_count,
        chunks_added=total_chunks_added,
    )


def _render_oauth_callback_html(success: bool, message: str) -> str:
    """Google OAuth geri çağrısı sonrası kullanıcıya güvenli, koyu temalı onay sayfası üretir."""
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
    <div class="hint">Bu sekmeyi kapatıp Kişisel RAG Asistanı uygulamasına dönebilirsiniz.</div>
  </div>
  {auto_close}
</body>
</html>"""


@router.get(
    "/connectors/google/status",
    response_model=GoogleStatusResponse,
    summary="Google (Gmail & Drive) OAuth bağlantı ve yetki durumu",
)
async def google_status() -> GoogleStatusResponse:
    """Yerel token.json üzerinden salt-okunur Google OAuth durumunu döner."""
    auth_manager = get_google_auth_manager()
    return await run_in_threadpool(auth_manager.get_status)


@router.post(
    "/connectors/google/auth/start",
    response_model=GoogleAuthStartResponse,
    summary="Google salt-okunur OAuth 2.0 + PKCE yetkilendirmesini başlat",
)
async def google_auth_start(
    request: GoogleAuthStartRequest | None = None,
) -> GoogleAuthStartResponse:
    """PKCE ve tek kullanımlık state korumasıyla Google OAuth URL'si üretir."""
    payload = request or GoogleAuthStartRequest()
    auth_manager = get_google_auth_manager()
    try:
        return await run_in_threadpool(
            auth_manager.start_oauth_flow,
            payload.include_gmail,
            payload.include_drive,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Google OAuth akışı başlatılamadı: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Google yetkilendirmesi başlatılamadı: {exc}",
        ) from exc


@router.get(
    "/connectors/google/auth/callback",
    response_class=HTMLResponse,
    summary="Google OAuth 2.0 yerel geri çağrı (callback) endpoint'i",
)
async def google_auth_callback(
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> HTMLResponse:
    """Google'dan dönen authorization code'u PKCE ile doğrular ve yerel token.json'a yazar."""
    auth_manager = get_google_auth_manager()
    success, message = await run_in_threadpool(
        auth_manager.handle_oauth_callback,
        state,
        code,
        error,
    )
    return HTMLResponse(
        content=_render_oauth_callback_html(success, message),
        status_code=status.HTTP_200_OK if success else status.HTTP_400_BAD_REQUEST,
    )


@router.post(
    "/connectors/google/disconnect",
    response_model=GoogleDisconnectResponse,
    summary="Google bağlantısını kes, token'ı iptal et ve isteğe bağlı verileri temizle",
)
async def google_disconnect(
    request: GoogleDisconnectRequest | None = None,
) -> GoogleDisconnectResponse:
    """Google OAuth token'ını uzaktan iptal eder, yerel token.json'ı siler ve istenirse ChromaDB kayıtlarını temizler."""
    payload = request or GoogleDisconnectRequest()
    auth_manager = get_google_auth_manager()
    revoked_remote, local_deleted = await run_in_threadpool(
        auth_manager.disconnect,
        payload.revoke_remote,
    )

    purged_chunks = 0
    if payload.purge_gmail_data or payload.purge_drive_data:
        manager = get_vector_store_manager()
        if payload.purge_gmail_data:
            purged_chunks += await run_in_threadpool(
                manager.delete_by_source_type,
                GmailConnector.source_type,
            )
        if payload.purge_drive_data:
            purged_chunks += await run_in_threadpool(
                manager.delete_by_source_type,
                GoogleDriveConnector.source_type,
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


@router.post(
    "/connectors/gmail/sync",
    response_model=GmailSyncResponse,
    summary="Gmail e-postalarını salt-okunur ve gizlilik filtreli senkronize et",
)
async def gmail_sync(
    request: GmailSyncRequest | None = None,
) -> GmailSyncResponse:
    """Son N Gmail e-postasını gizlilik filtreleri ve PII maskeleme ile ChromaDB'ye indeksler."""
    payload = request or GmailSyncRequest()
    normalized_category = payload.category.strip() or settings.GMAIL_DEFAULT_CATEGORY

    connector = get_gmail_connector()
    manager = get_vector_store_manager()

    try:
        documents, load_stats = await run_in_threadpool(
            connector.load_with_stats,
            limit=payload.limit,
            category=normalized_category,
            query=payload.query,
            exclude_promotions=payload.exclude_promotions,
            exclude_security_emails=payload.exclude_security_emails,
            redact_pii=payload.redact_pii,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Gmail e-postaları çekilirken hata oluştu: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Gmail API üzerinden e-postalar alınamadı: {exc}",
        ) from exc

    indexed_count = 0
    duplicate_count = 0
    total_chunks_added = 0

    try:
        for doc in documents:
            content_hash = str(doc.metadata.get("content_hash", ""))
            if content_hash and await run_in_threadpool(manager.has_content_hash, content_hash):
                duplicate_count += 1
                continue

            indexed, chunks_added = await run_in_threadpool(manager.add_documents, [doc])
            if indexed:
                indexed_count += 1
                total_chunks_added += chunks_added
            else:
                duplicate_count += 1
    except Exception as exc:
        logger.exception("Gmail e-postaları indekslenirken hata oluştu: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Gmail e-postaları indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                f"'{settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                f"Hata: {exc}"
            ),
        ) from exc

    if indexed_count == 0:
        if load_stats.fetched_count == 0:
            msg = "Belirtilen filtrelerle eşleşen Gmail e-postası bulunamadı."
        elif duplicate_count == 0 and load_stats.skipped_security_count > 0:
            msg = (
                f"{load_stats.fetched_count} e-posta kontrol edildi; "
                f"{load_stats.skipped_security_count} güvenlik/OTP postası gizlilik filtresiyle atlandı."
            )
        else:
            msg = (
                f"{load_stats.fetched_count} Gmail e-postası kontrol edildi; "
                "yeni indekslenecek e-posta yok."
            )
        return GmailSyncResponse(
            status="no_new_emails",
            message=msg,
            category=normalized_category,
            source_type=GmailConnector.source_type,
            fetched_count=load_stats.fetched_count,
            indexed_count=0,
            duplicate_count=duplicate_count,
            skipped_security_count=load_stats.skipped_security_count,
            redacted_items_count=load_stats.redacted_items_count,
            chunks_added=0,
        )

    notes: list[str] = []
    if duplicate_count:
        notes.append(f"{duplicate_count} mükerrer atlandı")
    if load_stats.skipped_security_count:
        notes.append(f"{load_stats.skipped_security_count} güvenlik/OTP postası dışlandı")
    if load_stats.redacted_items_count:
        notes.append(f"{load_stats.redacted_items_count} postada hassas veri maskelendi")

    suffix = f" ({', '.join(notes)})." if notes else "."
    return GmailSyncResponse(
        status="synced",
        message=(
            f"{indexed_count} yeni Gmail e-postası ({total_chunks_added} parça) "
            f"'{normalized_category}' kategorisinde indekslendi{suffix}"
        ),
        category=normalized_category,
        source_type=GmailConnector.source_type,
        fetched_count=load_stats.fetched_count,
        indexed_count=indexed_count,
        duplicate_count=duplicate_count,
        skipped_security_count=load_stats.skipped_security_count,
        redacted_items_count=load_stats.redacted_items_count,
        chunks_added=total_chunks_added,
    )


@router.post(
    "/connectors/google-drive/sync",
    response_model=GoogleDriveSyncResponse,
    summary="Google Drive belgelerini yalnızca RAM'de okuyup gizlilik filtreli senkronize et",
)
async def google_drive_sync(
    request: GoogleDriveSyncRequest | None = None,
) -> GoogleDriveSyncResponse:
    """Google Drive belgelerini diske ham kopya yazmadan RAM'de ayrıştırır ve ChromaDB'ye indeksler."""
    payload = request or GoogleDriveSyncRequest()
    normalized_category = payload.category.strip() or settings.GOOGLE_DRIVE_DEFAULT_CATEGORY

    connector = get_google_drive_connector()
    manager = get_vector_store_manager()

    try:
        documents, load_stats = await run_in_threadpool(
            connector.load_with_stats,
            limit=payload.limit,
            category=normalized_category,
            query=payload.query,
            only_owned=payload.only_owned,
            redact_pii=payload.redact_pii,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Google Drive belgeleri çekilirken hata oluştu: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Google Drive API üzerinden belgeler alınamadı: {exc}",
        ) from exc

    # Çok sayfalı PDF'lerin tüm sayfalarını aynı dosya grubunda birleştir
    grouped_by_hash: OrderedDict[str, list[Document]] = OrderedDict()
    for doc in documents:
        chash = str(doc.metadata.get("content_hash", "")) or str(id(doc))
        grouped_by_hash.setdefault(chash, []).append(doc)

    indexed_count = 0
    duplicate_count = 0
    total_chunks_added = 0

    try:
        for content_hash, file_docs in grouped_by_hash.items():
            if content_hash and await run_in_threadpool(manager.has_content_hash, content_hash):
                duplicate_count += 1
                continue

            indexed, chunks_added = await run_in_threadpool(manager.add_documents, file_docs)
            if indexed:
                indexed_count += 1
                total_chunks_added += chunks_added
            else:
                duplicate_count += 1
    except Exception as exc:
        logger.exception("Google Drive belgeleri indekslenirken hata oluştu: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Google Drive belgeleri indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                f"'{settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                f"Hata: {exc}"
            ),
        ) from exc

    if indexed_count == 0:
        msg = (
            "Belirtilen filtrelerle eşleşen destekli Google Drive belgesi bulunamadı."
            if load_stats.fetched_count == 0
            else f"{load_stats.fetched_count} Google Drive belgesi kontrol edildi; tümü zaten veritabanında mevcut."
        )
        return GoogleDriveSyncResponse(
            status="no_new_files",
            message=msg,
            category=normalized_category,
            source_type=GoogleDriveConnector.source_type,
            fetched_count=load_stats.fetched_count,
            indexed_count=0,
            duplicate_count=duplicate_count,
            skipped_unsupported_count=load_stats.skipped_unsupported_count,
            skipped_oversized_count=load_stats.skipped_oversized_count,
            redacted_items_count=load_stats.redacted_items_count,
            chunks_added=0,
        )

    notes: list[str] = []
    if duplicate_count:
        notes.append(f"{duplicate_count} mükerrer atlandı")
    if load_stats.skipped_oversized_count:
        notes.append(f"{load_stats.skipped_oversized_count} büyük dosya sınır nedeniyle atlandı")
    if load_stats.redacted_items_count:
        notes.append(f"{load_stats.redacted_items_count} belgede hassas veri maskelendi")

    suffix = f" ({', '.join(notes)})." if notes else "."
    return GoogleDriveSyncResponse(
        status="synced",
        message=(
            f"{indexed_count} yeni Google Drive belgesi ({total_chunks_added} parça) "
            f"'{normalized_category}' kategorisinde indekslendi{suffix}"
        ),
        category=normalized_category,
        source_type=GoogleDriveConnector.source_type,
        fetched_count=load_stats.fetched_count,
        indexed_count=indexed_count,
        duplicate_count=duplicate_count,
        skipped_unsupported_count=load_stats.skipped_unsupported_count,
        skipped_oversized_count=load_stats.skipped_oversized_count,
        redacted_items_count=load_stats.redacted_items_count,
        chunks_added=total_chunks_added,
    )


@router.post("/chat", response_model=ChatResponse, summary="Kaynakçalı RAG sohbet sorgusu")
async def chat(request: ChatRequest) -> ChatResponse:
    """İsteğe bağlı source_type/category filtreleriyle ChromaDB'den bağlam çekip yanıt üretir."""
    # Yapılacaklar / hava durumu komutları belge aramasına gitmeden doğrudan yanıtlanır
    planner_reply = await run_in_threadpool(handle_planner_message, request.query)
    if planner_reply is not None:
        return ChatResponse(
            answer=planner_reply.answer,
            sources=[],
            retrieved_chunks=0,
            filters_applied={},
            planner_updated=planner_reply.updated,
            kind=planner_reply.kind,
        )

    engine = get_rag_engine()
    try:
        return await run_in_threadpool(engine.answer, request)
    except Exception as exc:
        logger.exception("Sohbet yanıtı üretilirken hata oluştu: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Yanıt üretilemedi. Yerel Ollama servisinin çalıştığından ve "
                f"'{settings.LLM_MODEL}' ile '{settings.EMBEDDING_MODEL}' modellerinin "
                f"kurulu olduğundan emin olun. Hata: {exc}"
            ),
        ) from exc


@router.post("/chat/stream", summary="Akışlı (streaming) doğal sohbet ve RAG yanıtı")
async def chat_stream(request: ChatRequest) -> StreamingResponse:
    """İlk kelimeden itibaren token bazlı akışla yanıt döner (NDJSON)."""
    planner_reply = await run_in_threadpool(handle_planner_message, request.query)
    if planner_reply is not None:

        def _planner_gen() -> Iterator[str]:
            yield json.dumps(
                {
                    "type": "meta",
                    "sources": [],
                    "retrieved_chunks": 0,
                    "filters_applied": {},
                    "planner_updated": planner_reply.updated,
                    "kind": planner_reply.kind,
                },
                ensure_ascii=False,
            ) + "\n"
            yield json.dumps(
                {"type": "token", "content": planner_reply.answer},
                ensure_ascii=False,
            ) + "\n"
            yield json.dumps({"type": "done"}, ensure_ascii=False) + "\n"

        return StreamingResponse(
            _planner_gen(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    engine = get_rag_engine()

    async def _rag_gen() -> AsyncIterator[str]:
        try:
            async for event in engine.astream_answer(request):
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception as exc:
            logger.exception("Akışlı sohbet hatası: %s", exc)
            yield json.dumps(
                {
                    "type": "error",
                    "detail": (
                        "Yanıt üretilemedi. Yerel yapay zeka servisinin açık olduğundan "
                        f"emin olun. ({exc})"
                    ),
                },
                ensure_ascii=False,
            ) + "\n"

    return StreamingResponse(
        _rag_gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sources", response_model=SourcesResponse, summary="İndekslenmiş kaynakları listele")
async def list_sources() -> SourcesResponse:
    """ChromaDB'de indekslenmiş benzersiz dosyaları, kaynak türlerini ve kategorilerini döner."""
    manager = get_vector_store_manager()
    try:
        return await run_in_threadpool(manager.list_sources)
    except Exception as exc:
        logger.exception("Kaynak listesi alınırken hata oluştu: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Kaynaklar listelenirken hata oluştu: {exc}",
        ) from exc


@router.patch(
    "/sources/{content_hash}/category",
    response_model=SourceCategoryUpdateResponse,
    summary="Bir kaynağın kategorisini güncelle",
)
async def update_source_category(
    content_hash: str,
    request: SourceCategoryUpdateRequest,
) -> SourceCategoryUpdateResponse:
    """Seçilen belgenin/e-postanın tüm parçalarındaki kategori bilgisini günceller."""
    normalized_cat = request.category.strip()
    if not normalized_cat:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kategori adı boş olamaz.",
        )

    manager = get_vector_store_manager()
    try:
        updated_chunks = await run_in_threadpool(
            manager.update_source_category,
            content_hash,
            normalized_cat,
        )
    except Exception as exc:
        logger.exception("Kaynak kategorisi güncellenirken hata oluştu: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Kategori güncellenemedi: {exc}",
        ) from exc

    if updated_chunks == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Güncellenecek belge bulunamadı.",
        )

    return SourceCategoryUpdateResponse(
        content_hash=content_hash,
        category=normalized_cat,
        updated_chunks=updated_chunks,
        message=f"Kategori '{normalized_cat}' olarak güncellendi.",
    )


@router.delete(
    "/sources/{content_hash}",
    response_model=SourceDeleteResponse,
    summary="İndekslenmiş bir belgeyi/kaynağı sil",
)
async def delete_source(content_hash: str) -> SourceDeleteResponse:
    """Belirtilen content_hash değerine ait tüm parçaları ChromaDB'den kalıcı olarak siler."""
    manager = get_vector_store_manager()
    deleted_chunks = await run_in_threadpool(manager.delete_by_content_hash, content_hash)
    if deleted_chunks == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Silinecek belge bulunamadı.",
        )
    return SourceDeleteResponse(
        content_hash=content_hash,
        deleted_chunks=deleted_chunks,
        message="Belge bilgi tabanından kaldırıldı.",
    )


# ---------------------------------------------------------------------------
# Masaüstü & Yerel Klasör Otomatik İzleyici Endpoint'leri
# ---------------------------------------------------------------------------


@router.get(
    "/connectors/desktop/status",
    response_model=DesktopStatusResponse,
    summary="Masaüstü otomatik izleyici durumu",
)
async def desktop_status() -> DesktopStatusResponse:
    service = get_desktop_watcher_service()
    return DesktopStatusResponse(**(await run_in_threadpool(service.get_status)))


@router.put(
    "/connectors/desktop/config",
    response_model=DesktopStatusResponse,
    summary="Masaüstü izleyici ayarlarını güncelle",
)
async def desktop_update_config(
    request: DesktopConfigUpdateRequest,
) -> DesktopStatusResponse:
    service = get_desktop_watcher_service()
    try:
        updated = await run_in_threadpool(
            service.update_config,
            folders=request.folders,
            auto_watch=request.auto_watch,
            recursive=request.recursive,
            category=request.category,
            redact_pii=request.redact_pii,
        )
        return DesktopStatusResponse(**updated)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/connectors/desktop/sync",
    response_model=DesktopSyncResponse,
    summary="Masaüstü ve izlenen klasörlerdeki tüm belgeleri tara ve indeksle",
)
async def desktop_sync(
    request: DesktopSyncRequest | None = None,
) -> DesktopSyncResponse:
    payload = request or DesktopSyncRequest()
    service = get_desktop_watcher_service()
    try:
        result = await run_in_threadpool(
            service.sync_now,
            category=payload.category,
            redact_pii=payload.redact_pii,
        )
        return DesktopSyncResponse(**result)
    except Exception as exc:
        logger.exception("Masaüstü senkronizasyonu hatası: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Masaüstü belgeleri indekslenemedi: {exc}",
        ) from exc


@router.get(
    "/connectors/desktop/events",
    summary="Masaüstü yeni belge eklendiğinde anlık SSE bildirim akışı",
)
async def desktop_events() -> StreamingResponse:
    """Yeni bir masaüstü belgesi indekslendiği anda tarayıcıya SSE olayı gönderir."""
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


# ---------------------------------------------------------------------------
# Yerel Disk Sohbet Geçmişi Endpoint'leri (./data/chats.json)
# ---------------------------------------------------------------------------


@router.get("/chats", response_model=list[StoredChatSession], summary="Kayıtlı sohbetleri listele")
async def list_chat_sessions() -> list[StoredChatSession]:
    store = get_chat_history_store()
    raw = await run_in_threadpool(store.list_sessions)
    return [StoredChatSession(**item) for item in raw]


@router.put("/chats/{session_id}", response_model=StoredChatSession, summary="Sohbet oturumunu kaydet")
async def save_chat_session(
    session_id: str,
    session: StoredChatSession,
) -> StoredChatSession:
    if session.id != session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Oturum kimliği eşleşmiyor.",
        )
    store = get_chat_history_store()
    saved = await run_in_threadpool(store.upsert_session, session.model_dump())
    return StoredChatSession(**saved)


@router.patch("/chats/{session_id}", response_model=StoredChatSession, summary="Sohbet başlığını düzenle")
async def rename_chat_session(
    session_id: str,
    request: ChatRenameRequest,
) -> StoredChatSession:
    store = get_chat_history_store()
    try:
        updated = await run_in_threadpool(store.rename_session, session_id, request.title)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sohbet bulunamadı.")
    return StoredChatSession(**updated)


@router.delete("/chats/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Sohbeti sil")
async def delete_chat_session(session_id: str) -> None:
    store = get_chat_history_store()
    await run_in_threadpool(store.delete_session, session_id)
