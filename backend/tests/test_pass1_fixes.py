from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from fastapi.testclient import TestClient

from main import app
from models.schemas import Task, Availability, DailyCheckIn
from services import auth, db, scheduler, state as state_module
from services.limiter import limiter
from services.state import UserState
from services.scheduler import generate_schedule_payload


TEST_JWT_SECRET = "test-pass1-fixes-isolated-secret-32-chars"


def create_auth_headers(user_id: int, username: str) -> dict[str, str]:
    token = auth.create_access_token(
        user_id=user_id, username=username, token_version=1
    )
    return {"Authorization": f"Bearer {token}"}


def create_test_user(test_db: Path, username: str, email: str) -> tuple[int, dict[str, str]]:
    pwd_hash = auth.password_hash.hash("Password12345!") if hasattr(auth.password_hash, "hash") else auth.password_hash("Password12345!")
    user_id = db.create_user(
        username=username,
        email=email,
        hashed_password=pwd_hash,
        db_path=test_db,
    )
    headers = create_auth_headers(user_id, username)
    return user_id, headers


@pytest.fixture
def isolated_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_dayplan.db"
    planning_date = date.today()
    previous_db_path = state_module.active_db_path
    monkeypatch.delenv("DAYPLAN_ENV", raising=False)
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    monkeypatch.setenv("DAYPLAN_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setattr(scheduler, "_local_now", lambda: datetime.combine(planning_date, time(8, 0)))
    auth.reset_jwt_secret_cache()
    limiter.reset()
    db.init_db(test_db)
    state_module.set_active_db_path(test_db)
    client = TestClient(app)
    try:
        yield client, test_db
    finally:
        state_module.set_active_db_path(previous_db_path)
        auth.reset_jwt_secret_cache()
        limiter.reset()


def test_energy_levels_persistence_every_level(isolated_client):
    client, test_db = isolated_client
    user_id, headers = create_test_user(test_db, "energy_user", "energy_user@example.com")

    # Record a checkin for today with energy 3
    today = date.today()
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 3,
        "sleep_hours": 7.5,
        "sleep_quality": 3,
    }, headers=headers)

    # Test every single supported energy level 1 through 5
    for level in [1, 2, 3, 4, 5]:
        res = client.post("/energy", json={"level": level}, headers=headers)
        assert res.status_code == 200, res.text
        assert res.json()["energy"] == level

        # Check GET /energy
        get_res = client.get("/energy", headers=headers)
        assert get_res.status_code == 200
        assert get_res.json()["energy"] == level

        # Check GET /biological-state
        bio_res = client.get("/biological-state", headers=headers)
        assert bio_res.status_code == 200
        assert bio_res.json()["current_energy"] == level
        assert bio_res.json()["manual_energy"] == level

        # Verify persistence in database directly
        all_data = db.load_all(test_db, user_id=user_id)
        assert int(all_data["settings"]["current_energy"]) == level

        # Verify today's checkin energy was synced as well
        today_checkin = all_data.get("daily_checkins", {}).get(today)
        assert today_checkin is not None
        assert today_checkin.energy == level

        # Verify fresh UserState loaded from DB retains the chosen energy
        fresh_state = UserState.load(user_id=user_id, db_path=test_db)
        assert fresh_state.current_energy == level


def test_task_duration_boundaries_and_scheduling(isolated_client):
    client, test_db = isolated_client
    user_id, headers = create_test_user(test_db, "duration_user", "duration_user@example.com")

    # 1. Invalid durations: 0 and negative must be rejected with 422
    for bad_dur in [0, -1, -30]:
        res_bad = client.post("/tasks", json={
            "name": f"Bad Task {bad_dur}",
            "difficulty": 3,
            "duration": bad_dur,
            "importance": 3,
        }, headers=headers)
        assert res_bad.status_code == 422, f"Expected 422 for duration {bad_dur}"

    # 2. Add availability for scheduling
    today = date.today()
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "17:00",
    }, headers=headers)

    # 3. Valid durations across various boundaries: 1m, 5m, 15m, 25m, 45m
    test_durations = [1, 5, 15, 25, 45]
    for dur in test_durations:
        create_res = client.post("/tasks", json={
            "name": f"Task {dur}m",
            "difficulty": 3,
            "duration": dur,
            "importance": 3,
        }, headers=headers)
        assert create_res.status_code == 200
        assert create_res.json()["task"]["duration"] == dur

    # 4. Generate schedule and verify tasks with duration < 30 are scheduled
    sched_res = client.get("/schedule", headers=headers)
    assert sched_res.status_code == 200
    sched_data = sched_res.json()
    scheduled_tasks = [t for t in sched_data["schedule"] if t.get("type") == "task"]
    scheduled_names = [t["task"] for t in scheduled_tasks]

    for dur in test_durations:
        assert f"Task {dur}m" in scheduled_names, f"Task {dur}m was unexpectedly omitted from schedule"


def test_session_refresh_and_renewal(isolated_client):
    client, test_db = isolated_client

    # 1. Register a user and verify refresh_token is returned
    reg_res = client.post("/auth/register", json={
        "username": "renewal_user",
        "password": "Password12345!",
        "email": "renewal@example.com",
    })
    assert reg_res.status_code == 200
    reg_data = reg_res.json()
    assert "access_token" in reg_data
    assert "refresh_token" in reg_data
    assert reg_data["refresh_token"] is not None

    user_id = reg_data["user"]["id"]
    refresh_token = reg_data["refresh_token"]

    # 2. Renew session via POST /auth/refresh
    refresh_res = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_res.status_code == 200
    new_data = refresh_res.json()
    assert "access_token" in new_data
    assert "refresh_token" in new_data
    assert new_data["access_token"] != ""
    new_access_token = new_data["access_token"]

    # Verify the new access token can make authenticated requests
    new_headers = {"Authorization": f"Bearer {new_access_token}"}
    me_res = client.get("/auth/me", headers=new_headers)
    assert me_res.status_code == 200
    assert me_res.json()["username"] == "renewal_user"

    # 3. Calling POST /auth/logout invalidates refresh tokens (server-side token version increment)
    logout_res = client.post("/auth/logout", headers=new_headers)
    assert logout_res.status_code == 200

    # Attempting refresh with the old refresh token must now fail with 401
    revoked_res = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert revoked_res.status_code == 401
    assert "revoked" in revoked_res.json()["detail"].lower()

    # 4. Expired refresh token rejection
    expired_refresh_token = auth.create_refresh_token(
        user_id=user_id,
        username="renewal_user",
        token_version=2,
        expires_delta=timedelta(seconds=-10),
    )
    exp_res = client.post("/auth/refresh", json={"refresh_token": expired_refresh_token})
    assert exp_res.status_code == 401
    assert "expired" in exp_res.json()["detail"].lower()
