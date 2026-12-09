"""Outlook (Microsoft Graph): Junk/Silinmiş klasör dışlama, sayfalama ve ek dosya okuma testleri.

Graph, `httpx.MockTransport` ile taklit edilir; gerçek ağ çağrısı yapılmaz.
"""

from __future__ import annotations

import base64
import io
import re
from typing import Any

import httpx
import pytest
from docx import Document as DocxDocument
from langchain_core.documents import Document

from rag_assistant.connectors import outlook
from rag_assistant.connectors.attachments import MAX_ATTACHMENTS_PER_MESSAGE
from rag_assistant.connectors.outlook import OutlookConnector
from rag_assistant.core.settings import Settings

IBAN = "TR33 0006 1005 1978 6457 8413 26"
GRAPH = "https://graph.microsoft.com/v1.0"
FILE_ATT = "#microsoft.graph.fileAttachment"


def _docx_b64(*paragraphs: str) -> str:
    doc = DocxDocument()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _msg(
    msg_id: str,
    subject: str = "Konu",
    *,
    folder: str = "INBOX",
    has_attachments: bool = False,
    received: str = "2026-12-05T10:00:00Z",
) -> dict[str, Any]:
    return {
        "id": msg_id,
        "subject": subject,
        "from": {"emailAddress": {"name": "Ayşe", "address": "ayse@ornek.com"}},
        "toRecipients": [],
        "receivedDateTime": received,
        "body": {"contentType": "text", "content": f"{subject} gövdesi"},
        "bodyPreview": subject,
        "parentFolderId": folder,
        "hasAttachments": has_attachments,
    }


def _att(
    att_id: str,
    name: str,
    *,
    size: int = 100,
    inline: bool = False,
    odata_type: str = FILE_ATT,
) -> dict[str, Any]:
    return {
        "@odata.type": odata_type,
        "id": att_id,
        "name": name,
        "size": size,
        "isInline": inline,
        "contentType": "application/octet-stream",
    }


class _FakeGraph:
    """Graph uç noktalarını taklit eder ve gelen istekleri kaydeder."""

    def __init__(
        self,
        pages: list[list[dict[str, Any]]],
        *,
        attachments: dict[str, list[dict[str, Any]]] | None = None,
        contents: dict[str, str] | None = None,
        failing_attachment_ids: set[str] | None = None,
        folder_status: int = 200,
        first_message_status: int = 200,
    ) -> None:
        self.pages = pages
        self.attachments = attachments or {}
        self.contents = contents or {}
        self.failing = failing_attachment_ids or set()
        self.folder_status = folder_status
        self.first_message_status = first_message_status
        self.requests: list[httpx.Request] = []
        self._message_calls = 0

    def paths(self) -> list[str]:
        return [r.url.path.removeprefix("/v1.0") for r in self.requests]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/v1.0")

        if path in ("/me/mailFolders/junkemail", "/me/mailFolders/deleteditems"):
            if self.folder_status != 200:
                return httpx.Response(self.folder_status, json={})
            return httpx.Response(200, json={"id": "JUNK" if "junk" in path else "DELETED"})

        if path == "/me/messages":
            self._message_calls += 1
            if self._message_calls == 1 and self.first_message_status != 200:
                return httpx.Response(
                    self.first_message_status, headers={"Retry-After": "0"}, json={}
                )
            index = int(request.url.params.get("page", 0))
            body: dict[str, Any] = {"value": self.pages[index]}
            if index + 1 < len(self.pages):
                body["@odata.nextLink"] = f"{GRAPH}/me/messages?page={index + 1}"
            return httpx.Response(200, json=body)

        if m := re.fullmatch(r"/me/messages/([^/]+)/attachments", path):
            return httpx.Response(200, json={"value": self.attachments.get(m.group(1), [])})

        if m := re.fullmatch(r"/me/messages/[^/]+/attachments/([^/]+)", path):
            if m.group(1) in self.failing:
                return httpx.Response(500, json={})
            return httpx.Response(200, json={"contentBytes": self.contents[m.group(1)]})

        return httpx.Response(404, json={})


@pytest.fixture()
def cfg(temp_settings: Settings) -> Settings:
    return temp_settings


def _connector(
    cfg: Settings, graph: _FakeGraph, monkeypatch: pytest.MonkeyPatch
) -> OutlookConnector:
    real_client = httpx.Client
    monkeypatch.setattr(
        outlook.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(graph), **kwargs),
    )
    monkeypatch.setattr(outlook.time, "sleep", lambda _seconds: None)
    return OutlookConnector(cfg)


def _pages(connector: OutlookConnector, limit: int | None = None) -> list[list[dict[str, Any]]]:
    return list(connector._iter_graph_pages(limit=limit, access_token="tok"))


def _docs(connector: OutlookConnector, **kwargs: Any) -> list[Document]:
    batches = connector.iter_document_batches(access_token="tok", **kwargs)
    return [doc for batch in batches for doc in batch]


def _ids(pages: list[list[dict[str, Any]]]) -> list[str]:
    return [m["id"] for page in pages for m in page]


# ---------------------------------------------------------------------------
# Junk / Silinmiş Öğeler dışlama
# ---------------------------------------------------------------------------


def test_junk_and_deleted_folders_are_excluded(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph(
        [[_msg("in1"), _msg("junk1", folder="JUNK"), _msg("del1", folder="DELETED")]]
    )

    pages = _pages(_connector(cfg, graph, monkeypatch))

    assert _ids(pages) == ["in1"]


def test_a_page_made_only_of_junk_does_not_stop_paging(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph([[_msg("j1", folder="JUNK"), _msg("j2", folder="JUNK")], [_msg("in2")]])

    pages = _pages(_connector(cfg, graph, monkeypatch))

    assert _ids(pages) == ["in2"]


def test_limit_counts_only_kept_messages(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph([[_msg("junk", folder="JUNK"), _msg("a"), _msg("b"), _msg("c")]])

    pages = _pages(_connector(cfg, graph, monkeypatch), limit=2)

    assert _ids(pages) == ["a", "b"]


def test_unresolvable_folders_do_not_break_the_sync(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph([[_msg("in1"), _msg("junk1", folder="JUNK")]], folder_status=404)

    pages = _pages(_connector(cfg, graph, monkeypatch))

    assert _ids(pages) == ["in1", "junk1"]  # elenecek klasör bilinmiyor: hiçbir şey elenmez


def test_exclusion_can_be_turned_off(cfg: Settings, monkeypatch) -> None:
    cfg = cfg.model_copy(update={"OUTLOOK_EXCLUDE_JUNK_AND_DELETED": False})
    graph = _FakeGraph([[_msg("in1"), _msg("junk1", folder="JUNK")]])

    pages = _pages(_connector(cfg, graph, monkeypatch))

    assert _ids(pages) == ["in1", "junk1"]
    assert not any("mailFolders" in p for p in graph.paths())


def test_message_request_asks_for_folder_and_attachment_flags(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph([[_msg("in1")]])

    _pages(_connector(cfg, graph, monkeypatch))

    request = next(r for r in graph.requests if r.url.path.endswith("/me/messages"))
    select = request.url.params["$select"].split(",")
    assert "parentFolderId" in select
    assert "hasAttachments" in select


def test_rate_limited_requests_are_retried(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph([[_msg("in1")]], first_message_status=429)

    pages = _pages(_connector(cfg, graph, monkeypatch))

    assert _ids(pages) == ["in1"]
    assert graph.paths().count("/me/messages") == 2


def test_unauthorized_response_raises_permission_error(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph([[_msg("in1")]], first_message_status=401)

    with pytest.raises(PermissionError, match="401"):
        _pages(_connector(cfg, graph, monkeypatch))


# ---------------------------------------------------------------------------
# Ek dosyalar
# ---------------------------------------------------------------------------


def test_attachment_text_is_added_to_the_email_document(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph(
        [[_msg("m1", "Sözleşme", has_attachments=True)]],
        attachments={
            "m1": [
                _att("a1", "sozlesme.docx"),
                _att("a2", "imza.png", inline=True),
                _att("a3", "foto.jpg"),
                _att("a4", "iç mesaj", odata_type="#microsoft.graph.itemAttachment"),
            ]
        },
        contents={"a1": _docx_b64("Kira bedeli aylık 15000 TL'dir.")},
    )

    (doc,) = _docs(_connector(cfg, graph, monkeypatch))

    assert "Ekler: sozlesme.docx, foto.jpg" in doc.page_content
    assert "[Ek içeriği: sozlesme.docx]" in doc.page_content
    assert "Kira bedeli aylık 15000 TL" in doc.page_content
    assert doc.metadata["attachment_count"] == 2
    downloads = [p for p in graph.paths() if re.fullmatch(r"/me/messages/m1/attachments/\w+", p)]
    assert downloads == ["/me/messages/m1/attachments/a1"]  # yalnızca desteklenen dosya indi


def test_messages_without_attachments_make_no_attachment_requests(
    cfg: Settings, monkeypatch
) -> None:
    graph = _FakeGraph([[_msg("m1"), _msg("m2")]])

    docs = _docs(_connector(cfg, graph, monkeypatch))

    assert len(docs) == 2
    assert not any("/attachments" in p for p in graph.paths())


def test_already_indexed_messages_are_not_re_downloaded(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph(
        [[_msg("old", has_attachments=True)]], attachments={"old": [_att("a1", "x.txt")]}
    )

    docs = _docs(_connector(cfg, graph, monkeypatch), existing_message_ids={"old"})

    assert docs == []
    assert not any("/attachments" in p for p in graph.paths())


def test_oversized_attachment_is_listed_but_not_downloaded(cfg: Settings, monkeypatch) -> None:
    huge = cfg.OUTLOOK_ATTACHMENT_MAX_MB * 1024 * 1024 + 1
    graph = _FakeGraph(
        [[_msg("m1", has_attachments=True)]],
        attachments={"m1": [_att("big", "buyuk.txt", size=huge)]},
    )

    (doc,) = _docs(_connector(cfg, graph, monkeypatch))

    assert "Ekler: buyuk.txt" in doc.page_content
    assert "[Ek içeriği" not in doc.page_content
    assert not any(p.endswith("/attachments/big") for p in graph.paths())


def test_one_failing_attachment_does_not_lose_the_others(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph(
        [[_msg("m1", has_attachments=True)]],
        attachments={"m1": [_att("bad", "bozuk.docx"), _att("ok", "saglam.docx")]},
        contents={"ok": _docx_b64("sağlam ek")},
        failing_attachment_ids={"bad"},
    )

    (doc,) = _docs(_connector(cfg, graph, monkeypatch))

    assert "sağlam ek" in doc.page_content
    assert "Ekler: bozuk.docx, saglam.docx" in doc.page_content


def test_at_most_five_attachments_are_read_per_message(cfg: Settings, monkeypatch) -> None:
    count = MAX_ATTACHMENTS_PER_MESSAGE + 3
    graph = _FakeGraph(
        [[_msg("m1", has_attachments=True)]],
        attachments={"m1": [_att(f"a{i}", f"ek{i}.txt") for i in range(count)]},
        contents={
            f"a{i}": base64.b64encode(f"ek {i}".encode()).decode("ascii") for i in range(count)
        },
    )

    (doc,) = _docs(_connector(cfg, graph, monkeypatch))

    downloads = [p for p in graph.paths() if re.fullmatch(r"/me/messages/m1/attachments/\w+", p)]
    assert len(downloads) == MAX_ATTACHMENTS_PER_MESSAGE
    assert doc.metadata["attachment_count"] == count


def test_attachments_can_be_turned_off(cfg: Settings, monkeypatch) -> None:
    cfg = cfg.model_copy(update={"OUTLOOK_INDEX_ATTACHMENTS": False})
    graph = _FakeGraph(
        [[_msg("m1", has_attachments=True)]], attachments={"m1": [_att("a1", "x.txt")]}
    )

    (doc,) = _docs(_connector(cfg, graph, monkeypatch))

    assert not any("/attachments" in p for p in graph.paths())
    assert "Ekler" not in doc.page_content


def test_pii_in_attachments_is_redacted_like_the_email_body(cfg: Settings, monkeypatch) -> None:
    graph = _FakeGraph(
        [[_msg("m1", has_attachments=True)]],
        attachments={"m1": [_att("a1", "odeme.txt")]},
        contents={"a1": base64.b64encode(f"Ödeme IBAN: {IBAN}".encode()).decode("ascii")},
    )
    connector = _connector(cfg, graph, monkeypatch)

    redacted = _docs(connector, redact_pii=True)[0].page_content
    plain = _docs(connector, redact_pii=False)[0].page_content

    assert IBAN not in redacted
    assert IBAN in plain


def test_fetch_with_prepared_messages_never_touches_the_network(cfg: Settings) -> None:
    connector = OutlookConnector(cfg)  # Client yamalanmadı: ağ çağrısı olursa test düşer

    records = connector.fetch(messages=[_msg("m1", has_attachments=True)])

    assert [r.extra_metadata["email_id"] for r in records] == ["m1"]
