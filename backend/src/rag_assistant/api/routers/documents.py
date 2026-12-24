"""Belge yükleme, kaynak listeleme, kategori güncelleme ve silme router'ı."""

from __future__ import annotations

import logging

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from rag_assistant.core.settings import settings
from rag_assistant.rag.text_utils import clean_for_reading, display_title
from rag_assistant.rag.vector_store import get_vector_store_manager
from rag_assistant.schemas import (
    SourceCategoryUpdateRequest,
    SourceCategoryUpdateResponse,
    SourceContentResponse,
    SourceDeleteResponse,
    SourcesResponse,
    UploadResponse,
)
from rag_assistant.services.ingestion import get_ingestion_service

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Documents"])


@router.post("/upload", response_model=UploadResponse, summary="Yerel dosya yükle ve indeksle")
async def upload_file(
    file: UploadFile = File(..., description="PDF, TXT, MD, DOCX, PPTX, XLSX veya CSV dosyası"),
    category: str = Form(default=settings.DEFAULT_CATEGORY, description="Dosya kategorisi"),
) -> UploadResponse:
    return await get_ingestion_service().ingest_local_upload(file=file, category=category)


@router.get("/sources", response_model=SourcesResponse, summary="İndekslenmiş kaynakları listele")
async def list_sources(
    source_type: str | None = Query(default=None),
    category: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    offset: int = Query(default=0, ge=0),
    limit: int | None = Query(default=None, ge=1, le=500),
) -> SourcesResponse:
    manager = get_vector_store_manager()
    try:
        return await run_in_threadpool(
            manager.list_sources,
            source_type=source_type,
            category=category,
            q=q,
            offset=offset,
            limit=limit,
        )
    except Exception as exc:
        logger.exception("Kaynak listesi alınamadı: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Kaynaklar listelenirken hata oluştu: {exc}",
        ) from exc


@router.get(
    "/sources/{content_hash}/content",
    response_model=SourceContentResponse,
    summary="Bir kaynağın tam içeriğini getir",
)
async def get_source_content(content_hash: str) -> SourceContentResponse:
    manager = get_vector_store_manager()
    data = await run_in_threadpool(manager.get_source_content, content_hash)
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Belge veya e-posta bulunamadı."
        )
    data["filename"] = display_title(data["filename"], data["source_type"])
    data["content"] = clean_for_reading(data["content"])
    return SourceContentResponse(**data)


@router.patch(
    "/sources/{content_hash}/category",
    response_model=SourceCategoryUpdateResponse,
    summary="Bir kaynağın kategorisini güncelle",
)
async def update_source_category(
    content_hash: str,
    request: SourceCategoryUpdateRequest,
) -> SourceCategoryUpdateResponse:
    normalized_cat = request.category.strip()
    if not normalized_cat:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Kategori adı boş olamaz."
        )

    manager = get_vector_store_manager()
    try:
        updated_chunks = await run_in_threadpool(
            manager.update_source_category,
            content_hash,
            normalized_cat,
        )
    except Exception as exc:
        logger.exception("Kategori güncelleme hatası: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Kategori güncellenemedi: {exc}",
        ) from exc

    if updated_chunks == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Güncellenecek belge bulunamadı."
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
    summary="İndekslenmiş bir belgeyi sil",
)
async def delete_source(content_hash: str) -> SourceDeleteResponse:
    manager = get_vector_store_manager()
    deleted_chunks = await run_in_threadpool(manager.delete_by_content_hash, content_hash)
    if deleted_chunks == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Silinecek belge bulunamadı."
        )
    return SourceDeleteResponse(
        content_hash=content_hash,
        deleted_chunks=deleted_chunks,
        message="Belge bilgi tabanından kaldırıldı.",
    )
