"""Google Drive API (Salt-Okunur OAuth 2.0) için gizlilik odaklı RAG connector.

Özellikler:
- Yalnızca `drive.readonly` izni kullanır; dosya değiştirmez, paylaşmaz veya silmez.
- Tüm dosyalar (Google Docs, Sheets, Slides, PDF, DOCX, TXT, MD) yalnızca RAM içinde
  (`io.BytesIO`) işlenir; ham Drive dosyalarının yerel kopyası diske yazılmaz.
- Varsayılan olarak yalnızca kullanıcının sahibi olduğu dosyalar (`'me' in owners`) çekilir;
  çöp kutusundaki dosyalar daima hariç tutulur.
- `redact_pii=True` olduğunda hassas veriler (TCKN, IBAN, kart, API anahtarı, açık parola)
  ChromaDB'ye yazılmadan önce maskelenir.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from docx import Document as DocxDocument
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from langchain_core.documents import Document
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader

from rag_assistant.connectors.base import BaseConnector, ParsedContent, RawRecord
from rag_assistant.connectors.google_auth import GoogleAuthManager, get_google_auth_manager
from rag_assistant.connectors.local import read_pdf_page
from rag_assistant.core.privacy import redact_sensitive_text
from rag_assistant.core.settings import Settings, settings

logger = logging.getLogger(__name__)

# Google Workspace yerel MIME tipleri -> RAM içi dışa aktarım formatı
GOOGLE_EXPORT_MIME_MAP: dict[str, tuple[str, str]] = {
    "application/vnd.google-apps.document": ("text/plain", "Google Docs"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", "Google Sheets"),
    "application/vnd.google-apps.presentation": ("text/plain", "Google Slides"),
}

# Doğrudan indirilebilen destekli ikili / metin MIME tipleri (fotoğraf ve video hariç!)
SUPPORTED_BINARY_MIME_TYPES: dict[str, str] = {
    "application/pdf": "PDF",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PPTX",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "XLSX",
    "text/plain": "TXT",
    "text/markdown": "Markdown",
    "text/x-markdown": "Markdown",
    "text/csv": "CSV",
}

ALL_SUPPORTED_MIME_TYPES = tuple(
    list(GOOGLE_EXPORT_MIME_MAP.keys()) + list(SUPPORTED_BINARY_MIME_TYPES.keys())
)


@dataclass(slots=True)
class GoogleDriveLoadStats:
    """Google Drive çekme, boyut/tür eleme ve maskeleme istatistikleri."""

    fetched_count: int = 0
    skipped_unsupported_count: int = 0
    skipped_oversized_count: int = 0
    redacted_items_count: int = 0


def _decode_text_bytes(raw_bytes: bytes) -> str:
    """Metin baytlarını Türkçe karakter desteğiyle çözer."""
    for encoding in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="ignore")


def _escape_drive_query_literal(value: str) -> str:
    """Drive API `q` ifadesi içinde tek tırnak/ters eğik çizgi kaçışı uygular."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


class GoogleDriveConnector(BaseConnector):
    """Google Drive API v3 üzerinden belgeleri yalnızca RAM'de okuyup ayrıştıran connector."""

    source_type: str = "google_drive"

    def __init__(
        self,
        auth_manager: GoogleAuthManager | None = None,
        app_settings: Settings = settings,
    ) -> None:
        self._settings = app_settings
        self._auth = auth_manager or get_google_auth_manager()
        self.last_stats = GoogleDriveLoadStats()

    def _build_drive_query(
        self,
        user_query: str | None = None,
        only_owned: bool = True,
    ) -> str:
        """Çöp kutusunu dışlayan ve yalnızca desteklenen belge türlerini seçen Drive sorgusu."""
        mime_clauses = " or ".join(f"mimeType = '{m}'" for m in ALL_SUPPORTED_MIME_TYPES)
        parts = ["trashed = false", f"({mime_clauses})"]
        if only_owned:
            parts.append("'me' in owners")
        if user_query and user_query.strip():
            escaped = _escape_drive_query_literal(user_query.strip())
            parts.append(f"name contains '{escaped}'")
        return " and ".join(parts)

    def _download_request_to_bytes(self, request: Any) -> bytes:
        """Google API MediaIoBaseDownload ile içeriği diske yazmadan yalnızca RAM'e indirir."""
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buffer.getvalue()

    def _list_drive_file_metas(
        self,
        service: Any,
        *,
        limit: int | None,
        query: str | None,
        only_owned: bool,
        should_cancel: Callable[[], bool] | None = None,
    ) -> list[dict[str, Any]]:
        drive_query = self._build_drive_query(user_query=query, only_owned=only_owned)
        unlimited = limit is None or limit <= 0
        include_shared = not only_owned

        file_metas: list[dict[str, Any]] = []
        page_token: str | None = None

        while unlimited or len(file_metas) < int(limit or 0):
            if should_cancel and should_cancel():
                break
            batch_size = 100 if unlimited else min(int(limit or 0) - len(file_metas), 100)
            resp = (
                service.files()
                .list(
                    q=drive_query,
                    pageSize=batch_size,
                    orderBy="modifiedTime desc",
                    fields="nextPageToken, files(id, name, mimeType, modifiedTime, size)",
                    pageToken=page_token,
                    supportsAllDrives=include_shared,
                    includeItemsFromAllDrives=include_shared,
                )
                .execute()
            )
            batch = resp.get("files") or []
            if not batch:
                break
            file_metas.extend(batch)
            page_token = resp.get("nextPageToken")
            if not page_token:
                break

        return file_metas if unlimited else file_metas[: int(limit or 0)]

    def _download_single_meta(
        self, service: Any, meta: dict[str, Any], max_bytes: int
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Tekil Drive dosyasını RAM'e indirir; başarısızsa ('unsupported' | 'oversized') döner."""
        file_id = str(meta.get("id") or "").strip()
        mime_type = str(meta.get("mimeType") or "").strip()
        if not file_id or mime_type not in ALL_SUPPORTED_MIME_TYPES:
            return None, "unsupported"

        raw_size = meta.get("size")
        if raw_size is not None:
            try:
                if int(raw_size) > max_bytes:
                    return None, "oversized"
            except (TypeError, ValueError):
                pass

        try:
            if mime_type in GOOGLE_EXPORT_MIME_MAP:
                export_mime, _ = GOOGLE_EXPORT_MIME_MAP[mime_type]
                req = service.files().export_media(fileId=file_id, mimeType=export_mime)
                raw_bytes = self._download_request_to_bytes(req)
            else:
                req = service.files().get_media(fileId=file_id)
                raw_bytes = self._download_request_to_bytes(req)
        except Exception as exc:
            logger.warning("Google Drive dosyası indirilemedi (atlandı): %s", type(exc).__name__)
            return None, "unsupported"

        if len(raw_bytes) > max_bytes:
            return None, "oversized"
        if not raw_bytes:
            return None, "empty"

        return (
            {
                "id": file_id,
                "name": str(meta.get("name") or "Adsız Drive Belgesi"),
                "mimeType": mime_type,
                "modifiedTime": str(meta.get("modifiedTime") or ""),
                "raw_bytes": raw_bytes,
            },
            None,
        )

    def _items_to_records(
        self,
        raw_files: list[dict[str, Any]],
        *,
        category: str,
        redact_pii: bool,
    ) -> list[RawRecord]:
        now_iso = self.utc_now_iso()
        records: list[RawRecord] = []

        for item in raw_files:
            file_id = str(item.get("id") or "").strip()
            name = str(item.get("name") or "Adsız Drive Belgesi").strip()
            mime_type = str(item.get("mimeType") or "").strip()
            modified_time = str(item.get("modifiedTime") or "").strip()
            raw_bytes: bytes = item.get("raw_bytes") or b""

            if not raw_bytes:
                continue

            bytes_digest = self.compute_sha256(raw_bytes)
            hash_basis = f"gdrive|{file_id}|{modified_time}|{bytes_digest}|{redact_pii}"
            content_hash = self.compute_sha256(hash_basis.encode("utf-8"))

            records.append(
                RawRecord(
                    payload={
                        "file": item,
                        "redact_pii": redact_pii,
                    },
                    filename=name,
                    category=category,
                    content_hash=content_hash,
                    upload_date=modified_time or now_iso,
                    extra_metadata={
                        "drive_file_id": file_id,
                        "mime_type": mime_type,
                        "pii_redacted": bool(redact_pii),
                    },
                )
            )
        return records

    def iter_document_batches(
        self,
        *,
        limit: int | None = None,
        category: str | None = None,
        query: str | None = None,
        only_owned: bool = False,
        redact_pii: bool = True,
        existing_file_ids: set[str] | None = None,
        batch_size: int = 10,
        should_cancel: Callable[[], bool] | None = None,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> Iterator[list[list[Document]]]:
        """Google Drive dosyalarını parti parti RAM'e indirip dosya bazlı gruplanmış Document üretir."""
        resolved_category = (category or "").strip() or self._settings.GOOGLE_DRIVE_DEFAULT_CATEGORY
        creds = self._auth.get_credentials(required_scope=self._settings.GOOGLE_DRIVE_SCOPE)
        service = build("drive", "v3", credentials=creds, cache_discovery=False)

        target_metas = self._list_drive_file_metas(
            service,
            limit=limit,
            query=query,
            only_owned=only_owned,
            should_cancel=should_cancel,
        )
        known_ids = existing_file_ids or set()
        max_bytes = self._settings.GOOGLE_DRIVE_MAX_FILE_MB * 1024 * 1024

        pending_metas: list[dict[str, Any]] = []
        already_indexed = 0
        for meta in target_metas:
            fid = str(meta.get("id") or "").strip()
            if fid and fid in known_ids:
                already_indexed += 1
            else:
                pending_metas.append(meta)

        if on_progress:
            on_progress(
                {
                    "phase": "fetch",
                    "total_discovered": len(target_metas),
                    "duplicates_pre": already_indexed,
                    "processed": already_indexed,
                }
            )

        self.last_stats = GoogleDriveLoadStats(fetched_count=len(target_metas))

        for start in range(0, len(pending_metas), batch_size):
            if should_cancel and should_cancel():
                break
            chunk_metas = pending_metas[start : start + batch_size]
            downloaded_batch: list[dict[str, Any]] = []
            batch_skipped = 0

            for meta in chunk_metas:
                if should_cancel and should_cancel():
                    break
                item, skip_reason = self._download_single_meta(service, meta, max_bytes)
                if item is not None:
                    downloaded_batch.append(item)
                elif skip_reason == "oversized":
                    self.last_stats.skipped_oversized_count += 1
                    batch_skipped += 1
                elif skip_reason == "unsupported":
                    self.last_stats.skipped_unsupported_count += 1
                    batch_skipped += 1
                else:
                    batch_skipped += 1

            records = self._items_to_records(
                downloaded_batch, category=resolved_category, redact_pii=redact_pii
            )
            file_groups: list[list[Document]] = []
            redacted_in_batch = 0

            for rec in records:
                parsed = self.parse([rec])
                docs = self.to_documents(parsed)
                if docs:
                    file_groups.append(docs)
                if self.last_stats.redacted_items_count:
                    redacted_in_batch += 1

            if on_progress:
                on_progress(
                    {
                        "phase": "index",
                        "batch_fetched": len(chunk_metas),
                        "batch_skipped": batch_skipped,
                        "batch_redacted": redacted_in_batch,
                        "current_item": (
                            file_groups[0][0].metadata.get("filename", "") if file_groups else ""
                        ),
                    }
                )
            if file_groups:
                yield file_groups

    def _fetch_drive_files(
        self,
        limit: int | None,
        query: str | None = None,
        only_owned: bool = False,
        existing_file_ids: set[str] | None = None,
    ) -> tuple[list[dict[str, Any]], int, int]:
        """Drive API v3 üzerinden sınırsız (limit=None/0) veya N dosya metadata ve RAM baytlarını çeker."""
        creds = self._auth.get_credentials(required_scope=self._settings.GOOGLE_DRIVE_SCOPE)
        service = build("drive", "v3", credentials=creds, cache_discovery=False)

        target_metas = self._list_drive_file_metas(
            service,
            limit=limit,
            query=query,
            only_owned=only_owned,
        )
        max_bytes = self._settings.GOOGLE_DRIVE_MAX_FILE_MB * 1024 * 1024
        known_ids = existing_file_ids or set()

        downloaded_items: list[dict[str, Any]] = []
        skipped_unsupported = 0
        skipped_oversized = 0

        for meta in target_metas:
            file_id = str(meta.get("id") or "").strip()
            if file_id and file_id in known_ids:
                continue
            item, skip_reason = self._download_single_meta(service, meta, max_bytes)
            if item is not None:
                downloaded_items.append(item)
            elif skip_reason == "oversized":
                skipped_oversized += 1
            elif skip_reason == "unsupported":
                skipped_unsupported += 1

        return downloaded_items, skipped_unsupported, skipped_oversized

    def fetch(
        self,
        limit: int | None = None,
        category: str | None = None,
        query: str | None = None,
        only_owned: bool = False,
        redact_pii: bool = True,
        existing_file_ids: set[str] | None = None,
        files: list[dict[str, Any]] | None = None,
    ) -> list[RawRecord]:
        """Drive dosyalarını RAM'de çeker ve kararlı SHA-256 içerik özeti oluşturur."""
        resolved_category = (category or "").strip() or self._settings.GOOGLE_DRIVE_DEFAULT_CATEGORY
        unlimited = limit is None or limit <= 0

        if files is not None:
            raw_files = files if unlimited else files[: int(limit or 0)]
            skipped_unsupported = 0
            skipped_oversized = 0
        else:
            raw_files, skipped_unsupported, skipped_oversized = self._fetch_drive_files(
                limit=limit,
                query=query,
                only_owned=only_owned,
                existing_file_ids=existing_file_ids,
            )

        self.last_stats = GoogleDriveLoadStats(
            fetched_count=len(raw_files),
            skipped_unsupported_count=skipped_unsupported,
            skipped_oversized_count=skipped_oversized,
        )

        return self._items_to_records(
            raw_files,
            category=resolved_category,
            redact_pii=redact_pii,
        )

    def parse(self, raw_records: list[RawRecord]) -> list[ParsedContent]:
        """RAM içindeki Drive dosyalarını (PDF/DOCX/Docs/Sheets/Slides/TXT) metne dönüştürür."""
        parsed_items: list[ParsedContent] = []
        redacted_files = 0

        for record in raw_records:
            envelope = record.payload or {}
            file_item: dict[str, Any] = envelope.get("file") or {}
            redact_pii = bool(envelope.get("redact_pii", True))
            mime_type = str(file_item.get("mimeType") or "").strip()
            raw_bytes: bytes = file_item.get("raw_bytes") or b""

            if not raw_bytes:
                continue

            segments: list[tuple[str, int | None]] = []
            try:
                if mime_type == "application/pdf":
                    segments = self._extract_pdf_pages(raw_bytes)
                elif (
                    mime_type
                    == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                ):
                    text = self._extract_docx_text(raw_bytes)
                    if text:
                        segments = [(text, None)]
                elif (
                    mime_type
                    == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
                ):
                    segments = self._extract_pptx_slides(raw_bytes)
                elif (
                    mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ):
                    segments = self._extract_xlsx_sheets(raw_bytes)
                else:
                    text = _decode_text_bytes(raw_bytes).strip()
                    if text:
                        segments = [(text, None)]
            except Exception as exc:
                logger.warning(
                    "Google Drive dosyası ayrıştırılamadı (atlandı): %s", type(exc).__name__
                )
                self.last_stats.skipped_unsupported_count += 1
                continue

            if not segments:
                continue

            type_label = (
                GOOGLE_EXPORT_MIME_MAP[mime_type][1]
                if mime_type in GOOGLE_EXPORT_MIME_MAP
                else SUPPORTED_BINARY_MIME_TYPES.get(mime_type, "Drive Belgesi")
            )

            file_had_redaction = False
            for text_block, page_num in segments:
                clean_text = text_block.strip()
                if not clean_text:
                    continue

                redaction_count = 0
                if redact_pii:
                    red_res = redact_sensitive_text(clean_text)
                    clean_text = red_res.text
                    redaction_count = red_res.total_redactions
                    if redaction_count > 0:
                        file_had_redaction = True

                header = f"[Google Drive · {type_label}]\nDosya: {record.filename}\n\n"
                extra = dict(record.extra_metadata)
                extra["drive_doc_type"] = type_label
                extra["redaction_count"] = redaction_count
                if page_num is not None:
                    extra["page"] = page_num

                parsed_items.append(
                    ParsedContent(
                        text=f"{header}{clean_text}".strip(),
                        filename=record.filename,
                        category=record.category,
                        content_hash=record.content_hash,
                        upload_date=record.upload_date,
                        extra_metadata=extra,
                    )
                )

            if file_had_redaction:
                redacted_files += 1

        self.last_stats.redacted_items_count = redacted_files
        return parsed_items

    @staticmethod
    def _extract_pdf_pages(raw_bytes: bytes) -> list[tuple[str, int | None]]:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages: list[tuple[str, int | None]] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = read_pdf_page(page)
            if text:
                pages.append((text, idx))
        return pages

    @staticmethod
    def _extract_docx_text(raw_bytes: bytes) -> str:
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
        return "\n\n".join(blocks).strip()

    @staticmethod
    def _extract_pptx_slides(raw_bytes: bytes) -> list[tuple[str, int | None]]:
        prs = Presentation(io.BytesIO(raw_bytes))
        slides: list[tuple[str, int | None]] = []
        for idx, slide in enumerate(prs.slides, start=1):
            blocks: list[str] = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text_frame:
                    t = shape.text_frame.text.strip()
                    if t:
                        blocks.append(t)
                if getattr(shape, "has_table", False) and shape.table:
                    for row in shape.table.rows:
                        cells = [c.text.strip() for c in row.cells if c.text.strip()]
                        if cells:
                            blocks.append(" | ".join(cells))
            combined = "\n".join(blocks).strip()
            if combined:
                slides.append((f"[Slayt {idx}]\n{combined}", idx))
        return slides

    @staticmethod
    def _extract_xlsx_sheets(raw_bytes: bytes) -> list[tuple[str, int | None]]:
        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        sheets: list[tuple[str, int | None]] = []
        try:
            for idx, name in enumerate(wb.sheetnames, start=1):
                ws = wb[name]
                rows_text: list[str] = []
                for r_num, row in enumerate(ws.iter_rows(values_only=True), start=1):
                    if r_num > 1500:
                        break
                    cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                    if cells:
                        rows_text.append(" | ".join(cells))
                if rows_text:
                    sheets.append((f"[Sayfa: {name}]\n" + "\n".join(rows_text), idx))
        finally:
            wb.close()
        return sheets

    def load_with_stats(self, **kwargs: Any) -> tuple[list[Document], GoogleDriveLoadStats]:
        """Dokümanları yükler ve gizlilik/filtreleme istatistikleriyle birlikte döner."""
        docs = self.load(**kwargs)
        return docs, self.last_stats


@lru_cache
def get_google_drive_connector() -> GoogleDriveConnector:
    """Paylaşılan GoogleDriveConnector tekil örneğini döner."""
    return GoogleDriveConnector()
