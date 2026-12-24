"""Outlook oturumu: MSAL Device Code akışı ve yerel token önbelleği.

Token `data/outlook/token_cache.bin` içinde saklanır; bir kez giriş yapıldıktan sonra yeniden kod
girmek gerekmez.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

import msal

from rag_assistant.core.settings import Settings, settings
from rag_assistant.schemas import OutlookAuthStartResponse, OutlookStatusResponse

logger = logging.getLogger(__name__)


class OutlookAuthManager:
    """Microsoft oturumunu açar, durumunu bildirir ve Graph için erişim belirteci üretir."""

    def __init__(self, app_settings: Settings = settings) -> None:
        self._settings = app_settings
        self._settings.ensure_directories()
        self._lock = threading.Lock()
        self._auth_in_progress = False
        self._last_auth_error: str | None = None
        self._pending_flow: dict[str, Any] | None = None

    def get_client_id(self) -> str:
        """Client ID'yi öncelik sırasıyla ./data/outlook/config.json ve Settings'ten okur."""
        config_path = self._settings.outlook_config_path
        if config_path.exists():
            try:
                data = json.loads(config_path.read_text(encoding="utf-8"))
                saved_id = str(data.get("client_id", "")).strip()
                if saved_id:
                    return saved_id
            except Exception as exc:
                logger.warning("Outlook config.json okunamadı: %s", exc)
        return self._settings.OUTLOOK_CLIENT_ID.strip()

    def save_client_id(self, client_id: str) -> str:
        """Verilen Client ID'yi ./data/outlook/config.json içine kalıcı olarak kaydeder."""
        cleaned = client_id.strip()
        if not cleaned:
            return self.get_client_id()
        self._settings.ensure_directories()
        payload = {"client_id": cleaned}
        self._settings.outlook_config_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return cleaned

    def _load_token_cache(self) -> msal.SerializableTokenCache:
        """Yerel ./data/outlook/token_cache.bin dosyasından MSAL token önbelleğini yükler."""
        cache = msal.SerializableTokenCache()
        cache_path = self._settings.outlook_token_cache_path
        if cache_path.exists():
            try:
                cache.deserialize(cache_path.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("Outlook token önbelleği okunamadı, sıfırlanıyor: %s", exc)
        return cache

    def _persist_token_cache(self, cache: msal.SerializableTokenCache) -> None:
        """Değişiklik varsa MSAL token önbelleğini diske güvenli biçimde yazar."""
        if not cache.has_state_changed:
            return
        self._settings.ensure_directories()
        cache_path = self._settings.outlook_token_cache_path
        temp_path = cache_path.with_suffix(".tmp")
        temp_path.write_text(cache.serialize(), encoding="utf-8")
        temp_path.replace(cache_path)

    def _build_msal_app(
        self,
        client_id: str,
        cache: msal.SerializableTokenCache,
    ) -> msal.PublicClientApplication:
        return msal.PublicClientApplication(
            client_id=client_id,
            authority=self._settings.OUTLOOK_AUTHORITY,
            token_cache=cache,
        )

    def get_status(self) -> OutlookStatusResponse:
        """Mevcut Outlook kimlik doğrulama ve kayıtlı hesap durumunu döner."""
        with self._lock:
            client_id = self.get_client_id()
            auth_in_progress = self._auth_in_progress
            last_error = self._last_auth_error

            if not client_id:
                return OutlookStatusResponse(
                    connected=False,
                    auth_in_progress=False,
                    client_id="",
                    client_id_configured=False,
                    error=last_error,
                )

            cache = self._load_token_cache()
            account_username: str | None = None
            account_name: str | None = None
            connected = False

            try:
                msal_app = self._build_msal_app(client_id, cache)
                accounts = msal_app.get_accounts()
                if accounts:
                    account = accounts[0]
                    account_username = account.get("username")
                    account_name = account.get("name")
                    result = msal_app.acquire_token_silent(
                        scopes=list(self._settings.OUTLOOK_SCOPES),
                        account=account,
                    )
                    if result and "access_token" in result:
                        self._persist_token_cache(cache)
                        connected = True
                        last_error = None
            except Exception as exc:
                logger.warning("Outlook durum kontrolü uyarısı: %s", exc)
                if not last_error:
                    last_error = str(exc)

            return OutlookStatusResponse(
                connected=connected,
                auth_in_progress=auth_in_progress,
                client_id=client_id,
                client_id_configured=bool(client_id),
                account_username=account_username,
                account_name=account_name,
                error=last_error,
            )

    def start_device_flow(self, client_id: str | None = None) -> OutlookAuthStartResponse:
        """MSAL Device Code Flow başlatır ve token alımını arka plan thread'inde tamamlar."""
        resolved_client_id = (
            self.save_client_id(client_id)
            if client_id and client_id.strip()
            else self.get_client_id()
        )
        if not resolved_client_id:
            raise ValueError("Geçerli bir Outlook Client ID sağlanmalıdır.")

        # Önce mevcut önbellekte geçerli oturum var mı kontrol et
        current_status = self.get_status()
        if current_status.connected and current_status.client_id == resolved_client_id:
            return OutlookAuthStartResponse(
                status="already_connected",
                message=(
                    f"Outlook hesabı ({current_status.account_username or 'kayıtlı hesap'}) "
                    "zaten bağlı."
                ),
                client_id=resolved_client_id,
            )

        with self._lock:
            cache = self._load_token_cache()
            msal_app = self._build_msal_app(resolved_client_id, cache)
            flow = msal_app.initiate_device_flow(scopes=list(self._settings.OUTLOOK_SCOPES))
            if "user_code" not in flow:
                err_desc = flow.get("error_description") or flow.get("error") or str(flow)
                self._last_auth_error = err_desc
                raise RuntimeError(f"Microsoft Device Code akışı başlatılamadı: {err_desc}")

            self._auth_in_progress = True
            self._last_auth_error = None
            self._pending_flow = flow

        # Token alımını bloke etmeden arka plan iş parçacığında tamamla
        worker = threading.Thread(
            target=self._complete_device_flow_background,
            args=(resolved_client_id, flow),
            daemon=True,
            name="outlook-device-flow",
        )
        worker.start()

        return OutlookAuthStartResponse(
            status="pending",
            user_code=str(flow.get("user_code", "")),
            verification_uri=str(
                flow.get("verification_uri") or "https://microsoft.com/devicelogin"
            ),
            expires_in=int(flow["expires_in"]) if flow.get("expires_in") else None,
            interval=int(flow["interval"]) if flow.get("interval") else None,
            message=str(flow.get("message") or "Lütfen tarayıcıda kodu girerek oturum açın."),
            client_id=resolved_client_id,
        )

    def _complete_device_flow_background(
        self,
        client_id: str,
        flow: dict[str, Any],
    ) -> None:
        """Kullanıcı tarayıcıda kodu onaylayana kadar MSAL token beklemesini yürütür."""
        try:
            cache = self._load_token_cache()
            msal_app = self._build_msal_app(client_id, cache)
            result = msal_app.acquire_token_by_device_flow(flow)

            with self._lock:
                if "access_token" in result:
                    self._persist_token_cache(cache)
                    self._last_auth_error = None
                    logger.info("Outlook Device Code kimlik doğrulaması başarıyla tamamlandı.")
                else:
                    err = (
                        result.get("error_description")
                        or result.get("error")
                        or "Oturum açma tamamlanamadı."
                    )
                    self._last_auth_error = str(err)
                    logger.warning("Outlook Device Code doğrulaması başarısız: %s", err)
        except Exception as exc:
            logger.exception("Outlook Device Code arka plan hatası: %s", exc)
            with self._lock:
                self._last_auth_error = str(exc)
        finally:
            with self._lock:
                self._auth_in_progress = False
                self._pending_flow = None

    def get_access_token(self) -> str:
        """Yerel önbellekten geçerli bir Microsoft Graph access token döner."""
        with self._lock:
            client_id = self.get_client_id()
            if not client_id:
                raise PermissionError("Outlook Client ID tanımlı değil.")

            cache = self._load_token_cache()
            msal_app = self._build_msal_app(client_id, cache)
            accounts = msal_app.get_accounts()
            if not accounts:
                raise PermissionError(
                    "Aktif Outlook oturumu bulunamadı. Lütfen önce Microsoft ile bağlanın."
                )

            result = msal_app.acquire_token_silent(
                scopes=list(self._settings.OUTLOOK_SCOPES),
                account=accounts[0],
            )
            if not result or "access_token" not in result:
                raise PermissionError(
                    "Outlook oturumunun süresi dolmuş veya yenilenemedi. "
                    "Lütfen yeniden giriş yapın."
                )

            self._persist_token_cache(cache)
            return str(result["access_token"])
