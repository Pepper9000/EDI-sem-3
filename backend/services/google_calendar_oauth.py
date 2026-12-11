"""Google Calendar OAuth 2.0 (Phase 1) authorization, validation, and encrypted token storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import os
from pathlib import Path
import secrets
from typing import Any
from urllib.parse import urlencode

from cryptography.fernet import Fernet, InvalidToken
import httpx

from services import db

logger = logging.getLogger(__name__)

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v3/userinfo"
GOOGLE_REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"

GOOGLE_CALENDAR_SCOPES = (
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/tasks.readonly",
)
REQUIRED_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events.readonly"
REQUIRED_TASKS_SCOPE = "https://www.googleapis.com/auth/tasks.readonly"
REQUIRED_EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
OAUTH_STATE_TTL_SECONDS = 600
HTTP_TIMEOUT_SECONDS = 10.0

# Default .env file location (overridable in isolated unit tests).
_ENV_FILE_PATH: Path | None = Path(__file__).resolve().parent.parent / ".env"


class GoogleCalendarError(Exception):
    """Base safe exception carrying a non-secret reason code and public message."""

    def __init__(self, reason: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.status_code = status_code


class GoogleCalendarConfigError(GoogleCalendarError):
    def __init__(self, message: str) -> None:
        super().__init__("missing_config", message, status_code=503)


@dataclass(frozen=True)
class GoogleOAuthConfig:
    client_id: str
    client_secret: str
    redirect_uri: str
    encryption_key: str


def _parse_env_file(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    values: dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                    val = val[1:-1]
                if key:
                    values[key] = val
    except OSError:
        return {}
    return values


def _get_config_value(name: str, env_file_values: dict[str, str]) -> str:
    env_val = os.getenv(name)
    if env_val is not None and env_val.strip():
        return env_val.strip()
    return env_file_values.get(name, "").strip()


def load_google_oauth_config() -> GoogleOAuthConfig:
    """Load and validate Google OAuth credentials and encryption key without leaking values."""
    file_values = _parse_env_file(_ENV_FILE_PATH)
    client_id = _get_config_value("GOOGLE_CLIENT_ID", file_values)
    client_secret = _get_config_value("GOOGLE_CLIENT_SECRET", file_values)
    redirect_uri = _get_config_value("GOOGLE_CALENDAR_REDIRECT_URI", file_values)
    encryption_key = _get_config_value("GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY", file_values)

    if not client_id or not client_secret or not redirect_uri:
        raise GoogleCalendarConfigError(
            "Google Calendar OAuth environment variables are not completely configured."
        )
    if not encryption_key:
        raise GoogleCalendarConfigError(
            "Google Calendar token encryption key (GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY) is not configured."
        )
    try:
        Fernet(encryption_key.encode("utf-8"))
    except Exception as exc:
        raise GoogleCalendarConfigError(
            "Google Calendar token encryption key is invalid; expected a Fernet key."
        ) from exc

    return GoogleOAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        encryption_key=encryption_key,
    )


def is_google_oauth_configured() -> bool:
    try:
        load_google_oauth_config()
        return True
    except GoogleCalendarConfigError:
        return False


def _get_fernet(config: GoogleOAuthConfig | None = None) -> Fernet:
    cfg = config or load_google_oauth_config()
    return Fernet(cfg.encryption_key.encode("utf-8"))


def encrypt_token(plaintext: str, config: GoogleOAuthConfig | None = None) -> str:
    """Encrypt an OAuth token with Fernet authenticated encryption (fail-closed)."""
    if not plaintext:
        raise GoogleCalendarError("invalid_token", "Cannot store an empty OAuth token.", status_code=400)
    fernet = _get_fernet(config)
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_token(ciphertext: str, config: GoogleOAuthConfig | None = None) -> str:
    """Decrypt a stored OAuth token cleanly without ever logging secret contents."""
    if not ciphertext:
        raise GoogleCalendarError("token_unavailable", "Stored OAuth credential is missing.", status_code=401)
    fernet = _get_fernet(config)
    try:
        return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise GoogleCalendarError(
            "token_decrypt_failed",
            "Stored Google credentials could not be decrypted. Please reconnect Google Calendar.",
            status_code=401,
        ) from exc


def _hash_state(raw_state: str) -> str:
    return hashlib.sha256(raw_state.encode("utf-8")).hexdigest()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def normalize_allowed_return_origin(
    candidate_origin: str | None,
    allowed_origins: list[str],
    fallback_origin: str,
) -> str:
    """Allow only configured local frontend origins to prevent open redirects."""
    if candidate_origin:
        clean = candidate_origin.strip().rstrip("/")
        if clean in {orig.strip().rstrip("/") for orig in allowed_origins}:
            return clean
    return fallback_origin.strip().rstrip("/")


def start_google_authorization(
    user: dict[str, Any],
    return_origin: str | None,
    allowed_origins: list[str],
    fallback_origin: str,
    db_path: Path | str | None = None,
) -> str:
    """Validate configuration + user email, mint single-use state, and return Google consent URL."""
    config = load_google_oauth_config()

    user_email = (user.get("email") or "").strip()
    if not user_email:
        raise GoogleCalendarError(
            "missing_user_email",
            "Your DayPlan account must have a registered email address before connecting Google Calendar.",
            status_code=400,
        )

    safe_origin = normalize_allowed_return_origin(return_origin, allowed_origins, fallback_origin)
    raw_state = secrets.token_urlsafe(32)
    now = _utc_now()
    expires_at = now + timedelta(seconds=OAUTH_STATE_TTL_SECONDS)

    db.create_google_oauth_state(
        state_hash=_hash_state(raw_state),
        user_id=user["id"],
        return_origin=safe_origin,
        expires_at=_iso_utc(expires_at),
        now_iso=_iso_utc(now),
        db_path=db_path,
    )

    params = {
        "client_id": config.client_id,
        "redirect_uri": config.redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_CALENDAR_SCOPES),
        "state": raw_state,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "login_hint": user_email,
    }
    return f"{GOOGLE_AUTH_ENDPOINT}?{urlencode(params)}"


def _revoke_google_token_best_effort(token: str) -> None:
    if not token:
        return
    try:
        with httpx.Client(timeout=5.0) as client:
            client.post(
                GOOGLE_REVOKE_ENDPOINT,
                data={"token": token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except Exception:
        logger.warning("Best-effort Google token revocation did not complete.")


def _exchange_code_for_tokens(code: str, config: GoogleOAuthConfig) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            response = client.post(
                GOOGLE_TOKEN_ENDPOINT,
                data={
                    "code": code,
                    "client_id": config.client_id,
                    "client_secret": config.client_secret,
                    "redirect_uri": config.redirect_uri,
                    "grant_type": "authorization_code",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError as exc:
        logger.warning("Network failure during Google OAuth token exchange.")
        raise GoogleCalendarError(
            "network_error",
            "Could not reach Google to complete authorization. Please try again.",
            status_code=502,
        ) from exc

    if response.status_code != 200:
        logger.warning("Google OAuth token exchange failed with HTTP %s.", response.status_code)
        raise GoogleCalendarError(
            "token_exchange_failed",
            "Google authorization exchange failed. Please try connecting again.",
            status_code=400,
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise GoogleCalendarError(
            "token_exchange_failed",
            "Received an invalid response from Google authorization service.",
            status_code=502,
        ) from exc

    if not payload.get("access_token"):
        raise GoogleCalendarError(
            "token_exchange_failed",
            "Google did not issue an access token.",
            status_code=400,
        )
    return payload


def _fetch_google_userinfo(access_token: str) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            response = client.get(
                GOOGLE_USERINFO_ENDPOINT,
                headers={"Authorization": f"Bearer {access_token}"},
            )
    except httpx.HTTPError as exc:
        logger.warning("Network failure verifying Google user email.")
        raise GoogleCalendarError(
            "network_error",
            "Could not verify Google account email over the network.",
            status_code=502,
        ) from exc

    if response.status_code != 200:
        raise GoogleCalendarError(
            "userinfo_failed",
            "Could not verify the authorized Google account email.",
            status_code=400,
        )

    try:
        return response.json()
    except ValueError as exc:
        raise GoogleCalendarError(
            "userinfo_failed",
            "Invalid user profile response from Google.",
            status_code=502,
        ) from exc


def complete_google_oauth_callback(
    *,
    state: str | None,
    code: str | None,
    error: str | None,
    allowed_origins: list[str],
    fallback_origin: str,
    db_path: Path | str | None = None,
) -> tuple[bool, str, str]:
    """Validate single-use OAuth state, exchange authorization code, verify matching email, and encrypt tokens.

    Returns (success, redirect_origin, reason_code).
    """
    fallback = normalize_allowed_return_origin(None, allowed_origins, fallback_origin)
    if not state or not state.strip():
        return False, fallback, "invalid_state"

    now = _utc_now()
    state_result = db.consume_google_oauth_state(
        state_hash=_hash_state(state.strip()),
        now_iso=_iso_utc(now),
        db_path=db_path,
    )
    redirect_origin = normalize_allowed_return_origin(
        state_result.get("return_origin"), allowed_origins, fallback
    )

    state_status = state_result["status"]
    if state_status == "missing":
        return False, redirect_origin, "invalid_state"
    if state_status == "reused":
        return False, redirect_origin, "reused_state"
    if state_status == "expired":
        return False, redirect_origin, "expired_state"

    if error:
        clean_err = error.strip().lower()
        return False, redirect_origin, "access_denied" if clean_err == "access_denied" else "oauth_error"

    if not code or not code.strip():
        return False, redirect_origin, "token_exchange_failed"

    user_id = state_result["user_id"]
    edi_user = db.get_user_by_id(user_id, db_path=db_path)
    if not edi_user or not edi_user.get("is_active", 1):
        return False, redirect_origin, "invalid_user"

    edi_email = (edi_user.get("email") or "").strip().lower()
    if not edi_email:
        return False, redirect_origin, "missing_user_email"

    try:
        config = load_google_oauth_config()
    except GoogleCalendarConfigError:
        return False, redirect_origin, "missing_config"

    try:
        token_payload = _exchange_code_for_tokens(code.strip(), config)
    except GoogleCalendarError as exc:
        return False, redirect_origin, exc.reason

    access_token = str(token_payload["access_token"])
    new_refresh_token = token_payload.get("refresh_token")

    scope_str = str(token_payload.get("scope") or " ".join(GOOGLE_CALENDAR_SCOPES))
    granted_scopes = {item.strip() for item in scope_str.split() if item.strip()}
    if (
        REQUIRED_CALENDAR_SCOPE not in granted_scopes
        or REQUIRED_TASKS_SCOPE not in granted_scopes
        or REQUIRED_EMAIL_SCOPE not in granted_scopes
    ):
        _revoke_google_token_best_effort(new_refresh_token or access_token)
        return False, redirect_origin, "missing_scope"

    try:
        userinfo = _fetch_google_userinfo(access_token)
    except GoogleCalendarError as exc:
        _revoke_google_token_best_effort(new_refresh_token or access_token)
        return False, redirect_origin, exc.reason

    google_email = str(userinfo.get("email") or "").strip()
    email_verified = bool(userinfo.get("email_verified", False))
    if not google_email or not email_verified or google_email.lower() != edi_email:
        _revoke_google_token_best_effort(new_refresh_token or access_token)
        return False, redirect_origin, "email_mismatch"

    existing_conn = db.get_google_calendar_connection(user_id, db_path=db_path)
    try:
        encrypted_access = encrypt_token(access_token, config)
        if new_refresh_token:
            encrypted_refresh = encrypt_token(str(new_refresh_token), config)
        elif (
            existing_conn
            and existing_conn.get("encrypted_refresh_token")
            and existing_conn.get("google_email", "").strip().lower() == google_email.lower()
        ):
            # Validate existing ciphertext is decryptable before preserving it
            decrypt_token(existing_conn["encrypted_refresh_token"], config)
            encrypted_refresh = existing_conn["encrypted_refresh_token"]
        else:
            _revoke_google_token_best_effort(access_token)
            return False, redirect_origin, "refresh_token_missing"
    except GoogleCalendarError:
        _revoke_google_token_best_effort(access_token)
        return False, redirect_origin, "missing_config"

    expires_in = token_payload.get("expires_in")
    token_expires_at: str | None = None
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        token_expires_at = _iso_utc(now + timedelta(seconds=int(expires_in)))

    db.upsert_google_calendar_connection(
        user_id=user_id,
        google_email=google_email,
        encrypted_access_token=encrypted_access,
        encrypted_refresh_token=encrypted_refresh,
        token_expires_at=token_expires_at,
        scopes=" ".join(sorted(granted_scopes)),
        now_iso=_iso_utc(now),
        db_path=db_path,
    )
    try:
        from services.google_calendar_sync import sync_google_calendar
        sync_google_calendar(user_id, force=True, db_path=db_path)
    except Exception:
        logger.warning("Initial Google Calendar busy-slot sync skipped or failed after connect.")
    return True, redirect_origin, "connected"


def has_required_sync_scopes(scopes: list[str] | set[str]) -> bool:
    scope_set = set(scopes)
    return REQUIRED_CALENDAR_SCOPE in scope_set and REQUIRED_TASKS_SCOPE in scope_set


def get_google_calendar_status(user_id: int, db_path: Path | str | None = None) -> dict[str, Any]:
    """Return safe, non-secret Google Calendar connection metadata for user_id."""
    configured = is_google_oauth_configured()
    conn = db.get_google_calendar_connection(user_id, db_path=db_path)
    if not conn:
        return {
            "configured": configured,
            "connected": False,
            "google_email": None,
            "scopes": [],
            "needs_reauth": False,
            "requires_scope_upgrade": False,
            "last_synced_at": None,
            "last_sync_status": None,
            "last_sync_error": None,
            "busy_interval_count": 0,
            "imported_tasks_count": 0,
            "connected_at": None,
            "updated_at": None,
            "token_expires_at": None,
        }
    scopes = [s for s in str(conn.get("scopes") or "").split() if s]
    scope_upgrade_needed = not has_required_sync_scopes(scopes)
    busy_rows = db.get_google_calendar_busy_intervals(user_id, db_path=db_path)
    task_rows = db.get_google_imported_tasks(user_id, db_path=db_path)
    return {
        "configured": configured,
        "connected": True,
        "google_email": conn["google_email"],
        "scopes": scopes,
        "needs_reauth": bool(conn.get("needs_reauth")) or scope_upgrade_needed,
        "requires_scope_upgrade": scope_upgrade_needed,
        "last_synced_at": conn.get("last_synced_at"),
        "last_sync_status": conn.get("last_sync_status"),
        "last_sync_error": (
            "Additional read-only Google Calendar Events & Tasks permissions are required. Reconnect Google Calendar."
            if scope_upgrade_needed and not conn.get("last_sync_error")
            else conn.get("last_sync_error")
        ),
        "busy_interval_count": len(busy_rows),
        "imported_tasks_count": len(task_rows),
        "connected_at": conn.get("connected_at"),
        "updated_at": conn.get("updated_at"),
        "token_expires_at": conn.get("token_expires_at"),
    }


def refresh_google_access_token(
    user_id: int,
    db_path: Path | str | None = None,
    *,
    force_refresh: bool = False,
) -> str:
    """Return a valid decrypted Google access token for user_id, refreshing transparently when expired."""
    config = load_google_oauth_config()
    conn = db.get_google_calendar_connection(user_id, db_path=db_path)
    if not conn:
        raise GoogleCalendarError("not_connected", "Google Calendar is not connected.", status_code=404)

    now = _utc_now()
    expires_raw = conn.get("token_expires_at")
    if not force_refresh and expires_raw and conn.get("encrypted_access_token"):
        try:
            expires_dt = datetime.fromisoformat(expires_raw)
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=timezone.utc)
            if expires_dt > now + timedelta(seconds=60):
                return decrypt_token(conn["encrypted_access_token"], config)
        except ValueError:
            pass

    refresh_token = decrypt_token(conn["encrypted_refresh_token"], config)
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            response = client.post(
                GOOGLE_TOKEN_ENDPOINT,
                data={
                    "client_id": config.client_id,
                    "client_secret": config.client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError as exc:
        raise GoogleCalendarError(
            "network_error",
            "Could not reach Google to refresh authorization.",
            status_code=502,
        ) from exc

    if response.status_code != 200:
        err_code = ""
        try:
            err_code = str(response.json().get("error") or "")
        except ValueError:
            pass
        if response.status_code in (400, 401) or err_code == "invalid_grant":
            db.set_google_calendar_reauth_required(user_id, True, _iso_utc(now), db_path=db_path)
            raise GoogleCalendarError(
                "token_revoked",
                "Google Calendar authorization expired or was revoked. Please reconnect.",
                status_code=401,
            )
        raise GoogleCalendarError(
            "refresh_failed",
            "Google token refresh failed. Please try again later.",
            status_code=502,
        )

    payload = response.json()
    new_access_token = payload.get("access_token")
    if not new_access_token:
        raise GoogleCalendarError("refresh_failed", "Google did not return a refreshed token.", status_code=502)

    rotated_refresh = payload.get("refresh_token")
    encrypted_access = encrypt_token(str(new_access_token), config)
    encrypted_refresh = (
        encrypt_token(str(rotated_refresh), config) if rotated_refresh else conn["encrypted_refresh_token"]
    )
    expires_in = payload.get("expires_in")
    new_expires_at: str | None = None
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        new_expires_at = _iso_utc(now + timedelta(seconds=int(expires_in)))

    db.update_google_calendar_tokens(
        user_id=user_id,
        encrypted_access_token=encrypted_access,
        encrypted_refresh_token=encrypted_refresh,
        token_expires_at=new_expires_at,
        now_iso=_iso_utc(now),
        db_path=db_path,
    )
    return str(new_access_token)


def disconnect_google_calendar(user_id: int, db_path: Path | str | None = None) -> dict[str, Any]:
    """Revoke stored Google credentials best-effort and delete local credentials for user_id."""
    conn = db.get_google_calendar_connection(user_id, db_path=db_path)
    if conn:
        try:
            config = load_google_oauth_config()
            token_to_revoke = ""
            try:
                token_to_revoke = decrypt_token(conn["encrypted_refresh_token"], config)
            except GoogleCalendarError:
                try:
                    token_to_revoke = decrypt_token(conn["encrypted_access_token"], config)
                except GoogleCalendarError:
                    token_to_revoke = ""
            if token_to_revoke:
                _revoke_google_token_best_effort(token_to_revoke)
        except GoogleCalendarConfigError:
            pass
        db.delete_google_calendar_connection(user_id, db_path=db_path)

    return get_google_calendar_status(user_id, db_path=db_path)
