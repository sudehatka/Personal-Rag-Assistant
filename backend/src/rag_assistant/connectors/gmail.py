"""Gmail API (Salt-Okunur OAuth 2.0) için gizlilik odaklı RAG connector.

Özellikler:
- Yalnızca `gmail.readonly` izni kullanır; e-posta göndermez, silmez veya değiştirmez.
- Spam ve Çöp Kutusu otomatik dışlanır; istenirse Tanıtım/Sosyal ve OTP/2FA/Şifre sıfırlama
  e-postaları indekslenmeden atlanır.
- `redact_pii=True` olduğunda TCKN, IBAN, kredi kartı, API anahtarı ve açık parolalar
  ChromaDB'ye yazılmadan önce yerel bellekte maskelenir.
- E-posta gövdeleri ham dosya olarak diske yazılmaz; tamamen bellekte işlenir.
"""

from __future__ import annotations

import base64
import logging
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from langchain_core.documents import Document

from rag_assistant.connectors.attachments import (
    MAX_ATTACHMENTS_PER_MESSAGE,
    extract_attachment_text,
    is_supported_attachment,
)
from rag_assistant.connectors.base import BaseConnector, ParsedContent, RawRecord
from rag_assistant.connectors.google_auth import GoogleAuthManager, get_google_auth_manager
from rag_assistant.connectors.html_text import html_to_clean_text
from rag_assistant.core.privacy import is_security_or_otp_email, redact_sensitive_text
from rag_assistant.core.settings import Settings, settings

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class GmailLoadStats:
    """Gmail çekme, gizlilik filtreleme ve maskeleme istatistikleri."""

    fetched_count: int = 0
    skipped_security_count: int = 0
    redacted_items_count: int = 0


def _decode_base64url(data: str | None) -> str:
    """Gmail API base64url gövdesini Türkçe karakter desteğiyle metne çözer."""
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    try:
        raw_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception:
        return ""

    for encoding in ("utf-8", "cp1254", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="ignore")


def _extract_headers_map(payload: dict[str, Any]) -> dict[str, str]:
    """MIME başlık listesini küçük harfli anahtar sözlüğüne çevirir."""
    headers: dict[str, str] = {}
    for item in payload.get("headers") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip().lower()
        value = str(item.get("value") or "").strip()
        if name and value and name not in headers:
            headers[name] = value
    return headers


def _extract_mime_bodies(payload: dict[str, Any]) -> tuple[list[str], list[str]]:
    """İç içe MIME parçalarından düz metin ve HTML gövdelerini özyinelemeli çıkarır."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    mime_type = str(payload.get("mimeType") or "").lower()
    body = payload.get("body") or {}
    data = body.get("data") if isinstance(body, dict) else None

    if mime_type == "text/plain" and data:
        text = _decode_base64url(data).strip()
        if text:
            plain_parts.append(text)
    elif mime_type == "text/html" and data:
        html = _decode_base64url(data).strip()
        if html:
            html_parts.append(html)

    for sub_part in payload.get("parts") or []:
        if isinstance(sub_part, dict):
            sub_plain, sub_html = _extract_mime_bodies(sub_part)
            plain_parts.extend(sub_plain)
            html_parts.extend(sub_html)

    return plain_parts, html_parts


def _iter_attachment_parts(payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """İç içe MIME ağacındaki dosya adı olan (ek) parçaları özyinelemeli döner."""
    if str(payload.get("filename") or "").strip():
        yield payload
    for sub_part in payload.get("parts") or []:
        if isinstance(sub_part, dict):
            yield from _iter_attachment_parts(sub_part)


def _internal_date_to_iso(internal_date_ms: str | int | None) -> str:
    """Gmail internalDate (epoch ms) değerini ISO-8601 UTC tarihine çevirir."""
    if not internal_date_ms:
        return ""
    try:
        epoch_sec = int(internal_date_ms) / 1000.0
        return datetime.fromtimestamp(epoch_sec, tz=UTC).isoformat()
    except (ValueError, TypeError, OSError):
        return ""


def _build_gmail_filename(subject: str, message_id: str) -> str:
    """E-posta konusu ve kısa kimliğinden kaynakça dostu başlık üretir."""
    clean_subject = re.sub(r"\s+", " ", subject).strip() or "(Konusuz E-posta)"
    if len(clean_subject) > 76:
        clean_subject = clean_subject[:73].rstrip() + "..."
    short_id = message_id[-8:] if message_id else ""
    return f"{clean_subject} [{short_id}]" if short_id else clean_subject


class GmailConnector(BaseConnector):
    """Google Gmail API üzerinden salt-okunur ve gizlilik filtreli e-posta connector'ı."""

    source_type: str = "gmail"

    def __init__(
        self,
        auth_manager: GoogleAuthManager | None = None,
        app_settings: Settings = settings,
    ) -> None:
        self._settings = app_settings
        self._auth = auth_manager or get_google_auth_manager()
        self.last_stats = GmailLoadStats()

    def _build_search_query(
        self,
        user_query: str | None = None,
        exclude_promotions: bool = True,
    ) -> str:
        """Spam/çöp kutusunu daima hariç tutan güvenli Gmail sorgusu oluşturur."""
        parts = ["-in:spam", "-in:trash"]
        if exclude_promotions:
            parts.extend(["-category:promotions", "-category:social"])
        if user_query and user_query.strip():
            parts.append(f"({user_query.strip()})")
        return " ".join(parts)

    def _messages_to_records(
        self,
        raw_messages: list[dict[str, Any]],
        *,
        category: str,
        exclude_security_emails: bool,
        redact_pii: bool,
    ) -> list[RawRecord]:
        now_iso = self.utc_now_iso()
        records: list[RawRecord] = []
        for msg in raw_messages:
            if not isinstance(msg, dict):
                continue

            msg_id = str(msg.get("id") or "").strip()
            payload = msg.get("payload") or {}
            headers = _extract_headers_map(payload) if isinstance(payload, dict) else {}

            subject = headers.get("subject") or "(Konusuz E-posta)"
            received_iso = _internal_date_to_iso(msg.get("internalDate")) or now_iso
            snippet = str(msg.get("snippet") or "")

            hash_basis = (
                f"gmail|{msg_id}|{msg.get('internalDate', '')}|{subject}|{snippet}|{redact_pii}"
            )
            content_hash = self.compute_sha256(hash_basis.encode("utf-8"))

            records.append(
                RawRecord(
                    payload={
                        "message": msg,
                        "exclude_security_emails": exclude_security_emails,
                        "redact_pii": redact_pii,
                    },
                    filename=_build_gmail_filename(subject, msg_id),
                    category=category,
                    content_hash=content_hash,
                    upload_date=received_iso,
                    extra_metadata={
                        "gmail_id": msg_id,
                        "pii_redacted": bool(redact_pii),
                    },
                )
            )
        return records

    @staticmethod
    def _get_message_with_retry(service: Any, msg_id: str) -> dict[str, Any] | None:
        for attempt in range(5):
            try:
                msg = (
                    service.users().messages().get(userId="me", id=msg_id, format="full").execute()
                )
                return msg if isinstance(msg, dict) else None
            except Exception as exc:
                err_str = str(exc)
                if "rateLimitExceeded" in err_str or "429" in err_str or "403" in err_str:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        return None

    def _attach_attachment_texts(self, service: Any, msg: dict[str, Any]) -> None:
        """Desteklenen ekleri RAM'e indirip metnini `msg`e ekler (`_attachments`, `_attachment_names`).

        Tek bir ekin hatası e-postanın kendisini ve diğer ekleri etkilemez.
        """
        payload = msg.get("payload")
        if not isinstance(payload, dict):
            return

        names: list[str] = []
        texts: list[dict[str, str]] = []
        max_bytes = self._settings.GMAIL_ATTACHMENT_MAX_MB * 1024 * 1024

        for part in _iter_attachment_parts(payload):
            filename = str(part.get("filename") or "").strip()
            names.append(filename)
            if (
                not self._settings.GMAIL_INDEX_ATTACHMENTS
                or not is_supported_attachment(filename)
                or len(texts) >= MAX_ATTACHMENTS_PER_MESSAGE
            ):
                continue

            body = part.get("body") if isinstance(part.get("body"), dict) else {}
            try:
                if int(body.get("size") or 0) > max_bytes:
                    logger.info("Büyük e-posta eki atlandı (%s).", Path(filename).suffix)
                    continue
                data = body.get("data")
                if not data and body.get("attachmentId"):
                    data = (
                        service.users()
                        .messages()
                        .attachments()
                        .get(userId="me", messageId=msg.get("id"), id=body["attachmentId"])
                        .execute()
                        .get("data")
                    )
                if not data:
                    continue
                raw_bytes = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
            except Exception:
                logger.warning("E-posta eki indirilemedi (atlandı).", exc_info=True)
                continue

            if len(raw_bytes) > max_bytes:
                continue
            text = extract_attachment_text(filename, raw_bytes)
            if text:
                texts.append({"filename": filename, "text": text})

        if names:
            msg["_attachment_names"] = names
        if texts:
            msg["_attachments"] = texts

    def _list_message_refs(
        self,
        service: Any,
        *,
        limit: int | None,
        query: str | None,
        exclude_promotions: bool,
        should_cancel: Callable[[], bool] | None = None,
    ) -> list[dict[str, Any]]:
        gmail_query = self._build_search_query(
            user_query=query,
            exclude_promotions=exclude_promotions,
        )
        unlimited = limit is None or limit <= 0
        message_refs: list[dict[str, Any]] = []
        page_token: str | None = None

        while unlimited or len(message_refs) < int(limit or 0):
            if should_cancel and should_cancel():
                break
            batch_size = 500 if unlimited else min(int(limit or 0) - len(message_refs), 500)
            req_kwargs: dict[str, Any] = {
                "userId": "me",
                "maxResults": batch_size,
                "q": gmail_query,
                "includeSpamTrash": False,
            }
            if page_token:
                req_kwargs["pageToken"] = page_token

            list_resp = service.users().messages().list(**req_kwargs).execute()
            batch = list_resp.get("messages") or []
            if not batch:
                break
            message_refs.extend(batch)
            page_token = list_resp.get("nextPageToken")
            if not page_token:
                break

        return message_refs if unlimited else message_refs[: int(limit or 0)]

    def iter_document_batches(
        self,
        *,
        limit: int | None = None,
        category: str | None = None,
        query: str | None = None,
        exclude_promotions: bool = False,
        exclude_security_emails: bool = False,
        redact_pii: bool = True,
        existing_message_ids: set[str] | None = None,
        batch_size: int = 25,
        should_cancel: Callable[[], bool] | None = None,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> Iterator[list[Document]]:
        """Gmail gelen kutusu ve bildirimleri parti parti okuyup Document listesi üretir."""
        resolved_category = (category or "").strip() or self._settings.GMAIL_DEFAULT_CATEGORY
        creds = self._auth.get_credentials(required_scope=self._settings.GOOGLE_GMAIL_SCOPE)
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)

        target_refs = self._list_message_refs(
            service,
            limit=limit,
            query=query,
            exclude_promotions=exclude_promotions,
            should_cancel=should_cancel,
        )
        known_ids = existing_message_ids or set()

        pending_ids: list[str] = []
        already_indexed = 0
        for ref in target_refs:
            mid = str(ref.get("id") or "").strip()
            if not mid:
                continue
            if mid in known_ids:
                already_indexed += 1
            else:
                pending_ids.append(mid)

        if on_progress:
            on_progress(
                {
                    "phase": "fetch",
                    "total_discovered": len(target_refs),
                    "duplicates_pre": already_indexed,
                    "processed": already_indexed,
                }
            )

        self.last_stats = GmailLoadStats(fetched_count=len(target_refs))
        fetched_calls = 0

        for start in range(0, len(pending_ids), batch_size):
            if should_cancel and should_cancel():
                break
            chunk_ids = pending_ids[start : start + batch_size]
            raw_batch: list[dict[str, Any]] = []
            for msg_id in chunk_ids:
                if should_cancel and should_cancel():
                    break
                if fetched_calls > 0 and fetched_calls % 20 == 0:
                    time.sleep(0.35)
                msg = self._get_message_with_retry(service, msg_id)
                fetched_calls += 1
                if msg is not None:
                    self._attach_attachment_texts(service, msg)
                    raw_batch.append(msg)

            if not raw_batch:
                continue
            records = self._messages_to_records(
                raw_batch,
                category=resolved_category,
                exclude_security_emails=exclude_security_emails,
                redact_pii=redact_pii,
            )
            parsed = self.parse(records)
            docs = self.to_documents(parsed)
            if on_progress:
                on_progress(
                    {
                        "phase": "index",
                        "batch_fetched": len(raw_batch),
                        "batch_skipped": self.last_stats.skipped_security_count,
                        "batch_redacted": self.last_stats.redacted_items_count,
                        "current_item": docs[0].metadata.get("filename", "") if docs else "",
                    }
                )
            if docs:
                yield docs

    def _fetch_gmail_messages(
        self,
        limit: int | None,
        query: str | None = None,
        exclude_promotions: bool = True,
        existing_message_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Gmail API v1 üzerinden sınırsız (limit=None/0) veya N adet e-postayı çeker."""
        creds = self._auth.get_credentials(required_scope=self._settings.GOOGLE_GMAIL_SCOPE)
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)

        target_refs = self._list_message_refs(
            service,
            limit=limit,
            query=query,
            exclude_promotions=exclude_promotions,
        )
        known_ids = existing_message_ids or set()
        detailed: list[dict[str, Any]] = []
        fetched_calls = 0

        for ref in target_refs:
            msg_id = str(ref.get("id") or "").strip()
            if not msg_id or msg_id in known_ids:
                continue
            if fetched_calls > 0 and fetched_calls % 20 == 0:
                time.sleep(0.45)

            msg = self._get_message_with_retry(service, msg_id)
            fetched_calls += 1
            if msg is not None:
                self._attach_attachment_texts(service, msg)
                detailed.append(msg)

        return detailed

    def fetch(
        self,
        limit: int | None = None,
        category: str | None = None,
        query: str | None = None,
        exclude_promotions: bool = False,
        exclude_security_emails: bool = False,
        redact_pii: bool = True,
        existing_message_ids: set[str] | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> list[RawRecord]:
        """Gmail'den ham e-posta kayıtlarını çeker ve kararlı SHA-256 özeti oluşturur."""
        resolved_category = (category or "").strip() or self._settings.GMAIL_DEFAULT_CATEGORY
        unlimited = limit is None or limit <= 0
        raw_messages = (
            (messages if unlimited else messages[: int(limit or 0)])
            if messages is not None
            else self._fetch_gmail_messages(
                limit=limit,
                query=query,
                exclude_promotions=exclude_promotions,
                existing_message_ids=existing_message_ids,
            )
        )

        self.last_stats = GmailLoadStats(fetched_count=len(raw_messages))
        return self._messages_to_records(
            raw_messages,
            category=resolved_category,
            exclude_security_emails=exclude_security_emails,
            redact_pii=redact_pii,
        )

    def parse(self, raw_records: list[RawRecord]) -> list[ParsedContent]:
        """MIME e-posta içeriğini temizler, güvenlik postalarını eler ve PII maskelemesi uygular."""
        parsed_items: list[ParsedContent] = []
        skipped_security = 0
        redacted_items = 0

        for record in raw_records:
            envelope = record.payload or {}
            msg: dict[str, Any] = envelope.get("message") or {}
            exclude_security = bool(envelope.get("exclude_security_emails", True))
            redact_pii = bool(envelope.get("redact_pii", True))

            payload = msg.get("payload") or {}
            headers = _extract_headers_map(payload) if isinstance(payload, dict) else {}

            subject = headers.get("subject") or "(Konusuz E-posta)"
            sender = headers.get("from") or ""
            recipients = headers.get("to") or ""
            date_header = headers.get("date") or record.upload_date
            snippet = str(msg.get("snippet") or "")

            if exclude_security and is_security_or_otp_email(subject, snippet, sender):
                skipped_security += 1
                continue

            plain_parts, html_parts = (
                _extract_mime_bodies(payload) if isinstance(payload, dict) else ([], [])
            )
            if plain_parts:
                body_text = "\n\n".join(plain_parts).strip()
            elif html_parts:
                body_text = html_to_clean_text("\n".join(html_parts))
            else:
                body_text = snippet.strip()

            attachment_texts = [
                (str(a.get("filename") or "ek"), str(a.get("text") or ""))
                for a in msg.get("_attachments") or []
            ]
            attachment_names = [str(n) for n in msg.get("_attachment_names") or []]

            redactions_for_item = 0
            display_subject = subject
            if redact_pii:
                subj_res = redact_sensitive_text(subject)
                body_res = redact_sensitive_text(body_text)
                display_subject = subj_res.text
                body_text = body_res.text
                redactions_for_item = subj_res.total_redactions + body_res.total_redactions
                masked_attachments: list[tuple[str, str]] = []
                for att_name, att_text in attachment_texts:
                    att_res = redact_sensitive_text(att_text)
                    masked_attachments.append((att_name, att_res.text))
                    redactions_for_item += att_res.total_redactions
                attachment_texts = masked_attachments
                if redactions_for_item > 0:
                    redacted_items += 1

            lines = [
                "[Gmail E-posta]",
                f"Konu: {display_subject}",
            ]
            if sender:
                lines.append(f"Gönderen: {sender}")
            if recipients:
                lines.append(f"Alıcılar: {recipients}")
            if date_header:
                lines.append(f"Tarih: {date_header}")
            if body_text:
                lines.append(f"\nİçerik:\n{body_text}")
            if attachment_names:
                lines.append(f"\nEkler: {', '.join(attachment_names)}")
            for att_name, att_text in attachment_texts:
                lines.append(f"\n[Ek içeriği: {att_name}]\n{att_text}")

            msg_id = str(msg.get("id") or "")
            safe_filename = _build_gmail_filename(display_subject, msg_id)

            extra = dict(record.extra_metadata)
            if sender:
                extra["sender"] = sender
            extra["redaction_count"] = redactions_for_item
            extra["attachment_count"] = len(attachment_names)

            parsed_items.append(
                ParsedContent(
                    text="\n".join(lines).strip(),
                    filename=safe_filename,
                    category=record.category,
                    content_hash=record.content_hash,
                    upload_date=record.upload_date,
                    extra_metadata=extra,
                )
            )

        self.last_stats.skipped_security_count = skipped_security
        self.last_stats.redacted_items_count = redacted_items
        return parsed_items

    def load_with_stats(self, **kwargs: Any) -> tuple[list[Document], GmailLoadStats]:
        """Dokümanları yükler ve gizlilik/filtreleme istatistikleriyle birlikte döner."""
        docs = self.load(**kwargs)
        return docs, self.last_stats


@lru_cache
def get_gmail_connector() -> GmailConnector:
    """Paylaşılan GmailConnector tekil örneğini döner."""
    return GmailConnector()
