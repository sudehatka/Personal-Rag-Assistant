"""Yerel dosya ve LinkedIn arsiv yukleme/indeksleme is mantigi (IngestionService)."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from rag_assistant.connectors.linkedin import LinkedInConnector
from rag_assistant.connectors.local import LocalFileConnector
from rag_assistant.core.metrics import DOCUMENTS_INGESTED_TOTAL
from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.vector_store import get_vector_store_manager
from rag_assistant.schemas import UploadResponse

logger = logging.getLogger(__name__)


def sanitize_filename(filename: str) -> str:
    """Path traversal riskini onlemek icin dosya adini guvenli hale getirir."""
    base_name = Path(filename).name.strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base_name)
    return cleaned or "uploaded_file"


class IngestionService:
    """Dosya dogrulama, SHA-256 tekrar onleme ve ChromaDB indeksleme orkestratoru."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings

    async def ingest_local_upload(
        self,
        file: UploadFile,
        category: str,
    ) -> UploadResponse:
        if not file.filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Geçerli bir dosya adı sağlanmalıdır.",
            )

        safe_name = sanitize_filename(file.filename)
        extension = Path(safe_name).suffix.lower()
        if extension not in self._settings.ALLOWED_EXTENSIONS:
            supported = ", ".join(self._settings.ALLOWED_EXTENSIONS)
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

        max_bytes = self._settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Dosya boyutu {self._settings.MAX_UPLOAD_SIZE_MB} MB sınırını aşıyor.",
            )

        normalized_category = category.strip() or self._settings.DEFAULT_CATEGORY
        content_hash = LocalFileConnector.compute_sha256(raw_bytes)
        upload_date = LocalFileConnector.utc_now_iso()
        manager = get_vector_store_manager()

        if await run_in_threadpool(manager.has_content_hash, content_hash):
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="local_file", status="duplicate").inc()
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

        self._settings.ensure_directories()
        target_path = self._settings.DATA_DIR / safe_name
        if target_path.exists():
            stem = Path(safe_name).stem
            target_path = self._settings.DATA_DIR / f"{stem}_{content_hash[:8]}{extension}"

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
            logger.exception("Dosya indeksleme hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Dosya indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                    f"'{self._settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                    f"Hata: {exc}"
                ),
            ) from exc

        if not indexed:
            target_path.unlink(missing_ok=True)
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="local_file", status="duplicate").inc()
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

        DOCUMENTS_INGESTED_TOTAL.labels(source_type="local_file", status="indexed").inc()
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

    async def ingest_linkedin_upload(
        self,
        file: UploadFile,
        category: str,
    ) -> UploadResponse:
        if not file.filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Geçerli bir dosya adı sağlanmalıdır.",
            )

        safe_name = sanitize_filename(file.filename)
        extension = Path(safe_name).suffix.lower()
        if extension not in self._settings.LINKEDIN_ALLOWED_EXTENSIONS:
            supported = ", ".join(self._settings.LINKEDIN_ALLOWED_EXTENSIONS)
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

        max_bytes = self._settings.MAX_LINKEDIN_UPLOAD_SIZE_MB * 1024 * 1024
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"LinkedIn arşivi {self._settings.MAX_LINKEDIN_UPLOAD_SIZE_MB} MB sınırını aşıyor.",
            )

        normalized_category = category.strip() or self._settings.LINKEDIN_DEFAULT_CATEGORY
        content_hash = LinkedInConnector.compute_sha256(raw_bytes)
        upload_date = LinkedInConnector.utc_now_iso()
        manager = get_vector_store_manager()

        if await run_in_threadpool(manager.has_content_hash, content_hash):
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="linkedin", status="duplicate").inc()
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

        self._settings.ensure_directories()
        linkedin_dir = self._settings.linkedin_data_dir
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
            logger.exception("LinkedIn arsivi indeksleme hatasi: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "LinkedIn arşivi indekslenemedi. Yerel Ollama servisinin çalıştığından ve "
                    f"'{self._settings.EMBEDDING_MODEL}' embedding modelinin indirildiğinden emin olun. "
                    f"Hata: {exc}"
                ),
            ) from exc

        if not indexed:
            target_path.unlink(missing_ok=True)
            DOCUMENTS_INGESTED_TOTAL.labels(source_type="linkedin", status="duplicate").inc()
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

        DOCUMENTS_INGESTED_TOTAL.labels(source_type="linkedin", status="indexed").inc()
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


def get_ingestion_service() -> IngestionService:
    return IngestionService()
