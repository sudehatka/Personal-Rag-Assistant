"""ChromaDB vektör veritabanı yönetimi, embedding ve hash bazlı tekrar önleme (deduplication)."""

from __future__ import annotations

import threading
from functools import lru_cache
from typing import Any

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_ollama import OllamaEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from rag_assistant.core.activity import wait_until_idle
from rag_assistant.core.settings import Settings, settings
from rag_assistant.schemas import SourcesResponse, SourceSummary

# SQLite tek sorguda sınırlı sayıda değişken kabul eder: ~32 bin parçayı aşan bir koleksiyonda
# limitsiz `get()` "too many SQL variables" hatasıyla çöker. Bu yüzden her okuma sayfalanır.
_PAGE_SIZE = 5000
_DELETE_BATCH = 500


def _merge_overlapping(parts: list[str]) -> str:
    """Ardışık parçaların örtüşen (chunk_overlap) kısımlarını tekrar etmeden birleştirir."""
    merged = ""
    for raw in parts:
        part = raw.strip()
        if not part:
            continue
        if not merged:
            merged = part
            continue
        window = min(len(merged), len(part), 400)
        size = next((n for n in range(window, 14, -1) if merged.endswith(part[:n])), 0)
        merged = merged + part[size:] if size else f"{merged}\n{part}"
    return merged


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
        self._store_lock = threading.Lock()
        self._corpus_version: int = 0
        self._sources_cache: tuple[int, dict[str, Any]] | None = None
        self._corpus: dict[str, Document] = {}
        self._corpus_loaded_version: int = -1
        self._corpus_lock = threading.Lock()

    def _get_paged(
        self, *, where: dict[str, Any] | None = None, include: list[str] | None = None
    ) -> dict[str, list[Any]]:
        """Koleksiyonu sayfa sayfa okuyup tek sonuç olarak döner (büyük indekslerde güvenli)."""
        fields = include or []
        merged: dict[str, list[Any]] = {"ids": [], **{name: [] for name in fields}}
        offset = 0
        while True:
            kwargs: dict[str, Any] = {"include": fields, "limit": _PAGE_SIZE, "offset": offset}
            if where is not None:
                kwargs["where"] = where
            page = self.store._collection.get(**kwargs)
            ids = page.get("ids") or []
            merged["ids"].extend(ids)
            for name in fields:
                merged[name].extend(page.get(name) or [])
            if len(ids) < _PAGE_SIZE:
                return merged
            offset += _PAGE_SIZE

    def _delete_ids(self, ids: list[str]) -> None:
        for start in range(0, len(ids), _DELETE_BATCH):
            self.store._collection.delete(ids=ids[start : start + _DELETE_BATCH])

    @property
    def corpus_version(self) -> int:
        """İndeks değiştiğinde artan sürüm sayacı (hibrit arama önbelleği için)."""
        return self._corpus_version

    def _bump_version(self) -> None:
        self._corpus_version += 1
        self._sources_cache = None

    @property
    def store(self) -> Chroma:
        """Kalıcı ChromaDB istemcisini lazy olarak başlatır ve döner."""
        # Açılışta arama ısıtması ile masaüstü taraması aynı anda ister; istemci bir kez kurulur
        if self._store is None:
            with self._store_lock:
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

    def _prepare_chunks(
        self, documents: list[Document], content_hash: str
    ) -> tuple[list[Document], list[str]]:
        """Dokümanları parçalar; standart metadata ve kararlı parça kimlikleri üretir."""
        chunks = self._splitter.split_documents(documents)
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

        return sanitized_chunks, ids

    def existing_content_hashes(self, hashes: list[str]) -> set[str]:
        """Verilen özetlerden veritabanında zaten bulunanları tek sorguda döner."""
        cleaned = [h for h in {h for h in hashes if h}]
        found: set[str] = set()
        # Chroma/SQLite değişken limitine takılmamak için parçalı sorgula
        for start in range(0, len(cleaned), 200):
            part = cleaned[start : start + 200]
            raw = self.store._collection.get(
                where={"content_hash": {"$in": part}},
                include=["metadatas"],
            )
            for meta in raw.get("metadatas") or []:
                if meta and meta.get("content_hash"):
                    found.add(str(meta["content_hash"]))
        return found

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

        sanitized_chunks, ids = self._prepare_chunks(documents, content_hash)
        if not sanitized_chunks:
            return False, 0

        self._embed_and_store(sanitized_chunks, ids)
        self._remember_added(ids, sanitized_chunks)
        return True, len(sanitized_chunks)

    def _embed_and_store(self, chunks: list[Document], ids: list[str], batch: int = 16) -> None:
        """Büyük dosyaları küçük partilerle vektörleştirir, hepsi hazır olunca birlikte yazar.

        Böylece arada sorulan soru beklemez ve yarıda kesilen dosya eksik kaydedilmez.
        """
        if len(chunks) <= batch:
            self.store.add_documents(documents=chunks, ids=ids)
            return
        texts = [chunk.page_content for chunk in chunks]
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch):
            wait_until_idle()
            vectors.extend(self._embeddings.embed_documents(texts[start : start + batch]))
        for start in range(0, len(texts), _DELETE_BATCH):
            end = start + _DELETE_BATCH
            self.store._collection.upsert(
                ids=ids[start:end],
                documents=texts[start:end],
                metadatas=[dict(chunk.metadata) for chunk in chunks[start:end]],
                embeddings=vectors[start:end],
            )

    def add_document_groups(
        self, groups: list[list[Document]], *, embed_batch_size: int = 16
    ) -> tuple[int, int, int]:
        """Birden fazla kaynağı (mail/belge) tek seferde, toplu embedding ile indeksler.

        Her grup tek bir kaynağa (aynı content_hash) ait dokümanlardır.

        Returns:
            (indexed_sources, chunks_added, duplicate_sources)
        """
        groups = [g for g in groups if g]
        if not groups:
            return 0, 0, 0

        hashes = [str(g[0].metadata.get("content_hash", "")) for g in groups]
        existing = self.existing_content_hashes(hashes)

        all_chunks: list[Document] = []
        all_ids: list[str] = []
        indexed_sources = 0
        duplicates = 0
        seen_in_batch: set[str] = set()

        for group, chash in zip(groups, hashes, strict=True):
            if chash and (chash in existing or chash in seen_in_batch):
                duplicates += 1
                continue
            chunks, ids = self._prepare_chunks(group, chash)
            if not chunks:
                continue
            if chash:
                seen_in_batch.add(chash)
            all_chunks.extend(chunks)
            all_ids.extend(ids)
            indexed_sources += 1

        for start in range(0, len(all_chunks), embed_batch_size):
            wait_until_idle()
            self.store.add_documents(
                documents=all_chunks[start : start + embed_batch_size],
                ids=all_ids[start : start + embed_batch_size],
            )
        if all_chunks:
            self._remember_added(all_ids, all_chunks)
        return indexed_sources, len(all_chunks), duplicates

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
        matched = self._get_paged(
            where={"source_type": normalized},
            include=[],
        )
        ids: list[str] = list(matched.get("ids") or [])
        if not ids:
            return 0
        self._delete_ids(ids)
        self._bump_version()
        return len(ids)

    def update_source_category(self, content_hash: str, new_category: str) -> int:
        """Verilen content_hash değerine ait tüm parçaların kategori bilgisini günceller."""
        normalized_hash = content_hash.strip()
        normalized_cat = new_category.strip()
        if not normalized_hash or not normalized_cat:
            return 0

        return self.update_source_metadata(normalized_hash, {"category": normalized_cat})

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
        self._delete_ids(ids)
        self._bump_version()
        return len(ids)

    def get_existing_metadata_values(self, source_type: str, key: str) -> set[str]:
        """Belirli source_type içinde daha önce indekslenmiş metadata kimliklerini döner."""
        wanted = source_type.strip()
        values = {
            str(doc.metadata.get(key) or "").strip()
            for doc in self._load_corpus()
            if doc.metadata.get("source_type") == wanted
        }
        return values - {""}

    def get_source_content(self, content_hash: str) -> dict[str, Any] | None:
        """Bir content_hash'e ait tüm parçaları chunk_index sırasıyla birleştirip tam metni döner."""
        normalized = content_hash.strip()
        if not normalized:
            return None
        raw = self.store._collection.get(
            where={"content_hash": normalized},
            include=["documents", "metadatas"],
        )
        docs = raw.get("documents") or []
        metas = raw.get("metadatas") or []
        if not docs:
            return None

        paired = sorted(
            zip(docs, metas, strict=False),
            key=lambda pair: int((pair[1] or {}).get("chunk_index") or 0),
        )
        first_meta = dict(paired[0][1] or {})
        pages: dict[int, list[str]] = {}
        for text, meta in paired:
            pages.setdefault(int((meta or {}).get("page") or 0), []).append(str(text or ""))
        full_text = "\n\n".join(_merge_overlapping(parts) for parts in pages.values())
        return {
            "content_hash": normalized,
            "filename": str(first_meta.get("filename", "unknown")),
            "source_type": str(first_meta.get("source_type", "local_file")),
            "category": str(first_meta.get("category", self._settings.DEFAULT_CATEGORY)),
            "upload_date": str(first_meta.get("upload_date", "")),
            "sender": str(first_meta.get("sender") or "") or None,
            "chunk_count": len(paired),
            "content": full_text,
        }

    def get_documents_filtered(
        self,
        *,
        source_types: list[str] | None = None,
        category: str | None = None,
    ) -> list[Document]:
        """Hibrit BM25 ve tarih sıralı arama için filtrelenmiş tüm parçaları döner."""
        wanted = {t.strip() for t in (source_types or []) if t and t.strip()}
        cat = (category or "").strip()
        return [
            doc
            for doc in self._load_corpus()
            if (not wanted or doc.metadata.get("source_type") in wanted)
            and (not cat or doc.metadata.get("category") == cat)
        ]

    def _load_corpus(self) -> list[Document]:
        """Tüm parçaları bellekte tutar; indeks değişince yalnızca yeni/silinen parçaları işler."""
        with self._corpus_lock:
            version = self._corpus_version
            if self._corpus_loaded_version == version:
                return list(self._corpus.values())

            if not self._corpus:
                raw = self._get_paged(include=["documents", "metadatas"])
                self._merge_into_corpus(raw)
            else:
                current = self._get_paged()["ids"]
                current_set = set(current)
                for gone in [i for i in self._corpus if i not in current_set]:
                    del self._corpus[gone]
                missing = [i for i in current if i not in self._corpus]
                for start in range(0, len(missing), _DELETE_BATCH):
                    self._merge_into_corpus(
                        self.store._collection.get(
                            ids=missing[start : start + _DELETE_BATCH],
                            include=["documents", "metadatas"],
                        )
                    )
            self._corpus_loaded_version = version
            return list(self._corpus.values())

    def _remember_added(self, ids: list[str], chunks: list[Document]) -> None:
        """Yeni parçaları bellekteki kopyaya da ekler; indeksi baştan okumak gerekmez."""
        with self._corpus_lock:
            in_sync = bool(self._corpus) and self._corpus_loaded_version == self._corpus_version
            if in_sync:
                self._merge_into_corpus(
                    {
                        "ids": ids,
                        "documents": [chunk.page_content for chunk in chunks],
                        "metadatas": [dict(chunk.metadata) for chunk in chunks],
                    }
                )
            self._bump_version()
            if in_sync:
                self._corpus_loaded_version = self._corpus_version

    def _merge_into_corpus(self, raw: Any) -> None:
        for doc_id, text, meta in zip(
            raw.get("ids") or [],
            raw.get("documents") or [],
            raw.get("metadatas") or [],
            strict=False,
        ):
            if text:
                self._corpus[doc_id] = Document(page_content=str(text), metadata=dict(meta or {}))

    def update_source_metadata(self, content_hash: str, fields: dict[str, Any]) -> int:
        """Bir kaynağın tüm parçalarında verilen metadata alanlarını günceller."""
        raw = self.store._collection.get(
            where={"content_hash": content_hash}, include=["metadatas"]
        )
        ids = list(raw.get("ids") or [])
        if not ids:
            return 0
        metas = [{**(meta or {}), **fields} for meta in raw.get("metadatas") or []]
        self.store._collection.update(ids=ids, metadatas=metas)
        with self._corpus_lock:
            for doc_id in ids:
                self._corpus.pop(doc_id, None)
        self._bump_version()
        return len(ids)

    def _get_sources_snapshot(self) -> dict[str, Any]:
        """Tüm benzersiz kaynakları sürüm bazlı bellek önbelleğiyle döner."""
        cached = self._sources_cache
        if cached is not None and cached[0] == self._corpus_version:
            return cached[1]

        metadatas: list[dict[str, Any]] = [doc.metadata for doc in self._load_corpus()]

        grouped: dict[str, dict[str, Any]] = {}
        categories: set[str] = set()
        source_types: set[str] = set()
        type_counts: dict[str, int] = {}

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
                type_counts[source_type] = type_counts.get(source_type, 0) + 1
            else:
                grouped[key]["chunk_count"] += 1

        summaries = sorted(
            (SourceSummary(**item) for item in grouped.values()),
            key=lambda s: s.upload_date,
            reverse=True,
        )
        snapshot = {
            "total_sources": len(summaries),
            "total_chunks": len(metadatas),
            "categories": sorted(categories),
            "source_types": sorted(source_types),
            "type_counts": type_counts,
            "summaries": summaries,
        }
        self._sources_cache = (self._corpus_version, snapshot)
        return snapshot

    def list_sources(
        self,
        *,
        source_type: str | None = None,
        category: str | None = None,
        q: str | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> SourcesResponse:
        """İndekslenmiş benzersiz kaynakları filtreli ve sayfalı olarak listeler."""
        snap = self._get_sources_snapshot()
        summaries: list[SourceSummary] = snap["summaries"]

        norm_type = (source_type or "").strip()
        norm_cat = (category or "").strip()
        norm_q = (q or "").strip().lower()

        if norm_type or norm_cat or norm_q:
            filtered = [
                s
                for s in summaries
                if (not norm_type or s.source_type == norm_type)
                and (not norm_cat or s.category == norm_cat)
                and (
                    not norm_q
                    or norm_q in s.filename.lower()
                    or norm_q in s.category.lower()
                    or norm_q in s.source_type.lower()
                )
            ]
        else:
            filtered = summaries

        filtered_total = len(filtered)
        safe_offset = max(0, int(offset))
        if limit is not None and limit > 0:
            page = filtered[safe_offset : safe_offset + limit]
            has_more = (safe_offset + len(page)) < filtered_total
        else:
            page = filtered[safe_offset:]
            has_more = False

        return SourcesResponse(
            total_sources=snap["total_sources"],
            total_chunks=snap["total_chunks"],
            categories=snap["categories"],
            source_types=snap["source_types"],
            type_counts=snap["type_counts"],
            filtered_total=filtered_total,
            offset=safe_offset,
            has_more=has_more,
            sources=page,
        )


@lru_cache
def get_vector_store_manager() -> VectorStoreManager:
    """Paylaşılan VectorStoreManager tekil örneğini döner."""
    return VectorStoreManager()
