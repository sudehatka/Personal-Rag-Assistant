"""Bulunan parçaları kaynakça kayıtlarına ve modelin okuyacağı bağlam metnine dönüştürür."""

from __future__ import annotations

from langchain_core.documents import Document

from rag_assistant.rag.text_utils import clean_for_reading, display_title
from rag_assistant.schemas import SourceMetadata

MAIL_TYPES = frozenset({"gmail", "outlook"})


def is_mail(doc: Document) -> bool:
    return doc.metadata.get("source_type") in MAIL_TYPES


def extract_sources(documents: list[Document]) -> list[SourceMetadata]:
    """Kullanılan doküman parçalarından tekilleştirilmiş SourceMetadata listesi üretir."""
    sources: list[SourceMetadata] = []
    seen: set[tuple[str, int | None, int | None]] = set()

    for doc in documents:
        meta = doc.metadata or {}
        content_hash = str(meta.get("content_hash", ""))
        page = int(meta["page"]) if meta.get("page") is not None else None
        chunk_index = int(meta["chunk_index"]) if meta.get("chunk_index") is not None else None

        dedup_key = (content_hash, page, chunk_index)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        sources.append(
            SourceMetadata(
                source_type=str(meta.get("source_type", "local_file")),
                category=str(meta.get("category", "genel")),
                filename=str(meta.get("filename", "unknown")),
                upload_date=str(meta.get("upload_date", "")),
                content_hash=content_hash,
                page=page,
                chunk_index=chunk_index,
                **_citation_details(doc),
            )
        )

    return sources


def _citation_details(doc: Document) -> dict[str, str | None]:
    """Kaynakçada gösterilecek başlık, gönderen, konum, bağlantı ve dayanak metin."""
    meta = doc.metadata or {}
    source_type = str(meta.get("source_type", ""))
    url = None
    if source_type == "gmail" and meta.get("gmail_id"):
        url = f"https://mail.google.com/mail/u/0/#all/{meta['gmail_id']}"
    elif source_type == "google_drive" and meta.get("drive_file_id"):
        url = f"https://drive.google.com/open?id={meta['drive_file_id']}"
    location = meta.get("file_path") or meta.get("folder_name")
    return {
        "title": display_title(str(meta.get("filename", "unknown")), source_type),
        "sender": str(meta["sender"]) if meta.get("sender") else None,
        "location": str(location) if location else None,
        "url": url,
        "snippet": clean_for_reading(doc.page_content)[:400] or None,
    }


def format_context(documents: list[Document], max_chars: int) -> str:
    """Çekilen parçaları LLM için kaynak, tarih ve gönderen bilgisiyle biçimlendirir."""
    blocks: list[str] = []
    for idx, doc in enumerate(documents, start=1):
        meta = doc.metadata or {}
        source_type = str(meta.get("source_type", ""))
        filename = display_title(str(meta.get("filename", "bilinmeyen_kaynak")), source_type)
        upload_date = str(meta.get("upload_date") or "")[:16].replace("T", " ")
        sender = meta.get("sender")
        page = meta.get("page")

        header_parts = [f"Kaynak [{idx}]: {filename}"]
        if source_type:
            header_parts.append(f"Tür: {source_type}")
        if upload_date:
            header_parts.append(f"Tarih: {upload_date}")
        if sender:
            header_parts.append(f"Gönderen: {sender}")
        if page is not None:
            header_parts.append(f"Sayfa: {page}")

        content = clean_for_reading(doc.page_content)
        if len(content) > max_chars and not meta.get("is_passage"):
            content = content[:max_chars].rstrip() + "…"
        blocks.append(f"[{' | '.join(header_parts)}]\n{content}")
    return "\n\n---\n\n".join(blocks)
