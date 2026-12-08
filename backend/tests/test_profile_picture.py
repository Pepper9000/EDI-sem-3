import base64
from pathlib import Path
import sqlite3
import struct
import sys
import zlib

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from fastapi.testclient import TestClient

from main import app
from services import auth, db, state as state_module


def _make_png_data_uri(width: int = 2, height: int = 2) -> str:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanlines = b"".join(b"\x00" + (b"\xd9\x4e\x28" * width) for _ in range(height))
    idat = zlib.compress(raw_scanlines)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def _make_jpeg_data_uri(width: int = 4, height: int = 4) -> str:
    # Minimal valid SOI + SOF0 + EOI JPEG bitstream for header/dimension validation
    sof0_payload = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    sof0_segment = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    jpeg_bytes = b"\xff\xd8" + sof0_segment + b"\xff\xd9"
    return "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode("ascii")


def _make_webp_vp8x_data_uri(width: int = 8, height: int = 8) -> str:
    w_minus_1 = (width - 1).to_bytes(3, "little")
    h_minus_1 = (height - 1).to_bytes(3, "little")
    vp8x_payload = b"\x00\x00\x00\x00" + w_minus_1 + h_minus_1
    vp8x_chunk = b"VP8X" + struct.pack("<I", len(vp8x_payload)) + vp8x_payload
    riff_body = b"WEBP" + vp8x_chunk
    webp_bytes = b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body
    return "data:image/webp;base64," + base64.b64encode(webp_bytes).decode("ascii")


@pytest.fixture
def profile_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "profile_picture.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    state_module.set_active_db_path(test_db)
    db.init_db(test_db)
    client = TestClient(app)
    try:
        yield client, test_db
    finally:
        state_module.set_active_db_path(None)


def _create_user_and_headers(test_db: Path, username: str, password: str = "StrongPassword123!"):
    user_id = db.create_user(
        username=username,
        email=f"{username}@example.com",
        hashed_password=auth.hash_password(password),
        db_path=test_db,
    )
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1)
    return user_id, {"Authorization": f"Bearer {token}"}, password


def test_profile_picture_upload_replace_delete_and_persistence(profile_client):
    client, test_db = profile_client
    _uid, headers, password = _create_user_and_headers(test_db, "alice_avatar")

    # Initially null
    me_res = client.get("/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["profile_picture"] is None

    # Upload PNG
    png_uri = _make_png_data_uri(4, 4)
    put_res = client.put("/auth/profile-picture", json={"image_data": png_uri}, headers=headers)
    assert put_res.status_code == 200, put_res.text
    assert put_res.json()["profile_picture"] == png_uri

    # Persists on /auth/me, fresh login, and refresh
    me_after = client.get("/auth/me", headers=headers)
    assert me_after.status_code == 200
    assert me_after.json()["profile_picture"] == png_uri

    login_res = client.post("/auth/login", json={"username": "alice_avatar", "password": password})
    assert login_res.status_code == 200, login_res.text
    login_json = login_res.json()
    assert login_json["user"]["profile_picture"] == png_uri

    # Ensure JWT does NOT store profile_picture
    decoded_access = auth.decode_access_token(login_json["access_token"])
    assert "profile_picture" not in decoded_access

    refresh_res = client.post("/auth/refresh", json={"refresh_token": login_json["refresh_token"]})
    assert refresh_res.status_code == 200
    assert refresh_res.json()["user"]["profile_picture"] == png_uri

    # Replace with JPEG and WebP
    jpeg_uri = _make_jpeg_data_uri(6, 6)
    rep_jpeg = client.put("/auth/profile-picture", json={"image_data": jpeg_uri}, headers=headers)
    assert rep_jpeg.status_code == 200, rep_jpeg.text
    assert rep_jpeg.json()["profile_picture"] == jpeg_uri

    webp_uri = _make_webp_vp8x_data_uri(10, 10)
    rep_webp = client.put("/auth/profile-picture", json={"image_data": webp_uri}, headers=headers)
    assert rep_webp.status_code == 200, rep_webp.text
    assert rep_webp.json()["profile_picture"] == webp_uri

    # Delete resets to None and persists
    del_res = client.delete("/auth/profile-picture", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["profile_picture"] is None

    me_deleted = client.get("/auth/me", headers=headers)
    assert me_deleted.status_code == 200
    assert me_deleted.json()["profile_picture"] is None


def test_profile_picture_rejects_invalid_and_oversize_inputs(profile_client):
    client, test_db = profile_client
    _uid, headers, _ = _create_user_and_headers(test_db, "bob_validation")

    # SVG / non-allowed MIME rejected
    svg_uri = "data:image/svg+xml;base64," + base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode("ascii")
    res_svg = client.put("/auth/profile-picture", json={"image_data": svg_uri}, headers=headers)
    assert res_svg.status_code == 400

    # Spoofed MIME (plain text disguised as PNG) rejected
    spoof_png = "data:image/png;base64," + base64.b64encode(b"<html><script>alert(1)</script></html>").decode("ascii")
    res_spoof = client.put("/auth/profile-picture", json={"image_data": spoof_png}, headers=headers)
    assert res_spoof.status_code == 400

    # Oversize > 2 MB rejected
    oversize_bytes = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (2 * 1024 * 1024 + 64))
    oversize_uri = "data:image/png;base64," + base64.b64encode(oversize_bytes).decode("ascii")
    res_big = client.put("/auth/profile-picture", json={"image_data": oversize_uri}, headers=headers)
    assert res_big.status_code == 400

    # Unauthenticated request rejected
    unauth = client.put("/auth/profile-picture", json={"image_data": _make_png_data_uri()})
    assert unauth.status_code == 401


def test_profile_picture_tenant_isolation(profile_client):
    client, test_db = profile_client
    _uid_a, headers_a, _ = _create_user_and_headers(test_db, "tenant_alpha")
    _uid_b, headers_b, _ = _create_user_and_headers(test_db, "tenant_beta")

    png_a = _make_png_data_uri(3, 3)
    png_b = _make_jpeg_data_uri(5, 5)

    assert client.put("/auth/profile-picture", json={"image_data": png_a}, headers=headers_a).status_code == 200
    assert client.put("/auth/profile-picture", json={"image_data": png_b}, headers=headers_b).status_code == 200

    # Deleting A leaves B untouched
    assert client.delete("/auth/profile-picture", headers=headers_a).status_code == 200
    assert client.get("/auth/me", headers=headers_a).json()["profile_picture"] is None
    assert client.get("/auth/me", headers=headers_b).json()["profile_picture"] == png_b


def test_legacy_users_table_migrates_profile_picture_column(tmp_path: Path):
    legacy_db = tmp_path / "legacy_no_avatar.db"
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL COLLATE NOCASE,
            email TEXT UNIQUE COLLATE NOCASE,
            hashed_password TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            token_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            difficulty INTEGER NOT NULL,
            duration INTEGER NOT NULL,
            importance INTEGER NOT NULL
        );
        """
    )
    conn.close()

    db.init_db(legacy_db)
    check = sqlite3.connect(legacy_db)
    cols = {row[1] for row in check.execute("PRAGMA table_info(users)").fetchall()}
    check.close()
    assert "profile_picture" in cols
