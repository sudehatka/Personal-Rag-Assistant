"""Gizlilik ve PII maskeleme birim testleri."""

from __future__ import annotations

from rag_assistant.core.privacy import (
    is_security_or_otp_email,
    is_valid_iban,
    is_valid_luhn,
    is_valid_tckn,
    redact_sensitive_text,
)


def _generate_valid_tckn() -> str:
    d = [1, 0, 0, 0, 0, 0, 0, 0, 1]
    d10 = ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10
    d11 = (sum(d) + d10) % 10
    return "".join(map(str, d + [d10, d11]))


def test_tckn_validation() -> None:
    valid = _generate_valid_tckn()
    invalid = valid[:-1] + str((int(valid[-1]) + 1) % 10)
    assert is_valid_tckn(valid)
    assert not is_valid_tckn(invalid)
    assert not is_valid_tckn("01234567890")
    assert not is_valid_tckn("12345")


def test_iban_and_luhn_validation() -> None:
    assert is_valid_iban("TR33 0006 1005 1978 6457 8413 26")
    assert not is_valid_iban("TR00 0006 1005 1978 6457 8413 26")
    assert is_valid_luhn("4532015112830366")
    assert not is_valid_luhn("4532015112830367")
    assert not is_valid_luhn("0000000000000000")


def test_redact_sensitive_text_preserves_normal_numbers() -> None:
    tckn = _generate_valid_tckn()
    sample = (
        f"TCKN: {tckn}, Sipariş No: 20261205999\n"
        "IBAN: TR33 0006 1005 1978 6457 8413 26\n"
        "Kart: 4532-0151-1283-0366\n"
        "API: sk-proj-abcdefghijklmnopqrstuvwxyz123456\n"
        "Parola: GizliSifre2026\n"
        "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END PRIVATE KEY-----\n"
    )
    res = redact_sensitive_text(sample)
    assert tckn not in res.text
    assert "[TCKN-GİZLENDİ]" in res.text
    assert "20261205999" in res.text
    assert "[IBAN-GİZLENDİ]" in res.text
    assert "[KART-NO-GİZLENDİ]" in res.text
    assert "[API-ANAHTARI-GİZLENDİ]" in res.text
    assert "GizliSifre2026" not in res.text
    assert "[ÖZEL-ANAHTAR-GİZLENDİ]" in res.text
    assert res.total_redactions == 6


def test_security_otp_email_detection() -> None:
    assert is_security_or_otp_email("Google Doğrulama Kodu", "Giriş kodunuz: 482910")
    assert is_security_or_otp_email("Reset your password", "Click to reset")
    assert not is_security_or_otp_email("Atlas Üniversitesi Ders Programı", "Güz dönemi başladı.")
