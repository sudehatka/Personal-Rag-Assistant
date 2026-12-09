"""Türkçe tarih ifadesi ayrıştırıcısı (rag/temporal.py) testleri."""

from __future__ import annotations

from datetime import date

import pytest

from rag_assistant.rag.temporal import DateRange, parse_date_range

TODAY = date(2026, 12, 9)  # Çarşamba; hafta 7 Aralık (Pzt) - 13 Aralık (Paz)


@pytest.mark.parametrize(
    ("query", "start", "end"),
    [
        ("bugün gelen mailler", date(2026, 12, 9), date(2026, 12, 9)),
        ("dün ne geldi", date(2026, 12, 8), date(2026, 12, 8)),
        ("bu hafta toplantılar", date(2026, 12, 7), date(2026, 12, 13)),
        ("geçen hafta gelen faturalar", date(2026, 11, 30), date(2026, 12, 6)),
        ("önceki haftaki mailler", date(2026, 11, 30), date(2026, 12, 6)),
        ("bu ay", date(2026, 12, 1), date(2026, 12, 31)),
        ("geçen ay gelen belgeler", date(2026, 11, 1), date(2026, 11, 30)),
        ("bu yıl", date(2026, 1, 1), date(2026, 12, 31)),
        ("geçen yıl", date(2025, 1, 1), date(2025, 12, 31)),
        ("son 7 gün", date(2026, 12, 3), date(2026, 12, 9)),
        ("son 2 hafta", date(2026, 11, 26), date(2026, 12, 9)),
        ("son 3 ay", date(2026, 9, 10), date(2026, 12, 9)),
        ("mart ayındaki faturalar", date(2026, 3, 1), date(2026, 3, 31)),
        ("kasım ayında ne geldi", date(2026, 11, 1), date(2026, 11, 30)),
        ("mart 2025 faturası", date(2025, 3, 1), date(2025, 3, 31)),
        ("şubat ayı 2024 raporu", date(2024, 2, 1), date(2024, 2, 29)),  # artık yıl
        ("2025 yılında gelen mailler", date(2025, 1, 1), date(2025, 12, 31)),
    ],
)
def test_parses_turkish_date_phrases(query: str, start: date, end: date) -> None:
    result = parse_date_range(query, TODAY)

    assert result is not None
    assert (result.start, result.end) == (start, end)


def test_month_without_year_means_most_recent_past_occurrence() -> None:
    today = date(2026, 2, 10)

    assert parse_date_range("aralık ayında", today).start == date(2025, 12, 1)  # type: ignore[union-attr]
    assert parse_date_range("ocak ayında", today).start == date(2026, 1, 1)  # type: ignore[union-attr]
    assert parse_date_range("şubat ayında", today).start == date(2026, 2, 1)  # type: ignore[union-attr]


def test_last_months_clamps_day_and_handles_year_boundary() -> None:
    result = parse_date_range("son 1 ay", date(2026, 3, 31))

    assert result is not None
    assert (result.start, result.end) == (date(2026, 3, 1), date(2026, 3, 31))

    result = parse_date_range("son 2 ay", date(2026, 1, 15))
    assert result is not None
    assert result.start == date(2025, 11, 16)


@pytest.mark.parametrize(
    "query",
    [
        "son 3 mail",  # adet, tarih değil
        "bu mailin göndereni kim",
        "kuantum çekim teorisi",
        "dünya turu rezervasyonu",  # 'dün' ile başlayan başka kelime
        "mart",  # yılsız, 'ayı' eki olmayan ay adı belirsiz
        "son 0 gün",
        "",
    ],
)
def test_returns_none_when_there_is_no_date_phrase(query: str) -> None:
    assert parse_date_range(query, TODAY) is None


def test_strip_from_removes_only_the_date_phrase() -> None:
    query = "Geçen hafta gelen kargo maili"

    result = parse_date_range(query, TODAY)

    assert result is not None
    assert result.strip_from(query) == "gelen kargo maili"


def test_strip_from_handles_turkish_capital_letters() -> None:
    query = "BUGÜN İş toplantısı"

    result = parse_date_range(query, TODAY)

    assert result is not None
    assert result.strip_from(query) == "İş toplantısı"


def test_contains_matches_iso_datetimes_and_rejects_garbage() -> None:
    week = DateRange(date(2026, 12, 7), date(2026, 12, 13), (0, 0))

    assert week.contains("2026-12-07T00:00:00Z")
    assert week.contains("2026-12-13T23:59:59+03:00")
    assert not week.contains("2026-12-06T23:59:59Z")
    assert not week.contains("2026-12-14")
    assert not week.contains("")
    assert not week.contains(None)
    assert not week.contains("dün")
