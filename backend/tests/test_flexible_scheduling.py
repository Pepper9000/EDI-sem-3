from datetime import date, datetime, time, timedelta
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
    DEFAULT_END_OF_DAY,
    DEFAULT_START_OF_DAY,
    Feedback,
    TimeBlock,
)
from routes import tasks as task_routes
from services import auth, db, scheduler, state as state_module, time_preferences


FIXED_DATE = date(2026, 12, 8)


@pytest.fixture
def flex_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "m12_flexible.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    fixed_now = lambda: datetime.combine(FIXED_DATE, time(5, 30))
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


def _create_user_headers(test_db: Path, username: str) -> tuple[int, dict[str, str]]:
    user_id = db.create_user(
        username=username,
        email=f"{username}@example.com",
        hashed_password=auth.password_hash.hash("Password12345!"),
        db_path=test_db,
    )
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1)
    return user_id, {"Authorization": f"Bearer {token}"}


def test_start_of_day_defaults_validation_and_corrupted_db_fallback(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_bounds_user")

    res_default = client.get("/settings", headers=headers)
    assert res_default.status_code == 200
    assert res_default.json()["start_of_day"] == DEFAULT_START_OF_DAY
    assert res_default.json()["end_of_day"] == DEFAULT_END_OF_DAY

    # Valid update
    res_ok = client.put(
        "/settings",
        json={"start_of_day": "05:30", "end_of_day": "21:30"},
        headers=headers,
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["start_of_day"] == "05:30"
    assert res_ok.json()["end_of_day"] == "21:30"

    # Cross-field and range validation
    for bad in (
        {"start_of_day": "17:00"},
        {"start_of_day": "bad-time"},
        {"start_of_day": "22:00", "end_of_day": "18:00"},
    ):
        assert client.put("/settings", json=bad, headers=headers).status_code == 422

    # Corrupted persisted settings fall back safely without crashing /settings or /schedule
    db.set_setting("start_of_day", "23:00", user_id=user_id, db_path=test_db)
    db.set_setting("end_of_day", "12:00", user_id=user_id, db_path=test_db)
    reloaded = client.get("/settings", headers=headers)
    assert reloaded.status_code == 200
    assert reloaded.json()["start_of_day"] == DEFAULT_START_OF_DAY
    assert reloaded.json()["end_of_day"] == DEFAULT_END_OF_DAY
    assert client.get("/schedule", headers=headers).status_code == 200


def test_task_deadlines_reject_historical_dates_and_manual_moves_reject_past_times(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_task_date_validation")
    historical = client.post(
        "/tasks",
        json={"name": "Historical", "difficulty": 2, "duration": 30, "importance": 2, "deadline": "1980-01-01"},
        headers=headers,
    )
    assert historical.status_code == 422

    task = client.post(
        "/tasks",
        json={"name": "Current", "difficulty": 2, "duration": 30, "importance": 2},
        headers=headers,
    ).json()["task"]
    past_move = client.post(
        f"/tasks/{task['id']}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "05:15"},
        headers=headers,
    )
    assert past_move.status_code == 400
    assert "past" in past_move.json()["detail"].lower()


def test_manual_long_task_is_split_around_explicit_recovery_break(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_manual_recovery")
    task = client.post(
        "/tasks",
        json={"name": "Long manual session", "difficulty": 2, "duration": 180, "importance": 3, "deadline": FIXED_DATE.isoformat()},
        headers=headers,
    ).json()["task"]

    moved = client.post(
        f"/tasks/{task['id']}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert moved.status_code == 200
    assert moved.json()["end_time"] == "12:15"

    payload = client.get("/schedule", headers=headers).json()
    day = next(day for day in payload["days"] if day["date"] == FIXED_DATE.isoformat())
    task_parts = [entry for entry in day["schedule"] if entry.get("type") == "task" and entry.get("task_id") == task["id"]]
    breaks = [entry for entry in day["schedule"] if entry.get("type") == "break"]
    assert [(part["start_time"], part["end_time"], part["duration"]) for part in task_parts] == [
        ("09:00", "10:30", 90), ("10:45", "12:15", 90)
    ]
    assert any(item["start_time"] == "10:30" and item["end_time"] == "10:45" for item in breaks)
    assert sum(part["duration"] for part in task_parts) == 180


def test_zero_preferred_hours_schedules_inside_waking_bounds_and_avoids_hard_blocks(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_zero_pref_user")
    client.put("/settings", json={"start_of_day": "07:00", "end_of_day": "21:00"}, headers=headers)

    # Zero availability windows defined; add a busy block mid-day
    db.add_time_block(
        TimeBlock(date=FIXED_DATE, start_time="10:00", end_time="14:00", type="busy"),
        user_id=user_id,
        db_path=test_db,
    )
    task_id = client.post(
        "/tasks",
        json={"name": "Flexible Task", "difficulty": 3, "duration": 60, "importance": 4, "deadline": FIXED_DATE.isoformat()},
        headers=headers,
    ).json()["task"]["id"]

    sched = client.get("/schedule", headers=headers)
    assert sched.status_code == 200
    payload = sched.json()
    assert payload["start_of_day"] == "07:00"
    assert payload["end_of_day"] == "21:00"
    assert payload["unscheduled_tasks"] == []

    slot = next(
        item for day in payload["days"] for item in day["schedule"]
        if item.get("type") == "task" and item.get("task_id") == task_id
    )
    assert slot["start_time"] >= "07:00"
    assert slot["end_time"] <= "21:00"
    # Never overlaps [10:00, 14:00)
    assert slot["end_time"] <= "10:00" or slot["start_time"] >= "14:00"
    # Zero Preferred Hours configured -> outside_preferred_hours stays False
    assert slot["outside_preferred_hours"] is False


def test_preferred_hours_are_soft_preference_never_hard_wall_or_deadline_blocker(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_soft_pref_user")
    today_str = FIXED_DATE.isoformat()
    tomorrow_str = (FIXED_DATE + timedelta(days=1)).isoformat()

    # Define a single narrow Preferred Hours window: today 15:00-16:00
    assert client.post(
        "/availability",
        json={"date": today_str, "start_time": "15:00", "end_time": "16:00"},
        headers=headers,
    ).status_code == 200

    # Two 60m tasks due today: first gets 15:00-16:00 Preferred Hours, second overflows safely into waking hours!
    t1 = client.post(
        "/tasks",
        json={"name": "Preferred Fit", "difficulty": 3, "duration": 60, "importance": 5, "deadline": today_str},
        headers=headers,
    ).json()["task"]["id"]
    t2 = client.post(
        "/tasks",
        json={"name": "Overflow Waking Task", "difficulty": 3, "duration": 60, "importance": 3, "deadline": today_str},
        headers=headers,
    ).json()["task"]["id"]

    payload = client.get("/schedule", headers=headers).json()
    items = {
        item["task_id"]: item
        for day in payload["days"] for item in day["schedule"]
        if item.get("type") == "task"
    }
    assert items[t1]["date"] == today_str
    assert (items[t1]["start_time"], items[t1]["end_time"]) == ("15:00", "16:00")
    assert items[t1]["outside_preferred_hours"] is False
    assert items[t1]["preferred_hours_overlap"] == 1.0

    # Second task still gets scheduled today outside 15:00-16:00 instead of failing!
    assert items[t2]["date"] == today_str
    assert items[t2]["start_time"] >= "06:00"
    assert items[t2]["end_time"] <= "22:00"
    assert items[t2]["outside_preferred_hours"] is True
    assert "outside your preferred hours" in items[t2]["explanation"].lower()

    # Now verify urgent today deadline beats tomorrow's Preferred Hours
    client.delete("/tasks", headers=headers)
    client.delete("/availability", headers=headers)
    client.post("/availability", json={"date": tomorrow_str, "start_time": "10:00", "end_time": "12:00"}, headers=headers)
    urgent_id = client.post(
        "/tasks",
        json={"name": "Urgent Today Outside Pref", "difficulty": 4, "duration": 60, "importance": 5, "deadline": today_str},
        headers=headers,
    ).json()["task"]["id"]
    urgent_payload = client.get("/schedule", headers=headers).json()
    u_slot = next(item for day in urgent_payload["days"] for item in day["schedule"] if item.get("task_id") == urgent_id)
    assert u_slot["date"] == today_str


def test_smooth_early_morning_discouragement_allows_forced_morning_deadline(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_early_morning_user")

    # 1. With full waking day open, task naturally avoids 06:00-08:30 early post-wake hours
    t_flex = client.post(
        "/tasks",
        json={"name": "Daytime Focus", "difficulty": 3, "duration": 60, "importance": 4, "deadline": FIXED_DATE.isoformat()},
        headers=headers,
    ).json()["task"]["id"]
    sched1 = client.get("/schedule", headers=headers).json()
    slot1 = next(item for day in sched1["days"] for item in day["schedule"] if item.get("task_id") == t_flex)
    assert slot1["start_time"] >= "09:00"

    # 2. Block 08:30-22:00 with a busy block -> early morning 06:00-08:30 is NOT banned and saves today's deadline!
    db.add_time_block(
        TimeBlock(date=FIXED_DATE, start_time="08:30", end_time="22:00", type="busy"),
        user_id=user_id,
        db_path=test_db,
    )
    sched2 = client.get("/schedule", headers=headers).json()
    slot2 = next(item for day in sched2["days"] for item in day["schedule"] if item.get("task_id") == t_flex)
    assert slot2["date"] == FIXED_DATE.isoformat()
    assert slot2["start_time"] >= "06:00"
    assert slot2["end_time"] <= "08:30"
    assert "early waking" in slot2["explanation"].lower()


def test_bayesian_feedback_time_learning_requires_minimum_records_and_adapts_cleanly(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_feedback_learn_user")

    # Fewer than MIN_OBSERVATIONS_FOR_ADAPTATION (3): does NOT flip prior
    for idx in range(time_preferences.MIN_OBSERVATIONS_FOR_ADAPTATION - 1):
        db.add_feedback(
            Feedback(
                task_name=f"Early Sample {idx}",
                energy=4,
                difficulty=3,
                duration=45,
                completed=True,
                on_time=True,
                rating=5,
                completion_status="completed",
                timing_feedback="good_time",
                scheduled_start_time="06:30",
            ),
            user_id=user_id,
            db_path=test_db,
        )

    state_before = state_module.UserState.load(user_id, test_db)
    prof_before = time_preferences.build_time_of_day_preference_profile(state_before)
    assert prof_before.adaptive_active is False
    assert len(prof_before.observations) == time_preferences.MIN_OBSERVATIONS_FOR_ADAPTATION - 1
    assert prof_before.score_interval(390, 450) < 0  # still cautious prior before threshold

    # Add remaining early-bird positive outcomes + later afternoon negative outcomes
    for idx in range(3):
        db.add_feedback(
            Feedback(
                task_name=f"Early Bird {idx}",
                energy=5,
                difficulty=4,
                duration=60,
                completed=True,
                on_time=True,
                rating=5,
                completion_status="completed",
                timing_feedback="good_time",
                scheduled_start_time="06:15",
            ),
            user_id=user_id,
            db_path=test_db,
        )
    for idx in range(3):
        db.add_feedback(
            Feedback(
                task_name=f"Midday Slump {idx}",
                energy=2,
                difficulty=3,
                duration=60,
                completed=False,
                on_time=False,
                rating=1,
                completion_status="skipped",
                timing_feedback="too_late",
                scheduled_start_time="15:00",
            ),
            user_id=user_id,
            db_path=test_db,
        )

    state_after = state_module.UserState.load(user_id, test_db)
    prof_after = time_preferences.build_time_of_day_preference_profile(state_after)
    assert prof_after.adaptive_active is True
    assert prof_after.score_interval(360, 420) > prof_before.score_interval(360, 420)
    assert prof_after.score_interval(360, 420) > prof_after.score_interval(900, 960)

    sched = client.get("/schedule", headers=headers).json()
    assert sched["time_preference_profile"]["mode"] == "adaptive"
    assert sched["time_preference_profile"]["sample_size"] == 8


def test_boundary_conflicts_reported_and_reschedule_enforces_start_of_day(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_conflict_user")

    task_id = client.post(
        "/tasks",
        json={"name": "Early Manual Task", "difficulty": 3, "duration": 60, "importance": 4, "deadline": FIXED_DATE.isoformat()},
        headers=headers,
    ).json()["task"]["id"]

    # Place at 06:30 under default 06:00 start_of_day
    assert client.post(
        f"/tasks/{task_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "06:30"},
        headers=headers,
    ).status_code == 200

    # Also store a fixed external Google task at 05:30-06:15
    db.reconcile_google_imported_tasks(
        user_id,
        [
            {
                "google_task_id": "gcal-early",
                "title": "Global Sync Call",
                "scheduled_date": FIXED_DATE.isoformat(),
                "scheduled_start_time": "05:30",
                "scheduled_end_time": "06:15",
                "time_precision": "fixed_time",
            }
        ],
        synced_at_iso=datetime.combine(FIXED_DATE, time(5, 30)).isoformat(),
        db_path=test_db,
    )

    # Tighten start_of_day to 08:00 -> both placements are flagged safely in boundary_conflicts
    assert client.put("/settings", json={"start_of_day": "08:00"}, headers=headers).status_code == 200
    sched = client.get("/schedule", headers=headers)
    assert sched.status_code == 200
    conflicts = sched.json()["boundary_conflicts"]
    conflict_names = {c["task"] for c in conflicts}
    assert {"Early Manual Task", "Global Sync Call"} <= conflict_names

    # Moving a task before start_of_day (08:00) is rejected with HTTP 400
    bad_move = client.post(
        f"/tasks/{task_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "07:00"},
        headers=headers,
    )
    assert bad_move.status_code == 400
    assert "start of day" in bad_move.json()["detail"].lower()


def test_google_tasks_edi_fallback_schedules_flexibly_across_waking_day(flex_client):
    client, test_db = flex_client
    user_id, headers = _create_user_headers(test_db, "m12_gcal_fallback_user")

    # Zero Preferred Hours windows; one Google Calendar date-only task due tomorrow
    tomorrow = FIXED_DATE + timedelta(days=1)
    db.reconcile_google_imported_tasks(
        user_id,
        [
            {
                "google_task_id": "gtask-flex",
                "title": "Review Draft Deck",
                "due_date": tomorrow.isoformat(),
                "time_precision": "date_only",
            }
        ],
        synced_at_iso=datetime.combine(FIXED_DATE, time(5, 30)).isoformat(),
        db_path=test_db,
    )

    payload = client.get("/schedule", headers=headers).json()
    placed = next(
        item for day in payload["days"] for item in day["schedule"]
        if item.get("type") == "task" and item.get("original_task_name", item.get("task")) == "Review Draft Deck"
    )
    assert placed["read_only"] is True
    assert placed["placement_source"] == "edi_fallback"
    assert placed["is_edi_fallback"] is True
    assert placed["start_time"] >= "06:00"
    assert placed["end_time"] <= "22:00"
    assert placed["date"] <= tomorrow.isoformat()
