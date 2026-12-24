"""Hava durumu sorularına sohbet cevabı: anlık, saatlik, belirli gün veya 7 günlük."""

from __future__ import annotations

import re

from rag_assistant.planner.weather import get_weather
from rag_assistant.schemas.planner import WeatherDay, WeatherResponse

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
