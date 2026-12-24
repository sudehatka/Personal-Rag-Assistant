"""Merkezi yapılandırma: YAML (configs/*.yaml) + .env + ortam değişkenleri.

Öncelik sırası (en yüksekten en düşüğe):
1. İşletim sistemi ortam değişkenleri (OS env)
2. backend/.env dosyası
3. backend/configs/{rag,llm}.yaml dosyaları
4. Sınıf varsayılanları
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# backend/ dizini: backend/src/rag_assistant/core/settings.py -> parents[3]
BACKEND_DIR = Path(__file__).resolve().parents[3]
CONFIGS_DIR = BACKEND_DIR / "configs"


def load_yaml_config(filename: str) -> dict[str, Any]:
    """configs/ altındaki YAML dosyasını güvenle yükler."""
    path = CONFIGS_DIR / filename
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        # Bozuk YAML sessizce varsayılanlara dönerse kullanıcı ayarının neden işlemediğini anlayamaz.
        logger.warning(
            "Yapılandırma dosyası okunamadı, varsayılanlar kullanılıyor: %s", path, exc_info=True
        )
        return {}


_RAG_YAML = load_yaml_config("rag.yaml")
_LLM_YAML = load_yaml_config("llm.yaml")


class Settings(BaseSettings):
    """Merkezi uygulama, LLM, RAG ve connector yapılandırması."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Uygulama ayarları
    APP_NAME: str = "Personal RAG Assistant API"
    APP_VERSION: str = "2.0.0"
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8010
    API_PREFIX: str = "/api"
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3010",
            "http://127.0.0.1:3010",
        ]
    )

    # Yerel Ollama ayarları (configs/llm.yaml varsayılanları)
    OLLAMA_BASE_URL: str = str(_LLM_YAML.get("ollama_base_url", "http://localhost:11434"))
    LLM_MODEL: str = str(_LLM_YAML.get("llm_model", "qwen2.5:7b"))
    EMBEDDING_MODEL: str = str(_LLM_YAML.get("embedding_model", "bge-m3"))
    LLM_TEMPERATURE: float = float(_LLM_YAML.get("temperature", 0.3))
    LLM_NUM_CTX: int = int(_LLM_YAML.get("num_ctx", 2048))
    # Ekran kartına yüklenecek katman sayısı; boşsa Ollama kendisi seçer
    LLM_NUM_GPU: int | None = None
    LLM_KEEP_ALIVE: str = str(_LLM_YAML.get("keep_alive", "30m"))
    EMBEDDING_KEEP_ALIVE_SECONDS: int = int(_LLM_YAML.get("embedding_keep_alive_seconds", 1800))
    # Bağlı hesaplar için periyodik arka plan senkronu (yalnızca yeni öğeler indekslenir)
    AUTO_SYNC_ENABLED: bool = True
    AUTO_SYNC_INTERVAL_MINUTES: int = 30
    AUTO_SYNC_INITIAL_DELAY_SECONDS: int = 60

    PREWARM_ON_STARTUP: bool = bool(_LLM_YAML.get("prewarm_on_startup", True))

    # Dizin yolları
    DATA_DIR: Path = BACKEND_DIR / "data"
    CHROMA_DB_DIR: Path = BACKEND_DIR / "chroma_db"
    CONFIGS_DIR: Path = CONFIGS_DIR

    # Vektör veritabanı ve RAG ayarları (configs/rag.yaml varsayılanları)
    CHROMA_COLLECTION_NAME: str = str(_RAG_YAML.get("collection_name", "personal_rag_knowledge"))
    CHUNK_SIZE: int = int(_RAG_YAML.get("chunk_size", 800))
    CHUNK_OVERLAP: int = int(_RAG_YAML.get("chunk_overlap", 150))
    RETRIEVAL_K: int = int(_RAG_YAML.get("retrieval_k", 4))
    GENERAL_RETRIEVAL_K: int = int(_RAG_YAML.get("general_retrieval_k", 2))
    DOC_HINT_RETRIEVAL_K: int = int(_RAG_YAML.get("doc_hint_retrieval_k", 3))
    DEFAULT_MAX_DISTANCE: float = float(_RAG_YAML.get("default_max_distance", 0.86))
    BROAD_MAX_DISTANCE: float = float(_RAG_YAML.get("broad_max_distance", 1.08))
    # "advanced": mixed retrieval + fusion + rerank · "naive": yalnızca vektör araması
    RAG_MODE: str = str(_RAG_YAML.get("rag_mode", "advanced"))
    RERANK_ENABLED: bool = bool(_RAG_YAML.get("rerank_enabled", True))
    RERANK_MODEL: str = str(_RAG_YAML.get("rerank_model", "BAAI/bge-reranker-v2-m3"))
    RERANK_CANDIDATES: int = int(_RAG_YAML.get("rerank_candidates", 16))
    RERANK_MAX_TOKENS: int = int(_RAG_YAML.get("rerank_max_tokens", 256))
    RERANK_MIN_SCORE: float = float(_RAG_YAML.get("rerank_min_score", 0.02))
    MAX_CONTEXT_CHARS_PER_CHUNK: int = int(_RAG_YAML.get("max_context_chars_per_chunk", 700))
    HISTORY_MAX_MESSAGES: int = int(_RAG_YAML.get("history_max_messages", 6))
    DEFAULT_CATEGORY: str = str(_RAG_YAML.get("default_category", "genel"))

    # Yükleme sınırlamaları
    ALLOWED_EXTENSIONS: tuple[str, ...] = tuple(
        _RAG_YAML.get(
            "allowed_extensions",
            (".pdf", ".txt", ".md", ".docx", ".pptx", ".xlsx", ".csv"),
        )
    )
    LINKEDIN_ALLOWED_EXTENSIONS: tuple[str, ...] = tuple(
        _RAG_YAML.get("linkedin_allowed_extensions", (".zip", ".csv"))
    )
    LINKEDIN_DEFAULT_CATEGORY: str = "iş"
    MAX_UPLOAD_SIZE_MB: int = int(_RAG_YAML.get("max_upload_size_mb", 50))
    MAX_LINKEDIN_UPLOAD_SIZE_MB: int = int(_RAG_YAML.get("max_linkedin_upload_size_mb", 100))
    DESKTOP_DEFAULT_CATEGORY: str = "genel"
    DESKTOP_MAX_FILE_MB: int = int(_RAG_YAML.get("desktop_max_file_mb", 25))

    # Outlook / Microsoft Graph (MSAL Device Code Flow) ayarları
    OUTLOOK_CLIENT_ID: str = "e46a17ff-4d6e-43af-a813-a01e7edaae59"
    OUTLOOK_AUTHORITY: str = "https://login.microsoftonline.com/common"
    OUTLOOK_SCOPES: tuple[str, ...] = ("Mail.Read",)
    OUTLOOK_DEFAULT_CATEGORY: str = "iş"
    # Gereksiz (Junk) ve Silinmiş Öğeler klasörleri indekslenmez (Gmail'de spam/çöp gibi)
    OUTLOOK_EXCLUDE_JUNK_AND_DELETED: bool = True
    # E-posta eklerini (PDF, DOCX, PPTX, XLSX, TXT, MD, CSV) RAM'de okuyup e-postayla birlikte indeksle
    OUTLOOK_INDEX_ATTACHMENTS: bool = True
    OUTLOOK_ATTACHMENT_MAX_MB: int = 10

    # Google (Gmail & Google Drive - Salt-Okunur OAuth 2.0 + PKCE) ayarları
    GOOGLE_CREDENTIALS_PATH: Path = BACKEND_DIR / "credentials.json"
    GOOGLE_REDIRECT_URI: str = "http://localhost:8010/api/connectors/google/auth/callback"
    GOOGLE_GMAIL_SCOPE: str = "https://www.googleapis.com/auth/gmail.readonly"
    GOOGLE_DRIVE_SCOPE: str = "https://www.googleapis.com/auth/drive.readonly"
    GMAIL_DEFAULT_CATEGORY: str = "kişisel"
    # E-posta eklerini (PDF, DOCX, PPTX, XLSX, TXT, MD, CSV) RAM'de okuyup e-postayla birlikte indeksle
    GMAIL_INDEX_ATTACHMENTS: bool = True
    GMAIL_ATTACHMENT_MAX_MB: int = 10
    GOOGLE_DRIVE_DEFAULT_CATEGORY: str = "iş"
    GOOGLE_DRIVE_MAX_FILE_MB: int = int(_RAG_YAML.get("google_drive_max_file_mb", 20))

    @property
    def linkedin_data_dir(self) -> Path:
        return self.DATA_DIR / "linkedin"

    @property
    def outlook_data_dir(self) -> Path:
        return self.DATA_DIR / "outlook"

    @property
    def outlook_token_cache_path(self) -> Path:
        return self.outlook_data_dir / "token_cache.bin"

    @property
    def outlook_config_path(self) -> Path:
        return self.outlook_data_dir / "config.json"

    @property
    def planner_data_dir(self) -> Path:
        return self.DATA_DIR / "planner"

    @property
    def desktop_data_dir(self) -> Path:
        return self.DATA_DIR / "desktop"

    @property
    def desktop_config_path(self) -> Path:
        return self.desktop_data_dir / "config.json"

    @property
    def chats_storage_path(self) -> Path:
        return self.DATA_DIR / "chats.json"

    @property
    def feedback_path(self) -> Path:
        return self.DATA_DIR / "feedback.jsonl"

    @property
    def google_data_dir(self) -> Path:
        return self.DATA_DIR / "google"

    @property
    def google_token_path(self) -> Path:
        return self.google_data_dir / "token.json"

    def ensure_directories(self) -> None:
        """Gerekli veri ve veritabanı klasörlerinin mevcut olmasını sağlar."""
        for folder in (
            self.DATA_DIR,
            self.linkedin_data_dir,
            self.outlook_data_dir,
            self.google_data_dir,
            self.planner_data_dir,
            self.desktop_data_dir,
            self.CHROMA_DB_DIR,
        ):
            folder.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Önbelleklenmiş Settings örneğini döner."""
    instance = Settings()
    instance.ensure_directories()
    return instance


settings = get_settings()
