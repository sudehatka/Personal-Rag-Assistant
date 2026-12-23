"""Yerel dosya sistemi (PDF, TXT, MD, DOCX, PPTX, XLSX, CSV) için RAG connector."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PageObject, PdfReader

from rag_assistant.connectors.base import BaseConnector, ParsedContent, RawRecord
from rag_assistant.core.settings import settings


def decode_text_bytes(raw_bytes: bytes) -> str:
    """Metin baytlarını Türkçe karakter desteğiyle çözer."""
    for encoding in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="ignore")


_DATE_LINE_RE = re.compile(r"^\s*\d{1,2}[./]\d{1,2}[./]\d{4}\b", re.MULTILINE)


def read_pdf_page(page: PageObject) -> str:
    """Sayfa metnini okur; tarih tablolarında (ör. akademik takvim) satır düzenini korur.

    Düz okuma tablo sütunlarını birbirinden koparır ve tarih ile açıklama eşleşmez.
    """
    text = (page.extract_text() or "").strip()
    if len(_DATE_LINE_RE.findall(text)) < 6:
        return text
    try:
        layout = page.extract_text(extraction_mode="layout") or ""
    except Exception:
        return text
    rows = [re.sub(r"[ \t]{2,}", " | ", line.strip()) for line in layout.splitlines()]
    return "\n".join(row for row in rows if row) or text


class LocalFileConnector(BaseConnector):
    """PDF, TXT, MD, DOCX, PPTX, XLSX ve CSV dosyalarını okuyup RAG Document nesnelerine dönüştürür."""

    source_type: str = "local_file"
    supported_extensions: tuple[str, ...] = settings.ALLOWED_EXTENSIONS

    def fetch(
        self,
        file_path: str | Path,
        category: str | None = None,
        filename: str | None = None,
        content_hash: str | None = None,
        upload_date: str | None = None,
        extra_metadata: dict[str, Any] | None = None,
    ) -> list[RawRecord]:
        """Yerel diskteki dosyayı okur, uzantısını doğrular ve RawRecord üretir."""
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Dosya bulunamadı: {path}")

        extension = path.suffix.lower()
        if extension not in self.supported_extensions:
            supported = ", ".join(self.supported_extensions)
            raise ValueError(
                f"Desteklenmeyen dosya uzantısı: '{extension}'. Desteklenenler: {supported}"
            )

        raw_bytes = path.read_bytes()
        if not raw_bytes:
            raise ValueError("Yüklenen dosya boş.")

        resolved_category = (category or "").strip() or settings.DEFAULT_CATEGORY
        resolved_filename = (filename or path.name).strip()
        resolved_hash = content_hash or self.compute_sha256(raw_bytes)
        resolved_date = upload_date or self.utc_now_iso()

        meta: dict[str, Any] = {"extension": extension}
        if extra_metadata:
            meta.update(extra_metadata)

        return [
            RawRecord(
                payload=raw_bytes,
                filename=resolved_filename,
                category=resolved_category,
                content_hash=resolved_hash,
                upload_date=resolved_date,
                extra_metadata=meta,
            )
        ]

    def parse(self, raw_records: list[RawRecord]) -> list[ParsedContent]:
        """Dosya uzantısına göre PDF, DOCX, PPTX, XLSX, CSV, TXT veya MD içeriğini ayrıştırır."""
        parsed_items: list[ParsedContent] = []

        for record in raw_records:
            raw_bytes: bytes = record.payload
            extension: str = str(record.extra_metadata.get("extension", "")).lower()

            if extension == ".pdf":
                parsed_items.extend(self._parse_pdf(record, raw_bytes))
            elif extension == ".docx":
                parsed_items.extend(self._parse_docx(record, raw_bytes))
            elif extension == ".pptx":
                parsed_items.extend(self._parse_pptx(record, raw_bytes))
            elif extension == ".xlsx":
                parsed_items.extend(self._parse_xlsx(record, raw_bytes))
            elif extension == ".csv":
                parsed_items.extend(self._parse_csv(record, raw_bytes))
            elif extension in {".txt", ".md"}:
                parsed_items.extend(self._parse_text(record, raw_bytes))
            else:
                raise ValueError(f"Ayrıştırılamayan dosya türü: {extension}")

        if not parsed_items:
            raise ValueError("Dosyadan indekslenebilir metin içeriği çıkarılamadı.")

        return parsed_items

    def _parse_pdf(self, record: RawRecord, raw_bytes: bytes) -> list[ParsedContent]:
        """PDF sayfalarını sayfa numarası korunarak ayrıştırır."""
        reader = PdfReader(io.BytesIO(raw_bytes))
        items: list[ParsedContent] = []

        for page_idx, page in enumerate(reader.pages, start=1):
            text = read_pdf_page(page)
            if not text:
                continue

            extra: dict[str, Any] = {
                **record.extra_metadata,
                "page": page_idx,
            }
            items.append(
                ParsedContent(
                    text=text,
                    filename=record.filename,
                    category=record.category,
                    content_hash=record.content_hash,
                    upload_date=record.upload_date,
                    extra_metadata=extra,
                )
            )

        return items

    def _parse_docx(self, record: RawRecord, raw_bytes: bytes) -> list[ParsedContent]:
        """DOCX paragraflarını ve tablo hücrelerini ayrıştırır."""
        doc = DocxDocument(io.BytesIO(raw_bytes))
        blocks: list[str] = []

        for paragraph in doc.paragraphs:
            text = paragraph.text.strip()
            if text:
                blocks.append(text)

        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    blocks.append(" | ".join(cells))

        combined = "\n\n".join(blocks).strip()
        if not combined:
            return []

        return [
            ParsedContent(
                text=combined,
                filename=record.filename,
                category=record.category,
                content_hash=record.content_hash,
                upload_date=record.upload_date,
                extra_metadata=dict(record.extra_metadata),
            )
        ]

    def _parse_pptx(self, record: RawRecord, raw_bytes: bytes) -> list[ParsedContent]:
        """PowerPoint (.pptx) slaytlarını slayt numarası korunarak ayrıştırır."""
        prs = Presentation(io.BytesIO(raw_bytes))
        items: list[ParsedContent] = []

        for slide_idx, slide in enumerate(prs.slides, start=1):
            blocks: list[str] = []

            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text_frame:
                    text = shape.text_frame.text.strip()
                    if text:
                        blocks.append(text)
                if getattr(shape, "has_table", False) and shape.table:
                    for row in shape.table.rows:
                        cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                        if cells:
                            blocks.append(" | ".join(cells))

            if getattr(slide, "has_notes_slide", False) and slide.notes_slide:
                notes_frame = slide.notes_slide.notes_text_frame
                if notes_frame and notes_frame.text.strip():
                    blocks.append(f"Notlar: {notes_frame.text.strip()}")

            combined = "\n".join(blocks).strip()
            if not combined:
                continue

            extra: dict[str, Any] = {
                **record.extra_metadata,
                "page": slide_idx,
            }
            items.append(
                ParsedContent(
                    text=f"[Slayt {slide_idx}]\n{combined}",
                    filename=record.filename,
                    category=record.category,
                    content_hash=record.content_hash,
                    upload_date=record.upload_date,
                    extra_metadata=extra,
                )
            )

        return items

    def _parse_xlsx(self, record: RawRecord, raw_bytes: bytes) -> list[ParsedContent]:
        """Excel (.xlsx) çalışma sayfalarını okunabilir tablo satırlarına çevirir."""
        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        items: list[ParsedContent] = []

        try:
            for sheet_idx, sheet_name in enumerate(wb.sheetnames, start=1):
                ws = wb[sheet_name]
                rows_text: list[str] = []
                for row_num, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    if row_num > 1500:
                        break
                    cells = [
                        str(cell).strip() for cell in row if cell is not None and str(cell).strip()
                    ]
                    if cells:
                        rows_text.append(" | ".join(cells))

                if not rows_text:
                    continue

                combined = f"[Sayfa: {sheet_name}]\n" + "\n".join(rows_text)
                extra: dict[str, Any] = {
                    **record.extra_metadata,
                    "page": sheet_idx,
                    "sheet_name": sheet_name,
                }
                items.append(
                    ParsedContent(
                        text=combined,
                        filename=record.filename,
                        category=record.category,
                        content_hash=record.content_hash,
                        upload_date=record.upload_date,
                        extra_metadata=extra,
                    )
                )
        finally:
            wb.close()

        return items

    def _parse_csv(self, record: RawRecord, raw_bytes: bytes) -> list[ParsedContent]:
        """CSV dosyasını okunabilir satır bloklarına dönüştürür."""
        decoded = decode_text_bytes(raw_bytes).strip()
        if not decoded:
            return []

        rows_text: list[str] = []
        reader = csv.reader(io.StringIO(decoded))
        for idx, row in enumerate(reader, start=1):
            if idx > 1500:
                break
            cells = [cell.strip() for cell in row if cell.strip()]
            if cells:
                rows_text.append(" | ".join(cells))

        combined = "\n".join(rows_text).strip()
        if not combined:
            return []

        return [
            ParsedContent(
                text=combined,
                filename=record.filename,
                category=record.category,
                content_hash=record.content_hash,
                upload_date=record.upload_date,
                extra_metadata=dict(record.extra_metadata),
            )
        ]

    def _parse_text(self, record: RawRecord, raw_bytes: bytes) -> list[ParsedContent]:
        """TXT ve Markdown dosyalarını Türkçe karakter desteğiyle çözer."""
        cleaned = decode_text_bytes(raw_bytes).strip()
        if not cleaned:
            return []

        return [
            ParsedContent(
                text=cleaned,
                filename=record.filename,
                category=record.category,
                content_hash=record.content_hash,
                upload_date=record.upload_date,
                extra_metadata=dict(record.extra_metadata),
            )
        ]
