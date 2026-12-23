"""Toplu indeksleme, sayfali list_sources onbellegi ve arka plan sync isleri testleri."""

from __future__ import annotations

import threading
import time
from typing import Any

from langchain_core.documents import Document

from rag_assistant.rag.vector_store import VectorStoreManager
from rag_assistant.schemas import SyncJobStartRequest
from rag_assistant.services.sync_jobs import SyncJobManager


class _FakeChromaCollection:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, dict[str, Any]]] = []
        self.get_calls = 0

    def get(self, *, where: dict[str, Any] | None = None, include=None, limit=None, offset=0):
        self.get_calls += 1
        matched = []
        for rid, text, meta in self.rows:
            if where is None:
                matched.append((rid, text, meta))
            elif "content_hash" in where:
                cond = where["content_hash"]
                val = meta.get("content_hash")
                if isinstance(cond, dict) and "$in" in cond:
                    if val in cond["$in"]:
                        matched.append((rid, text, meta))
                elif val == cond:
                    matched.append((rid, text, meta))
            elif "source_type" in where and meta.get("source_type") == where["source_type"]:
                matched.append((rid, text, meta))

        if limit is not None:
            matched = matched[:limit]

        return {
            "ids": [m[0] for m in matched],
            "documents": [m[1] for m in matched],
            "metadatas": [m[2] for m in matched],
        }


class _FakeChromaStore:
    def __init__(self) -> None:
        self._collection = _FakeChromaCollection()
        self.add_calls: list[int] = []

    def add_documents(self, documents: list[Document], ids: list[str]) -> None:
        self.add_calls.append(len(documents))
        for doc, rid in zip(documents, ids, strict=True):
            self._collection.rows.append((rid, doc.page_content, dict(doc.metadata)))


def _make_fake_manager(tmp_path) -> tuple[VectorStoreManager, _FakeChromaStore]:
    mgr = VectorStoreManager.__new__(VectorStoreManager)
    mgr._corpus = {}
    mgr._corpus_loaded_version = -1
    mgr._corpus_lock = threading.Lock()
    mgr._settings = VectorStoreManager.__init__.__defaults__[0]  # type: ignore[misc]
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    mgr._splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=0)
    mgr._corpus_version = 0
    mgr._sources_cache = None
    fake_store = _FakeChromaStore()
    mgr._store = fake_store  # type: ignore[assignment]
    return mgr, fake_store


def test_add_document_groups_batches_and_deduplicates(tmp_path) -> None:
    mgr, fake_store = _make_fake_manager(tmp_path)

    groups = [
        [
            Document(
                page_content=f"Mail icerigi {i}",
                metadata={
                    "source_type": "gmail" if i < 3 else "outlook",
                    "category": "kişisel",
                    "filename": f"Mail {i}",
                    "upload_date": f"2026-12-0{i + 1}T10:00:00Z",
                    "content_hash": f"hash_{i}",
                },
            )
        ]
        for i in range(5)
    ]
    # Ayni batch icinde mukerrer hash ekle
    groups.append(
        [
            Document(
                page_content="Mail icerigi 0 tekrar",
                metadata={
                    "source_type": "gmail",
                    "category": "kişisel",
                    "filename": "Mail 0",
                    "upload_date": "2026-12-01T10:00:00Z",
                    "content_hash": "hash_0",
                },
            )
        ]
    )

    indexed, chunks_added, dupes = mgr.add_document_groups(groups, embed_batch_size=3)
    assert indexed == 5
    assert chunks_added == 5
    assert dupes == 1
    assert fake_store.add_calls == [3, 2]

    # Tekrar ayni gruplar geldiginde tumu mukerrer sayilmali
    indexed2, chunks2, dupes2 = mgr.add_document_groups(groups[:2], embed_batch_size=3)
    assert indexed2 == 0
    assert chunks2 == 0
    assert dupes2 == 2


def test_list_sources_uses_cache_and_supports_pagination(tmp_path) -> None:
    mgr, fake_store = _make_fake_manager(tmp_path)
    groups = [
        [
            Document(
                page_content=f"Belge {i}",
                metadata={
                    "source_type": "gmail" if i % 2 == 0 else "google_drive",
                    "category": "iş" if i % 2 else "kişisel",
                    "filename": f"Fatura_{i:02d}" if i % 2 == 0 else f"Rapor_{i:02d}",
                    "upload_date": f"2026-12-{10 + i:02d}T12:00:00Z",
                    "content_hash": f"ch_{i}",
                },
            )
        ]
        for i in range(6)
    ]
    mgr.add_document_groups(groups)

    before_calls = fake_store._collection.get_calls
    page1 = mgr.list_sources(offset=0, limit=2)
    page2 = mgr.list_sources(offset=2, limit=2)
    filtered = mgr.list_sources(source_type="gmail", q="Fatura", offset=0, limit=10)
    after_calls = fake_store._collection.get_calls

    # Yalnizca ilk cagride Chroma taranmali, sonraki 2 cagri bellek onbelleginden gelmeli
    assert after_calls - before_calls == 1
    assert page1.total_sources == 6
    assert page1.type_counts == {"gmail": 3, "google_drive": 3}
    assert page1.filtered_total == 6
    assert page1.has_more is True
    assert len(page1.sources) == 2
    assert len(page2.sources) == 2
    assert filtered.filtered_total == 3
    assert all(s.source_type == "gmail" for s in filtered.sources)


def test_sync_job_manager_progress_and_cancel(tmp_path) -> None:
    mgr, _ = _make_fake_manager(tmp_path)
    first_batch_yielded = threading.Event()
    allow_second_batch = threading.Event()

    class _FakeGmail:
        source_type = "gmail"

        def iter_document_batches(
            self,
            *,
            limit=None,
            category=None,
            query=None,
            exclude_promotions=False,
            exclude_security_emails=False,
            redact_pii=True,
            existing_message_ids=None,
            batch_size=25,
            should_cancel=None,
            on_progress=None,
        ):
            if on_progress:
                on_progress({"phase": "fetch", "total_discovered": 4, "duplicates_pre": 1})
            yield [
                Document(
                    page_content="Ilk mail",
                    metadata={
                        "source_type": "gmail",
                        "category": category or "kişisel",
                        "filename": "Mail A",
                        "upload_date": "2026-12-05T10:00:00Z",
                        "content_hash": "g_a",
                    },
                )
            ]
            first_batch_yielded.set()
            allow_second_batch.wait(timeout=3.0)
            if should_cancel and should_cancel():
                return
            yield [
                Document(
                    page_content="Ikinci mail",
                    metadata={
                        "source_type": "gmail",
                        "category": category or "kişisel",
                        "filename": "Mail B",
                        "upload_date": "2026-12-06T10:00:00Z",
                        "content_hash": "g_b",
                    },
                )
            ]

    job_mgr = SyncJobManager(vector_store=mgr, gmail_connector=_FakeGmail())  # type: ignore[arg-type]
    state = job_mgr.start_job(SyncJobStartRequest(source="gmail"))
    assert first_batch_yielded.wait(timeout=3.0)

    # Ilk parti kaydedildikten sonra iptal et
    cancelled = job_mgr.cancel_job(state.job_id)
    assert cancelled is not None
    allow_second_batch.set()

    for _ in range(30):
        cur = job_mgr.get_job(state.job_id)
        if cur and cur.status in ("cancelled", "completed", "failed"):
            break
        time.sleep(0.05)

    final = job_mgr.get_job(state.job_id)
    assert final is not None
    assert final.status == "cancelled"
    assert final.total_discovered == 4
    assert final.indexed == 1
    assert final.duplicates == 1
