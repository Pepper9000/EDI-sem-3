from datetime import date, datetime, time, timedelta
from pathlib import Path
import sqlite3
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from main import app
from models.schemas import Availability, DailyCheckIn, Task, TimeBlock
from routes import availability as availability_routes, readiness as readiness_routes, tasks as task_routes
from services import auth, db, scheduler
from services import state as state_module

client = TestClient(app)

TEST_SECRET = "test-secret-key-32-chars-long-minimum-size!!"
TEST_PLANNING_DATE = date(2026, 12, 5)


class FrozenDate(date):
    @classmethod
    def today(cls):
        return cls(TEST_PLANNING_DATE.year, TEST_PLANNING_DATE.month, TEST_PLANNING_DATE.day)


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.combine(TEST_PLANNING_DATE, time(8, 0), tzinfo=tz)


@pytest.fixture(autouse=True)
def use_temp_sqlite_db(tmp_path, monkeypatch):
    previous_db_path = state_module.active_db_path
    test_db = tmp_path / "test_dayplan.db"
    monkeypatch.setitem(globals(), "date", FrozenDate)
    monkeypatch.setitem(globals(), "datetime", FrozenDateTime)
    planning_date = TEST_PLANNING_DATE
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    monkeypatch.setenv("DAYPLAN_TESTING", "1")
    monkeypatch.setenv("DAYPLAN_JWT_SECRET", TEST_SECRET)
    monkeypatch.setattr(
        scheduler,
        "_local_now",
        lambda: datetime.combine(planning_date, time(8, 0)),
    )
    monkeypatch.setattr(
        task_routes,
        "_local_now",
        lambda: datetime.combine(planning_date, time(8, 0)),
    )
    monkeypatch.setattr(availability_routes, "date", FrozenDate)
    monkeypatch.setattr(availability_routes, "datetime", FrozenDateTime)
    monkeypatch.setattr(readiness_routes, "dt_date", FrozenDate)
    monkeypatch.setattr(readiness_routes, "datetime", FrozenDateTime)
    monkeypatch.setattr(state_module, "date", FrozenDate)
    monkeypatch.setattr(state_module, "datetime", FrozenDateTime)
    from services.limiter import limiter
    limiter.reset()
    auth.reset_jwt_secret_cache()
    state_module.init_state(test_db)
    token = auth.create_access_token(user_id=db.LEGACY_OWNER_ID, username="legacy_owner", secret=TEST_SECRET)
    client.headers["Authorization"] = f"Bearer {token}"
    try:
        yield
    finally:
        client.headers.pop("Authorization", None)
        state_module.set_active_db_path(previous_db_path)
        auth.reset_jwt_secret_cache()
        limiter.reset()


def _isolate_test_api_windows(
    windows_by_date: dict[date, list[tuple[str, str]]],
    horizon_days: int = 7,
    day_start: str = "06:00",
    day_end: str = "22:00",
) -> None:
    """Block waking hours outside the given windows in test_api.py so legacy capacity bounds hold under M12."""
    planning_start = date.today()
    for offset in range(horizon_days):
        d = planning_start + timedelta(days=offset)
        day_windows = sorted(windows_by_date.get(d, []))
        for s_str, e_str in day_windows:
            client.post("/availability", json={"date": d.isoformat(), "start_time": s_str, "end_time": e_str})
        cursor = day_start
        for s_str, e_str in day_windows:
            if s_str > cursor:
                db.add_time_block(TimeBlock(date=d, start_time=cursor, end_time=s_str, type="busy"), db_path=state_module.active_db_path)
            if e_str > cursor:
                cursor = e_str
        if cursor < day_end:
            db.add_time_block(TimeBlock(date=d, start_time=cursor, end_time=day_end, type="busy"), db_path=state_module.active_db_path)


def test_energy_round_trip():
    response = client.post("/energy", json={"level": 4})
    assert response.status_code == 200
    data = response.json()
    assert data["energy"] == 4

    response = client.get("/energy")
    assert response.status_code == 200
    assert response.json()["energy"] == 4


def test_schedule_response_is_structured_and_explainable():
    client.delete("/tasks")
    client.delete("/availability")
    client.post("/tasks", json={
        "name": "Deep Work",
        "difficulty": 5,
        "duration": 60,
        "importance": 5,
        "deadline": date.today().isoformat()
    })
    client.post("/availability", json={
        "date": date.today().isoformat(),
        "start_time": "09:00",
        "end_time": "12:00"
    })

    response = client.get("/schedule")
    assert response.status_code == 200
    payload = response.json()
    assert "schedule" in payload
    assert isinstance(payload["schedule"], list)
    assert payload["schedule"]
    assert "reason" in payload["schedule"][0]


def test_ml_status_reports_collecting_feedback_when_data_is_insufficient():
    client.delete("/feedback")
    response = client.get("/ml-status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] in {"collecting_feedback", "ready"}


def test_schedule_does_not_overlap_tasks_in_same_availability_window():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    client.post("/tasks", json={
        "name": "Task One",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
        "deadline": date.today().isoformat()
    })
    client.post("/tasks", json={
        "name": "Task Two",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
        "deadline": date.today().isoformat()
    })
    client.post("/availability", json={
        "date": date.today().isoformat(),
        "start_time": "09:00",
        "end_time": "12:00"
    })

    response = client.get("/schedule")
    assert response.status_code == 200
    scheduled = [item for item in response.json()["schedule"] if item.get("type") == "task"]

    assert len(scheduled) >= 2
    intervals = [(item["start_minute"], item["end_minute"]) for item in scheduled]
    for i in range(len(intervals)):
        for j in range(i + 1, len(intervals)):
            first_start, first_end = intervals[i]
            second_start, second_end = intervals[j]
            assert first_end <= second_start or second_end <= first_start


def test_schedule_uses_multiple_windows_and_respects_configured_cutoff():
    today = date.today().isoformat()
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    client.put("/settings", json={"end_of_day": "20:30"})

    for name in ("Morning task", "Afternoon task"):
        client.post("/tasks", json={
            "name": name,
            "difficulty": 3,
            "duration": 60,
            "importance": 4,
            "deadline": today,
        })
    windows = [
        {"date": today, "start_time": "09:00", "end_time": "10:00"},
        {"date": today, "start_time": "14:00", "end_time": "15:00"},
    ]
    for window in windows:
        client.post("/availability", json=window)

    response = client.get("/schedule")
    assert response.status_code == 200
    schedule = response.json()
    slots = [entry for entry in schedule["schedule"] if entry["type"] == "task"]
    assert {entry["start_time"] for entry in slots} == {"09:00", "14:00"}
    assert all(entry["duration"] <= 15 for entry in schedule["schedule"] if entry["type"] == "break")
    assert schedule["end_of_day"] == "20:30"

    removed = client.delete("/availability/window", params=windows[0])
    assert removed.status_code == 200
    assert len(client.get("/availability").json()) == 1

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    client.put("/settings", json={"end_of_day": "22:00"})
    client.post("/tasks", json={
        "name": "Late task",
        "difficulty": 3,
        "duration": 90,
        "importance": 5,
        "deadline": today,
    })
    _isolate_test_api_windows({date.today(): [("21:00", "23:00")]}, horizon_days=1, day_end="23:00")

    cutoff_schedule = client.get("/schedule").json()
    assert not any(
        entry.get("type") == "task" and entry["end_time"] > "22:00"
        for entry in cutoff_schedule["schedule"]
    )
    assert cutoff_schedule["unscheduled_count"] == 1
    assert client.put("/settings", json={"end_of_day": "16:00"}).status_code == 422


def test_tasks_are_reported_unscheduled_when_no_availability_exists():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    client.post("/tasks", json={
        "name": "Needs a window",
        "difficulty": 2,
        "duration": 30,
        "importance": 3,
    })

    # Under M12, zero availability windows still schedules cleanly inside waking hours (preferring weekdays if today is a weekend)
    flex_schedule = client.get("/schedule").json()
    assert flex_schedule["unscheduled_count"] == 0
    assert any(
        item.get("type") == "task" and item["task"] == "Needs a window"
        for day in flex_schedule["days"]
        for item in day["schedule"]
    )

    # Blocking all waking hours with busy intervals yields zero free capacity and unscheduled output
    _isolate_test_api_windows({})
    schedule = client.get("/schedule").json()
    assert schedule["unscheduled_count"] == 1
    assert schedule["schedule"][0]["type"] == "unscheduled"
    assert schedule["schedule"][0]["task"] == "Needs a window"


def test_rich_feedback_is_stored_and_legacy_fields_remain_available():
    client.delete("/feedback")
    response = client.post("/feedback", json={
        "task_name": "Feedback test",
        "energy": 4,
        "difficulty": 3,
        "duration": 45,
        "completed": False,
        "completion_status": "partial",
        "difficulty_feedback": "about_right",
        "timing_feedback": "good_time",
        "energy_impact": "energized",
    })
    assert response.status_code == 200
    stored = client.get("/feedback").json()[0]
    assert stored["completed"] is False
    assert stored["completion_status"] == "partial"
    assert stored["difficulty_feedback"] == "about_right"
    assert stored["timing_feedback"] == "good_time"
    assert stored["energy_impact"] == "energized"
    assert stored["rating"] is None

    legacy = client.post("/feedback", json={
        "task_name": "Legacy feedback",
        "energy": 3,
        "difficulty": 2,
        "duration": 30,
        "completed": True,
        "on_time": True,
        "rating": 4,
    })
    assert legacy.status_code == 200
    assert client.get("/feedback").json()[1]["rating"] == 4


def test_three_hour_task_scheduled_across_today_and_tomorrow():
    today = date.today()
    tomorrow = today + timedelta(days=1)

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    client.post("/tasks", json={
        "name": "3-Hour Deep Project",
        "difficulty": 4,
        "duration": 180,
        "importance": 5,
    })

    _isolate_test_api_windows({
        today: [("09:00", "10:00")],
        tomorrow: [("12:00", "16:00")],
    })

    response = client.get("/schedule")
    assert response.status_code == 200
    payload = response.json()

    # Today's plan has Part 1 (60 mins)
    today_tasks = [item for item in payload["schedule"] if item.get("type") == "task"]
    assert len(today_tasks) == 1
    assert today_tasks[0]["task"] == "3-Hour Deep Project (Part 1)"
    assert today_tasks[0]["duration"] == 60
    assert today_tasks[0]["start_time"] == "09:00"
    assert today_tasks[0]["end_time"] == "10:00"

    # Tomorrow's plan has Parts 2 and 3 around the reserved recovery break
    tomorrow_response = client.get(f"/schedule?date={tomorrow.isoformat()}")
    assert tomorrow_response.status_code == 200
    tomorrow_payload = tomorrow_response.json()
    tomorrow_tasks = [item for item in tomorrow_payload["schedule"] if item.get("type") == "task"]
    assert len(tomorrow_tasks) == 2
    assert tomorrow_tasks[0]["task"] == "3-Hour Deep Project (Part 2)"
    assert tomorrow_tasks[0]["duration"] == 90
    assert tomorrow_tasks[0]["start_time"] == "12:00"
    assert tomorrow_tasks[0]["end_time"] == "13:30"
    assert tomorrow_tasks[1]["task"] == "3-Hour Deep Project (Part 3)"
    assert tomorrow_tasks[1]["duration"] == 30
    assert tomorrow_tasks[1]["start_time"] == "13:45"

    # Total duration scheduled equals 180 mins
    assert today_tasks[0]["duration"] + sum(item["duration"] for item in tomorrow_tasks) == 180

    # Days array in payload has the task on day 0 (today) and day 1 (tomorrow)
    days = payload["days"]
    assert len(days) == 7
    assert len([t for t in days[0]["schedule"] if t.get("type") == "task"]) == 1
    assert len([t for t in days[1]["schedule"] if t.get("type") == "task"]) == 2


def test_task_with_deadline_today_never_moved_to_tomorrow():
    today = date.today()
    tomorrow = today + timedelta(days=1)

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    client.post("/tasks", json={
        "name": "Urgent Due Today",
        "difficulty": 3,
        "duration": 180,
        "importance": 5,
        "deadline": today.isoformat(),
    })

    _isolate_test_api_windows({
        today: [("09:00", "10:00")],
        tomorrow: [("12:00", "16:00")],
    })

    response = client.get("/schedule")
    assert response.status_code == 200
    payload = response.json()

    # Must NOT be moved to tomorrow
    tomorrow_response = client.get(f"/schedule?date={tomorrow.isoformat()}")
    assert tomorrow_response.status_code == 200
    tomorrow_payload = tomorrow_response.json()
    tomorrow_tasks = [item for item in tomorrow_payload["schedule"] if item.get("type") == "task"]
    assert len(tomorrow_tasks) == 0

    # Must be reported unscheduled on today with clear deadline reason
    today_unscheduled = [item for item in payload["schedule"] if item.get("type") == "unscheduled"]
    assert len(today_unscheduled) == 1
    assert today_unscheduled[0]["task"] == "Urgent Due Today"
    assert "deadline prevents scheduling on future dates" in today_unscheduled[0]["reason"].lower()


def test_task_scheduled_within_duration_across_seven_day_horizon():
    today = date.today()

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    for i in range(5):
        client.post("/tasks", json={
            "name": f"Task {i + 1}",
            "difficulty": 3,
            "duration": 60,
            "importance": 4,
        })

    for i in range(7):
        d = today + timedelta(days=i)
        client.post("/availability", json={
            "date": d.isoformat(),
            "start_time": "09:00",
            "end_time": "11:00",
        })

    response = client.get("/schedule")
    assert response.status_code == 200
    payload = response.json()

    scheduled_minutes = {}
    for day in payload["days"]:
        for item in day["schedule"]:
            if item.get("type") == "task":
                scheduled_minutes[item["task_id"]] = scheduled_minutes.get(item["task_id"], 0) + item["duration"]

    # Sessions may be split around reserved recovery, but each task is scheduled once in total.
    assert len(scheduled_minutes) == 5
    assert all(duration == 60 for duration in scheduled_minutes.values())


def test_tasks_respect_availability_deadlines_cutoff_and_non_overlap():
    today = date.today()
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    client.put("/settings", json={"end_of_day": "21:00"})

    # Busy block on day 1 from 13:00 to 14:00
    d1 = today + timedelta(days=1)
    client.post("/time-blocks", json={
        "date": d1.isoformat(),
        "start_time": "13:00",
        "end_time": "14:00",
        "type": "busy",
    })

    client.post("/availability", json={
        "date": d1.isoformat(),
        "start_time": "12:00",
        "end_time": "16:00",
    })

    # Task 1: 60 mins, deadline day 1
    client.post("/tasks", json={
        "name": "Day 1 Task A",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
        "deadline": d1.isoformat(),
    })
    # Task 2: 60 mins, deadline day 1
    client.post("/tasks", json={
        "name": "Day 1 Task B",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
        "deadline": d1.isoformat(),
    })

    response = client.get(f"/schedule?date={d1.isoformat()}")
    assert response.status_code == 200
    d1_schedule = response.json()

    scheduled = [item for item in d1_schedule["schedule"] if item.get("type") == "task"]
    assert len(scheduled) == 2

    # Check non-overlap and busy block avoidance (13:00-14:00 is busy)
    for t in scheduled:
        assert t["start_time"] >= "12:00"
        assert t["end_time"] <= "21:00"
        assert not (t["start_time"] < "14:00" and t["end_time"] > "13:00")

    intervals = [(t["start_minute"], t["end_minute"]) for t in scheduled]
    assert intervals[0][1] <= intervals[1][0] or intervals[1][1] <= intervals[0][0]


def test_duplicate_or_overlapping_availability_windows_do_not_inflate_available_minutes():
    today = date.today()
    tomorrow = today + timedelta(days=1)

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Attempt to post duplicate windows
    res1 = client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "12:00",
        "end_time": "16:00",
    })
    assert res1.status_code == 200
    assert res1.json()["message"] == "Availability window added successfully"

    res2 = client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "12:00",
        "end_time": "16:00",
    })
    assert res2.status_code == 200
    assert "already exists" in res2.json()["message"]

    # Overlapping window: 14:00 to 18:00 extends 12:00-16:00 to 12:00-18:00 (6 hours = 360 mins)
    res3 = client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "14:00",
        "end_time": "18:00",
    })
    assert res3.status_code == 200

    # Ensure get_availability has only unique windows
    avail_list = client.get("/availability").json()
    assert len(avail_list) == 2
    # Isolate tomorrow to 12:00-18:00 so available_minutes measures the merged Preferred Hours span
    db.add_time_block(TimeBlock(date=tomorrow, start_time="06:00", end_time="12:00", type="busy"), db_path=state_module.active_db_path)
    db.add_time_block(TimeBlock(date=tomorrow, start_time="18:00", end_time="22:00", type="busy"), db_path=state_module.active_db_path)

    # Six hours of availability include three 15-minute recovery reservations.
    schedule_res = client.get(f"/schedule?date={tomorrow.isoformat()}")
    assert schedule_res.status_code == 200
    schedule_data = schedule_res.json()
    assert schedule_data["available_minutes"] == 315
    assert schedule_data["available_minutes"] == schedule_data["scheduled_minutes"] + schedule_data["unused_minutes"]


def test_task_only_fitting_on_day_eight_remains_unscheduled_with_clear_explanation():
    today = date.today()
    day_eight = today + timedelta(days=7)  # 8th calendar day

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    client.post("/tasks", json={
        "name": "Big Project",
        "difficulty": 4,
        "duration": 180,
        "importance": 5,
    })

    # Only available on day eight (days 0..6 are busy)
    _isolate_test_api_windows({})
    client.post("/availability", json={
        "date": day_eight.isoformat(),
        "start_time": "12:00",
        "end_time": "16:00",
    })

    response = client.get("/schedule")
    assert response.status_code == 200
    payload = response.json()

    assert len(payload["days"]) == 7
    assert payload["days"][-1]["date"] != day_eight.isoformat()

    # The task must be unscheduled
    assert payload["unscheduled_count"] == 1
    unscheduled_item = payload["schedule"][0]
    assert unscheduled_item["type"] == "unscheduled"
    assert "seven-day" in unscheduled_item["reason"].lower()


def test_tasks_and_availability_outside_horizon_not_deleted_or_silently_changed():
    today = date.today()
    day_ten = today + timedelta(days=10)
    day_twenty = today + timedelta(days=20)

    client.delete("/tasks")
    client.delete("/availability")

    client.post("/tasks", json={
        "name": "Far Future Task",
        "difficulty": 2,
        "duration": 60,
        "importance": 3,
        "deadline": day_twenty.isoformat(),
    })
    client.post("/availability", json={
        "date": day_ten.isoformat(),
        "start_time": "10:00",
        "end_time": "12:00",
    })

    client.get("/schedule")

    # Neither the task nor the availability window was deleted
    tasks = client.get("/tasks").json()
    assert any(t["name"] == "Far Future Task" for t in tasks)

    avail = client.get("/availability").json()
    assert any(w["date"] == day_ten.isoformat() for w in avail)


def test_selecting_date_shows_actual_schedule_and_statistics():
    today = date.today()
    day_three = today + timedelta(days=3)

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Add task for day 3
    client.post("/tasks", json={
        "name": "Midweek Review",
        "difficulty": 3,
        "duration": 90,
        "importance": 4,
    })

    # Availability only on day 3
    _isolate_test_api_windows({day_three: [("10:00", "13:00")]})

    # Today's view
    today_res = client.get("/schedule")
    assert today_res.status_code == 200
    today_data = today_res.json()
    assert today_data["date"] == today.isoformat()
    assert today_data["available_minutes"] == 0
    assert today_data["scheduled_minutes"] == 0
    assert today_data["unused_minutes"] == 0
    assert len(today_data["days"]) == 7

    # Day 3 view
    day3_res = client.get(f"/schedule?date={day_three.isoformat()}")
    assert day3_res.status_code == 200
    day3_data = day3_res.json()
    assert day3_data["date"] == day_three.isoformat()
    assert day3_data["available_minutes"] == 165
    assert day3_data["scheduled_minutes"] == 90
    assert day3_data["unused_minutes"] == 75
    assert day3_data["available_minutes"] == day3_data["scheduled_minutes"] + day3_data["unused_minutes"]
    tasks_on_day3 = [item for item in day3_data["schedule"] if item.get("type") == "task"]
    assert len(tasks_on_day3) == 1
    assert tasks_on_day3[0]["task"] == "Midweek Review"


def test_reschedule_valid_move_updates_schedule_and_persists():
    today = date.today()
    tomorrow = today + timedelta(days=1)

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Add 60-min task
    t_res = client.post("/tasks", json={
        "name": "Moveable Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
    })
    task_id = t_res.json()["task"]["id"]

    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "12:00",
    })
    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "14:00",
        "end_time": "17:00",
    })

    # Reschedule task to tomorrow at 15:00
    reschedule_res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": tomorrow.isoformat(),
        "start_time": "15:00",
    })
    assert reschedule_res.status_code == 200
    assert reschedule_res.json()["date"] == tomorrow.isoformat()
    assert reschedule_res.json()["start_time"] == "15:00"
    assert reschedule_res.json()["end_time"] == "16:00"

    # Regenerate schedule and verify persistence
    schedule_res = client.get(f"/schedule?date={tomorrow.isoformat()}")
    assert schedule_res.status_code == 200
    sched = schedule_res.json()
    tomorrow_tasks = [t for t in sched["schedule"] if t.get("type") == "task"]
    assert len(tomorrow_tasks) == 1
    assert tomorrow_tasks[0]["task_id"] == task_id
    assert tomorrow_tasks[0]["start_time"] == "15:00"
    assert tomorrow_tasks[0]["end_time"] == "16:00"


def test_reschedule_rejects_outside_horizon():
    today = date.today()
    day_eight = today + timedelta(days=7)

    client.delete("/tasks")
    client.delete("/availability")

    t_res = client.post("/tasks", json={
        "name": "Horizon Bound",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
    })
    task_id = t_res.json()["task"]["id"]

    res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": day_eight.isoformat(),
        "start_time": "10:00",
    })
    assert res.status_code == 400
    assert "outside the strict seven-day planning horizon" in res.json()["detail"].lower()


def test_reschedule_rejects_deadline_violation():
    today = date.today()
    tomorrow = today + timedelta(days=1)
    day_three = today + timedelta(days=3)

    client.delete("/tasks")
    client.delete("/availability")

    t_res = client.post("/tasks", json={
        "name": "Due Tomorrow",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
        "deadline": tomorrow.isoformat(),
    })
    task_id = t_res.json()["task"]["id"]

    client.post("/availability", json={
        "date": day_three.isoformat(),
        "start_time": "10:00",
        "end_time": "12:00",
    })

    res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": day_three.isoformat(),
        "start_time": "10:00",
    })
    assert res.status_code == 400
    assert "after its deadline" in res.json()["detail"].lower()


def test_reschedule_rejects_cutoff_violation():
    today = date.today()

    client.delete("/tasks")
    client.delete("/availability")
    client.put("/settings", json={"end_of_day": "21:00"})

    t_res = client.post("/tasks", json={
        "name": "Late Evening Task",
        "difficulty": 3,
        "duration": 90,
        "importance": 4,
    })
    task_id = t_res.json()["task"]["id"]

    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "20:00",
        "end_time": "22:00",
    })

    res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": today.isoformat(),
        "start_time": "20:00",
    })
    assert res.status_code == 400
    assert "exceeds the 21:00 cutoff" in res.json()["detail"].lower()


def test_reschedule_rejects_overlap_and_rollback_preserves_position():
    today = date.today()

    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    t1_res = client.post("/tasks", json={
        "name": "Existing Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
    })
    t1_id = t1_res.json()["task"]["id"]

    t2_res = client.post("/tasks", json={
        "name": "Conflicting Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    t2_id = t2_res.json()["task"]["id"]

    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "10:00",
        "end_time": "13:00",
    })

    # Place t1 at 10:00 - 11:00
    client.post(f"/tasks/{t1_id}/reschedule", json={
        "date": today.isoformat(),
        "start_time": "10:00",
    })

    # Attempt to place t2 overlapping with t1 (10:30 - 11:30)
    conflict_res = client.post(f"/tasks/{t2_id}/reschedule", json={
        "date": today.isoformat(),
        "start_time": "10:30",
    })
    assert conflict_res.status_code == 400
    assert "overlaps with task 'Existing Task'" in conflict_res.json()["detail"]

    # Verify rollback/preservation: t1 is still at 10:00, t2 was placed in available space or unscheduled
    sched = client.get("/schedule").json()
    t1_entry = next(item for item in sched["schedule"] if item.get("task_id") == t1_id)
    assert t1_entry["start_time"] == "10:00"
    assert t1_entry["end_time"] == "11:00"


def test_tasks_survive_reinitialization():
    today = date.today()
    client.delete("/tasks")
    r1 = client.post("/tasks", json={
        "name": "Persistent Task 1",
        "difficulty": 4,
        "duration": 45,
        "importance": 5,
        "deadline": (today + timedelta(days=2)).isoformat(),
    })
    assert r1.status_code == 200
    t1_id = r1.json()["task"]["id"]

    r2 = client.post("/tasks", json={
        "name": "Persistent Task 2",
        "difficulty": 2,
        "duration": 90,
        "importance": 3,
    })
    assert r2.status_code == 200
    t2_id = r2.json()["task"]["id"]

    # Reinitialize state from the active DB path
    state_module.init_state(state_module.active_db_path)

    tasks_res = client.get("/tasks")
    assert tasks_res.status_code == 200
    tasks = tasks_res.json()
    assert len(tasks) == 2
    task1 = next(t for t in tasks if t["id"] == t1_id)
    assert task1["name"] == "Persistent Task 1"
    assert task1["difficulty"] == 4
    assert task1["duration"] == 45
    assert task1["importance"] == 5
    assert task1["deadline"] == (today + timedelta(days=2)).isoformat()

    task2 = next(t for t in tasks if t["id"] == t2_id)
    assert task2["name"] == "Persistent Task 2"
    assert task2["difficulty"] == 2
    assert task2["duration"] == 90
    assert task2["deadline"] is None


def test_availability_windows_survive_reinitialization_without_duplication():
    today = date.today()
    client.delete("/availability")

    # Add window
    r1 = client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "12:00",
    })
    assert r1.status_code == 200
    assert r1.json()["message"] == "Availability window added successfully"

    # Repeated identical call should not duplicate
    r2 = client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "12:00",
    })
    assert r2.status_code == 200
    assert r2.json()["message"] == "Availability window already exists"

    # Add second distinct window
    r3 = client.post("/availability", json={
        "date": (today + timedelta(days=1)).isoformat(),
        "start_time": "14:00",
        "end_time": "17:00",
    })
    assert r3.status_code == 200

    # Reinitialize state
    state_module.init_state(state_module.active_db_path)

    avail_res = client.get("/availability")
    assert avail_res.status_code == 200
    windows = avail_res.json()
    assert len(windows) == 2
    dates = [w["date"] for w in windows]
    assert today.isoformat() in dates
    assert (today + timedelta(days=1)).isoformat() in dates


def test_manual_calendar_placements_survive_reinitialization_and_regeneration():
    today = date.today()
    client.delete("/tasks")
    client.delete("/availability")

    t_res = client.post("/tasks", json={
        "name": "Manually Placed Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
    })
    task_id = t_res.json()["task"]["id"]

    client.post("/availability", json={
        "date": (today + timedelta(days=1)).isoformat(),
        "start_time": "13:00",
        "end_time": "16:00",
    })

    # Reschedule via Calendar endpoint
    res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": (today + timedelta(days=1)).isoformat(),
        "start_time": "14:00",
    })
    assert res.status_code == 200
    assert res.json()["start_time"] == "14:00"

    # Reinitialize backend state
    state_module.init_state(state_module.active_db_path)

    # Verify manual placement survived in memory & DB
    assert task_id in state_module.manual_placements
    assert str(state_module.manual_placements[task_id]["date"]) == (today + timedelta(days=1)).isoformat()
    assert state_module.manual_placements[task_id]["start_time"] == "14:00"

    # Verify schedule regeneration preserves the manual placement
    sched = client.get(f"/schedule?date={(today + timedelta(days=1)).isoformat()}").json()
    day_entry = next(d for d in sched["days"] if d["date"] == (today + timedelta(days=1)).isoformat())
    task_slot = next(item for item in day_entry["schedule"] if item.get("task_id") == task_id)
    assert task_slot["start_time"] == "14:00"
    assert task_slot["end_time"] == "15:00"
    assert task_slot.get("is_manual") is True


def test_feedback_and_settings_restored_correctly():
    client.delete("/feedback")

    client.put("/settings", json={"end_of_day": "23:00"})
    client.post("/energy", json={"level": 5})

    client.post("/wearable-data", json={
        "sleep_hours": 7.5,
        "resting_heart_rate": 60,
        "hrv": 55.0,
        "steps": 9000,
        "active_minutes": 45,
    })

    client.post("/feedback", json={
        "task_name": "Review Code",
        "task_id": 1,
        "energy": 4,
        "difficulty": 3,
        "duration": 60,
        "completed": True,
        "on_time": True,
        "rating": 5,
        "completion_status": "completed",
        "difficulty_feedback": "about_right",
        "timing_feedback": "good_time",
        "energy_impact": "energized",
    })

    # Reinitialize state
    state_module.init_state(state_module.active_db_path)

    settings_res = client.get("/settings").json()
    assert settings_res["end_of_day"] == "23:00"
    assert settings_res["continuous_work_minutes"] == 90
    assert settings_res["recovery_break_minutes"] == 15

    energy_res = client.get("/energy").json()
    assert energy_res["energy"] == 5

    wearable_res = client.get("/wearable-data").json()
    assert wearable_res["sleep_hours"] == 7.5
    assert wearable_res["steps"] == 9000

    feedback_res = client.get("/feedback").json()
    assert len(feedback_res) == 1
    fb = feedback_res[0]
    assert fb["task_name"] == "Review Code"
    assert fb["rating"] == 5
    assert fb["completion_status"] == "completed"
    assert fb["energy_impact"] == "energized"


def test_deleting_task_cleans_up_associated_state():
    today = date.today()
    client.delete("/tasks")
    client.delete("/availability")

    t_res = client.post("/tasks", json={
        "name": "Task to Delete",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
    })
    task_id = t_res.json()["task"]["id"]

    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "10:00",
        "end_time": "12:00",
    })

    client.post(f"/tasks/{task_id}/reschedule", json={
        "date": today.isoformat(),
        "start_time": "10:00",
    })
    assert task_id in state_module.manual_placements

    # Delete task
    del_res = client.delete(f"/tasks/{task_id}")
    assert del_res.status_code == 200
    assert task_id not in state_module.manual_placements

    # Reinitialize state and verify neither task nor manual placement exist
    state_module.init_state(state_module.active_db_path)
    assert not any(t.id == task_id for t in state_module.tasks)
    assert task_id not in state_module.manual_placements


def test_database_errors_do_not_falsely_report_success(monkeypatch):
    import sqlite3

    def failing_add_task(*args, **kwargs):
        raise sqlite3.OperationalError("Simulated database failure")

    monkeypatch.setattr("services.db.add_task", failing_add_task)

    initial_tasks_count = len(state_module.tasks)
    response = client.post("/tasks", json={
        "name": "Failed Task",
        "difficulty": 3,
        "duration": 30,
        "importance": 3,
    })
    assert response.status_code == 500
    assert "Database error" in response.json()["detail"]
    assert len(state_module.tasks) == initial_tasks_count


def test_weekly_availability_creates_expected_windows_within_horizon():
    today = date.today()
    client.delete("/availability")

    horizon_dates = [today + timedelta(days=i) for i in range(7)]
    target_weekdays = ["Monday", "Wednesday"]
    expected_dates = [d for d in horizon_dates if d.strftime("%A") in target_weekdays]

    res = client.post("/availability/weekly", json={
        "weekdays": target_weekdays,
        "start_time": "09:00",
        "end_time": "11:00",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["total_created"] == len(expected_dates)
    assert data["total_skipped"] == 0

    avail = client.get("/availability").json()
    assert len(avail) == len(expected_dates)
    for exp_date in expected_dates:
        assert any(w["date"] == exp_date.isoformat() and w["start_time"] == "09:00" and w["end_time"] == "11:00" for w in avail)


def test_weekly_availability_never_affects_eighth_day():
    today = date.today()
    client.delete("/availability")

    # Select all 7 weekdays
    res = client.post("/availability/weekly", json={
        "weekdays": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "start_time": "10:00",
        "end_time": "12:00",
    })
    assert res.status_code == 200
    data = res.json()

    # Must create exactly 7 windows (for today through day 7)
    assert data["total_created"] == 7

    day_eight = today + timedelta(days=7)
    avail = client.get("/availability").json()
    # Ensure no window exists on day eight or beyond
    assert not any(w["date"] == day_eight.isoformat() for w in avail)
    assert not any(w["date"] > (today + timedelta(days=6)).isoformat() for w in avail)


def test_weekly_availability_repeated_submission_no_duplicates():
    today = date.today()
    client.delete("/availability")

    payload = {
        "weekdays": ["Tuesday", "Thursday"],
        "start_time": "14:00",
        "end_time": "16:00",
    }
    r1 = client.post("/availability/weekly", json=payload)
    assert r1.status_code == 200
    created_count = r1.json()["total_created"]
    assert created_count > 0

    # Repeated identical submission
    r2 = client.post("/availability/weekly", json=payload)
    assert r2.status_code == 200
    data2 = r2.json()
    assert data2["total_created"] == 0
    assert data2["total_skipped"] == created_count
    assert len(data2["skipped"]) == created_count

    # Total in db/memory must remain created_count
    avail = client.get("/availability").json()
    assert len(avail) == created_count


def test_weekly_availability_rejects_invalid_time_ranges():
    # End time before start time
    r1 = client.post("/availability/weekly", json={
        "weekdays": ["Monday"],
        "start_time": "15:00",
        "end_time": "12:00",
    })
    assert r1.status_code == 400
    assert "End time must be after start time" in r1.json()["detail"]

    # End time equal to start time
    r2 = client.post("/availability/weekly", json={
        "weekdays": ["Monday"],
        "start_time": "12:00",
        "end_time": "12:00",
    })
    assert r2.status_code == 400

    # Empty weekdays
    r3 = client.post("/availability/weekly", json={
        "weekdays": [],
        "start_time": "09:00",
        "end_time": "12:00",
    })
    assert r3.status_code == 422  # pydantic min_length validation

    # Invalid time string format
    r4 = client.post("/availability/weekly", json={
        "weekdays": ["Monday"],
        "start_time": "invalid",
        "end_time": "12:00",
    })
    assert r4.status_code == 400


def test_weekly_availability_preserves_existing_availability():
    today = date.today()
    client.delete("/availability")

    # Add a custom individual window
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "07:00",
        "end_time": "09:00",
    })

    # Add weekly availability
    res = client.post("/availability/weekly", json={
        "weekdays": [today.strftime("%A")],
        "start_time": "13:00",
        "end_time": "16:00",
    })
    assert res.status_code == 200

    avail = client.get("/availability").json()
    # Both windows must be present
    today_windows = [w for w in avail if w["date"] == today.isoformat()]
    assert len(today_windows) == 2
    times = [(w["start_time"], w["end_time"]) for w in today_windows]
    assert ("07:00", "09:00") in times
    assert ("13:00", "16:00") in times


def test_weekly_availability_overlapping_does_not_inflate_minutes():
    today = date.today()
    client.delete("/availability")

    # Window 1: 10:00 to 12:00 (120 minutes)
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "10:00",
        "end_time": "12:00",
    })

    # Window 2 overlapping via weekly: 11:00 to 13:00 (120 minutes)
    client.post("/availability/weekly", json={
        "weekdays": [today.strftime("%A")],
        "start_time": "11:00",
        "end_time": "13:00",
    })

    avail = client.get("/availability").json()
    assert len(avail) == 2
    db.add_time_block(TimeBlock(date=today, start_time="06:00", end_time="10:00", type="busy"), db_path=state_module.active_db_path)
    db.add_time_block(TimeBlock(date=today, start_time="13:00", end_time="22:00", type="busy"), db_path=state_module.active_db_path)

    # The 180-minute union includes one reserved 15-minute recovery break.
    sched = client.get(f"/schedule?date={today.isoformat()}").json()
    assert sched["available_minutes"] == 165


def test_weekly_availability_survives_backend_reinitialization():
    today = date.today()
    client.delete("/availability")

    res = client.post("/availability/weekly", json={
        "weekdays": ["Monday", "Friday"],
        "start_time": "08:00",
        "end_time": "10:00",
    })
    created_count = res.json()["total_created"]

    # Reinitialize state
    state_module.init_state(state_module.active_db_path)

    avail = client.get("/availability").json()
    assert len(avail) == created_count
    for w in avail:
        assert w["start_time"] == "08:00"
        assert w["end_time"] == "10:00"


def test_planner_and_calendar_reflect_same_availability():
    today = date.today()
    client.delete("/availability")
    client.delete("/time-blocks")

    client.post("/availability/weekly", json={
        "weekdays": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        "start_time": "09:00",
        "end_time": "12:00",
    })
    for offset in range(7):
        d = today + timedelta(days=offset)
        if d.weekday() < 5:
            db.add_time_block(TimeBlock(date=d, start_time="06:00", end_time="09:00", type="busy"), db_path=state_module.active_db_path)
            db.add_time_block(TimeBlock(date=d, start_time="12:00", end_time="22:00", type="busy"), db_path=state_module.active_db_path)
        else:
            db.add_time_block(TimeBlock(date=d, start_time="06:00", end_time="22:00", type="busy"), db_path=state_module.active_db_path)

    sched = client.get("/schedule").json()
    all_avail = client.get("/availability").json()

    # The 7 days in sched['days'] reflect merged availability minus recovery reservations.
    for day in sched["days"]:
        day_date = day["date"]
        matching_avail = [w for w in all_avail if w["date"] == day_date]
        if matching_avail:
            assert day["available_minutes"] == 165
        else:
            assert day["available_minutes"] == 0


def test_weekly_availability_database_error_handling(monkeypatch):
    import sqlite3

    client.delete("/availability")

    def failing_batch(*args, **kwargs):
        raise sqlite3.OperationalError("Database disk error")

    monkeypatch.setattr("services.db.add_availability_batch", failing_batch)

    initial_len = len(state_module.availability_windows)
    res = client.post("/availability/weekly", json={
        "weekdays": ["Monday", "Tuesday"],
        "start_time": "09:00",
        "end_time": "11:00",
    })
    assert res.status_code == 500
    assert "Database error" in res.json()["detail"]
    assert len(state_module.availability_windows) == initial_len


def test_high_energy_makes_demanding_tasks_preferable_when_constraints_permit():
    today = date.today()
    tomorrow = today + timedelta(days=1)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Set user energy to 5 (high)
    client.post("/energy", json={"level": 5})

    # Task A: Demanding (difficulty 5, duration 60, importance 3)
    r1 = client.post("/tasks", json={
        "name": "Demanding Task",
        "difficulty": 5,
        "duration": 60,
        "importance": 3,
    })
    t1_id = r1.json()["task"]["id"]

    # Task B: Lighter (difficulty 1, duration 60, importance 3)
    r2 = client.post("/tasks", json={
        "name": "Lighter Task",
        "difficulty": 1,
        "duration": 60,
        "importance": 3,
    })
    t2_id = r2.json()["task"]["id"]

    # Availability: 1 hour today, 1 hour tomorrow
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
    })
    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
    })

    sched = client.get("/schedule").json()
    today_tasks = [t for t in sched["schedule"] if t.get("type") == "task"]
    assert len(today_tasks) == 1
    assert today_tasks[0]["task_id"] == t1_id
    assert today_tasks[0]["task"] == "Demanding Task"
    assert "energy level of 5/5" in today_tasks[0]["explanation"]
    assert "difficulty 5/5" in today_tasks[0]["explanation"] or "difficulty of 5/5" in today_tasks[0]["explanation"]

    tomorrow_sched = client.get(f"/schedule?date={tomorrow.isoformat()}").json()
    tomorrow_tasks = [t for t in tomorrow_sched["schedule"] if t.get("type") == "task"]
    assert len(tomorrow_tasks) == 1
    assert tomorrow_tasks[0]["task_id"] == t2_id


def test_low_energy_favors_less_demanding_tasks_where_feasible():
    today = date.today()
    tomorrow = today + timedelta(days=1)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Set user energy to 1 (low)
    client.post("/energy", json={"level": 1})

    # Task A: Demanding (difficulty 5, duration 60, importance 3)
    r1 = client.post("/tasks", json={
        "name": "Demanding Task",
        "difficulty": 5,
        "duration": 60,
        "importance": 3,
    })
    t1_id = r1.json()["task"]["id"]

    # Task B: Lighter (difficulty 1, duration 60, importance 3)
    r2 = client.post("/tasks", json={
        "name": "Lighter Task",
        "difficulty": 1,
        "duration": 60,
        "importance": 3,
    })
    t2_id = r2.json()["task"]["id"]

    # Availability: 1 hour today, 1 hour tomorrow
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
    })
    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
    })

    sched = client.get("/schedule").json()
    today_tasks = [t for t in sched["schedule"] if t.get("type") == "task"]
    assert len(today_tasks) == 1
    assert today_tasks[0]["task_id"] == t2_id
    assert today_tasks[0]["task"] == "Lighter Task"
    assert "energy level of 1/5" in today_tasks[0]["explanation"]
    assert "difficulty 1/5" in today_tasks[0]["explanation"] or "difficulty of 1/5" in today_tasks[0]["explanation"]

    tomorrow_sched = client.get(f"/schedule?date={tomorrow.isoformat()}").json()
    tomorrow_tasks = [t for t in tomorrow_sched["schedule"] if t.get("type") == "task"]
    assert len(tomorrow_tasks) == 1
    assert tomorrow_tasks[0]["task_id"] == t1_id


def test_urgent_deadlines_and_hard_constraints_never_violated_for_energy_matching():
    today = date.today()
    tomorrow = today + timedelta(days=1)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Set user energy to 1 (low)
    client.post("/energy", json={"level": 1})

    # Demanding task with deadline TODAY
    r1 = client.post("/tasks", json={
        "name": "Urgent Hard Task",
        "difficulty": 5,
        "duration": 60,
        "importance": 3,
        "deadline": today.isoformat(),
    })
    t1_id = r1.json()["task"]["id"]

    # Easy non-urgent task with deadline in 3 days
    r2 = client.post("/tasks", json={
        "name": "Non-urgent Easy Task",
        "difficulty": 1,
        "duration": 60,
        "importance": 3,
        "deadline": (today + timedelta(days=3)).isoformat(),
    })
    t2_id = r2.json()["task"]["id"]

    # Only 1 hour available today, 1 hour tomorrow
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
    })
    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
    })

    sched = client.get("/schedule").json()
    today_tasks = [t for t in sched["schedule"] if t.get("type") == "task"]
    assert len(today_tasks) == 1
    # Hard deadline must be honored even with low energy
    assert today_tasks[0]["task_id"] == t1_id
    assert today_tasks[0]["task"] == "Urgent Hard Task"
    assert "urgent" in today_tasks[0]["explanation"].lower()
    assert "due " + today.isoformat() in today_tasks[0]["explanation"].lower()


def test_future_dates_do_not_incorrectly_inherit_todays_energy_level():
    today = date.today()
    tomorrow = today + timedelta(days=1)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Set today's energy to 5
    client.post("/energy", json={"level": 5})

    client.post("/tasks", json={
        "name": "Tomorrow Project",
        "difficulty": 4,
        "duration": 60,
        "importance": 4,
    })

    # Available only on tomorrow
    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "14:00",
        "end_time": "16:00",
    })

    sched = client.get(f"/schedule?date={tomorrow.isoformat()}").json()
    assert sched["readiness"] == "unknown"
    assert sched["energy"] is None

    tomorrow_day = next(d for d in sched["days"] if d["date"] == tomorrow.isoformat())
    assert tomorrow_day["readiness"] == "unknown"

    tomorrow_task = next(item for item in tomorrow_day["schedule"] if item.get("type") == "task")
    # Energy fit must be None for future date
    assert tomorrow_task["energy_fit"] is None
    # Explanation must state readiness is unknown, not claim optimal biological timing
    assert "energy readiness is unknown for future dates" in tomorrow_task["explanation"].lower()
    assert "5/5" not in tomorrow_task["explanation"]
    assert "optimal" not in tomorrow_task["explanation"].lower()


def test_explanations_reflect_actual_factors_and_values():
    today = date.today()
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Set energy to 4
    client.post("/energy", json={"level": 4})

    client.post("/tasks", json={
        "name": "Architecture Review",
        "difficulty": 4,
        "duration": 60,
        "importance": 5,
        "deadline": (today + timedelta(days=2)).isoformat(),
    })

    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "12:00",
        "end_time": "14:00",
    })

    sched = client.get("/schedule").json()
    task_item = next(item for item in sched["schedule"] if item.get("type") == "task")

    expected_explanation = (
        "Scheduled at 12:00 inside your preferred hours, "
        "the task has high priority, and your reported energy level of 4/5 is compatible with its difficulty of 4/5."
    )
    assert task_item["explanation"] == expected_explanation


def test_manual_placements_are_identified_correctly():
    today = date.today()
    tomorrow = today + timedelta(days=1)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    t_res = client.post("/tasks", json={
        "name": "Manually Scheduled Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
    })
    task_id = t_res.json()["task"]["id"]

    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "10:00",
        "end_time": "13:00",
    })

    # Reschedule manually
    res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": tomorrow.isoformat(),
        "start_time": "11:00",
    })
    assert res.status_code == 200

    sched = client.get(f"/schedule?date={tomorrow.isoformat()}").json()
    tomorrow_day = next(d for d in sched["days"] if d["date"] == tomorrow.isoformat())
    task_item = next(t for t in tomorrow_day["schedule"] if t.get("task_id") == task_id)

    assert task_item["is_manual"] is True
    assert "manually placed at 11:00" in task_item["explanation"].lower()
    assert "chosen manually by you" in task_item["explanation"].lower()
    assert "optimal" not in task_item["explanation"].lower()


def test_missing_feedback_activates_fallback_without_breaking():
    today = date.today()
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/feedback")

    # Verify ml-status indicates collecting feedback
    ml_status = client.get("/ml-status").json()
    assert ml_status["status"] == "collecting_feedback"

    client.post("/tasks", json={
        "name": "No Feedback Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "11:00",
    })

    # Schedule should generate cleanly with fallback
    sched = client.get("/schedule").json()
    task_item = next(t for t in sched["schedule"] if t.get("type") == "task")
    assert task_item is not None
    # No personalization claimed in explanation
    assert "feedback personalization" not in task_item["explanation"].lower()
    assert "past feedback" not in task_item["explanation"].lower()

    # Now add sufficient feedback (4 entries with varying outcomes)
    for i, completed in enumerate([True, False, True, True]):
        client.post("/feedback", json={
            "task_name": f"Past Task {i}",
            "energy": 3 + (i % 2),
            "difficulty": 2 + (i % 3),
            "duration": 45,
            "completed": completed,
        })

    ml_status_after = client.get("/ml-status").json()
    assert ml_status_after["status"] == "ready"

    # Schedule generation continues to work seamlessly with trained model
    sched_after = client.get("/schedule").json()
    task_after = next(t for t in sched_after["schedule"] if t.get("type") == "task")
    assert task_after is not None


def test_calendar_trash_deletion_removes_task_and_manual_placement_persisting_across_reloads():
    today = date.today()
    tomorrow = today + timedelta(days=1)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/feedback")

    # Setup availability for today and tomorrow
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "12:00",
    })
    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "10:00",
        "end_time": "14:00",
    })

    # Add historical feedback
    client.post("/feedback", json={
        "task_name": "Historical Task",
        "energy": 4,
        "difficulty": 3,
        "duration": 60,
        "completed": True,
    })

    # Add Task A and Task B
    res_a = client.post("/tasks", json={
        "name": "Task A to Delete",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
    })
    task_a_id = res_a.json()["task"]["id"]

    res_b = client.post("/tasks", json={
        "name": "Task B to Keep",
        "difficulty": 2,
        "duration": 45,
        "importance": 3,
    })
    task_b_id = res_b.json()["task"]["id"]

    # Manually place Task A on tomorrow
    res_place = client.post(f"/tasks/{task_a_id}/reschedule", json={
        "date": tomorrow.isoformat(),
        "start_time": "10:00",
    })
    assert res_place.status_code == 200
    assert task_a_id in state_module.manual_placements

    # Confirm schedule has Task A on tomorrow and Task B placed
    sched_before = client.get("/schedule").json()
    tomorrow_day = next(d for d in sched_before["days"] if d["date"] == tomorrow.isoformat())
    tomorrow_task_ids = [t.get("task_id") for t in tomorrow_day["schedule"] if t.get("type") == "task"]
    assert task_a_id in tomorrow_task_ids

    # Delete Task A (simulating calendar trash drop confirmed)
    del_res = client.delete(f"/tasks/{task_a_id}")
    assert del_res.status_code == 200
    assert f"Task {task_a_id} deleted successfully" in del_res.json()["message"]

    # Verify Task A is removed from tasks and manual placements in memory
    all_tasks = client.get("/tasks").json()
    remaining_task_ids = [t["id"] for t in all_tasks]
    assert task_a_id not in remaining_task_ids
    assert task_b_id in remaining_task_ids
    assert task_a_id not in state_module.manual_placements

    # Verify schedule no longer contains Task A
    sched_after = client.get("/schedule").json()
    all_scheduled_ids = [
        t.get("task_id")
        for day in sched_after["days"]
        for t in day["schedule"]
        if t.get("type") == "task"
    ]
    assert task_a_id not in all_scheduled_ids

    # Verify availability windows are completely intact
    avail_res = client.get("/availability").json()
    assert len(avail_res) == 2

    # Verify feedback history remains intact
    fb_res = client.get("/feedback").json()
    assert len(fb_res) == 1
    assert fb_res[0]["task_name"] == "Historical Task"

    # Simulate backend restart by re-initializing state from SQLite
    db_path = state_module.active_db_path
    assert db_path is not None
    state_module.init_state(db_path)

    # Confirm Task A did NOT return after restart
    reloaded_tasks = client.get("/tasks").json()
    reloaded_ids = [t["id"] for t in reloaded_tasks]
    assert task_a_id not in reloaded_ids
    assert task_b_id in reloaded_ids
    assert task_a_id not in state_module.manual_placements
    assert len(client.get("/availability").json()) == 2
    assert len(client.get("/feedback").json()) == 1


def test_delete_nonexistent_task_returns_404():
    response = client.delete("/tasks/999999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Task not found"


def test_delete_manually_placed_task_frees_slot():
    today = date.today()
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    _isolate_test_api_windows({today: [("09:00", "10:00")]})

    # Task 1 takes the only 60m slot
    t1 = client.post("/tasks", json={
        "name": "First Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
    }).json()["task"]["id"]

    # Task 2 is unplaced due to lack of availability
    t2 = client.post("/tasks", json={
        "name": "Second Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    }).json()["task"]["id"]

    client.post(f"/tasks/{t1}/reschedule", json={
        "date": today.isoformat(),
        "start_time": "09:00",
    })

    sched = client.get("/schedule").json()
    t1_scheduled = any(t.get("task_id") == t1 for t in sched["schedule"] if t.get("type") == "task")
    t2_scheduled = any(t.get("task_id") == t2 for t in sched["schedule"] if t.get("type") == "task")
    assert t1_scheduled is True
    assert t2_scheduled is False

    # Delete t1
    del_res = client.delete(f"/tasks/{t1}")
    assert del_res.status_code == 200

    # Now t2 should be able to schedule in the freed slot
    sched_after = client.get("/schedule").json()
    t2_scheduled_after = any(t.get("task_id") == t2 for t in sched_after["schedule"] if t.get("type") == "task")
    assert t2_scheduled_after is True


def test_productivity_insights_empty_feedback():
    client.delete("/feedback")

    res = client.get("/productivity-insights")
    assert res.status_code == 200
    data = res.json()

    assert data["total_outcomes"] == 0
    assert data["completed_count"] == 0
    assert data["completion_rate"] is None
    assert data["on_time_recorded_count"] == 0
    assert data["on_time_count"] == 0
    assert data["on_time_rate"] is None
    assert data["average_rating"] is None
    assert data["duration_metrics"]["sample_size"] == 0
    assert data["duration_metrics"]["avg_planned_duration"] is None
    assert data["duration_metrics"]["avg_actual_duration"] is None
    assert data["duration_metrics"]["duration_diff_minutes"] is None
    assert data["data_status"] == "no_data"
    assert data["sample_size_adequate"] is False
    assert "No task outcomes recorded yet" in data["summary"]
    assert "correlation does not establish causation" in data["cautionary_note"].lower()

    # Also verify alias endpoint /feedback/insights
    alias_res = client.get("/feedback/insights")
    assert alias_res.status_code == 200
    assert alias_res.json()["total_outcomes"] == 0


def test_productivity_insights_small_sample_and_metrics():
    client.delete("/feedback")

    # Item 1: completed, on_time=True, rating=5, planned=60, actual=75, energy=4, diff=4 (matched)
    r1 = client.post("/feedback", json={
        "task_name": "Task 1",
        "energy": 4,
        "difficulty": 4,
        "duration": 60,
        "actual_duration": 75,
        "completed": True,
        "on_time": True,
        "rating": 5,
        "importance": 5,
    })
    assert r1.status_code == 200

    # Item 2: not completed, on_time=None, rating=2, planned=45, actual=None (not supplied!), energy=1, diff=5 (mismatched)
    r2 = client.post("/feedback", json={
        "task_name": "Task 2",
        "energy": 1,
        "difficulty": 5,
        "duration": 45,
        "completed": False,
        "rating": 2,
        "importance": 3,
    })
    assert r2.status_code == 200

    # Item 3: completed, on_time=False, rating=None, planned=30, actual=30, energy=3, diff=2 (matched)
    r3 = client.post("/feedback", json={
        "task_name": "Task 3",
        "energy": 3,
        "difficulty": 2,
        "duration": 30,
        "actual_duration": 30,
        "completed": True,
        "completion_status": "completed",
        "on_time": False,
    })
    assert r3.status_code == 200

    res = client.get("/productivity-insights")
    assert res.status_code == 200
    data = res.json()

    assert data["total_outcomes"] == 3
    assert data["completed_count"] == 2
    assert data["completion_rate"] == 66.7

    assert data["on_time_recorded_count"] == 2
    assert data["on_time_count"] == 1
    assert data["on_time_rate"] == 50.0

    assert data["rating_recorded_count"] == 2
    assert data["average_rating"] == 3.5  # (5 + 2) / 2

    # Verify duration metrics ONLY use records where actual_duration was genuinely supplied (Task 1 and Task 3)
    dur = data["duration_metrics"]
    assert dur["sample_size"] == 2
    assert dur["avg_planned_duration"] == 45.0  # (60 + 30) / 2
    assert dur["avg_actual_duration"] == 52.5    # (75 + 30) / 2
    assert dur["duration_diff_minutes"] == 7.5   # 52.5 - 45.0

    # Small sample warning
    assert data["sample_size_adequate"] is False
    assert data["data_status"] == "insufficient_sample"
    assert "Preliminary data" in data["summary"]
    assert "minimum sample size of 5" in data["summary"]


def test_productivity_insights_adequate_sample_and_compatibility():
    client.delete("/feedback")

    # 3 matched tasks (|diff - energy| <= 1), all completed
    for i in range(3):
        r = client.post("/feedback", json={
            "task_name": f"Matched Task {i}",
            "energy": 4,
            "difficulty": 4,
            "duration": 50,
            "actual_duration": 45,
            "completed": True,
            "completion_status": "completed",
            "on_time": True,
            "rating": 5,
        })
        assert r.status_code == 200

    # 2 mismatched tasks (|diff - energy| > 1), neither completed
    for i in range(2):
        r = client.post("/feedback", json={
            "task_name": f"Mismatched Task {i}",
            "energy": 1,
            "difficulty": 4,
            "duration": 60,
            "completed": False,
            "completion_status": "skipped",
            "on_time": False,
            "rating": 2,
        })
        assert r.status_code == 200

    res = client.get("/productivity-insights")
    assert res.status_code == 200
    data = res.json()

    assert data["total_outcomes"] == 5
    assert data["completed_count"] == 3
    assert data["completion_rate"] == 60.0
    assert data["sample_size_adequate"] is True
    assert data["data_status"] == "sufficient_sample"

    compat = data["compatibility_comparison"]
    assert compat["matched"]["sample_size"] == 3
    assert compat["matched"]["completed_count"] == 3
    assert compat["matched"]["completion_rate"] == 100.0

    assert compat["mismatched"]["sample_size"] == 2
    assert compat["mismatched"]["completed_count"] == 0
    assert compat["mismatched"]["completion_rate"] == 0.0

    # Summary explicitly reports N counts and rates
    assert "100.0% completion rate (N=3)" in data["summary"]
    assert "0.0% for mismatched tasks (N=2)" in data["summary"]
    assert data["cautionary_note"] is not None


def test_feedback_actual_duration_and_importance_persistence():
    client.delete("/feedback")

    post_res = client.post("/feedback", json={
        "task_name": "Deep Dive Refactoring",
        "task_id": 101,
        "energy": 4,
        "difficulty": 4,
        "duration": 90,
        "actual_duration": 80,
        "importance": 5,
        "completed": True,
        "on_time": True,
        "rating": 5,
        "completion_status": "completed",
    })
    assert post_res.status_code == 200

    # Verify endpoint GET /feedback
    fb_list = client.get("/feedback").json()
    assert len(fb_list) == 1
    assert fb_list[0]["actual_duration"] == 80
    assert fb_list[0]["importance"] == 5

    # Reinitialize backend state from SQLite
    db_path = state_module.active_db_path
    assert db_path is not None
    state_module.init_state(db_path)

    # Verify both fields survived reload in state and API
    reloaded_fb = client.get("/feedback").json()
    assert len(reloaded_fb) == 1
    assert reloaded_fb[0]["actual_duration"] == 80
    assert reloaded_fb[0]["importance"] == 5
    assert reloaded_fb[0]["task_name"] == "Deep Dive Refactoring"

    # Verify insights calculate properly after reload
    insights = client.get("/productivity-insights").json()
    assert insights["duration_metrics"]["sample_size"] == 1
    assert insights["duration_metrics"]["avg_actual_duration"] == 80.0
    assert insights["duration_metrics"]["avg_planned_duration"] == 90.0
    assert insights["duration_metrics"]["duration_diff_minutes"] == -10.0


def test_readiness_calculation_unit():
    from services.readiness import calculate_readiness

    # 1. Complete high readiness
    high = calculate_readiness(energy=5, sleep_hours=8.0, sleep_quality=5)
    assert high["score"] == 100.0
    assert high["level"] == "high"
    assert high["is_complete"] is True
    assert "disclaimer" in high

    # 2. Complete low readiness
    low = calculate_readiness(energy=1, sleep_hours=3.0, sleep_quality=1)
    assert low["score"] < 40.0
    assert low["level"] == "low"
    assert low["is_complete"] is True

    # 3. Moderate readiness
    mod = calculate_readiness(energy=3, sleep_hours=6.5, sleep_quality=3)
    assert 40.0 <= mod["score"] < 70.0
    assert mod["level"] == "moderate"

    # 4. Partial inputs: energy only
    energy_only = calculate_readiness(energy=4, sleep_hours=None, sleep_quality=None)
    assert energy_only["score"] == 75.0
    assert energy_only["is_complete"] is False
    assert "energy" in energy_only["available_inputs"]
    assert "sleep_hours" in energy_only["missing_inputs"]
    assert "sleep_quality" in energy_only["missing_inputs"]

    # 5. Empty inputs
    empty = calculate_readiness(energy=None, sleep_hours=None, sleep_quality=None)
    assert empty["score"] is None
    assert empty["level"] == "unknown"


def test_readiness_post_and_get():
    today = date.today()
    payload = {
        "date": today.isoformat(),
        "energy": 4,
        "sleep_hours": 7.5,
        "sleep_quality": 4,
    }
    post_res = client.post("/readiness", json=payload)
    assert post_res.status_code == 200
    data = post_res.json()
    assert data["status"] == "ok"
    assert data["readiness"]["level"] == "high"
    assert data["readiness"]["score"] >= 70.0
    assert data["readiness"]["is_complete"] is True

    # GET today's readiness
    get_res = client.get("/readiness")
    assert get_res.status_code == 200
    get_data = get_res.json()
    assert get_data["has_checkin"] is True
    assert get_data["checkin"]["energy"] == 4
    assert get_data["checkin"]["sleep_hours"] == 7.5
    assert get_data["checkin"]["sleep_quality"] == 4
    assert get_data["readiness"]["score"] == data["readiness"]["score"]

    # GET by specific date parameter
    get_date_res = client.get(f"/readiness?date={today.isoformat()}")
    assert get_date_res.status_code == 200
    assert get_date_res.json()["date"] == today.isoformat()


def test_readiness_sqlite_persistence_and_reload():
    today = date.today()
    post_res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 5,
        "sleep_hours": 8.0,
        "sleep_quality": 4,
    })
    assert post_res.status_code == 200
    orig_score = post_res.json()["readiness"]["score"]

    # Reinitialize state from SQLite database
    db_path = state_module.active_db_path
    assert db_path is not None
    state_module.init_state(db_path)

    # Verify checkin is restored
    get_res = client.get("/readiness")
    assert get_res.status_code == 200
    data = get_res.json()
    assert data["has_checkin"] is True
    assert data["checkin"]["energy"] == 5
    assert data["checkin"]["sleep_hours"] == 8.0
    assert data["checkin"]["sleep_quality"] == 4
    assert data["readiness"]["score"] == orig_score


def test_readiness_upsert_no_duplicate_records():
    today = date.today()
    # First save
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 3,
        "sleep_hours": 6.0,
        "sleep_quality": 3,
    })
    # Second save on same date (upsert)
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 4,
        "sleep_hours": 7.5,
        "sleep_quality": 4,
    })

    # History should contain only ONE record for today
    history_res = client.get("/readiness/history")
    assert history_res.status_code == 200
    records = history_res.json()["checkins"]
    today_records = [r for r in records if r["date"] == today.isoformat()]
    assert len(today_records) == 1
    assert today_records[0]["energy"] == 4
    assert today_records[0]["sleep_hours"] == 7.5
    assert today_records[0]["sleep_quality"] == 4


def test_readiness_input_validation():
    today = date.today()

    # Reject sleep_hours > 24
    res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 3,
        "sleep_hours": 24.5,
    })
    assert res.status_code == 422

    # Reject sleep_hours < 0
    res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 3,
        "sleep_hours": -1.0,
    })
    assert res.status_code == 422

    # Reject sleep_quality > 5
    res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 3,
        "sleep_quality": 6,
    })
    assert res.status_code == 422

    # Reject sleep_quality < 1
    res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 3,
        "sleep_quality": 0,
    })
    assert res.status_code == 422

    # Reject energy > 5
    res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 6,
    })
    assert res.status_code == 422

    # Reject energy < 1
    res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 0,
    })
    assert res.status_code == 422


def test_readiness_partial_and_missing_inputs():
    today = date.today()
    # Energy only
    post_res = client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 3,
    })
    assert post_res.status_code == 200
    data = post_res.json()
    assert data["readiness"]["is_complete"] is False
    assert "sleep_hours" in data["readiness"]["missing_inputs"]
    assert "sleep_quality" in data["readiness"]["missing_inputs"]
    assert data["readiness"]["score"] == 50.0  # (3-1)/4 * 100 = 50.0

    # Ensure scheduler generates energy-only explanation when sleep is missing
    client.post("/availability", json={
        "date": today.isoformat(),
        "start_time": "09:00",
        "end_time": "12:00",
    })
    client.post("/tasks", json={
        "name": "Standard Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    sched_res = client.get(f"/schedule?date={today.isoformat()}")
    assert sched_res.status_code == 200
    today_sched = sched_res.json()["schedule"]
    tasks_sched = [e for e in today_sched if e["type"] == "task"]
    assert len(tasks_sched) == 1
    # Explanations for energy-only should refer to energy, not sleep readiness
    assert "energy level of 3/5" in tasks_sched[0]["explanation"]


def test_readiness_sleep_interval_cross_midnight():
    payload = {
        "energy": 4,
        "sleep_quality": 4,
        "sleep_start": "2024-03-14T22:00",
        "sleep_end": "2024-03-15T08:00",
    }
    res = client.post("/readiness", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["checkin"]["date"] == "2024-03-15"
    assert data["checkin"]["sleep_hours"] == 10.0
    assert data["checkin"]["sleep_start"] == "2024-03-14T22:00"
    assert data["checkin"]["sleep_end"] == "2024-03-15T08:00"
    assert data["readiness"]["score"] is not None

    get_res = client.get("/readiness?date=2024-03-15")
    assert get_res.status_code == 200
    get_data = get_res.json()
    assert get_data["has_checkin"] is True
    assert get_data["checkin"]["sleep_hours"] == 10.0
    assert get_data["checkin"]["sleep_start"] == "2024-03-14T22:00"
    assert get_data["checkin"]["sleep_end"] == "2024-03-15T08:00"


def test_readiness_sleep_interval_same_day():
    payload = {
        "energy": 3,
        "sleep_quality": 3,
        "sleep_start": "2024-03-15T02:00",
        "sleep_end": "2024-03-15T10:00",
    }
    res = client.post("/readiness", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["checkin"]["date"] == "2024-03-15"
    assert data["checkin"]["sleep_hours"] == 8.0
    assert data["checkin"]["sleep_start"] == "2024-03-15T02:00"
    assert data["checkin"]["sleep_end"] == "2024-03-15T10:00"


def test_readiness_sleep_interval_validation():
    # Wake before sleep start
    res = client.post("/readiness", json={
        "energy": 3,
        "sleep_start": "2024-03-15T08:00",
        "sleep_end": "2024-03-15T07:00",
    })
    assert res.status_code == 400
    assert "Wake-up time must be after sleep start time" in res.json()["detail"]

    # Wake equals sleep start (duration 0)
    res = client.post("/readiness", json={
        "energy": 3,
        "sleep_start": "2024-03-15T08:00",
        "sleep_end": "2024-03-15T08:00",
    })
    assert res.status_code == 400
    assert "Wake-up time must be after sleep start time" in res.json()["detail"]

    # Duration > 24 hours
    res = client.post("/readiness", json={
        "energy": 3,
        "sleep_start": "2024-03-13T08:00",
        "sleep_end": "2024-03-15T09:00",
    })
    assert res.status_code == 400
    assert "cannot exceed 24 hours" in res.json()["detail"]

    # Future wake-up timestamp rejection (within 24h duration, but wake-up is in the future)
    future_start = (datetime.now() + timedelta(days=2, hours=-8)).strftime("%Y-%m-%dT%H:%M")
    future_wake = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    res = client.post("/readiness", json={
        "energy": 3,
        "sleep_start": future_start,
        "sleep_end": future_wake,
    })
    assert res.status_code == 400
    assert "Wake-up time cannot be in the future" in res.json()["detail"]

    # Only sleep_start provided
    res = client.post("/readiness", json={
        "energy": 3,
        "sleep_start": "2024-03-14T23:00",
    })
    assert res.status_code == 400
    assert "Both sleep_start and sleep_end must be provided together" in res.json()["detail"]

    # Only sleep_end provided
    res = client.post("/readiness", json={
        "energy": 3,
        "sleep_end": "2024-03-15T07:00",
    })
    assert res.status_code == 400
    assert "Both sleep_start and sleep_end must be provided together" in res.json()["detail"]

    # Malformed ISO datetime
    res = client.post("/readiness", json={
        "energy": 3,
        "sleep_start": "not-a-datetime",
        "sleep_end": "2024-03-15T07:00",
    })
    assert res.status_code == 400
    assert "Invalid sleep datetime format" in res.json()["detail"]


def test_readiness_sleep_interval_ended_earlier_today():
    now = datetime.now()
    # Interval ending earlier today (e.g. 8 hours ago to 1 hour ago)
    past_start = (now - timedelta(hours=8)).strftime("%Y-%m-%dT%H:%M")
    past_end = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    res = client.post("/readiness", json={
        "energy": 4,
        "sleep_quality": 4,
        "sleep_start": past_start,
        "sleep_end": past_end,
    })
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["checkin"]["sleep_hours"] == 7.0
    assert data["checkin"]["date"] == (now - timedelta(hours=1)).date().isoformat()


def test_readiness_sleep_interval_persistence_across_sqlite_reload():
    from services import db, state

    payload = {
        "energy": 5,
        "sleep_quality": 5,
        "sleep_start": "2024-03-14T23:15",
        "sleep_end": "2024-03-15T07:45",
    }
    res = client.post("/readiness", json=payload)
    assert res.status_code == 200

    # Reload directly from SQLite
    loaded = db.load_all(db_path=state.active_db_path)
    target_d = date(2024, 3, 15)
    assert target_d in loaded["daily_checkins"]
    checkin_reloaded = loaded["daily_checkins"][target_d]
    assert checkin_reloaded.energy == 5
    assert checkin_reloaded.sleep_hours == 8.5
    assert checkin_reloaded.sleep_quality == 5
    assert checkin_reloaded.sleep_start == "2024-03-14T23:15"
    assert checkin_reloaded.sleep_end == "2024-03-15T07:45"


def test_readiness_legacy_checkin_compatibility():
    target_d = date(2026, 10, 29)
    res = client.post("/readiness", json={
        "date": target_d.isoformat(),
        "energy": 4,
        "sleep_hours": 7.5,
        "sleep_quality": 4,
    })
    assert res.status_code == 200
    data = res.json()
    assert data["checkin"]["date"] == target_d.isoformat()
    assert data["checkin"]["sleep_hours"] == 7.5
    assert data["checkin"]["sleep_start"] is None
    assert data["checkin"]["sleep_end"] is None
    assert data["readiness"]["score"] is not None


def test_readiness_aware_scheduling_high_vs_low():
    today = date.today()

    # 1. High readiness scenario: energy 5, sleep 8h, quality 5 (score 100)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 5,
        "sleep_hours": 8.0,
        "sleep_quality": 5,
    })
    _isolate_test_api_windows({today: [("09:00", "10:00")]})
    # Add Demanding task and Light task (both fit 60m slot)
    client.post("/tasks", json={
        "name": "Demanding Task",
        "difficulty": 5,
        "duration": 60,
        "importance": 3,
    })
    client.post("/tasks", json={
        "name": "Light Task",
        "difficulty": 1,
        "duration": 60,
        "importance": 3,
    })

    sched_high = client.get(f"/schedule?date={today.isoformat()}").json()
    scheduled_tasks = [e for e in sched_high["schedule"] if e["type"] == "task"]
    assert len(scheduled_tasks) == 1
    assert scheduled_tasks[0]["task"] == "Demanding Task"
    assert "readiness score of 100/100" in scheduled_tasks[0]["explanation"]

    # 2. Low readiness scenario: energy 1, sleep 3h, quality 1 (score < 40)
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 1,
        "sleep_hours": 3.0,
        "sleep_quality": 1,
    })
    _isolate_test_api_windows({today: [("09:00", "10:00")]})
    client.post("/tasks", json={
        "name": "Demanding Task",
        "difficulty": 5,
        "duration": 60,
        "importance": 3,
    })
    client.post("/tasks", json={
        "name": "Light Task",
        "difficulty": 1,
        "duration": 60,
        "importance": 3,
    })

    sched_low = client.get(f"/schedule?date={today.isoformat()}").json()
    scheduled_tasks_low = [e for e in sched_low["schedule"] if e["type"] == "task"]
    assert len(scheduled_tasks_low) == 1
    assert scheduled_tasks_low[0]["task"] == "Light Task"
    assert "readiness score of 8/100 (low)" in scheduled_tasks_low[0]["explanation"]


def test_readiness_hard_constraints_precedence():
    today = date.today()
    # Low readiness
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 1,
        "sleep_hours": 3.0,
        "sleep_quality": 1,
    })
    _isolate_test_api_windows({today: [("09:00", "10:00")]})
    # Demanding task has an URGENT DEADLINE today
    client.post("/tasks", json={
        "name": "Urgent Demanding Task",
        "difficulty": 5,
        "duration": 60,
        "importance": 4,
        "deadline": today.isoformat(),
    })
    # Light task has NO deadline
    client.post("/tasks", json={
        "name": "Light Non-Urgent Task",
        "difficulty": 1,
        "duration": 60,
        "importance": 2,
    })

    sched = client.get(f"/schedule?date={today.isoformat()}").json()
    scheduled_tasks = [e for e in sched["schedule"] if e["type"] == "task"]
    assert len(scheduled_tasks) == 1
    # Demanding task MUST be placed because deadline takes precedence over low readiness preference!
    assert scheduled_tasks[0]["task"] == "Urgent Demanding Task"


def test_future_dates_readiness_unknown():
    today = date.today()
    tomorrow = today + timedelta(days=1)

    client.delete("/tasks")
    client.delete("/availability")
    # Today has check-in
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 5,
        "sleep_hours": 8.0,
        "sleep_quality": 5,
    })
    # Availability on tomorrow
    client.post("/availability", json={
        "date": tomorrow.isoformat(),
        "start_time": "09:00",
        "end_time": "11:00",
    })
    client.post("/tasks", json={
        "name": "Future Task",
        "difficulty": 4,
        "duration": 60,
        "importance": 3,
    })

    full_sched = client.get("/schedule").json()
    tomorrow_day = next(d for d in full_sched["days"] if d["date"] == tomorrow.isoformat())
    assert tomorrow_day["readiness_score"] is None
    assert tomorrow_day["readiness_details"] is None

    tomorrow_tasks = [e for e in tomorrow_day["schedule"] if e["type"] == "task"]
    assert len(tomorrow_tasks) == 1
    # Future task explanation does not claim high readiness or optimal biological time
    assert "readiness is unknown" in tomorrow_tasks[0]["explanation"]


def test_productivity_insights_readiness_summary():
    today = date.today()
    client.delete("/feedback")
    client.post("/readiness", json={
        "date": today.isoformat(),
        "energy": 4,
        "sleep_hours": 7.5,
        "sleep_quality": 4,
    })

    insights = client.get("/productivity-insights").json()
    summary = insights["readiness_summary"]
    assert summary["checkins_recorded"] >= 1
    assert summary["sleep_duration_sample_size"] >= 1
    assert summary["avg_sleep_hours"] == 7.5
    assert summary["avg_sleep_quality"] == 4.0
    assert summary["avg_readiness_score"] is not None


def test_update_task_success_and_every_field():
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Draft Document",
        "difficulty": 2,
        "duration": 30,
        "importance": 2,
        "deadline": (date.today() + timedelta(days=5)).isoformat(),
    })
    assert create_res.status_code == 200
    task_id = create_res.json()["task"]["id"]

    new_deadline = (date.today() + timedelta(days=3)).isoformat()
    update_res = client.put(f"/tasks/{task_id}", json={
        "name": "Finalize Document",
        "difficulty": 5,
        "duration": 60,
        "importance": 4,
        "deadline": new_deadline,
    })
    assert update_res.status_code == 200
    updated_data = update_res.json()
    assert updated_data["message"] == "Task updated successfully"
    assert updated_data["task"]["id"] == task_id
    assert updated_data["task"]["name"] == "Finalize Document"
    assert updated_data["task"]["difficulty"] == 5
    assert updated_data["task"]["duration"] == 60
    assert updated_data["task"]["importance"] == 4
    assert updated_data["task"]["deadline"] == new_deadline

    # Verify task list does NOT create a duplicate task
    tasks_res = client.get("/tasks")
    assert tasks_res.status_code == 200
    task_list = tasks_res.json()
    assert len(task_list) == 1
    assert task_list[0]["id"] == task_id
    assert task_list[0]["name"] == "Finalize Document"


def test_update_task_optional_deadline_handling():
    client.delete("/tasks")
    initial_deadline = (date.today() + timedelta(days=4)).isoformat()
    create_res = client.post("/tasks", json={
        "name": "Task With Deadline",
        "difficulty": 3,
        "duration": 45,
        "importance": 3,
        "deadline": initial_deadline,
    })
    task_id = create_res.json()["task"]["id"]

    # 1. Clear deadline by sending deadline=None
    clear_res = client.put(f"/tasks/{task_id}", json={
        "name": "Task Without Deadline",
        "difficulty": 3,
        "duration": 45,
        "importance": 3,
        "deadline": None,
    })
    assert clear_res.status_code == 200
    assert clear_res.json()["task"]["deadline"] is None

    # 2. Add deadline back
    new_deadline = (date.today() + timedelta(days=2)).isoformat()
    readd_res = client.put(f"/tasks/{task_id}", json={
        "name": "Task With New Deadline",
        "difficulty": 3,
        "duration": 45,
        "importance": 3,
        "deadline": new_deadline,
    })
    assert readd_res.status_code == 200
    assert readd_res.json()["task"]["deadline"] == new_deadline


def test_update_task_unknown_id_returns_404():
    res = client.put("/tasks/99999", json={
        "name": "Nonexistent Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
        "deadline": None,
    })
    assert res.status_code == 404
    assert res.json()["detail"] == "Task not found"


def test_update_task_invalid_inputs_returns_422():
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Valid Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    task_id = create_res.json()["task"]["id"]

    # Reject difficulty < 1
    res = client.put(f"/tasks/{task_id}", json={
        "name": "Valid Task",
        "difficulty": 0,
        "duration": 60,
        "importance": 3,
    })
    assert res.status_code == 422

    # Reject difficulty > 5
    res = client.put(f"/tasks/{task_id}", json={
        "name": "Valid Task",
        "difficulty": 6,
        "duration": 60,
        "importance": 3,
    })
    assert res.status_code == 422

    # Reject duration <= 0
    res = client.put(f"/tasks/{task_id}", json={
        "name": "Valid Task",
        "difficulty": 3,
        "duration": 0,
        "importance": 3,
    })
    assert res.status_code == 422

    # Reject importance < 1 or > 5
    res = client.put(f"/tasks/{task_id}", json={
        "name": "Valid Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 6,
    })
    assert res.status_code == 422

    # Reject empty name
    res = client.put(f"/tasks/{task_id}", json={
        "name": "",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    assert res.status_code == 422

    # Verify task in DB/state remains unchanged
    curr = client.get("/tasks").json()[0]
    assert curr["name"] == "Valid Task"
    assert curr["difficulty"] == 3
    assert curr["duration"] == 60


def test_update_task_persistence_after_sqlite_reload():
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Before Edit",
        "difficulty": 1,
        "duration": 30,
        "importance": 1,
    })
    task_id = create_res.json()["task"]["id"]

    d_str = (date.today() + timedelta(days=4)).isoformat()
    client.put(f"/tasks/{task_id}", json={
        "name": "After Edit",
        "difficulty": 4,
        "duration": 75,
        "importance": 5,
        "deadline": d_str,
    })

    # Check directly using db.get_task
    from services import db
    db_task = db.get_task(task_id, db_path=state_module.active_db_path)
    assert db_task is not None
    assert db_task.name == "After Edit"
    assert db_task.difficulty == 4
    assert db_task.duration == 75
    assert db_task.importance == 5
    assert str(db_task.deadline) == d_str

    # Reinitialize state from SQLite
    state_module.init_state(state_module.active_db_path)

    tasks_res = client.get("/tasks")
    assert tasks_res.status_code == 200
    reloaded_tasks = tasks_res.json()
    assert len(reloaded_tasks) == 1
    assert reloaded_tasks[0]["name"] == "After Edit"
    assert reloaded_tasks[0]["difficulty"] == 4
    assert reloaded_tasks[0]["duration"] == 75
    assert reloaded_tasks[0]["importance"] == 5
    assert reloaded_tasks[0]["deadline"] == d_str


def test_update_task_reflected_in_generated_schedule():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    today_date = date.today()
    today = today_date.isoformat()
    _isolate_test_api_windows({today_date: [("09:00", "12:00")]})

    create_res = client.post("/tasks", json={
        "name": "Small Task",
        "difficulty": 1,
        "duration": 30,
        "importance": 2,
    })
    task_id = create_res.json()["task"]["id"]

    sched1 = client.get("/schedule").json()
    t1 = [e for e in sched1["schedule"] if e.get("type") == "task"][0]
    assert t1["duration"] == 30
    assert t1["end_time"] == "09:30"

    # Update duration to 90 min and difficulty to 5
    client.put(f"/tasks/{task_id}", json={
        "name": "Large Demanding Task",
        "difficulty": 5,
        "duration": 90,
        "importance": 4,
        "deadline": today,
    })

    sched2 = client.get("/schedule").json()
    t2 = [e for e in sched2["schedule"] if e.get("type") == "task"][0]
    assert t2["task"] == "Large Demanding Task"
    assert t2["duration"] == 90
    assert t2["end_time"] == "10:30"
    assert t2["difficulty"] == 5
    assert "difficulty of 5/5" in t2["explanation"]


def test_update_task_preserves_feedback_history():
    client.delete("/tasks")
    client.delete("/feedback")
    create_res = client.post("/tasks", json={
        "name": "Coding Session",
        "difficulty": 4,
        "duration": 60,
        "importance": 4,
    })
    task_id = create_res.json()["task"]["id"]

    # Log outcome feedback for this task
    client.post("/feedback", json={
        "task_name": "Coding Session",
        "task_id": task_id,
        "energy": 4,
        "difficulty": 4,
        "duration": 60,
        "actual_duration": 50,
        "importance": 4,
        "completed": True,
        "rating": 5,
    })

    # Update the task
    client.put(f"/tasks/{task_id}", json={
        "name": "Advanced Coding Session",
        "difficulty": 5,
        "duration": 90,
        "importance": 5,
        "deadline": None,
    })

    # Verify feedback records are preserved
    fb_res = client.get("/feedback")
    assert fb_res.status_code == 200
    feedback_list = fb_res.json()
    assert len(feedback_list) == 1
    assert feedback_list[0]["task_id"] == task_id
    assert feedback_list[0]["task_name"] == "Coding Session"
    assert feedback_list[0]["actual_duration"] == 50
    assert feedback_list[0]["completed"] is True


def test_update_task_manual_placement_conflict_deadline_rejects_with_409():
    client.delete("/tasks")
    client.delete("/availability")
    today = date.today()
    placement_date = today + timedelta(days=3)

    # Availability on placement date
    client.post("/availability", json={
        "date": placement_date.isoformat(),
        "start_time": "10:00",
        "end_time": "12:00",
    })

    create_res = client.post("/tasks", json={
        "name": "Milestone Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
        "deadline": (today + timedelta(days=5)).isoformat(),
    })
    task_id = create_res.json()["task"]["id"]

    # Manually place task on placement_date at 10:00
    resched_res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": placement_date.isoformat(),
        "start_time": "10:00",
    })
    assert resched_res.status_code == 200

    # Try to update deadline to today + 1 (which is BEFORE placement_date)
    conflicting_deadline = (today + timedelta(days=1)).isoformat()
    update_res = client.put(f"/tasks/{task_id}", json={
        "name": "Milestone Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
        "deadline": conflicting_deadline,
    })
    assert update_res.status_code == 409
    assert "new deadline" in update_res.json()["detail"].lower()

    # Ensure task is unchanged in state and manual placement is intact
    task_now = client.get("/tasks").json()[0]
    assert task_now["deadline"] != conflicting_deadline
    assert task_id in state_module.manual_placements


def test_update_task_manual_placement_conflict_cutoff_rejects_with_409():
    client.delete("/tasks")
    client.delete("/availability")
    today = date.today().isoformat()
    client.put("/settings", json={"end_of_day": "18:00"})
    client.post("/availability", json={
        "date": today,
        "start_time": "16:00",
        "end_time": "18:00",
    })

    create_res = client.post("/tasks", json={
        "name": "Evening Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    task_id = create_res.json()["task"]["id"]

    # Manually place at 17:00 (ends at 18:00, exactly at cutoff)
    client.post(f"/tasks/{task_id}/reschedule", json={
        "date": today,
        "start_time": "17:00",
    })

    # Try to increase duration to 90 min (17:00 + 90m = 18:30 > 18:00 cutoff)
    update_res = client.put(f"/tasks/{task_id}", json={
        "name": "Evening Task",
        "difficulty": 3,
        "duration": 90,
        "importance": 3,
    })
    assert update_res.status_code == 409
    assert "cutoff" in update_res.json()["detail"].lower()

    # Ensure task duration in state remains 60
    task_now = client.get("/tasks").json()[0]
    assert task_now["duration"] == 60


def test_update_task_manual_placement_conflict_overlap_another_task_rejects_with_409():
    client.delete("/tasks")
    client.delete("/availability")
    today = date.today().isoformat()
    client.post("/availability", json={
        "date": today,
        "start_time": "09:00",
        "end_time": "13:00",
    })

    res1 = client.post("/tasks", json={
        "name": "Task One",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    task1_id = res1.json()["task"]["id"]
    res2 = client.post("/tasks", json={
        "name": "Task Two",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    task2_id = res2.json()["task"]["id"]

    # Place Task 1 at 09:00 (ends 10:00), Task 2 at 10:00 (ends 11:00)
    client.post(f"/tasks/{task1_id}/reschedule", json={
        "date": today,
        "start_time": "09:00",
    })
    client.post(f"/tasks/{task2_id}/reschedule", json={
        "date": today,
        "start_time": "10:00",
    })

    # Try to extend Task 1 to 90 min (09:00 - 10:30, overlaps Task 2!)
    update_res = client.put(f"/tasks/{task1_id}", json={
        "name": "Task One Extended",
        "difficulty": 3,
        "duration": 90,
        "importance": 3,
    })
    assert update_res.status_code == 409
    assert "overlap" in update_res.json()["detail"].lower()

    # Ensure Task 1 duration remains 60
    t1 = next(t for t in client.get("/tasks").json() if t["id"] == task1_id)
    assert t1["duration"] == 60


def test_update_task_preserves_valid_manual_placement():
    client.delete("/tasks")
    client.delete("/availability")
    today = date.today().isoformat()
    client.post("/availability", json={
        "date": today,
        "start_time": "09:00",
        "end_time": "12:00",
    })

    create_res = client.post("/tasks", json={
        "name": "Focused Work",
        "difficulty": 2,
        "duration": 60,
        "importance": 3,
    })
    task_id = create_res.json()["task"]["id"]

    client.post(f"/tasks/{task_id}/reschedule", json={
        "date": today,
        "start_time": "09:00",
    })

    # Update to shorter duration and higher difficulty (safe with manual placement)
    update_res = client.put(f"/tasks/{task_id}", json={
        "name": "Ultra Focused Work",
        "difficulty": 5,
        "duration": 45,
        "importance": 5,
    })
    assert update_res.status_code == 200

    # Check schedule reflects the revised duration and name at the same placement slot
    sched = client.get("/schedule").json()
    scheduled_task = [e for e in sched["schedule"] if e.get("type") == "task"][0]
    assert scheduled_task["task"] == "Ultra Focused Work"
    assert scheduled_task["start_time"] == "09:00"
    assert scheduled_task["end_time"] == "09:45"
    assert scheduled_task["is_manual"] is True
def test_task_completion_default_false_on_creation():
    client.delete("/tasks")
    res = client.post("/tasks", json={
        "name": "Uncompleted New Task",
        "difficulty": 2,
        "duration": 30,
        "importance": 3,
    })
    assert res.status_code == 200
    task_data = res.json()["task"]
    assert task_data["completed"] is False

    tasks_res = client.get("/tasks")
    assert tasks_res.status_code == 200
    assert tasks_res.json()[0]["completed"] is False


def test_legacy_sqlite_schema_migration_preserves_data_and_defaults_completed_to_false(tmp_path):
    legacy_db_file = tmp_path / "legacy_test.db"
    conn = sqlite3.connect(str(legacy_db_file))
    with conn:
        conn.execute("""
            CREATE TABLE tasks (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 1 AND 5),
                duration INTEGER NOT NULL CHECK(duration > 0),
                importance INTEGER NOT NULL CHECK(importance BETWEEN 1 AND 5),
                deadline TEXT
            );
        """)
        conn.execute("""
            INSERT INTO tasks (id, name, difficulty, duration, importance, deadline)
            VALUES (1, 'Legacy Task A', 3, 45, 4, '2026-11-05'),
                   (2, 'Legacy Task B', 1, 15, 2, NULL);
        """)
        conn.execute("""
            CREATE TABLE manual_placements (
                task_id INTEGER PRIMARY KEY,
                date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
            );
        """)
        conn.execute("""
            CREATE TABLE availability (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                UNIQUE(date, start_time, end_time)
            );
        """)
        conn.execute("""
            CREATE TABLE settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        conn.execute("""
            CREATE TABLE feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_name TEXT NOT NULL,
                task_id INTEGER,
                energy INTEGER NOT NULL,
                difficulty INTEGER NOT NULL,
                duration INTEGER NOT NULL,
                actual_duration INTEGER,
                completed INTEGER NOT NULL,
                on_time INTEGER,
                rating INTEGER,
                completion_status TEXT,
                difficulty_feedback TEXT,
                timing_feedback TEXT,
                energy_impact TEXT,
                importance INTEGER
            );
        """)
        conn.execute("""
            INSERT INTO feedback (task_name, task_id, energy, difficulty, duration, completed)
            VALUES ('Legacy Task A', 1, 3, 3, 45, 1);
        """)
    conn.close()

    # Run migration on legacy database
    from services import db
    db.init_db(legacy_db_file)

    # Verify column existence via PRAGMA
    check_conn = sqlite3.connect(str(legacy_db_file))
    check_conn.row_factory = sqlite3.Row
    cols = {r["name"] for r in check_conn.execute("PRAGMA table_info(tasks)").fetchall()}
    assert "completed" in cols
    check_conn.close()

    # Load all data using db.load_all
    loaded = db.load_all(legacy_db_file)
    assert len(loaded["tasks"]) == 2
    task_a = next(t for t in loaded["tasks"] if t.id == 1)
    task_b = next(t for t in loaded["tasks"] if t.id == 2)
    assert task_a.completed is False
    assert task_b.completed is False
    assert task_a.name == "Legacy Task A"
    assert task_a.duration == 45
    assert len(loaded["feedback"]) == 1
    assert loaded["feedback"][0].task_name == "Legacy Task A"


def test_complete_and_reopen_task_via_patch_endpoint():
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Project Proposal",
        "difficulty": 4,
        "duration": 60,
        "importance": 5,
    })
    task_id = create_res.json()["task"]["id"]

    # 1. Mark complete
    patch_res = client.patch(f"/tasks/{task_id}/completion", json={"completed": True})
    assert patch_res.status_code == 200
    res_data = patch_res.json()
    assert res_data["completed"] is True
    assert res_data["task"]["completed"] is True
    assert res_data["message"] == "Task marked as completed"

    # Verify task in get /tasks
    get_res = client.get("/tasks")
    task_entry = next(t for t in get_res.json() if t["id"] == task_id)
    assert task_entry["completed"] is True

    # 2. Reopen task
    reopen_res = client.patch(f"/tasks/{task_id}/completion", json={"completed": False})
    assert reopen_res.status_code == 200
    reopen_data = reopen_res.json()
    assert reopen_data["completed"] is False
    assert reopen_data["task"]["completed"] is False
    assert reopen_data["message"] == "Task reopened"

    # Verify task in get /tasks is reopened
    get_res2 = client.get("/tasks")
    task_entry2 = next(t for t in get_res2.json() if t["id"] == task_id)
    assert task_entry2["completed"] is False


def test_task_completion_persistence_across_sqlite_reload():
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Persistent Completed Task",
        "difficulty": 3,
        "duration": 45,
        "importance": 4,
    })
    task_id = create_res.json()["task"]["id"]

    client.patch(f"/tasks/{task_id}/completion", json={"completed": True})

    # Direct DB inspection
    from services import db
    db_task = db.get_task(task_id, db_path=state_module.active_db_path)
    assert db_task is not None
    assert db_task.completed is True

    # Simulate backend restart by reinitializing state
    state_module.init_state(state_module.active_db_path)

    # Verify state reflects completed task
    reloaded_task = next(t for t in state_module.tasks if t.id == task_id)
    assert reloaded_task.completed is True

    tasks_res = client.get("/tasks")
    assert any(t["id"] == task_id and t["completed"] is True for t in tasks_res.json())

    # Now reopen and re-verify persistence
    client.patch(f"/tasks/{task_id}/completion", json={"completed": False})
    state_module.init_state(state_module.active_db_path)
    reloaded_task2 = next(t for t in state_module.tasks if t.id == task_id)
    assert reloaded_task2.completed is False


def test_task_completion_unknown_id_and_invalid_payload():
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Existing Task",
        "difficulty": 2,
        "duration": 30,
        "importance": 2,
    })
    task_id = create_res.json()["task"]["id"]

    # 404 for unknown task ID
    res_404 = client.patch("/tasks/88888/completion", json={"completed": True})
    assert res_404.status_code == 404
    assert "not found" in res_404.json()["detail"].lower()

    # 422 for missing body field
    res_422_empty = client.patch(f"/tasks/{task_id}/completion", json={})
    assert res_422_empty.status_code == 422

    # 422 for non-boolean type
    res_422_invalid = client.patch(f"/tasks/{task_id}/completion", json={"completed": "not-a-bool"})
    assert res_422_invalid.status_code == 422


def test_completed_task_excluded_from_scheduled_and_unscheduled_entries():
    client.delete("/tasks")
    client.delete("/availability")
    today = date.today().isoformat()
    client.post("/availability", json={"date": today, "start_time": "09:00", "end_time": "12:00"})

    res_a = client.post("/tasks", json={"name": "Task Alpha", "difficulty": 2, "duration": 45, "importance": 3})
    res_b = client.post("/tasks", json={"name": "Task Beta", "difficulty": 3, "duration": 45, "importance": 4})
    id_a = res_a.json()["task"]["id"]
    id_b = res_b.json()["task"]["id"]

    # Initially both tasks are scheduled
    sched1 = client.get("/schedule").json()
    task_names1 = [e["task"] for e in sched1["schedule"] if e.get("type") == "task"]
    assert "Task Alpha" in task_names1
    assert "Task Beta" in task_names1

    # Mark Task Alpha as completed
    client.patch(f"/tasks/{id_a}/completion", json={"completed": True})

    # Schedule must now exclude Task Alpha completely
    sched2 = client.get("/schedule").json()
    task_names2 = [e["task"] for e in sched2["schedule"] if e.get("type") == "task"]
    assert "Task Alpha" not in task_names2
    assert "Task Beta" in task_names2

    # Check unscheduled_tasks as well
    unscheduled_ids = [u["task_id"] for u in sched2.get("unscheduled_tasks", [])]
    assert id_a not in unscheduled_ids

    # Check tasks_total in schedule payload reflects active tasks
    assert sched2["tasks_total"] == 1


def test_completed_task_frees_slot_and_updates_capacity_statistics():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    today = date.today()
    # 60 minutes window today
    _isolate_test_api_windows({today: [("10:00", "11:00")]})

    # Task 1 takes the full 60 min
    res1 = client.post("/tasks", json={"name": "Primary Task", "difficulty": 4, "duration": 60, "importance": 5})
    # Task 2 cannot fit today because of 60 min capacity
    res2 = client.post("/tasks", json={"name": "Secondary Task", "difficulty": 2, "duration": 60, "importance": 2})
    id1 = res1.json()["task"]["id"]
    id2 = res2.json()["task"]["id"]

    sched_before = client.get("/schedule").json()
    today_tasks_before = [e for e in sched_before["schedule"] if e.get("type") == "task"]
    assert len(today_tasks_before) == 1
    assert today_tasks_before[0]["task"] == "Primary Task"

    # Mark Task 1 complete
    client.patch(f"/tasks/{id1}/completion", json={"completed": True})

    # Re-fetch schedule: Task 2 now takes the freed 60-min slot today!
    sched_after = client.get("/schedule").json()
    today_tasks_after = [e for e in sched_after["schedule"] if e.get("type") == "task"]
    assert len(today_tasks_after) == 1
    assert today_tasks_after[0]["task"] == "Secondary Task"
    assert today_tasks_after[0]["duration"] == 60
    assert sched_after["scheduled_minutes"] == 60
    assert sched_after["unused_minutes"] == 0


def test_manual_placement_cleanup_when_completing_task():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")
    today_date = date.today()
    today = today_date.isoformat()
    _isolate_test_api_windows({today_date: [("09:00", "12:00")]})

    create_res = client.post("/tasks", json={
        "name": "Manually Pinned Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 3,
    })
    task_id = create_res.json()["task"]["id"]

    client.post(f"/tasks/{task_id}/reschedule", json={
        "date": today,
        "start_time": "10:00",
    })

    assert task_id in state_module.manual_placements

    # Mark complete: manual placement must be cleaned up
    client.patch(f"/tasks/{task_id}/completion", json={"completed": True})
    assert task_id not in state_module.manual_placements

    # Check database: manual_placements table must have no record for task_id
    from services import db
    db_data = db.load_all(state_module.active_db_path)
    assert task_id not in db_data["manual_placements"]

    # Reopen task: must become eligible for automatic scheduling rather than restoring stale placement
    client.patch(f"/tasks/{task_id}/completion", json={"completed": False})
    assert task_id not in state_module.manual_placements
    sched = client.get("/schedule").json()
    placed_task = next(e for e in sched["schedule"] if e.get("type") == "task" and e.get("task_id") == task_id)
    # Automatic placement starts at earliest availability 09:00, not 10:00
    assert placed_task["is_manual"] is False
    assert placed_task["start_time"] == "09:00"


def test_task_completion_preserves_feedback_history():
    client.delete("/tasks")
    client.delete("/feedback")
    create_res = client.post("/tasks", json={
        "name": "Feedback Preserved Task",
        "difficulty": 3,
        "duration": 45,
        "importance": 4,
    })
    task_id = create_res.json()["task"]["id"]

    # Record feedback
    feedback_payload = {
        "task_name": "Feedback Preserved Task",
        "task_id": task_id,
        "energy": 4,
        "difficulty": 3,
        "duration": 45,
        "actual_duration": 40,
        "completed": True,
        "rating": 5,
        "completion_status": "completed",
    }
    fb_res = client.post("/feedback", json=feedback_payload)
    assert fb_res.status_code == 200

    # Complete and reopen task
    client.patch(f"/tasks/{task_id}/completion", json={"completed": True})
    client.patch(f"/tasks/{task_id}/completion", json={"completed": False})

    # Verify feedback remained intact
    get_fb = client.get("/feedback")
    assert get_fb.status_code == 200
    assert len(get_fb.json()) == 1
    assert get_fb.json()[0]["task_name"] == "Feedback Preserved Task"
    assert get_fb.json()[0]["rating"] == 5


def test_task_completion_db_failure_rolls_back_atomically(monkeypatch):
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Atomic Rollback Task",
        "difficulty": 2,
        "duration": 30,
        "importance": 3,
    })
    task_id = create_res.json()["task"]["id"]

    from services import db
    def failing_set_completion(tid, comp, db_path=None):
        raise sqlite3.OperationalError("Simulated database failure during completion")

    monkeypatch.setattr(db, "set_task_completion", failing_set_completion)

    res = client.patch(f"/tasks/{task_id}/completion", json={"completed": True})
    assert res.status_code == 500
    assert "Database error" in res.json()["detail"]

    # In-memory state must remain unmutated (completed == False)
    in_mem_task = next(t for t in state_module.tasks if t.id == task_id)
    assert in_mem_task.completed is False


def test_task_editing_compatibility_with_completion_status():
    client.delete("/tasks")
    create_res = client.post("/tasks", json={
        "name": "Completed Edit Task",
        "difficulty": 2,
        "duration": 30,
        "importance": 3,
    })
    task_id = create_res.json()["task"]["id"]

    # Mark completed
    client.patch(f"/tasks/{task_id}/completion", json={"completed": True})
    assert next(t for t in state_module.tasks if t.id == task_id).completed is True

    # Edit task fields via PUT /tasks/{task_id}
    edit_res = client.put(f"/tasks/{task_id}", json={
        "name": "Completed Edit Task Renamed",
        "difficulty": 4,
        "duration": 50,
        "importance": 5,
    })
    assert edit_res.status_code == 200
    updated = edit_res.json()["task"]
    assert updated["name"] == "Completed Edit Task Renamed"
    assert updated["completed"] is True

    # Direct DB inspection confirms completed remains True in SQLite
    from services import db
    db_task = db.get_task(task_id, db_path=state_module.active_db_path)
    assert db_task is not None
    assert db_task.name == "Completed Edit Task Renamed"
    assert db_task.completed is True


def test_time_block_creation_and_retrieval():
    client.delete("/time-blocks")
    target_date = (date.today() + timedelta(days=1)).isoformat()
    res = client.post("/time-blocks", json={
        "date": target_date,
        "start_time": "14:00",
        "end_time": "15:30",
        "type": "busy"
    })
    assert res.status_code == 200
    assert "Time block added" in res.json()["message"]

    res_get = client.get("/time-blocks")
    assert res_get.status_code == 200
    blocks = res_get.json()
    assert len(blocks) == 1
    assert blocks[0]["date"] == target_date
    assert blocks[0]["start_time"] == "14:00"
    assert blocks[0]["end_time"] == "15:30"
    assert blocks[0]["type"] == "busy"

    from services import db
    db_blocks = db.load_all(db_path=state_module.active_db_path)["time_blocks"]
    assert len(db_blocks) == 1
    assert db_blocks[0].start_time == "14:00"
    assert db_blocks[0].end_time == "15:30"


def test_time_block_deduplication_and_idempotency():
    client.delete("/time-blocks")
    target_date = (date.today() + timedelta(days=1)).isoformat()
    payload = {
        "date": target_date,
        "start_time": "10:00",
        "end_time": "11:00",
        "type": "busy"
    }
    res1 = client.post("/time-blocks", json=payload)
    assert res1.status_code == 200

    res2 = client.post("/time-blocks", json=payload)
    assert res2.status_code == 200
    assert "already exists" in res2.json()["message"]

    res_get = client.get("/time-blocks")
    assert len(res_get.json()) == 1
    target_d_obj = date.today() + timedelta(days=1)
    assert len([b for b in state_module.time_blocks if b.date == target_d_obj and b.start_time == "10:00"]) == 1


def test_time_block_validation_rejected_if_end_before_start():
    today_str = date.today().isoformat()
    res = client.post("/time-blocks", json={
        "date": today_str,
        "start_time": "14:00",
        "end_time": "13:00",
        "type": "busy"
    })
    assert res.status_code == 200
    assert "End time must be after start time" in res.json()["message"]


def test_scheduler_strictly_avoids_busy_block():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    target_date = (date.today() + timedelta(days=1)).isoformat()
    # Availability: 09:00 to 12:00
    client.post("/availability", json={
        "date": target_date,
        "start_time": "09:00",
        "end_time": "12:00"
    })
    # Busy block: 10:00 to 11:00
    client.post("/time-blocks", json={
        "date": target_date,
        "start_time": "10:00",
        "end_time": "11:00",
        "type": "busy"
    })
    # Task 1: 45 min
    client.post("/tasks", json={
        "name": "Morning Task 1",
        "difficulty": 3,
        "duration": 45,
        "importance": 5,
        "deadline": target_date
    })
    # Task 2: 45 min
    client.post("/tasks", json={
        "name": "Morning Task 2",
        "difficulty": 3,
        "duration": 45,
        "importance": 4,
        "deadline": target_date
    })

    res = client.get(f"/schedule?date={target_date}")
    assert res.status_code == 200
    sched = [item for item in res.json()["schedule"] if item.get("type") == "task"]
    assert len(sched) == 2

    # None of the scheduled tasks should overlap with 10:00-11:00 (600 - 660 min)
    for task_item in sched:
        start_m = task_item["start_minute"]
        end_m = task_item["end_minute"]
        assert end_m <= 600 or start_m >= 660, f"Task {task_item['task']} overlaps busy window: {start_m}-{end_m}"


def test_manual_reschedule_conflicting_with_busy_block_is_rejected():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    target_date = (date.today() + timedelta(days=1)).isoformat()
    client.post("/availability", json={
        "date": target_date,
        "start_time": "09:00",
        "end_time": "17:00"
    })
    client.post("/time-blocks", json={
        "date": target_date,
        "start_time": "13:00",
        "end_time": "14:00",
        "type": "busy"
    })
    create_res = client.post("/tasks", json={
        "name": "Draggable Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
        "deadline": target_date
    })
    task_id = create_res.json()["task"]["id"]

    # Try to manually place task overlapping the busy block (13:15 to 14:15)
    res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": target_date,
        "start_time": "13:15"
    })
    assert res.status_code == 400
    assert "busy block" in res.json()["detail"].lower()


def test_ml_pipeline_uses_standard_scaler_and_logistic_regression():
    from ml.personalization import train_model
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LogisticRegression
    from models.schemas import Feedback

    synthetic_feedback = [
        Feedback(task_name="Task A", energy=4, difficulty=3, duration=45, completed=True),
        Feedback(task_name="Task B", energy=2, difficulty=5, duration=90, completed=False),
        Feedback(task_name="Task C", energy=5, difficulty=1, duration=30, completed=True),
        Feedback(task_name="Task D", energy=1, difficulty=4, duration=60, completed=False),
    ]

    pipe = train_model(synthetic_feedback)
    assert pipe is not None
    assert isinstance(pipe, Pipeline)
    assert "scaler" in pipe.named_steps
    assert isinstance(pipe.named_steps["scaler"], StandardScaler)
    assert "classifier" in pipe.named_steps
    assert isinstance(pipe.named_steps["classifier"], LogisticRegression)

    # Scaling was fitted on training data: mean_ and scale_ exist
    scaler = pipe.named_steps["scaler"]
    assert len(scaler.mean_) == 3
    assert len(scaler.scale_) == 3
    # Check that predict_proba works
    prob = pipe.predict_proba([[3.0, 3.0, 45.0]])
    assert prob.shape == (1, 2)
    assert 0.0 <= prob[0][1] <= 1.0


def test_ml_pipeline_scaling_isolated_per_cv_fold(monkeypatch):
    """Verify that Leave-One-Out Cross-Validation fits StandardScaler independently on training folds."""
    from ml.personalization import evaluate_model
    from models.schemas import Feedback
    from sklearn.preprocessing import StandardScaler

    fitted_means = []
    original_fit = StandardScaler.fit

    def tracking_fit(self, X, y=None, **kwargs):
        res = original_fit(self, X, y, **kwargs)
        fitted_means.append(tuple(self.mean_))
        return res

    monkeypatch.setattr(StandardScaler, "fit", tracking_fit)

    synthetic_feedback = [
        Feedback(task_name=f"T{i}", energy=3, difficulty=3, duration=30 + i * 10, completed=bool(i % 2))
        for i in range(10)
    ]

    res = evaluate_model(synthetic_feedback)
    assert res["evaluation_status"] == "evaluated"
    assert res["sample_size"] == 10
    assert len(fitted_means) == 10
    unique_means = set(fitted_means)
    assert len(unique_means) == 10, "Scaler mean should vary across folds as each observation is held out"
    assert isinstance(res["model_brier_score"], float)
    assert isinstance(res["baseline_brier_score"], float)


def test_ml_training_safely_handles_sparse_and_single_class_data():
    from ml.personalization import train_model
    from models.schemas import Feedback

    # 0 records
    assert train_model([]) is None

    # Fewer than 4 records
    sparse = [Feedback(task_name="T1", energy=3, difficulty=2, duration=30, completed=True)]
    assert train_model(sparse) is None

    # 4 records but single class (all True)
    single_class_true = [
        Feedback(task_name=f"T{i}", energy=3, difficulty=2, duration=30, completed=True)
        for i in range(4)
    ]
    assert train_model(single_class_true) is None

    # 4 records but single class (all False)
    single_class_false = [
        Feedback(task_name=f"T{i}", energy=3, difficulty=2, duration=30, completed=False)
        for i in range(4)
    ]
    assert train_model(single_class_false) is None


def test_ml_evaluation_gated_by_sample_size_and_class_diversity():
    from ml.personalization import evaluate_model
    from models.schemas import Feedback

    # 9 records (less than 10)
    data_9 = [
        Feedback(task_name=f"T{i}", energy=3, difficulty=2, duration=30, completed=bool(i % 2))
        for i in range(9)
    ]
    res_9 = evaluate_model(data_9)
    assert res_9["evaluation_status"] == "insufficient_sample"
    assert res_9["data_status"] == "insufficient_sample"
    assert res_9["sample_size"] == 9
    assert res_9["model_brier_score"] is None
    assert "minimum sample size of 10" in res_9["message"]

    # 12 records but only 1 negative class
    data_11_true = [
        Feedback(task_name=f"T{i}", energy=3, difficulty=2, duration=30, completed=True)
        for i in range(11)
    ] + [Feedback(task_name="T_neg", energy=1, difficulty=5, duration=90, completed=False)]
    res_div = evaluate_model(data_11_true)
    assert res_div["evaluation_status"] == "insufficient_class_diversity"
    assert res_div["data_status"] == "insufficient_class_diversity"
    assert res_div["sample_size"] == 12
    assert res_div["positive_class_count"] == 11
    assert res_div["negative_class_count"] == 1
    assert res_div["model_brier_score"] is None
    assert "At least 2 completed and 2 not-completed" in res_div["message"]


def test_ml_evaluation_loocv_brier_score_and_baseline_calculation():
    from ml.personalization import evaluate_model
    from models.schemas import Feedback

    # Synthetic fixture with 12 samples (7 completed, 5 not completed)
    synthetic = [
        Feedback(task_name=f"Task_{i}", energy=4, difficulty=2, duration=30, completed=True)
        for i in range(7)
    ] + [
        Feedback(task_name=f"Task_{i+7}", energy=1, difficulty=5, duration=90, completed=False)
        for i in range(5)
    ]

    res = evaluate_model(synthetic)
    assert res["evaluation_status"] == "evaluated"
    assert res["data_status"] == "sufficient_sample"
    assert res["sample_size"] == 12
    assert res["positive_class_count"] == 7
    assert res["negative_class_count"] == 5
    assert res["class_distribution"] == {"completed": 7, "not_completed": 5}

    assert 0.0 <= res["model_brier_score"] <= 1.0
    assert 0.0 <= res["baseline_brier_score"] <= 1.0
    assert 0.0 <= res["model_accuracy"] <= 1.0
    assert 0.0 <= res["baseline_accuracy"] <= 1.0
    assert 0.0 <= res["model_balanced_accuracy"] <= 1.0
    assert 0.0 <= res["baseline_balanced_accuracy"] <= 1.0
    assert res["brier_score_improved"] == (res["model_brier_score"] < res["baseline_brier_score"])
    assert "Leave-One-Out Cross-Validation" in res["message"]
    assert "limitations" in res


def test_ml_evaluation_endpoint_get():
    client.delete("/feedback")

    # With empty feedback
    res_empty = client.get("/ml/evaluation")
    assert res_empty.status_code == 200
    data_empty = res_empty.json()
    assert data_empty["evaluation_status"] == "insufficient_sample"
    assert data_empty["sample_size"] == 0

    # Add 12 synthetic feedback entries via POST /feedback
    for i in range(12):
        client.post("/feedback", json={
            "task_name": f"Synthetic Task {i}",
            "energy": 4 if i < 8 else 1,
            "difficulty": 2 if i < 8 else 5,
            "duration": 30 if i < 8 else 60,
            "completed": (i < 8),
        })

    res_eval = client.get("/ml/evaluation")
    assert res_eval.status_code == 200
    data_eval = res_eval.json()
    assert data_eval["evaluation_status"] == "evaluated"
    assert data_eval["sample_size"] == 12
    assert data_eval["positive_class_count"] == 8
    assert data_eval["negative_class_count"] == 4
    assert isinstance(data_eval["model_brier_score"], float)
    assert isinstance(data_eval["baseline_brier_score"], float)


def test_ml_status_endpoint_distinguishes_training_and_evaluation():
    client.delete("/feedback")

    # 0 feedback
    st0 = client.get("/ml-status").json()
    assert st0["status"] == "collecting_feedback"
    assert st0["can_train"] is False
    assert st0["can_evaluate"] is False
    assert st0["evaluation_status"] == "insufficient_sample"

    # Add 4 records (trainable, but not evaluable)
    for i in range(4):
        client.post("/feedback", json={
            "task_name": f"Task {i}",
            "energy": 3,
            "difficulty": 3,
            "duration": 45,
            "completed": (i < 3),
        })

    st4 = client.get("/ml-status").json()
    assert st4["status"] == "ready"
    assert st4["can_train"] is True
    assert st4["can_evaluate"] is False
    assert st4["evaluation_status"] == "insufficient_sample"

    # Add 8 more (now 12 total, with 9 completed and 3 not completed)
    for i in range(4, 12):
        client.post("/feedback", json={
            "task_name": f"Task {i}",
            "energy": 4 if i < 10 else 2,
            "difficulty": 2 if i < 10 else 4,
            "duration": 30,
            "completed": (i < 10),
        })

    st12 = client.get("/ml-status").json()
    assert st12["status"] == "ready"
    assert st12["can_train"] is True
    assert st12["can_evaluate"] is True
    assert st12["evaluation_status"] == "evaluated"


def test_ml_evaluation_does_not_mutate_database():
    from services import db
    db_path = state_module.active_db_path

    # Initial state
    state_before = db.load_all(db_path=db_path)
    counts_before = {k: len(v) if isinstance(v, (list, dict)) else 1 for k, v in state_before.items()}

    # Call /ml/evaluation multiple times
    for _ in range(5):
        res = client.get("/ml/evaluation")
        assert res.status_code == 200

    state_after = db.load_all(db_path=db_path)
    counts_after = {k: len(v) if isinstance(v, (list, dict)) else 1 for k, v in state_after.items()}

    assert counts_before == counts_after


def test_scheduler_fallback_continues_to_work_with_scaled_pipeline():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/feedback")

    today_str = date.today().isoformat()
    client.post("/availability", json={
        "date": today_str,
        "start_time": "09:00",
        "end_time": "12:00",
    })
    client.post("/tasks", json={
        "name": "Pipeline Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
        "deadline": today_str,
    })

    # Schedule without ML
    res = client.get("/schedule")
    assert res.status_code == 200
    sched = res.json()["schedule"]
    assert len(sched) >= 1
    assert sched[0]["task"] == "Pipeline Task"
    assert sched[0]["predicted_success"] is None

    # Now add 4 feedback records to train scaled pipeline
    for i in range(4):
        client.post("/feedback", json={
            "task_name": f"FB {i}",
            "energy": 3 + (i % 2),
            "difficulty": 2 + (i % 3),
            "duration": 45,
            "completed": (i % 2 == 0),
        })

    res2 = client.get("/schedule")
    assert res2.status_code == 200
    sched2 = res2.json()["schedule"]
    assert len(sched2) >= 1
    assert sched2[0]["task"] == "Pipeline Task"
    assert isinstance(sched2[0]["predicted_success"], float)
    assert 0.0 <= sched2[0]["predicted_success"] <= 1.0


# ==============================================================================
# User-Journey Fixes: Scheduling and Busy Blocks Tests
# ==============================================================================

def test_past_busy_block_rejected_and_valid_future_accepted():
    client.delete("/time-blocks")
    yesterday_str = (date.today() - timedelta(days=1)).isoformat()
    tomorrow_str = (date.today() + timedelta(days=1)).isoformat()

    # 1. Past date rejection
    res_past_date = client.post("/time-blocks", json={
        "date": yesterday_str,
        "start_time": "10:00",
        "end_time": "11:00",
        "type": "busy"
    })
    assert res_past_date.status_code == 200
    assert "already passed" in res_past_date.json()["message"]
    assert "block" not in res_past_date.json()

    # 2. Past time on today rejection
    today_str = date.today().isoformat()
    past_time_start = "00:00"
    past_time_end = "01:00"
    if datetime.now().strftime("%H:%M") > "00:00":
        res_past_time = client.post("/time-blocks", json={
            "date": today_str,
            "start_time": past_time_start,
            "end_time": past_time_end,
            "type": "busy"
        })
        assert res_past_time.status_code == 200
        assert "already passed" in res_past_time.json()["message"]

    # 3. Invalid time range (end before start)
    res_invalid_range = client.post("/time-blocks", json={
        "date": tomorrow_str,
        "start_time": "14:00",
        "end_time": "12:00",
        "type": "busy"
    })
    assert res_invalid_range.status_code == 200
    assert "End time must be after start time" in res_invalid_range.json()["message"]

    # 4. Valid future block accepted
    res_future = client.post("/time-blocks", json={
        "date": tomorrow_str,
        "start_time": "10:00",
        "end_time": "11:30",
        "type": "busy"
    })
    assert res_future.status_code == 200
    assert "Time block added successfully" in res_future.json()["message"]
    assert res_future.json()["block"]["start_time"] == "10:00"


def test_recurring_busy_block_creation_past_time_allowed_and_expansion():
    client.delete("/time-blocks")
    today = date.today()
    today_weekday = today.weekday()

    # Weekly recurring block with today's weekday at 00:00-01:00 (which is past today)
    # Must be accepted because future occurrences are valid
    res_recurring = client.post("/time-blocks/weekly", json={
        "weekdays": [today_weekday],
        "start_time": "00:00",
        "end_time": "01:00"
    })
    assert res_recurring.status_code == 200
    assert "Weekly recurring busy block created" in res_recurring.json()["message"]
    rule_id = res_recurring.json()["rule"]["id"]

    # Effective time blocks should include today's expanded instance
    res_blocks = client.get("/time-blocks")
    assert res_blocks.status_code == 200
    blocks = res_blocks.json()
    assert any(b["start_time"] == "00:00" and b["end_time"] == "01:00" and b.get("is_recurring") for b in blocks)

    # Deleting the recurring rule removes it from effective blocks
    res_del = client.delete(f"/time-blocks/weekly/{rule_id}")
    assert res_del.status_code == 200
    res_blocks_after = client.get("/time-blocks")
    assert not any(b.get("recurring_rule_id") == rule_id for b in res_blocks_after.json())


def test_individual_time_block_deletion():
    client.delete("/time-blocks")
    d1 = (date.today() + timedelta(days=1)).isoformat()
    d2 = (date.today() + timedelta(days=2)).isoformat()

    client.post("/time-blocks", json={"date": d1, "start_time": "10:00", "end_time": "11:00", "type": "busy"})
    client.post("/time-blocks", json={"date": d2, "start_time": "14:00", "end_time": "15:00", "type": "busy"})

    # Check both exist
    res = client.get("/time-blocks")
    assert len(res.json()) == 2

    # Delete block 1 specifically
    del_res = client.delete(f"/time-blocks/block?date={d1}&start_time=10:00&end_time=11:00")
    assert del_res.status_code == 200

    # Block 2 remains
    res_after = client.get("/time-blocks")
    assert len(res_after.json()) == 1
    assert res_after.json()[0]["date"] == d2


def test_soft_weekday_preference_over_weekend():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    planning_start = date.today()
    horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]

    # Find first available weekday and first available weekend day in horizon
    weekday_candidate = next((d for d in horizon_dates if d.weekday() < 5), None)
    weekend_candidate = next((d for d in horizon_dates if d.weekday() >= 5), None)

    assert weekday_candidate is not None
    assert weekend_candidate is not None

    # Add equal availability to both days: 09:00 to 12:00
    _isolate_test_api_windows({
        weekday_candidate: [("09:00", "12:00")],
        weekend_candidate: [("09:00", "12:00")],
    })

    # Task with deadline at the end of the horizon: 90 mins
    client.post("/tasks", json={
        "name": "Weekday Preferred Task",
        "difficulty": 3,
        "duration": 90,
        "importance": 4,
        "deadline": horizon_dates[-1].isoformat()
    })

    sched_res = client.get("/schedule")
    assert sched_res.status_code == 200
    days = sched_res.json()["days"]

    # Weekday should have the task scheduled
    weekday_day = next(d for d in days if d["date"] == weekday_candidate.isoformat())
    weekend_day = next(d for d in days if d["date"] == weekend_candidate.isoformat())

    weekday_tasks = [t for t in weekday_day["schedule"] if t.get("type") == "task"]
    weekend_tasks = [t for t in weekend_day["schedule"] if t.get("type") == "task"]

    assert len(weekday_tasks) == 1
    assert weekday_tasks[0]["task"] == "Weekday Preferred Task"
    assert len(weekend_tasks) == 0


def test_weekend_used_when_deadline_requires_it():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    planning_start = date.today()
    horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]

    # Find the first weekend day
    weekend_candidate = next((d for d in horizon_dates if d.weekday() >= 5), None)
    assert weekend_candidate is not None

    # Availability only on the weekend candidate
    client.post("/availability", json={
        "date": weekend_candidate.isoformat(),
        "start_time": "09:00",
        "end_time": "12:00"
    })

    # Task with deadline on that weekend candidate
    client.post("/tasks", json={
        "name": "Weekend Due Task",
        "difficulty": 3,
        "duration": 90,
        "importance": 4,
        "deadline": weekend_candidate.isoformat()
    })

    sched_res = client.get(f"/schedule?date={weekend_candidate.isoformat()}")
    assert sched_res.status_code == 200
    weekend_tasks = [t for t in sched_res.json()["schedule"] if t.get("type") == "task"]
    assert len(weekend_tasks) == 1
    assert weekend_tasks[0]["task"] == "Weekend Due Task"


def test_long_task_split_across_two_days():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    planning_start = date.today()
    d1 = planning_start + timedelta(days=1)
    d2 = planning_start + timedelta(days=2)

    # Day 1 has 90 mins (09:00 - 10:30), Day 2 has 180 mins (09:00 - 12:00)
    _isolate_test_api_windows({
        d1: [("09:00", "10:30")],
        d2: [("09:00", "12:00")],
    })

    # 4-hour task (240 mins) - does not fit into Day 1 or Day 2 individually
    client.post("/tasks", json={
        "name": "Quarterly Strategy Doc",
        "difficulty": 4,
        "duration": 240,
        "importance": 5,
        "deadline": d2.isoformat()
    })

    res = client.get("/schedule")
    assert res.status_code == 200
    days = res.json()["days"]

    day1_sched = next(d for d in days if d["date"] == d1.isoformat())["schedule"]
    day2_sched = next(d for d in days if d["date"] == d2.isoformat())["schedule"]

    d1_tasks = [t for t in day1_sched if t.get("type") == "task"]
    d2_tasks = [t for t in day2_sched if t.get("type") == "task"]

    assert len(d1_tasks) == 1
    assert len(d2_tasks) == 2

    # Part 1: 90 mins on Day 1
    assert d1_tasks[0]["task"] == "Quarterly Strategy Doc (Part 1)"
    assert d1_tasks[0]["duration"] == 90
    assert d1_tasks[0]["total_duration"] == 240
    assert d1_tasks[0]["session_index"] == 1
    assert d1_tasks[0]["session_count"] == 3

    # Parts 2 and 3 use Day 2 capacity around the reserved recovery break.
    assert d2_tasks[0]["task"] == "Quarterly Strategy Doc (Part 2)"
    assert d2_tasks[0]["duration"] == 90
    assert d2_tasks[0]["session_index"] == 2
    assert d2_tasks[0]["session_count"] == 3
    assert d2_tasks[0]["start_time"] == "09:00"
    assert d2_tasks[0]["end_time"] == "10:30"
    assert d2_tasks[1]["task"] == "Quarterly Strategy Doc (Part 3)"
    assert d2_tasks[1]["duration"] == 60
    assert d2_tasks[1]["total_duration"] == 240
    assert d2_tasks[1]["session_index"] == 3
    assert d2_tasks[1]["session_count"] == 3
    assert d2_tasks[1]["start_time"] == "10:45"
    assert d2_tasks[1]["end_time"] == "11:45"

    # Total duration = 240m
    assert d1_tasks[0]["duration"] + sum(item["duration"] for item in d2_tasks) == 240


def test_long_task_split_exact_90_today_and_150_tomorrow():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    today = date.today()
    tomorrow = today + timedelta(days=1)

    # Today: 90 minutes (09:00-10:30); Tomorrow: 240 minutes (09:00-13:00)
    _isolate_test_api_windows({
        today: [("09:00", "10:30")],
        tomorrow: [("09:00", "13:00")],
    })

    # Task duration: 240 minutes
    res_task = client.post("/tasks", json={
        "name": "Full Stack Architecture Review",
        "difficulty": 4,
        "duration": 240,
        "importance": 5,
        "deadline": tomorrow.isoformat()
    })
    task_id = res_task.json()["task"]["id"]

    res = client.get("/schedule")
    assert res.status_code == 200
    days = res.json()["days"]

    today_sched = next(d for d in days if d["date"] == today.isoformat())["schedule"]
    tomorrow_sched = next(d for d in days if d["date"] == tomorrow.isoformat())["schedule"]

    today_tasks = [t for t in today_sched if t.get("type") == "task"]
    tomorrow_tasks = [t for t in tomorrow_sched if t.get("type") == "task"]

    # Schedule 90 minutes today and 150 tomorrow around its recovery reservation.
    assert len(today_tasks) == 1
    assert len(tomorrow_tasks) == 2

    # Both sessions tied to same logical task ID
    assert today_tasks[0]["task_id"] == task_id
    assert all(item["task_id"] == task_id for item in tomorrow_tasks)

    # Today: 90 mins (Part 1)
    assert today_tasks[0]["task"] == "Full Stack Architecture Review (Part 1)"
    assert today_tasks[0]["duration"] == 90
    assert today_tasks[0]["total_duration"] == 240
    assert today_tasks[0]["session_index"] == 1
    assert today_tasks[0]["session_count"] == 3
    assert today_tasks[0]["start_time"] == "09:00"
    assert today_tasks[0]["end_time"] == "10:30"

    # Tomorrow: Parts 2 and 3 total 150 minutes around the reserved break.
    assert tomorrow_tasks[0]["task"] == "Full Stack Architecture Review (Part 2)"
    assert tomorrow_tasks[0]["duration"] == 90
    assert tomorrow_tasks[0]["total_duration"] == 240
    assert tomorrow_tasks[0]["session_index"] == 2
    assert tomorrow_tasks[0]["session_count"] == 3
    assert tomorrow_tasks[0]["start_time"] == "09:00"
    assert tomorrow_tasks[0]["end_time"] == "10:30"
    assert tomorrow_tasks[1]["task"] == "Full Stack Architecture Review (Part 3)"
    assert tomorrow_tasks[1]["duration"] == 60
    assert tomorrow_tasks[1]["total_duration"] == 240
    assert tomorrow_tasks[1]["session_index"] == 3
    assert tomorrow_tasks[1]["session_count"] == 3
    assert tomorrow_tasks[1]["start_time"] == "10:45"
    assert tomorrow_tasks[1]["end_time"] == "11:45"

    # Assertions that aggregate scheduled minutes equal the original task duration
    aggregate_scheduled_minutes = sum(t["duration"] for t in today_tasks + tomorrow_tasks)
    assert aggregate_scheduled_minutes == 240
    assert len(res.json()["unscheduled_tasks"]) == 0


def test_long_task_split_across_multiple_windows_on_same_day():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    target_date = date.today() + timedelta(days=1)
    target_str = target_date.isoformat()

    # Window A: 09:00-10:30, Window B: 13:00-14:30
    _isolate_test_api_windows({
        target_date: [("09:00", "10:30"), ("13:00", "14:30")],
    })

    # Task needing 150 minutes - neither window can hold it alone
    client.post("/tasks", json={
        "name": "Full Stack Migration",
        "difficulty": 4,
        "duration": 150,
        "importance": 5,
        "deadline": target_str
    })

    res = client.get(f"/schedule?date={target_str}")
    assert res.status_code == 200
    tasks_on_day = [t for t in res.json()["schedule"] if t.get("type") == "task"]

    assert len(tasks_on_day) == 2
    assert tasks_on_day[0]["task"] == "Full Stack Migration (Part 1)"
    assert tasks_on_day[0]["duration"] == 90
    assert tasks_on_day[0]["start_time"] == "09:00"
    assert tasks_on_day[0]["end_time"] == "10:30"

    assert tasks_on_day[1]["task"] == "Full Stack Migration (Part 2)"
    assert tasks_on_day[1]["duration"] == 60
    assert tasks_on_day[1]["start_time"] == "13:00"
    assert tasks_on_day[1]["end_time"] == "14:00"

    assert tasks_on_day[0]["duration"] + tasks_on_day[1]["duration"] == 150


def test_long_task_insufficient_total_capacity_reports_remainder():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    d1_date = date.today() + timedelta(days=1)
    d2_date = date.today() + timedelta(days=2)
    d2 = d2_date.isoformat()

    # 90m on d1, 90m on d2 = 180m total capacity
    _isolate_test_api_windows({
        d1_date: [("09:00", "10:30")],
        d2_date: [("09:00", "10:30")],
    })

    # Task requiring 300 minutes
    client.post("/tasks", json={
        "name": "Massive Overhaul",
        "difficulty": 5,
        "duration": 300,
        "importance": 5,
        "deadline": d2
    })

    res = client.get("/schedule")
    assert res.status_code == 200
    payload = res.json()

    # Unscheduled remainder of 120m reported accurately
    unscheduled = payload["unscheduled_tasks"]
    assert len(unscheduled) == 1
    assert "Massive Overhaul" in unscheduled[0]["task"]
    assert unscheduled[0]["duration"] == 120
    assert unscheduled[0]["total_duration"] == 300
    assert "Only 180 of 300m scheduled" in unscheduled[0]["reason"]


def test_manual_placement_retains_required_recovery_break():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    target_date = (date.today() + timedelta(days=1)).isoformat()
    client.post("/availability", json={
        "date": target_date,
        "start_time": "09:00",
        "end_time": "17:00"
    })
    res_task = client.post("/tasks", json={
        "name": "Fixed Pinned Task",
        "difficulty": 3,
        "duration": 120,
        "importance": 4,
    })
    task_id = res_task.json()["task"]["id"]

    # Manually pin the task
    pin_res = client.post(f"/tasks/{task_id}/reschedule", json={
        "date": target_date,
        "start_time": "10:00"
    })
    assert pin_res.status_code == 200

    # Keep the manual placement fixed while splitting work around its required break.
    sched_res = client.get(f"/schedule?date={target_date}")
    assert sched_res.status_code == 200
    schedule = sched_res.json()["schedule"]
    tasks = [item for item in schedule if item.get("type") == "task"]
    breaks = [item for item in schedule if item.get("type") == "break"]
    assert [item["duration"] for item in tasks] == [90, 30]
    assert [item["task"] for item in tasks] == [
        "Fixed Pinned Task (Part 1)",
        "Fixed Pinned Task (Part 2)",
    ]
    assert all(item["is_manual"] for item in tasks)
    assert all(item["session_count"] == 2 for item in tasks)
    assert [(item["start_time"], item["end_time"]) for item in tasks] == [
        ("10:00", "11:30"),
        ("11:45", "12:15"),
    ]
    assert len(breaks) == 1
    assert (breaks[0]["start_time"], breaks[0]["end_time"], breaks[0]["duration"]) == (
        "11:30",
        "11:45",
        15,
    )


def test_recurring_busy_block_single_occurrence_removal_and_persistence(tmp_path):
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Add recurring rule for Mon, Wed, Fri (13:00 - 14:00)
    res_rec = client.post("/time-blocks/weekly", json={
        "weekdays": ["Monday", "Wednesday", "Friday"],
        "start_time": "13:00",
        "end_time": "14:00"
    })
    assert res_rec.status_code == 200
    rule_id = res_rec.json()["rule"]["id"]

    # Add one-off busy block for tomorrow
    tomorrow = date.today() + timedelta(days=1)
    client.post("/time-blocks", json={
        "date": tomorrow.isoformat(),
        "start_time": "16:00",
        "end_time": "17:00"
    })

    # Find the date corresponding to Wednesday in current horizon
    horizon_dates = [date.today() + timedelta(days=i) for i in range(7)]
    wed_date = next((d for d in horizon_dates if d.weekday() == 2), None)
    mon_date = next((d for d in horizon_dates if d.weekday() == 0), None)
    fri_date = next((d for d in horizon_dates if d.weekday() == 4), None)

    assert wed_date is not None, "Wednesday should exist in 7-day horizon"

    # Delete Wednesday's occurrence only via DELETE /time-blocks/block
    res_del = client.delete(f"/time-blocks/block?date={wed_date.isoformat()}&start_time=13:00&end_time=14:00")
    assert res_del.status_code == 200
    assert "occurrence removed" in res_del.json()["message"]

    # Verify recurring rule still retains all original weekdays [0, 2, 4]
    rules = client.get("/time-blocks/recurring").json()
    assert len(rules) == 1
    assert rules[0]["id"] == rule_id
    assert rules[0]["weekdays"] == [0, 2, 4]

    # Verify exception is recorded
    exceptions = client.get("/time-blocks/exceptions").json()
    assert any(e["rule_id"] == rule_id and e["exception_date"] == wed_date.isoformat() for e in exceptions)

    # Verify Wednesday does NOT have the 13:00-14:00 busy block, but Monday/Friday do
    effective_blocks = client.get("/time-blocks").json()
    wed_blocks = [b for b in effective_blocks if b["date"] == wed_date.isoformat() and b["start_time"] == "13:00"]
    assert len(wed_blocks) == 0

    if mon_date and mon_date != wed_date:
        mon_blocks = [b for b in effective_blocks if b["date"] == mon_date.isoformat() and b["start_time"] == "13:00"]
        assert len(mon_blocks) == 1
    if fri_date and fri_date != wed_date:
        fri_blocks = [b for b in effective_blocks if b["date"] == fri_date.isoformat() and b["start_time"] == "13:00"]
        assert len(fri_blocks) == 1

    # Verify the next week's Wednesday (wed_date + 7 days) still HAS the busy block!
    next_wed = wed_date + timedelta(days=7)
    next_blocks = state_module.get_effective_time_blocks_for_date(next_wed)
    next_wed_blocks = [b for b in next_blocks if b.start_time == "13:00" and b.end_time == "14:00"]
    assert len(next_wed_blocks) == 1, "Next week's Wednesday must remain active"

    # Verify one-off block on tomorrow still remains
    one_off = [b for b in effective_blocks if b["date"] == tomorrow.isoformat() and b["start_time"] == "16:00"]
    assert len(one_off) == 1
    assert one_off[0]["is_recurring"] is False

    # Test idempotency: deleting the same occurrence again does not fail or duplicate
    res_del_dup = client.delete(f"/time-blocks/block?date={wed_date.isoformat()}&start_time=13:00&end_time=14:00")
    assert res_del_dup.status_code == 200
    exceptions_after_dup = client.get("/time-blocks/exceptions").json()
    assert len([e for e in exceptions_after_dup if e["rule_id"] == rule_id and e["exception_date"] == wed_date.isoformat()]) == 1

    # Test persistence across reinitialization
    test_db = tmp_path / "persistence_test.db"
    state_module.init_state(test_db)
    # Re-run rule creation and removal on isolated test_db
    client.post("/time-blocks/weekly", json={
        "weekdays": ["Monday", "Wednesday", "Friday"],
        "start_time": "13:00",
        "end_time": "14:00"
    })
    client.delete(f"/time-blocks/block?date={wed_date.isoformat()}&start_time=13:00&end_time=14:00")
    # Reinitialize state
    state_module.init_state(test_db)
    reloaded_rules = client.get("/time-blocks/recurring").json()
    assert len(reloaded_rules) == 1
    assert reloaded_rules[0]["weekdays"] == [0, 2, 4]
    reloaded_effective = client.get("/time-blocks").json()
    reloaded_wed = [b for b in reloaded_effective if b["date"] == wed_date.isoformat() and b["start_time"] == "13:00"]
    assert len(reloaded_wed) == 0


def test_recurring_busy_block_scoped_exceptions_and_series_removal():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Add Rule 1: Mon, Wed (10:00 - 11:00)
    res1 = client.post("/time-blocks/weekly", json={
        "weekdays": ["Monday", "Wednesday"],
        "start_time": "10:00",
        "end_time": "11:00"
    })
    rule1_id = res1.json()["rule"]["id"]

    # Add Rule 2: Wed (15:00 - 16:00) on the same weekday
    res2 = client.post("/time-blocks/weekly", json={
        "weekdays": ["Wednesday"],
        "start_time": "15:00",
        "end_time": "16:00"
    })
    rule2_id = res2.json()["rule"]["id"]

    horizon_dates = [date.today() + timedelta(days=i) for i in range(7)]
    wed_date = next((d for d in horizon_dates if d.weekday() == 2), None)
    assert wed_date is not None

    # Delete occurrence of Rule 1 on wed_date
    res_del1 = client.delete(f"/time-blocks/block?date={wed_date.isoformat()}&start_time=10:00&end_time=11:00")
    assert res_del1.status_code == 200

    # Rule 2 on wed_date must NOT be affected!
    effective = client.get("/time-blocks").json()
    r1_wed = [b for b in effective if b["date"] == wed_date.isoformat() and b["start_time"] == "10:00"]
    r2_wed = [b for b in effective if b["date"] == wed_date.isoformat() and b["start_time"] == "15:00"]
    assert len(r1_wed) == 0, "Rule 1 on wed_date should be suppressed"
    assert len(r2_wed) == 1, "Rule 2 on wed_date must remain unaffected"

    # Series removal of Rule 1: removes rule 1 and its exception, but preserves Rule 2
    res_del_series = client.delete(f"/time-blocks/weekly/{rule1_id}")
    assert res_del_series.status_code == 200
    assert len(client.get("/time-blocks/recurring").json()) == 1

    # Exceptions for Rule 1 should be gone
    exceptions = client.get("/time-blocks/exceptions").json()
    assert not any(e["rule_id"] == rule1_id for e in exceptions)

    # Rule 2 still active
    effective2 = client.get("/time-blocks").json()
    r2_remaining = [b for b in effective2 if b["date"] == wed_date.isoformat() and b["start_time"] == "15:00"]
    assert len(r2_remaining) == 1


def test_recurring_busy_block_series_removal_and_clear_all():
    client.delete("/tasks")
    client.delete("/availability")
    client.delete("/time-blocks")

    # Add recurring rule for Sat, Sun
    res_rec = client.post("/time-blocks/weekly", json={
        "weekdays": ["Saturday", "Sunday"],
        "start_time": "10:00",
        "end_time": "12:00"
    })
    rule_id = res_rec.json()["rule"]["id"]

    # Add one-off block on tomorrow (future date to guarantee validity)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    res_one_off = client.post("/time-blocks", json={
        "date": tomorrow,
        "start_time": "15:00",
        "end_time": "16:00"
    })
    assert res_one_off.status_code == 200

    # Delete recurring series via DELETE /time-blocks/weekly/{rule_id}
    res_del_series = client.delete(f"/time-blocks/weekly/{rule_id}")
    assert res_del_series.status_code == 200
    assert "removed successfully" in res_del_series.json()["message"]

    # Recurring rule is gone
    assert len(client.get("/time-blocks/recurring").json()) == 0

    # One-off block remains
    remaining = client.get("/time-blocks").json()
    assert len(remaining) == 1
    assert remaining[0]["start_time"] == "15:00"

    # Clear all time blocks
    res_clear = client.delete("/time-blocks")
    assert res_clear.status_code == 200
    assert len(client.get("/time-blocks").json()) == 0
    assert len(client.get("/time-blocks/recurring").json()) == 0
    assert len(client.get("/time-blocks/exceptions").json()) == 0


def test_schema_migration_for_recurring_exceptions(tmp_path):
    # Simulate an older database that has recurring_busy_blocks but no recurring_busy_exceptions table
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.execute("""
        CREATE TABLE recurring_busy_blocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            weekdays TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            type TEXT NOT NULL DEFAULT 'busy',
            UNIQUE(weekdays, start_time, end_time, type)
        );
    """)
    conn.execute("INSERT INTO recurring_busy_blocks (weekdays, start_time, end_time, type) VALUES ('[0, 2]', '09:00', '10:00', 'busy');")
    conn.commit()
    conn.close()

    # Initialize state with this legacy db
    state_module.init_state(legacy_db)

    # Verify the rule was loaded without error
    rules = client.get("/time-blocks/recurring").json()
    assert len(rules) == 1
    assert rules[0]["weekdays"] == [0, 2]

    # Verify recurring_busy_exceptions table was created and can store exceptions
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    db.add_recurring_busy_exception(rules[0]["id"], tomorrow, db_path=legacy_db)
    exc_list = db.get_recurring_busy_exceptions(db_path=legacy_db)
    assert len(exc_list) == 1
    assert exc_list[0]["rule_id"] == rules[0]["id"]
    assert exc_list[0]["exception_date"] == tomorrow


def test_tenant_aware_migration_preserves_legacy_data_and_ids(tmp_path):
    legacy_db = tmp_path / "production_shaped_legacy.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.execute("PRAGMA foreign_keys = ON;")
    with conn:
        conn.execute("""
            CREATE TABLE tasks (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 1 AND 5),
                duration INTEGER NOT NULL CHECK(duration > 0),
                importance INTEGER NOT NULL CHECK(importance BETWEEN 1 AND 5),
                deadline TEXT,
                completed INTEGER NOT NULL DEFAULT 0
            );
        """)
        conn.execute("""
            CREATE TABLE manual_placements (
                task_id INTEGER PRIMARY KEY,
                date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
            );
        """)
        conn.execute("""
            CREATE TABLE availability (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                UNIQUE(date, start_time, end_time)
            );
        """)
        conn.execute("""
            CREATE TABLE time_blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'busy',
                UNIQUE(date, start_time, end_time, type)
            );
        """)
        conn.execute("""
            CREATE TABLE recurring_busy_blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                weekdays TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'busy',
                UNIQUE(weekdays, start_time, end_time, type)
            );
        """)
        conn.execute("""
            CREATE TABLE recurring_busy_exceptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id INTEGER NOT NULL,
                exception_date TEXT NOT NULL,
                UNIQUE(rule_id, exception_date),
                FOREIGN KEY(rule_id) REFERENCES recurring_busy_blocks(id) ON DELETE CASCADE
            );
        """)
        conn.execute("""
            CREATE TABLE settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        conn.execute("""
            CREATE TABLE feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_name TEXT NOT NULL,
                task_id INTEGER,
                energy INTEGER NOT NULL,
                difficulty INTEGER NOT NULL,
                duration INTEGER NOT NULL,
                actual_duration INTEGER,
                completed INTEGER NOT NULL,
                on_time INTEGER,
                rating INTEGER,
                completion_status TEXT,
                difficulty_feedback TEXT,
                timing_feedback TEXT,
                energy_impact TEXT,
                importance INTEGER
            );
        """)
        conn.execute("""
            CREATE TABLE readiness_checkins (
                date TEXT PRIMARY KEY,
                energy INTEGER NOT NULL CHECK(energy BETWEEN 1 AND 5),
                sleep_hours REAL,
                sleep_quality INTEGER,
                sleep_start TEXT,
                sleep_end TEXT
            );
        """)

        # Exact production rows
        conn.execute("INSERT INTO tasks (id, name, difficulty, duration, importance, deadline, completed) VALUES (1, 'DBMS', 2, 241, 5, '2026-10-30', 0);")
        conn.execute("INSERT INTO manual_placements (task_id, date, start_time) VALUES (1, '2026-10-29', '14:00');")
        conn.execute("INSERT INTO settings (key, value) VALUES ('current_energy', '1'), ('end_of_day', '23:00');")
        conn.execute("INSERT INTO availability (id, date, start_time, end_time) VALUES (27, '2026-10-18', '10:00', '13:00'), (29, '2026-10-18', '17:00', '20:00');")
        conn.execute("INSERT INTO feedback (id, task_name, task_id, energy, difficulty, duration, actual_duration, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, importance) VALUES (1, 'Feedback test', NULL, 4, 3, 45, NULL, 0, NULL, NULL, 'partial', 'about_right', 'good_time', 'energized', NULL);")
        conn.execute("INSERT INTO feedback (id, task_name, task_id, energy, difficulty, duration, actual_duration, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, importance) VALUES (2, 'Legacy feedback', NULL, 3, 2, 30, NULL, 1, 1, 4, NULL, NULL, NULL, NULL, NULL);")
        conn.execute("INSERT INTO feedback (id, task_name, task_id, energy, difficulty, duration, actual_duration, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, importance) VALUES (3, 'a', 4, 5, 1, 61, NULL, 1, NULL, NULL, 'completed', 'too_hard', 'too_early', 'same', NULL);")
        conn.execute("INSERT INTO feedback (id, task_name, task_id, energy, difficulty, duration, actual_duration, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, importance) VALUES (4, 'Task 2', NULL, 1, 5, 45, NULL, 0, NULL, 2, NULL, NULL, NULL, NULL, 3);")
        conn.execute("INSERT INTO readiness_checkins (date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end) VALUES ('2026-10-27', 4, 7.5, 4, '2026-10-26 23:00', '2026-10-27 06:30');")
    conn.close()

    # Run migration by initializing DB
    db.init_db(legacy_db)

    # Verify foreign key check passes
    conn2 = sqlite3.connect(str(legacy_db))
    conn2.row_factory = sqlite3.Row
    fk_check = conn2.execute("PRAGMA foreign_key_check;").fetchall()
    assert len(fk_check) == 0, f"Foreign key violations found: {fk_check}"

    # Verify legacy_owner exists with ID 1 and no password
    user1 = conn2.execute("SELECT * FROM users WHERE id = 1").fetchone()
    assert user1 is not None
    assert user1["username"] == "legacy_owner"
    assert user1["hashed_password"] is None

    # Verify all production rows and IDs preserved
    loaded = db.load_all(legacy_db, user_id=db.LEGACY_OWNER_ID)
    assert len(loaded["tasks"]) == 1
    assert loaded["tasks"][0].id == 1
    assert loaded["tasks"][0].name == "DBMS"
    assert loaded["tasks"][0].duration == 241
    assert loaded["manual_placements"][1]["date"] == date(2026, 10, 29)
    assert loaded["manual_placements"][1]["start_time"] == "14:00"

    assert len(loaded["availability"]) == 2
    assert loaded["settings"]["current_energy"] == 1
    assert loaded["settings"]["end_of_day"] == "23:00"
    assert len(loaded["feedback"]) == 4
    assert len(loaded["daily_checkins"]) == 1
    assert loaded["daily_checkins"][date(2026, 10, 27)].energy == 4

    # Idempotent re-initialization:
    db.init_db(legacy_db)
    re_users = conn2.execute("SELECT * FROM users").fetchall()
    assert len(re_users) == 1
    re_tasks = conn2.execute("SELECT * FROM tasks").fetchall()
    assert len(re_tasks) == 1
    conn2.close()


def test_tenant_aware_isolation_and_scoping(tmp_path):
    test_db = tmp_path / "tenant_isolation.db"
    db.init_db(test_db)

    # User 1 is legacy_owner (id=1). Create User 2 (alice)
    user2_id = db.create_user(username="alice", email="alice@example.com", db_path=test_db)
    assert user2_id == 2

    target_date = date(2026, 11, 1)

    # 1. Availability: identical windows do NOT conflict
    res_u1_avail = db.add_availability(
        Availability(date=target_date, start_time="09:00", end_time="17:00"),
        user_id=1, db_path=test_db
    )
    res_u2_avail = db.add_availability(
        Availability(date=target_date, start_time="09:00", end_time="17:00"),
        user_id=2, db_path=test_db
    )
    assert res_u1_avail is True
    assert res_u2_avail is True

    # 2. Time Blocks: identical busy blocks do NOT conflict
    res_u1_tb = db.add_time_block(
        TimeBlock(date=target_date, start_time="12:00", end_time="13:00", type="busy"),
        user_id=1, db_path=test_db
    )
    res_u2_tb = db.add_time_block(
        TimeBlock(date=target_date, start_time="12:00", end_time="13:00", type="busy"),
        user_id=2, db_path=test_db
    )
    assert res_u1_tb is True
    assert res_u2_tb is True

    # 3. Recurring Busy Blocks: identical weekly rules do NOT conflict
    rule1_id = db.add_recurring_busy_rule([0, 2, 4], "10:00", "11:30", "busy", user_id=1, db_path=test_db)
    rule2_id = db.add_recurring_busy_rule([0, 2, 4], "10:00", "11:30", "busy", user_id=2, db_path=test_db)
    assert rule1_id != rule2_id
    assert len(db.get_recurring_busy_rules(user_id=1, db_path=test_db)) == 1
    assert len(db.get_recurring_busy_rules(user_id=2, db_path=test_db)) == 1

    # 4. Recurring Exceptions: User 1 exception does not affect User 2
    exc_date = "2026-11-04"
    assert db.add_recurring_busy_exception(rule1_id, exc_date, user_id=1, db_path=test_db) is True
    # User 2 cannot add exception to User 1's rule
    assert db.add_recurring_busy_exception(rule1_id, exc_date, user_id=2, db_path=test_db) is False

    u1_exceptions = db.get_recurring_busy_exceptions(user_id=1, db_path=test_db)
    u2_exceptions = db.get_recurring_busy_exceptions(user_id=2, db_path=test_db)
    assert len(u1_exceptions) == 1
    assert len(u2_exceptions) == 0

    # 5. Settings: identical keys remain completely independent
    db.set_setting("end_of_day", "23:00", user_id=1, db_path=test_db)
    db.set_setting("end_of_day", "20:30", user_id=2, db_path=test_db)
    assert db.get_setting("end_of_day", user_id=1, db_path=test_db) == "23:00"
    assert db.get_setting("end_of_day", user_id=2, db_path=test_db) == "20:30"

    # 6. Readiness Check-ins: same date remains completely independent
    checkin1 = DailyCheckIn(date=target_date, energy=5, sleep_hours=8.5, sleep_quality=5)
    checkin2 = DailyCheckIn(date=target_date, energy=2, sleep_hours=4.0, sleep_quality=2)
    db.save_daily_checkin(checkin1, user_id=1, db_path=test_db)
    db.save_daily_checkin(checkin2, user_id=2, db_path=test_db)
    assert db.get_daily_checkin(target_date, user_id=1, db_path=test_db).energy == 5
    assert db.get_daily_checkin(target_date, user_id=2, db_path=test_db).energy == 2

    # 7. Tasks and manual placements scoping
    task1 = Task(id=101, name="User 1 Secret Task", difficulty=3, duration=60, importance=4)
    task2 = Task(id=102, name="User 2 Secret Task", difficulty=4, duration=90, importance=5)
    db.add_task(task1, user_id=1, db_path=test_db)
    db.add_task(task2, user_id=2, db_path=test_db)

    # Scoped reads
    assert db.get_task(101, user_id=1, db_path=test_db) is not None
    assert db.get_task(101, user_id=2, db_path=test_db) is None
    assert db.get_task(102, user_id=2, db_path=test_db) is not None
    assert db.get_task(102, user_id=1, db_path=test_db) is None

    # User 2 cannot delete User 1's task
    assert db.delete_task(101, user_id=2, db_path=test_db) is False
    assert db.get_task(101, user_id=1, db_path=test_db) is not None

    # Placements
    db.save_manual_placement(101, target_date, "14:00", user_id=1, db_path=test_db)
    with pytest.raises(ValueError):
        db.save_manual_placement(101, target_date, "15:00", user_id=2, db_path=test_db)

    # 8. Clearing data for User 2 leaves User 1 completely untouched
    db.clear_tasks(user_id=2, db_path=test_db)
    db.clear_availability(user_id=2, db_path=test_db)
    db.clear_time_blocks(user_id=2, db_path=test_db)
    db.clear_daily_checkins(user_id=2, db_path=test_db)

    # User 2 data is cleared
    u2_data = db.load_all(test_db, user_id=2)
    assert len(u2_data["tasks"]) == 0
    assert len(u2_data["availability"]) == 0
    assert len(u2_data["time_blocks"]) == 0
    assert len(u2_data["recurring_busy_rules"]) == 0
    assert len(u2_data["daily_checkins"]) == 0

    # User 1 data is completely intact
    u1_data = db.load_all(test_db, user_id=1)
    assert len(u1_data["tasks"]) == 1
    assert u1_data["tasks"][0].name == "User 1 Secret Task"
    assert len(u1_data["availability"]) == 1
    assert len(u1_data["time_blocks"]) == 1
    assert len(u1_data["recurring_busy_rules"]) == 1
    assert len(u1_data["recurring_busy_exceptions"]) == 1
    assert len(u1_data["daily_checkins"]) == 1


def test_per_request_state_isolation_two_users_via_api(tmp_path):
    test_db = tmp_path / "per_request_isolation.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    # User 1 is 1 (legacy_owner), create User 2 (alice)
    user2_id = db.create_user(username="alice", email="alice@test.local", db_path=test_db)
    assert user2_id == 2

    token1 = auth.create_access_token(user_id=1, username="legacy_owner", secret=TEST_SECRET)
    token2 = auth.create_access_token(user_id=2, username="alice", secret=TEST_SECRET)
    h1 = {"Authorization": f"Bearer {token1}"}
    h2 = {"Authorization": f"Bearer {token2}"}

    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    # 1. Identical availability and busy-blocks can exist for both users without conflict
    res1_avail = client.post("/availability", json={"date": tomorrow, "start_time": "09:00", "end_time": "17:00"}, headers=h1)
    res2_avail = client.post("/availability", json={"date": tomorrow, "start_time": "09:00", "end_time": "17:00"}, headers=h2)
    assert res1_avail.status_code == 200
    assert res2_avail.status_code == 200
    assert "added successfully" in res1_avail.json()["message"]
    assert "added successfully" in res2_avail.json()["message"]

    res1_tb = client.post("/time-blocks", json={"date": tomorrow, "start_time": "12:00", "end_time": "13:00", "type": "busy"}, headers=h1)
    res2_tb = client.post("/time-blocks", json={"date": tomorrow, "start_time": "12:00", "end_time": "13:00", "type": "busy"}, headers=h2)
    assert res1_tb.status_code == 200
    assert res2_tb.status_code == 200

    # 2. Tasks, completion states, placements, settings and readiness check-ins remain independent
    t1_res = client.post("/tasks", json={"name": "U1 Secret Task", "difficulty": 4, "duration": 60, "importance": 5}, headers=h1)
    t2_res = client.post("/tasks", json={"name": "U2 Public Task", "difficulty": 2, "duration": 30, "importance": 2}, headers=h2)
    assert t1_res.status_code == 200
    assert t2_res.status_code == 200
    t1_id = t1_res.json()["task"]["id"]
    t2_id = t2_res.json()["task"]["id"]

    # Verify task isolation on GET /tasks
    u1_tasks = client.get("/tasks", headers=h1).json()
    u2_tasks = client.get("/tasks", headers=h2).json()
    assert len(u1_tasks) == 1 and u1_tasks[0]["name"] == "U1 Secret Task"
    assert len(u2_tasks) == 1 and u2_tasks[0]["name"] == "U2 Public Task"

    # Task completion isolation
    comp_res = client.patch(f"/tasks/{t1_id}/completion", json={"completed": True}, headers=h1)
    assert comp_res.status_code == 200
    assert client.get("/tasks", headers=h1).json()[0]["completed"] is True
    assert client.get("/tasks", headers=h2).json()[0]["completed"] is False

    # Manual placement isolation
    resched_res2 = client.post(f"/tasks/{t2_id}/reschedule", json={"date": tomorrow, "start_time": "10:00"}, headers=h2)
    assert resched_res2.status_code == 200
    # User 1 cannot reschedule User 2's task
    resched_cross = client.post(f"/tasks/{t2_id}/reschedule", json={"date": tomorrow, "start_time": "10:00"}, headers=h1)
    assert resched_cross.status_code == 400 or resched_cross.status_code == 404

    # Settings isolation
    client.put("/settings", json={"end_of_day": "20:30"}, headers=h1)
    client.put("/settings", json={"end_of_day": "23:00"}, headers=h2)
    assert client.get("/settings", headers=h1).json()["end_of_day"] == "20:30"
    assert client.get("/settings", headers=h2).json()["end_of_day"] == "23:00"

    # Readiness check-ins isolation
    today_iso = date.today().isoformat()
    client.post("/readiness", json={"date": today_iso, "energy": 5, "sleep_hours": 8.0, "sleep_quality": 5}, headers=h1)
    client.post("/readiness", json={"date": today_iso, "energy": 2, "sleep_hours": 4.0, "sleep_quality": 2}, headers=h2)
    u1_readiness = client.get("/readiness", headers=h1).json()
    u2_readiness = client.get("/readiness", headers=h2).json()
    assert u1_readiness["checkin"]["energy"] == 5
    assert u1_readiness["readiness"]["score"] == 100.0
    assert u2_readiness["checkin"]["energy"] == 2
    assert u2_readiness["readiness"]["score"] < 40.0

    # 3. Recurring busy rules and exceptions do not affect another user
    r1_res = client.post("/time-blocks/weekly", json={"weekdays": [0, 2, 4], "start_time": "14:00", "end_time": "15:00"}, headers=h1)
    r2_res = client.post("/time-blocks/weekly", json={"weekdays": [0, 2, 4], "start_time": "14:00", "end_time": "15:00"}, headers=h2)
    rule1_id = r1_res.json()["rule"]["id"]
    rule2_id = r2_res.json()["rule"]["id"]
    assert rule1_id != rule2_id

    # Find the next Wednesday in horizon to remove occurrence for User 1 only
    planning_start = date.today()
    horizon = [planning_start + timedelta(days=i) for i in range(7)]
    wed_date = next((d for d in horizon if d.weekday() == 2), None)
    if wed_date:
        wed_iso = wed_date.isoformat()
        del_exc_res = client.delete(
            f"/time-blocks/block?date={wed_iso}&start_time=14:00&end_time=15:00&rule_id={rule1_id}",
            headers=h1,
        )
        assert del_exc_res.status_code == 200

        # User 1's time blocks on Wednesday do not contain 14:00 block
        u1_blocks = client.get("/time-blocks", headers=h1).json()
        assert not any(b["date"] == wed_iso and b["start_time"] == "14:00" for b in u1_blocks)

        # User 2's time blocks on Wednesday MUST still contain 14:00 block
        u2_blocks = client.get("/time-blocks", headers=h2).json()
        assert any(b["date"] == wed_iso and b["start_time"] == "14:00" for b in u2_blocks)

    # 4. Feedback and ML evaluation use only the relevant user's records
    for i, comp in enumerate([True, False, True, False]):
        client.post(
            "/feedback",
            json={
                "task_name": f"U1 Task {i}",
                "energy": 3,
                "difficulty": 3,
                "duration": 30,
                "completed": comp,
            },
            headers=h1,
        )

    u1_ml = client.get("/ml-status", headers=h1).json()
    u2_ml = client.get("/ml-status", headers=h2).json()
    assert u1_ml["status"] == "ready"
    assert u1_ml["can_train"] is True
    assert u1_ml["feedback_records"] == 4

    assert u2_ml["status"] == "collecting_feedback"
    assert u2_ml["can_train"] is False
    assert u2_ml["feedback_records"] == 0

    # 5. Schedule generation returns only the state associated with the request
    u1_sched = client.get("/schedule", headers=h1).json()
    u2_sched = client.get("/schedule", headers=h2).json()
    assert u1_sched["current_energy"] == 5
    assert u1_sched["end_of_day"] == "20:30"
    assert u2_sched["current_energy"] == 2
    assert u2_sched["end_of_day"] == "23:00"

    # 6. Clearing User 2's records leaves User 1 completely untouched
    client.delete("/tasks", headers=h2)
    client.delete("/time-blocks", headers=h2)
    client.delete("/availability", headers=h2)
    client.delete("/feedback", headers=h2)

    assert len(client.get("/tasks", headers=h2).json()) == 0
    assert len(client.get("/time-blocks", headers=h2).json()) == 0
    assert len(client.get("/availability", headers=h2).json()) == 0
    assert len(client.get("/feedback", headers=h2).json()) == 0

    # User 1 remains 100% intact
    assert len(client.get("/tasks", headers=h1).json()) == 1
    assert len(client.get("/availability", headers=h1).json()) == 1
    assert len(client.get("/feedback", headers=h1).json()) == 4
    assert len(client.get("/time-blocks/recurring", headers=h1).json()) == 1


def test_concurrent_multi_user_requests_isolation(tmp_path):
    import concurrent.futures

    test_db = tmp_path / "concurrent_isolation.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    # Ensure user 2 exists
    user2_id = db.create_user(username="bob", email="bob@test.local", db_path=test_db)
    assert user2_id == 2

    token1 = auth.create_access_token(user_id=1, username="legacy_owner", secret=TEST_SECRET)
    token2 = auth.create_access_token(user_id=2, username="bob", secret=TEST_SECRET)
    auth_headers = {
        1: {"Authorization": f"Bearer {token1}"},
        2: {"Authorization": f"Bearer {token2}"},
    }

    errors = []

    def perform_request(i: int):
        user_num = 1 if (i % 2 == 0) else 2
        prefix = f"U{user_num}-Task-{i}"
        headers = auth_headers[user_num]

        # Add task
        add_res = client.post(
            "/tasks",
            json={"name": prefix, "difficulty": 3, "duration": 30, "importance": 3},
            headers=headers,
        )
        if add_res.status_code != 200:
            return f"User {user_num} task add failed: {add_res.text}"

        # Fetch tasks
        list_res = client.get("/tasks", headers=headers)
        if list_res.status_code != 200:
            return f"User {user_num} task list failed: {list_res.text}"

        tasks = list_res.json()
        other_prefix = "U2-" if user_num == 1 else "U1-"
        for t in tasks:
            if t["name"].startswith(other_prefix):
                return f"Leaked task from other user! Found {t['name']} in User {user_num}'s list."
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(perform_request, i) for i in range(40)]
        for f in concurrent.futures.as_completed(futures):
            res = f.result()
            if res is not None:
                errors.append(res)

    assert errors == []


def test_fastapi_dependency_overrides_seam(tmp_path):
    test_db = tmp_path / "dep_override.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    user2_id = db.create_user(username="charlie", email="charlie@test.local", db_path=test_db)
    assert user2_id == 2

    # Add task for user 2 directly via DB
    db.add_task(
        Task(id=201, name="Charlie Special Task", difficulty=2, duration=45, importance=3),
        user_id=2,
        db_path=test_db,
    )

    from services.state import get_current_user_id

    # Inject dependency override for get_current_user_id
    app.dependency_overrides[get_current_user_id] = lambda: 2
    try:
        # Request with NO headers at all
        res = client.get("/tasks")
        assert res.status_code == 200
        tasks = res.json()
        assert len(tasks) == 1
        assert tasks[0]["name"] == "Charlie Special Task"
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)

    # After clearing override, default legacy owner (1) has 0 tasks
    res_default = client.get("/tasks")
    assert res_default.status_code == 200
    assert len(res_default.json()) == 0


def test_internal_user_scope_context_manager(tmp_path):
    test_db = tmp_path / "user_scope.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    user2_id = db.create_user(username="david", email="david@test.local", db_path=test_db)
    assert user2_id == 2

    from services.state import user_scope, get_user_state

    # Legacy owner default
    state_default = get_user_state()
    assert state_default.user_id == 1

    with user_scope(2):
        state_u2 = get_user_state()
        assert state_u2.user_id == 2

    # Restores to default
    state_after = get_user_state()
    assert state_after.user_id == 1


def test_health_endpoint_public_unauthenticated():
    response = client.get("/health", headers={"Authorization": ""})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_auth_register_and_login_flow(tmp_path):
    test_db = tmp_path / "auth_test.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    # 1. Register new user
    reg_res = client.post(
        "/auth/register",
        json={"username": "sarah_connor", "password": "SecretPassword123!", "email": "sarah@resistance.org"},
        headers={"Authorization": ""},
    )
    assert reg_res.status_code == 200
    reg_data = reg_res.json()
    assert "access_token" in reg_data
    assert reg_data["token_type"] == "bearer"
    assert reg_data["user"]["username"] == "sarah_connor"
    assert reg_data["user"]["email"] == "sarah@resistance.org"
    new_uid = reg_data["user"]["id"]
    token = reg_data["access_token"]

    # Verify default settings were initialized
    settings = db.get_all_settings(user_id=new_uid, db_path=test_db)
    assert settings.get("current_energy") == "3"
    assert settings.get("end_of_day") == "22:00"
    assert settings.get("continuous_work_minutes") == "90"
    assert settings.get("recovery_break_minutes") == "15"

    # 2. Verify /auth/me with newly issued token
    me_res = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["id"] == new_uid
    assert me_res.json()["username"] == "sarah_connor"

    # 3. Log in with registered credentials
    login_res = client.post(
        "/auth/login",
        json={"username": "sarah_connor", "password": "SecretPassword123!"},
        headers={"Authorization": ""},
    )
    assert login_res.status_code == 200
    login_data = login_res.json()
    assert "access_token" in login_data
    assert login_data["user"]["id"] == new_uid


def test_auth_register_case_insensitive_duplicate(tmp_path):
    test_db = tmp_path / "dup_test.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    reg1 = client.post(
        "/auth/register",
        json={"username": "SuperUser", "password": "StrongPassword99!"},
        headers={"Authorization": ""},
    )
    assert reg1.status_code == 200

    # Attempt registration with different case
    reg2 = client.post(
        "/auth/register",
        json={"username": "superuser", "password": "AnotherPassword99!"},
        headers={"Authorization": ""},
    )
    assert reg2.status_code == 400
    assert "Username or email is already taken" in reg2.json()["detail"]


def test_auth_register_password_policy(tmp_path):
    # Too short (< 12 chars)
    res_short = client.post(
        "/auth/register",
        json={"username": "short_pw_user", "password": "short123"},
        headers={"Authorization": ""},
    )
    assert res_short.status_code in {400, 422}

    # Too short username (< 3 chars)
    res_short_user = client.post(
        "/auth/register",
        json={"username": "ab", "password": "ValidPassword12345!"},
        headers={"Authorization": ""},
    )
    assert res_short_user.status_code in {400, 422}


def test_auth_login_generic_errors_prevent_enumeration(tmp_path):
    test_db = tmp_path / "enum_test.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    # Register one known user
    client.post(
        "/auth/register",
        json={"username": "valid_user", "password": "CorrectPassword123!"},
        headers={"Authorization": ""},
    )

    # Case A: Known user, wrong password
    res_wrong_pw = client.post(
        "/auth/login",
        json={"username": "valid_user", "password": "WrongPassword123!"},
        headers={"Authorization": ""},
    )
    assert res_wrong_pw.status_code == 401
    detail_wrong_pw = res_wrong_pw.json()["detail"]

    # Case B: Unknown user
    res_unknown_user = client.post(
        "/auth/login",
        json={"username": "non_existent_user_999", "password": "AnyPassword123!"},
        headers={"Authorization": ""},
    )
    assert res_unknown_user.status_code == 401
    detail_unknown = res_unknown_user.json()["detail"]

    # Case C: Unclaimed legacy owner (no password set)
    res_legacy_owner = client.post(
        "/auth/login",
        json={"username": "legacy_owner", "password": "AnyPassword123!"},
        headers={"Authorization": ""},
    )
    assert res_legacy_owner.status_code == 401
    detail_legacy = res_legacy_owner.json()["detail"]

    # Exactly identical generic error messages across all three failure modes
    assert detail_wrong_pw == "Invalid username or password"
    assert detail_unknown == "Invalid username or password"
    assert detail_legacy == "Invalid username or password"


def test_auth_inactive_user_rejected(tmp_path):
    test_db = tmp_path / "inactive_test.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    # Create inactive user directly in DB
    pw_hash = auth.hash_password("InactiveUserPass123!")
    inactive_uid = db.create_user(
        username="disabled_user",
        email="disabled@test.local",
        hashed_password=pw_hash,
        is_active=False,
        db_path=test_db,
    )

    # Login attempt must be rejected
    login_res = client.post(
        "/auth/login",
        json={"username": "disabled_user", "password": "InactiveUserPass123!"},
        headers={"Authorization": ""},
    )
    assert login_res.status_code == 401
    assert "inactive" in login_res.json()["detail"].lower()

    # Even with a forged/previously-valid token, protected endpoints must reject inactive user
    token = auth.create_access_token(user_id=inactive_uid, username="disabled_user", secret=TEST_SECRET)
    req_res = client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert req_res.status_code == 401
    assert "inactive" in req_res.json()["detail"].lower()


def test_token_validation_expired_malformed_and_invalid_signature():
    # Expired token
    expired_token = auth.create_access_token(
        user_id=1,
        username="legacy_owner",
        expires_delta=timedelta(seconds=-10),
        secret=TEST_SECRET,
    )
    exp_res = client.get("/tasks", headers={"Authorization": f"Bearer {expired_token}"})
    assert exp_res.status_code == 401
    assert "expired" in exp_res.json()["detail"].lower()

    # Invalid signature (signed with different secret)
    wrong_secret_token = auth.create_access_token(
        user_id=1,
        username="legacy_owner",
        secret="completely-different-wrong-secret-key-12345!",
    )
    wrong_sig_res = client.get("/tasks", headers={"Authorization": f"Bearer {wrong_secret_token}"})
    assert wrong_sig_res.status_code == 401
    assert "credentials" in wrong_sig_res.json()["detail"].lower()

    # Malformed tokens
    malformed_res1 = client.get("/tasks", headers={"Authorization": "Bearer not-a-real-jwt-token"})
    assert malformed_res1.status_code == 401

    malformed_res2 = client.get("/tasks", headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert malformed_res2.status_code == 401

    # Non-existent user ID in valid token
    ghost_token = auth.create_access_token(user_id=999999, username="ghost", secret=TEST_SECRET)
    ghost_res = client.get("/tasks", headers={"Authorization": f"Bearer {ghost_token}"})
    assert ghost_res.status_code == 401


def test_unauthenticated_requests_to_every_category_of_protected_endpoint():
    unauth_headers = {"Authorization": ""}
    endpoints = [
        ("GET", "/tasks", None),
        ("POST", "/tasks", {"name": "Hacker Task", "difficulty": 3, "duration": 30, "importance": 3}),
        ("GET", "/schedule", None),
        ("GET", "/energy", None),
        ("POST", "/energy", {"level": 4}),
        ("GET", "/availability", None),
        ("GET", "/time-blocks", None),
        ("GET", "/settings", None),
        ("GET", "/feedback", None),
        ("GET", "/readiness", None),
        ("GET", "/auth/me", None),
        ("POST", "/auth/logout", None),
    ]

    for method, path, body in endpoints:
        if method == "GET":
            res = client.get(path, headers=unauth_headers)
        elif method == "POST":
            res = client.post(path, json=body, headers=unauth_headers)
        assert res.status_code == 401, f"Endpoint {method} {path} unexpectedly allowed unauthenticated access (status {res.status_code})"


def test_legacy_owner_bootstrap_cli(tmp_path):
    from cli.bootstrap_owner import bootstrap_legacy_owner

    test_db = state_module.get_active_db_path()
    db.init_db(test_db)

    # Confirm legacy owner (id=1) initially has no password
    owner_before = db.get_user_by_id(1, db_path=test_db)
    assert owner_before is not None
    assert owner_before["hashed_password"] is None
    assert owner_before["username"] == "legacy_owner"

    # Seed data belonging to user 1
    db.add_task(Task(id=1, name="Original Data", difficulty=3, duration=60, importance=3), user_id=1, db_path=test_db)

    # 1. Password too short fails
    code_short = bootstrap_legacy_owner(
        username="claimed_admin",
        password="short",
        db_path=test_db,
        interactive=False,
    )
    assert code_short == 1
    assert db.get_user_by_id(1, db_path=test_db)["hashed_password"] is None

    # 2. Valid bootstrap succeeds
    code_ok = bootstrap_legacy_owner(
        username="claimed_admin",
        password="ValidBootstrapPassword123!",
        email="admin@dayplan.local",
        db_path=test_db,
        interactive=False,
    )
    assert code_ok == 0

    # Verify user 1 credentials updated and id=1 preserved
    owner_after = db.get_user_by_id(1, db_path=test_db)
    assert owner_after["id"] == 1
    assert owner_after["username"] == "claimed_admin"
    assert owner_after["email"] == "admin@dayplan.local"
    assert owner_after["hashed_password"] is not None
    assert auth.verify_password("ValidBootstrapPassword123!", owner_after["hashed_password"])

    # Original task data for user 1 still exists intact
    u1_tasks = db.load_all(test_db, user_id=1)["tasks"]
    assert len(u1_tasks) == 1
    assert u1_tasks[0].name == "Original Data"

    # 3. Repeated bootstrap attempt is refused
    code_repeat = bootstrap_legacy_owner(
        username="hacker",
        password="AnotherPassword123!",
        db_path=test_db,
        interactive=False,
    )
    assert code_repeat == 1

    # 4. Bootstrap user can now log in via API
    login_res = client.post(
        "/auth/login",
        json={"username": "claimed_admin", "password": "ValidBootstrapPassword123!"},
        headers={"Authorization": ""},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    # And read original tasks
    task_res = client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert task_res.status_code == 200
    assert len(task_res.json()) == 1
    assert task_res.json()[0]["name"] == "Original Data"


def test_two_accounts_end_to_end_isolation(tmp_path):
    test_db = tmp_path / "e2e_isolation.db"
    db.init_db(test_db)
    state_module.init_state(test_db)

    # Register User A
    res_a = client.post(
        "/auth/register",
        json={"username": "user_alpha", "password": "AlphaPassword123!"},
        headers={"Authorization": ""},
    )
    token_a = res_a.json()["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    # Register User B
    res_b = client.post(
        "/auth/register",
        json={"username": "user_beta", "password": "BetaPassword123!"},
        headers={"Authorization": ""},
    )
    token_b = res_b.json()["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Alpha creates a task
    t_res = client.post(
        "/tasks",
        json={"name": "Alpha Secret Task", "difficulty": 4, "duration": 45, "importance": 5},
        headers=headers_a,
    )
    assert t_res.status_code == 200
    alpha_task_id = t_res.json()["task"]["id"]

    # Beta cannot see Alpha's task
    beta_tasks = client.get("/tasks", headers=headers_b).json()
    assert len(beta_tasks) == 0

    # Beta cannot update or complete Alpha's task
    comp_res = client.patch(f"/tasks/{alpha_task_id}/completion", json={"completed": True}, headers=headers_b)
    assert comp_res.status_code in {400, 404}

    # Beta cannot delete Alpha's task
    del_res = client.delete(f"/tasks/{alpha_task_id}", headers=headers_b)
    assert del_res.status_code in {400, 404}

    # Settings isolation
    client.put("/settings", json={"end_of_day": "18:00"}, headers=headers_a)
    client.put("/settings", json={"end_of_day": "23:00"}, headers=headers_b)

    assert client.get("/settings", headers=headers_a).json()["end_of_day"] == "18:00"
    assert client.get("/settings", headers=headers_b).json()["end_of_day"] == "23:00"


def test_rate_limiting_login_enforced():
    from services.limiter import limiter
    limiter.reset()

    # The login rate limit is 5/minute.
    # Attempts 1 through 5 should hit the endpoint and return 401 for bad credentials.
    for i in range(5):
        res = client.post(
            "/auth/login",
            json={"username": f"nonexistent_user_{i}", "password": "WrongPassword123!"},
            headers={"Authorization": ""},
        )
        assert res.status_code == 401, f"Attempt {i+1} failed with status {res.status_code}"
        assert res.json()["detail"] == "Invalid username or password"

    # Attempt 6 should be rate-limited with HTTP 429
    res_limited = client.post(
        "/auth/login",
        json={"username": "nonexistent_user_6", "password": "WrongPassword123!"},
        headers={"Authorization": ""},
    )
    assert res_limited.status_code == 429
    assert res_limited.json()["detail"] == "Too many requests. Please try again later."

    # After reset, rate limit clears and request proceeds again
    limiter.reset()
    res_after_reset = client.post(
        "/auth/login",
        json={"username": "nonexistent_user_after", "password": "WrongPassword123!"},
        headers={"Authorization": ""},
    )
    assert res_after_reset.status_code == 401


def test_rate_limiting_register_enforced():
    from services.limiter import limiter
    limiter.reset()

    # Registration limit is 3/minute.
    for i in range(3):
        res = client.post(
            "/auth/register",
            json={"username": f"ratelimit_user_{i}", "password": "ValidPassword123!"},
            headers={"Authorization": ""},
        )
        assert res.status_code == 200, f"Registration {i+1} failed with status {res.status_code}"

    # 4th registration attempt must be rate-limited with HTTP 429
    res_limited = client.post(
        "/auth/register",
        json={"username": "ratelimit_user_4", "password": "ValidPassword123!"},
        headers={"Authorization": ""},
    )
    assert res_limited.status_code == 429
    assert res_limited.json()["detail"] == "Too many requests. Please try again later."

    # After reset, registration is allowed again
    limiter.reset()
    res_after_reset = client.post(
        "/auth/register",
        json={"username": "ratelimit_user_after", "password": "ValidPassword123!"},
        headers={"Authorization": ""},
    )
    assert res_after_reset.status_code == 200


def test_dummy_password_verification_invoked(monkeypatch):
    dummy_calls = []
    user_password_calls = []

    orig_verify_dummy = auth.verify_dummy_password
    orig_verify = auth.verify_password

    def fake_verify_dummy(plain_password):
        dummy_calls.append(plain_password)
        return orig_verify_dummy(plain_password)

    def fake_verify(plain_password, hashed_password):
        if hashed_password != auth.get_dummy_password_hash():
            user_password_calls.append((plain_password, hashed_password))
        return orig_verify(plain_password, hashed_password)

    monkeypatch.setattr(auth, "verify_dummy_password", fake_verify_dummy)
    monkeypatch.setattr(auth, "verify_password", fake_verify)

    test_db = state_module.get_active_db_path()

    # Case 1: Non-existent user
    res1 = client.post(
        "/auth/login",
        json={"username": "non_existent_user_999", "password": "DummyTestPassword123!"},
        headers={"Authorization": ""},
    )
    assert res1.status_code == 401
    assert res1.json()["detail"] == "Invalid username or password"
    assert len(dummy_calls) == 1
    assert dummy_calls[0] == "DummyTestPassword123!"
    assert len(user_password_calls) == 0

    # Case 2: User exists but has no password (e.g. legacy owner before bootstrap)
    owner = db.get_user_by_id(1, db_path=test_db)
    assert owner is not None and owner["hashed_password"] is None
    dummy_calls.clear()
    user_password_calls.clear()

    res2 = client.post(
        "/auth/login",
        json={"username": "legacy_owner", "password": "SomeAttemptPassword123!"},
        headers={"Authorization": ""},
    )
    assert res2.status_code == 401
    assert res2.json()["detail"] == "Invalid username or password"
    assert len(dummy_calls) == 1
    assert dummy_calls[0] == "SomeAttemptPassword123!"
    assert len(user_password_calls) == 0

    # Case 3: Real registered user with password -> dummy verification NOT called, real user verification IS called
    client.post(
        "/auth/register",
        json={"username": "real_user_verification", "password": "CorrectPassword123!"},
        headers={"Authorization": ""},
    )
    dummy_calls.clear()
    user_password_calls.clear()

    res3 = client.post(
        "/auth/login",
        json={"username": "real_user_verification", "password": "WrongPassword123!"},
        headers={"Authorization": ""},
    )
    assert res3.status_code == 401
    assert res3.json()["detail"] == "Invalid username or password"
    assert len(dummy_calls) == 0
    assert len(user_password_calls) == 1


def test_jwt_secret_production_fail_closed(monkeypatch):
    monkeypatch.setenv("DAYPLAN_ENV", "production")
    monkeypatch.delenv("DAYPLAN_JWT_SECRET", raising=False)
    auth.reset_jwt_secret_cache()

    # 1. Missing secret in production raises RuntimeError
    with pytest.raises(RuntimeError, match="DAYPLAN_JWT_SECRET environment variable to be set"):
        auth.get_jwt_secret()

    # 2. Secret too short (< 32 chars) in production raises ValueError
    monkeypatch.setenv("DAYPLAN_JWT_SECRET", "short_secret_123")
    auth.reset_jwt_secret_cache()
    with pytest.raises(ValueError, match="at least 32 characters long"):
        auth.get_jwt_secret()

    # 3. Secret lacking character variety in production raises ValueError
    monkeypatch.setenv("DAYPLAN_JWT_SECRET", "a" * 32)
    auth.reset_jwt_secret_cache()
    with pytest.raises(ValueError, match="sufficient character variety"):
        auth.get_jwt_secret()

    # 4. Valid production secret succeeds
    valid_prod_secret = "a" * 20 + "B" * 10 + "1" * 10 + "!#$%"
    monkeypatch.setenv("DAYPLAN_JWT_SECRET", valid_prod_secret)
    auth.reset_jwt_secret_cache()
    secret = auth.get_jwt_secret()
    assert secret == valid_prod_secret


def test_jwt_secret_caching_and_persistence(tmp_path, monkeypatch):
    temp_db_path = tmp_path / "db_store" / "dayplan.db"
    temp_secret_file = tmp_path / "db_store" / ".jwt_secret"

    monkeypatch.setenv("DAYPLAN_DB_PATH", str(temp_db_path))
    monkeypatch.delenv("DAYPLAN_ENV", raising=False)
    monkeypatch.delenv("DAYPLAN_JWT_SECRET", raising=False)
    auth.reset_jwt_secret_cache()

    # 1. First retrieval generates and caches secret
    secret1 = auth.get_jwt_secret()
    assert len(secret1) >= 32
    assert temp_secret_file.exists()

    # 2. Modifying the file on disk without clearing cache still returns the cached secret
    temp_secret_file.write_text("modified_on_disk_secret_32_characters_long_variety!", encoding="utf-8")
    assert auth.get_jwt_secret() == secret1

    # 3. After resetting the cache, it re-reads from disk
    auth.reset_jwt_secret_cache()
    secret2 = auth.get_jwt_secret()
    assert secret2 == "modified_on_disk_secret_32_characters_long_variety!"
    assert secret2 != secret1


def test_database_error_non_disclosure(monkeypatch):
    """Simulated database failures must not disclose table names, SQL details, file paths, or exception text."""
    sensitive_error_msg = "no such table: secret_internal_records at c:/production/secret_data.db"

    def fake_db_failure(*args, **kwargs):
        raise sqlite3.OperationalError(sensitive_error_msg)

    # 1. POST /tasks
    monkeypatch.setattr(db, "add_task", fake_db_failure)
    res = client.post("/tasks", json={"name": "Test Task", "difficulty": 3, "duration": 30, "importance": 3})
    assert res.status_code == 500
    assert res.json()["detail"] == "Database error: An internal database error occurred."
    assert "secret_internal_records" not in res.text
    assert "c:/production" not in res.text
    assert sensitive_error_msg not in res.text

    # 2. PUT /settings
    monkeypatch.setattr(db, "set_settings", fake_db_failure)
    res_set = client.put("/settings", json={"end_of_day": "21:00"})
    assert res_set.status_code == 500
    assert res_set.json()["detail"] == "Database error: An internal database error occurred."
    assert "secret_internal_records" not in res_set.text

    # 3. POST /feedback
    monkeypatch.setattr(db, "add_feedback", fake_db_failure)
    res_fb = client.post(
        "/feedback",
        json={"task_name": "Test Task", "task_id": 1, "completed": True, "energy": 4, "difficulty": 3, "duration": 30},
    )
    assert res_fb.status_code == 500
    assert res_fb.json()["detail"] == "Database error: An internal database error occurred."
    assert "secret_internal_records" not in res_fb.text


def test_registration_conflict_handling_and_generic_response():
    """Duplicate usernames and emails must return identical generic 400 response without disclosing email presence."""
    from services.limiter import limiter
    limiter.reset()

    # Register initial account
    reg1 = client.post(
        "/auth/register",
        json={"username": "conflict_user", "password": "ConflictPassword123!", "email": "conflict@example.com"},
        headers={"Authorization": ""},
    )
    assert reg1.status_code == 200

    # 1. Duplicate username (exact match)
    reg_dup_user = client.post(
        "/auth/register",
        json={"username": "conflict_user", "password": "AnotherPassword123!", "email": "different@example.com"},
        headers={"Authorization": ""},
    )
    assert reg_dup_user.status_code == 400
    assert reg_dup_user.json()["detail"] == "Username or email is already taken"

    # 2. Duplicate username (different case)
    reg_case_user = client.post(
        "/auth/register",
        json={"username": "CONFLICT_USER", "password": "AnotherPassword123!", "email": "diff2@example.com"},
        headers={"Authorization": ""},
    )
    assert reg_case_user.status_code == 400
    assert reg_case_user.json()["detail"] == "Username or email is already taken"

    limiter.reset()

    # 3. Duplicate email (exact match) with different username
    reg_dup_email = client.post(
        "/auth/register",
        json={"username": "unique_username_1", "password": "AnotherPassword123!", "email": "conflict@example.com"},
        headers={"Authorization": ""},
    )
    assert reg_dup_email.status_code == 400
    assert reg_dup_email.json()["detail"] == "Username or email is already taken"

    # 4. Duplicate email (case-insensitive) with different username
    reg_case_email = client.post(
        "/auth/register",
        json={"username": "unique_username_2", "password": "AnotherPassword123!", "email": "CONFLICT@EXAMPLE.COM"},
        headers={"Authorization": ""},
    )
    assert reg_case_email.status_code == 400
    assert reg_case_email.json()["detail"] == "Username or email is already taken"


def test_registration_non_unique_integrity_error_does_not_mask_as_conflict(monkeypatch):
    """Integrity errors not related to unique constraints on username or email must return 500, not 400."""
    def fake_db_not_null(*args, **kwargs):
        raise sqlite3.IntegrityError("NOT NULL constraint failed: users.is_active")

    monkeypatch.setattr(db, "create_user", fake_db_not_null)
    res = client.post(
        "/auth/register",
        json={"username": "new_unique_user", "password": "ValidPassword123!"},
        headers={"Authorization": ""},
    )
    assert res.status_code == 500
    assert res.json()["detail"] == "Database error: An internal database error occurred."
    assert "NOT NULL" not in res.text


def test_server_side_token_revocation_and_logout():
    """Logging out must increment token_version and immediately invalidate all outstanding access tokens."""
    # 1. Register User A
    res_a = client.post(
        "/auth/register",
        json={"username": "revocation_alpha", "password": "AlphaPassword123!"},
        headers={"Authorization": ""},
    )
    token_a1 = res_a.json()["access_token"]
    headers_a1 = {"Authorization": f"Bearer {token_a1}"}

    # Register User B
    res_b = client.post(
        "/auth/register",
        json={"username": "revocation_beta", "password": "BetaPassword123!"},
        headers={"Authorization": ""},
    )
    token_b = res_b.json()["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Verify both can access /tasks
    assert client.get("/tasks", headers=headers_a1).status_code == 200
    assert client.get("/tasks", headers=headers_b).status_code == 200

    # User A logs out
    logout_res = client.post("/auth/logout", headers=headers_a1)
    assert logout_res.status_code == 200
    assert "logged out" in logout_res.json()["message"].lower()

    # User A's token is now revoked
    revoked_res = client.get("/tasks", headers=headers_a1)
    assert revoked_res.status_code == 401
    assert "revoked" in revoked_res.json()["detail"].lower()

    # User B's token is NOT revoked (isolation)
    assert client.get("/tasks", headers=headers_b).status_code == 200

    # User A logs in again -> gets new token with incremented version
    login_res = client.post(
        "/auth/login",
        json={"username": "revocation_alpha", "password": "AlphaPassword123!"},
        headers={"Authorization": ""},
    )
    token_a2 = login_res.json()["access_token"]
    assert token_a2 != token_a1
    headers_a2 = {"Authorization": f"Bearer {token_a2}"}

    # New token works
    assert client.get("/tasks", headers=headers_a2).status_code == 200
    # Old token still fails
    assert client.get("/tasks", headers=headers_a1).status_code == 401


def test_token_version_schema_migration_existing_users(tmp_path):
    """Additive migration safely adds token_version to existing users tables and defaults to 1."""
    legacy_db = tmp_path / "legacy_v1.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.execute("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL COLLATE NOCASE,
            email TEXT UNIQUE COLLATE NOCASE,
            hashed_password TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
    """)
    conn.execute("INSERT INTO users (id, username, email) VALUES (1, 'legacy_owner', NULL);")
    conn.execute("INSERT INTO users (id, username, email) VALUES (2, 'alice', 'alice@test.local');")
    conn.commit()
    conn.close()

    # Run init_db which must perform additive migration
    db.init_db(legacy_db)

    # Verify token_version exists and defaults to 1
    u1 = db.get_user_by_id(1, db_path=legacy_db)
    u2 = db.get_user_by_id(2, db_path=legacy_db)
    assert u1["token_version"] == 1
    assert u2["token_version"] == 1

    # Verify increment works
    new_ver = db.increment_token_version(2, db_path=legacy_db)
    assert new_ver == 2
    assert db.get_user_by_id(2, db_path=legacy_db)["token_version"] == 2
    assert db.get_user_by_id(1, db_path=legacy_db)["token_version"] == 1


def test_username_hardening_policy():
    """Usernames must be 3-50 chars and strictly limited to ASCII letters, digits, underscores, and hyphens."""
    # Valid usernames
    assert auth.validate_username_policy("alice") == "alice"
    assert auth.validate_username_policy("  bob_123  ") == "bob_123"
    assert auth.validate_username_policy("user-name_45") == "user-name_45"
    assert auth.validate_username_policy("A" * 50) == "A" * 50

    # Invalid: whitespace inside
    with pytest.raises(HTTPException) as exc1:
        auth.validate_username_policy("user name")
    assert exc1.value.status_code == 400

    # Invalid: unicode confusable (Cyrillic 'а')
    with pytest.raises(HTTPException) as exc2:
        auth.validate_username_policy("аlex")  # 'а' is \u0430
    assert exc2.value.status_code == 400

    # Invalid: control characters
    with pytest.raises(HTTPException) as exc3:
        auth.validate_username_policy("user\x00name")
    assert exc3.value.status_code == 400

    # Invalid: symbols outside allowed set
    with pytest.raises(HTTPException) as exc4:
        auth.validate_username_policy("user@name")
    assert exc4.value.status_code == 400

    # Invalid: too short (< 3 chars)
    with pytest.raises(HTTPException) as exc5:
        auth.validate_username_policy("ab")
    assert exc5.value.status_code == 400

    # Invalid: too long (> 50 chars)
    with pytest.raises(HTTPException) as exc6:
        auth.validate_username_policy("a" * 51)
    assert exc6.value.status_code == 400


def test_legacy_owner_bootstrap_atomic_and_cli_hardening(tmp_path):
    """Legacy owner bootstrap must be atomic and CLI must refuse --password argument."""
    from cli.bootstrap_owner import bootstrap_legacy_owner, main as bootstrap_main

    test_db = tmp_path / "bootstrap_atomic.db"
    db.init_db(test_db)

    # 1. Claim legacy owner successfully
    code1 = bootstrap_legacy_owner(
        username="claimed_legacy_admin",
        password="ValidPassword123!",
        email="claimed@dayplan.local",
        db_path=test_db,
        interactive=False,
    )
    assert code1 == 0
    claimed = db.get_user_by_id(1, db_path=test_db)
    assert claimed["username"] == "claimed_legacy_admin"
    assert claimed["hashed_password"] is not None

    # 2. Repeated claim attempt fails atomically
    code2 = bootstrap_legacy_owner(
        username="hacker_attempt",
        password="ValidPassword123!",
        db_path=test_db,
        interactive=False,
    )
    assert code2 == 1
    # User 1 remains unchanged
    assert db.get_user_by_id(1, db_path=test_db)["username"] == "claimed_legacy_admin"

    # 3. CLI must not accept --password flag (sys.argv test)
    import sys
    orig_argv = sys.argv
    try:
        sys.argv = ["bootstrap_owner.py", "--username", "admin", "--password", "SecretPassword123!"]
        with pytest.raises(SystemExit):
            bootstrap_main()
    finally:
        sys.argv = orig_argv
