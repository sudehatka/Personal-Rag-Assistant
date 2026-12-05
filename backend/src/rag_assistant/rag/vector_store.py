"""ChromaDB vektör veritabanı yönetimi, embedding ve hash bazlı tekrar önleme (deduplication)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_ollama import OllamaEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from rag_assistant.core.settings import Settings, settings
from rag_assistant.schemas import SourcesResponse, SourceSummary


class VectorStoreManager:
    """Kalıcı ChromaDB koleksiyonunu, chunking ve deduplication işlemlerini yönetir."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings
        self._settings.ensure_directories()

        self._embeddings = OllamaEmbeddings(
            model=self._settings.EMBEDDING_MODEL,
            base_url=self._settings.OLLAMA_BASE_URL,
            keep_alive=self._settings.EMBEDDING_KEEP_ALIVE_SECONDS,
        )
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=self._settings.CHUNK_SIZE,
            chunk_overlap=self._settings.CHUNK_OVERLAP,
            separators=["\n\n", "\n", ". ", " ", ""],
        )
        self._store: Chroma | None = None

    @property
    def store(self) -> Chroma:
        """Kalıcı ChromaDB istemcisini lazy olarak başlatır ve döner."""
        if self._store is None:
            self._store = Chroma(
                collection_name=self._settings.CHROMA_COLLECTION_NAME,
                embedding_function=self._embeddings,
                persist_directory=str(self._settings.CHROMA_DB_DIR),
            )
        return self._store

    def has_content_hash(self, content_hash: str) -> bool:
        """Verilen content_hash değerine sahip kayıt veritabanında zaten varsa True döner."""
        if not content_hash:
            return False
        result = self.store._collection.get(
            where={"content_hash": content_hash},
            limit=1,
            include=[],
        )
        return len(result.get("ids", [])) > 0

    def add_documents(self, documents: list[Document]) -> tuple[bool, int]:
        """Dokümanları parçalar, standart metadata atar ve deduplication yaparak indeksler.

        Returns:
            (indexed, chunks_added): Duplicate ise (False, 0), indekslendiyse (True, parça_sayısı).
        """
        if not documents:
            return False, 0

        content_hash = str(documents[0].metadata.get("content_hash", ""))
        if content_hash and self.has_content_hash(content_hash):
            return False, 0

        chunks = self._splitter.split_documents(documents)
        if not chunks:
            return False, 0

        ids: list[str] = []
        sanitized_chunks: list[Document] = []

        for idx, chunk in enumerate(chunks):
            raw_meta = chunk.metadata or {}
            chunk_hash = str(raw_meta.get("content_hash", content_hash))

            # Zorunlu standart metadata alanlarını garanti altına al
            metadata: dict[str, Any] = {
                "source_type": str(raw_meta.get("source_type", "local_file")),
                "category": str(raw_meta.get("category", self._settings.DEFAULT_CATEGORY)),
                "filename": str(raw_meta.get("filename", "unknown")),
                "upload_date": str(raw_meta.get("upload_date", "")),
                "content_hash": chunk_hash,
                "chunk_index": idx,
            }

            if "page" in raw_meta and raw_meta["page"] is not None:
                metadata["page"] = int(raw_meta["page"])

            # Diğer ilkel tip ek metadata alanlarını koru
            for key, value in raw_meta.items():
                if key not in metadata and isinstance(value, (str, int, float, bool)):
                    metadata[key] = value

            sanitized_chunks.append(Document(page_content=chunk.page_content, metadata=metadata))
            ids.append(f"{chunk_hash}_{idx}")

        self.store.add_documents(documents=sanitized_chunks, ids=ids)
        return True, len(sanitized_chunks)

    @staticmethod
    def build_where_filter(
        source_type: str | None = None,
        category: str | None = None,
    ) -> dict[str, Any] | None:
        """ChromaDB için geçerli metadata where filtresi oluşturur."""
        conditions: list[dict[str, str]] = []
        if source_type and source_type.strip():
            conditions.append({"source_type": source_type.strip()})
        if category and category.strip():
            conditions.append({"category": category.strip()})

        if not conditions:
            return None
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}

    def similarity_search(
        self,
        query: str,
        k: int | None = None,
        source_type: str | None = None,
        category: str | None = None,
    ) -> list[Document]:
        """Metadata filtresi uygulayarak en alakalı k doküman parçasını döner."""
        total = self.count_chunks()
        if total == 0:
            return []

        top_k = min(k or self._settings.RETRIEVAL_K, total)
        where_filter = self.build_where_filter(
            source_type=source_type,
            category=category,
        )

        # Filtreli aramada eşleşen kayıt sayısını aşmamak için ön kontrol
        if where_filter is not None:
            matched = self.store._collection.get(where=where_filter, include=[])
            matched_count = len(matched.get("ids", []))
            if matched_count == 0:
                return []
            top_k = min(top_k, matched_count)

        return self.store.similarity_search(
            query=query,
            k=top_k,
            filter=where_filter,
        )

    def similarity_search_with_score(
        self,
        query: str,
        k: int | None = None,
        source_type: str | None = None,
        category: str | None = None,
        max_distance: float | None = None,
    ) -> list[tuple[Document, float]]:
        """Mesafe puanıyla birlikte en alakalı k doküman parçasını döner (düşük mesafe = yüksek alaka)."""
        total = self.count_chunks()
        if total == 0:
            return []

        top_k = min(k or self._settings.RETRIEVAL_K, total)
        where_filter = self.build_where_filter(
            source_type=source_type,
            category=category,
        )

        if where_filter is not None:
            matched = self.store._collection.get(where=where_filter, include=[])
            matched_count = len(matched.get("ids", []))
            if matched_count == 0:
                return []
            top_k = min(top_k, matched_count)

        results = self.store.similarity_search_with_score(
            query=query,
            k=top_k,
            filter=where_filter,
        )
        if max_distance is not None:
            results = [(doc, score) for doc, score in results if score <= max_distance]
        return results

    def count_chunks(self) -> int:
        """Veritabanındaki toplam chunk sayısını döner."""
        return int(self.store._collection.count())

    def delete_by_source_type(self, source_type: str) -> int:
        """Belirtilen source_type değerine ait tüm vektör parçalarını kalıcı olarak siler."""
        normalized = source_type.strip()
        if not normalized:
            return 0
        matched = self.store._collection.get(
            where={"source_type": normalized},
            include=[],
        )
        ids: list[str] = list(matched.get("ids") or [])
        if not ids:
            return 0
        self.store._collection.delete(ids=ids)
        return len(ids)

    def update_source_category(self, content_hash: str, new_category: str) -> int:
        """Verilen content_hash değerine ait tüm parçaların kategori bilgisini günceller."""
        normalized_hash = content_hash.strip()
        normalized_cat = new_category.strip()
        if not normalized_hash or not normalized_cat:
            return 0

        matched = self.store._collection.get(
            where={"content_hash": normalized_hash},
            include=["metadatas"],
        )
        ids: list[str] = list(matched.get("ids") or [])
        metadatas: list[dict[str, Any]] = list(matched.get("metadatas") or [])
        if not ids:
            return 0

        updated_metadatas: list[dict[str, Any]] = []
        for meta in metadatas:
            next_meta = dict(meta or {})
            next_meta["category"] = normalized_cat
            updated_metadatas.append(next_meta)

        self.store._collection.update(ids=ids, metadatas=updated_metadatas)
        return len(ids)

    def delete_by_content_hash(self, content_hash: str) -> int:
        """Verilen content_hash değerine ait tüm parçaları ChromaDB'den kalıcı olarak siler."""
        normalized = content_hash.strip()
        if not normalized:
            return 0
        matched = self.store._collection.get(
            where={"content_hash": normalized},
            include=[],
        )
        ids: list[str] = list(matched.get("ids") or [])
        if not ids:
            return 0
        self.store._collection.delete(ids=ids)
        return len(ids)

    def list_sources(self) -> SourcesResponse:
        """Veritabanında indekslenmiş benzersiz kaynakları ve kategorilerini listeler."""
        raw = self.store._collection.get(include=["metadatas"])
        metadatas: list[dict[str, Any]] = raw.get("metadatas") or []

        grouped: dict[str, dict[str, Any]] = {}
        categories: set[str] = set()
        source_types: set[str] = set()

        for meta in metadatas:
            if not meta:
                continue
            content_hash = str(meta.get("content_hash", ""))
            filename = str(meta.get("filename", "unknown"))
            category = str(meta.get("category", self._settings.DEFAULT_CATEGORY))
            source_type = str(meta.get("source_type", "local_file"))
            upload_date = str(meta.get("upload_date", ""))

            key = content_hash or f"{source_type}:{category}:{filename}"
            categories.add(category)
            source_types.add(source_type)

            if key not in grouped:
                grouped[key] = {
                    "source_type": source_type,
                    "category": category,
                    "filename": filename,
                    "upload_date": upload_date,
                    "content_hash": content_hash,
                    "chunk_count": 1,
                }
            else:
                grouped[key]["chunk_count"] += 1

        summaries = sorted(
            (SourceSummary(**item) for item in grouped.values()),
            key=lambda s: s.upload_date,
            reverse=True,
        )

        return SourcesResponse(
            total_sources=len(summaries),
            total_chunks=len(metadatas),
            categories=sorted(categories),
            source_types=sorted(source_types),
            sources=summaries,
        )


@lru_cache
def get_vector_store_manager() -> VectorStoreManager:
    """Paylaşılan VectorStoreManager tekil örneğini döner."""
    return VectorStoreManager()
