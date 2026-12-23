"""Türkçe metin yardımcıları: sadeleştirme (fold), kök kırpma ve e-posta başlığı temizliği."""

from __future__ import annotations

import re

from rag_assistant.core.privacy import redact_sensitive_text

_FOLD_MAP = str.maketrans("çğıöşüâîû", "cgiosuaiu")
_WORD_RE = re.compile(r"[a-z0-9]+")
_MAIL_ID_SUFFIX_RE = re.compile(r"\s*\[[A-Za-z0-9_=\-]{6,10}\]$")
_LONG_URL_RE = re.compile(r"<?https?://\S{40,}>?")
_IMAGE_RE = re.compile(r"\[image:[^\]\n]*\]", re.IGNORECASE)
_INVISIBLE_RE = re.compile("[\u00ad\u034f\u200b-\u200f\u2060\ufeff]+")

# Kullanıcı Türkçe sorar, dosya adı İngilizce olabilir ("final raporum" -> FINALREPORT.docx)
_ALIASES: dict[str, tuple[str, ...]] = {
    "rapor": ("report",),
    "repor": ("rapor",),
    "ozgec": ("cv", "resume"),
    "odev": ("homework", "assignment", "hw"),
    "sinav": ("exam", "midterm"),
    "yigin": ("stack",),
    "sirala": ("sorting",),
    "tutar": ("topla", "fiyat", "ucret"),
    "fiyat": ("tutar", "topla", "ucret"),
    "ucret": ("tutar", "topla", "fiyat"),
}

# Drive bağlayıcısı her sayfanın başına bu iki satırı ekler; içerik değildir
_DRIVE_BANNER_RE = re.compile(r"^\[Google Drive[^\]\n]*\]\nDosya: [^\n]*\n?", re.MULTILINE)
_MAIL_HEADER_RE = re.compile(
    r"\A(?:\s*(?:\[(?:Gmail|Outlook)[^\]\n]*\]|(?:Konu|Gönderen|Kimden|Alıcılar|Kime|Tarih):[^\n]*)\n?)+"
)

STEM_LEN = 5


def tr_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def fold(text: str) -> str:
    """Küçük harfe çevirir ve Türkçe karakterleri ASCII karşılığına indirger."""
    return tr_lower(text).replace("i̇", "i").translate(_FOLD_MAP)


def fold_words(text: str) -> list[str]:
    return _WORD_RE.findall(fold(text))


def stem(folded_word: str) -> str:
    """Türkçe ekleri göz ardı etmek için ilk beş harfi kök sayar (faturalarım -> fatur)."""
    return folded_word[:STEM_LEN]


def stem_variants(folded_word: str) -> tuple[str, ...]:
    root = stem(folded_word)
    return (root, *_ALIASES.get(root, ()))


def display_title(filename: str, source_type: str = "") -> str:
    """E-posta başlıklarının sonundaki teknik kimliği ([1ecbb728]) gizler."""
    if source_type in ("gmail", "outlook"):
        subject = _MAIL_ID_SUFFIX_RE.sub("", filename).strip() or filename
        return redact_sensitive_text(subject).text
    return filename


def clean_for_reading(text: str) -> str:
    """Metni ekrana ve modele hazırlar: şifre/kimlik maskeler, uzun bağlantıları kısaltır.

    Maskeleme indekslemede de yapılır; burada yinelenmesi eski kayıtları da korur.
    """
    cleaned = _INVISIBLE_RE.sub("", redact_sensitive_text(text).text)
    cleaned = _LONG_URL_RE.sub("(bağlantı)", cleaned)
    cleaned = re.sub(r"\[[\s']*(\(bağlantı\))[\s']*(?:\]|(?=\s))", r"\1", cleaned)
    cleaned = _IMAGE_RE.sub("", cleaned)
    # Yalnızca bağlantıdan oluşan satırlar okuyana bilgi vermez
    cleaned = re.sub(r"(?m)^[ \t\r]*(?:\(bağlantı\)[ \t\r]*)+$\n?", "", cleaned)
    cleaned = _DRIVE_BANNER_RE.sub("", cleaned)
    cleaned = re.sub(r"(?:\.\s?){5,}", " … ", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", cleaned).strip()


def mail_body(text: str) -> str:
    """İndekslenen e-posta metninden üst bilgi satırlarını ayırıp gövdeyi döner."""
    marker = "İçerik:\n"
    position = text.find(marker)
    if position >= 0:
        return text[position + len(marker) :]
    return _MAIL_HEADER_RE.sub("", text)


_BOILERPLATE_RE = re.compile(
    r"g[öo]r[üu]nt[üu]leyemiyor|g[öo]remiyorsan|t[ıi]klay[ıi]n|view (?:this|the full)|in (?:your|a) browser"
    r"|izinsiz g[öo]nderim|[üu]yelikten [çc][ıi]k|[üu]yelikten ayr[ıi]l|unsubscribe|e-?b[üu]lten",
    re.IGNORECASE,
)


def mail_preview(text: str, limit: int = 160) -> str:
    """Mail listesinde gösterilecek kısa özet: bağlantı, çizgi ve kalıp satırları atlar."""
    lines: list[str] = []
    for raw in clean_for_reading(mail_body(clean_for_reading(text))).splitlines():
        line = re.sub(r"@import\b\s*(?:url\([^)]*\)?;?)?", " ", raw.replace("(bağlantı)", " "))
        line = re.sub(r"[-_=*•|<>\[\]↵]{2,}|\[\s*\]|[*↵]", " ", line)
        line = re.sub(r"\s+", " ", line).strip(" -|:>")
        if len(re.findall(r"\w", line)) >= 3 and not _BOILERPLATE_RE.search(line):
            lines.append(line)
    joined = " ".join(lines)
    return joined if len(joined) <= limit else joined[:limit].rsplit(" ", 1)[0] + "…"
