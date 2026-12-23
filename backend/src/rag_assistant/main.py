"""FastAPI uygulama fabrikasi (create_app), yasam dongusu, CORS."""

from __future__ import annotations

import gc
import logging
import sys
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from rag_assistant.api.routers import ALL_API_ROUTERS
from rag_assistant.connectors.desktop import get_desktop_watcher_service
from rag_assistant.core.activity import search_ready
from rag_assistant.core.logging import configure_logging
from rag_assistant.core.settings import Settings, settings
from rag_assistant.services.auto_sync import AutoSyncScheduler

logger = logging.getLogger(__name__)


def _yield_cpu_to_other_programs() -> None:
    """Windows'ta süreç önceliğini bir kademe düşürür: arama sürerken fare ve pencereler takılmaz."""
    if sys.platform != "win32":
        return
    import ctypes

    below_normal = 0x4000
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), below_normal)


def _prewarm_ollama_models(app_settings: Settings) -> None:
    """Ilk soruda soguk yukleme gecikmesini onlemek icin modelleri GPU belleginde isitir."""
    if not app_settings.PREWARM_ON_STARTUP:
        return
    base = app_settings.OLLAMA_BASE_URL.rstrip("/")
    try:
        with httpx.Client(timeout=30.0) as client:
            client.post(
                f"{base}/api/generate",
                json={
                    "model": app_settings.LLM_MODEL,
                    "prompt": "",
                    "keep_alive": app_settings.LLM_KEEP_ALIVE,
                    "options": {
                        "num_ctx": app_settings.LLM_NUM_CTX,
                        **(
                            {"num_gpu": app_settings.LLM_NUM_GPU}
                            if app_settings.LLM_NUM_GPU is not None
                            else {}
                        ),
                    },
                },
            )
            client.post(
                f"{base}/api/embed",
                json={
                    "model": app_settings.EMBEDDING_MODEL,
                    "input": "ok",
                    "keep_alive": app_settings.EMBEDDING_KEEP_ALIVE_SECONDS,
                },
            )
        logger.info(
            "Ollama modelleri bellek/GPU uzerinde isitildi (%s, %s).",
            app_settings.LLM_MODEL,
            app_settings.EMBEDDING_MODEL,
        )
    except Exception as exc:
        # Ollama kapalıyken açılış sık görülür: traceback yerine kısa uyarı yeterli.
        logger.warning("Ollama ısıtma başarısız (Ollama çalışıyor mu? %s): %s", base, exc)


def _prewarm_retrieval() -> None:
    """Arama indeksini ve reranker modelini arka planda hazirlar (ilk soru beklemesin)."""
    try:
        from rag_assistant.rag.engine import get_rag_engine

        started = time.perf_counter()
        get_rag_engine().warm_up()
        gc.collect()  # model dönüşümünden kalan geçici bellek hemen bırakılsın
        logger.info("Arama hatti hazir (%.1f sn).", time.perf_counter() - started)
    except Exception:
        logger.warning("Arama hatti onceden isitilamadi.", exc_info=True)
    finally:
        search_ready.set()


def create_app(
    app_settings: Settings = settings, *, enable_background_tasks: bool = True
) -> FastAPI:
    """Test edilebilir FastAPI uygulama fabrikasi."""
    configure_logging(app_settings.LOG_LEVEL)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        app_settings.ensure_directories()
        desktop_service = get_desktop_watcher_service() if enable_background_tasks else None
        auto_sync = (
            AutoSyncScheduler(app_settings)
            if enable_background_tasks and app_settings.AUTO_SYNC_ENABLED
            else None
        )
        if enable_background_tasks:
            _yield_cpu_to_other_programs()
            threading.Thread(
                target=_prewarm_ollama_models,
                args=(app_settings,),
                daemon=True,
                name="ollama-prewarm",
            ).start()
            if app_settings.PREWARM_ON_STARTUP:
                threading.Thread(
                    target=_prewarm_retrieval, daemon=True, name="retrieval-prewarm"
                ).start()
            if desktop_service:
                desktop_service.start_watcher()
            if auto_sync:
                auto_sync.start()
        logger.info(
            "%s v%s baslatildi (Ollama: %s | LLM: %s | Embedding: %s)",
            app_settings.APP_NAME,
            app_settings.APP_VERSION,
            app_settings.OLLAMA_BASE_URL,
            app_settings.LLM_MODEL,
            app_settings.EMBEDDING_MODEL,
        )
        try:
            yield
        finally:
            if auto_sync:
                auto_sync.stop()
            if desktop_service:
                desktop_service.stop_watcher()

    application = FastAPI(
        title=app_settings.APP_NAME,
        version=app_settings.APP_VERSION,
        description=(
            "Yerel Ollama + ChromaDB tabanli, gizlilik odakli, moduler "
            "Kisisel RAG Asistani Backend API."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for router in ALL_API_ROUTERS:
        application.include_router(router, prefix=app_settings.API_PREFIX)

    @application.get("/", tags=["Root"])
    async def root() -> dict[str, str]:
        return {
            "app": app_settings.APP_NAME,
            "version": app_settings.APP_VERSION,
            "docs": "/docs",
            "health": f"{app_settings.API_PREFIX}/health",
        }

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "rag_assistant.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=True,
    )
