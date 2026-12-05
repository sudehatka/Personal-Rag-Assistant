"""Tüm veri kaynakları için soyut connector arayüzü ve kayıt mekanizması.

İleride eklenecek Gmail, Outlook, Google Drive ve LinkedIn gibi kaynaklar
`BaseConnector` sınıfından türetilerek aynı RAG hattına (pipeline) doğrudan bağlanır.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from langchain_core.documents import Document


@dataclass(slots=True)
class RawRecord:
    """Bir veri kaynağından ham olarak çekilen tekil öğe."""

    payload: Any
    filename: str
    category: str
    content_hash: str
    upload_date: str
    extra_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ParsedContent:
    """Ayrıştırılmış metin ve standartlaştırılmış metadata paketi."""

    text: str
    filename: str
    category: str
    content_hash: str
    upload_date: str
    extra_metadata: dict[str, Any] = field(default_factory=dict)


class BaseConnector(ABC):
    """Tüm veri kaynağı bağlayıcıları (connectors) için soyut temel sınıf."""

    source_type: str = "unknown"

    @abstractmethod
    def fetch(self, *args: Any, **kwargs: Any) -> list[RawRecord]:
        """Hedef veri kaynağından ham veriyi çeker."""

    @abstractmethod
    def parse(self, raw_records: list[RawRecord]) -> list[ParsedContent]:
        """Ham veriyi temiz metne ve kaynak metadata bilgisine dönüştürür."""

    def to_documents(self, parsed_items: list[ParsedContent]) -> list[Document]:
        """Ayrıştırılmış içerikleri standart metadata içeren LangChain Document listesine çevirir."""
        documents: list[Document] = []
        for item in parsed_items:
            cleaned_text = item.text.strip()
            if not cleaned_text:
                continue

            metadata: dict[str, Any] = {
                "source_type": self.source_type,
                "category": item.category,
                "filename": item.filename,
                "upload_date": item.upload_date,
                "content_hash": item.content_hash,
            }

            # ChromaDB yalnızca ilkel (str, int, float, bool) metadata tiplerini destekler
            for key, value in item.extra_metadata.items():
                if key not in metadata and isinstance(value, (str, int, float, bool)):
                    metadata[key] = value

            documents.append(Document(page_content=cleaned_text, metadata=metadata))

        return documents

    def load(self, *args: Any, **kwargs: Any) -> list[Document]:
        """fetch -> parse -> to_documents adımlarını sırayla çalıştıran şablon metod."""
        raw_records = self.fetch(*args, **kwargs)
        parsed_items = self.parse(raw_records)
        return self.to_documents(parsed_items)

    @staticmethod
    def compute_sha256(content: bytes) -> str:
        """Verilen byte içeriği için SHA-256 özeti üretir."""
        return hashlib.sha256(content).hexdigest()

    @staticmethod
    def utc_now_iso() -> str:
        """ISO-8601 formatında UTC zaman damgası döner."""
        return datetime.now(timezone.utc).isoformat()


class ConnectorRegistry:
    """Yeni connector'ların dinamik olarak kaydedilip çağrılmasını sağlayan kayıt defteri."""

    _registry: dict[str, type[BaseConnector]] = {}

    @classmethod
    def register(cls, connector_cls: type[BaseConnector]) -> None:
        if not connector_cls.source_type or connector_cls.source_type == "unknown":
            raise ValueError(f"{connector_cls.__name__} geçerli bir 'source_type' tanımlamalıdır.")
        cls._registry[connector_cls.source_type] = connector_cls

    @classmethod
    def get(cls, source_type: str) -> type[BaseConnector]:
        if source_type not in cls._registry:
            raise KeyError(f"Kayıtlı connector bulunamadı: {source_type}")
        return cls._registry[source_type]

    @classmethod
    def list_source_types(cls) -> list[str]:
        return sorted(cls._registry.keys())
