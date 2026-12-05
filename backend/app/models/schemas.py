"""API istek/yanıt ve metadata modelleri."""

from typing import Literal

from pydantic import BaseModel, Field


class SourceMetadata(BaseModel):
    """Her doküman parçası (chunk) için standart kaynak metadata şeması."""

    source_type: str = Field(..., description="Veri kaynağı türü (örn: local_file, gmail, gdrive)")
    category: str = Field(default="genel", description="İçerik kategorisi")
    filename: str = Field(..., description="Kaynak dosya veya belge adı")
    upload_date: str = Field(..., description="ISO-8601 UTC yüklenme tarihi")
    content_hash: str = Field(..., description="İçeriğin SHA-256 özeti")
    page: int | None = Field(default=None, description="Varsa sayfa numarası (PDF vb.)")
    chunk_index: int | None = Field(default=None, description="Belge içindeki parça sırası")


class ChatHistoryItem(BaseModel):
    """Önceki sohbet mesajı (çok turlu doğal sohbet bağlamı için)."""

    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class ChatRequest(BaseModel):
    """RAG sohbet sorgusu isteği."""

    query: str = Field(..., min_length=1, description="Kullanıcının doğal dil sorusu")
    source_type: str | None = Field(
        default=None,
        description="Opsiyonel kaynak türü filtresi (örn: local_file)",
    )
    category: str | None = Field(
        default=None,
        description="Opsiyonel kategori filtresi (örn: genel, is, egitim)",
    )
    history: list[ChatHistoryItem] = Field(
        default_factory=list,
        description="Son sohbet geçmişi (en fazla 10 mesaj)",
    )


class ChatResponse(BaseModel):
    """Kaynakçalı RAG sohbet yanıtı."""

    answer: str = Field(..., description="LLM tarafından üretilen Türkçe yanıt")
    sources: list[SourceMetadata] = Field(
        default_factory=list,
        description="Yanıt üretilirken kullanılan kaynakların metadata listesi",
    )
    retrieved_chunks: int = Field(
        default=0,
        description="Vektör veritabanından çekilen parça sayısı",
    )
    filters_applied: dict[str, str] = Field(
        default_factory=dict,
        description="Sorguda uygulanan metadata filtreleri",
    )
    planner_updated: bool = Field(
        default=False,
        description="Mesaj yapılacaklar listesini değiştirdiyse True",
    )
    kind: str = Field(default="rag", description="Yanıt türü: rag, planner veya weather")


class UploadResponse(BaseModel):
    """Dosya yükleme ve indeksleme yanıtı."""

    status: Literal["indexed", "duplicate"]
    message: str
    filename: str
    category: str
    source_type: str
    content_hash: str
    chunks_added: int
    upload_date: str


class SourceSummary(BaseModel):
    """Veritabanında indekslenmiş benzersiz bir kaynağın özeti."""

    source_type: str
    category: str
    filename: str
    upload_date: str
    content_hash: str
    chunk_count: int


class SourcesResponse(BaseModel):
    """İndekslenmiş tüm kaynakların özet listesi."""

    total_sources: int
    total_chunks: int
    categories: list[str]
    source_types: list[str]
    sources: list[SourceSummary]


class SourceCategoryUpdateRequest(BaseModel):
    """Mevcut bir kaynağın kategori bilgisini güncelleme isteği."""

    category: str = Field(..., min_length=1, max_length=60, description="Yeni kategori adı")


class SourceCategoryUpdateResponse(BaseModel):
    """Kaynak kategori güncelleme sonucu."""

    content_hash: str
    category: str
    updated_chunks: int
    message: str


class SourceDeleteResponse(BaseModel):
    """Tekil kaynak silme sonucu."""

    content_hash: str
    deleted_chunks: int
    message: str


class DesktopStatusResponse(BaseModel):
    """Masaüstü ve izlenen yerel klasörler durumu."""

    folders: list[str]
    existing_folders: list[str]
    auto_watch: bool
    watcher_running: bool
    recursive: bool
    category: str
    redact_pii: bool
    supported_extensions: list[str]
    last_sync_at: str | None = None
    last_indexed_file: str | None = None
    last_error: str | None = None


class DesktopConfigUpdateRequest(BaseModel):
    """Masaüstü izleyici yapılandırma güncelleme isteği."""

    folders: list[str] | None = None
    auto_watch: bool | None = None
    recursive: bool | None = None
    category: str | None = None
    redact_pii: bool | None = None


class DesktopSyncRequest(BaseModel):
    """Masaüstü manuel tarama isteği."""

    category: str | None = None
    redact_pii: bool | None = None


class DesktopSyncResponse(BaseModel):
    """Masaüstü tarama ve indeksleme sonucu."""

    status: Literal["synced", "no_new_files"]
    message: str
    category: str
    source_type: str = "desktop"
    scanned_count: int
    indexed_count: int
    duplicate_count: int
    skipped_count: int
    redacted_items_count: int = 0
    chunks_added: int


class StoredChatMessage(BaseModel):
    """Diskte saklanan tekil sohbet mesajı."""

    id: str
    role: Literal["user", "assistant"]
    content: str
    sources: list[SourceMetadata] | None = None
    retrievedChunks: int | None = None
    filtersApplied: dict[str, str] | None = None
    createdAt: str
    isError: bool | None = None


class StoredChatSession(BaseModel):
    """Diskte saklanan sohbet oturumu."""

    id: str
    title: str
    category: str | None = None
    messages: list[StoredChatMessage] = Field(default_factory=list)
    updatedAt: str


class ChatRenameRequest(BaseModel):
    """Sohbet başlığı yeniden adlandırma isteği."""

    title: str = Field(..., min_length=1, max_length=80)


class OllamaHealthStatus(BaseModel):
    """Yerel Ollama servisinin ve gerekli modellerin sağlık durumu."""

    connected: bool
    base_url: str
    available_models: list[str] = Field(default_factory=list)
    llm_model: str
    llm_model_ready: bool
    embedding_model: str
    embedding_model_ready: bool
    error: str | None = None


class HealthResponse(BaseModel):
    """Sistemin genel sağlık yanıtı."""

    status: Literal["ok", "degraded"]
    app: str
    version: str
    ollama: OllamaHealthStatus
    vector_store_ready: bool
    indexed_chunks: int


class OutlookStatusResponse(BaseModel):
    """Outlook (Microsoft Graph) bağlantı ve hesap durumu."""

    connected: bool
    auth_in_progress: bool
    client_id: str
    client_id_configured: bool
    account_username: str | None = None
    account_name: str | None = None
    error: str | None = None


class OutlookAuthStartRequest(BaseModel):
    """Outlook Device Code kimlik doğrulaması başlatma isteği."""

    client_id: str | None = Field(
        default=None,
        description="Opsiyonel Microsoft Entra / Azure App Client ID",
    )


class OutlookAuthStartResponse(BaseModel):
    """Outlook Device Code Flow yanıtı."""

    status: Literal["pending", "already_connected"]
    user_code: str | None = None
    verification_uri: str | None = None
    expires_in: int | None = None
    interval: int | None = None
    message: str
    client_id: str


class OutlookSyncRequest(BaseModel):
    """Outlook e-posta senkronizasyon isteği."""

    limit: int = Field(default=25, ge=1, le=200, description="Çekilecek son e-posta sayısı")
    category: str = Field(default="iş", description="İndekslenecek e-postalar için kategori")
    query: str | None = Field(
        default=None,
        max_length=200,
        description="Opsiyonel Microsoft Graph arama filtresi (örn: Atlas Üniversitesi)",
    )


class OutlookSyncResponse(BaseModel):
    """Outlook e-posta senkronizasyon ve indeksleme sonucu."""

    status: Literal["synced", "no_new_emails"]
    message: str
    category: str
    source_type: str = "outlook"
    fetched_count: int
    indexed_count: int
    duplicate_count: int
    chunks_added: int


class GoogleStatusResponse(BaseModel):
    """Google (Gmail & Google Drive) OAuth bağlantı ve salt-okunur yetki durumu."""

    connected: bool
    credentials_configured: bool
    auth_in_progress: bool
    gmail_authorized: bool = False
    drive_authorized: bool = False
    granted_scopes: list[str] = Field(default_factory=list)
    account_email: str | None = None
    account_name: str | None = None
    token_storage_path: str = "./data/google/token.json"
    error: str | None = None


class GoogleAuthStartRequest(BaseModel):
    """Google salt-okunur OAuth 2.0 + PKCE yetkilendirme başlatma isteği."""

    include_gmail: bool = Field(
        default=True,
        description="Salt-okunur Gmail (gmail.readonly) iznini dahil et",
    )
    include_drive: bool = Field(
        default=True,
        description="Salt-okunur Google Drive (drive.readonly) iznini dahil et",
    )


class GoogleAuthStartResponse(BaseModel):
    """Google OAuth 2.0 başlatma yanıtı."""

    status: Literal["pending", "already_connected"]
    auth_url: str | None = None
    requested_scopes: list[str] = Field(default_factory=list)
    message: str


class GoogleDisconnectRequest(BaseModel):
    """Google bağlantısını kesme, token iptali ve isteğe bağlı yerel veri temizleme isteği."""

    revoke_remote: bool = Field(
        default=True,
        description="Google OAuth sunucusundan erişim/yenileme token'ını uzaktan iptal et",
    )
    purge_gmail_data: bool = Field(
        default=False,
        description="ChromaDB'de indekslenmiş tüm Gmail parçalarını kalıcı olarak sil",
    )
    purge_drive_data: bool = Field(
        default=False,
        description="ChromaDB'de indekslenmiş tüm Google Drive parçalarını kalıcı olarak sil",
    )


class GoogleDisconnectResponse(BaseModel):
    """Google bağlantı kesme ve gizlilik temizleme sonucu."""

    status: Literal["disconnected"] = "disconnected"
    revoked_remote: bool
    local_token_deleted: bool
    purged_chunks: int = 0
    message: str


class GmailSyncRequest(BaseModel):
    """Gizlilik filtreli Gmail e-posta senkronizasyon isteği."""

    limit: int = Field(default=25, ge=1, le=300, description="Çekilecek son e-posta sayısı")
    category: str = Field(default="kişisel", description="İndekslenecek e-postalar için kategori")
    query: str | None = Field(
        default=None,
        max_length=200,
        description="Opsiyonel Gmail arama filtresi (örn: label:INBOX veya from:hocam@uni.edu)",
    )
    exclude_promotions: bool = Field(
        default=True,
        description="Tanıtım ve sosyal bildirim sekmelerini dışarıda bırak",
    )
    exclude_security_emails: bool = Field(
        default=True,
        description="OTP, 2FA, doğrulama kodu ve şifre sıfırlama e-postalarını indeksleme",
    )
    redact_pii: bool = Field(
        default=True,
        description="TCKN, IBAN, kredi kartı, API anahtarı ve açık parolaları otomatik maskele",
    )


class GmailSyncResponse(BaseModel):
    """Gmail e-posta senkronizasyon ve indeksleme sonucu."""

    status: Literal["synced", "no_new_emails"]
    message: str
    category: str
    source_type: str = "gmail"
    fetched_count: int
    indexed_count: int
    duplicate_count: int
    skipped_security_count: int = 0
    redacted_items_count: int = 0
    chunks_added: int


class GoogleDriveSyncRequest(BaseModel):
    """Gizlilik filtreli Google Drive belge senkronizasyon isteği."""

    limit: int = Field(default=20, ge=1, le=500, description="Çekilecek son belge sayısı")
    category: str = Field(default="iş", description="İndekslenecek belgeler için kategori")
    query: str | None = Field(
        default=None,
        max_length=200,
        description="Opsiyonel dosya adı arama filtresi (örn: Ders Notları veya Rapor)",
    )
    only_owned: bool = Field(
        default=True,
        description="Yalnızca bana ait dosyaları senkronize et (paylaşılan dosyaları hariç tut)",
    )
    redact_pii: bool = Field(
        default=True,
        description="TCKN, IBAN, kredi kartı, API anahtarı ve açık parolaları otomatik maskele",
    )


class GoogleDriveSyncResponse(BaseModel):
    """Google Drive belge senkronizasyon ve indeksleme sonucu."""

    status: Literal["synced", "no_new_files"]
    message: str
    category: str
    source_type: str = "google_drive"
    fetched_count: int
    indexed_count: int
    duplicate_count: int
    skipped_unsupported_count: int = 0
    skipped_oversized_count: int = 0
    redacted_items_count: int = 0
    chunks_added: int
