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
from models.schemas import Availability, TaskRecurrence, TimeBlock
from routes import tasks as task_routes
from services import auth, db, scheduler, state as state_module
from services.recurrence import occurrence_index


FIXED_DATE = date(2026, 12, 5)


@pytest.fixture
def recurring_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "recurring_tasks.db"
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


def _create_user_headers(test_db: Path, username: str = "recurrence_user"):
    user_id = db.create_user(
        username=username,
        email=f"{username}@example.com",
        hashed_password=auth.password_hash.hash("Password12345!"),
        db_path=test_db,
    )
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1)
    return user_id, {"Authorization": f"Bearer {token}"}


def _create_recurring_task(client, headers, recurrence, **overrides):
    payload = {
        "name": "Recurring Review",
        "difficulty": 3,
        "duration": 30,
        "importance": 3,
        "recurrence": recurrence,
        **overrides,
    }
    response = client.post("/tasks", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _rule(**overrides):
    return {
        "frequency": "daily",
        "interval_value": 1,
        "interval_unit": "days",
        "weekdays": [],
        "end_condition": "never",
        "end_date": None,
        "max_occurrences": None,
        **overrides,
    }


def test_custom_intervals_and_calendar_boundaries_are_date_stable():
    every_two_days = TaskRecurrence(
        frequency="custom",
        interval_value=2,
        interval_unit="days",
    )
    start = date(2026, 12, 30)

    assert occurrence_index(every_two_days, start, date(2026, 12, 30)) == 0
    assert occurrence_index(every_two_days, start, date(2026, 12, 31)) is None
    assert occurrence_index(every_two_days, start, date(2027, 1, 1)) == 1
    assert occurrence_index(every_two_days, start, date(2027, 1, 3)) == 2

    every_two_weeks = TaskRecurrence(
        frequency="custom",
        interval_value=2,
        interval_unit="weeks",
    )
    assert occurrence_index(every_two_weeks, start, start + timedelta(days=14)) == 1
    assert occurrence_index(every_two_weeks, start, start + timedelta(days=7)) is None


def test_weekly_recurrence_materializes_only_selected_weekdays(recurring_client):
    client, test_db = recurring_client
    _, headers = _create_user_headers(test_db, "weekly_occurrences")
    _create_recurring_task(
        client,
        headers,
        _rule(
            frequency="weekly",
            interval_unit="weeks",
            weekdays=[0, 2],
            end_condition="count",
            max_occurrences=4,
        ),
    )

    tasks = client.get("/tasks", headers=headers)
    assert tasks.status_code == 200, tasks.text
    occurrences = [task for task in tasks.json() if task["series_id"] is not None]

    assert [task["occurrence_date"] for task in occurrences] == [
        "2026-12-07",
        "2026-12-09",
    ]
    assert all(task["occurrence_id"] for task in occurrences)
    assert len({task["occurrence_id"] for task in occurrences}) == 2


def test_daily_never_series_is_horizon_bounded_and_idempotent(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "bounded_daily")
    created = _create_recurring_task(client, headers, _rule())
    series_id = created["series_id"]

    first_tasks = client.get("/tasks", headers=headers)
    first_schedule = client.get("/schedule", headers=headers)
    second_schedule = client.get("/schedule", headers=headers)
    assert first_tasks.status_code == first_schedule.status_code == second_schedule.status_code == 200

    occurrences = [task for task in first_tasks.json() if task["series_id"] == series_id]
    assert [task["occurrence_date"] for task in occurrences] == [
        (FIXED_DATE + timedelta(days=offset)).isoformat() for offset in range(7)
    ]
    assert len({task["occurrence_id"] for task in occurrences}) == 7
    schedule_signature = lambda result: [
        (day["date"], item["task_id"], item.get("occurrence_id"), item["start_time"], item["end_time"])
        for day in result["days"]
        for item in day["schedule"]
        if item["type"] == "task"
    ]
    assert schedule_signature(first_schedule.json()) == schedule_signature(second_schedule.json())
    connection = db.get_connection(test_db)
    try:
        stored_count = connection.execute(
            "SELECT COUNT(*) FROM tasks WHERE user_id = ? AND series_id = ?",
            (user_id, series_id),
        ).fetchone()[0]
    finally:
        connection.close()
    assert stored_count == 7

    created_next = db.materialize_recurring_occurrences(
        user_id,
        FIXED_DATE + timedelta(days=1),
        FIXED_DATE + timedelta(days=7),
        db_path=test_db,
    )
    assert created_next == 1


@pytest.mark.parametrize(
    ("rule", "expected_count"),
    [
        (_rule(end_condition="count", max_occurrences=3), 3),
        (_rule(end_condition="date", end_date="2026-12-07"), 3),
    ],
)
def test_daily_recurrence_end_conditions_are_inclusive(recurring_client, rule, expected_count):
    client, test_db = recurring_client
    username = f"end_condition_{expected_count}_{rule['end_condition']}"
    _, headers = _create_user_headers(
        test_db,
        username,
    )

    _create_recurring_task(client, headers, rule)
    tasks = client.get("/tasks", headers=headers)
    assert tasks.status_code == 200, tasks.text
    assert len(tasks.json()) == expected_count


def test_recurrence_validation_rejects_missing_weekdays_and_end_values(recurring_client):
    client, test_db = recurring_client
    _, headers = _create_user_headers(test_db, "invalid_recurrence")
    missing_weekdays = client.post(
        "/tasks",
        json={"name": "Invalid", "difficulty": 3, "duration": 30, "importance": 3,
              "recurrence": _rule(frequency="weekly", interval_unit="weeks")},
        headers=headers,
    )
    missing_end = client.post(
        "/tasks",
        json={"name": "Invalid End", "difficulty": 3, "duration": 30, "importance": 3,
              "recurrence": _rule(end_condition="date")},
        headers=headers,
    )

    assert missing_weekdays.status_code == 422
    assert missing_end.status_code == 422


def test_recurrence_deadlines_apply_to_first_then_each_occurrence_date(recurring_client):
    client, test_db = recurring_client
    _, headers = _create_user_headers(test_db, "occurrence_deadlines")
    _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=3),
        deadline=(FIXED_DATE + timedelta(days=2)).isoformat(),
    )

    tasks = client.get("/tasks", headers=headers)
    assert tasks.status_code == 200, tasks.text
    occurrences = sorted(tasks.json(), key=lambda task: task["occurrence_date"])

    assert [task["deadline"] for task in occurrences] == [
        (FIXED_DATE + timedelta(days=2)).isoformat(),
        (FIXED_DATE + timedelta(days=1)).isoformat(),
        (FIXED_DATE + timedelta(days=2)).isoformat(),
    ]


def test_occurrences_have_independent_completion_and_stable_history_ids(recurring_client):
    client, test_db = recurring_client
    _, headers = _create_user_headers(test_db, "independent_completion")
    _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=3),
    )
    occurrences = client.get("/tasks", headers=headers).json()
    first, second = occurrences[:2]

    completed = client.patch(
        f"/tasks/{first['id']}/completion",
        json={"completed": True},
        headers=headers,
    )
    assert completed.status_code == 200, completed.text
    refreshed = client.get("/tasks", headers=headers)
    assert refreshed.status_code == 200, refreshed.text
    by_id = {task["id"]: task for task in refreshed.json()}
    assert by_id[first["id"]]["completed"] is True
    assert by_id[second["id"]]["completed"] is False
    assert by_id[second["id"]]["occurrence_date"] == second["occurrence_date"]

    history = client.get("/tasks/history", headers=headers)
    assert history.status_code == 200, history.text
    assert [task["occurrence_id"] for task in history.json()["history"]] == [
        first["occurrence_id"]
    ]


def test_occurrence_edit_changes_only_selected_task(recurring_client):
    client, test_db = recurring_client
    _, headers = _create_user_headers(test_db, "occurrence_edit")
    _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=2),
    )
    first, second = client.get("/tasks", headers=headers).json()

    updated = client.put(
        f"/tasks/{first['id']}",
        json={
            "name": "Changed occurrence",
            "difficulty": first["difficulty"],
            "duration": 45,
            "importance": first["importance"],
            "deadline": first["deadline"],
            "notes": first["notes"],
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    tasks = {task["id"]: task for task in client.get("/tasks", headers=headers).json()}
    assert tasks[first["id"]]["name"] == "Changed occurrence"
    assert tasks[first["id"]]["duration"] == 45
    assert tasks[second["id"]]["name"] == "Recurring Review"
    assert tasks[second["id"]]["duration"] == 30


def test_manual_placement_cannot_move_occurrence_off_its_date(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "occurrence_move")
    db.add_availability(
        Availability(date=FIXED_DATE + timedelta(days=1), start_time="09:00", end_time="11:00"),
        user_id=user_id,
        db_path=test_db,
    )
    recurring = _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=1),
    )["task"]

    response = client.post(
        f"/tasks/{recurring['id']}/reschedule",
        json={
            "date": (FIXED_DATE + timedelta(days=1)).isoformat(),
            "start_time": "09:00",
        },
        headers=headers,
    )
    assert response.status_code == 400
    assert "scheduled date" in response.json()["detail"]


def test_conversion_rejects_manual_placement_outside_first_occurrence_date(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "convert_manual_task")
    next_date = FIXED_DATE + timedelta(days=1)
    db.add_availability(
        Availability(date=next_date, start_time="09:00", end_time="11:00"),
        user_id=user_id,
        db_path=test_db,
    )
    created = client.post(
        "/tasks",
        json={"name": "Manually placed", "difficulty": 3, "duration": 30, "importance": 3},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    task = created.json()["task"]
    moved = client.post(
        f"/tasks/{task['id']}/reschedule",
        json={"date": next_date.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text

    converted = client.put(
        f"/tasks/{task['id']}",
        json={
            "name": task["name"],
            "difficulty": task["difficulty"],
            "duration": task["duration"],
            "importance": task["importance"],
            "deadline": None,
            "notes": None,
            "recurrence": _rule(),
        },
        headers=headers,
    )

    assert converted.status_code == 409
    tasks = client.get("/tasks", headers=headers)
    assert tasks.status_code == 200, tasks.text
    retained = next(item for item in tasks.json() if item["id"] == task["id"])
    assert retained["series_id"] is None
    state = db.load_all(test_db, user_id=user_id)
    assert state["manual_placements"][task["id"]]["date"] == next_date


def test_series_edit_updates_future_occurrences_without_rewriting_completed_history(recurring_client):
    client, test_db = recurring_client
    _, headers = _create_user_headers(test_db, "series_edit")
    _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=3),
    )
    occurrences = client.get("/tasks", headers=headers).json()
    first = occurrences[0]
    complete_response = client.patch(
        f"/tasks/{first['id']}/completion",
        json={"completed": True},
        headers=headers,
    )
    assert complete_response.status_code == 200, complete_response.text

    updated = client.put(
        f"/tasks/{first['id']}/series",
        json={
            "name": "Updated Recurring Review",
            "difficulty": 4,
            "duration": 45,
            "importance": 5,
            "deadline": first["deadline"],
            "notes": "Series update",
            "recurrence": _rule(end_condition="count", max_occurrences=5),
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text

    refreshed = client.get("/tasks", headers=headers)
    assert refreshed.status_code == 200, refreshed.text
    future = [task for task in refreshed.json() if task["series_id"] == first["series_id"]]
    completed_occurrence = next(task for task in future if task["id"] == first["id"])
    incomplete = [task for task in future if not task["completed"]]
    history = client.get("/tasks/history", headers=headers).json()["history"]

    assert completed_occurrence["name"] == "Recurring Review"
    assert all(task["name"] == "Updated Recurring Review" for task in incomplete)
    assert len(incomplete) == 4
    assert history[0]["occurrence_id"] == first["occurrence_id"]
    assert history[0]["name"] == "Recurring Review"


def test_deleted_occurrence_is_tombstoned_and_not_regenerated(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "delete_occurrence")
    created = _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=3),
    )
    occurrences = client.get("/tasks", headers=headers).json()
    removed = occurrences[1]

    response = client.delete(f"/tasks/{removed['id']}", headers=headers)
    assert response.status_code == 200, response.text
    assert client.get("/schedule", headers=headers).status_code == 200
    remaining = client.get("/tasks", headers=headers).json()
    assert removed["id"] not in {task["id"] for task in remaining}

    connection = db.get_connection(test_db)
    try:
        row = connection.execute(
            "SELECT occurrence_status, occurrence_id FROM tasks WHERE user_id = ? AND id = ?",
            (user_id, removed["id"]),
        ).fetchone()
    finally:
        connection.close()
    assert row["occurrence_status"] == "deleted"
    assert row["occurrence_id"] == removed["occurrence_id"]
    assert created["series_id"] == removed["series_id"]


def test_series_delete_preserves_completed_occurrence_history(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "delete_series")
    _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=4),
    )
    occurrences = client.get("/tasks", headers=headers).json()
    completed = client.patch(
        f"/tasks/{occurrences[0]['id']}/completion",
        json={"completed": True},
        headers=headers,
    )
    assert completed.status_code == 200, completed.text

    deleted = client.delete(
        f"/tasks/{occurrences[1]['id']}/series",
        headers=headers,
    )
    assert deleted.status_code == 200, deleted.text
    assert client.get("/schedule", headers=headers).status_code == 200

    tasks = client.get("/tasks", headers=headers).json()
    assert [task["id"] for task in tasks] == [occurrences[0]["id"]]
    history = client.get("/tasks/history", headers=headers).json()["history"]
    assert [task["occurrence_id"] for task in history] == [occurrences[0]["occurrence_id"]]

    connection = db.get_connection(test_db)
    try:
        statuses = connection.execute(
            "SELECT occurrence_status FROM tasks WHERE user_id = ? AND series_id = ? ORDER BY occurrence_date",
            (user_id, occurrences[0]["series_id"]),
        ).fetchall()
    finally:
        connection.close()
    assert [row["occurrence_status"] for row in statuses] == [
        "completed",
        "deleted",
        "deleted",
        "deleted",
    ]


def test_missed_occurrence_is_persistently_skipped_instead_of_carried_forward(recurring_client):
    _, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "missed_occurrence")
    _create_recurring_task(client=recurring_client[0], headers=headers, recurrence=_rule())
    tomorrow = FIXED_DATE + timedelta(days=1)

    created = db.materialize_recurring_occurrences(
        user_id,
        planning_start=tomorrow,
        horizon_end=tomorrow + timedelta(days=6),
        db_path=test_db,
    )
    assert created == 1

    connection = db.get_connection(test_db)
    try:
        statuses = connection.execute(
            "SELECT occurrence_date, occurrence_status FROM tasks WHERE user_id = ? ORDER BY occurrence_date",
            (user_id,),
        ).fetchall()
    finally:
        connection.close()
    assert statuses[0]["occurrence_date"] == FIXED_DATE.isoformat()
    assert statuses[0]["occurrence_status"] == "skipped"
    assert sum(row["occurrence_status"] == "active" for row in statuses) == 7


def test_recurring_occurrences_schedule_on_their_own_dates(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "daily_schedule")
    for offset in range(2):
        db.add_availability(
            Availability(
                date=FIXED_DATE + timedelta(days=offset),
                start_time="09:00",
                end_time="10:00",
            ),
            user_id=user_id,
            db_path=test_db,
        )
    _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=2),
    )

    schedule = client.get("/schedule", headers=headers)
    assert schedule.status_code == 200, schedule.text
    scheduled = [
        (day["date"], item)
        for day in schedule.json()["days"]
        for item in day["schedule"]
        if item["type"] == "task"
    ]

    assert [day for day, _ in scheduled] == [
        FIXED_DATE.isoformat(),
        (FIXED_DATE + timedelta(days=1)).isoformat(),
    ]
    assert all(item["occurrence_date"] == day for day, item in scheduled)


def test_manual_placement_reflows_recurring_work_and_keeps_recovery_break(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "manual_reflow")
    db.add_availability(
        Availability(date=FIXED_DATE, start_time="09:00", end_time="13:00"),
        user_id=user_id,
        db_path=test_db,
    )
    recurring = _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=1),
        duration=60,
        deadline=FIXED_DATE.isoformat(),
    )["task"]
    assert recurring["deadline"] == FIXED_DATE.isoformat()
    manual = client.post(
        "/tasks",
        json={
            "name": "Fixed appointment work",
            "difficulty": 3,
            "duration": 90,
            "importance": 3,
            "deadline": FIXED_DATE.isoformat(),
        },
        headers=headers,
    )
    assert manual.status_code == 200, manual.text
    manual_id = manual.json()["task"]["id"]

    moved = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "09:30"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text

    first = client.get("/schedule", headers=headers)
    second = client.get("/schedule", headers=headers)
    assert first.status_code == second.status_code == 200
    first_day = next(day for day in first.json()["days"] if day["date"] == FIXED_DATE.isoformat())
    second_day = next(day for day in second.json()["days"] if day["date"] == FIXED_DATE.isoformat())
    sessions = [
        item for item in first_day["schedule"]
        if item["type"] == "task" and item["task_id"] == recurring["id"]
    ]
    recurring_work = [
        (item["start_time"], item["end_time"], item["duration"])
        for item in sessions
    ]
    repeated_work = [
        (item["start_time"], item["end_time"], item["duration"])
        for item in second_day["schedule"]
        if item["type"] == "task" and item["task_id"] == recurring["id"]
    ]
    manual_entry = next(
        item for item in first_day["schedule"]
        if item["type"] == "task" and item["task_id"] == manual_id
    )

    assert manual_entry["is_manual"] is True
    assert (manual_entry["start_time"], manual_entry["end_time"]) == ("09:30", "11:00")
    assert sum(duration for _, _, duration in recurring_work) == 60
    assert recurring_work == repeated_work
    assert all(end <= "09:30" or start >= "11:15" for start, end, _ in recurring_work)
    assert any(item["type"] == "break" and item["start_time"] == "11:00" for item in first_day["schedule"])


def test_insufficient_daily_capacity_reports_all_recurring_work_as_unscheduled(recurring_client):
    client, test_db = recurring_client
    user_id, headers = _create_user_headers(test_db, "insufficient_daily_capacity")
    db.add_availability(
        Availability(date=FIXED_DATE, start_time="09:00", end_time="11:00"),
        user_id=user_id,
        db_path=test_db,
    )
    db.add_time_block(
        TimeBlock(date=FIXED_DATE, start_time="06:00", end_time="09:00", type="busy"),
        user_id=user_id,
        db_path=test_db,
    )
    db.add_time_block(
        TimeBlock(date=FIXED_DATE, start_time="11:00", end_time="22:00", type="busy"),
        user_id=user_id,
        db_path=test_db,
    )
    recurring = _create_recurring_task(
        client,
        headers,
        _rule(end_condition="count", max_occurrences=1),
        duration=60,
        deadline=FIXED_DATE.isoformat(),
    )["task"]
    manual = client.post(
        "/tasks",
        json={
            "name": "Fixed long placement",
            "difficulty": 3,
            "duration": 90,
            "importance": 3,
            "deadline": FIXED_DATE.isoformat(),
        },
        headers=headers,
    )
    assert manual.status_code == 200, manual.text
    manual_id = manual.json()["task"]["id"]
    moved = client.post(
        f"/tasks/{manual_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "09:00"},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text

    schedule = client.get("/schedule", headers=headers)
    assert schedule.status_code == 200, schedule.text
    payload = schedule.json()
    assert all(
        item["task_id"] != recurring["id"]
        for day in payload["days"]
        for item in day["schedule"]
        if item["type"] == "task"
    )
    unscheduled = next(
        item for item in payload["unscheduled_tasks"]
        if item["task_id"] == recurring["id"]
    )
    assert unscheduled["duration"] == 60
    assert unscheduled["total_duration"] == 60
    assert unscheduled["occurrence_id"] == recurring["occurrence_id"]
