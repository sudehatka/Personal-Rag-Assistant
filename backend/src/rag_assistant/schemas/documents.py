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
    title: str | None = Field(default=None, description="Ekranda gosterilecek okunur baslik")
    sender: str | None = Field(default=None, description="E-postanin gondereni")
    location: str | None = Field(default=None, description="Yerel dosyanin tam yolu veya klasoru")
    url: str | None = Field(default=None, description="Kaynagin Gmail / Drive baglantisi")
    snippet: str | None = Field(default=None, description="Cevabin dayandigi metin parcasi")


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
    """Indekslenmis kaynaklarin (sayfalanabilir) ozet listesi."""

    total_sources: int
    total_chunks: int
    categories: list[str]
    source_types: list[str]
    type_counts: dict[str, int] = Field(default_factory=dict)
    filtered_total: int = 0
    offset: int = 0
    has_more: bool = False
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


class SourceContentResponse(BaseModel):
    """Bir kaynagin (e-posta veya belge) birlestirilmis tam metni."""

    content_hash: str
    filename: str
    source_type: str
    category: str
    upload_date: str
    sender: str | None = None
    chunk_count: int
    content: str
