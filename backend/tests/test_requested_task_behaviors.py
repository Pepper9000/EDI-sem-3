from datetime import date, datetime, time
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from fastapi import HTTPException

from models.schemas import RescheduleTaskRequest, Task, TimeBlock
from routes import tasks as task_routes
from services import auth, db, scheduler, state as state_module
from services.state import UserState


FIXED_DATE = date(2026, 12, 8)


@pytest.fixture
def local_user_state(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "requested_task_behaviors.db"
    fixed_now = lambda: datetime.combine(FIXED_DATE, time(5, 30))
    monkeypatch.setattr(scheduler, "_local_now", fixed_now)
    monkeypatch.setattr(task_routes, "_local_now", fixed_now)
    state_module.set_active_db_path(test_db)
    db.init_db(test_db)
    user_id = db.create_user(
        username="requested_behaviors",
        email="requested@example.test",
        hashed_password=auth.password_hash.hash("TestPassword123!"),
        db_path=test_db,
    )
    try:
        yield user_id, test_db
    finally:
        state_module.set_active_db_path(None)


def test_deadline_route_rejects_historical_year(local_user_state):
    user_id, test_db = local_user_state
    state = UserState.load(user_id=user_id, db_path=test_db)
    task = Task(name="Old deadline", difficulty=2, duration=30, importance=2, deadline=date(1980, 1, 1))
    with pytest.raises(HTTPException) as error:
        task_routes.add_task(task, state)
    assert error.value.status_code == 422
    assert "past" in error.value.detail.lower()

    active_task = Task(name="Move time check", difficulty=2, duration=30, importance=2)
    db.add_task(active_task, user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)
    valid, reason, _start, _end = scheduler.validate_task_reschedule(
        active_task.id, FIXED_DATE, "05:15", user_state=state
    )
    assert not valid
    assert "past" in reason.lower()


def test_long_manual_task_uses_recovery_break_and_keeps_work_total(local_user_state):
    user_id, test_db = local_user_state
    task = Task(name="Long manual", difficulty=2, duration=180, importance=3)
    db.add_task(task, user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)
    result = task_routes.reschedule_task(
        task.id, RescheduleTaskRequest(date=FIXED_DATE, start_time="14:00"), state
    )
    assert result["end_time"] == "17:15"
    state = UserState.load(user_id=user_id, db_path=test_db)

    result = scheduler.generate_schedule_payload(user_state=state)
    day = next(item for item in result["days"] if item["date"] == FIXED_DATE.isoformat())
    parts = [item for item in day["schedule"] if item.get("type") == "task" and item.get("task_id") == task.id]
    breaks = [item for item in day["schedule"] if item.get("type") == "break"]
    assert [(item["start_time"], item["end_time"], item["duration"]) for item in parts] == [
        ("14:00", "15:30", 90),
        ("15:45", "17:15", 90),
    ]
    assert any(item["start_time"] == "15:30" and item["end_time"] == "15:45" for item in breaks)
    assert sum(item["duration"] for item in parts) == task.duration


def test_split_section_move_persists_only_selected_part(local_user_state):
    user_id, test_db = local_user_state
    task = Task(name="Split section task", difficulty=2, duration=180, importance=3, deadline=FIXED_DATE)
    db.add_task(task, user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)
    task_routes.reschedule_task(task.id, RescheduleTaskRequest(date=FIXED_DATE, start_time="09:00"), state)
    initial_state = UserState.load(user_id=user_id, db_path=test_db)
    initial = scheduler.generate_schedule_payload(user_state=initial_state)
    initial_day = next(item for item in initial["days"] if item["date"] == FIXED_DATE.isoformat())
    parts = [item for item in initial_day["schedule"] if item.get("type") == "task" and item.get("task_id") == task.id]
    assert [(part["session_index"], part["start_time"]) for part in parts] == [(1, "09:00"), (2, "10:45")]

    move = RescheduleTaskRequest(
        date=FIXED_DATE,
        start_time="13:00",
        move_scope="section",
        section_index=2,
        source_date=FIXED_DATE,
        source_start_time="10:45",
    )
    moved = task_routes.reschedule_task(task.id, move, initial_state)
    assert moved["move_scope"] == "section"

    reopened_state = UserState.load(user_id=user_id, db_path=test_db)
    result = scheduler.generate_schedule_payload(user_state=reopened_state)
    day = next(item for item in result["days"] if item["date"] == FIXED_DATE.isoformat())
    final_parts = [item for item in day["schedule"] if item.get("type") == "task" and item.get("task_id") == task.id]
    assert [(part["session_index"], part["start_time"], part["end_time"]) for part in final_parts] == [
        (1, "09:00", "10:30"), (2, "13:00", "14:30")
    ]
    assert any(item.get("type") == "break" and item.get("duration") == 15 for item in day["schedule"])


def test_moved_sections_are_renumbered_chronologically_and_can_be_moved_again(local_user_state):
    user_id, test_db = local_user_state
    task = Task(name="Reordered task", difficulty=2, duration=180, importance=3, deadline=FIXED_DATE)
    db.add_task(task, user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)
    task_routes.reschedule_task(task.id, RescheduleTaskRequest(date=FIXED_DATE, start_time="09:00"), state)

    moved = RescheduleTaskRequest(
        date=FIXED_DATE,
        start_time="13:00",
        move_scope="section",
        section_index=1,
        source_date=FIXED_DATE,
        source_start_time="09:00",
    )
    task_routes.reschedule_task(task.id, moved, UserState.load(user_id=user_id, db_path=test_db))
    schedule = scheduler.generate_schedule_payload(user_state=UserState.load(user_id=user_id, db_path=test_db))
    day = next(item for item in schedule["days"] if item["date"] == FIXED_DATE.isoformat())
    parts = [item for item in day["schedule"] if item.get("type") == "task" and item.get("task_id") == task.id]
    assert [(part["task"], part["session_index"], part["display_session_index"], part["start_time"]) for part in parts] == [
        ("Reordered task (Part 1)", 2, 1, "10:45"),
        ("Reordered task (Part 2)", 1, 2, "13:00"),
    ]

    move_again = RescheduleTaskRequest(
        date=FIXED_DATE,
        start_time="15:00",
        move_scope="section",
        section_index=1,
        source_date=FIXED_DATE,
        source_start_time="13:00",
    )
    task_routes.reschedule_task(task.id, move_again, UserState.load(user_id=user_id, db_path=test_db))
    final = scheduler.generate_schedule_payload(user_state=UserState.load(user_id=user_id, db_path=test_db))
    final_day = next(item for item in final["days"] if item["date"] == FIXED_DATE.isoformat())
    final_parts = [item for item in final_day["schedule"] if item.get("type") == "task" and item.get("task_id") == task.id]
    assert [(part["display_session_index"], part["start_time"]) for part in final_parts] == [
        (1, "10:45"),
        (2, "15:00"),
    ]
    assert sum(part["duration"] for part in final_parts) == task.duration


def test_single_scheduled_slice_can_move_without_losing_unscheduled_task_duration(local_user_state, monkeypatch):
    user_id, test_db = local_user_state
    task = Task(name="Partially scheduled task", difficulty=2, duration=180, importance=3)
    db.add_task(task, user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)
    scheduled_slice = {
        "type": "task",
        "task_id": task.id,
        "date": FIXED_DATE.isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
        "start_minute": 540,
        "end_minute": 600,
        "duration": 60,
        "total_duration": task.duration,
        "session_index": 1,
        "session_count": 1,
    }
    monkeypatch.setattr(
        scheduler,
        "generate_schedule_payload",
        lambda user_state: {"days": [{"date": FIXED_DATE.isoformat(), "schedule": [scheduled_slice]}]},
    )

    moved = task_routes.reschedule_task(
        task.id,
        RescheduleTaskRequest(
            date=FIXED_DATE,
            start_time="13:00",
            move_scope="section",
            section_index=1,
            source_date=FIXED_DATE,
            source_start_time="09:00",
        ),
        state,
    )

    assert moved["move_scope"] == "section"
    persisted = UserState.load(user_id=user_id, db_path=test_db)
    assert next(item for item in persisted.tasks if item.id == task.id).duration == 180
    assert persisted.manual_section_placements[0]["section_index"] == 1


def test_split_section_move_rejects_busy_conflict_and_deadline_violation(local_user_state):
    user_id, test_db = local_user_state
    task = Task(name="Bounded split task", difficulty=2, duration=180, importance=3, deadline=FIXED_DATE)
    db.add_task(task, user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)
    task_routes.reschedule_task(task.id, RescheduleTaskRequest(date=FIXED_DATE, start_time="09:00"), state)
    state = UserState.load(user_id=user_id, db_path=test_db)
    source = dict(
        move_scope="section", section_index=2, source_date=FIXED_DATE, source_start_time="10:45"
    )

    db.add_time_block(TimeBlock(date=FIXED_DATE, start_time="13:00", end_time="14:00"), user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)
    with pytest.raises(HTTPException) as busy_error:
        task_routes.reschedule_task(task.id, RescheduleTaskRequest(date=FIXED_DATE, start_time="13:00", **source), state)
    assert busy_error.value.status_code == 409
    assert "busy block" in busy_error.value.detail

    with pytest.raises(HTTPException) as deadline_error:
        task_routes.reschedule_task(
            task.id,
            RescheduleTaskRequest(date=date.fromordinal(FIXED_DATE.toordinal() + 1), start_time="13:00", **source),
            state,
        )
    assert deadline_error.value.status_code == 409
    assert "deadline" in deadline_error.value.detail


def test_passive_task_overlaps_at_most_one_low_difficulty_active_task(local_user_state):
    user_id, test_db = local_user_state
    active = Task(name="Read lecture", difficulty=2, duration=30, importance=5)
    passive = Task(name="Listen to recording", difficulty=1, duration=30, importance=4, task_mode="passive")
    extra_passive = Task(name="Passive task two", difficulty=1, duration=30, importance=3, task_mode="passive")
    for task in (active, passive, extra_passive):
        db.add_task(task, user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)

    result = scheduler.generate_schedule_payload(user_state=state)
    slots = [
        item
        for day in result["days"]
        for item in day["schedule"]
        if item.get("type") == "task" and item.get("task_id") in {active.id, passive.id, extra_passive.id}
    ]
    active_slot = next(item for item in slots if item["task_id"] == active.id)
    passive_slot = next(item for item in slots if item["task_id"] == passive.id)
    extra_slot = next(item for item in slots if item["task_id"] == extra_passive.id)
    assert (passive_slot["date"], passive_slot["start_time"], passive_slot["end_time"]) == (
        active_slot["date"], active_slot["start_time"], active_slot["end_time"]
    )
    assert passive_slot["overlap_with_task_id"] == active.id
    assert not (
        extra_slot["date"] == active_slot["date"]
        and extra_slot["start_minute"] < active_slot["end_minute"]
        and extra_slot["end_minute"] > active_slot["start_minute"]
    )


def test_locked_conflict_is_reported_and_not_silently_reassigned(local_user_state):
    user_id, test_db = local_user_state
    first = Task(name="First fixed", difficulty=2, duration=30, importance=3)
    second = Task(name="Second fixed", difficulty=2, duration=30, importance=3)
    db.add_task(first, user_id=user_id, db_path=test_db)
    db.add_task(second, user_id=user_id, db_path=test_db)
    db.save_manual_placement(first.id, FIXED_DATE, "09:00", user_id=user_id, db_path=test_db)
    db.save_manual_placement(second.id, FIXED_DATE, "09:00", user_id=user_id, db_path=test_db)
    state = UserState.load(user_id=user_id, db_path=test_db)

    result = scheduler.generate_schedule_payload(user_state=state)
    conflicts = [item for item in result["boundary_conflicts"] if item["task_id"] == second.id]
    assert len(conflicts) == 1
    assert "conflict" in conflicts[0]["reason"].lower()

