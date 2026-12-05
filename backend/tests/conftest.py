"""Ortak pytest fixture'lari."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rag_assistant.core.settings import Settings
from rag_assistant.main import create_app


@pytest.fixture()
def temp_settings(tmp_path: Path) -> Settings:
    """Her test icin izole gecici veri ve ChromaDB klasorleri olusturur."""
    cfg = Settings(
        DATA_DIR=tmp_path / "data",
        CHROMA_DB_DIR=tmp_path / "chroma_db",
        PREWARM_ON_STARTUP=False,
    )
    cfg.ensure_directories()
    return cfg


@pytest.fixture()
def api_client() -> TestClient:
    """Arka plan gorevleri kapali temiz FastAPI TestClient doner."""
    app = create_app(enable_background_tasks=False)
    return TestClient(app)
