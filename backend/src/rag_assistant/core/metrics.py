"""Prometheus gozlemlenebilirlik metrikleri (HTTP, RAG, LLM TTFT, Ingest)."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

HTTP_REQUESTS_TOTAL = Counter(
    "rag_http_requests_total",
    "Toplam HTTP istek sayisi",
    ["method", "path", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "rag_http_request_duration_seconds",
    "HTTP istek gecikmesi (saniye)",
    ["method", "path"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

RAG_RETRIEVAL_DURATION_SECONDS = Histogram(
    "rag_retrieval_duration_seconds",
    "ChromaDB vektor arama suresi (saniye)",
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

LLM_TTFT_SECONDS = Histogram(
    "rag_llm_ttft_seconds",
    "LLM ilk token suresi - Time To First Token (saniye)",
    ["model"],
    buckets=(0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 20.0),
)

DOCUMENTS_INGESTED_TOTAL = Counter(
    "rag_documents_ingested_total",
    "Basariyla indekslenen belge/e-posta sayisi",
    ["source_type", "status"],
)

PII_REDACTIONS_TOTAL = Counter(
    "rag_pii_redactions_total",
    "Gizlilik filtresiyle maskelenen hassas veri sayisi",
    ["source_type"],
)

INDEXED_CHUNKS_GAUGE = Gauge(
    "rag_indexed_chunks_total",
    "Vektor veritabanindaki guncel toplam parca sayisi",
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    """Prometheus metrik ciktisini ve content-type degerini doner."""
    return generate_latest(), CONTENT_TYPE_LATEST
