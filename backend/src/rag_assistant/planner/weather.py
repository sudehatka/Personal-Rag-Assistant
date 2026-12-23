"""Open-Meteo ile ayrıntılı hava durumu (anlık + 24 saatlik + 7 günlük, API anahtarı gerektirmez)."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import date, datetime
from typing import Any

import httpx

from rag_assistant.core.settings import settings
from rag_assistant.schemas.planner import (
    PlannerSettings,
    WeatherCityCandidate,
    WeatherDay,
    WeatherHour,
    WeatherResponse,
)

logger = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL_SECONDS = 10 * 60

# Kullanıcının seçtiği varsayılan İstanbul koordinatları
DEFAULT_CITY = "İstanbul"
DEFAULT_LATITUDE = 41.0138
DEFAULT_LONGITUDE = 28.9497
DEFAULT_COUNTRY = "Türkiye"

CURRENT_FIELDS = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,"
    "precipitation,weather_code,wind_speed_10m,wind_direction_10m"
)
HOURLY_FIELDS = "temperature_2m,weather_code,precipitation,is_day"
DAILY_FIELDS = (
    "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,"
    "uv_index_max,precipitation_probability_max,precipitation_sum,wind_speed_10m_max"
)

WEEKDAYS_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
MONTHS_SHORT_TR = [
    "",
    "Oca",
    "Şub",
    "Mar",
    "Nis",
    "May",
    "Haz",
    "Tem",
    "Ağu",
    "Eyl",
    "Eki",
    "Kas",
    "Ara",
]
COMPASS_TR = ["K", "KD", "D", "GD", "G", "GB", "B", "KB"]

# WMO hava kodu -> (Türkçe açıklama, gündüz simgesi)
_WMO: dict[int, tuple[str, str]] = {
    0: ("Açık", "sun"),
    1: ("Çoğunlukla açık", "sun"),
    2: ("Parçalı bulutlu", "cloud-sun"),
    3: ("Kapalı", "cloud"),
    45: ("Sisli", "fog"),
    48: ("Kırağılı sis", "fog"),
    51: ("Hafif çiseleme", "drizzle"),
    53: ("Çiseleme", "drizzle"),
    55: ("Yoğun çiseleme", "drizzle"),
    56: ("Dondurucu çiseleme", "drizzle"),
    57: ("Yoğun dondurucu çiseleme", "drizzle"),
    61: ("Hafif yağmurlu", "rain"),
    63: ("Yağmurlu", "rain"),
    65: ("Şiddetli yağmur", "rain"),
    66: ("Dondurucu yağmur", "rain"),
    67: ("Şiddetli dondurucu yağmur", "rain"),
    71: ("Hafif karlı", "snow"),
    73: ("Karlı", "snow"),
    75: ("Yoğun karlı", "snow"),
    77: ("Kar taneleri", "snow"),
    80: ("Hafif sağanak", "rain"),
    81: ("Sağanak yağış", "rain"),
    82: ("Şiddetli sağanak", "rain"),
    85: ("Hafif kar sağanağı", "snow"),
    86: ("Yoğun kar sağanağı", "snow"),
    95: ("Gök gürültülü fırtına", "storm"),
    96: ("Dolu ve fırtına", "storm"),
    99: ("Şiddetli dolu ve fırtına", "storm"),
}

_lock = threading.Lock()
_cache: dict[str, tuple[float, WeatherResponse]] = {}
_geo_cache: dict[str, tuple[float, float, str, str | None]] = {}


def describe_code(code: int, *, is_day: bool = True) -> tuple[str, str]:
    label, icon = _WMO.get(int(code), ("Değişken", "cloud"))
    if not is_day:
        if icon == "sun":
            return label, "moon"
        if icon == "cloud-sun":
            return label, "cloud-moon"
    return label, icon


def wind_direction_to_compass(degrees: float | int | None) -> str | None:
    if degrees is None:
        return None
    idx = int((float(degrees) + 22.5) // 45) % 8
    return COMPASS_TR[idx]


def _extract_hhmm(iso_dt: str | None) -> str | None:
    if not iso_dt:
        return None
    if "T" in iso_dt:
        return iso_dt.split("T", 1)[1][:5]
    return iso_dt[:5]


def _safe_list_item(values: list[Any] | None, idx: int) -> Any:
    if not values or idx < 0 or idx >= len(values):
        return None
    return values[idx]


def _settings_path():
    return settings.planner_data_dir / "settings.json"


def load_planner_settings() -> PlannerSettings:
    path = _settings_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            city = str(data.get("city", "")).strip()
            lat = data.get("latitude")
            lon = data.get("longitude")
            if city:
                return PlannerSettings(
                    city=city,
                    latitude=float(lat) if lat is not None else None,
                    longitude=float(lon) if lon is not None else None,
                )
        except Exception:
            logger.warning(
                "Planlayıcı şehir ayarı okunamadı, varsayılan şehir kullanılıyor.", exc_info=True
            )
    return PlannerSettings(
        city=DEFAULT_CITY,
        latitude=DEFAULT_LATITUDE,
        longitude=DEFAULT_LONGITUDE,
    )


def save_planner_settings(new_settings: PlannerSettings) -> PlannerSettings:
    settings.ensure_directories()
    payload: dict[str, Any] = {"city": new_settings.city.strip()}
    if new_settings.latitude is not None and new_settings.longitude is not None:
        payload["latitude"] = round(float(new_settings.latitude), 4)
        payload["longitude"] = round(float(new_settings.longitude), 4)
    _settings_path().write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with _lock:
        _cache.clear()
    return new_settings


def search_cities(query: str, limit: int = 5) -> list[WeatherCityCandidate]:
    cleaned = query.strip()
    if len(cleaned) < 2:
        return []
    with httpx.Client(timeout=8.0) as client:
        resp = client.get(
            GEOCODE_URL,
            params={
                "name": cleaned,
                "count": max(1, min(limit, 10)),
                "language": "tr",
                "format": "json",
            },
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []

    return [
        WeatherCityCandidate(
            name=str(item.get("name") or cleaned),
            admin1=item.get("admin1"),
            country=item.get("country"),
            latitude=round(float(item["latitude"]), 4),
            longitude=round(float(item["longitude"]), 4),
        )
        for item in results
        if item.get("latitude") is not None and item.get("longitude") is not None
    ]


def _geocode(city: str) -> tuple[float, float, str, str | None]:
    key = city.strip().lower()
    if key in {"istanbul", "i̇stanbul", "ıstanbul"}:
        return (DEFAULT_LATITUDE, DEFAULT_LONGITUDE, DEFAULT_CITY, DEFAULT_COUNTRY)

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


def parse_open_meteo_response(
    data: dict[str, Any],
    *,
    city: str,
    country: str | None,
    latitude: float,
    longitude: float,
) -> WeatherResponse:
    """Open-Meteo JSON yanıtını doğrulayarak WeatherResponse şemasına dönüştürür."""
    current = data.get("current") or {}
    daily = data.get("daily") or {}
    hourly_raw = data.get("hourly") or {}

    is_day = bool(current.get("is_day", 1))
    label, icon = describe_code(int(current.get("weather_code", 3)), is_day=is_day)
    observed_at = str(current.get("time") or "")
    wind_deg_raw = current.get("wind_direction_10m")
    wind_deg = int(round(float(wind_deg_raw))) if wind_deg_raw is not None else None
    precip_now = current.get("precipitation")

    # 7 günlük tahmin (eksiksiz)
    days: list[WeatherDay] = []
    daily_dates = daily.get("time") or []
    daily_codes = daily.get("weather_code") or []
    daily_tmax = daily.get("temperature_2m_max") or []
    daily_tmin = daily.get("temperature_2m_min") or []
    daily_sunrise = daily.get("sunrise") or []
    daily_sunset = daily.get("sunset") or []
    daily_uv = daily.get("uv_index_max") or []
    daily_rain_prob = daily.get("precipitation_probability_max") or []
    daily_precip_sum = daily.get("precipitation_sum") or []
    daily_wind_max = daily.get("wind_speed_10m_max") or []

    for idx, iso in enumerate(daily_dates):
        parsed = date.fromisoformat(iso)
        day_code = _safe_list_item(daily_codes, idx)
        day_label, day_icon = describe_code(
            int(day_code) if day_code is not None else 3, is_day=True
        )
        tmax_val = _safe_list_item(daily_tmax, idx)
        tmin_val = _safe_list_item(daily_tmin, idx)
        rain_val = _safe_list_item(daily_rain_prob, idx)
        precip_sum_val = _safe_list_item(daily_precip_sum, idx)
        uv_val = _safe_list_item(daily_uv, idx)
        wind_max_val = _safe_list_item(daily_wind_max, idx)

        days.append(
            WeatherDay(
                date=iso,
                weekday=WEEKDAYS_TR[parsed.weekday()],
                short_date=f"{parsed.day} {MONTHS_SHORT_TR[parsed.month]}",
                label=day_label,
                icon=day_icon,
                temp_max=round(float(tmax_val)) if tmax_val is not None else 0,
                temp_min=round(float(tmin_val)) if tmin_val is not None else 0,
                rain_chance=int(round(float(rain_val))) if rain_val is not None else None,
                precipitation_sum_mm=(
                    round(float(precip_sum_val), 1) if precip_sum_val is not None else None
                ),
                sunrise=_extract_hhmm(_safe_list_item(daily_sunrise, idx)),
                sunset=_extract_hhmm(_safe_list_item(daily_sunset, idx)),
                uv_index_max=round(float(uv_val), 1) if uv_val is not None else None,
                wind_max_kmh=round(float(wind_max_val)) if wind_max_val is not None else None,
            )
        )

    # Önümüzdeki 24 saat (current.time saatinden başlayarak)
    hourly_times = hourly_raw.get("time") or []
    hourly_temps = hourly_raw.get("temperature_2m") or []
    hourly_codes = hourly_raw.get("weather_code") or []
    hourly_precip = hourly_raw.get("precipitation") or []
    hourly_is_day = hourly_raw.get("is_day") or []

    start_idx = 0
    if observed_at and hourly_times:
        # "2026-12-06T01:15" -> "2026-12-06T01:00" ile eşleştir
        current_hour_prefix = observed_at[:13] + ":00"
        for i, ht in enumerate(hourly_times):
            if ht >= current_hour_prefix:
                start_idx = i
                break

    hourly: list[WeatherHour] = []
    for offset, idx in enumerate(range(start_idx, min(start_idx + 24, len(hourly_times)))):
        iso_h = str(hourly_times[idx])
        h_is_day_raw = _safe_list_item(hourly_is_day, idx)
        h_is_day = bool(h_is_day_raw) if h_is_day_raw is not None else True
        h_code = _safe_list_item(hourly_codes, idx)
        h_label, h_icon = describe_code(int(h_code) if h_code is not None else 3, is_day=h_is_day)
        h_temp = _safe_list_item(hourly_temps, idx)
        h_prec = _safe_list_item(hourly_precip, idx)

        hourly.append(
            WeatherHour(
                time=iso_h,
                hour_label="Şimdi" if offset == 0 else (_extract_hhmm(iso_h) or iso_h),
                temperature=round(float(h_temp)) if h_temp is not None else 0,
                label=h_label,
                icon=h_icon,
                precipitation_mm=round(float(h_prec), 1) if h_prec is not None else 0.0,
                is_day=h_is_day,
            )
        )

    today = days[0] if days else None
    return WeatherResponse(
        city=city,
        country=country,
        latitude=round(latitude, 4),
        longitude=round(longitude, 4),
        timezone=data.get("timezone"),
        temperature=round(float(current.get("temperature_2m", 0))),
        feels_like=(
            round(float(current["apparent_temperature"]))
            if current.get("apparent_temperature") is not None
            else None
        ),
        label=label,
        icon=icon,
        is_day=is_day,
        humidity=(
            int(round(float(current["relative_humidity_2m"])))
            if current.get("relative_humidity_2m") is not None
            else None
        ),
        wind_kmh=(
            round(float(current["wind_speed_10m"]))
            if current.get("wind_speed_10m") is not None
            else None
        ),
        wind_direction_deg=wind_deg,
        wind_direction_label=wind_direction_to_compass(wind_deg),
        precipitation_mm=round(float(precip_now), 1) if precip_now is not None else None,
        temp_max=today.temp_max if today else None,
        temp_min=today.temp_min if today else None,
        rain_chance=today.rain_chance if today else None,
        sunrise=today.sunrise if today else None,
        sunset=today.sunset if today else None,
        uv_index_max=today.uv_index_max if today else None,
        hourly=hourly,
        days=days,
        observed_at=_extract_hhmm(observed_at) or "",
        updated_at=datetime.now().isoformat(timespec="minutes"),
    )


def get_weather(city: str | None = None, *, force: bool = False) -> WeatherResponse:
    """Seçili şehir için güncel hava durumu, 24 saatlik ve 7 günlük tahmini döner."""
    saved = load_planner_settings()
    explicit_city = (city or "").strip()
    target = explicit_city or saved.city

    use_saved_coords = (
        not explicit_city and saved.latitude is not None and saved.longitude is not None
    )
    cache_key = (
        f"{target.lower()}@{saved.latitude:.4f},{saved.longitude:.4f}"
        if use_saved_coords and saved.latitude is not None and saved.longitude is not None
        else target.lower()
    )

    if not force:
        with _lock:
            cached = _cache.get(cache_key)
            if cached and (time.time() - cached[0]) < CACHE_TTL_SECONDS:
                return cached[1]

    if use_saved_coords and saved.latitude is not None and saved.longitude is not None:
        lat, lon = saved.latitude, saved.longitude
        resolved_name = saved.city
        country = DEFAULT_COUNTRY if saved.city.lower() in {"istanbul", "i̇stanbul"} else None
    else:
        lat, lon, resolved_name, country = _geocode(target)

    with httpx.Client(timeout=10.0) as client:
        resp = client.get(
            FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "daily": DAILY_FIELDS,
                "hourly": HOURLY_FIELDS,
                "current": CURRENT_FIELDS,
                "timezone": "auto",
                "forecast_days": 7,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    result = parse_open_meteo_response(
        data,
        city=resolved_name,
        country=country,
        latitude=lat,
        longitude=lon,
    )

    with _lock:
        _cache[cache_key] = (time.time(), result)
    return result


_WEEKLY_QUERY_RE = re.compile(
    r"(?:bir\s+hafta|1\s+hafta|haftalık|7\s*gün|yedi\s*gün|tüm\s+hafta|bu\s+hafta|önümüzdeki\s+günler|gelecek\s+günler)",
    re.IGNORECASE,
)
_HOURLY_QUERY_RE = re.compile(
    r"(?:saatlik|24\s*saat|saat\s+saat|saat\s+kaçta|akşam\s+hava|gece\s+hava|öğleden\s+sonra)",
    re.IGNORECASE,
)
_TOMORROW_QUERY_RE = re.compile(r"\byarın\b", re.IGNORECASE)
_SUN_UV_QUERY_RE = re.compile(
    r"(?:gün\s*doğum|gün\s*batım|güneş\s+kaçta|uv\s+indeks|\buv\b)", re.IGNORECASE
)
_CITY_IN_QUERY_RE = re.compile(
    r"(?<!\w)([A-ZÇĞİÖŞÜ][a-zçğıöşü]{2,24})(?:['’]?(?:da|de|ta|te|daki|deki|taki|teki))?\s+(?:için\s+)?(?:bir\s+haftalık\s+|haftalık\s+|7\s*günlük\s+|saatlik\s+|yarınki\s+|bugünkü\s+)?hava",
)
_NON_CITY_WORDS = {
    "bugün",
    "yarın",
    "haftalık",
    "saatlik",
    "günlük",
    "şimdi",
    "akşam",
    "gece",
    "sabah",
    "dışarı",
    "dışarısı",
    "hava",
    "bir",
    "bu",
    "tüm",
    "bana",
    "benim",
    "pazartesi",
    "salı",
    "çarşamba",
    "perşembe",
    "cuma",
    "cumartesi",
    "pazar",
}


def _extract_city_from_query(query: str | None) -> str | None:
    if not query:
        return None
    m = _CITY_IN_QUERY_RE.search(query.strip())
    if not m:
        return None
    candidate = m.group(1).strip()
    if candidate.lower() in _NON_CITY_WORDS:
        return None
    return candidate


def _find_mentioned_day(query: str, days: list[WeatherDay]) -> WeatherDay | None:
    low = query.lower()
    if _TOMORROW_QUERY_RE.search(low) and len(days) > 1:
        return days[1]
    for d in days:
        if d.weekday.lower() in low:
            return d
    return None


def _uv_text(uv: float | None) -> str:
    if uv is None:
        return "—"
    if uv < 3:
        return f"{uv} (Düşük)"
    if uv < 6:
        return f"{uv} (Orta)"
    if uv < 8:
        return f"{uv} (Yüksek)"
    return f"{uv} (Çok yüksek)"


def format_weather_reply(w: WeatherResponse, query: str | None = None) -> str:
    """Kullanıcının sorusuna göre haftalık, saatlik, belirli gün veya anlık hava yanıtı üretir."""
    q = (query or "").strip()

    # 1) Haftalık / 7 günlük hava durumu
    if q and _WEEKLY_QUERY_RE.search(q):
        lines = [
            f"### {w.city} — 7 Günlük Hava Durumu",
            "",
            f"Şu an **{w.temperature}°** (hissedilen {w.feels_like if w.feels_like is not None else w.temperature}°), {w.label.lower()} · Nem %{w.humidity or 0} · Rüzgar {w.wind_kmh or 0} km/s {w.wind_direction_label or ''}".strip(),
            "",
            "| Gün | Durum | Sıcaklık | Yağış | Rüzgar | UV |",
            "| :--- | :--- | :---: | :---: | :---: | :---: |",
        ]
        for idx, d in enumerate(w.days):
            tag = "Bugün" if idx == 0 else ("Yarın" if idx == 1 else d.weekday)
            rain_parts = []
            if d.rain_chance is not None:
                rain_parts.append(f"%{d.rain_chance}")
            if d.precipitation_sum_mm is not None and d.precipitation_sum_mm > 0:
                rain_parts.append(f"{d.precipitation_sum_mm} mm")
            rain_str = " · ".join(rain_parts) if rain_parts else "—"
            wind_str = f"{d.wind_max_kmh} km/s" if d.wind_max_kmh is not None else "—"
            uv_str = f"{d.uv_index_max}" if d.uv_index_max is not None else "—"
            lines.append(
                f"| **{tag}** ({d.short_date}) | {d.label} | {d.temp_min}° / **{d.temp_max}°** | {rain_str} | {wind_str} | {uv_str} |"
            )

        if w.days:
            coldest = min(w.days, key=lambda d: d.temp_min)
            warmest = max(w.days, key=lambda d: d.temp_max)
            rainy = [d.weekday for d in w.days if (d.rain_chance or 0) >= 50]
            lines.append("")
            summary_bits = [
                f"En serin gün **{coldest.weekday}** ({coldest.temp_min}°)",
                f"en ılık gün **{warmest.weekday}** ({warmest.temp_max}°).",
            ]
            if rainy:
                summary_bits.append(f"Yağış ihtimali yüksek günler: **{', '.join(rainy)}**.")
            lines.append("📌 " + " ".join(summary_bits))
        return "\n".join(lines)

    # 2) Saatlik (24s) tahmin
    if q and _HOURLY_QUERY_RE.search(q) and w.hourly:
        lines = [
            f"### {w.city} — Önümüzdeki 24 Saat",
            "",
            "| Saat | Sıcaklık | Durum | Yağış |",
            "| :---: | :---: | :--- | :---: |",
        ]
        # 2'şer saatlik temiz tablo (ilk 4 saat tek tek, sonra 2 saatte bir)
        picked = list(w.hourly[:4]) + list(w.hourly[5::2])
        for h in picked:
            prec = f"{h.precipitation_mm} mm" if h.precipitation_mm > 0 else "—"
            lines.append(f"| **{h.hour_label}** | {h.temperature}° | {h.label} | {prec} |")

        rain_hours = [h.hour_label for h in w.hourly if h.precipitation_mm > 0]
        if rain_hours:
            lines.append("")
            lines.append(
                f"☂️ Yağış beklenen saatler: **{', '.join(rain_hours[:8])}**"
                + ("…" if len(rain_hours) > 8 else ".")
            )
        return "\n".join(lines)

    # 3) Belirli bir gün sorulmuşsa (yarın, pazartesi, cuma vb.)
    if q:
        target_day = _find_mentioned_day(q, w.days)
        if target_day is not None:
            rain_detail = (
                f"%{target_day.rain_chance}" if target_day.rain_chance is not None else "—"
            )
            if target_day.precipitation_sum_mm:
                rain_detail += f" ({target_day.precipitation_sum_mm} mm)"
            lines = [
                f"**{w.city} — {target_day.weekday} ({target_day.short_date})**",
                "",
                f"- **Durum:** {target_day.label}",
                f"- **Sıcaklık:** {target_day.temp_min}° – **{target_day.temp_max}°**",
                f"- **Yağış:** {rain_detail}",
                f"- **Maks. Rüzgar:** {target_day.wind_max_kmh} km/s"
                if target_day.wind_max_kmh is not None
                else "- **Maks. Rüzgar:** —",
                f"- **Gün Doğumu / Batımı:** {target_day.sunrise or '—'} / {target_day.sunset or '—'}",
                f"- **Maks. UV:** {_uv_text(target_day.uv_index_max)}",
            ]
            if (target_day.rain_chance or 0) >= 50:
                lines.append("\n☂️ Yağış ihtimali yüksek, şemsiye almanı öneririm.")
            return "\n".join(lines)

    # 4) UV veya gün doğumu / batımı sorusu
    if q and _SUN_UV_QUERY_RE.search(q):
        return (
            f"**{w.city}** için bugün:\n\n"
            f"- **Gün doğumu:** {w.sunrise or '—'}\n"
            f"- **Gün batımı:** {w.sunset or '—'}\n"
            f"- **Maks. UV indeksi:** {_uv_text(w.uv_index_max)}"
        )

    # 5) Varsayılan: net ve eksiksiz anlık + bugünkü özet
    wind_str = f"{w.wind_kmh} km/s" if w.wind_kmh is not None else "—"
    if w.wind_direction_label and w.wind_kmh is not None:
        wind_str += f" ({w.wind_direction_label})"

    lines = [
        f"**{w.city}** şu an **{w.temperature}°**, {w.label.lower()}."
        + (
            f" Hissedilen **{w.feels_like}°**."
            if w.feels_like is not None and abs(w.feels_like - w.temperature) >= 1
            else ""
        ),
        "",
        f"- **Bugün:** {w.temp_min}° – {w.temp_max}° · Yağış olasılığı **%{w.rain_chance if w.rain_chance is not None else 0}**"
        + (
            f" ({w.days[0].precipitation_sum_mm} mm)"
            if w.days and w.days[0].precipitation_sum_mm
            else ""
        ),
        f"- **Nem & Rüzgar:** %{w.humidity if w.humidity is not None else '—'} · {wind_str}",
        f"- **Gün Doğumu / Batımı:** {w.sunrise or '—'} / {w.sunset or '—'} · UV {_uv_text(w.uv_index_max)}",
    ]
    if len(w.days) > 1:
        t = w.days[1]
        lines.append(
            f"- **Yarın ({t.weekday}):** {t.label.lower()}, {t.temp_min}° – {t.temp_max}°"
            + (f" (yağış %{t.rain_chance})" if t.rain_chance else "")
        )
    if (w.rain_chance or 0) >= 50:
        lines.append("\n☂️ Şemsiyeni almayı unutma.")
    return "\n".join(lines)


def _precipitation_answer(reply: str, kind: str) -> str:
    """ "Kar yağışı var mı?" sorusuna önce doğrudan evet/hayır yanıtı verir."""
    text = reply.lower()
    present = bool(
        re.search(
            r"(?<!\w)kar(?:lı|\s+yağış|\s+atış)|kar yağ" if kind == "kar" else r"yağmur", text
        )
    )
    name = "kar yağışı" if kind == "kar" else "yağmur"
    return f"Evet, tahminde {name} görünüyor." if present else f"Hayır, tahminde {name} görünmüyor."


def weather_chat_summary(query: str | None = None, city: str | None = None) -> str:
    """Sohbet sorusuna uygun (anlık, saatlik, günlük veya 7 günlük) hava durumu yanıtı döner."""
    target_city = city or _extract_city_from_query(query)
    try:
        w = get_weather(target_city)
    except ValueError:
        # Mesajda yakalanan kelime gerçek şehir değilse kayıtlı şehre dön
        w = get_weather(None)
    reply = format_weather_reply(w, query=query)
    asked = re.search(r"(?<!\w)(kar|yağmur)(?!\w)", (query or "").lower())
    if asked:
        reply = f"{_precipitation_answer(reply, asked.group(1))}\n\n{reply}"
    return reply
