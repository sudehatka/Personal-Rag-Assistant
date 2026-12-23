"""Sipariş/fatura soruları reklamlar yerine gerçek kayıtlardan cevaplanmalı."""

from __future__ import annotations

from langchain_core.documents import Document

from rag_assistant.rag.transactions import asks_price, find_records, has_amount


def _mail(subject: str, sender: str, day: str, text: str = "") -> Document:
    return Document(
        page_content=text,
        metadata={
            "source_type": "gmail",
            "filename": subject,
            "sender": sender,
            "upload_date": f"2026-{day}T10:00:00Z",
            "content_hash": subject,
            "chunk_index": 0,
        },
    )


_MAILS = [
    _mail("Bir şey mi unuttun? Sepetin bekliyor", "Vitamin Dükkanı", "12-20", "Toplam 1.886 TL"),
    _mail("111 numaralı siparişiniz onaylandı", "Vitamin Dükkanı", "04-29"),
    _mail("222 numaralı siparişiniz onaylandı", "Vitamin Dükkanı", "12-14"),
    _mail("333 numaralı siparişiniz onaylandı", "Kitapçı", "12-18"),
]


def test_records_of_the_named_shop_come_newest_first() -> None:
    found = find_records("Vitamin Dükkanı siparişimin tutarı", ["vitamin", "dukkani"], _MAILS)
    assert [d.metadata["filename"][:3] for d in found] == ["222", "111"]


def test_unknown_shop_and_other_questions_fall_through() -> None:
    assert find_records("Ayakkabıcı siparişim nerede", ["ayakkabici"], _MAILS) == []
    assert find_records("sipariş yönetimi dersi nedir", ["yonetimi"], _MAILS) == []


def test_amount_detection() -> None:
    assert asks_price("son siparişim ne kadar tuttu")
    assert (
        find_records("son siparişim ne kadar tuttu", ["son", "tuttu"], _MAILS)[0].metadata[
            "filename"
        ][:3]
        == "333"
    )
    assert has_amount("Sipariş Tutarı\n₺249,90")
    assert not has_amount("Siparişiniz yolda")


def test_bounced_mail_is_not_a_shipment():
    def mail(key: str, subject: str, day: str) -> Document:
        return Document(
            page_content=subject,
            metadata={
                "source_type": "gmail",
                "content_hash": key,
                "filename": subject,
                "upload_date": day,
            },
        )

    found = find_records(
        "kargom nerede",
        ["nerede"],
        [
            mail("a", "Delivery Status Notification (Failure)", "2026-12-23"),
            mail("b", "Siparişiniz kargoya verildi", "2026-12-15"),
        ],
    )
    assert [d.metadata["content_hash"] for d in found] == ["b"]
