"""Gizlilik odaklı hassas veri maskeleme (PII redaction) ve güvenlik filtresi.

Gmail ve Google Drive kaynaklarından çekilen metinler vektör veritabanına
(ChromaDB) indekslenmeden önce yerel bellekte bu modülden geçirilebilir.
Hiçbir veri cihaz dışına çıkarılmaz.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(slots=True)
class RedactionResult:
    """Hassas veri maskeleme sonucu."""

    text: str
    total_redactions: int = 0
    counts: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Doğrulama algoritmaları (yanlış pozitifleri önlemek için)
# ---------------------------------------------------------------------------


def is_valid_tckn(value: str) -> bool:
    """11 haneli T.C. Kimlik Numarası resmi kontrol basamaklarını doğrular."""
    if len(value) != 11 or not value.isdigit() or value[0] == "0":
        return False
    digits = [int(ch) for ch in value]
    odd_sum = sum(digits[0:9:2])  # 1, 3, 5, 7, 9. haneler
    even_sum = sum(digits[1:8:2])  # 2, 4, 6, 8. haneler
    tenth = ((odd_sum * 7) - even_sum) % 10
    if tenth != digits[9]:
        return False
    eleventh = sum(digits[:10]) % 10
    return eleventh == digits[10]


def is_valid_luhn(digits: str) -> bool:
    """Kredi/banka kartı numaraları için Luhn (mod 10) doğrulaması."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    # Tamamı aynı rakamdan oluşan dizileri ele (örn: 0000000000000000)
    if len(set(digits)) == 1:
        return False

    checksum = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        checksum += n
    return checksum % 10 == 0


def is_valid_iban(raw: str) -> bool:
    """ISO 13616 IBAN mod-97 doğrulaması."""
    compact = re.sub(r"[\s-]+", "", raw).upper()
    if not (15 <= len(compact) <= 34):
        return False
    if not re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]+$", compact):
        return False
    if compact.startswith("TR") and len(compact) != 26:
        return False

    rearranged = compact[4:] + compact[:4]
    numeric_parts: list[str] = []
    for ch in rearranged:
        if ch.isdigit():
            numeric_parts.append(ch)
        else:
            numeric_parts.append(str(ord(ch) - 55))
    try:
        return int("".join(numeric_parts)) % 97 == 1
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Regex Desenleri
# ---------------------------------------------------------------------------

_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.MULTILINE,
)

_API_SECRET_RE = re.compile(
    r"\b(?:"
    r"sk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|gh[pousr]_[A-Za-z0-9]{24,}"
    r"|xox[baprs]-[A-Za-z0-9-]{12,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|ya29\.[0-9A-Za-z_-]{20,}"
    r")\b"
)

_BEARER_TOKEN_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{24,}")

_INLINE_SECRET_RE = re.compile(
    r"(?i)\b((?:şifre|parola|password|passcode|api[_ -]?key|secret[_ -]?key|"
    r"access[_ -]?token|refresh[_ -]?token|doğrulama\s+kodu|onay\s+kodu|"
    r"verification\s+code|security\s+code|otp)\s*[:=]\s*)([^\s,;]{4,})"
)

# Kullanicinin kendine yazdigi notlardaki bicimler: "sifre -> abc123", "e devlet ->Abc123!"
_ARROW_SECRET_RE = re.compile(
    r"(?i)((?:şifre\w*|sifre\w*|parola\w*|password|pass|pw|pin)\s*(?:-+>|=+>|→|=|:|\bis\b)\s*)"
    r"(?!\[GİZLİ)([^\s,;]{4,})"
)
_ARROW_MIXED_RE = re.compile(
    r"((?:-+>|=+>|→)\s*)((?=[^\s,;]*[A-Za-zÇĞİÖŞÜçğıöşü])(?=[^\s,;]*\d)[^\s,;]{6,})"
)
_LABELLED_TCKN_RE = re.compile(
    r"(?i)(\b(?:t\.?\s?c\.?|tckn|kimlik)(?:\s*(?:no|numarası|kimlik))*\s*(?:-+>|=+>|→|=|:)?\s*)(\d{11})(?!\d)"
)

_IBAN_CANDIDATE_RE = re.compile(
    r"\b(?:TR|DE|GB|FR|NL|BE|CH|AT|ES|IT|SE|NO|DK|FI|PL|PT|IE|GR|CZ|RO|BG)\d{2}"
    r"(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,4})?\b",
    re.IGNORECASE,
)

_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{1,7}(?!\d)")

_TCKN_CANDIDATE_RE = re.compile(r"(?<!\d)([1-9]\d{10})(?!\d)")

# Güvenlik / Tek kullanımlık şifre / 2FA e-posta tespiti
_SECURITY_EMAIL_PATTERNS = (
    re.compile(r"(?i)\b(doğrulama\s+kodu|onay\s+kodu|giriş\s+kodu|güvenlik\s+kodu)\b"),
    re.compile(r"(?i)\b(tek\s+kullanımlık|şifre\s+sıfırla|parola\s+sıfırla|şifrenizi\s+sıfırla)\b"),
    re.compile(r"(?i)\b(verification\s+code|security\s+code|sign[- ]in\s+code|login\s+code)\b"),
    re.compile(r"(?i)\b(one[- ]time\s+(?:password|passcode|code)|2fa|two[- ]factor|otp\s+code)\b"),
    re.compile(
        r"(?i)\b(reset\s+your\s+password|password\s+reset\s+request|confirm\s+your\s+identity)\b"
    ),
)


def is_security_or_otp_email(
    subject: str,
    snippet: str = "",
    sender: str = "",
) -> bool:
    """E-postanın OTP, 2FA veya şifre sıfırlama amaçlı güvenlik postası olup olmadığını saptar."""
    haystack = f"{subject}\n{snippet}"
    if any(pattern.search(haystack) for pattern in _SECURITY_EMAIL_PATTERNS):
        return True

    # no-reply + kısa kod içeren tipik güvenlik uyarıları
    lower_sender = sender.lower()
    return bool(
        any(tok in lower_sender for tok in ("security@", "account-security@", "verify@"))
        and re.search(r"\b\d{6}\b", haystack)
    )


def redact_sensitive_text(text: str) -> RedactionResult:
    """Metindeki yüksek riskli hassas verileri (özel anahtar, API key, IBAN, kart, TCKN) maskeler."""
    if not text:
        return RedactionResult(text=text)

    counts: dict[str, int] = {}
    masked = text

    def _bump(kind: str, n: int = 1) -> None:
        if n > 0:
            counts[kind] = counts.get(kind, 0) + n

    # 1. Özel anahtar blokları (PEM)
    masked, n = _PRIVATE_KEY_RE.subn("[ÖZEL-ANAHTAR-GİZLENDİ]", masked)
    _bump("private_key", n)

    # 2. API anahtarları / erişim token'ları
    masked, n = _API_SECRET_RE.subn("[API-ANAHTARI-GİZLENDİ]", masked)
    _bump("api_key", n)

    masked, n = _BEARER_TOKEN_RE.subn(r"\1[TOKEN-GİZLENDİ]", masked)
    _bump("bearer_token", n)

    # 3. Satır içi açık şifre / OTP atamaları
    masked, n = _INLINE_SECRET_RE.subn(r"\1[GİZLİ-BİLGİ]", masked)
    _bump("inline_secret", n)

    masked, n = _ARROW_SECRET_RE.subn(r"\1[GİZLİ-BİLGİ]", masked)
    _bump("inline_secret", n)
    masked, n = _ARROW_MIXED_RE.subn(r"\1[GİZLİ-BİLGİ]", masked)
    _bump("inline_secret", n)
    masked, n = _LABELLED_TCKN_RE.subn(r"\1[TCKN-GİZLENDİ]", masked)
    _bump("tckn", n)

    # 4. IBAN (mod-97 doğrulamalı)
    def _replace_iban(match: re.Match[str]) -> str:
        raw = match.group(0)
        if is_valid_iban(raw):
            _bump("iban", 1)
            return "[IBAN-GİZLENDİ]"
        return raw

    masked = _IBAN_CANDIDATE_RE.sub(_replace_iban, masked)

    # 5. Kredi / banka kartı numaraları (Luhn doğrulamalı)
    def _replace_card(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if is_valid_luhn(digits):
            _bump("credit_card", 1)
            return "[KART-NO-GİZLENDİ]"
        return raw

    masked = _CARD_CANDIDATE_RE.sub(_replace_card, masked)

    # 6. T.C. Kimlik Numarası (resmi checksum doğrulamalı)
    def _replace_tckn(match: re.Match[str]) -> str:
        candidate = match.group(1)
        if is_valid_tckn(candidate):
            _bump("tckn", 1)
            return "[TCKN-GİZLENDİ]"
        return candidate

    masked = _TCKN_CANDIDATE_RE.sub(_replace_tckn, masked)

    total = sum(counts.values())
    return RedactionResult(text=masked, total_redactions=total, counts=counts)
