"""Open-Meteo ile hava durumu (API anahtarı gerektirmez). Dışarı yalnızca şehir adı gönderilir."""

from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime

import httpx

from rag_assistant.core.settings import settings
from rag_assistant.schemas.planner import PlannerSettings, WeatherDay, WeatherResponse

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL_SECONDS = 15 * 60

WEEKDAYS_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]

# WMO hava kodu -> (Türkçe açıklama, simge anahtarı)
_WMO: dict[int, tuple[str, str]] = {
    0: ("Açık", "sun"),
    1: ("Çoğunlukla açık", "sun"),
    2: ("Parçalı bulutlu", "cloud-sun"),
    3: ("Kapalı", "cloud"),
    45: ("Sisli", "fog"),
    48: ("Sisli", "fog"),
    51: ("Hafif çiseleme", "drizzle"),
    53: ("Çiseleme", "drizzle"),
    55: ("Yoğun çiseleme", "drizzle"),
    56: ("Dondurucu çiseleme", "drizzle"),
    57: ("Dondurucu çiseleme", "drizzle"),
    61: ("Hafif yağmurlu", "rain"),
    63: ("Yağmurlu", "rain"),
    65: ("Şiddetli yağmur", "rain"),
    66: ("Dondurucu yağmur", "rain"),
    67: ("Dondurucu yağmur", "rain"),
    71: ("Hafif karlı", "snow"),
    73: ("Karlı", "snow"),
    75: ("Yoğun kar", "snow"),
    77: ("Kar taneleri", "snow"),
    80: ("Hafif sağanak", "rain"),
    81: ("Sağanak", "rain"),
    82: ("Şiddetli sağanak", "rain"),
    85: ("Kar sağanağı", "snow"),
    86: ("Yoğun kar sağanağı", "snow"),
    95: ("Gök gürültülü fırtına", "storm"),
    96: ("Dolu ve fırtına", "storm"),
    99: ("Dolu ve fırtına", "storm"),
}

_lock = threading.Lock()
_cache: dict[str, tuple[float, WeatherResponse]] = {}
_geo_cache: dict[str, tuple[float, float, str, str | None]] = {}


def describe_code(code: int) -> tuple[str, str]:
    return _WMO.get(int(code), ("Değişken", "cloud"))


def _settings_path():
    return settings.planner_data_dir / "settings.json"


def load_planner_settings() -> PlannerSettings:
    path = _settings_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            city = str(data.get("city", "")).strip()
            if city:
                return PlannerSettings(city=city)
        except Exception:
            pass
    return PlannerSettings()


def save_planner_settings(new_settings: PlannerSettings) -> PlannerSettings:
    settings.ensure_directories()
    _settings_path().write_text(
        json.dumps({"city": new_settings.city.strip()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return new_settings


def _geocode(city: str) -> tuple[float, float, str, str | None]:
    key = city.strip().lower()
    cached = _geo_cache.get(key)
    if cached:
        return cached

    with httpx.Client(timeout=8.0) as client:
        resp = client.get(
            GEOCODE_URL,
            params={"name": city.strip(), "count": 1, "language": "tr", "format": "json"},
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []

    if not results:
        raise ValueError(f"'{city}' adında bir şehir bulunamadı.")

    first = results[0]
    value = (
        float(first["latitude"]),
        float(first["longitude"]),
        str(first.get("name") or city),
        first.get("country"),
    )
    _geo_cache[key] = value
    return value


def get_weather(city: str | None = None) -> WeatherResponse:
    """Seçili şehir için güncel hava durumu ve 5 günlük tahmini döner (15 dk önbellek)."""
    target = (city or "").strip() or load_planner_settings().city
    cache_key = target.lower()

    with _lock:
        cached = _cache.get(cache_key)
        if cached and (time.time() - cached[0]) < CACHE_TTL_SECONDS:
            return cached[1]

    lat, lon, resolved_name, country = _geocode(target)

    with httpx.Client(timeout=10.0) as client:
        resp = client.get(
            FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 5,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    current = data.get("current") or {}
    daily = data.get("daily") or {}
    label, icon = describe_code(current.get("weather_code", 3))

    days: list[WeatherDay] = []
    dates = daily.get("time") or []
    for idx, iso in enumerate(dates):
        day_code = (daily.get("weather_code") or [3])[idx]
        day_label, day_icon = describe_code(day_code)
        parsed = date.fromisoformat(iso)
        rain_list = daily.get("precipitation_probability_max") or []
        rain = rain_list[idx] if idx < len(rain_list) and rain_list[idx] is not None else None
        days.append(
            WeatherDay(
                date=iso,
                weekday=WEEKDAYS_TR[parsed.weekday()],
                label=day_label,
                icon=day_icon,
                temp_max=round(daily["temperature_2m_max"][idx]),
                temp_min=round(daily["temperature_2m_min"][idx]),
                rain_chance=int(rain) if rain is not None else None,
            )
        )

    today = days[0] if days else None
    result = WeatherResponse(
        city=resolved_name,
        country=country,
        temperature=round(current.get("temperature_2m", 0)),
        feels_like=round(current["apparent_temperature"])
        if current.get("apparent_temperature") is not None
        else None,
        label=label,
        icon=icon,
        humidity=int(current["relative_humidity_2m"])
        if current.get("relative_humidity_2m") is not None
        else None,
        wind_kmh=round(current["wind_speed_10m"])
        if current.get("wind_speed_10m") is not None
        else None,
        temp_max=today.temp_max if today else None,
        temp_min=today.temp_min if today else None,
        rain_chance=today.rain_chance if today else None,
        days=days,
        updated_at=datetime.now().isoformat(timespec="minutes"),
    )

    with _lock:
        _cache[cache_key] = (time.time(), result)
    return result


def weather_chat_summary(city: str | None = None) -> str:
    """Sohbet yanıtı için kısa, okunabilir hava durumu özeti."""
    w = get_weather(city)
    lines = [f"**{w.city}** şu an **{w.temperature}°**, {w.label.lower()}."]
    if w.feels_like is not None and abs(w.feels_like - w.temperature) >= 2:
        lines[0] += f" Hissedilen {w.feels_like}°."
    if w.temp_max is not None and w.temp_min is not None:
        extra = f" Yağış ihtimali %{w.rain_chance}." if w.rain_chance is not None else ""
        lines.append(f"Bugün en yüksek {w.temp_max}°, en düşük {w.temp_min}°.{extra}")
    if len(w.days) > 1:
        tomorrow = w.days[1]
        lines.append(
            f"Yarın: {tomorrow.label.lower()}, {tomorrow.temp_min}° – {tomorrow.temp_max}°."
        )
    if w.rain_chance is not None and w.rain_chance >= 50:
        lines.append("☂️ Şemsiyeni almayı unutma.")
    return "\n\n".join(lines)
