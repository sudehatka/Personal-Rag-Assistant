"""Gerçek sohbet geçmişinde hatalı çalışan takvim ve hava komutları için regresyon testleri."""

from __future__ import annotations

from datetime import date

import pytest

from rag_assistant.core.settings import settings
from rag_assistant.planner import tasks
from rag_assistant.planner.tasks import get_store, handle_planner_message

TODAY = date(2026, 12, 6)


@pytest.fixture(autouse=True)
def _isolated_store(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    settings.ensure_directories()


@pytest.mark.parametrize(
    ("message", "title", "day", "start"),
    [
        ("6 aralığa çamaşır günü diye not ekle", "Çamaşır günü", "2026-12-06", None),
        ("bugüne kahvaltı yap saat 12:00 de", "Kahvaltı yap", "2026-12-06", "12:00"),
        (
            "bugün saat 12 ye kahvaltı saati olarak ekle takvime",
            "Kahvaltı saati",
            "2026-12-06",
            "12:00",
        ),
        ("spora gidilicek saat 17:00 de takvime ekle", "Spora gidilicek", "2026-12-06", "17:00"),
        (
            "data sunuma çalışılıcak saat 20:00 de takvie ekle",
            "Data sunuma çalışılıcak",
            "2026-12-06",
            "20:00",
        ),
        (
            "16 aralıkta numerical methods quiz2 var takvime ekle",
            "Numerical methods quiz2 var",
            "2026-12-16",
            None,
        ),
    ],
)
def test_add_commands_keep_only_the_title(message, title, day, start) -> None:
    reply = handle_planner_message(message, TODAY)

    assert reply is not None and reply.updated
    (task,) = get_store().all()
    assert (task["title"], task["date"], task["start_time"]) == (title, day, start)


def test_correction_updates_the_entry_instead_of_adding_one() -> None:
    get_store().add("Camasir", "day", TODAY)

    reply = handle_planner_message("6 aralıktaki notu çamaşır günü olarak düzelt", TODAY)

    assert reply is not None and reply.updated
    assert [t["title"] for t in get_store().all()] == ["Çamaşır günü"]


def test_time_change_and_delete() -> None:
    get_store().add("Spora gitmek", "day", TODAY, start_time="17:00")
    get_store().add("Ders", "day", TODAY, start_time="10:00")

    handle_planner_message("bugünkü sporu saat 19:00 olarak değiştir", TODAY)
    assert {t["title"]: t["start_time"] for t in get_store().all()} == {
        "Spora gitmek": "19:00",
        "Ders": "10:00",
    }

    reply = handle_planner_message("bugünkü sporu takvimden sil", TODAY)
    assert reply is not None and reply.updated
    assert [t["title"] for t in get_store().all()] == ["Ders"]


def test_ambiguous_delete_changes_nothing() -> None:
    get_store().add("Ders calculus", "day", TODAY)
    get_store().add("Ders fizik", "day", TODAY)

    reply = handle_planner_message("bugünkü dersi takvimden sil", TODAY)

    assert reply is not None and not reply.updated
    assert len(get_store().all()) == 2


@pytest.mark.parametrize(
    "message",
    [
        "son mailimi düzelt",
        "14.30 Sec 2 Exam details\nmasaüstünde bu belgeyi görüyo musun",
        "yarın saat 15:00 toplantı var mı",
        "final raporumda ne yazıyor",
    ],
)
def test_other_questions_are_left_to_rag(message: str) -> None:
    assert handle_planner_message(message, TODAY) is None
    assert get_store().all() == []


@pytest.mark.parametrize("message", ["kar yağışı va rmı", "bugün istanbulda kar yağışı var mı?"])
def test_snow_questions_go_to_the_weather_service(message, monkeypatch) -> None:
    from rag_assistant.planner import weather

    monkeypatch.setattr(weather, "weather_chat_summary", lambda query: "hava")
    reply = tasks.handle_planner_message(message, TODAY)
    assert reply is not None and reply.kind == "weather"


def test_academic_calendar_question_goes_to_documents() -> None:
    assert handle_planner_message("akademik takvime göre final sınavları ne zaman") is None


def test_information_question_is_not_added_to_the_calendar() -> None:
    for question in (
        "queue'ya eleman nereden eklenir nereden çıkarılır",
        "listeye eleman nasıl eklenir",
        "bağlı listeye eklenen eleman nerede durur",
    ):
        assert handle_planner_message(question) is None
