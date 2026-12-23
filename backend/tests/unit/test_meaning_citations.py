from langchain_core.documents import Document

from rag_assistant.rag.citations import ground_citations

_DOCS = [
    Document(page_content="Each node contains a reference to the next node", metadata={}),
    Document(page_content="Arrays store values of the same type", metadata={}),
]
_ANSWER = "Her eleman kendinden sonrakini gösterir.\n\nBu bilgi kaynaklarda bulunamadı."


def test_unmarked_sentence_is_linked_by_meaning():
    text, used = ground_citations(_ANSWER, _DOCS, lambda q, d: [0.9, 0.01])
    assert used == [0]
    assert "bulunamadı" not in text


def test_low_meaning_score_adds_no_source():
    text, used = ground_citations(_ANSWER, _DOCS, lambda q, d: [0.1, 0.01])
    assert used == []
    assert "bulunamadı" in text


def test_empty_closing_line_is_removed():
    answer = "Her eleman kendinden sonrakini gösterir.\n\nBu bilgi kaynaklarda bulunur [1]:"
    text, used = ground_citations(answer, _DOCS, lambda q, d: [0.9, 0.01])
    assert used == [0]
    assert "kaynaklarda" not in text
