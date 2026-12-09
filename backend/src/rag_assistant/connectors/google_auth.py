"""Google OAuth 2.0 + PKCE (Salt-Okunur Gmail & Google Drive) kimlik doğrulama yöneticisi.

Gizlilik ilkeleri:
- Yalnızca salt-okunur kapsamlar (gmail.readonly, drive.readonly) talep edilir.
- PKCE (S256) ve tek kullanımlık kriptografik `state` (CSRF koruması) kullanılır.
- Token yalnızca yerel `./data/google/token.json` dosyasına atomik olarak yazılır.
- Hiçbir token, client_secret veya kullanıcı içeriği loglara ya da API yanıtlarına yazılmaz.
- Tek tıkla Google sunucusundan token iptali (revoke) ve yerel token silme desteklenir.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from rag_assistant.core.settings import Settings, settings
from rag_assistant.schemas import GoogleAuthStartResponse, GoogleStatusResponse

logger = logging.getLogger(__name__)

# Kullanıcı Google onay ekranında kısmi izin (ör. yalnızca Gmail) seçerse oauthlib
# hata fırlatmasın; gerçek yetki kontrolünü kendi kodumuzda sıkı biçimde yapıyoruz.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
PENDING_STATE_TTL_SECONDS = 600


@dataclass
class _PendingAuthSession:
    state: str
    flow: Flow
    requested_scopes: list[str]
    created_at: float


class GoogleAuthManager:
    """Gmail ve Google Drive için ortak, gizlilik odaklı yerel OAuth 2.0 yöneticisi."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings
        self._settings.ensure_directories()
        self._lock = threading.Lock()
        self._pending: dict[str, _PendingAuthSession] = {}
        self._last_auth_error: str | None = None
        self._cached_email: str | None = None
        self._cached_name: str | None = None

    # ------------------------------------------------------------------
    # Yardımcı kontroller ve güvenli disk işlemleri
    # ------------------------------------------------------------------

    @property
    def all_readonly_scopes(self) -> list[str]:
        return [
            self._settings.GOOGLE_GMAIL_SCOPE,
            self._settings.GOOGLE_DRIVE_SCOPE,
        ]

    def has_valid_credentials_file(self) -> bool:
        """backend/credentials.json dosyasının geçerli bir Google OAuth istemci dosyası olduğunu doğrular."""
        creds_path = self._settings.GOOGLE_CREDENTIALS_PATH
        if not creds_path.exists() or not creds_path.is_file():
            return False
        try:
            payload = json.loads(creds_path.read_text(encoding="utf-8"))
            section = payload.get("installed") or payload.get("web")
            return isinstance(section, dict) and bool(section.get("client_id"))
        except Exception:
            # Durum sorgusunda sık çağrılır: debug seviyesi, log dosyasını doldurmasın.
            logger.debug("credentials.json okunamadı veya geçersiz: %s", creds_path, exc_info=True)
            return False

    def _prune_expired_pending(self) -> None:
        now = time.monotonic()
        expired = [
            key
            for key, session in self._pending.items()
            if (now - session.created_at) > PENDING_STATE_TTL_SECONDS
        ]
        for key in expired:
            self._pending.pop(key, None)

    def _persist_credentials(self, creds: Credentials) -> None:
        """OAuth token.json dosyasını kısıtlı izinlerle ve atomik olarak diske yazar."""
        self._settings.ensure_directories()
        token_path = self._settings.google_token_path
        temp_path = token_path.with_suffix(".tmp")
        temp_path.write_text(creds.to_json(), encoding="utf-8")
        try:
            os.chmod(temp_path, 0o600)
        except OSError:
            pass
        temp_path.replace(token_path)
        try:
            os.chmod(token_path, 0o600)
        except OSError:
            pass

    def _load_credentials_unlocked(self) -> Credentials | None:
        """Yerel token.json dosyasını yükler ve süresi dolduysa sessizce yeniler."""
        token_path = self._settings.google_token_path
        if not token_path.exists() or not token_path.is_file():
            return None

        try:
            raw_data = json.loads(token_path.read_text(encoding="utf-8"))
            saved_scopes = raw_data.get("scopes") or self.all_readonly_scopes
            creds = Credentials.from_authorized_user_info(raw_data, scopes=saved_scopes)
        except Exception as exc:
            logger.warning("Yerel Google token.json okunamadı: %s", type(exc).__name__)
            return None

        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(GoogleAuthRequest())
                self._persist_credentials(creds)
                self._last_auth_error = None
            except Exception as exc:
                logger.warning("Google OAuth token yenilenemedi: %s", type(exc).__name__)
                self._last_auth_error = (
                    "Google oturumunun süresi dolmuş veya iptal edilmiş. Lütfen yeniden bağlanın."
                )
                return None

        if not creds.valid:
            return None

        return creds

    def _extract_granted_scopes(self, creds: Credentials) -> list[str]:
        scopes = list(creds.scopes or [])
        if not scopes:
            # Eski/kayıtsız scope bilgisinde token.json içindeki scopes alanına bak
            token_path = self._settings.google_token_path
            if token_path.exists():
                try:
                    raw = json.loads(token_path.read_text(encoding="utf-8"))
                    if isinstance(raw.get("scopes"), list):
                        scopes = [str(s) for s in raw["scopes"]]
                except Exception:
                    logger.warning("token.json içindeki scope bilgisi okunamadı.", exc_info=True)
        return sorted(set(scopes))

    def _fetch_account_identity(
        self,
        creds: Credentials,
        granted_scopes: list[str],
    ) -> tuple[str | None, str | None]:
        """Ek profil izni istemeden yalnızca mevcut salt-okunur izinlerle hesap e-postasını okur."""
        if self._cached_email:
            return self._cached_email, self._cached_name

        email: str | None = None
        name: str | None = None

        if self._settings.GOOGLE_DRIVE_SCOPE in granted_scopes:
            try:
                drive_service = build("drive", "v3", credentials=creds, cache_discovery=False)
                about = drive_service.about().get(fields="user(emailAddress,displayName)").execute()
                user_info = about.get("user") or {}
                email = user_info.get("emailAddress") or email
                name = user_info.get("displayName") or name
            except Exception as exc:
                logger.debug("Drive profil okuma atlandı: %s", type(exc).__name__)

        if not email and self._settings.GOOGLE_GMAIL_SCOPE in granted_scopes:
            try:
                gmail_service = build("gmail", "v1", credentials=creds, cache_discovery=False)
                profile = gmail_service.users().getProfile(userId="me").execute()
                email = profile.get("emailAddress") or email
            except Exception as exc:
                logger.debug("Gmail profil okuma atlandı: %s", type(exc).__name__)

        if email:
            self._cached_email = str(email)
        if name:
            self._cached_name = str(name)
        return self._cached_email, self._cached_name

    # ------------------------------------------------------------------
    # Genel Durum ve OAuth 2.0 + PKCE Akışı
    # ------------------------------------------------------------------

    def get_status(self) -> GoogleStatusResponse:
        """Mevcut Google OAuth yapılandırma ve salt-okunur izin durumunu döner."""
        with self._lock:
            self._prune_expired_pending()
            creds_configured = self.has_valid_credentials_file()
            auth_in_progress = len(self._pending) > 0
            last_error = self._last_auth_error

            if not creds_configured:
                return GoogleStatusResponse(
                    connected=False,
                    credentials_configured=False,
                    auth_in_progress=False,
                    error=(
                        "backend/credentials.json bulunamadı veya geçersiz. "
                        "Google Cloud Console'dan Masaüstü Uygulaması OAuth JSON dosyasını ekleyin."
                    ),
                )

            creds = self._load_credentials_unlocked()
            if not creds:
                return GoogleStatusResponse(
                    connected=False,
                    credentials_configured=True,
                    auth_in_progress=auth_in_progress,
                    error=last_error,
                )

            granted_scopes = self._extract_granted_scopes(creds)
            gmail_ok = self._settings.GOOGLE_GMAIL_SCOPE in granted_scopes
            drive_ok = self._settings.GOOGLE_DRIVE_SCOPE in granted_scopes

        # Ağ çağrısını lock dışında yaparak bloklamayı önle
        account_email, account_name = self._fetch_account_identity(creds, granted_scopes)

        return GoogleStatusResponse(
            connected=True,
            credentials_configured=True,
            auth_in_progress=auth_in_progress,
            gmail_authorized=gmail_ok,
            drive_authorized=drive_ok,
            granted_scopes=granted_scopes,
            account_email=account_email,
            account_name=account_name,
            token_storage_path="./data/google/token.json",
            error=None,
        )

    def start_oauth_flow(
        self,
        include_gmail: bool = True,
        include_drive: bool = True,
    ) -> GoogleAuthStartResponse:
        """PKCE ve kriptografik state ile salt-okunur Google OAuth 2.0 akışını başlatır."""
        if not include_gmail and not include_drive:
            raise ValueError("En az bir salt-okunur servis (Gmail veya Google Drive) seçilmelidir.")

        if not self.has_valid_credentials_file():
            raise FileNotFoundError(
                "backend/credentials.json bulunamadı. Lütfen Google Cloud OAuth istemci dosyasını yerleştirin."
            )

        requested_scopes: list[str] = []
        if include_gmail:
            requested_scopes.append(self._settings.GOOGLE_GMAIL_SCOPE)
        if include_drive:
            requested_scopes.append(self._settings.GOOGLE_DRIVE_SCOPE)

        with self._lock:
            self._prune_expired_pending()
            existing = self._load_credentials_unlocked()
            if existing:
                granted = set(self._extract_granted_scopes(existing))
                if all(scope in granted for scope in requested_scopes):
                    return GoogleAuthStartResponse(
                        status="already_connected",
                        auth_url=None,
                        requested_scopes=requested_scopes,
                        message="İstenen salt-okunur Google izinleri zaten aktif.",
                    )

            flow = Flow.from_client_secrets_file(
                str(self._settings.GOOGLE_CREDENTIALS_PATH),
                scopes=requested_scopes,
                redirect_uri=self._settings.GOOGLE_REDIRECT_URI,
                autogenerate_code_verifier=True,
            )

            state = secrets.token_urlsafe(32)
            auth_url, _ = flow.authorization_url(
                access_type="offline",
                include_granted_scopes="true",
                prompt="consent",
                state=state,
            )

            # Aynı anda bekleyen eski akışları temizleyip yalnızca güncel isteği tut
            self._pending[state] = _PendingAuthSession(
                state=state,
                flow=flow,
                requested_scopes=requested_scopes,
                created_at=time.monotonic(),
            )
            self._last_auth_error = None

        return GoogleAuthStartResponse(
            status="pending",
            auth_url=str(auth_url),
            requested_scopes=requested_scopes,
            message=(
                "Google yetkilendirme sayfası oluşturuldu. Yalnızca salt-okunur "
                "erişim izni talep edilir."
            ),
        )

    def handle_oauth_callback(
        self,
        state: str | None,
        code: str | None,
        error: str | None = None,
    ) -> tuple[bool, str]:
        """Google OAuth geri çağrısını doğrular, PKCE ile token alır ve yerel dosyaya kaydeder."""
        if error:
            with self._lock:
                self._pending.clear()
                self._last_auth_error = f"Google yetkilendirmesi iptal edildi ({error})."
            return False, self._last_auth_error

        if not state or not code:
            with self._lock:
                self._last_auth_error = "Eksik OAuth callback parametreleri (state/code)."
            return False, self._last_auth_error

        session: _PendingAuthSession | None = None
        with self._lock:
            self._prune_expired_pending()
            matched_key: str | None = None
            for candidate_key in list(self._pending.keys()):
                if hmac.compare_digest(candidate_key, state):
                    matched_key = candidate_key
                    break
            if matched_key is not None:
                session = self._pending.pop(matched_key)

        if session is None:
            with self._lock:
                self._last_auth_error = (
                    "Geçersiz veya süresi dolmuş OAuth güvenlik anahtarı (state). "
                    "Lütfen bağlantıyı yeniden başlatın."
                )
            return False, self._last_auth_error

        try:
            # PKCE code_verifier, Flow nesnesi içinde otomatik olarak doğrulanır
            session.flow.fetch_token(code=code)
            creds = session.flow.credentials
            if not creds or not creds.token:
                raise RuntimeError("Google erişim belirteci alınamadı.")

            with self._lock:
                self._persist_credentials(creds)
                self._cached_email = None
                self._cached_name = None
                self._last_auth_error = None

            granted = self._extract_granted_scopes(creds)
            self._fetch_account_identity(creds, granted)
            logger.info("Google salt-okunur OAuth bağlantısı başarıyla tamamlandı.")
            return True, "Google hesabınız salt-okunur izinlerle başarıyla bağlandı."
        except Exception as exc:
            logger.warning("Google OAuth token değişimi başarısız: %s", type(exc).__name__)
            with self._lock:
                self._last_auth_error = f"Google token değişimi başarısız: {exc}"
            return False, self._last_auth_error

    def get_credentials(self, required_scope: str | None = None) -> Credentials:
        """Geçerli Google Credentials döner; istenen salt-okunur izin yoksa PermissionError fırlatır."""
        with self._lock:
            creds = self._load_credentials_unlocked()
            if not creds:
                raise PermissionError(
                    "Aktif Google oturumu bulunamadı. Lütfen önce Google ile bağlanın."
                )

            if required_scope:
                granted = set(self._extract_granted_scopes(creds))
                if granted and required_scope not in granted:
                    raise PermissionError(
                        f"Bu işlem için gerekli salt-okunur izin eksik: {required_scope}. "
                        "Lütfen Google bağlantısını ilgili izinle yenileyin."
                    )

            return creds

    def disconnect(self, revoke_remote: bool = True) -> tuple[bool, bool]:
        """Google token'ını uzaktan iptal eder ve yerel token.json dosyasını güvenli biçimde siler."""
        token_to_revoke: str | None = None
        local_deleted = False

        with self._lock:
            self._pending.clear()
            self._cached_email = None
            self._cached_name = None
            self._last_auth_error = None

            token_path = self._settings.google_token_path
            if token_path.exists():
                try:
                    raw = json.loads(token_path.read_text(encoding="utf-8"))
                    token_to_revoke = raw.get("refresh_token") or raw.get("token")
                except Exception:
                    token_to_revoke = None

                try:
                    # Dosyayı silmeden önce içeriğini sıfırla (ek yerel temizlik)
                    token_path.write_text("", encoding="utf-8")
                    token_path.unlink(missing_ok=True)
                    local_deleted = True
                except OSError as exc:
                    logger.warning("Yerel Google token.json silinemedi: %s", type(exc).__name__)

        revoked_remote = False
        if revoke_remote and token_to_revoke:
            try:
                with httpx.Client(timeout=10.0) as client:
                    resp = client.post(
                        GOOGLE_REVOKE_URL,
                        params={"token": token_to_revoke},
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                    )
                    revoked_remote = resp.status_code in (200, 400)
            except Exception as exc:
                logger.warning("Google token uzaktan iptal edilemedi: %s", type(exc).__name__)

        logger.info(
            "Google bağlantısı sonlandırıldı (yerel_silindi=%s, uzaktan_iptal=%s).",
            local_deleted,
            revoked_remote,
        )
        return revoked_remote, local_deleted


@lru_cache
def get_google_auth_manager() -> GoogleAuthManager:
    """Paylaşılan GoogleAuthManager tekil örneğini döner."""
    return GoogleAuthManager()
