"""Kaynakça denetimi testleri: cevabın altında yalnızca onu destekleyen kaynaklar kalmalı."""

from __future__ import annotations

from langchain_core.documents import Document

from rag_assistant.rag.citations import ground_citations
from rag_assistant.rag.engine import _drop_echoed_question

_DOCS = [
    Document(
        page_content="Haftalık bülten: yeni işlemciler ve oyun haberleri.",
        metadata={"filename": "Bülten"},
    ),
    Document(
        page_content="Elektrik faturası tutarı 742,50 TL, son ödeme tarihi 18 Nisan 2026.",
        metadata={"filename": "Fatura"},
    ),
]


def test_only_supporting_source_is_kept_and_renumbered() -> None:
    text, used = ground_citations(
        "Elektrik faturası tutarı 742,50 TL, son ödeme 18 Nisan 2026 [2].", _DOCS
    )
    assert used == [1]
    assert "[1]" in text and "[2]" not in text


def test_wrong_and_unknown_markers_are_corrected() -> None:
    text, used = ground_citations("Elektrik faturası tutarı 742,50 TL [1] [7].", _DOCS)
    assert used == [1]
    assert "[7]" not in text


def test_invented_links_are_removed() -> None:
    text, _ = ground_citations("Fatura tutarı 742,50 TL [2]. https://uydurma.example/a", _DOCS)
    assert "uydurma.example" not in text


def test_not_found_answer_has_no_sources() -> None:
    for answer in ("Bu bilgi kaynaklarda bulunamadı.", "Bu bilgi kaynaklarda bulunamadı. [1]"):
        text, used = ground_citations(answer, _DOCS)
        assert text == "Bu bilgi kaynaklarda bulunamadı."
        assert used == []


def test_contradicting_not_found_line_is_dropped() -> None:
    text, used = ground_citations(
        "Elektrik faturası tutarı 742,50 TL [2].\n\nBu bilgi kaynaklarda bulunamadı.", _DOCS
    )
    assert "bulunamadı" not in text
    assert used == [1]


def test_echoed_question_line_is_dropped() -> None:
    assert _drop_echoed_question("Stack nedir?\n\nSon giren ilk çıkar.") == "Son giren ilk çıkar."
    assert _drop_echoed_question("Hangisi?") == "Hangisi?"
