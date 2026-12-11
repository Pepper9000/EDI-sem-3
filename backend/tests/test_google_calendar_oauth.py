from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
from urllib.parse import parse_qs, urlparse

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
import pytest

from main import app
from services import auth, db, google_calendar_oauth as gcal_oauth, google_calendar_sync as gcal_sync, state as state_module


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class _FakeHttpxClient:
    def __init__(self, handler, *args, **kwargs):
        self._handler = handler

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def post(self, url, data=None, json=None, headers=None):
        return self._handler("POST", url, data=data or json or {}, headers=headers or {})

    def get(self, url, params=None, headers=None):
        return self._handler("GET", url, data=params or {}, headers=headers or {})


@pytest.fixture
def gcal_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "gcal_oauth.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-value")
    monkeypatch.setenv("GOOGLE_CALENDAR_REDIRECT_URI", "http://localhost:8000/auth/google-calendar/callback")
    monkeypatch.setenv("GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setattr(gcal_oauth, "_ENV_FILE_PATH", tmp_path / "absent.env")

    state_module.set_active_db_path(test_db)
    db.init_db(test_db)
    client = TestClient(app)
    try:
        yield client, test_db
    finally:
        state_module.set_active_db_path(None)


def _create_user_headers(test_db: Path, username: str, email: str | None):
    user_id = db.create_user(
        username=username,
        email=email,
        hashed_password=auth.hash_password("StrongPassword123!"),
        db_path=test_db,
    )
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1)
    return user_id, {"Authorization": f"Bearer {token}"}


def test_authorize_requires_auth_email_and_config_and_requests_least_privilege_scopes(gcal_client, tmp_path, monkeypatch):
    client, test_db = gcal_client
    _uid, headers = _create_user_headers(test_db, "alice_gcal", "Alice@Example.com")
    _uid_no_email, no_email_headers = _create_user_headers(test_db, "no_email_user", None)

    assert client.post("/auth/google-calendar/authorize").status_code == 401
    assert client.post("/auth/google-calendar/authorize", headers=no_email_headers).status_code == 400

    res = client.post(
        "/auth/google-calendar/authorize",
        json={"return_origin": "http://localhost:5173"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    auth_url = res.json()["authorization_url"]
    parsed = urlparse(auth_url)
    qs = parse_qs(parsed.query)

    assert parsed.netloc == "accounts.google.com"
    assert qs["client_id"] == ["test-client-id.apps.googleusercontent.com"]
    assert qs["redirect_uri"] == ["http://localhost:8000/auth/google-calendar/callback"]
    assert qs["response_type"] == ["code"]
    assert qs["access_type"] == ["offline"]
    assert qs["prompt"] == ["consent"]
    assert qs["include_granted_scopes"] == ["false"]
    scopes = set(qs["scope"][0].split())
    assert scopes == {
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/calendar.events.readonly",
        "https://www.googleapis.com/auth/tasks.readonly",
    }
    assert len(qs["state"][0]) >= 32

    # Missing encryption key fails closed (503) instead of falling back to plaintext
    monkeypatch.delenv("GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY", raising=False)
    monkeypatch.setattr(gcal_oauth, "_ENV_FILE_PATH", tmp_path / "missing.env")
    missing_res = client.post("/auth/google-calendar/authorize", headers=headers)
    assert missing_res.status_code == 503
    assert "test-client-secret-value" not in missing_res.text


def test_callback_connects_matching_user_encrypts_tokens_preserves_refresh_and_handles_replay(gcal_client, monkeypatch):
    client, test_db = gcal_client
    uid, headers = _create_user_headers(test_db, "bob_gcal", "Bob.Planner@example.com")

    token_calls = []
    revoke_calls = []

    def handler(method, url, data=None, headers=None):
        if url == gcal_oauth.GOOGLE_TOKEN_ENDPOINT:
            token_calls.append(data)
            # First authorization issues refresh_token; second (reauth) omits refresh_token
            payload = {
                "access_token": f"plain-access-token-{len(token_calls)}",
                "expires_in": 3600,
                "scope": " ".join(gcal_oauth.GOOGLE_CALENDAR_SCOPES),
                "token_type": "Bearer",
            }
            if len(token_calls) == 1:
                payload["refresh_token"] = "plain-refresh-token-1"
            return _FakeResponse(200, payload)
        if url == gcal_oauth.GOOGLE_USERINFO_ENDPOINT:
            return _FakeResponse(200, {"email": "bob.planner@example.com", "email_verified": True})
        if url == gcal_oauth.GOOGLE_REVOKE_ENDPOINT:
            revoke_calls.append(data)
            return _FakeResponse(200, {})
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            return _FakeResponse(200, {"items": []})
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(200, {"items": []})
        raise AssertionError(f"Unexpected HTTP call: {method} {url}")

    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(handler))

    # 1. Start auth and complete callback
    auth_res = client.post(
        "/auth/google-calendar/authorize",
        json={"return_origin": "http://localhost:5173"},
        headers=headers,
    )
    state_token = parse_qs(urlparse(auth_res.json()["authorization_url"]).query)["state"][0]

    cb_res = client.get(
        f"/auth/google-calendar/callback?code=auth-code-123&state={state_token}",
        follow_redirects=False,
    )
    assert cb_res.status_code == 302
    assert cb_res.headers["location"] == "http://localhost:5173/settings?google_calendar=connected"
    assert "token" not in cb_res.headers["location"]

    # Verify DB stores encrypted ciphertext, NOT plaintext tokens
    raw_conn = sqlite3.connect(test_db)
    row = raw_conn.execute(
        "SELECT google_email, encrypted_access_token, encrypted_refresh_token FROM google_calendar_connections WHERE user_id = ?",
        (uid,),
    ).fetchone()
    raw_conn.close()
    assert row is not None
    assert row[0] == "bob.planner@example.com"
    assert "plain-access-token" not in row[1]
    assert "plain-refresh-token" not in row[2]
    assert gcal_oauth.decrypt_token(row[1]) == "plain-access-token-1"
    assert gcal_oauth.decrypt_token(row[2]) == "plain-refresh-token-1"

    # Verify status endpoint exposes metadata only, never tokens
    status_res = client.get("/auth/google-calendar/status", headers=headers)
    assert status_res.status_code == 200
    status_json = status_res.json()
    assert status_json["connected"] is True
    assert status_json["google_email"] == "bob.planner@example.com"
    assert "access_token" not in status_json
    assert "refresh_token" not in status_json

    # 2. Replay same state is rejected
    replay_res = client.get(
        f"/auth/google-calendar/callback?code=auth-code-123&state={state_token}",
        follow_redirects=False,
    )
    assert replay_res.status_code == 302
    assert replay_res.headers["location"] == "http://localhost:5173/settings?google_calendar=error&reason=reused_state"

    # 3. Reauthorization without new refresh_token preserves existing encrypted refresh_token
    reauth_url = client.post(
        "/auth/google-calendar/authorize",
        json={"return_origin": "http://localhost:5173"},
        headers=headers,
    ).json()["authorization_url"]
    reauth_state = parse_qs(urlparse(reauth_url).query)["state"][0]
    reauth_cb = client.get(
        f"/auth/google-calendar/callback?code=auth-code-456&state={reauth_state}",
        follow_redirects=False,
    )
    assert reauth_cb.status_code == 302
    assert reauth_cb.headers["location"] == "http://localhost:5173/settings?google_calendar=connected"

    stored_after_reauth = db.get_google_calendar_connection(uid, db_path=test_db)
    assert gcal_oauth.decrypt_token(stored_after_reauth["encrypted_access_token"]) == "plain-access-token-2"
    assert gcal_oauth.decrypt_token(stored_after_reauth["encrypted_refresh_token"]) == "plain-refresh-token-1"


def test_callback_rejects_email_mismatch_expired_state_denied_permission_and_network_failure(gcal_client, monkeypatch):
    client, test_db = gcal_client
    uid, headers = _create_user_headers(test_db, "carol_gcal", "carol@example.com")

    revoked_tokens = []

    def mismatch_handler(method, url, data=None, headers=None):
        if url == gcal_oauth.GOOGLE_TOKEN_ENDPOINT:
            return _FakeResponse(
                200,
                {
                    "access_token": "wrong-account-access",
                    "refresh_token": "wrong-account-refresh",
                    "expires_in": 3600,
                    "scope": " ".join(gcal_oauth.GOOGLE_CALENDAR_SCOPES),
                },
            )
        if url == gcal_oauth.GOOGLE_USERINFO_ENDPOINT:
            return _FakeResponse(200, {"email": "attacker@gmail.com", "email_verified": True})
        if url == gcal_oauth.GOOGLE_REVOKE_ENDPOINT:
            revoked_tokens.append(data.get("token"))
            return _FakeResponse(200, {})
        raise AssertionError(f"Unexpected call {url}")

    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(mismatch_handler))

    # 1. Email mismatch rejects without saving credentials and revokes token best-effort
    state_1 = parse_qs(
        urlparse(client.post("/auth/google-calendar/authorize", headers=headers).json()["authorization_url"]).query
    )["state"][0]
    res_mismatch = client.get(
        f"/auth/google-calendar/callback?code=code-1&state={state_1}",
        follow_redirects=False,
    )
    assert res_mismatch.status_code == 302
    assert "reason=email_mismatch" in res_mismatch.headers["location"]
    assert db.get_google_calendar_connection(uid, db_path=test_db) is None
    assert revoked_tokens == ["wrong-account-refresh"]

    # 2. User declines permission (error=access_denied)
    state_2 = parse_qs(
        urlparse(client.post("/auth/google-calendar/authorize", headers=headers).json()["authorization_url"]).query
    )["state"][0]
    res_denied = client.get(
        f"/auth/google-calendar/callback?error=access_denied&state={state_2}",
        follow_redirects=False,
    )
    assert res_denied.status_code == 302
    assert "reason=access_denied" in res_denied.headers["location"]

    # 3. Expired OAuth state rejected
    state_3 = parse_qs(
        urlparse(client.post("/auth/google-calendar/authorize", headers=headers).json()["authorization_url"]).query
    )["state"][0]
    future_time = datetime.now(timezone.utc) + timedelta(minutes=15)
    monkeypatch.setattr(gcal_oauth, "_utc_now", lambda: future_time)
    res_expired = client.get(
        f"/auth/google-calendar/callback?code=code-3&state={state_3}",
        follow_redirects=False,
    )
    assert res_expired.status_code == 302
    assert "reason=expired_state" in res_expired.headers["location"]
    monkeypatch.setattr(gcal_oauth, "_utc_now", lambda: datetime.now(timezone.utc))

    # 4. Network error during token exchange handled gracefully without leaking secrets
    def network_fail_handler(method, url, data=None, headers=None):
        raise httpx.ConnectError("Connection timed out")

    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(network_fail_handler))
    state_4 = parse_qs(
        urlparse(client.post("/auth/google-calendar/authorize", headers=headers).json()["authorization_url"]).query
    )["state"][0]
    res_net = client.get(
        f"/auth/google-calendar/callback?code=code-4&state={state_4}",
        follow_redirects=False,
    )
    assert res_net.status_code == 302
    assert "reason=network_error" in res_net.headers["location"]
    assert "test-client-secret-value" not in res_net.headers["location"]


def test_token_refresh_revocation_disconnect_and_tenant_isolation(gcal_client, monkeypatch):
    client, test_db = gcal_client
    uid_a, headers_a = _create_user_headers(test_db, "tenant_a_gcal", "a@example.com")
    uid_b, headers_b = _create_user_headers(test_db, "tenant_b_gcal", "b@example.com")

    now = datetime.now(timezone.utc)
    expired_iso = (now - timedelta(minutes=5)).isoformat()
    db.upsert_google_calendar_connection(
        user_id=uid_a,
        google_email="a@example.com",
        encrypted_access_token=gcal_oauth.encrypt_token("old-access-a"),
        encrypted_refresh_token=gcal_oauth.encrypt_token("refresh-token-a"),
        token_expires_at=expired_iso,
        scopes=" ".join(gcal_oauth.GOOGLE_CALENDAR_SCOPES),
        now_iso=now.isoformat(),
        db_path=test_db,
    )

    # Tenant B does NOT see Tenant A's connection
    status_b = client.get("/auth/google-calendar/status", headers=headers_b)
    assert status_b.status_code == 200
    assert status_b.json()["connected"] is False
    assert status_b.json()["google_email"] is None

    # Disconnecting Tenant B does NOT touch Tenant A
    assert client.delete("/auth/google-calendar", headers=headers_b).status_code == 200
    assert client.get("/auth/google-calendar/status", headers=headers_a).json()["connected"] is True

    # Refresh succeeds when expired and preserves existing refresh token if Google omits rotation
    def refresh_ok_handler(method, url, data=None, headers=None):
        assert url == gcal_oauth.GOOGLE_TOKEN_ENDPOINT
        assert data["grant_type"] == "refresh_token"
        assert data["refresh_token"] == "refresh-token-a"
        return _FakeResponse(200, {"access_token": "refreshed-access-a", "expires_in": 3600})

    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(refresh_ok_handler))
    fresh_token = gcal_oauth.refresh_google_access_token(uid_a, db_path=test_db)
    assert fresh_token == "refreshed-access-a"
    updated_conn = db.get_google_calendar_connection(uid_a, db_path=test_db)
    assert gcal_oauth.decrypt_token(updated_conn["encrypted_refresh_token"]) == "refresh-token-a"

    # Expired + revoked token at Google sets needs_reauth = True cleanly
    db.update_google_calendar_tokens(
        uid_a,
        updated_conn["encrypted_access_token"],
        updated_conn["encrypted_refresh_token"],
        expired_iso,
        now.isoformat(),
        db_path=test_db,
    )

    def refresh_revoked_handler(method, url, data=None, headers=None):
        return _FakeResponse(400, {"error": "invalid_grant"})

    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(refresh_revoked_handler))
    with pytest.raises(gcal_oauth.GoogleCalendarError) as exc_info:
        gcal_oauth.refresh_google_access_token(uid_a, db_path=test_db)
    assert exc_info.value.reason == "token_revoked"
    assert client.get("/auth/google-calendar/status", headers=headers_a).json()["needs_reauth"] is True

    # Disconnect revokes token best-effort and removes local credentials
    revoke_seen = []

    def disconnect_handler(method, url, data=None, headers=None):
        revoke_seen.append(data.get("token"))
        return _FakeResponse(200, {})

    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(disconnect_handler))
    disc_res = client.delete("/auth/google-calendar", headers=headers_a)
    assert disc_res.status_code == 200
    assert disc_res.json()["connected"] is False
    assert disc_res.json()["google_email"] is None
    assert revoke_seen == ["refresh-token-a"]
    assert db.get_google_calendar_connection(uid_a, db_path=test_db) is None
