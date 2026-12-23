"""Metin temizliği testleri."""

from __future__ import annotations

from rag_assistant.rag.text_utils import clean_for_reading, mail_preview

_LONG = "https://izleme.example/" + "a" * 60


def test_mail_preview_skips_links_rules_and_boilerplate() -> None:
    text = (
        f"Konu: Sipariş\nGönderen: Mağaza\n\nİçerik:\n<{_LONG}>\n{'-' * 70}\n"
        "Bu maili görüntüleyemiyorsanız tıklayınız.\nSiparişiniz yarın teslim edilecek."
    )
    assert mail_preview(text) == "Siparişiniz yarın teslim edilecek."


def test_long_links_and_images_are_hidden() -> None:
    cleaned = clean_for_reading(f"[image: Logo] Merhaba [ {_LONG} ] son")
    assert cleaned == "Merhaba (bağlantı) son"


def test_lines_with_only_a_link_are_dropped() -> None:
    assert clean_for_reading(f"Başlık\n{_LONG}\n<{_LONG}>\nMetin") == "Başlık\nMetin"
