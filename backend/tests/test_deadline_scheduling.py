from datetime import date, datetime, time, timedelta
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from fastapi.testclient import TestClient

from main import app
from models.schemas import Availability, Task, TimeBlock
from routes import tasks as task_routes
from services import auth, db
from services import scheduler, state as state_module


FIXED_DATE = date(2026, 12, 5)


def _create_user_headers(test_db: Path, username: str) -> tuple[int, dict[str, str]]:
    pwd_hash = auth.password_hash.hash("Password12345!")
    user_id = db.create_user(
        username=username,
        email=f"{username}@example.com",
        hashed_password=pwd_hash,
        db_path=test_db,
    )
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1)
    return user_id, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def isolated_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_deadline_m07.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    planning_date = FIXED_DATE
    fixed_now = lambda: datetime.combine(planning_date, time(8, 0))
    monkeypatch.setattr(scheduler, "_local_now", fixed_now)
    monkeypatch.setattr(task_routes, "_local_now", fixed_now)
    state_module.set_active_db_path(test_db)
    db.init_db(test_db)
    client = TestClient(app)
    try:
        yield client, test_db
    finally:
        state_module.set_active_db_path(None)


def _scheduled_items(payload: dict) -> list[dict]:
    items = []
    for day in payload["days"]:
        for entry in day["schedule"]:
            if entry.get("type") == "task":
                items.append(entry)
    return items


def _set_scheduler_clock(monkeypatch, clock_time: time) -> date:
    today = FIXED_DATE
    now = datetime.combine(today, clock_time)
    monkeypatch.setattr(scheduler, "_local_now", lambda: now)
    return today


def _add_availability(client, headers, target_date: date, start_time: str, end_time: str) -> None:
    response = client.post(
        "/availability",
        json={"date": target_date.isoformat(), "start_time": start_time, "end_time": end_time},
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _isolate_horizon_windows(
    test_db: Path,
    user_id: int,
    windows_by_date: dict[date, list[tuple[str, str]]],
    horizon_days: int = 7,
    day_start: str = "06:00",
    day_end: str = "22:00",
) -> None:
    """Block all waking hours outside explicit windows so capacity tests stay exact under M12."""
    for offset in range(horizon_days):
        d = FIXED_DATE + timedelta(days=offset)
        day_windows = sorted(windows_by_date.get(d, []))
        for s_str, e_str in day_windows:
            db.add_availability(Availability(date=d, start_time=s_str, end_time=e_str), user_id=user_id, db_path=test_db)
        cursor = day_start
        for s_str, e_str in day_windows:
            if s_str > cursor:
                db.add_time_block(TimeBlock(date=d, start_time=cursor, end_time=s_str, type="busy"), user_id=user_id, db_path=test_db)
            if e_str > cursor:
                cursor = e_str
        if cursor < day_end:
            db.add_time_block(TimeBlock(date=d, start_time=cursor, end_time=day_end, type="busy"), user_id=user_id, db_path=test_db)


def _add_task(
    client,
    headers,
    name: str,
    duration: int,
    deadline: date | None = None,
    difficulty: int = 3,
) -> int:
    task_data = {
        "name": name,
        "difficulty": difficulty,
        "duration": duration,
        "importance": 3,
    }
    if deadline is not None:
        task_data["deadline"] = deadline.isoformat()
    response = client.post("/tasks", json=task_data, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["task"]["id"]


def test_demanding_task_prefers_peak_circadian_slot(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    _, headers = _create_user_headers(test_db, "circadian_peak_user")
    _add_availability(client, headers, today, "08:00", "17:00")
    task_id = _add_task(client, headers, "Demanding Work", 30, difficulty=5)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    item = next(item for item in _scheduled_items(response.json()) if item["task_id"] == task_id)

    assert "09:00" <= item["start_time"] < "12:00"


def test_light_task_prefers_lower_energy_slot(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    _, headers = _create_user_headers(test_db, "circadian_light_user")
    _add_availability(client, headers, today, "09:00", "22:00")
    task_id = _add_task(client, headers, "Light Work", 30, difficulty=1)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    item = next(item for item in _scheduled_items(response.json()) if item["task_id"] == task_id)

    assert item["start_time"] >= "12:00"


def test_urgent_deadline_uses_available_slot_before_preferred_future_slot(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    tomorrow = today + timedelta(days=1)
    user_id, headers = _create_user_headers(test_db, "circadian_urgent_user")
    _isolate_horizon_windows(
        test_db,
        user_id,
        {today: [("20:00", "21:00")], tomorrow: [("09:00", "10:00")]},
    )
    task_id = _add_task(client, headers, "Urgent Demanding Work", 30, today, difficulty=5)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    item = next(item for item in _scheduled_items(payload) if item["task_id"] == task_id)

    assert item["date"] == today.isoformat()
    assert item["start_time"] == "20:00"
    assert payload["unscheduled_tasks"] == []


def test_demanding_task_uses_available_slot_when_peak_is_unavailable(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "circadian_fallback_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("14:00", "15:00")]})
    task_id = _add_task(client, headers, "Fallback Demanding Work", 30, difficulty=5)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    item = next(item for item in _scheduled_items(payload) if item["task_id"] == task_id)

    assert "14:00" <= item["start_time"] <= "14:30"
    assert payload["unscheduled_tasks"] == []


def test_missing_circadian_data_preserves_chronological_slot_order(isolated_client, monkeypatch):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "circadian_missing_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:00")]})
    monkeypatch.setattr(
        state_module.UserState,
        "circadian_energy_for_hour",
        staticmethod(lambda hour: None),
    )
    task_id = _add_task(client, headers, "No Circadian Data Work", 30, difficulty=5)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    item = next(item for item in _scheduled_items(response.json()) if item["task_id"] == task_id)

    assert "09:00" <= item["start_time"] <= "09:30"


def test_current_time_between_quarter_hour_boundaries(isolated_client, monkeypatch):
    client, test_db = isolated_client
    today = _set_scheduler_clock(monkeypatch, time(9, 7))
    user_id, headers = _create_user_headers(test_db, "clock_between_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "11:00")]})
    task_id = _add_task(client, headers, "Quarter Hour Start", 30, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    item = next(item for item in _scheduled_items(payload) if item["task_id"] == task_id)

    assert item["start_time"] >= "09:15"
    assert next(day for day in payload["days"] if day["date"] == today.isoformat())["available_minutes"] == 90


def test_current_time_on_quarter_hour_boundary_stays_on_boundary(isolated_client, monkeypatch):
    client, test_db = isolated_client
    today = _set_scheduler_clock(monkeypatch, time(9, 15))
    user_id, headers = _create_user_headers(test_db, "clock_boundary_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:00")]})
    task_id = _add_task(client, headers, "Exact Boundary Start", 45, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    item = next(item for item in _scheduled_items(response.json()) if item["task_id"] == task_id)

    assert item["start_time"] == "09:15"


def test_partially_elapsed_availability_starts_at_rounded_time(isolated_client, monkeypatch):
    client, test_db = isolated_client
    today = _set_scheduler_clock(monkeypatch, time(10, 7))
    user_id, headers = _create_user_headers(test_db, "partial_availability_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "11:00")]})
    task_id = _add_task(client, headers, "Remaining Availability", 45, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    item = next(item for item in _scheduled_items(payload) if item["task_id"] == task_id)
    today_payload = next(day for day in payload["days"] if day["date"] == today.isoformat())

    assert item["start_time"] == "10:15"
    assert today_payload["available_minutes"] == 45


def test_fully_elapsed_today_availability_uses_future_day(isolated_client, monkeypatch):
    client, test_db = isolated_client
    today = _set_scheduler_clock(monkeypatch, time(10, 7))
    tomorrow = today + timedelta(days=1)
    user_id, headers = _create_user_headers(test_db, "elapsed_availability_user")
    _isolate_horizon_windows(
        test_db,
        user_id,
        {today: [("09:00", "10:00")], tomorrow: [("09:00", "10:00")]},
    )
    task_id = _add_task(client, headers, "Tomorrow Task", 60, tomorrow)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    item = next(item for item in _scheduled_items(payload) if item["task_id"] == task_id)

    assert next(day for day in payload["days"] if day["date"] == today.isoformat())["available_minutes"] == 0
    assert item["date"] == tomorrow.isoformat()
    assert item["start_time"] == "09:00"


def test_elapsed_time_can_make_same_day_deadline_infeasible(isolated_client, monkeypatch):
    client, test_db = isolated_client
    today = _set_scheduler_clock(monkeypatch, time(10, 7))
    user_id, headers = _create_user_headers(test_db, "infeasible_today_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:30")]})
    task_id = _add_task(client, headers, "Same Day Deadline", 30, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    today_payload = next(day for day in payload["days"] if day["date"] == today.isoformat())
    warning = next(warning for warning in payload["deadline_warnings"] if warning["task_id"] == task_id)
    unscheduled = next(task for task in payload["unscheduled_tasks"] if task["task_id"] == task_id)

    assert today_payload["available_minutes"] == 15
    assert unscheduled["deadline_status"] == "at_risk"
    assert warning["deadline_slack_minutes"] == -30


def test_manual_placement_and_completed_task_are_preserved(isolated_client, monkeypatch):
    client, test_db = isolated_client
    today = _set_scheduler_clock(monkeypatch, time(10, 7))
    user_id, headers = _create_user_headers(test_db, "manual_elapsed_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "11:00")]})
    manual_id = _add_task(client, headers, "Past Manual Placement", 30, today)
    auto_id = _add_task(client, headers, "Remaining Automatic Task", 30, today)
    completed_id = _add_task(client, headers, "Completed Task", 30, today)

    db.save_manual_placement(manual_id, today, "09:00", user_id=user_id, db_path=test_db)
    complete_response = client.patch(
        f"/tasks/{completed_id}/completion",
        json={"completed": True},
        headers=headers,
    )
    assert complete_response.status_code == 200, complete_response.text

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    scheduled = _scheduled_items(response.json())
    manual_item = next(item for item in scheduled if item["task_id"] == manual_id)
    auto_item = next(item for item in scheduled if item["task_id"] == auto_id)

    assert manual_item["is_manual"] is True
    assert manual_item["start_time"] == "09:00"
    assert auto_item["start_time"] == "10:15"
    assert all(item["task_id"] != completed_id for item in scheduled)


def test_high_importance_undated_task_does_not_starve_deadline_task(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "starve_user")

    today = FIXED_DATE
    d2 = today + timedelta(days=2)
    d4 = today + timedelta(days=4)

    # d0..d2 only has 60m on d2; d4 has 60m
    _isolate_horizon_windows(test_db, user_id, {d2: [("09:00", "10:00")], d4: [("09:00", "10:00")]})

    # High-importance undated task (would naively outscore low-importance d2 task)
    client.post("/energy", json={"level": 3}, headers=headers)
    r_undated = client.post("/tasks", json={
        "name": "High Imp Undated",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
    }, headers=headers)
    undated_id = r_undated.json()["task"]["id"]

    # Low-importance deadline-constrained task due d2
    r_due = client.post("/tasks", json={
        "name": "Critical Deadline Task",
        "difficulty": 5,
        "duration": 60,
        "importance": 1,
        "deadline": d2.isoformat(),
    }, headers=headers)
    due_id = r_due.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    scheduled = _scheduled_items(payload)
    by_id = {item["task_id"]: item for item in scheduled}

    assert due_id in by_id
    assert undated_id in by_id
    assert by_id[due_id]["date"] <= d2.isoformat()
    assert by_id[undated_id]["date"] == d4.isoformat()
    assert payload["unscheduled_tasks"] == []
    assert payload["deadline_warnings"] == []
    assert by_id[due_id]["deadline_status"] == "tight"
    assert by_id[due_id]["deadline_slack_minutes"] == 0
    assert by_id[undated_id]["deadline_status"] == "none"
    assert by_id[undated_id]["deadline_slack_minutes"] is None


def test_undated_task_trims_shared_chunk_to_protect_deadline_slot(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "trim_user")

    today = FIXED_DATE
    tomorrow = today + timedelta(days=1)

    # Today has 120m of work capacity plus recovery; tomorrow has 60m
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "11:15")], tomorrow: [("09:00", "10:00")]})

    r_undated = client.post("/tasks", json={
        "name": "Long Undated Work",
        "difficulty": 3,
        "duration": 120,
        "importance": 5,
    }, headers=headers)
    undated_id = r_undated.json()["task"]["id"]

    r_due = client.post("/tasks", json={
        "name": "Today Deadline Task",
        "difficulty": 1,
        "duration": 60,
        "importance": 1,
        "deadline": today.isoformat(),
    }, headers=headers)
    due_id = r_due.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()
    scheduled = _scheduled_items(payload)

    due_mins = sum(item["duration"] for item in scheduled if item["task_id"] == due_id)
    undated_mins = sum(item["duration"] for item in scheduled if item["task_id"] == undated_id)

    assert due_mins == 60
    assert undated_mins == 120
    assert payload["unscheduled_tasks"] == []
    assert payload["deadline_warnings"] == []


def test_multiple_tasks_competing_for_same_deadline_capacity(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "compete_user")

    today = FIXED_DATE
    d2 = today + timedelta(days=2)

    # Exact 120m work capacity plus 15m recovery before d2
    _isolate_horizon_windows(test_db, user_id, {d2: [("09:00", "11:15")]})

    r1 = client.post("/tasks", json={
        "name": "Deadline Alpha",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
        "deadline": d2.isoformat(),
    }, headers=headers)
    r2 = client.post("/tasks", json={
        "name": "Deadline Beta",
        "difficulty": 3,
        "duration": 60,
        "importance": 4,
        "deadline": d2.isoformat(),
    }, headers=headers)

    # Exact fit: both scheduled, tight slack=0, no warnings
    res_fit = client.get("/schedule", headers=headers)
    assert res_fit.status_code == 200
    p_fit = res_fit.json()
    assert {item["task_id"] for item in _scheduled_items(p_fit)} == {r1.json()["task"]["id"], r2.json()["task"]["id"]}
    assert p_fit["unscheduled_tasks"] == []
    assert p_fit["deadline_warnings"] == []
    for item in _scheduled_items(p_fit):
        assert item["deadline_status"] == "tight"
        assert item["deadline_slack_minutes"] == 0

    # Add a third 60m task competing for the same d2 deadline -> infeasible overload
    r3 = client.post("/tasks", json={
        "name": "Deadline Gamma",
        "difficulty": 3,
        "duration": 60,
        "importance": 1,
        "deadline": d2.isoformat(),
    }, headers=headers)
    gamma_id = r3.json()["task"]["id"]

    res_over = client.get("/schedule", headers=headers)
    assert res_over.status_code == 200
    p_over = res_over.json()

    assert len(p_over["unscheduled_tasks"]) == 1
    unsched = p_over["unscheduled_tasks"][0]
    assert unsched["task_id"] == gamma_id
    assert unsched["deadline_status"] == "at_risk"
    assert unsched["deadline_slack_minutes"] == -60

    assert len(p_over["deadline_warnings"]) == 1
    warn = p_over["deadline_warnings"][0]
    assert warn["task_id"] == gamma_id
    assert warn["deadline_status"] == "at_risk"
    assert warn["shortfall_minutes"] == 60


def test_feasible_vs_infeasible_multi_day_deadlines_and_edf_protection(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "edf_user")

    today = FIXED_DATE
    d1 = today + timedelta(days=1)
    d3 = today + timedelta(days=3)

    # d1 has 60m, d3 has 90m
    _isolate_horizon_windows(test_db, user_id, {d1: [("09:00", "10:00")], d3: [("09:00", "10:30")]})

    # Higher-importance task due d3 (60m), lower-importance task due d1 (60m)
    r_d3 = client.post("/tasks", json={
        "name": "Later High Imp",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
        "deadline": d3.isoformat(),
    }, headers=headers)
    r_d1 = client.post("/tasks", json={
        "name": "Earlier Low Imp",
        "difficulty": 3,
        "duration": 60,
        "importance": 1,
        "deadline": d1.isoformat(),
    }, headers=headers)

    d3_id = r_d3.json()["task"]["id"]
    d1_id = r_d1.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()
    by_id = {item["task_id"]: item for item in _scheduled_items(payload)}

    assert by_id[d1_id]["date"] == d1.isoformat()
    assert by_id[d3_id]["date"] == d3.isoformat()
    assert by_id[d1_id]["deadline_status"] == "tight"
    assert by_id[d3_id]["deadline_status"] == "on_track"
    assert by_id[d3_id]["deadline_slack_minutes"] == 30
    assert payload["deadline_warnings"] == []


def test_manual_placement_reduces_capacity_for_deadline_tasks(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "manual_cap_user")

    today = FIXED_DATE
    d1 = today + timedelta(days=1)

    # 120m work capacity plus 15m recovery on d1
    _isolate_horizon_windows(test_db, user_id, {d1: [("09:00", "11:15")]})

    r_manual = client.post("/tasks", json={
        "name": "Pinned Meeting Prep",
        "difficulty": 2,
        "duration": 90,
        "importance": 3,
        "deadline": d1.isoformat(),
    }, headers=headers)
    manual_id = r_manual.json()["task"]["id"]

    pin_res = client.post(f"/tasks/{manual_id}/reschedule", json={
        "date": d1.isoformat(),
        "start_time": "09:00",
    }, headers=headers)
    assert pin_res.status_code == 200

    # Auto task needing 60m has only 30m productive capacity after the manual task and recovery
    r_auto = client.post("/tasks", json={
        "name": "Blocked Auto Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
        "deadline": d1.isoformat(),
    }, headers=headers)
    auto_id = r_auto.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()
    scheduled = _scheduled_items(payload)

    manual_entry = next(i for i in scheduled if i["task_id"] == manual_id)
    assert manual_entry["is_manual"] is True
    assert manual_entry["deadline_status"] == "on_track"
    assert manual_entry["deadline_slack_minutes"] == 30

    auto_sched = [i for i in scheduled if i["task_id"] == auto_id]
    assert sum(i["duration"] for i in auto_sched) == 30

    assert len(payload["unscheduled_tasks"]) == 1
    rem = payload["unscheduled_tasks"][0]
    assert rem["task_id"] == auto_id
    assert rem["duration"] == 30
    assert rem["deadline_status"] == "at_risk"
    assert rem["deadline_slack_minutes"] == -30

    assert len(payload["deadline_warnings"]) == 1
    assert payload["deadline_warnings"][0]["task_id"] == auto_id
    assert payload["deadline_warnings"][0]["shortfall_minutes"] == 30


def test_past_deadlines_and_isolation_from_valid_tasks(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "overdue_user")

    today = FIXED_DATE
    yesterday = today - timedelta(days=1)

    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:00")]})

    overdue_task = Task(
        name="Overdue Task",
        difficulty=3,
        duration=60,
        importance=5,
        deadline=yesterday,
    )
    db.add_task(overdue_task, user_id=user_id, db_path=test_db)
    old_id = overdue_task.id

    r_ok = client.post("/tasks", json={
        "name": "Due Today Task",
        "difficulty": 3,
        "duration": 60,
        "importance": 2,
        "deadline": today.isoformat(),
    }, headers=headers)
    ok_id = r_ok.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    scheduled = _scheduled_items(payload)
    assert len(scheduled) == 1
    assert scheduled[0]["task_id"] == ok_id
    assert scheduled[0]["deadline_status"] == "tight"

    assert len(payload["unscheduled_tasks"]) == 1
    old_unsched = payload["unscheduled_tasks"][0]
    assert old_unsched["task_id"] == old_id
    assert "already passed" in old_unsched["reason"].lower()
    assert old_unsched["deadline_status"] == "missed"
    assert old_unsched["deadline_slack_minutes"] == -60

    assert len(payload["deadline_warnings"]) == 1
    assert payload["deadline_warnings"][0]["task_id"] == old_id


def test_deadlines_beyond_horizon_make_no_unsupported_feasibility_claims(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "beyond_user")

    today = FIXED_DATE
    far_deadline = today + timedelta(days=14)

    # Only 60m in entire 7-day horizon
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:00")]})

    # Task 1 fits inside horizon; Task 2 does not fit in horizon
    r1 = client.post("/tasks", json={
        "name": "Far Deadline Fits Horizon",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
        "deadline": far_deadline.isoformat(),
    }, headers=headers)
    r2 = client.post("/tasks", json={
        "name": "Far Deadline Unplaced In Horizon",
        "difficulty": 3,
        "duration": 60,
        "importance": 2,
        "deadline": far_deadline.isoformat(),
    }, headers=headers)

    t1_id = r1.json()["task"]["id"]
    t2_id = r2.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    sched_item = next(i for i in _scheduled_items(payload) if i["task_id"] == t1_id)
    assert sched_item["deadline_status"] == "on_track"
    assert sched_item["deadline_slack_minutes"] is None

    unsched_item = next(i for i in payload["unscheduled_tasks"] if i["task_id"] == t2_id)
    assert unsched_item["deadline_status"] == "unknown"
    assert unsched_item["deadline_slack_minutes"] is None

    # Must NOT emit a false deadline warning for deadlines beyond the 7-day horizon
    assert payload["deadline_warnings"] == []


def test_zero_availability_deadline_metadata_and_warnings(isolated_client):
    client, test_db = isolated_client
    flex_uid, flex_headers = _create_user_headers(test_db, "zero_pref_flex_user")
    blocked_uid, blocked_headers = _create_user_headers(test_db, "zero_cap_user")
    _isolate_horizon_windows(test_db, blocked_uid, {})

    today = FIXED_DATE
    d2 = today + timedelta(days=2)
    yesterday = today - timedelta(days=1)
    far_future = today + timedelta(days=12)

    for user_id, hdrs in ((flex_uid, flex_headers), (blocked_uid, blocked_headers)):
        client.post("/tasks", json={"name": "No Deadline", "difficulty": 2, "duration": 30, "importance": 3}, headers=hdrs)
        client.post("/tasks", json={"name": "In Horizon", "difficulty": 3, "duration": 45, "importance": 4, "deadline": d2.isoformat()}, headers=hdrs)
        db.add_task(
            Task(name="Overdue", difficulty=3, duration=60, importance=5, deadline=yesterday),
            user_id=user_id,
            db_path=test_db,
        )
        client.post("/tasks", json={"name": "Beyond Horizon", "difficulty": 3, "duration": 60, "importance": 4, "deadline": far_future.isoformat()}, headers=hdrs)

    # With zero Preferred Hours windows, M12 schedules all valid tasks across waking hours while keeping Overdue unscheduled
    flex_res = client.get("/schedule", headers=flex_headers)
    assert flex_res.status_code == 200
    flex_payload = flex_res.json()
    flex_scheduled_names = {item["task"] for item in _scheduled_items(flex_payload)}
    assert {"No Deadline", "In Horizon", "Beyond Horizon"} <= flex_scheduled_names
    assert [u["task"] for u in flex_payload["unscheduled_tasks"]] == ["Overdue"]

    # With waking hours completely blocked by busy commitments, zero capacity preserves deadline warnings/statuses
    res = client.get("/schedule", headers=blocked_headers)
    assert res.status_code == 200
    payload = res.json()

    by_name = {item["task"]: item for item in payload["unscheduled_tasks"]}
    assert by_name["No Deadline"]["deadline_status"] == "none"
    assert by_name["No Deadline"]["deadline_slack_minutes"] is None

    assert by_name["In Horizon"]["deadline_status"] == "at_risk"
    assert by_name["In Horizon"]["deadline_slack_minutes"] == -45

    assert by_name["Overdue"]["deadline_status"] == "missed"
    assert by_name["Overdue"]["deadline_slack_minutes"] == -60

    assert by_name["Beyond Horizon"]["deadline_status"] == "unknown"
    assert by_name["Beyond Horizon"]["deadline_slack_minutes"] is None

    warn_names = {w["task"] for w in payload["deadline_warnings"]}
    assert warn_names == {"In Horizon", "Overdue"}


def test_partial_allocation_reports_at_risk_status_and_warning(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "partial_user")

    today = FIXED_DATE
    d1 = today + timedelta(days=1)
    d2 = today + timedelta(days=2)

    _isolate_horizon_windows(test_db, user_id, {d1: [("09:00", "10:00")], d2: [("09:00", "10:30")]})

    r_task = client.post("/tasks", json={
        "name": "Big Report",
        "difficulty": 4,
        "duration": 210,
        "importance": 5,
        "deadline": d2.isoformat(),
    }, headers=headers)
    task_id = r_task.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    parts = [i for i in _scheduled_items(payload) if i["task_id"] == task_id]
    assert sum(p["duration"] for p in parts) == 150
    assert all(p["deadline_status"] == "at_risk" for p in parts)
    assert all(p["deadline_slack_minutes"] == -60 for p in parts)

    assert len(payload["unscheduled_tasks"]) == 1
    rem = payload["unscheduled_tasks"][0]
    assert rem["duration"] == 60
    assert rem["deadline_status"] == "at_risk"
    assert rem["deadline_slack_minutes"] == -60

    assert len(payload["deadline_warnings"]) == 1
    warn = payload["deadline_warnings"][0]
    assert warn["required_minutes"] == 210
    assert warn["scheduled_minutes"] == 150
    assert warn["shortfall_minutes"] == 60


def test_weekday_preference_does_not_cause_avoidable_deadline_miss(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "weekday_miss_user")

    today = FIXED_DATE
    horizon = [today + timedelta(days=i) for i in range(7)]

    # Find a weekend day followed by two consecutive weekdays within the 7-day horizon
    weekend_day = None
    first_weekday = None
    second_weekday = None
    for idx, d in enumerate(horizon):
        if d.weekday() >= 5:
            later_weekdays = [x for x in horizon[idx + 1:] if x.weekday() < 5]
            if len(later_weekdays) >= 2:
                weekend_day = d
                first_weekday = later_weekdays[0]
                second_weekday = later_weekdays[1]
                break

    assert weekend_day is not None and first_weekday is not None and second_weekday is not None

    # Provide 60m on weekend_day, 60m on first_weekday, 60m on second_weekday
    _isolate_horizon_windows(
        test_db,
        user_id,
        {
            weekend_day: [("09:00", "10:00")],
            first_weekday: [("09:00", "10:00")],
            second_weekday: [("09:00", "10:00")],
        },
    )

    # High-importance undated task (prefers weekdays: first_weekday, second_weekday)
    r_undated = client.post("/tasks", json={
        "name": "Weekday Preferring Undated",
        "difficulty": 3,
        "duration": 60,
        "importance": 5,
    }, headers=headers)
    undated_id = r_undated.json()["task"]["id"]

    # Low-importance 120m task due first_weekday (must use weekend_day + first_weekday)
    r_due = client.post("/tasks", json={
        "name": "Weekend+Monday Deadline Task",
        "difficulty": 3,
        "duration": 120,
        "importance": 1,
        "deadline": first_weekday.isoformat(),
    }, headers=headers)
    due_id = r_due.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    scheduled = _scheduled_items(payload)
    due_parts = sorted([i for i in scheduled if i["task_id"] == due_id], key=lambda x: x["session_index"])
    undated_parts = [i for i in scheduled if i["task_id"] == undated_id]

    assert len(due_parts) == 2
    assert due_parts[0]["date"] == weekend_day.isoformat()
    assert due_parts[1]["date"] == first_weekday.isoformat()
    assert due_parts[0]["task"].endswith("(Part 1)")
    assert due_parts[1]["task"].endswith("(Part 2)")

    assert len(undated_parts) == 1
    assert undated_parts[0]["date"] == second_weekday.isoformat()
    assert payload["unscheduled_tasks"] == []
    assert payload["deadline_warnings"] == []


def test_preserves_energy_and_importance_ordering_when_slack_exists(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "preserve_order_user")

    today = FIXED_DATE
    d3 = today + timedelta(days=3)

    # Ample capacity on today: 09:00 - 12:00 (180m)
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "12:00")]})
    client.post("/energy", json={"level": 5}, headers=headers)

    # Both tasks easily fit before d3 with 60m spare slack
    r_high = client.post("/tasks", json={
        "name": "High Importance High Fit",
        "difficulty": 5,
        "duration": 60,
        "importance": 5,
        "deadline": d3.isoformat(),
    }, headers=headers)
    r_low = client.post("/tasks", json={
        "name": "Low Importance Low Fit",
        "difficulty": 1,
        "duration": 60,
        "importance": 1,
        "deadline": d3.isoformat(),
    }, headers=headers)

    high_id = r_high.json()["task"]["id"]
    low_id = r_low.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    today_tasks = [t for t in payload["schedule"] if t.get("type") == "task"]
    assert [t["task_id"] for t in today_tasks] == [high_id, low_id]
    assert today_tasks[0]["start_time"] == "09:00"
    assert today_tasks[1]["start_time"] == "10:15"
    assert all(t["deadline_status"] == "on_track" for t in today_tasks)
    assert all(t["deadline_slack_minutes"] == 45 for t in today_tasks)
    assert payload["deadline_warnings"] == []


def test_non_monotonic_chunk_splitting_protects_both_deadlines(isolated_client):
    """Regression test: x=30m on d0 is unsafe (leaves unusable 25m fragment), while x=45..55m is safe."""
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "non_mono_user")

    today = FIXED_DATE
    d1 = today + timedelta(days=1)

    # d0 has 100m (09:00-10:40), d1 has 60m (09:00-10:00)
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:40")], d1: [("09:00", "10:00")]})

    # High-importance 105m task due d1 + lower-importance 45m task due today.
    # If U took 30m on d0, P(45m) would leave 25m (<30m unusable) and U's 75m remainder would exceed d1(60m).
    # Taking 45..55m on d0 allows both U (on d0+d1) and P (on d0) to meet their deadlines.
    r_u = client.post("/tasks", json={
        "name": "Long Protected Task",
        "difficulty": 3,
        "duration": 105,
        "importance": 5,
        "deadline": d1.isoformat(),
    }, headers=headers)
    r_p = client.post("/tasks", json={
        "name": "Short Today Task",
        "difficulty": 3,
        "duration": 45,
        "importance": 1,
        "deadline": today.isoformat(),
    }, headers=headers)

    u_id = r_u.json()["task"]["id"]
    p_id = r_p.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    scheduled = _scheduled_items(payload)
    u_mins = sum(i["duration"] for i in scheduled if i["task_id"] == u_id)
    p_mins = sum(i["duration"] for i in scheduled if i["task_id"] == p_id)

    assert u_mins == 105
    assert p_mins == 45
    assert payload["unscheduled_tasks"] == []
    assert payload["deadline_warnings"] == []


def test_split_session_deadline_warning_is_not_duplicated(isolated_client):
    client, test_db = isolated_client
    user_id, headers = _create_user_headers(test_db, "split_warn_user")

    today = FIXED_DATE
    d1 = today + timedelta(days=1)
    d2 = today + timedelta(days=2)

    # Three 45m windows across d0, d1, d2 (135m total) for a 210m task due d2 -> 3 sessions + 75m remainder
    _isolate_horizon_windows(
        test_db,
        user_id,
        {today: [("09:00", "09:45")], d1: [("09:00", "09:45")], d2: [("09:00", "09:45")]},
    )

    r_task = client.post("/tasks", json={
        "name": "Three Part Project",
        "difficulty": 4,
        "duration": 210,
        "importance": 5,
        "deadline": d2.isoformat(),
    }, headers=headers)
    task_id = r_task.json()["task"]["id"]

    res = client.get("/schedule", headers=headers)
    assert res.status_code == 200
    payload = res.json()

    parts = [i for i in _scheduled_items(payload) if i["task_id"] == task_id]
    assert len(parts) == 3
    assert sum(p["duration"] for p in parts) == 135
    assert all(p["deadline_status"] == "at_risk" for p in parts)

    assert len(payload["deadline_warnings"]) == 1
    warn = payload["deadline_warnings"][0]
    assert warn["task_id"] == task_id
    assert warn["deadline_status"] == "at_risk"
    assert warn["required_minutes"] == 210
    assert warn["scheduled_minutes"] == 135
    assert warn["shortfall_minutes"] == 75
    assert warn["deadline_slack_minutes"] == -75


def test_continuous_work_reserves_recovery_between_tasks(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "recovery_continuous_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "13:00")]})
    first_id = _add_task(client, headers, "First Work Block", 60, today)
    second_id = _add_task(client, headers, "Second Work Block", 60, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    day = next(day for day in response.json()["days"] if day["date"] == today.isoformat())
    tasks = [item for item in day["schedule"] if item.get("type") == "task"]
    breaks = [item for item in day["schedule"] if item.get("type") == "break"]

    assert {item["task_id"] for item in tasks} == {first_id, second_id}
    assert len(breaks) == 1
    assert breaks[0]["duration"] == 15
    assert breaks[0]["start_time"] == "10:00"
    assert breaks[0]["end_time"] == "10:15"
    assert tasks[0]["end_time"] <= breaks[0]["start_time"]
    assert tasks[-1]["start_time"] >= breaks[0]["end_time"]
    assert day["available_minutes"] == 210


def test_existing_idle_gap_counts_as_recovery_without_duplicate_break(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "recovery_existing_gap_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:00"), ("10:15", "12:15")]})
    task_id = _add_task(client, headers, "Split Around Existing Gap", 120, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    day = next(day for day in response.json()["days"] if day["date"] == today.isoformat())
    sessions = sorted(
        (item for item in day["schedule"] if item.get("task_id") == task_id),
        key=lambda item: item["start_time"],
    )

    assert sum(item["duration"] for item in sessions) == 120
    assert sessions[0]["end_time"] == "10:00"
    assert sessions[1]["start_time"] == "10:15"
    assert not any(item.get("type") == "break" for item in day["schedule"])


def test_long_split_task_is_numbered_chronologically_across_recovery(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "recovery_split_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "13:00")]})
    task_id = _add_task(client, headers, "Long Split Task", 180, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    day = next(day for day in response.json()["days"] if day["date"] == today.isoformat())
    sessions = sorted(
        (item for item in day["schedule"] if item.get("task_id") == task_id),
        key=lambda item: item["start_time"],
    )
    breaks = [item for item in day["schedule"] if item.get("type") == "break"]

    assert sum(item["duration"] for item in sessions) == 180
    assert [item["session_index"] for item in sessions] == list(range(1, len(sessions) + 1))
    assert len(breaks) == 1
    assert sessions[0]["end_time"] <= breaks[0]["start_time"]
    assert sessions[-1]["start_time"] >= breaks[0]["end_time"]


def test_recovery_reservation_reduces_same_day_deadline_feasibility(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "recovery_deadline_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "11:00")]})
    task_id = _add_task(client, headers, "Deadline Work", 110, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    day = next(day for day in payload["days"] if day["date"] == today.isoformat())
    task = next(item for item in payload["unscheduled_tasks"] if item["task_id"] == task_id)
    warning = next(item for item in payload["deadline_warnings"] if item["task_id"] == task_id)

    assert day["available_minutes"] == 105
    assert task["deadline_status"] == "at_risk"
    assert warning["deadline_slack_minutes"] == -30


def test_manual_placement_is_preserved_and_followed_by_recovery(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "recovery_manual_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "12:00")]})
    manual_id = _add_task(client, headers, "Fixed Manual Work", 90, today)

    placed = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert placed.status_code == 200, placed.text
    auto_id = _add_task(client, headers, "Automatic Work", 30, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    day = next(day for day in response.json()["days"] if day["date"] == today.isoformat())
    manual = next(item for item in day["schedule"] if item.get("task_id") == manual_id)
    automatic = next(item for item in day["schedule"] if item.get("task_id") == auto_id)
    breaks = [item for item in day["schedule"] if item.get("type") == "break"]

    assert manual["is_manual"] is True
    assert (manual["start_time"], manual["end_time"]) == ("09:00", "10:30")
    assert automatic["start_time"] == "10:45"
    assert len(breaks) == 1
    assert breaks[0]["start_time"] == "10:30"


def test_manual_placement_reflows_conflicting_automatic_task_deterministically(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "reflow_single_conflict_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "13:00")]})
    auto_id = _add_task(client, headers, "Conflicting Automatic Work", 60, today)
    manual_id = _add_task(client, headers, "Fixed Manual Work", 90, today, difficulty=3)

    before = client.get("/schedule", headers=headers)
    assert before.status_code == 200, before.text
    original_auto = next(item for item in _scheduled_items(before.json()) if item["task_id"] == auto_id)
    assert original_auto["start_time"] == "09:00"

    placed = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert placed.status_code == 200, placed.text

    after = client.get("/schedule", headers=headers)
    assert after.status_code == 200, after.text
    payload = after.json()
    scheduled = _scheduled_items(payload)
    manual = next(item for item in scheduled if item["task_id"] == manual_id)
    automatic = next(item for item in scheduled if item["task_id"] == auto_id)
    day = next(day for day in payload["days"] if day["date"] == today.isoformat())
    recovery = next(item for item in day["schedule"] if item.get("type") == "break")

    assert manual["is_manual"] is True
    assert (manual["start_time"], manual["end_time"]) == ("09:00", "10:30")
    assert automatic["is_manual"] is False
    assert (automatic["start_time"], automatic["end_time"]) == ("10:45", "11:45")
    assert recovery["start_time"] == "10:30"
    assert automatic["start_minute"] >= manual["end_minute"]

    repeated = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert repeated.status_code == 200, repeated.text
    repeated_schedule = client.get("/schedule", headers=headers)
    assert repeated_schedule.status_code == 200, repeated_schedule.text
    assert _scheduled_items(repeated_schedule.json()) == scheduled


def test_manual_placement_reflows_multiple_overlapping_segments_without_losing_work(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "reflow_multiple_segments_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "13:30")]})
    auto_id = _add_task(client, headers, "Split Automatic Work", 150, difficulty=3)
    manual_id = _add_task(client, headers, "Long Fixed Work", 120, difficulty=3)

    before = client.get("/schedule", headers=headers)
    assert before.status_code == 200, before.text
    original_segments = [
        item for item in _scheduled_items(before.json()) if item["task_id"] == auto_id
    ]
    assert len(original_segments) == 2
    assert all(
        item["start_minute"] < 11 * 60 and item["end_minute"] > 9 * 60
        for item in original_segments
    )

    placed = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert placed.status_code == 200, placed.text

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    auto_segments = [
        item for item in _scheduled_items(payload) if item["task_id"] == auto_id
    ]
    unscheduled = next(
        item for item in payload["unscheduled_tasks"] if item["task_id"] == auto_id
    )
    manual = next(
        item for item in _scheduled_items(payload) if item["task_id"] == manual_id
    )

    scheduled_duration = sum(item["duration"] for item in auto_segments)
    assert manual["is_manual"] is True
    assert all(item["start_minute"] >= manual["end_minute"] for item in auto_segments)
    assert scheduled_duration + unscheduled["duration"] == 150
    assert unscheduled["duration"] > 0
    assert all(item["duration"] >= scheduler.MIN_SESSION_DURATION for item in auto_segments)


def test_manual_placement_reports_insufficient_reflow_capacity(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    tomorrow = today + timedelta(days=1)
    user_id, headers = _create_user_headers(test_db, "reflow_insufficient_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "12:00")]})
    auto_id = _add_task(client, headers, "Deadline Automatic Work", 120, tomorrow)
    manual_id = _add_task(client, headers, "Capacity Consuming Work", 90, today)

    placed = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert placed.status_code == 200, placed.text

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    auto_segments = [
        item for item in _scheduled_items(payload) if item["task_id"] == auto_id
    ]
    unscheduled = next(
        item for item in payload["unscheduled_tasks"] if item["task_id"] == auto_id
    )
    warning = next(
        item for item in payload["deadline_warnings"] if item["task_id"] == auto_id
    )

    assert sum(item["duration"] for item in auto_segments) == 75
    assert unscheduled["duration"] == 45
    assert unscheduled["scheduled_duration"] == 75
    assert warning["required_minutes"] == 120
    assert warning["scheduled_minutes"] == 75
    assert warning["shortfall_minutes"] == 45


def test_manual_placement_reflows_automatic_task_across_days(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    tomorrow = today + timedelta(days=1)
    day_after = today + timedelta(days=2)
    user_id, headers = _create_user_headers(test_db, "reflow_across_days_user")
    _isolate_horizon_windows(
        test_db,
        user_id,
        {today: [("09:00", "10:00")], tomorrow: [("09:00", "10:00")], day_after: [("09:00", "10:00")]},
    )
    auto_id = _add_task(client, headers, "Multi-Day Automatic Work", 90)
    manual_id = _add_task(client, headers, "Today's Fixed Work", 60)

    placed = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert placed.status_code == 200, placed.text

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    auto_segments = [
        item for item in _scheduled_items(response.json()) if item["task_id"] == auto_id
    ]

    assert [(item["date"], item["duration"]) for item in auto_segments] == [
        (tomorrow.isoformat(), 60),
        (day_after.isoformat(), 30),
    ]
    assert sum(item["duration"] for item in auto_segments) == 90
    assert response.json()["unscheduled_tasks"] == []


def test_manual_placement_preserves_unaffected_automatic_slots(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "reflow_unaffected_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "14:00")]})
    first_id = _add_task(client, headers, "Unaffected First Work", 30, difficulty=3)
    second_id = _add_task(client, headers, "Unaffected Second Work", 30, difficulty=3)
    manual_id = _add_task(client, headers, "Placed Later Work", 30, difficulty=3)

    before = client.get("/schedule", headers=headers)
    assert before.status_code == 200, before.text
    before_by_id = {
        item["task_id"]: (item["date"], item["start_time"], item["end_time"])
        for item in _scheduled_items(before.json())
    }

    placed = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "13:00"},
        headers=headers,
    )
    assert placed.status_code == 200, placed.text

    after = client.get("/schedule", headers=headers)
    assert after.status_code == 200, after.text
    after_by_id = {
        item["task_id"]: (item["date"], item["start_time"], item["end_time"])
        for item in _scheduled_items(after.json())
    }

    assert after_by_id[first_id] == before_by_id[first_id]
    assert after_by_id[second_id] == before_by_id[second_id]
    assert after_by_id[manual_id] == (today.isoformat(), "13:00", "13:30")


def test_failed_manual_overlap_leaves_persisted_placements_unchanged(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "reflow_failed_move_user")
    _add_availability(client, headers, today, "09:00", "12:00")
    first_id = _add_task(client, headers, "Existing Fixed Work", 60)
    second_id = _add_task(client, headers, "Rejected Fixed Work", 30)

    first_placement = client.post(
        f"/tasks/{first_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert first_placement.status_code == 200, first_placement.text

    rejected = client.post(
        f"/tasks/{second_id}/reschedule",
        json={"date": today.isoformat(), "start_time": "09:30"},
        headers=headers,
    )
    assert rejected.status_code == 400
    assert "overlaps with task 'Existing Fixed Work'" in rejected.json()["detail"]

    stored = db.load_all(test_db, user_id=user_id)["manual_placements"]
    assert stored == {
        first_id: {"date": today, "start_time": "09:00"},
    }
    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    scheduled = _scheduled_items(response.json())
    first = next(item for item in scheduled if item["task_id"] == first_id)
    second = next(item for item in scheduled if item["task_id"] == second_id)
    assert first["is_manual"] is True
    assert first["start_time"] == "09:00"
    assert second["is_manual"] is False


def test_recovery_reservation_does_not_overlap_manual_placement():
    manual = (600, 660)
    work_chunks, recovery_breaks = scheduler._reserve_recovery_chunks(
        [(540, 600), (660, 780)],
        [manual],
    )

    assert (585, 600) in recovery_breaks
    assert all(
        break_end <= manual[0] or break_start >= manual[1]
        for break_start, break_end in recovery_breaks
    )
    assert all(
        work_end <= manual[0] or work_start >= manual[1]
        for work_start, work_end in work_chunks
    )


def test_insufficient_capacity_is_not_claimed_and_no_trailing_break_is_added(isolated_client):
    client, test_db = isolated_client
    today = FIXED_DATE
    user_id, headers = _create_user_headers(test_db, "recovery_insufficient_user")
    _isolate_horizon_windows(test_db, user_id, {today: [("09:00", "10:45")]})
    task_id = _add_task(client, headers, "Insufficient Recovery Capacity", 100, today)

    response = client.get("/schedule", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    day = next(day for day in payload["days"] if day["date"] == today.isoformat())
    task = next(item for item in payload["unscheduled_tasks"] if item["task_id"] == task_id)

    assert day["available_minutes"] == 90
    assert task["deadline_status"] == "at_risk"
    assert not any(item.get("type") == "break" for item in day["schedule"])
