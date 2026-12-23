"""Cross-encoder yeniden sıralayıcı (Advanced RAG'in post-retrieval adımı).

Embedding modeli soru ve parçayı ayrı ayrı vektöre sıkıştırır; cross-encoder ise ikisini birlikte
okuyup doğrudan bir alaka puanı üretir. Daha yavaş ama daha isabetlidir, bu yüzden yalnızca ilk
aramadan dönen az sayıda adaya uygulanır.
"""

from __future__ import annotations

import logging
import math
import threading
from functools import lru_cache

from langchain_core.documents import Document

from rag_assistant.core.settings import Settings, settings
from rag_assistant.rag.text_utils import clean_for_reading, display_title

logger = logging.getLogger(__name__)


class CrossEncoderReranker:
    """BAAI/bge-reranker-v2-m3 modelini ilk kullanımda yükler; yüklenemezse sırayı korur."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings
        self._model = None
        self._failed = False
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None and not self._failed:
                try:
                    from sentence_transformers import CrossEncoder

                    kwargs = {"max_length": self._settings.RERANK_MAX_TOKENS, "device": "cpu"}
                    name = self._settings.RERANK_MODEL
                    try:
                        # Model indirildiyse internete hiç çıkmadan aç
                        self._model = CrossEncoder(name, local_files_only=True, **kwargs)
                    except OSError:
                        self._model = CrossEncoder(name, **kwargs)
                    self._quantize(self._model)
                except Exception:
                    self._failed = True
                    logger.warning(
                        "Yeniden sıralama modeli yüklenemedi, arama sırası korunacak.",
                        exc_info=True,
                    )
        return self._model

    @staticmethod
    def _quantize(model) -> None:
        """Doğrusal katmanları int8'e çevirir: işlemcide belirgin hızlanır, sıralama korunur."""
        try:
            import torch

            torch.ao.quantization.quantize_dynamic(
                model.model, {torch.nn.Linear}, dtype=torch.qint8, inplace=True
            )
        except Exception:
            logger.info("Reranker int8'e çevrilemedi, tam hassasiyetle çalışacak.", exc_info=True)

    def warm_up(self) -> None:
        self.score("merhaba", [Document(page_content="merhaba")])

    def score(self, query: str, documents: list[Document]) -> list[float] | None:
        """Her belge için 0-1 arası alaka puanı döner; model yoksa None."""
        if not documents:
            return []
        model = self._load()
        if model is None:
            return None
        pairs = []
        for doc in documents:
            meta = doc.metadata or {}
            title = display_title(str(meta.get("filename", "")), str(meta.get("source_type", "")))
            text = clean_for_reading(doc.page_content)[: self._settings.CHUNK_SIZE]
            pairs.append((query, f"{title}\n{text}"))
        raw = model.predict(pairs, batch_size=8, show_progress_bar=False)
        scores = [float(value) for value in raw]
        if any(value < 0.0 or value > 1.0 for value in scores):
            scores = [1.0 / (1.0 + math.exp(-value)) for value in scores]
        return scores


@lru_cache
def get_reranker() -> CrossEncoderReranker:
    """Paylaşılan CrossEncoderReranker örneğini döner."""
    return CrossEncoderReranker()
