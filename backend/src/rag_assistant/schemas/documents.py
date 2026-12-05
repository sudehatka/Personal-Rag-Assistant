"""Belge, kaynak metadata ve indeksleme semalari."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SourceMetadata(BaseModel):
    """Her dokuman parcasi (chunk) icin standart kaynak metadata semasi."""

    source_type: str = Field(
        ...,
        description="Veri kaynagi turu (local_file, desktop, gmail, google_drive, outlook, linkedin)",
    )
    category: str = Field(default="genel", description="Icerik kategorisi")
    filename: str = Field(..., description="Kaynak dosya veya belge adi")
    upload_date: str = Field(..., description="ISO-8601 UTC yuklenme tarihi")
    content_hash: str = Field(..., description="Icerigin SHA-256 ozeti")
    page: int | None = Field(default=None, description="Varsa sayfa veya slayt numarasi")
    chunk_index: int | None = Field(default=None, description="Belge icindeki parca sirasi")


class UploadResponse(BaseModel):
    """Dosya yukleme ve indeksleme yaniti."""

    status: Literal["indexed", "duplicate"]
    message: str
    filename: str
    category: str
    source_type: str
    content_hash: str
    chunks_added: int
    upload_date: str


class SourceSummary(BaseModel):
    """Veritabaninda indekslenmis benzersiz bir kaynagin ozeti."""

    source_type: str
    category: str
    filename: str
    upload_date: str
    content_hash: str
    chunk_count: int


class SourcesResponse(BaseModel):
    """Indekslenmis tum kaynaklarin ozet listesi."""

    total_sources: int
    total_chunks: int
    categories: list[str]
    source_types: list[str]
    sources: list[SourceSummary]


class SourceCategoryUpdateRequest(BaseModel):
    """Mevcut bir kaynagin kategori bilgisini guncelleme istegi."""

    category: str = Field(..., min_length=1, max_length=60, description="Yeni kategori adi")


class SourceCategoryUpdateResponse(BaseModel):
    """Kaynak kategori guncelleme sonucu."""

    content_hash: str
    category: str
    updated_chunks: int
    message: str


class SourceDeleteResponse(BaseModel):
    """Tekil kaynak silme sonucu."""

    content_hash: str
    deleted_chunks: int
    message: str
