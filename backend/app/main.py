"""FastAPI giriş noktası, yaşam döngüsü yönetimi ve CORS yapılandırması."""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.planner_routes import router as planner_router
from app.api.routes import router as api_router
from app.connectors.desktop import get_desktop_watcher_service
from app.core.config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


def _prewarm_ollama_models() -> None:
    """İlk soruda 10+ sn soğuk yükleme beklememek için LLM ve embedding modellerini GPU'da ısıtır."""
    base = settings.OLLAMA_BASE_URL.rstrip("/")
    try:
        with httpx.Client(timeout=30.0) as client:
            client.post(
                f"{base}/api/generate",
                json={
                    "model": settings.LLM_MODEL,
                    "prompt": "",
                    "keep_alive": "30m",
                    "options": {"num_ctx": 2048},
                },
            )
            client.post(
                f"{base}/api/embed",
                json={
                    "model": settings.EMBEDDING_MODEL,
                    "input": "ok",
                    "keep_alive": "30m",
                },
            )
        logger.info("Ollama modelleri GPU belleğinde ısıtıldı (%s, %s).", settings.LLM_MODEL, settings.EMBEDDING_MODEL)
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Uygulama başlangıcında gerekli klasörleri hazırlar ve Masaüstü izleyicisini başlatır."""
    settings.ensure_directories()
    threading.Thread(target=_prewarm_ollama_models, daemon=True, name="ollama-prewarm").start()
    desktop_service = get_desktop_watcher_service()
    desktop_service.start_watcher()
    logger.info(
        "%s v%s başlatıldı (Ollama: %s | LLM: %s | Embedding: %s)",
        settings.APP_NAME,
        settings.APP_VERSION,
        settings.OLLAMA_BASE_URL,
        settings.LLM_MODEL,
        settings.EMBEDDING_MODEL,
    )
    try:
        yield
    finally:
        desktop_service.stop_watcher()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Yerel Ollama + ChromaDB tabanlı, modüler ve genişletilebilir "
        "Kişisel RAG Asistanı Backend API (Faz 1)."
    ),
    lifespan=lifespan,
)

# Tüm origin'lere açık CORS yapılandırması (Next.js frontend ve ilerideki istemciler için)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_PREFIX)
app.include_router(planner_router, prefix=settings.API_PREFIX)


@app.get("/", tags=["Root"])
async def root() -> dict[str, str]:
    """API kök bilgilendirme endpoint'i."""
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/docs",
        "health": f"{settings.API_PREFIX}/health",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=True,
    )
