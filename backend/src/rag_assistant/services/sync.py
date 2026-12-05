"""Dis veri kaynaklari (Outlook, Gmail, Google Drive, Desktop) senkronizasyon servisi."""

from __future__ import annotations

import logging
from collections import OrderedDict

from fastapi import HTTPException, status
from fastapi.concurrency import run_in_threadpool
from langchain_core.documents import Document

from rag_assistant.connectors.desktop import get_desktop_watcher_service
from rag_assistant.connectors.gmail import GmailConnector, get_gmail_connector
from rag_assistant.connectors.google_drive import GoogleDriveConnector, get_google_drive_connector
from rag_assistant.connectors.outlook import OutlookConnector, get_outlook_connector
from rag_assistant.core.metrics import DOCUMENTS_INGESTED_TOTAL, PII_REDACTIONS_TOTAL
from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.vector_store import get_vector_store_manager
from rag_assistant.schemas import (
    DesktopSyncRequest,
    DesktopSyncResponse,
    GmailSyncRequest,
    GmailSyncResponse,
    GoogleDriveSyncRequest,
    GoogleDriveSyncResponse,
    OutlookSyncRequest,
    OutlookSyncResponse,
)

logger = logging.getLogger(__name__)


class SyncService:
    """Connector'lardan gelen belgeleri SHA-256 tekrar kontrolu ile ChromaDB'ye isler."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings

    async def sync_outlook(self, payload: OutlookSyncRequest) -> OutlookSyncResponse:
        normalized_category = payload.category.strip() or self._settings.OUTLOOK_DEFAULT_CATEGORY
        connector = get_outlook_connector()
        manager = get_vector_store_manager()

        try:
            documents = await run_in_threadpool(
                connector.load,
                limit=payload.limit,
                category=normalized_category,
                query=payload.query,
                redact_pii=payload.redact_pii,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Outlook cekme hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Microsoft Graph üzerinden e-postalar alınamadı: {exc}",
            ) from exc

        fetched_count = len(documents)
        indexed_count = 0
        duplicate_count = 0
        redacted_items = 0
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
                    if int(doc.metadata.get("redaction_count", 0)) > 0:
                        redacted_items += 1
                else:
                    duplicate_count += 1
        except Exception as exc:
            logger.exception("Outlook indeksleme hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Outlook e-postaları indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                    f"'{self._settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                    f"Hata: {exc}"
                ),
            ) from exc

        if indexed_count:
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="outlook", status="indexed").inc(
                indexed_count
            )
        if redacted_items:
            PII_REDACTIONS_TOTAL.labels(source_type="outlook").inc(redacted_items)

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
                redacted_items_count=0,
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
            redacted_items_count=redacted_items,
            chunks_added=total_chunks_added,
        )

    async def sync_gmail(self, payload: GmailSyncRequest) -> GmailSyncResponse:
        normalized_category = payload.category.strip() or self._settings.GMAIL_DEFAULT_CATEGORY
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
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Gmail cekme hatasi: %s", type(exc).__name__)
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
            logger.exception("Gmail indeksleme hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Gmail e-postaları indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                    f"'{self._settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                    f"Hata: {exc}"
                ),
            ) from exc

        if indexed_count:
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="gmail", status="indexed").inc(
                indexed_count
            )
        if load_stats.redacted_items_count:
            PII_REDACTIONS_TOTAL.labels(source_type="gmail").inc(load_stats.redacted_items_count)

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

    async def sync_google_drive(self, payload: GoogleDriveSyncRequest) -> GoogleDriveSyncResponse:
        normalized_category = (
            payload.category.strip() or self._settings.GOOGLE_DRIVE_DEFAULT_CATEGORY
        )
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
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Google Drive cekme hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Drive API üzerinden belgeler alınamadı: {exc}",
            ) from exc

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
            logger.exception("Google Drive indeksleme hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Google Drive belgeleri indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                    f"'{self._settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                    f"Hata: {exc}"
                ),
            ) from exc

        if indexed_count:
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="google_drive", status="indexed").inc(
                indexed_count
            )
        if load_stats.redacted_items_count:
            PII_REDACTIONS_TOTAL.labels(source_type="google_drive").inc(
                load_stats.redacted_items_count
            )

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
            notes.append(
                f"{load_stats.skipped_oversized_count} büyük dosya sınır nedeniyle atlandı"
            )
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

    async def sync_desktop(self, payload: DesktopSyncRequest) -> DesktopSyncResponse:
        service = get_desktop_watcher_service()
        try:
            result = await run_in_threadpool(
                service.sync_now,
                category=payload.category,
                redact_pii=payload.redact_pii,
            )
        except Exception as exc:
            logger.exception("Masaustu senkronizasyon hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Masaüstü belgeleri indekslenemedi: {exc}",
            ) from exc

        if result["indexed_count"]:
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="desktop", status="indexed").inc(
                result["indexed_count"]
            )
        if result["redacted_items_count"]:
            PII_REDACTIONS_TOTAL.labels(source_type="desktop").inc(result["redacted_items_count"])
        return DesktopSyncResponse(**result)


def get_sync_service() -> SyncService:
    return SyncService()
