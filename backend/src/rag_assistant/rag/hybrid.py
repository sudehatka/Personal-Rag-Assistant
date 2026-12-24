"""Türkçe uyumlu Okapi BM25 anahtar kelime arama ve RRF (Reciprocal Rank Fusion) birleştirici."""

from __future__ import annotations

import math
import re
import sys
from collections import Counter
from typing import Any

from langchain_core.documents import Document

from rag_assistant.rag.text_utils import fold, stem, stem_variants, tr_lower

_TOKEN_RE = re.compile(r"[a-z0-9çğıöşü]+", re.IGNORECASE)

_TR_STOPWORDS: frozenset[str] = frozenset(
    {
        "ve",
        "veya",
        "ile",
        "bir",
        "bu",
        "şu",
        "o",
        "da",
        "de",
        "ki",
        "mi",
        "mı",
        "mu",
        "mü",
        "ne",
        "nedir",
        "neler",
        "nasıl",
        "için",
        "gibi",
        "daha",
        "en",
        "çok",
        "az",
        "her",
        "hep",
        "hiç",
        "ama",
        "fakat",
        "ancak",
        "lakin",
        "çünkü",
        "bana",
        "benim",
        "beni",
        "sen",
        "senin",
        "biz",
        "bizim",
        "var",
        "yok",
        "olan",
        "olarak",
        "hakkında",
        "ilgili",
        "lütfen",
        "acaba",
        "son",
        "gelen",
        "atılan",
        "mail",
        "mailler",
        "maillerim",
        "mailleri",
        "gmail",
        "outlook",
        "eposta",
        "belge",
        "belgeler",
        "belgelerim",
        "dosya",
        "dosyalar",
        "özetle",
        "göster",
        "dök",
        "önüme",
        "hangi",
        "hangisi",
        "kim",
        "kimden",
        "kaç",
        "nerede",
        "zaman",
        "içinde",
        "yazıyor",
        "geçen",
        "konusunda",
        "konulu",
        "listele",
        "söyle",
        "aç",
        "oku",
        "getir",
        "bul",
        "diye",
        "maili",
        "mailim",
        "mailimi",
        "maillerimi",
        "belgeyi",
        "belgem",
        "belgemi",
        "dosyayı",
        "dosyam",
        "dosyamı",
        "masaüstünde",
        "masaüstündeki",
        "masaüstümdeki",
        "masaüstü",
        "drive",
    }
)


def tokenize(
    text: str,
    *,
    drop_stopwords: bool = True,
    fallback_if_empty: bool = True,
) -> list[str]:
    """Türkçe karakterleri koruyarak metni arama belirteçlerine böler."""
    lowered = tr_lower(text or "")
    tokens = _TOKEN_RE.findall(lowered)
    if not drop_stopwords:
        return [t for t in tokens if len(t) >= 2]
    filtered = [t for t in tokens if len(t) >= 2 and t not in _TR_STOPWORDS]
    if filtered or not fallback_if_empty:
        return filtered
    return [t for t in tokens if len(t) >= 2]


def doc_identity(doc: Document) -> str:
    meta = doc.metadata or {}
    chash = str(meta.get("content_hash") or "")
    cidx = meta.get("chunk_index")
    if chash:
        return f"{chash}:{cidx if cidx is not None else 0}"
    return f"txt:{hash(doc.page_content[:200])}"


class BM25Index:
    """Bellek içi hızlı Okapi BM25 indeksi (ek bağımlılık gerektirmez)."""

    def __init__(
        self,
        documents: list[Document],
        *,
        k1: float = 1.5,
        b: float = 0.75,
        token_cache: dict[str, Counter[str]] | None = None,
    ) -> None:
        self._docs = documents
        self._k1 = k1
        self._b = b
        self._doc_freqs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        self._idf: dict[str, float] = {}

        df: Counter[str] = Counter()
        total_len = 0
        for doc in documents:
            key = doc_identity(doc)
            tf = token_cache.get(key) if token_cache is not None else None
            if tf is None:
                tf = self._count_terms(doc)
                if token_cache is not None:
                    token_cache[key] = tf
            self._doc_freqs.append(tf)
            dlen = tf.total()
            self._doc_lens.append(dlen)
            total_len += dlen
            for term in tf:
                df[term] += 1

        n_docs = len(documents)
        self._avgdl = (total_len / n_docs) if n_docs else 1.0
        for term, freq in df.items():
            self._idf[term] = math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))

    @staticmethod
    def _count_terms(doc: Document) -> Counter[str]:
        meta = doc.metadata or {}
        # Dosya/konu adı ve göndereni 2x ağırlıkla indeksle (özel isim eşleşmeleri için).
        # Kelimeler kök biçimiyle tutulur: "faturalarım" sorusu "fatura" geçen belgeyi bulur.
        header = f"{meta.get('filename', '')} {meta.get('sender', '')}"
        tokens = tokenize(f"{header} {header} {doc.page_content}", drop_stopwords=False)
        # intern: aynı kelime on binlerce parçada tek nesne olarak tutulur, bellek azalır
        return Counter(sys.intern(stem(fold(t))) for t in tokens)

    def search(self, query: str, *, k: int = 10) -> list[tuple[Document, float]]:
        if not self._docs:
            return []
        q_tokens = tokenize(query, drop_stopwords=True)
        if not q_tokens:
            return []

        q_terms = list(dict.fromkeys(stem_variants(fold(t)) for t in q_tokens))
        scored: list[tuple[Document, float]] = []
        for idx, doc in enumerate(self._docs):
            tf = self._doc_freqs[idx]
            dlen = self._doc_lens[idx]
            score = 0.0
            for variants in q_terms:
                term = next((v for v in variants if v in tf), None)
                if term is None:
                    continue
                freq = tf[term]
                idf = self._idf.get(term, 0.0)
                denom = freq + self._k1 * (1.0 - self._b + self._b * (dlen / self._avgdl))
                score += idf * ((freq * (self._k1 + 1.0)) / denom)
            if score > 0.0:
                scored.append((doc, score))

        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:k]


def reciprocal_rank_fusion(
    ranked_lists: list[list[Document]],
    *,
    weights: list[float] | None = None,
    rrf_k: int = 60,
    top_k: int = 6,
) -> list[Document]:
    """Birden fazla sıralamayı Reciprocal Rank Fusion (RRF) ile birleştirir."""
    scores: dict[str, float] = {}
    docs_by_id: dict[str, Document] = {}
    list_weights = weights or [1.0] * len(ranked_lists)

    for docs, weight in zip(ranked_lists, list_weights, strict=False):
        for rank, doc in enumerate(docs, start=1):
            did = doc_identity(doc)
            docs_by_id.setdefault(did, doc)
            scores[did] = scores.get(did, 0.0) + weight / (rrf_k + rank)

    ordered = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    return [docs_by_id[did] for did, _ in ordered[:top_k]]


def dedupe_by_source_latest(documents: list[Document], *, limit: int = 6) -> list[Document]:
    """Aynı kaynaktan tek temsilci alarak upload_date alanına göre en yeniden eskiye sıralar."""
    by_source: dict[str, Document] = {}
    for doc in documents:
        meta: dict[str, Any] = doc.metadata or {}
        key = str(meta.get("content_hash") or meta.get("filename") or doc_identity(doc))
        existing = by_source.get(key)
        if existing is None:
            by_source[key] = doc
        else:
            # Aynı kaynağın ilk parçasını (konu + gönderen başlığı içeren) tercih et
            cur_idx = int((existing.metadata or {}).get("chunk_index") or 0)
            new_idx = int(meta.get("chunk_index") or 0)
            if new_idx < cur_idx:
                by_source[key] = doc

    ordered = sorted(
        by_source.values(),
        key=lambda d: str((d.metadata or {}).get("upload_date") or ""),
        reverse=True,
    )
    return ordered[:limit]
