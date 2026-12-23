"""Drive listesi testi: her kaynak kendi dosyasının bağlantısını taşımalı."""

from __future__ import annotations

from types import SimpleNamespace

from langchain_core.documents import Document

from rag_assistant.rag.listing import _list_drive


class _Store:
    def list_sources(self, source_type: str) -> SimpleNamespace:
        item = SimpleNamespace(
            filename="Notlar.pdf",
            category="genel",
            upload_date="2026-12-01T10:00:00Z",
            content_hash="h1",
        )
        return SimpleNamespace(sources=[item])

    def get_documents_filtered(self, source_types, category) -> list[Document]:
        return [Document(page_content="x", metadata={"content_hash": "h1", "drive_file_id": "abc"})]


def test_drive_list_links_each_file() -> None:
    reply = _list_drive(_Store())
    assert reply is not None
    assert "Notlar.pdf" in reply.answer
    assert reply.sources[0].url == "https://drive.google.com/open?id=abc"
