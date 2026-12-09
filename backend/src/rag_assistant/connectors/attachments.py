"""E-posta eklerinden (PDF, DOCX, PPTX, XLSX, TXT, MD, CSV) bellekte metin çıkarma yardımcıları.

Ekler diske yazılmaz; baytlar RAM'de ayrıştırılır. Ayrıştırıcılar Google Drive bağlayıcısındaki
mevcut statik metotlardır, böylece her dosya türü için kod tekrarı oluşmaz.
"""

from __future__ import annotations

import logging
from pathlib import Path

from rag_assistant.connectors.google_drive import GoogleDriveConnector
from rag_assistant.connectors.local import decode_text_bytes

logger = logging.getLogger(__name__)

SUPPORTED_ATTACHMENT_EXTENSIONS: frozenset[str] = frozenset(
    {".pdf", ".docx", ".pptx", ".xlsx", ".txt", ".md", ".csv"}
)
MAX_ATTACHMENT_TEXT_CHARS = 20_000
MAX_ATTACHMENTS_PER_MESSAGE = 5


def is_supported_attachment(filename: str) -> bool:
    return Path(filename).suffix.lower() in SUPPORTED_ATTACHMENT_EXTENSIONS


def extract_attachment_text(filename: str, raw_bytes: bytes) -> str:
    """Ek dosyanın metnini döner; ayrıştırılamazsa (bozuk/şifreli) boş metin döner."""
    ext = Path(filename).suffix.lower()
    try:
        if ext == ".pdf":
            text = "\n\n".join(t for t, _ in GoogleDriveConnector._extract_pdf_pages(raw_bytes))
        elif ext == ".docx":
            text = GoogleDriveConnector._extract_docx_text(raw_bytes)
        elif ext == ".pptx":
            text = "\n\n".join(t for t, _ in GoogleDriveConnector._extract_pptx_slides(raw_bytes))
        elif ext == ".xlsx":
            text = "\n\n".join(t for t, _ in GoogleDriveConnector._extract_xlsx_sheets(raw_bytes))
        elif ext in {".txt", ".md", ".csv"}:
            text = decode_text_bytes(raw_bytes)
        else:
            return ""
    except Exception:
        logger.warning("E-posta eki ayrıştırılamadı (atlandı): %s", ext, exc_info=True)
        return ""
    return text.strip()[:MAX_ATTACHMENT_TEXT_CHARS]
