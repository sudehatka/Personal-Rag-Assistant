"""Connector birim testleri (Local PPTX/XLSX/CSV/DOCX, Gmail, Drive, Outlook, Registry)."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from docx import Document as DocxDocument
from openpyxl import Workbook
from pptx import Presentation

from rag_assistant.connectors import ConnectorRegistry
from rag_assistant.connectors.gmail import GmailConnector
from rag_assistant.connectors.google_drive import GoogleDriveConnector
from rag_assistant.connectors.local import LocalFileConnector
from rag_assistant.connectors.outlook import OutlookConnector


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def test_connector_registry_contains_all_sources() -> None:
    registered = ConnectorRegistry.list_source_types()
    for expected in ("desktop", "gmail", "google_drive", "linkedin", "local_file", "outlook"):
        assert expected in registered


def test_local_connector_parses_pptx_xlsx_csv_docx(tmp_path: Path) -> None:
    connector = LocalFileConnector()

    pptx_path = tmp_path / "slayt.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Veri Yapilari"
    slide.placeholders[1].text = "Agaclar ve Graflar"
    prs.save(pptx_path)
    pdocs = connector.load(file_path=pptx_path, category="okul")
    assert len(pdocs) == 1
    assert "Veri Yapilari" in pdocs[0].page_content
    assert pdocs[0].metadata["page"] == 1

    xlsx_path = tmp_path / "tablo.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Notlar"
    ws.append(["Ders", "Puan"])
    ws.append(["Yapay Zeka", 95])
    wb.save(xlsx_path)
    xdocs = connector.load(file_path=xlsx_path, category="okul")
    assert len(xdocs) == 1
    assert "Yapay Zeka | 95" in xdocs[0].page_content

    csv_path = tmp_path / "takvim.csv"
    csv_path.write_text("Ders,Tarih\nMakine Ogrenmesi,18 Aralik\n", encoding="utf-8")
    cdocs = connector.load(file_path=csv_path, category="okul")
    assert len(cdocs) == 1
    assert "Makine Ogrenmesi | 18 Aralik" in cdocs[0].page_content

    docx_path = tmp_path / "rapor.docx"
    d = DocxDocument()
    d.add_paragraph("Proje Ozeti")
    d.save(docx_path)
    ddocs = connector.load(file_path=docx_path, category="iş")
    assert len(ddocs) == 1
    assert "Proje Ozeti" in ddocs[0].page_content


def test_gmail_connector_skips_otp_and_redacts_pii() -> None:
    gmail = GmailConnector()
    mock_messages = [
        {
            "id": "otp1",
            "internalDate": "1733310000000",
            "snippet": "Doğrulama kodunuz: 123456",
            "payload": {
                "headers": [{"name": "Subject", "value": "Giriş Doğrulama Kodu"}],
                "mimeType": "text/plain",
                "body": {"data": _b64url("Kod: 123456")},
            },
        },
        {
            "id": "work1",
            "internalDate": "1733313600000",
            "snippet": "Sınav duyurusu",
            "payload": {
                "headers": [{"name": "Subject", "value": "Atlas Üniversitesi Sınav"}],
                "mimeType": "text/html",
                "body": {
                    "data": _b64url(
                        "<p>Sınav 20 Aralık.</p><p>IBAN: TR33 0006 1005 1978 6457 8413 26</p>"
                    )
                },
            },
        },
    ]
    docs, stats = gmail.load_with_stats(
        limit=10,
        category="okul",
        exclude_security_emails=True,
        redact_pii=True,
        messages=mock_messages,
    )
    assert stats.skipped_security_count == 1
    assert stats.redacted_items_count == 1
    assert len(docs) == 1
    assert "TR33" not in docs[0].page_content
    assert "[IBAN-GİZLENDİ]" in docs[0].page_content


def test_google_drive_connector_parses_in_ram_and_redacts() -> None:
    buf = io.BytesIO()
    d = DocxDocument()
    d.add_paragraph("Ders Notu: Transformer Mimarisi")
    d.add_paragraph("Anahtar: sk-live-secretvalue1234567890abcdef")
    d.save(buf)

    drive = GoogleDriveConnector()
    docs, stats = drive.load_with_stats(
        limit=5,
        category="okul",
        redact_pii=True,
        files=[
            {
                "id": "f1",
                "name": "Notlar.docx",
                "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "modifiedTime": "2026-12-05T10:00:00Z",
                "raw_bytes": buf.getvalue(),
            }
        ],
    )
    assert len(docs) == 1
    assert stats.redacted_items_count == 1
    assert "[API-ANAHTARI-GİZLENDİ]" in docs[0].page_content


def test_outlook_connector_redacts_pii() -> None:
    outlook = OutlookConnector()
    docs = outlook.load(
        limit=5,
        category="iş",
        redact_pii=True,
        messages=[
            {
                "id": "ol1",
                "subject": "Fatura",
                "receivedDateTime": "2026-12-05T10:00:00Z",
                "from": {"emailAddress": {"name": "Muhasebe", "address": "fin@test.com"}},
                "body": {
                    "contentType": "html",
                    "content": "<p>Ödeme IBAN: TR33 0006 1005 1978 6457 8413 26</p>",
                },
            }
        ],
    )
    assert len(docs) == 1
    assert "[IBAN-GİZLENDİ]" in docs[0].page_content
