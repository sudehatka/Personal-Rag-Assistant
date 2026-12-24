"""Yapılandırılmış, gizlilik filtreli uygulama loglama sistemi."""

from __future__ import annotations

import logging
import re

_SENSITIVE_LOG_RE = re.compile(
    r"(?i)(Bearer\s+[A-Za-z0-9._~+/=-]{12,}|client_secret[\"']?\s*[:=]\s*[\"']?[^\"',\s}]+|refresh_token[\"']?\s*[:=]\s*[\"']?[^\"',\s}]+)"
)


class PrivacyLogFilter(logging.Filter):
    """Log satırlarında kazara token veya secret sızmasını önler."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _SENSITIVE_LOG_RE.sub("[MASKELENDI]", record.msg)
        return True


def configure_logging(level: str = "INFO") -> None:
    """Merkezi log formatını ve gizlilik filtresini ayarlar."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        force=False,
    )
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    # Bozuk font bilgisi olan PDF'ler binlerce satır uyarı üretir
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    privacy_filter = PrivacyLogFilter()
    for handler in root_logger.handlers:
        if not any(isinstance(f, PrivacyLogFilter) for f in handler.filters):
            handler.addFilter(privacy_filter)
