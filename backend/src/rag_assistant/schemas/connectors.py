"""Dis veri kaynagi baglayicilari (Outlook, Google, Gmail, Drive, Desktop) semalari."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class OutlookStatusResponse(BaseModel):
    connected: bool
    auth_in_progress: bool
    client_id: str
    client_id_configured: bool
    account_username: str | None = None
    account_name: str | None = None
    error: str | None = None


class OutlookAuthStartRequest(BaseModel):
    client_id: str | None = Field(default=None, description="Opsiyonel Microsoft Entra Client ID")


class OutlookAuthStartResponse(BaseModel):
    status: Literal["pending", "already_connected"]
    user_code: str | None = None
    verification_uri: str | None = None
    expires_in: int | None = None
    interval: int | None = None
    message: str
    client_id: str


class OutlookSyncRequest(BaseModel):
    limit: int | None = Field(
        default=None,
        ge=0,
        description="Çekilecek en fazla e-posta sayısı (0 veya boş = sınırsız / tümü)",
    )
    category: str = Field(default="iş")
    query: str | None = Field(default=None, max_length=200)
    redact_pii: bool = Field(default=True, description="Hassas verileri otomatik maskele")


class OutlookSyncResponse(BaseModel):
    status: Literal["synced", "no_new_emails"]
    message: str
    category: str
    source_type: str = "outlook"
    fetched_count: int
    indexed_count: int
    duplicate_count: int
    redacted_items_count: int = 0
    chunks_added: int


class GoogleStatusResponse(BaseModel):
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
    include_gmail: bool = True
    include_drive: bool = True


class GoogleAuthStartResponse(BaseModel):
    status: Literal["pending", "already_connected"]
    auth_url: str | None = None
    requested_scopes: list[str] = Field(default_factory=list)
    message: str


class GoogleDisconnectRequest(BaseModel):
    revoke_remote: bool = True
    purge_gmail_data: bool = False
    purge_drive_data: bool = False


class GoogleDisconnectResponse(BaseModel):
    status: Literal["disconnected"] = "disconnected"
    revoked_remote: bool
    local_token_deleted: bool
    purged_chunks: int = 0
    message: str


class GmailSyncRequest(BaseModel):
    limit: int | None = Field(
        default=None,
        ge=0,
        description="Çekilecek en fazla e-posta sayısı (0 veya boş = sınırsız / tümü)",
    )
    category: str = Field(default="kişisel")
    query: str | None = Field(default=None, max_length=200)
    exclude_promotions: bool = Field(default=False)
    exclude_security_emails: bool = Field(default=False)
    redact_pii: bool = Field(default=True)


class GmailSyncResponse(BaseModel):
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
    limit: int | None = Field(
        default=None,
        ge=0,
        description="Çekilecek en fazla dosya sayısı (0 veya boş = sınırsız / tümü)",
    )
    category: str = Field(default="iş")
    query: str | None = Field(default=None, max_length=200)
    only_owned: bool = Field(default=False)
    redact_pii: bool = Field(default=True)


class GoogleDriveSyncResponse(BaseModel):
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


class DesktopStatusResponse(BaseModel):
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
    folders: list[str] | None = None
    auto_watch: bool | None = None
    recursive: bool | None = None
    category: str | None = None
    redact_pii: bool | None = None


class DesktopSyncRequest(BaseModel):
    category: str | None = None
    redact_pii: bool | None = None


class DesktopSyncResponse(BaseModel):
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


SyncJobSource = Literal["gmail", "outlook", "google_drive", "all"]
SyncJobStatus = Literal["queued", "running", "completed", "cancelled", "failed"]


class SyncJobStartRequest(BaseModel):
    source: SyncJobSource
    limit: int | None = Field(default=None, ge=0)
    category: str | None = Field(default=None, max_length=60)
    query: str | None = Field(default=None, max_length=200)
    exclude_promotions: bool = Field(default=False)
    exclude_security_emails: bool = Field(default=False)
    only_owned: bool = Field(default=False)
    redact_pii: bool = Field(default=True)


class SyncJobState(BaseModel):
    job_id: str
    source: SyncJobSource
    status: SyncJobStatus
    phase: str
    message: str
    total_discovered: int = 0
    processed: int = 0
    indexed: int = 0
    duplicates: int = 0
    skipped: int = 0
    redacted: int = 0
    chunks_added: int = 0
    current_item: str = ""
    started_at: str
    finished_at: str | None = None
    error: str | None = None
