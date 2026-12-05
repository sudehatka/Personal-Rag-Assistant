"""YAML tabanli sistem istemleri (configs/prompts.yaml) ve niyet desenleri."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from rag_assistant.core.settings import load_yaml_config

_FALLBACK_GENERAL = (
    "Sen samimi, hızlı ve yardımsever kişisel Türkçe asistansın. Kısa, doğal ve akıcı cevap ver."
)
_FALLBACK_WITH_DOCS = (
    "Sen samimi ve yardımsever kişisel Türkçe asistansın. "
    "Soru BELGELER ile ilgiliyse cevabı belgelere dayandır ve kaynak adını kısaca belirt. "
    "İlgisizse belgeleri karıştırmadan doğal sohbet et. Kısa ve net ol."
)
_FALLBACK_SMALL_TALK = (
    r"^(?:(?:selam\w*|merhaba\w*|mrb|slm|hey|hi|hello|günaydın|iyi günler|"
    r"iyi akşamlar|iyi geceler|nasılsın\w*|naber|ne haber|ne var ne yok|"
    r"teşekkür\w*|sağ ol\w*|sağol\w*|eyvallah|tamam\w*|ok|olur|harika|süper|"
    r"görüşürüz|kimsin|sen kimsin|adın ne|ne yapabilirsin)[\s!?.,]*){1,4}$"
)
_FALLBACK_DOC_HINT = (
    r"\b(?:belge\w*|dosya\w*|doküman\w*|pdf|word|excel|slayt\w*|notlar\w*|"
    r"e-?posta\w*|mail\w*|gmail|outlook|drive|linkedin|masaüstü\w*|özetle\w*|"
    r"yükledi\w*|ekledi\w*|kaynak\w*|rapor\w*|sınav\w*|atlas\w*)\b"
)


@dataclass(frozen=True, slots=True)
class PromptRegistry:
    """configs/prompts.yaml icinden yuklenen sistem istemleri ve derlenmis regex desenleri."""

    general_system: str
    with_docs_system: str
    small_talk_re: re.Pattern[str]
    doc_hint_re: re.Pattern[str]

    def is_small_talk(self, query: str) -> bool:
        cleaned = query.strip()
        if not cleaned:
            return True
        return bool(self.small_talk_re.match(cleaned))

    def has_doc_hint(self, query: str) -> bool:
        return bool(self.doc_hint_re.search(query))


@lru_cache
def get_prompt_registry() -> PromptRegistry:
    """configs/prompts.yaml dosyasindan onbelleklenmis PromptRegistry yukler."""
    raw = load_yaml_config("prompts.yaml")
    return PromptRegistry(
        general_system=str(raw.get("general_system") or _FALLBACK_GENERAL).strip(),
        with_docs_system=str(raw.get("with_docs_system") or _FALLBACK_WITH_DOCS).strip(),
        small_talk_re=re.compile(
            str(raw.get("small_talk_pattern") or _FALLBACK_SMALL_TALK),
            re.IGNORECASE,
        ),
        doc_hint_re=re.compile(
            str(raw.get("doc_hint_pattern") or _FALLBACK_DOC_HINT),
            re.IGNORECASE,
        ),
    )
