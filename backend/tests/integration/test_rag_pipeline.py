"""RAG motoru, Hibrit BM25+Vektor, tarihli son mail, siki grounding (refusal) ve akisli yanit testleri."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from rag_assistant.rag.engine import NO_EVIDENCE_REPLY, RAGEngine
from rag_assistant.schemas import ChatRequest


class _FakeVectorStore:
    def __init__(self, docs: list[Document] | None = None, *, empty_vector: bool = False) -> None:
        self.calls = 0
        self.corpus_version = 1
        self._empty_vector = empty_vector
        self._docs = (
            docs
            if docs is not None
            else [
                Document(
                    page_content="Kargo takip numarası TR998877 paketiniz yarın teslim edilecektir.",
                    metadata={
                        "source_type": "gmail",
                        "category": "kişisel",
                        "filename": "Kargo Teslimat Bildirimi",
                        "upload_date": "2026-12-05T10:00:00Z",
                        "content_hash": "abc123",
                        "chunk_index": 0,
                        "sender": "kargo@ornek.com",
                    },
                )
            ]
        )

    def similarity_search_with_score(
        self, query, k=3, source_type=None, category=None, max_distance=None
    ):
        self.calls += 1
        if self._empty_vector:
            return []
        matched = [
            d
            for d in self._docs
            if (not source_type or d.metadata.get("source_type") == source_type)
        ]
        return [(d, 0.55) for d in matched[:k]]

    def get_documents_filtered(self, *, source_types=None, category=None):
        if not source_types:
            return list(self._docs)
        return [d for d in self._docs if d.metadata.get("source_type") in source_types]

    def get_source_content(self, content_hash: str):
        for d in self._docs:
            if d.metadata.get("content_hash") == content_hash:
                return {
                    "content_hash": content_hash,
                    "filename": d.metadata.get("filename", "unknown"),
                    "source_type": d.metadata.get("source_type", "gmail"),
                    "category": d.metadata.get("category", "genel"),
                    "upload_date": d.metadata.get("upload_date", ""),
                    "sender": d.metadata.get("sender"),
                    "chunk_count": 1,
                    "content": d.page_content,
                }
        return None


class _FakeLLM:
    def __init__(self) -> None:
        self.invoked = 0

    def invoke(self, messages):
        self.invoked += 1
        return SimpleNamespace(
            content="TR998877 numaralı kargonuz yarın teslim edilecek [Kaynak: Kargo Teslimat Bildirimi]."
        )

    async def astream(self, messages):
        self.invoked += 1
        for piece in ("Merhaba! ", "Nasıl ", "yardımcı olabilirim?"):
            yield SimpleNamespace(content=piece)


def test_rag_engine_skips_vector_search_on_small_talk() -> None:
    fake_store = _FakeVectorStore()
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    messages, retrieval, direct = engine.prepare_turn(ChatRequest(query="selam nasılsın"))
    assert retrieval.skipped_small_talk is True
    assert direct is None
    assert fake_store.calls == 0
    assert len(retrieval.sources) == 0
    assert len(messages) == 2


def test_rag_engine_uses_documents_for_doc_queries() -> None:
    fake_store = _FakeVectorStore()
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    resp = engine.answer(ChatRequest(query="Kargo teslimat bildirimi ne zaman?"))
    assert fake_store.calls == 1
    assert resp.retrieved_chunks == 1
    assert resp.sources[0].filename == "Kargo Teslimat Bildirimi"
    assert "TR998877" in resp.answer


def test_rag_engine_strict_refusal_prevents_hallucination_when_no_evidence() -> None:
    fake_store = _FakeVectorStore(docs=[], empty_vector=True)
    fake_llm = _FakeLLM()
    engine = RAGEngine(vector_store_manager=fake_store, llm=fake_llm)  # type: ignore[arg-type]

    resp = engine.answer(ChatRequest(query="Kuantum çekim teorisi raporumda ne yazıyor?"))
    assert resp.answer == NO_EVIDENCE_REPLY
    assert resp.retrieved_chunks == 0
    # LLM hic cagrilmamali — halüsinasyon %0!
    assert fake_llm.invoked == 0


def test_hybrid_recency_sorts_latest_email_first_across_gmail_and_outlook() -> None:
    docs = [
        Document(
            page_content="Eski fatura bilgisi Mart ayı özeti.",
            metadata={
                "source_type": "gmail",
                "category": "kişisel",
                "filename": "Eski Fatura",
                "upload_date": "2026-03-01T08:00:00Z",
                "content_hash": "h1",
                "chunk_index": 0,
            },
        ),
        Document(
            page_content="En yeni Aralık fatura ekstresi ektedir.",
            metadata={
                "source_type": "outlook",
                "category": "iş",
                "filename": "Aralık Fatura Ekstresi",
                "upload_date": "2026-12-05T19:30:00Z",
                "content_hash": "h2",
                "chunk_index": 0,
            },
        ),
    ]
    fake_store = _FakeVectorStore(docs=docs, empty_vector=True)
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    _, retrieval, _ = engine.prepare_turn(ChatRequest(query="son gelen mail nedir?"))
    # Tekil soru: yalnızca en yeni e-postanın kendisi gösterilir ve kaynak olarak verilir
    assert retrieval.used_recency_sort is True
    assert len(retrieval.sources) == 1
    assert retrieval.sources[0].filename == "Aralık Fatura Ekstresi"
    assert retrieval.sources[0].source_type == "outlook"


def test_full_document_dump_returns_complete_content_without_llm() -> None:
    fake_store = _FakeVectorStore()
    fake_llm = _FakeLLM()
    engine = RAGEngine(vector_store_manager=fake_store, llm=fake_llm)  # type: ignore[arg-type]

    resp = engine.answer(ChatRequest(query="kargo mailini önüme dök"))
    assert "Kargo Teslimat Bildirimi" in resp.answer
    assert "TR998877" in resp.answer
    assert fake_llm.invoked == 0


@pytest.mark.asyncio
async def test_rag_engine_astream_yields_meta_tokens_and_done() -> None:
    fake_store = _FakeVectorStore()
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    events = [ev async for ev in engine.astream_answer(ChatRequest(query="selam"))]
    assert events[0]["type"] == "meta"
    assert events[-1]["type"] == "done"
    tokens = [ev["content"] for ev in events if ev["type"] == "token"]
    assert "".join(tokens) == "Merhaba! Nasıl yardımcı olabilirim?"


def test_rule_9_standalone_doc_query_does_not_leak_previous_history() -> None:
    from rag_assistant.schemas import ChatHistoryItem

    fake_store = _FakeVectorStore()
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    history = [
        ChatHistoryItem(role="user", content="Eski soru: okul notum kaç?"),
        ChatHistoryItem(role="assistant", content="Eski cevap: notunuz 95."),
    ]
    messages, retrieval, direct = engine.prepare_turn(
        ChatRequest(query="Kargo teslimat bildirimi ne zaman?", history=history)
    )
    assert direct is None
    assert len(retrieval.documents) == 1
    # Yalnizca SystemMessage + mevcut HumanMessage olmali (eski cevap tasinmamali!)
    assert len(messages) == 2
    assert "Eski cevap" not in str(messages[-1].content)
    assert "SADECE SAĞLANAN CONTEXT'E DAYAN" in str(messages[0].content)
