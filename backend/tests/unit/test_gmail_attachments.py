"""Gmail e-posta eklerinin (PDF/DOCX/TXT...) okunup e-postayla birlikte indekslenmesi testleri."""

from __future__ import annotations

import base64
import io
from types import SimpleNamespace
from typing import Any

import pytest
from docx import Document as DocxDocument
from openpyxl import Workbook

from rag_assistant.connectors.attachments import (
    MAX_ATTACHMENT_TEXT_CHARS,
    extract_attachment_text,
    is_supported_attachment,
)
from rag_assistant.connectors.gmail import MAX_ATTACHMENTS_PER_MESSAGE, GmailConnector
from rag_assistant.core.settings import Settings

IBAN = "TR33 0006 1005 1978 6457 8413 26"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _docx_bytes(*paragraphs: str) -> bytes:
    doc = DocxDocument()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["Kalem", "Tutar"])
    ws.append(["Kira", 15000])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _FakeService:
    """users().messages().attachments().get(...).execute() zincirini taklit eder."""

    def __init__(self, attachments: dict[str, bytes], fail_ids: set[str] | None = None) -> None:
        self._attachments = attachments
        self._fail_ids = fail_ids or set()
        self.downloads: list[str] = []
        self._current: str | None = None

    def users(self):
        return self

    def messages(self):
        return self

    def attachments(self):
        return self

    def get(self, *, userId, messageId, id):  # noqa: N803 - Gmail API parametre adları
        self._current = id
        return self

    def execute(self):
        assert self._current is not None
        self.downloads.append(self._current)
        if self._current in self._fail_ids:
            raise RuntimeError("indirme hatası")
        return {"data": _b64(self._attachments[self._current])}


def _part(filename: str, attachment_id: str, size: int = 100, **body: Any) -> dict[str, Any]:
    return {
        "filename": filename,
        "mimeType": "application/octet-stream",
        "body": {"attachmentId": attachment_id, "size": size, **body},
    }


def _message(
    *parts: dict[str, Any], body_text: str = "Merhaba, ekte belgeler var."
) -> dict[str, Any]:
    return {
        "id": "msg12345678",
        "internalDate": "1764928800000",
        "snippet": "ek",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "Subject", "value": "Sözleşme ve fatura"},
                {"name": "From", "value": "muhasebe@ornek.com"},
            ],
            "parts": [
                {
                    "mimeType": "text/plain",
                    "filename": "",
                    "body": {"data": _b64(body_text.encode())},
                },
                *parts,
            ],
        },
    }


@pytest.fixture()
def gmail(temp_settings: Settings) -> GmailConnector:
    return GmailConnector(auth_manager=SimpleNamespace(), app_settings=temp_settings)  # type: ignore[arg-type]


def _parse(gmail: GmailConnector, msg: dict[str, Any], *, redact_pii: bool = True) -> str:
    records = gmail._messages_to_records(
        [msg], category="kişisel", exclude_security_emails=False, redact_pii=redact_pii
    )
    (parsed,) = gmail.parse(records)
    return parsed.text


# ---------------------------------------------------------------------------
# Metin çıkarımı
# ---------------------------------------------------------------------------


def test_extract_text_from_supported_formats() -> None:
    assert "Kira sözleşmesi" in extract_attachment_text("s.docx", _docx_bytes("Kira sözleşmesi"))
    assert "Kira | 15000" in extract_attachment_text("b.xlsx", _xlsx_bytes())
    assert extract_attachment_text("n.txt", "çiğköfte şöyle".encode("cp1254")) == "çiğköfte şöyle"
    assert "a,b" in extract_attachment_text("t.csv", b"a,b\n1,2")


@pytest.mark.parametrize("name", ["fatura.PDF", "x.docx", "n.txt"])
def test_supported_extensions_are_case_insensitive(name: str) -> None:
    assert is_supported_attachment(name)


@pytest.mark.parametrize("name", ["foto.jpg", "arşiv.zip", "program.exe", "ses.mp3", "noext"])
def test_unsupported_extensions_are_rejected(name: str) -> None:
    assert not is_supported_attachment(name)


def test_corrupt_attachment_returns_empty_text_instead_of_raising() -> None:
    assert extract_attachment_text("bozuk.pdf", b"bu pdf degil") == ""
    assert extract_attachment_text("bozuk.docx", b"bu docx degil") == ""


def test_attachment_text_is_capped() -> None:
    text = extract_attachment_text("uzun.txt", b"a" * (MAX_ATTACHMENT_TEXT_CHARS + 500))

    assert len(text) == MAX_ATTACHMENT_TEXT_CHARS


# ---------------------------------------------------------------------------
# GmailConnector: indirme ve indeksleme
# ---------------------------------------------------------------------------


def test_attachment_text_is_added_to_the_email_document(gmail: GmailConnector) -> None:
    service = _FakeService({"a1": _docx_bytes("Kira bedeli aylık 15000 TL'dir.")})
    msg = _message(_part("sozlesme.docx", "a1"))

    gmail._attach_attachment_texts(service, msg)
    text = _parse(gmail, msg)

    assert "Ekler: sozlesme.docx" in text
    assert "[Ek içeriği: sozlesme.docx]" in text
    assert "Kira bedeli aylık 15000 TL" in text
    assert "Merhaba, ekte belgeler var." in text  # e-posta gövdesi korunur


def test_inline_attachment_data_needs_no_extra_api_call(gmail: GmailConnector) -> None:
    service = _FakeService({})
    msg = _message(
        {
            "filename": "not.txt",
            "body": {"data": _b64("satır içi ek".encode()), "size": 12},
        }
    )

    gmail._attach_attachment_texts(service, msg)

    assert service.downloads == []
    assert "satır içi ek" in _parse(gmail, msg)


def test_unsupported_attachments_are_listed_but_not_downloaded(gmail: GmailConnector) -> None:
    service = _FakeService({})
    msg = _message(_part("foto.jpg", "img1"))

    gmail._attach_attachment_texts(service, msg)
    text = _parse(gmail, msg)

    assert service.downloads == []
    assert "Ekler: foto.jpg" in text
    assert "[Ek içeriği" not in text


def test_oversized_attachments_are_skipped(gmail: GmailConnector, temp_settings: Settings) -> None:
    huge = temp_settings.GMAIL_ATTACHMENT_MAX_MB * 1024 * 1024 + 1
    service = _FakeService({"big": b"x"})
    msg = _message(_part("buyuk.txt", "big", size=huge))

    gmail._attach_attachment_texts(service, msg)

    assert service.downloads == []
    assert "_attachments" not in msg


def test_one_failing_attachment_does_not_lose_the_others(gmail: GmailConnector) -> None:
    service = _FakeService(
        {"bad": b"", "ok": _docx_bytes("sağlam ek")},
        fail_ids={"bad"},
    )
    msg = _message(_part("bozuk.docx", "bad"), _part("saglam.docx", "ok"))

    gmail._attach_attachment_texts(service, msg)
    text = _parse(gmail, msg)

    assert "sağlam ek" in text
    assert "Ekler: bozuk.docx, saglam.docx" in text


def test_at_most_five_attachments_are_read_per_message(gmail: GmailConnector) -> None:
    count = MAX_ATTACHMENTS_PER_MESSAGE + 3
    service = _FakeService({f"a{i}": f"ek {i}".encode() for i in range(count)})
    msg = _message(*[_part(f"ek{i}.txt", f"a{i}") for i in range(count)])

    gmail._attach_attachment_texts(service, msg)

    assert len(service.downloads) == MAX_ATTACHMENTS_PER_MESSAGE
    assert len(msg["_attachment_names"]) == count  # hepsi listelenir, yalnızca 5'i okunur


def test_attachments_can_be_turned_off(temp_settings: Settings) -> None:
    cfg = temp_settings.model_copy(update={"GMAIL_INDEX_ATTACHMENTS": False})
    gmail = GmailConnector(auth_manager=SimpleNamespace(), app_settings=cfg)  # type: ignore[arg-type]
    service = _FakeService({"a1": b"gizli"})
    msg = _message(_part("a.txt", "a1"))

    gmail._attach_attachment_texts(service, msg)

    assert service.downloads == []
    assert "_attachments" not in msg
    assert "Ekler: a.txt" in _parse(gmail, msg)


def test_pii_in_attachments_is_redacted_like_the_email_body(gmail: GmailConnector) -> None:
    service = _FakeService({"a1": f"Ödeme IBAN: {IBAN}".encode()})
    msg = _message(_part("odeme.txt", "a1"))

    gmail._attach_attachment_texts(service, msg)

    assert IBAN not in _parse(gmail, msg, redact_pii=True)
    assert IBAN in _parse(gmail, msg, redact_pii=False)


def test_attachment_count_is_stored_in_metadata(gmail: GmailConnector) -> None:
    msg = _message(_part("a.txt", "a1"), _part("b.jpg", "b1"))
    gmail._attach_attachment_texts(_FakeService({"a1": b"x"}), msg)
    records = gmail._messages_to_records(
        [msg], category="kişisel", exclude_security_emails=False, redact_pii=True
    )

    (parsed,) = gmail.parse(records)

    assert parsed.extra_metadata["attachment_count"] == 2
