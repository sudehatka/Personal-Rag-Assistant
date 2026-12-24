"""Kaynakça denetimi: cevaptaki [n] işaretlerini doğrular ve yalnızca kullanılan kaynakları bırakır.

Küçük bir yerel LLM bazen olmayan bir kaynak numarası yazar, kaynağı hiç belirtmez ya da uydurma
bağlantı üretir. Bu modül cevabı cümle cümle getirilen parçalarla karşılaştırır; böylece cevabın
altındaki kaynakça gerçekten o cevabı destekleyen belgelerden oluşur.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from langchain_core.documents import Document

from rag_assistant.rag.hybrid import _TR_STOPWORDS
from rag_assistant.rag.text_utils import fold, fold_words, stem

_MARKER_RE = re.compile(
    r"\s*[\[(](?:kaynak(?:lar)?\s*:?\s*)?\[?(\d{1,2}(?:\s*(?:,|ve)\s*\d{1,2})*)\]?[\])]",
    re.IGNORECASE,
)
_NAMED_MARKER_RE = re.compile(r"\bkaynak\s*\[?(\d{1,2})\]?(?=[\s:.,;)]|$)", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BARE_URL_RE = re.compile(r"https?://[^\s)\]>]+")
_SOURCE_SECTION_RE = re.compile(
    r"\n\s*(?:[-*#_\s]*)(?:kaynaklar|kaynakça|kullanılan kaynaklar|hatırlatma|not)\b[\s*_]*:.*\Z",
    re.IGNORECASE | re.DOTALL,
)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[^\s\d])|\n+")
_NOT_FOUND_RE = re.compile(
    r"(?:bilgi|kayıt|belge|e-?posta|yanıt|cevap)\w*\s+(?:\w+\s+){0,3}?"
    r"(?:bulunamadı|bulamadım|bulunmuyor|bulunmamaktadır|yer almıyor|yok\b)"
    r"|\bbilmiyorum\b|\byer\s+almıyor\b",
    re.IGNORECASE,
)
# Bilinmeyen her soruda verilen tek kısa cevap
NOT_FOUND_REPLY = "Bu bilgiyi kayıtlarında bulamadım."
_BARE_NOT_FOUND_RE = re.compile(
    r"\s*(?:bu|bu konuda|başka)?\s*bilgi\w*\s+(?:kaynaklar|kayıtlar)\w*\s+(?:bulunamadı|bulamadım|yer almıyor|bulunur|bulunmaktadır)\s*(?:\[\d+\]\s*)*[.:!\s]*\Z",
    re.IGNORECASE,
)
_STOP = {fold(word) for word in _TR_STOPWORDS}
_MIN_SUPPORT = 0.3
# Reranker puanı: desteklenen cümleler 0.7 üstü, ilgisiz veya yanlış cümleler 0.1 altı ölçüldü
_MIN_MEANING_SCORE = 0.5
_MAX_SCORED_SENTENCES = 6

Scorer = Callable[[str, list[Document]], "list[float] | None"]


def _content_terms(text: str) -> set[str]:
    return {stem(w) for w in fold_words(text) if (len(w) >= 3 or w.isdigit()) and w not in _STOP}


def _drop_unknown_urls(answer: str, context: str) -> str:
    answer = _MD_LINK_RE.sub(lambda m: m.group(0) if m.group(2) in context else m.group(1), answer)
    return _BARE_URL_RE.sub(lambda m: m.group(0) if m.group(0) in context else "", answer)


def ground_citations(
    answer: str, documents: list[Document], scorer: Scorer | None = None
) -> tuple[str, list[int]]:
    """(temizlenmiş cevap, kullanılan belge indeksleri) döner; [n] sayıları yeni sıraya uyar.

    `scorer` verilirse, işaretsiz ve kelimeleri örtüşmeyen cümleler (Türkçe cevap / İngilizce belge)
    anlam puanıyla kaynağa bağlanır.
    """
    text = answer.strip()
    if not documents or not text:
        return text, []

    headers = [
        f"{d.metadata.get('filename', '')} {d.metadata.get('sender', '')}" for d in documents
    ]
    doc_terms = [
        _content_terms(f"{head} {d.page_content} {str(d.metadata.get('upload_date', ''))[:10]}")
        for head, d in zip(headers, documents, strict=True)
    ]
    context = "\n".join(d.page_content for d in documents)

    text = _drop_unknown_urls(text, context)
    stripped = _SOURCE_SECTION_RE.sub("", text).strip()
    text = stripped or text
    text = _NAMED_MARKER_RE.sub(lambda m: f"[{m.group(1)}]", text)

    order: list[int] = []
    rebuilt: list[str] = []
    cursor = 0
    scored = 0
    boundaries = [*(m.span() for m in _SENTENCE_RE.finditer(text)), (len(text), len(text))]
    for start, end in boundaries:
        sentence, separator = text[cursor:start], text[start:end]
        cursor = end
        claimed: list[int] = []
        for match in _MARKER_RE.finditer(sentence):
            claimed.extend(int(n) - 1 for n in re.findall(r"\d+", match.group(1)))
        body = _MARKER_RE.sub("", sentence).rstrip()
        terms = _content_terms(body)

        support = [len(terms & dt) / len(terms) if terms else 0.0 for dt in doc_terms]
        best = max(support, default=0.0)
        kept = [
            i
            for i in dict.fromkeys(claimed)
            if 0 <= i < len(documents)
            # Türkçe cevap / İngilizce belge: kelime örtüşmesi yoksa modelin işaretine güven
            and (best < _MIN_SUPPORT or support[i] >= max(_MIN_SUPPORT, best * 0.6))
        ]
        if not kept and len(terms) >= 2 and best >= max(_MIN_SUPPORT, 0.5):
            kept = [support.index(best)]
        if (
            not kept
            and scorer is not None
            and len(terms) >= 3
            and scored < _MAX_SCORED_SENTENCES
            and not _NOT_FOUND_RE.search(body)
        ):
            scored += 1
            meaning = scorer(body, documents) or []
            if meaning and max(meaning) >= _MIN_MEANING_SCORE:
                kept = [meaning.index(max(meaning))]
        for index in kept:
            if index not in order:
                order.append(index)
        if kept and body:
            marks = "".join(f"[{order.index(i) + 1}]" for i in kept)
            tail = re.search(r"[.!?:;]*$", body)
            cut = tail.start() if tail else len(body)
            body = f"{body[:cut]} {marks}{body[cut:]}"
        rebuilt.append(body + separator)

    if order:
        # Kaynaklı bir cevabın sonuna eklenen "bilgi bulunamadı" cümlesi çelişki yaratır
        informative = [part for part in rebuilt if not _BARE_NOT_FOUND_RE.match(part)]
        if not any(part.strip() for part in informative):
            return NOT_FOUND_REPLY, []
        rebuilt = informative
    final = "".join(rebuilt).strip()
    if not order:
        if _NOT_FOUND_RE.search(rebuilt[0]):
            return NOT_FOUND_REPLY, []  # kaynaksız açıklama eklenmez
        if _NOT_FOUND_RE.search(final):
            return final, []
        # Cümle düzeyinde eşleşme yok: cevabın bütününe en çok destek veren belgeyi göster
        terms = _content_terms(final)
        overall = [len(terms & dt) for dt in doc_terms]
        if terms and max(overall) >= max(1, round(len(terms) * 0.25)):
            order = [overall.index(max(overall))]
    return final, order
