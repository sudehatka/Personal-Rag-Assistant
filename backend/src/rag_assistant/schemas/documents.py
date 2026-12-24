"""Belge, kaynak metadata ve indeksleme şemaları."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SourceMetadata(BaseModel):
    """Her doküman parçası (chunk) için standart kaynak metadata şeması."""

    source_type: str = Field(
        ...,
        description="Veri kaynağı türü (local_file, desktop, gmail, google_drive, outlook, linkedin)",
    )
    category: str = Field(default="genel", description="İçerik kategorisi")
    filename: str = Field(..., description="Kaynak dosya veya belge adı")
    upload_date: str = Field(..., description="ISO-8601 UTC yüklenme tarihi")
    content_hash: str = Field(..., description="İçeriğin SHA-256 özeti")
    page: int | None = Field(default=None, description="Varsa sayfa veya slayt numarası")
    chunk_index: int | None = Field(default=None, description="Belge içindeki parça sırası")
    title: str | None = Field(default=None, description="Ekranda gösterilecek okunur başlık")
    sender: str | None = Field(default=None, description="E-postanın göndereni")
    location: str | None = Field(default=None, description="Yerel dosyanın tam yolu veya klasörü")
    url: str | None = Field(default=None, description="Kaynağın Gmail / Drive bağlantısı")
    snippet: str | None = Field(default=None, description="Cevabın dayandığı metin parçası")


class UploadResponse(BaseModel):
    """Dosya yükleme ve indeksleme yanıtı."""

    status: Literal["indexed", "duplicate"]
    message: str
    filename: str
    category: str
    source_type: str
    content_hash: str
    chunks_added: int
    upload_date: str


class SourceSummary(BaseModel):
    """Veritabanında indekslenmiş benzersiz bir kaynağın özeti."""

    source_type: str
    category: str
    filename: str
    upload_date: str
    content_hash: str
    chunk_count: int


class SourcesResponse(BaseModel):
    """İndekslenmiş kaynakların (sayfalanabilir) özet listesi."""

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
    """Mevcut bir kaynağın kategori bilgisini güncelleme isteği."""

    category: str = Field(..., min_length=1, max_length=60, description="Yeni kategori adı")


class SourceCategoryUpdateResponse(BaseModel):
    """Kaynak kategori güncelleme sonucu."""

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
    """Bir kaynağın (e-posta veya belge) birleştirilmiş tam metni."""

    content_hash: str
    filename: str
    source_type: str
    category: str
    upload_date: str
    sender: str | None = None
    chunk_count: int
    content: str
