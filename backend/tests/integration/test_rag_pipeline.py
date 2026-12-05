"""RAG motoru, SmartRetriever ve akisli yanit (astream) entegrasyon testleri."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from rag_assistant.rag.engine import RAGEngine
from rag_assistant.schemas import ChatRequest


class _FakeVectorStore:
    def __init__(self) -> None:
        self.calls = 0

    def similarity_search_with_score(
        self, query, k=3, source_type=None, category=None, max_distance=None
    ):
        self.calls += 1
        return [
            (
                Document(
                    page_content="Atlas Üniversitesi Final Sınavları 15 Ocak 2027 tarihinde başlar.",
                    metadata={
                        "source_type": "gmail",
                        "category": "okul",
                        "filename": "Atlas Final Takvimi",
                        "upload_date": "2026-12-05T10:00:00Z",
                        "content_hash": "abc123",
                        "chunk_index": 0,
                    },
                ),
                0.55,
            )
        ]


class _FakeLLM:
    def invoke(self, messages):
        return SimpleNamespace(
            content="Final sınavları 15 Ocak 2027'de başlar [Kaynak: Atlas Final Takvimi]."
        )

    async def astream(self, messages):
        for piece in ("Merhaba! ", "Nasıl ", "yardımcı olabilirim?"):
            yield SimpleNamespace(content=piece)


def test_rag_engine_skips_vector_search_on_small_talk() -> None:
    fake_store = _FakeVectorStore()
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    messages, retrieval = engine.prepare_turn(ChatRequest(query="selam nasılsın"))
    assert retrieval.skipped_small_talk is True
    assert fake_store.calls == 0
    assert len(retrieval.sources) == 0
    assert len(messages) == 2


def test_rag_engine_uses_documents_for_doc_queries() -> None:
    fake_store = _FakeVectorStore()
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    resp = engine.answer(ChatRequest(query="Atlas Üniversitesi final sınavı ne zaman?"))
    assert fake_store.calls == 1
    assert resp.retrieved_chunks == 1
    assert resp.sources[0].filename == "Atlas Final Takvimi"
    assert "15 Ocak" in resp.answer


@pytest.mark.asyncio
async def test_rag_engine_astream_yields_meta_tokens_and_done() -> None:
    fake_store = _FakeVectorStore()
    engine = RAGEngine(vector_store_manager=fake_store, llm=_FakeLLM())  # type: ignore[arg-type]

    events = [ev async for ev in engine.astream_answer(ChatRequest(query="selam"))]
    assert events[0]["type"] == "meta"
    assert events[-1]["type"] == "done"
    tokens = [ev["content"] for ev in events if ev["type"] == "token"]
    assert "".join(tokens) == "Merhaba! Nasıl yardımcı olabilirim?"
