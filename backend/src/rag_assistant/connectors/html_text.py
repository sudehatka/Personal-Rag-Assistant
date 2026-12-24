"""HTML e-posta gövdesini okunabilir düz metne çevirir (Gmail ve Outlook ortak kullanır)."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup


def html_to_clean_text(html_content: str) -> str:
    """HTML e-posta gövdesindeki script/style etiketlerini silip okunabilir temiz metne çevirir."""
    if not html_content:
        return ""

    soup = BeautifulSoup(html_content, "html.parser")
    for tag in soup(["script", "style", "head", "title", "meta", "noscript"]):
        tag.decompose()

    # Satır sonlarını koruyarak metni çıkar
    raw_text = soup.get_text(separator="\n")

    cleaned_lines: list[str] = []
    for line in raw_text.splitlines():
        normalized = re.sub(r"[ \t\u00a0]+", " ", line).strip()
        if normalized:
            cleaned_lines.append(normalized)
        elif cleaned_lines and cleaned_lines[-1] != "":
            cleaned_lines.append("")

    return "\n".join(cleaned_lines).strip()
