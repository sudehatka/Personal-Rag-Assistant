"""PDF tablo okuma testi: tarih ile açıklama aynı satırda kalmalı."""

from __future__ import annotations

from rag_assistant.connectors.local import read_pdf_page
from rag_assistant.rag.tables import matching_date_rows


class _Page:
    def __init__(self, plain: str, layout: str) -> None:
        self._plain, self._layout = plain, layout

    def extract_text(self, extraction_mode: str = "plain") -> str:
        return self._layout if extraction_mode == "layout" else self._plain


def test_date_table_keeps_rows_together() -> None:
    plain = "\n".join(f"{day}.01.2027" for day in range(1, 9)) + "\nDönem Sonu Sınavları"
    layout = "28.12.2026     8.01.2027     Dönem Sonu Sınavları\n\n"
    assert read_pdf_page(_Page(plain, layout)) == "28.12.2026 | 8.01.2027 | Dönem Sonu Sınavları"


def test_ordinary_page_is_read_as_plain_text() -> None:
    assert read_pdf_page(_Page(" Yığın son giren ilk çıkar. ", "x")) == "Yığın son giren ilk çıkar."


def test_matching_rows_carry_their_term_heading() -> None:
    table = (
        "GÜZ YARIYILI\nBaşlangıç | Bitiş | Açıklama\n"
        "7.11.2026 | 15.11.2026 | Ara Sınavları\n"
        "28.12.2026 | 8.01.2027 | Dönem Sonu Sınavları\n"
        "BAHAR YARIYILI\n24.05.2027 | 4.06.2027 | Dönem Sonu Sınavları"
    )
    assert matching_date_rows(table, ["dönem", "sonu", "sınavları"]).splitlines() == [
        "GÜZ YARIYILI: Dönem Sonu (final) Sınavları: 28.12.2026 - 8.01.2027 tarihleri arası",
        "BAHAR YARIYILI: Dönem Sonu (final) Sınavları: 24.05.2027 - 4.06.2027 tarihleri arası",
    ]
