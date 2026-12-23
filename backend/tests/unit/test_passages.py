"""Uzun maillerde soruyla ilgili bölümün seçilmesi."""

from __future__ import annotations

from rag_assistant.rag.passages import best_passage


def test_short_text_is_kept_whole() -> None:
    assert (
        best_passage("Merhaba\n\nToplantı yarın.", ["toplanti"], 200) == "Merhaba\nToplantı yarın."
    )


def test_price_question_picks_the_block_with_the_amount() -> None:
    filler = "\n".join(f"Sipariş koşulu {i} hakkında açıklama metni." for i in range(80))
    text = f"{filler}\nSipariş Tutarı\n₺249,90\n{filler}"
    passage = best_passage(text, ["siparisimin", "tutari"], 400)
    assert "₺249,90" in passage
    assert len(passage) <= 400
