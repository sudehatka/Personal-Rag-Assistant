"""Sohbetten gelen planlayıcı komutları: ekleme, listeleme, tamamlama, düzenleme ve silme."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from rag_assistant.planner.dates import (
    WhenMatch,
    anchor_for,
    describe_target,
    extract_time_range,
    parse_when,
    tr_capitalize,
    tr_lower,
)
from rag_assistant.planner.store import get_store
from rag_assistant.planner.views import build_view, format_view_markdown
from rag_assistant.planner.weather_replies import weather_chat_summary

_LIST_SUBJECT = re.compile(
    r"yapılacak|yapacağım|yapacaklarım|görevlerim|planım|programım|takvim\w*|etkinlik\w*|listem|işlerim|ajandam|yapmam gereken|yapmam lazım"
)
_LIST_QUERY = re.compile(
    r"(?<!\w)ne(?!\w)|neler|nedir|listele|göster|çıkar|söyle|sırala|var mı|\?|oku|say"
)
_NE_VAR = re.compile(r"(?<!\w)(?:ne|neler)\s+var")
_NE_YAPACAGIM = re.compile(
    r"(?<!\w)(?:ne|neler)\s+(?:yapaca[ğg][ıi]m|yapmam|yapmal[ıi]y[ıi]m|yapaca[ğg][ıi]z)"
)
_EXPLICIT_ADD = re.compile(
    r"(?<!\w)(?:ekle(?!n|me(?!ni|m))\w*|not al\w*|not et\w*|kaydet\w*|listeye al\w*|hatırlat\w*|unutma\w*)"
)
_IMPLICIT_ADD = re.compile(
    r"\w+(?:acağım|eceğim|acağız|eceğiz)|\w+m[ae]m\s+(?:lazım|gerek\w*)|\w+mal[ıi]y[ıi]m|\w+meliyim|\w+(?:ım|im|um|üm|m)\s+var\s*$"
)
_COMPLETE = re.compile(
    r"^(.*?)\s*(?:görevini|işini|işi)?\s*(?:yaptım|bitirdim|tamamladım|hallettim)(?!\w)"
)
_WEATHER = re.compile(
    r"hava\s+(?:durumu|nasıl|kaç derece|nasıl olacak|ne olacak|tahmin\w*|rapor\w*)"
    r"|(?:haftalık|7\s*günlük|saatlik|yarınki|bugünkü)\s+hava"
    r"|(?:yağmur|kar)\s+yağacak\s+mı|şemsiye\s+alayım\s+mı"
    r"|dışarısı\s+kaç\s+derece|kaç\s+derece(?:\s+olacak)?"
    r"|gün\s*(?:doğumu|batımı)\s+kaçta|uv\s+indeksi"
    r"|(?<!\w)(?:kar|yağmur|dolu)\s+(?:yağışı|yağar|yağıyor|yağacak|var|bekleniyor)|yağış\s+(?:var|bekleniyor|olacak)"
    r"|(?<!\w)hava\s+(?:kaç|soğuk|sıcak|yağmurlu|karlı)"
)
_EDIT = re.compile(r"(?<!\w)(?:düzelt|değiştir|güncelle|ertele|taşı)\w*")
_DELETE = re.compile(
    r"(?<!\w)(?:sil|kaldır|çıkar|iptal\s+et)(?:er\s+misin|ir\s+misin|in|iver)?\s*[.!?]*$"
)
_QUESTION = re.compile(r"\?|(?<!\w)(?:m[ıiuü]|ne|neler|nedir|hangi|kim|kaç|nerede|nasıl)(?!\w)")
_INFO_QUESTION = re.compile(
    r"(?<!\w)(?:nere\w*|nas[ıi]l|neden|niye|nedir|hangi\w*|kim\w*|kaç)(?!\w)"
)
_POLITE_REQUEST = re.compile(r"m[ıi]s[ıi]n|musun|müsün")
_NOT_PLANNER = re.compile(
    r"e-?posta|(?<!\w)mail|gmail|outlook|drive|masaüstü|belge|dosya|rapor(?:u|da|um)|pdf|metn|cevab"
)

_PERIOD_WORDS = re.compile(
    r"bugün|bu gün|yarın|bu hafta|haftaya|gelecek hafta|önümüzdeki hafta|bu ay|gelecek ay|önümüzdeki ay"
)


@dataclass
class PlannerReply:
    answer: str
    updated: bool = False
    kind: str = "planner"


def _detect_view(norm: str) -> str:
    if re.search(r"(?<!\w)yarın", norm):
        return "tomorrow"
    if re.search(r"gelecek hafta|önümüzdeki hafta|haftaya", norm):
        return "nextweek"
    if re.search(r"bu hafta|haftalık|hafta", norm):
        return "week"
    if re.search(r"gelecek ay|önümüzdeki ay", norm):
        return "nextmonth"
    if re.search(r"bu ay|aylık|(?<!\w)ay(?!\w)", norm):
        return "month"
    when = parse_when(norm, date.today())
    if when and when.scope == "day" and when.day != date.today():
        return "date"
    return "today"


_VIEW_TITLES = {
    "today": "Bugünün yapılacakları",
    "tomorrow": "Yarının yapılacakları",
    "week": "Bu haftanın planı",
    "nextweek": "Gelecek haftanın planı",
    "month": "Bu ayın planı",
    "nextmonth": "Gelecek ayın planı",
    "date": "Yapılacaklar",
}


def _is_list_intent(norm: str) -> bool:
    if re.search(r"(?:akademik|sınav)\s+takvim|takvim\w*\s+göre", norm):
        return False  # kişisel takvim değil, belgede aranacak bir takvim
    if _NE_YAPACAGIM.search(norm):
        return True
    if _NE_VAR.search(norm) and _PERIOD_WORDS.search(norm):
        return True
    return bool(
        _LIST_SUBJECT.search(norm) and _LIST_QUERY.search(norm) and not _EXPLICIT_ADD.search(norm)
    )


_NOISE_RE = re.compile(
    r"(?:diye|olarak)?\s*(?<!\w)(?:bir\s+)?not(?:u|umu)?(?=\s+(?:ekle|al|düş|et|yaz))|(?<!\w)olarak(?!\w)|(?<!\w)diye(?:\s+not)?(?!\w)|"
    r"(?<!\w)takv\w*|yapılacaklar?\s+listem\w*|yapılacaklara|yapılacaklar\s+listesine|yapılacak\s+listesine|"
    r"görev\s+olarak|etkinlik\s+olarak|takvim\w*|listeme|listeye|"
    r"(?<!\w)(?:tarihine|tarihinde|tarihli|gününe|gününde|saatine|saatinde|için)(?!\w)|"
    r"(?<!\w)ekle\w*|ekler misin|ekleyebilir misin|not al\w*|not et\w*|kaydet\w*|hatırlat\w*|"
    r"unutma\w*|lütfen|(?<!\w)bana(?!\w)|(?<!\w)bunu(?!\w)|(?<!\w)şunu(?!\w)|(?<!\w)ki(?!\w)"
)


def _infinitive(stem: str, back: bool) -> str:
    stem = {"gid": "git", "ed": "et"}.get(stem, stem)
    if len(stem) > 2 and stem.endswith("y") and stem[-2] in "aeıioöuü":
        stem = stem[:-1]
    return stem + ("mak" if back else "mek")


def extract_title(norm: str) -> str:
    text = norm
    text = re.sub(
        r"(\w+?)(acağım|eceğim|acağız|eceğiz)",
        lambda m: _infinitive(m.group(1), m.group(2).startswith("a")),
        text,
    )
    text = re.sub(
        r"(\w+?)m([ae])m\s+(?:lazım|gerek\w*)",
        lambda m: _infinitive(m.group(1), m.group(2) == "a"),
        text,
    )
    text = re.sub(
        r"(\w+?)(?:malıyım|meliyim)",
        lambda m: _infinitive(m.group(1), "malıyım" in m.group(0)),
        text,
    )
    text = re.sub(r"\s+var\s*$", "", text)
    text = _NOISE_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" \t:;,.-–—!?\"'`")
    text = re.sub(r"^(?:ve|ile|için)\s+", "", text).strip(" :;,.-")
    return tr_capitalize(text)


def parse_add_with_time(
    raw: str, today: date, default_scope: str = "day", default_day: date | None = None
) -> tuple[str, str, date, bool, str | None, str | None]:
    """(başlık, kapsam, tarih, tarih_bulundu, start_time, end_time) döner."""
    norm = tr_lower(raw).strip()
    start_time, end_time, without_time = extract_time_range(norm)
    when = parse_when(without_time, today)
    if when:
        scope, day = when.scope, when.day
        without = (without_time[: when.span[0]] + " " + without_time[when.span[1] :]).strip()
    else:
        scope, day = default_scope, default_day or today
        without = without_time
    title = extract_title(without)
    return title, scope, day, bool(when), start_time, end_time


def parse_add(
    raw: str, today: date, default_scope: str = "day", default_day: date | None = None
) -> tuple[str, str, date, bool]:
    """(başlık, kapsam, tarih, tarih_ifadesi_bulundu) döner."""
    title, scope, day, found, _, _ = parse_add_with_time(raw, today, default_scope, default_day)
    return title, scope, day, found


def _significant_tokens(text: str) -> list[str]:
    return [w[:4] for w in re.findall(r"\w+", tr_lower(text)) if len(w) >= 4]


def _try_complete(raw: str) -> PlannerReply | None:
    norm = tr_lower(raw).strip()
    m = _COMPLETE.match(norm)
    if not m or not m.group(1).strip():
        return None
    spoken = set(_significant_tokens(m.group(1)))
    if not spoken:
        return None

    best: tuple[float, dict[str, Any]] | None = None
    for task in get_store().all():
        if task["done"]:
            continue
        tokens = _significant_tokens(task["title"])
        if not tokens:
            continue
        score = sum(1 for tok in tokens if tok in spoken) / len(tokens)
        if score >= 0.5 and (best is None or score > best[0]):
            best = (score, task)
    if not best:
        return None

    updated = get_store().update(best[1]["id"], done=True)
    if not updated:
        return None
    return PlannerReply(
        f"Harika! ✅ **{updated['title']}** tamamlandı olarak işaretlendi.", updated=True
    )


def _tasks_mentioned(norm: str, today: date) -> tuple[list[dict[str, Any]], WhenMatch | None]:
    """Mesajda tarihi veya adı geçen bekleyen kayıtları bulur."""
    _, _, without_time = extract_time_range(norm)
    when = parse_when(without_time, today)
    rest = without_time
    pool = [t for t in get_store().all() if not t["done"]]
    if when:
        rest = without_time[: when.span[0]] + " " + without_time[when.span[1] :]
        on_day = [
            t
            for t in pool
            if t["scope"] == when.scope
            and t["date"] == anchor_for(when.scope, when.day).isoformat()
        ]
        pool = on_day or pool
    spoken = set(_significant_tokens(rest))
    scored = []
    for task in pool:
        tokens = _significant_tokens(task["title"])
        score = sum(tok in spoken for tok in tokens) / len(tokens) if tokens else 0.0
        scored.append((score, task))
    best = max((s for s, _ in scored), default=0.0)
    if best >= 0.5:
        return [t for s, t in scored if s == best], when
    return (
        pool if when and len(pool) == 1 and pool[0]["date"] == when.day.isoformat() else []
    ), when


def _describe(task: dict[str, Any], today: date) -> str:
    when_text = describe_target(task["scope"], date.fromisoformat(task["date"]), today)
    clock = f" · 🕒 {task['start_time']}–{task['end_time']}" if task.get("start_time") else ""
    return f"📅 {when_text}{clock}"


def _ask_which(tasks: list[dict[str, Any]], today: date) -> PlannerReply:
    lines = [f"- **{t['title']}** · {_describe(t, today)}" for t in tasks[:8]]
    return PlannerReply(
        "Birden fazla kayıt buldum, hangisini kastettiğini tarihiyle yazar mısın?\n\n"
        + "\n".join(lines)
    )


def _try_edit_or_delete(text: str, today: date) -> PlannerReply | None:
    """ "6 aralıktaki notu X olarak düzelt" ve "X'i takvimden sil" komutları."""
    norm = tr_lower(text)
    deleting = bool(_DELETE.search(norm))
    if (not deleting and not _EDIT.search(norm)) or _NOT_PLANNER.search(norm):
        return None
    matches, when = _tasks_mentioned(norm, today)
    mentions_calendar = bool(re.search(r"takvim|etkinlik|görev|plan|(?<!\w)not", norm))
    if not matches:
        if when or mentions_calendar:
            return PlannerReply(
                "Takviminde buna uyan bir kayıt bulamadım, hiçbir şeyi değiştirmedim."
            )
        return None
    # Aynı kayıt birden çok kez eklenmişse (başlık ve gün aynı) tek kayıt say
    distinct = {(tr_lower(t["title"]), t["date"], t["start_time"]) for t in matches}
    if len(distinct) > 1:
        return _ask_which(matches, today)

    if deleting:
        for task in matches:
            get_store().delete(task["id"])
        return PlannerReply(
            f"🗑️ Takvimden silindi: **{matches[0]['title']}**\n\n{_describe(matches[0], today)}",
            updated=True,
        )

    task = matches[0]
    fields: dict[str, Any] = {}
    start_time, end_time, without_time = extract_time_range(norm)
    if start_time:
        fields.update(start_time=start_time, end_time=end_time)
    found = parse_when(without_time, today)
    rest = without_time
    if found:
        rest = without_time[: found.span[0]] + " " + without_time[found.span[1] :]
        new_day = anchor_for(found.scope, found.day).isoformat()
        if new_day != task["date"]:
            fields.update(date=new_day, scope=found.scope)
    renamed = re.search(
        r"^(?:\W|(?:taki|teki|daki|deki|ki)(?!\w)|\w*(?:not|kay[ıi]t|kayd|etkinli|görev)\w*)*(.+?)\s+(?:olarak|diye)\s+\w*\s*(?:düzelt|değiştir|güncelle)",
        rest,
    )
    if renamed and not fields:
        title = extract_title(renamed.group(1))
        if title:
            fields["title"] = title
    if not fields:
        return PlannerReply(
            f"**{task['title']}** kaydını buldum ama neyi değiştireceğimi anlayamadım. "
            "Örneğin: _“6 aralıktaki notu çamaşır günü olarak düzelt”_"
        )
    updated = get_store().update(task["id"], **fields)
    if not updated:
        return None
    return PlannerReply(
        f"✏️ Takvim kaydı güncellendi: **{updated['title']}**\n\n{_describe(updated, today)}",
        updated=True,
    )


def handle_planner_message(raw: str, today: date | None = None) -> PlannerReply | None:
    """Mesaj bir planlayıcı komutuysa yanıtı döner; değilse None (normal RAG sohbetine devam)."""
    text = (raw or "").strip()
    if not text or len(text) > 400:
        return None
    today = today or date.today()
    norm = tr_lower(text)

    if _WEATHER.search(norm) and not _NOT_PLANNER.search(norm):
        try:
            return PlannerReply(weather_chat_summary(query=text), kind="weather")
        except Exception:
            return PlannerReply(
                "Hava durumuna şu an ulaşamadım. İnternet bağlantını kontrol edip tekrar dener misin?",
                kind="weather",
            )

    if _is_list_intent(norm):
        view = _detect_view(norm)
        target = None
        if view == "date":
            when = parse_when(norm, today)
            target = when.day if when else today
        resp = build_view(view, today, target)
        return PlannerReply(format_view_markdown(resp, _VIEW_TITLES[view]))

    complete = _try_complete(text)
    if complete:
        return complete

    changed = _try_edit_or_delete(text, today)
    if changed:
        return changed

    explicit = bool(_EXPLICIT_ADD.search(norm))
    if explicit and _INFO_QUESTION.search(norm) and not _POLITE_REQUEST.search(norm):
        explicit = False  # "listeye eleman nasıl eklenir" bir bilgi sorusudur, komut değildir
    implicit = bool(_IMPLICIT_ADD.search(norm)) and "?" not in norm
    if implicit and not explicit and not _PERIOD_WORDS.search(norm) and not parse_when(norm, today):
        # Tarih belirtilmeyen "…yapacağım" cümleleri belge sorusu olabilir; yalnızca açıkça kısa ifadeleri al
        implicit = len(norm.split()) <= 8

    # "bugüne kahvaltı yap saat 12:00 de": gün ve saat verilen kısa buyruk da bir ekleme komutudur
    if not explicit and not implicit and len(norm.split()) <= 10 and not _QUESTION.search(norm):
        clock, _, without_clock = extract_time_range(norm)
        implicit = bool(clock and parse_when(without_clock, today)) and not _NOT_PLANNER.search(
            norm
        )

    if explicit or implicit:
        title, scope, day, _, start_time, end_time = parse_add_with_time(text, today)
        if not title:
            return PlannerReply(
                "Neyi eklemem gerektiğini anlayamadım. Örneğin: _“yarın 15:00-16:00 doktora gitmem lazım”_ yazabilirsin."
            )
        task, created = get_store().add(
            title,
            scope,
            day,
            start_time=start_time,
            end_time=end_time,
            all_day=start_time is None,
        )
        when_text = describe_target(scope, day, today)
        time_part = (
            f" · 🕒 {task['start_time']}–{task['end_time']}" if task.get("start_time") else ""
        )
        if created:
            return PlannerReply(
                f"🗓️ Takvime eklendi: **{task['title']}**\n\n📅 {when_text}{time_part}",
                updated=True,
            )
        return PlannerReply(
            f"**{task['title']}** zaten takviminde var.\n\n📅 {when_text}{time_part}"
        )

    return None
