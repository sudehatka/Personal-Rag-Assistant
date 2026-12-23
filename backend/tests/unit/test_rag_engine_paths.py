"""RAGEngine'in answer / stream_answer / astream_answer yollarının tutarlılığını sabitleyen testler.

Üç yol aynı hazırlık mantığını (prepare_turn) ve model seçimini paylaşmalıdır. Bu testler,
yollardan biri diğerlerinden sapmadan kodun yeniden düzenlenebilmesi için bir güvenlik ağıdır.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage

from rag_assistant.rag.engine import NO_EVIDENCE_REPLY, RAGEngine
from rag_assistant.schemas import ChatHistoryItem, ChatRequest

PIECES = ("Kargonuz ", "yarın ", "gelecek.")
FULL_TEXT = "".join(PIECES)
DOC_QUERY = "Kargo teslimat bildirimi ne zaman?"


class _FakeVectorStore:
    corpus_version = 1

    def __init__(self, docs: list[Document]) -> None:
        self._docs = docs

    def similarity_search_with_score(
        self, query, k=3, source_type=None, category=None, max_distance=None
    ):
        return [(d, 0.55) for d in self._docs[:k]]

    def get_documents_filtered(self, *, source_types=None, category=None):
        return list(self._docs)

    def get_source_content(self, content_hash: str):
        for d in self._docs:
            if d.metadata.get("content_hash") == content_hash:
                return {
                    "filename": d.metadata["filename"],
                    "source_type": d.metadata["source_type"],
                    "upload_date": d.metadata["upload_date"],
                    "sender": d.metadata.get("sender"),
                    "content": d.page_content,
                }
        return None


class _RecordingLLM:
    """invoke / stream / astream çağrılarını ve aldığı mesajları kaydeden sahte LLM."""

    def __init__(self) -> None:
        self.calls: list[list[Any]] = []

    def invoke(self, messages):
        self.calls.append(messages)
        return SimpleNamespace(content=FULL_TEXT)

    def stream(self, messages):
        self.calls.append(messages)
        for piece in PIECES:
            yield SimpleNamespace(content=piece)

    async def astream(self, messages):
        self.calls.append(messages)
        for piece in PIECES:
            yield SimpleNamespace(content=piece)


def _doc() -> Document:
    return Document(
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


def _engine(docs: list[Document] | None = None) -> tuple[RAGEngine, _RecordingLLM]:
    llm = _RecordingLLM()
    store = _FakeVectorStore([_doc()] if docs is None else docs)
    return RAGEngine(vector_store_manager=store, llm=llm), llm  # type: ignore[arg-type]


async def _collect_async(engine: RAGEngine, request: ChatRequest) -> list[dict[str, Any]]:
    return [event async for event in engine.astream_answer(request)]


def _tokens(events: list[dict[str, Any]]) -> str:
    return "".join(e["content"] for e in events if e["type"] == "token")


# ---------------------------------------------------------------------------
# Üç yolun aynı sonucu üretmesi
# ---------------------------------------------------------------------------


async def test_all_three_paths_return_same_answer_and_sources() -> None:
    engine, _ = _engine()
    request = ChatRequest(query=DOC_QUERY)

    response = engine.answer(request)
    sync_events = list(engine.stream_answer(request))
    async_events = await _collect_async(engine, request)

    # Kaynakça denetimi, cevabı destekleyen belgenin numarasını cümleye ekler
    assert response.answer == "Kargonuz yarın gelecek [1]."
    assert _tokens(sync_events) == FULL_TEXT
    assert _tokens(async_events) == FULL_TEXT

    for events in (sync_events, async_events):
        meta = events[0]
        assert meta["type"] == "meta"
        assert meta["retrieved_chunks"] == response.retrieved_chunks == 1
        assert meta["filters_applied"] == response.filters_applied
        assert meta["sources"] == [s.model_dump() for s in response.sources]
        assert events[-2] == {
            "type": "final",
            "content": response.answer,
            "sources": [s.model_dump() for s in response.sources],
        }
        assert events[-1] == {"type": "done"}


async def test_refusal_is_identical_on_every_path_and_never_calls_llm() -> None:
    engine, llm = _engine(docs=[])
    request = ChatRequest(query="Kuantum çekim teorisi raporumda ne yazıyor?")

    response = engine.answer(request)
    sync_events = list(engine.stream_answer(request))
    async_events = await _collect_async(engine, request)

    assert response.answer == NO_EVIDENCE_REPLY
    for events in (sync_events, async_events):
        assert [e["type"] for e in events] == ["meta", "token", "done"]
        assert events[0]["retrieved_chunks"] == 0
        assert _tokens(events) == NO_EVIDENCE_REPLY
    assert llm.calls == []


async def test_full_dump_streams_document_text_without_calling_llm() -> None:
    engine, llm = _engine()
    request = ChatRequest(query="kargo mailini önüme dök")

    response = engine.answer(request)
    sync_events = list(engine.stream_answer(request))
    async_events = await _collect_async(engine, request)

    for text in (response.answer, _tokens(sync_events), _tokens(async_events)):
        assert "TR998877" in text
        assert "Kargo Teslimat Bildirimi" in text
    assert llm.calls == []


# ---------------------------------------------------------------------------
# Model seçimi
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("requested", "expected"),
    [("qwen2.5:7b", "qwen2.5:7b"), ("  qwen2.5:7b  ", "qwen2.5:7b"), (None, None), ("   ", None)],
)
async def test_model_override_is_used_on_every_path(
    monkeypatch: pytest.MonkeyPatch, requested: str | None, expected: str | None
) -> None:
    engine = RAGEngine(vector_store_manager=_FakeVectorStore([_doc()]))  # type: ignore[arg-type]
    expected_model = expected or engine._settings.LLM_MODEL
    llm = _RecordingLLM()
    requested_models: list[str | None] = []

    def spy(model_name: str | None) -> _RecordingLLM:
        requested_models.append(model_name)
        return llm

    monkeypatch.setattr(engine, "_get_or_create_llm", spy)
    request = ChatRequest(query=DOC_QUERY, model=requested)

    engine.answer(request)
    list(engine.stream_answer(request))
    await _collect_async(engine, request)

    # Üç yol da LLM'i yalnızca beklenen (kırpılmış / varsayılan) model adıyla istemeli.
    assert [(m or "").strip() or engine._settings.LLM_MODEL for m in requested_models] == [
        expected_model
    ] * 3


# ---------------------------------------------------------------------------
# Sohbet geçmişi kuralları
# ---------------------------------------------------------------------------


def _history() -> list[ChatHistoryItem]:
    return [
        ChatHistoryItem(role="user", content="Eski soru"),
        ChatHistoryItem(role="assistant", content="Eski cevap"),
    ]


def test_explicit_followup_includes_previous_history() -> None:
    engine, _ = _engine()

    messages, retrieval, direct = engine.prepare_turn(
        ChatRequest(query="bu mailde kargo ne zaman gelecek?", history=_history())
    )

    assert direct is None
    assert retrieval.documents
    assert [type(m) for m in messages[1:3]] == [HumanMessage, AIMessage]
    assert messages[1].content == "Eski soru"
    assert messages[2].content == "Eski cevap"


def test_draft_request_with_history_is_answered_even_without_evidence() -> None:
    engine, llm = _engine(docs=[])

    response = engine.answer(ChatRequest(query="buna cevap yaz", history=_history()))

    assert response.answer == FULL_TEXT
    assert len(llm.calls) == 1
    assert any(m.content == "Eski soru" for m in llm.calls[0])


def test_draft_request_without_history_is_refused() -> None:
    engine, llm = _engine(docs=[])

    response = engine.answer(ChatRequest(query="mail taslağı hazırla"))

    assert response.answer == NO_EVIDENCE_REPLY
    assert llm.calls == []
