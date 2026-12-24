"""Outlook bağlayıcısı: Microsoft Graph üzerinden e-postaları ve eklerini okur.

Oturum işlemleri `outlook_auth` modülündedir; burada yalnızca okuma ve belgeye dönüştürme yapılır.
"""

from __future__ import annotations

import base64
import logging
import re
import time
from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Any
from urllib.parse import quote

import httpx
from langchain_core.documents import Document

from rag_assistant.connectors.attachments import (
    MAX_ATTACHMENTS_PER_MESSAGE,
    extract_attachment_text,
    is_supported_attachment,
)
from rag_assistant.connectors.base import BaseConnector, ParsedContent, RawRecord
from rag_assistant.connectors.html_text import html_to_clean_text
from rag_assistant.connectors.outlook_auth import OutlookAuthManager
from rag_assistant.core.privacy import redact_sensitive_text
from rag_assistant.core.settings import Settings, settings
from rag_assistant.schemas import OutlookAuthStartResponse, OutlookStatusResponse

logger = logging.getLogger(__name__)

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
GRAPH_MESSAGES_URL = f"{GRAPH_BASE_URL}/me/messages"
_EXCLUDED_WELL_KNOWN_FOLDERS = ("junkemail", "deleteditems")
_FILE_ATTACHMENT_TYPE = "#microsoft.graph.fileAttachment"


def _graph_get(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str],
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    """GET isteği; 429 (hız sınırı) yanıtında Retry-After süresince bekleyip 5 kez dener."""
    response = client.get(url, headers=headers, params=params)
    for attempt in range(1, 5):
        if response.status_code != 429:
            break
        retry_after = float(response.headers.get("Retry-After") or attempt * 2)
        time.sleep(min(retry_after, 15.0))
        response = client.get(url, headers=headers, params=params)
    return response


def _format_email_address(recipient_obj: dict[str, Any] | None) -> str:
    """Microsoft Graph emailAddress nesnesini 'Ad Soyad <adres>' biçimine çevirir."""
    if not isinstance(recipient_obj, dict):
        return ""
    addr_obj = recipient_obj.get("emailAddress") or {}
    if not isinstance(addr_obj, dict):
        return ""
    name = str(addr_obj.get("name") or "").strip()
    address = str(addr_obj.get("address") or "").strip()
    if name and address and name.lower() != address.lower():
        return f"{name} <{address}>"
    return address or name


def _build_email_filename(subject: str, message_id: str) -> str:
    """E-posta konusu ve kısa kimliğinden okunabilir, kaynakça dostu bir başlık üretir."""
    clean_subject = re.sub(r"\s+", " ", subject).strip() or "(Konusuz E-posta)"
    if len(clean_subject) > 76:
        clean_subject = clean_subject[:73].rstrip() + "..."
    short_id = message_id[-8:] if message_id else ""
    return f"{clean_subject} [{short_id}]" if short_id else clean_subject


class OutlookConnector(BaseConnector):
    """Microsoft Graph API üzerinden Outlook e-postalarını çeken ve ayrıştıran connector."""

    source_type: str = "outlook"

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings
        self._settings.ensure_directories()
        self.auth = OutlookAuthManager(app_settings)

    def get_status(self) -> OutlookStatusResponse:
        return self.auth.get_status()

    def start_device_flow(self, client_id: str | None = None) -> OutlookAuthStartResponse:
        return self.auth.start_device_flow(client_id)

    # ------------------------------------------------------------------
    # BaseConnector: fetch -> parse -> to_documents
    # ------------------------------------------------------------------

    def _messages_to_records(
        self,
        raw_messages: list[dict[str, Any]],
        *,
        category: str,
        redact_pii: bool,
        known_ids: set[str],
    ) -> tuple[list[RawRecord], int]:
        records: list[RawRecord] = []
        now_iso = self.utc_now_iso()
        duplicates = 0

        for msg in raw_messages:
            if not isinstance(msg, dict):
                continue
            msg_id = str(msg.get("id") or "").strip()
            if msg_id and msg_id in known_ids:
                duplicates += 1
                continue

            subject = str(msg.get("subject") or "").strip() or "(Konusuz E-posta)"
            received_at = str(msg.get("receivedDateTime") or "").strip()
            body_obj = msg.get("body") or {}
            raw_body = (
                str(body_obj.get("content") or "")
                if isinstance(body_obj, dict)
                else str(body_obj or "")
            )
            body_preview = str(msg.get("bodyPreview") or "")

            hash_basis = f"{msg_id}|{received_at}|{subject}|{raw_body or body_preview}"
            content_hash = self.compute_sha256(hash_basis.encode("utf-8"))
            filename = _build_email_filename(subject, msg_id)

            records.append(
                RawRecord(
                    payload=msg,
                    filename=filename,
                    category=category,
                    content_hash=content_hash,
                    upload_date=received_at or now_iso,
                    extra_metadata={
                        "email_id": msg_id,
                        "received_date": received_at,
                        "pii_redacted": bool(redact_pii),
                    },
                )
            )
        return records, duplicates

    def fetch(
        self,
        limit: int | None = None,
        category: str | None = None,
        query: str | None = None,
        redact_pii: bool = True,
        existing_message_ids: set[str] | None = None,
        access_token: str | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> list[RawRecord]:
        """Microsoft Graph /me/messages üzerinden sınırsız (limit=None/0) veya N e-postayı çeker."""
        resolved_category = (category or "").strip() or self._settings.OUTLOOK_DEFAULT_CATEGORY
        unlimited = limit is None or limit <= 0
        raw_messages = (
            (messages if unlimited else messages[: int(limit or 0)])
            if messages is not None
            else self._fetch_graph_messages(limit=limit, query=query, access_token=access_token)
        )
        records, _ = self._messages_to_records(
            raw_messages,
            category=resolved_category,
            redact_pii=redact_pii,
            known_ids=existing_message_ids or set(),
        )
        if messages is None:  # hazır mesaj verilmişse (çevrimdışı kullanım) ağ çağrısı yapma
            self._enrich_with_attachments(records, access_token=access_token)
        return records

    def _iter_graph_pages(
        self,
        limit: int | None,
        query: str | None = None,
        access_token: str | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        """Microsoft Graph /me/messages sayfalarını teker teker stream eder."""
        token = access_token or self.auth.get_access_token()
        unlimited = limit is None or limit <= 0
        max_items = int(limit or 0)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Prefer": 'outlook.body-content-type="html"',
        }
        params: dict[str, Any] = {
            "$top": 100 if unlimited else min(max_items, 100),
            "$select": (
                "id,subject,from,toRecipients,receivedDateTime,body,bodyPreview,webLink,"
                "parentFolderId,hasAttachments"
            ),
        }
        cleaned_query = (query or "").strip()
        if cleaned_query:
            escaped = cleaned_query.replace('"', "")
            params["$search"] = f'"{escaped}"'
            headers["ConsistencyLevel"] = "eventual"
        else:
            params["$orderby"] = "receivedDateTime desc"

        fetched_total = 0
        next_url: str | None = GRAPH_MESSAGES_URL

        with httpx.Client(timeout=30.0) as client:
            excluded_folders = self._resolve_excluded_folder_ids(client, headers)
            while next_url and (unlimited or fetched_total < max_items):
                if should_cancel and should_cancel():
                    break
                response = _graph_get(
                    client,
                    next_url,
                    headers=headers,
                    params=params if next_url == GRAPH_MESSAGES_URL else None,
                )
                if response.status_code == 401:
                    raise PermissionError(
                        "Microsoft Graph yetkilendirmesi reddedildi (401). "
                        "Lütfen Outlook bağlantısını yenileyin."
                    )
                response.raise_for_status()
                data = response.json()
                page = data.get("value") or []
                if not isinstance(page, list) or not page:
                    break

                # Junk / Silinmiş Öğeler elenir; sayfanın tamamı elense bile sonraki sayfaya geçilir.
                batch = [
                    m
                    for m in page
                    if not (isinstance(m, dict) and m.get("parentFolderId") in excluded_folders)
                ]
                if not unlimited:
                    batch = batch[: max_items - fetched_total]
                if batch:
                    fetched_total += len(batch)
                    yield batch
                next_url = data.get("@odata.nextLink")

    def _resolve_excluded_folder_ids(
        self, client: httpx.Client, headers: dict[str, str]
    ) -> set[str]:
        """Gereksiz (Junk) ve Silinmiş Öğeler klasörlerinin kimliklerini bulur.

        `$orderby` ile birleştirilen sunucu tarafı `$filter` Graph'ta sık hata verdiği için
        eleme istemci tarafında `parentFolderId` ile yapılır. Kimlikler alınamazsa elenecek
        bir şey yoktur ve uyarı loglanır (senkron durmaz).
        """
        if not self._settings.OUTLOOK_EXCLUDE_JUNK_AND_DELETED:
            return set()
        folder_ids: set[str] = set()
        for name in _EXCLUDED_WELL_KNOWN_FOLDERS:
            try:
                response = _graph_get(
                    client,
                    f"{GRAPH_BASE_URL}/me/mailFolders/{name}",
                    headers=headers,
                    params={"$select": "id"},
                )
                folder_id = str(response.json().get("id") or "") if response.is_success else ""
            except (httpx.HTTPError, ValueError):
                logger.warning("Outlook '%s' klasörü çözümlenemedi.", name, exc_info=True)
                continue
            if folder_id:
                folder_ids.add(folder_id)
            else:
                logger.warning(
                    "Outlook '%s' klasörü bulunamadı (HTTP %s); bu klasör elenmeyecek.",
                    name,
                    response.status_code,
                )
        return folder_ids

    def _fetch_attachment_texts(
        self, client: httpx.Client, headers: dict[str, str], message_id: str
    ) -> tuple[list[str], list[dict[str, str]]]:
        """Bir e-postanın desteklenen eklerini RAM'e indirip (ek adları, metinler) döner."""
        base_url = f"{GRAPH_MESSAGES_URL}/{quote(message_id, safe='')}/attachments"
        max_bytes = self._settings.OUTLOOK_ATTACHMENT_MAX_MB * 1024 * 1024

        listing = _graph_get(
            client,
            base_url,
            headers=headers,
            params={"$select": "id,name,size,contentType,isInline"},
        )
        if not listing.is_success:
            logger.warning("Outlook ek listesi alınamadı (HTTP %s).", listing.status_code)
            return [], []

        names: list[str] = []
        texts: list[dict[str, str]] = []
        for att in listing.json().get("value") or []:
            if not isinstance(att, dict) or att.get("isInline"):
                continue  # imza logoları gibi gömülü görseller
            if att.get("@odata.type") not in (None, _FILE_ATTACHMENT_TYPE):
                continue  # iç içe gönderilmiş e-posta / takvim öğesi
            name = str(att.get("name") or "").strip()
            attachment_id = str(att.get("id") or "")
            if not name:
                continue
            names.append(name)

            if (
                not attachment_id
                or len(texts) >= MAX_ATTACHMENTS_PER_MESSAGE
                or not is_supported_attachment(name)
                or int(att.get("size") or 0) > max_bytes
            ):
                continue

            detail = _graph_get(
                client, f"{base_url}/{quote(attachment_id, safe='')}", headers=headers
            )
            if not detail.is_success:
                continue
            content = detail.json().get("contentBytes")
            if not content:
                continue
            raw_bytes = base64.b64decode(content)
            if len(raw_bytes) > max_bytes:
                continue
            text = extract_attachment_text(name, raw_bytes)
            if text:
                texts.append({"filename": name, "text": text})
        return names, texts

    def _enrich_with_attachments(
        self,
        records: list[RawRecord],
        *,
        access_token: str | None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """Ekli e-postalara `_attachment_names` / `_attachments` ekler (yalnızca yeni kayıtlar).

        Tek bir e-postanın ek hatası diğerlerini ve e-postanın kendisini etkilemez.
        """
        if not self._settings.OUTLOOK_INDEX_ATTACHMENTS:
            return
        targets = [
            r
            for r in records
            if isinstance(r.payload, dict)
            and r.payload.get("hasAttachments")
            and r.extra_metadata.get("email_id")
        ]
        if not targets:
            return

        token = access_token or self.auth.get_access_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        with httpx.Client(timeout=30.0) as client:
            for record in targets:
                if should_cancel and should_cancel():
                    break
                try:
                    names, texts = self._fetch_attachment_texts(
                        client, headers, str(record.extra_metadata["email_id"])
                    )
                except (httpx.HTTPError, ValueError):
                    logger.warning("Outlook e-posta ekleri okunamadı (atlandı).", exc_info=True)
                    continue
                if names:
                    record.payload["_attachment_names"] = names
                if texts:
                    record.payload["_attachments"] = texts

    def iter_document_batches(
        self,
        *,
        limit: int | None = None,
        category: str | None = None,
        query: str | None = None,
        redact_pii: bool = True,
        existing_message_ids: set[str] | None = None,
        batch_size: int = 25,
        access_token: str | None = None,
        should_cancel: Callable[[], bool] | None = None,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> Iterator[list[Document]]:
        """Outlook e-posta sayfalarını artırımlı olarak okuyup batch_size boyutlu Document listeleri üretir."""
        resolved_category = (category or "").strip() or self._settings.OUTLOOK_DEFAULT_CATEGORY
        known_ids = set(existing_message_ids or set())
        discovered = 0

        for page in self._iter_graph_pages(
            limit=limit,
            query=query,
            access_token=access_token,
            should_cancel=should_cancel,
        ):
            if should_cancel and should_cancel():
                break
            discovered += len(page)
            records, dupes = self._messages_to_records(
                page,
                category=resolved_category,
                redact_pii=redact_pii,
                known_ids=known_ids,
            )
            for rec in records:
                eid = str(rec.extra_metadata.get("email_id") or "")
                if eid:
                    known_ids.add(eid)

            if on_progress:
                on_progress(
                    {
                        "phase": "fetch",
                        "total_discovered": discovered,
                        "duplicates_pre": dupes,
                    }
                )

            if not records:
                continue

            self._enrich_with_attachments(
                records, access_token=access_token, should_cancel=should_cancel
            )

            for start in range(0, len(records), batch_size):
                if should_cancel and should_cancel():
                    break
                sub_records = records[start : start + batch_size]
                parsed = self.parse(sub_records)
                docs = self.to_documents(parsed)
                if on_progress:
                    on_progress(
                        {
                            "phase": "index",
                            "batch_fetched": len(sub_records),
                            "batch_redacted": sum(
                                1
                                for p in parsed
                                if int(p.extra_metadata.get("redaction_count", 0)) > 0
                            ),
                            "current_item": docs[0].metadata.get("filename", "") if docs else "",
                        }
                    )
                if docs:
                    yield docs

    def _fetch_graph_messages(
        self,
        limit: int | None,
        query: str | None = None,
        access_token: str | None = None,
    ) -> list[dict[str, Any]]:
        """Microsoft Graph /me/messages endpoint'inden sınırsız sayfalama ve arama destekli liste alır."""
        collected: list[dict[str, Any]] = []
        for page in self._iter_graph_pages(limit=limit, query=query, access_token=access_token):
            collected.extend(page)
        return collected

    def parse(self, raw_records: list[RawRecord]) -> list[ParsedContent]:
        """Ham Microsoft Graph e-postalarının HTML gövdesini temizleyip metin bloklarına çevirir."""
        parsed_items: list[ParsedContent] = []

        for record in raw_records:
            msg: dict[str, Any] = record.payload or {}
            subject = str(msg.get("subject") or "").strip() or "(Konusuz E-posta)"
            sender = _format_email_address(msg.get("from"))
            received_at = str(msg.get("receivedDateTime") or "").strip()

            to_list = msg.get("toRecipients") or []
            recipients = [
                formatted for item in to_list if (formatted := _format_email_address(item))
            ]

            body_obj = msg.get("body") or {}
            content_type = (
                str(body_obj.get("contentType") or "").lower() if isinstance(body_obj, dict) else ""
            )
            raw_content = (
                str(body_obj.get("content") or "")
                if isinstance(body_obj, dict)
                else str(body_obj or "")
            )

            if content_type == "html" or ("<" in raw_content and ">" in raw_content):
                body_text = html_to_clean_text(raw_content)
            else:
                body_text = raw_content.strip()

            if not body_text:
                body_text = str(msg.get("bodyPreview") or "").strip()

            attachment_texts = [
                (str(a.get("filename") or "ek"), str(a.get("text") or ""))
                for a in msg.get("_attachments") or []
            ]
            attachment_names = [str(n) for n in msg.get("_attachment_names") or []]

            redact_flag = bool(record.extra_metadata.get("pii_redacted", True))
            redaction_count = 0
            if redact_flag:
                subj_res = redact_sensitive_text(subject)
                body_res = redact_sensitive_text(body_text)
                subject = subj_res.text
                body_text = body_res.text
                redaction_count = subj_res.total_redactions + body_res.total_redactions
                masked_attachments: list[tuple[str, str]] = []
                for att_name, att_text in attachment_texts:
                    att_res = redact_sensitive_text(att_text)
                    masked_attachments.append((att_name, att_res.text))
                    redaction_count += att_res.total_redactions
                attachment_texts = masked_attachments

            lines = [
                "[Outlook E-posta]",
                f"Konu: {subject}",
            ]
            if sender:
                lines.append(f"Gönderen: {sender}")
            if recipients:
                lines.append(f"Alıcılar: {', '.join(recipients)}")
            if received_at:
                lines.append(f"Tarih: {received_at}")
            if body_text:
                lines.append(f"\nİçerik:\n{body_text}")
            if attachment_names:
                lines.append(f"\nEkler: {', '.join(attachment_names)}")
            for att_name, att_text in attachment_texts:
                lines.append(f"\n[Ek içeriği: {att_name}]\n{att_text}")

            extra = dict(record.extra_metadata)
            if sender:
                extra["sender"] = sender
            extra["redaction_count"] = redaction_count
            extra["attachment_count"] = len(attachment_names)

            parsed_items.append(
                ParsedContent(
                    text="\n".join(lines).strip(),
                    filename=record.filename,
                    category=record.category,
                    content_hash=record.content_hash,
                    upload_date=record.upload_date,
                    extra_metadata=extra,
                )
            )

        return parsed_items


@lru_cache
def get_outlook_connector() -> OutlookConnector:
    """Paylaşılan OutlookConnector tekil örneğini döner."""
    return OutlookConnector()
