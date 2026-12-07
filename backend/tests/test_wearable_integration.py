from datetime import date, datetime, time
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from fastapi.testclient import TestClient

import main
from main import app
from routes import tasks as task_routes
from services import auth, db, scheduler, state as state_module


FIXED_DATE = date(2026, 12, 5)


@pytest.fixture
def wearable_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "wearable_snapshot.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    fixed_dt = datetime.combine(FIXED_DATE, time(10, 0))
    fixed_now = lambda: fixed_dt

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_dt

    monkeypatch.setattr(scheduler, "_local_now", fixed_now)
    monkeypatch.setattr(task_routes, "_local_now", fixed_now)
    monkeypatch.setattr(main, "_local_now", fixed_now)
    monkeypatch.setattr(state_module, "datetime", FrozenDateTime)
    state_module.set_active_db_path(test_db)
    db.init_db(test_db)
    client = TestClient(app)
    try:
        yield client, test_db
    finally:
        state_module.set_active_db_path(None)


def _create_user_headers(test_db: Path, username: str):
    user_id = db.create_user(
        username=username,
        email=f"{username}@example.com",
        hashed_password=auth.password_hash.hash("Password12345!"),
        db_path=test_db,
    )
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1)
    return user_id, {"Authorization": f"Bearer {token}"}


def test_wearable_snapshot_lifecycle_persistence_and_biological_state(wearable_client):
    client, test_db = wearable_client
    user_id, headers = _create_user_headers(test_db, "wearable_user")

    empty_get = client.get("/wearable-data", headers=headers)
    assert empty_get.status_code == 200
    assert empty_get.json() == {"message": "No wearable data available"}

    initial_bio = client.get("/biological-state", headers=headers)
    assert initial_bio.status_code == 200
    assert initial_bio.json()["has_wearable_snapshot"] is False
    assert initial_bio.json()["wearable_energy"] == initial_bio.json()["current_energy"]

    client.post("/energy", json={"level": 2}, headers=headers)

    high_snapshot = {
        "sleep_hours": 8.2,
        "resting_heart_rate": 56,
        "hrv": 68.5,
        "steps": 9500,
        "active_minutes": 50,
    }
    save_res = client.post("/wearable-data", json=high_snapshot, headers=headers)
    assert save_res.status_code == 200, save_res.text
    assert save_res.json()["data"] == high_snapshot

    get_res = client.get("/wearable-data", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json() == high_snapshot

    reloaded_state = state_module.UserState.load(user_id=user_id, db_path=test_db)
    assert reloaded_state.wearable_data is not None
    assert reloaded_state.wearable_data.model_dump() == high_snapshot

    bio_after_save = client.get("/biological-state", headers=headers)
    assert bio_after_save.status_code == 200
    bio_json = bio_after_save.json()
    assert bio_json["has_wearable_snapshot"] is True
    assert bio_json["wearable_energy"] == 5
    # At 10:00 circadian_energy == 5, manual == 2, wearable == 5 -> round((2+5+5)/3) = 4
    assert bio_json["effective_energy"] == 4

    sched_after_save = client.get("/schedule", headers=headers)
    assert sched_after_save.status_code == 200
    assert sched_after_save.json()["wearable_energy"] == 5
    assert sched_after_save.json()["effective_energy"] == 4

    # Updating overwrites prior snapshot
    low_snapshot = {
        "sleep_hours": 5.0,
        "resting_heart_rate": 72,
        "hrv": 30.0,
        "steps": 2500,
        "active_minutes": 10,
    }
    update_res = client.post("/wearable-data", json=low_snapshot, headers=headers)
    assert update_res.status_code == 200
    assert client.get("/wearable-data", headers=headers).json() == low_snapshot
    assert client.get("/biological-state", headers=headers).json()["wearable_energy"] == 1

    # Clearing removes persisted setting and restores fallback
    del_res = client.delete("/wearable-data", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json() == {"message": "Wearable snapshot cleared"}
    assert client.get("/wearable-data", headers=headers).json() == {"message": "No wearable data available"}
    assert db.get_setting("wearable_data", user_id=user_id, db_path=test_db) is None

    bio_after_clear = client.get("/biological-state", headers=headers)
    assert bio_after_clear.status_code == 200
    assert bio_after_clear.json()["has_wearable_snapshot"] is False
    assert bio_after_clear.json()["wearable_energy"] == 2

    sched_after_clear = client.get("/schedule", headers=headers)
    assert sched_after_clear.status_code == 200
    assert sched_after_clear.json()["wearable_energy"] == 2


def test_wearable_snapshot_is_isolated_per_user(wearable_client):
    client, test_db = wearable_client
    _, user_one_headers = _create_user_headers(test_db, "wearable_user_one")
    _, user_two_headers = _create_user_headers(test_db, "wearable_user_two")

    snapshot_one = {
        "sleep_hours": 8.0,
        "resting_heart_rate": 58,
        "hrv": 60.0,
        "steps": 8000,
        "active_minutes": 40,
    }
    snapshot_two = {
        "sleep_hours": 6.5,
        "resting_heart_rate": 68,
        "hrv": 42.0,
        "steps": 4000,
        "active_minutes": 20,
    }

    assert client.post("/wearable-data", json=snapshot_one, headers=user_one_headers).status_code == 200
    assert client.get("/wearable-data", headers=user_two_headers).json() == {"message": "No wearable data available"}
    assert client.get("/biological-state", headers=user_two_headers).json()["has_wearable_snapshot"] is False

    assert client.post("/wearable-data", json=snapshot_two, headers=user_two_headers).status_code == 200
    assert client.delete("/wearable-data", headers=user_one_headers).status_code == 200

    assert client.get("/wearable-data", headers=user_one_headers).json() == {"message": "No wearable data available"}
    assert client.get("/wearable-data", headers=user_two_headers).json() == snapshot_two


@pytest.mark.parametrize(
    "invalid_payload",
    [
        {"sleep_hours": -0.5, "resting_heart_rate": 60, "hrv": 50, "steps": 5000, "active_minutes": 30},
        {"sleep_hours": 24.5, "resting_heart_rate": 60, "hrv": 50, "steps": 5000, "active_minutes": 30},
        {"sleep_hours": 7.5, "resting_heart_rate": 0, "hrv": 50, "steps": 5000, "active_minutes": 30},
        {"sleep_hours": 7.5, "resting_heart_rate": 60, "hrv": -1, "steps": 5000, "active_minutes": 30},
        {"sleep_hours": 7.5, "resting_heart_rate": 60, "hrv": 50, "steps": -10, "active_minutes": 30},
        {"sleep_hours": 7.5, "resting_heart_rate": 60, "hrv": 50, "steps": 5000, "active_minutes": -1},
        {"sleep_hours": 7.5},
    ],
)
def test_wearable_snapshot_validation_rejects_invalid_inputs(wearable_client, invalid_payload):
    client, test_db = wearable_client
    _, headers = _create_user_headers(test_db, "wearable_validation")

    res = client.post("/wearable-data", json=invalid_payload, headers=headers)
    assert res.status_code == 422
    assert client.get("/wearable-data", headers=headers).json() == {"message": "No wearable data available"}


def test_wearable_snapshot_preserves_scheduling_invariants(wearable_client):
    client, test_db = wearable_client
    _, headers = _create_user_headers(test_db, "wearable_sched_invariants")

    client.post(
        "/availability",
        json={"date": FIXED_DATE.isoformat(), "start_time": "10:00", "end_time": "13:00"},
        headers=headers,
    )
    t_res = client.post(
        "/tasks",
        json={
            "name": "Deep design review",
            "difficulty": 4,
            "duration": 60,
            "importance": 4,
            "deadline": FIXED_DATE.isoformat(),
        },
        headers=headers,
    )
    assert t_res.status_code == 200
    task_id = t_res.json()["task"]["id"]

    res_place = client.post(
        f"/tasks/{task_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "11:00"},
        headers=headers,
    )
    assert res_place.status_code == 200

    client.post(
        "/wearable-data",
        json={
            "sleep_hours": 8.0,
            "resting_heart_rate": 58,
            "hrv": 60.0,
            "steps": 8000,
            "active_minutes": 40,
        },
        headers=headers,
    )
    sched = client.get("/schedule", headers=headers).json()
    today_entry = next(d for d in sched["days"] if d["date"] == FIXED_DATE.isoformat())
    placed = next(item for item in today_entry["schedule"] if item.get("task_id") == task_id)
    assert (placed["start_time"], placed["end_time"]) == ("11:00", "12:00")
    assert placed["is_manual"] is True
    assert sched["wearable_energy"] == 5
