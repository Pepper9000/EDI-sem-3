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
from models.schemas import (
    DEFAULT_CONTINUOUS_WORK_MINUTES,
    DEFAULT_END_OF_DAY,
    DEFAULT_RECOVERY_BREAK_MINUTES,
    DEFAULT_START_OF_DAY,
    TimeBlock,
)
from routes import tasks as task_routes
from services import auth, db, scheduler, state as state_module


FIXED_DATE = date(2026, 12, 5)


@pytest.fixture
def settings_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "user_settings.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    fixed_now = lambda: datetime.combine(FIXED_DATE, time(8, 0))
    monkeypatch.setattr(scheduler, "_local_now", fixed_now)
    monkeypatch.setattr(task_routes, "_local_now", fixed_now)
    monkeypatch.setattr(main, "_local_now", fixed_now)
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


def _add_availability(client, headers, start_time="09:00", end_time="11:00"):
    response = client.post(
        "/availability",
        json={
            "date": FIXED_DATE.isoformat(),
            "start_time": start_time,
            "end_time": end_time,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _isolate_capacity_window(client, headers, test_db, user_id, start_time="09:00", end_time="11:00", day_start="06:00", day_end="22:00"):
    _add_availability(client, headers, start_time=start_time, end_time=end_time)
    if day_start < start_time:
        db.add_time_block(
            TimeBlock(date=FIXED_DATE, start_time=day_start, end_time=start_time, type="busy"),
            user_id=user_id,
            db_path=test_db,
        )
    if end_time < day_end:
        db.add_time_block(
            TimeBlock(date=FIXED_DATE, start_time=end_time, end_time=day_end, type="busy"),
            user_id=user_id,
            db_path=test_db,
        )


def _add_task(client, headers, name, duration, deadline=FIXED_DATE):
    response = client.post(
        "/tasks",
        json={
            "name": name,
            "difficulty": 3,
            "duration": duration,
            "importance": 3,
            "deadline": deadline.isoformat() if deadline else None,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["task"]["id"]


def _schedule_payload(client, headers):
    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _day_schedule(client, headers):
    payload = _schedule_payload(client, headers)
    return next(
        day
        for day in payload["days"]
        if day["date"] == FIXED_DATE.isoformat()
    )


def test_missing_recovery_settings_keep_default_behavior(settings_client):
    client, test_db = settings_client
    user_id, headers = _create_user_headers(test_db, "settings_legacy_defaults")

    settings_response = client.get("/settings", headers=headers)
    assert settings_response.status_code == 200
    assert settings_response.json()["continuous_work_minutes"] == DEFAULT_CONTINUOUS_WORK_MINUTES
    assert settings_response.json()["recovery_break_minutes"] == DEFAULT_RECOVERY_BREAK_MINUTES
    assert db.get_setting("continuous_work_minutes", user_id=user_id, db_path=test_db) is None

    _isolate_capacity_window(client, headers, test_db, user_id)
    task_id = _add_task(client, headers, "Default recovery deadline", 110)
    payload = _schedule_payload(client, headers)
    day = next(day for day in payload["days"] if day["date"] == FIXED_DATE.isoformat())

    assert day["available_minutes"] == 105
    assert any(item["task_id"] == task_id for item in payload["unscheduled_tasks"])


def test_settings_are_persistent_and_isolated_per_user(settings_client):
    client, test_db = settings_client
    user_one_id, user_one_headers = _create_user_headers(test_db, "settings_user_one")
    _, user_two_headers = _create_user_headers(test_db, "settings_user_two")
    update = {
        "start_of_day": "06:30",
        "end_of_day": "21:30",
        "continuous_work_minutes": 75,
        "recovery_break_minutes": 10,
    }

    response = client.put("/settings", json=update, headers=user_one_headers)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "message": "Settings updated",
        **update,
        "email_reminders": False,
        "timezone": "UTC",
    }
    assert client.get("/settings", headers=user_one_headers).json() == {
        **update,
        "email_reminders": False,
        "timezone": "UTC",
    }
    assert client.get("/settings", headers=user_two_headers).json() == {
        "start_of_day": DEFAULT_START_OF_DAY,
        "end_of_day": DEFAULT_END_OF_DAY,
        "continuous_work_minutes": DEFAULT_CONTINUOUS_WORK_MINUTES,
        "recovery_break_minutes": DEFAULT_RECOVERY_BREAK_MINUTES,
        "email_reminders": False,
        "timezone": "UTC",
    }
    assert db.get_setting(
        "recovery_break_minutes",
        user_id=user_one_id,
        db_path=test_db,
    ) == "10"


@pytest.mark.parametrize(
    "update",
    [
        {"continuous_work_minutes": 29},
        {"continuous_work_minutes": 241},
        {"recovery_break_minutes": 4},
        {"recovery_break_minutes": 61},
        {"start_of_day": "17:00"},
        {"start_of_day": "25:00"},
        {"end_of_day": "16:59"},
        {"end_of_day": "25:00"},
        {},
    ],
)
def test_invalid_settings_are_rejected(settings_client, update):
    client, test_db = settings_client
    _, headers = _create_user_headers(test_db, "settings_validation")

    response = client.put("/settings", json=update, headers=headers)

    assert response.status_code == 422
    assert client.get("/settings", headers=headers).json() == {
        "start_of_day": DEFAULT_START_OF_DAY,
        "end_of_day": DEFAULT_END_OF_DAY,
        "continuous_work_minutes": DEFAULT_CONTINUOUS_WORK_MINUTES,
        "recovery_break_minutes": DEFAULT_RECOVERY_BREAK_MINUTES,
        "email_reminders": False,
        "timezone": "UTC",
    }


def test_custom_recovery_is_used_for_deadline_feasibility(settings_client):
    client, test_db = settings_client
    user_id, headers = _create_user_headers(test_db, "settings_custom_deadline")
    update = client.put(
        "/settings",
        json={"continuous_work_minutes": 60, "recovery_break_minutes": 10},
        headers=headers,
    )
    assert update.status_code == 200, update.text
    _isolate_capacity_window(client, headers, test_db, user_id)
    task_id = _add_task(client, headers, "Custom recovery deadline", 110)

    payload = _schedule_payload(client, headers)
    day = next(day for day in payload["days"] if day["date"] == FIXED_DATE.isoformat())
    sessions = [item for item in day["schedule"] if item.get("task_id") == task_id]
    breaks = [item for item in day["schedule"] if item.get("type") == "break"]

    assert day["available_minutes"] == 110
    assert sum(item["duration"] for item in sessions) == 110
    assert len(breaks) == 1
    assert breaks[0]["duration"] == 10
    assert breaks[0]["start_time"] == "10:00"
    assert not any(item["task_id"] == task_id for item in payload["unscheduled_tasks"])


def test_custom_recovery_respects_manual_placement_and_reflows_automatic_work(settings_client):
    client, test_db = settings_client
    _, headers = _create_user_headers(test_db, "settings_manual_reflow")
    update = client.put(
        "/settings",
        json={"continuous_work_minutes": 60, "recovery_break_minutes": 10},
        headers=headers,
    )
    assert update.status_code == 200, update.text
    _add_availability(client, headers, "09:00", "12:00")
    manual_id = _add_task(client, headers, "Fixed manual session", 60, deadline=None)
    automatic_id = _add_task(client, headers, "Automatic session", 60, deadline=None)
    placement = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert placement.status_code == 200, placement.text

    day = _day_schedule(client, headers)
    manual = next(item for item in day["schedule"] if item.get("task_id") == manual_id)
    automatic = next(item for item in day["schedule"] if item.get("task_id") == automatic_id)
    breaks = [item for item in day["schedule"] if item.get("type") == "break"]

    assert manual["is_manual"] is True
    assert (manual["start_time"], manual["end_time"]) == ("09:00", "10:00")
    assert automatic["is_manual"] is False
    assert automatic["start_time"] == "10:10"
    assert len(breaks) == 1
    assert breaks[0]["duration"] == 10
