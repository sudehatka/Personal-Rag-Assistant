"""Application configuration managed via Pydantic Settings."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ dizini
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Merkezi uygulama ve RAG yapılandırma ayarları."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Uygulama ayarları
    APP_NAME: str = "Personal RAG Assistant API"
    APP_VERSION: str = "1.0.0"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8010
    API_PREFIX: str = "/api"
    CORS_ORIGINS: list[str] = ["*"]

    # Yerel Ollama ayarları
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    LLM_MODEL: str = "qwen2.5:3b"
    EMBEDDING_MODEL: str = "bge-m3"
    LLM_TEMPERATURE: float = 0.1

    # Dizin yolları
    DATA_DIR: Path = BACKEND_DIR / "data"
    CHROMA_DB_DIR: Path = BACKEND_DIR / "chroma_db"

    # Vektör veritabanı ve metin bölümleme (chunking) ayarları
    CHROMA_COLLECTION_NAME: str = "personal_rag_knowledge"
    CHUNK_SIZE: int = 800
    CHUNK_OVERLAP: int = 150
    RETRIEVAL_K: int = 4
    DEFAULT_CATEGORY: str = "genel"

    # Yükleme sınırlamaları
    ALLOWED_EXTENSIONS: tuple[str, ...] = (
        ".pdf",
        ".txt",
        ".md",
        ".docx",
        ".pptx",
        ".xlsx",
        ".csv",
    )
    LINKEDIN_ALLOWED_EXTENSIONS: tuple[str, ...] = (".zip", ".csv")
    LINKEDIN_DEFAULT_CATEGORY: str = "iş"
    MAX_UPLOAD_SIZE_MB: int = 50
    MAX_LINKEDIN_UPLOAD_SIZE_MB: int = 100
    DESKTOP_DEFAULT_CATEGORY: str = "genel"
    DESKTOP_MAX_FILE_MB: int = 25

    # Outlook / Microsoft Graph (MSAL Device Code Flow) ayarları
    OUTLOOK_CLIENT_ID: str = "e46a17ff-4d6e-43af-a813-a01e7edaae59"
    OUTLOOK_AUTHORITY: str = "https://login.microsoftonline.com/common"
    OUTLOOK_SCOPES: tuple[str, ...] = ("Mail.Read",)
    OUTLOOK_DEFAULT_CATEGORY: str = "iş"

    # Google (Gmail & Google Drive - Salt-Okunur OAuth 2.0 + PKCE) ayarları
    GOOGLE_CREDENTIALS_PATH: Path = BACKEND_DIR / "credentials.json"
    GOOGLE_REDIRECT_URI: str = "http://localhost:8010/api/connectors/google/auth/callback"
    GOOGLE_GMAIL_SCOPE: str = "https://www.googleapis.com/auth/gmail.readonly"
    GOOGLE_DRIVE_SCOPE: str = "https://www.googleapis.com/auth/drive.readonly"
    GMAIL_DEFAULT_CATEGORY: str = "kişisel"
    GOOGLE_DRIVE_DEFAULT_CATEGORY: str = "iş"
    GOOGLE_DRIVE_MAX_FILE_MB: int = 20

    @property
    def linkedin_data_dir(self) -> Path:
        """LinkedIn arşivlerinin saklandığı ./data/linkedin klasörü."""
        return self.DATA_DIR / "linkedin"

    @property
    def outlook_data_dir(self) -> Path:
        """Outlook token önbelleği ve ayarlarının saklandığı ./data/outlook klasörü."""
        return self.DATA_DIR / "outlook"

    @property
    def outlook_token_cache_path(self) -> Path:
        """Yerel MSAL token önbelleği dosya yolu."""
        return self.outlook_data_dir / "token_cache.bin"

    @property
    def outlook_config_path(self) -> Path:
        """Kullanıcı tarafından güncellenebilen Outlook yapılandırma dosyası."""
        return self.outlook_data_dir / "config.json"

    @property
    def planner_data_dir(self) -> Path:
        """Yapılacaklar listesi ve planlayıcı ayarlarının saklandığı ./data/planner klasörü."""
        return self.DATA_DIR / "planner"

    @property
    def desktop_data_dir(self) -> Path:
        """Masaüstü/klasör izleyici ayarlarının saklandığı ./data/desktop klasörü."""
        return self.DATA_DIR / "desktop"

    @property
    def desktop_config_path(self) -> Path:
        """Klasör izleyici yapılandırma dosyası."""
        return self.desktop_data_dir / "config.json"

    @property
    def chats_storage_path(self) -> Path:
        """Sohbet geçmişinin yerel diskte saklandığı ./data/chats.json dosya yolu."""
        return self.DATA_DIR / "chats.json"

    @property
    def google_data_dir(self) -> Path:
        """Google OAuth token'ının saklandığı ./data/google klasörü."""
        return self.DATA_DIR / "google"

    @property
    def google_token_path(self) -> Path:
        """Yerel Google OAuth token.json dosya yolu."""
        return self.google_data_dir / "token.json"

    def ensure_directories(self) -> None:
        """Gerekli veri ve veritabanı klasörlerinin mevcut olmasını sağlar."""
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.linkedin_data_dir.mkdir(parents=True, exist_ok=True)
        self.outlook_data_dir.mkdir(parents=True, exist_ok=True)
        self.google_data_dir.mkdir(parents=True, exist_ok=True)
        self.planner_data_dir.mkdir(parents=True, exist_ok=True)
        self.desktop_data_dir.mkdir(parents=True, exist_ok=True)
        self.CHROMA_DB_DIR.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Önbelleklenmiş Settings örneğini döner."""
    instance = Settings()
    instance.ensure_directories()
    return instance


settings = get_settings()
