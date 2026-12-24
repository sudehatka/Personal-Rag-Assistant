"""Open-Meteo ayrıştırma, 24 saatlik dilimleme, pusula yönü ve gece/gündüz simge testleri."""

from __future__ import annotations

from rag_assistant.planner.weather import (
    describe_code,
    parse_open_meteo_response,
    wind_direction_to_compass,
)
from rag_assistant.planner.weather_replies import format_weather_reply


def _sample_open_meteo_payload() -> dict:
    hourly_times = [f"2026-12-06T{h:02d}:00" for h in range(24)] + [
        f"2026-12-07T{h:02d}:00" for h in range(24)
    ]
    return {
        "timezone": "Europe/Istanbul",
        "current": {
            "time": "2026-12-06T22:15",
            "temperature_2m": 5.4,
            "relative_humidity_2m": 81,
            "apparent_temperature": 1.8,
            "is_day": 0,
            "precipitation": 0.6,
            "weather_code": 0,
            "wind_speed_10m": 17.6,
            "wind_direction_10m": 45,
        },
        "hourly": {
            "time": hourly_times,
            "temperature_2m": [float(4 + (i % 6)) for i in range(48)],
            "weather_code": [0 if i % 2 == 0 else 61 for i in range(48)],
            "precipitation": [0.0 if i % 2 == 0 else 0.8 for i in range(48)],
            "is_day": [1 if 8 <= (i % 24) <= 17 else 0 for i in range(48)],
        },
        "daily": {
            "time": [f"2026-12-{6 + d:02d}" for d in range(7)],
            "weather_code": [61, 71, 3, 2, 1, 0, 80],
            "temperature_2m_max": [8.2, 4.1, 6.0, 9.5, 11.2, 12.4, 10.0],
            "temperature_2m_min": [3.1, 0.4, 1.2, 4.0, 5.5, 6.2, 4.8],
            "sunrise": [f"2026-12-{6 + d:02d}T08:16" for d in range(7)],
            "sunset": [f"2026-12-{6 + d:02d}T17:36" for d in range(7)],
            "uv_index_max": [1.4, 1.2, 1.8, 2.1, 2.3, 2.5, 1.6],
            "precipitation_probability_max": [88, 65, 20, 10, 5, 0, 72],
            "precipitation_sum": [5.4, 2.1, 0.0, 0.0, 0.0, 0.0, 3.8],
            "wind_speed_10m_max": [24.3, 19.8, 14.0, 12.5, 11.0, 10.2, 28.6],
        },
    }


def test_wind_direction_compass_and_night_icons() -> None:
    assert wind_direction_to_compass(0) == "K"
    assert wind_direction_to_compass(45) == "KD"
    assert wind_direction_to_compass(180) == "G"
    assert wind_direction_to_compass(270) == "B"
    assert wind_direction_to_compass(None) is None

    assert describe_code(0, is_day=True) == ("Açık", "sun")
    assert describe_code(0, is_day=False) == ("Açık", "moon")
    assert describe_code(2, is_day=False) == ("Parçalı bulutlu", "cloud-moon")


def test_parse_open_meteo_returns_all_7_days_and_24_hours_from_now() -> None:
    resp = parse_open_meteo_response(
        _sample_open_meteo_payload(),
        city="İstanbul",
        country="Türkiye",
        latitude=41.0138,
        longitude=28.9497,
    )

    assert resp.city == "İstanbul"
    assert resp.temperature == 5
    assert resp.feels_like == 2
    assert resp.is_day is False
    assert resp.icon == "moon"
    assert resp.wind_direction_label == "KD"
    assert resp.precipitation_mm == 0.6
    assert resp.sunrise == "08:16"
    assert resp.sunset == "17:36"
    assert resp.uv_index_max == 1.4
    assert resp.observed_at == "22:15"

    # 7 gün eksiksiz
    assert len(resp.days) == 7
    assert resp.days[0].short_date == "6 Ara"
    assert resp.days[0].precipitation_sum_mm == 5.4
    assert resp.days[0].wind_max_kmh == 24
    assert resp.days[6].short_date == "12 Ara"

    # 24 saatlik dilim 22:00'den (current.time saatinden) başlamalı
    assert len(resp.hourly) == 24
    assert resp.hourly[0].hour_label == "Şimdi"
    assert resp.hourly[0].time == "2026-12-06T22:00"
    assert resp.hourly[1].hour_label == "23:00"
    assert resp.hourly[2].time == "2026-12-07T00:00"


def test_format_weather_reply_weekly_hourly_and_specific_day() -> None:
    resp = parse_open_meteo_response(
        _sample_open_meteo_payload(),
        city="İstanbul",
        country="Türkiye",
        latitude=41.0138,
        longitude=28.9497,
    )

    weekly = format_weather_reply(resp, query="bir haftalık hava durumu çıkar")
    assert "7 Günlük Hava Durumu" in weekly
    assert "Bugün" in weekly
    assert "Cumartesi" in weekly
    assert "En serin gün" in weekly

    hourly = format_weather_reply(resp, query="saatlik hava durumu nasıl")
    assert "Önümüzdeki 24 Saat" in hourly
    assert "Şimdi" in hourly

    tomorrow = format_weather_reply(resp, query="yarın hava nasıl olacak")
    assert "Pazartesi" in tomorrow
    assert "Gün Doğumu" in tomorrow
