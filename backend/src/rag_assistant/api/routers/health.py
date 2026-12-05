"""Sistem saglik kontrolu (/api/health) ve Prometheus metrikleri (/metrics)."""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Response
from fastapi.concurrency import run_in_threadpool

from rag_assistant.core.metrics import INDEXED_CHUNKS_GAUGE, render_prometheus_metrics
from rag_assistant.core.settings import settings
from rag_assistant.rag.vector_store import get_vector_store_manager
from rag_assistant.schemas import HealthResponse, OllamaHealthStatus

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Health & Metrics"])


def _is_model_installed(target_model: str, installed_models: list[str]) -> bool:
    target = target_model.strip().lower()
    normalized = {m.strip().lower() for m in installed_models}
    if target in normalized:
        return True
    return ":" not in target and f"{target}:latest" in normalized


async def check_ollama_health() -> OllamaHealthStatus:
    tags_url = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(tags_url)
            response.raise_for_status()
            payload = response.json()

        installed = [
            str(model.get("name", "")) for model in payload.get("models", []) if model.get("name")
        ]
        return OllamaHealthStatus(
            connected=True,
            base_url=settings.OLLAMA_BASE_URL,
            available_models=sorted(installed),
            llm_model=settings.LLM_MODEL,
            llm_model_ready=_is_model_installed(settings.LLM_MODEL, installed),
            embedding_model=settings.EMBEDDING_MODEL,
            embedding_model_ready=_is_model_installed(settings.EMBEDDING_MODEL, installed),
            error=None,
        )
    except Exception as exc:
        logger.warning("Ollama saglik kontrolu basarisiz: %s", exc)
        return OllamaHealthStatus(
            connected=False,
            base_url=settings.OLLAMA_BASE_URL,
            available_models=[],
            llm_model=settings.LLM_MODEL,
            llm_model_ready=False,
            embedding_model=settings.EMBEDDING_MODEL,
            embedding_model_ready=False,
            error=str(exc),
        )


@router.get("/health", response_model=HealthResponse, summary="Sistem ve Ollama durum kontrolu")
async def health_check() -> HealthResponse:
    ollama_status = await check_ollama_health()
    vector_store_ready = False
    indexed_chunks = 0
    try:
        manager = get_vector_store_manager()
        indexed_chunks = await run_in_threadpool(manager.count_chunks)
        INDEXED_CHUNKS_GAUGE.set(indexed_chunks)
        vector_store_ready = True
    except Exception as exc:
        logger.exception("ChromaDB saglik kontrolu hatasi: %s", exc)

    overall_ok = (
        ollama_status.connected
        and ollama_status.llm_model_ready
        and ollama_status.embedding_model_ready
        and vector_store_ready
    )
    return HealthResponse(
        status="ok" if overall_ok else "degraded",
        app=settings.APP_NAME,
        version=settings.APP_VERSION,
        ollama=ollama_status,
        vector_store_ready=vector_store_ready,
        indexed_chunks=indexed_chunks,
    )


@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics() -> Response:
    payload, content_type = render_prometheus_metrics()
    return Response(content=payload, media_type=content_type)
