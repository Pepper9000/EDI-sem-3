from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from fastapi.testclient import TestClient

from main import app
from models.schemas import Task
from services import auth, db, state as state_module
from services.limiter import limiter
from services.state import UserState


TEST_JWT_SECRET = "test-history-notes-isolated-secret-32-chars"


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
    previous_db_path = state_module.active_db_path
    monkeypatch.delenv("DAYPLAN_ENV", raising=False)
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    monkeypatch.setenv("DAYPLAN_JWT_SECRET", TEST_JWT_SECRET)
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


def test_notes_creation_and_500_char_boundary(isolated_client):
    client, test_db = isolated_client
    user_id, headers = create_test_user(test_db, "note_user", "note_user@example.com")

    # 1. Exactly 500 characters should succeed
    note_500 = "a" * 500
    res = client.post("/tasks", json={
        "name": "500 Char Note Task",
        "difficulty": 3,
        "duration": 45,
        "importance": 3,
        "notes": note_500,
    }, headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["task"]["notes"] == note_500

    # 2. Over limit: 501 characters should fail with 422
    note_501 = "a" * 501
    res_over = client.post("/tasks", json={
        "name": "Over Limit Task",
        "difficulty": 3,
        "duration": 45,
        "importance": 3,
        "notes": note_501,
    }, headers=headers)
    assert res_over.status_code == 422

    # 3. Empty note should succeed
    res_empty = client.post("/tasks", json={
        "name": "Empty Note Task",
        "difficulty": 3,
        "duration": 30,
        "importance": 3,
        "notes": "",
    }, headers=headers)
    assert res_empty.status_code == 200

    # 4. None note should succeed
    res_none = client.post("/tasks", json={
        "name": "None Note Task",
        "difficulty": 3,
        "duration": 30,
        "importance": 3,
        "notes": None,
    }, headers=headers)
    assert res_none.status_code == 200


def test_notes_update_and_persistence(isolated_client):
    client, test_db = isolated_client
    user_id, headers = create_test_user(test_db, "edit_note_user", "edit_note_user@example.com")

    res = client.post("/tasks", json={
        "name": "Initial Task",
        "difficulty": 2,
        "duration": 40,
        "importance": 4,
        "notes": "Initial note context",
    }, headers=headers)
    assert res.status_code == 200
    task_id = res.json()["task"]["id"]

    # Update note
    res_update = client.put(f"/tasks/{task_id}", json={
        "name": "Initial Task",
        "difficulty": 2,
        "duration": 40,
        "importance": 4,
        "notes": "Updated note with extra details",
    }, headers=headers)
    assert res_update.status_code == 200
    assert res_update.json()["task"]["notes"] == "Updated note with extra details"

    # Verify reload from DB
    loaded_task = db.get_task(task_id, user_id=user_id, db_path=test_db)
    assert loaded_task is not None
    assert loaded_task.notes == "Updated note with extra details"

    # Reject update with 501 chars
    res_bad_update = client.put(f"/tasks/{task_id}", json={
        "name": "Initial Task",
        "difficulty": 2,
        "duration": 40,
        "importance": 4,
        "notes": "x" * 501,
    }, headers=headers)
    assert res_bad_update.status_code == 422


def test_history_30_day_boundary_and_sorting(isolated_client):
    client, test_db = isolated_client
    user_id, headers = create_test_user(test_db, "history_user", "history_user@example.com")

    today = date.today()
    now_utc = datetime.now(timezone.utc)

    # 1. Task completed today
    t_today = Task(
        name="Task Completed Today",
        difficulty=3,
        duration=60,
        importance=4,
        completed=True,
        completed_at=now_utc.isoformat(),
        notes="Notes for today",
    )
    db.add_task(t_today, user_id=user_id, db_path=test_db)

    # 2. Task completed 10 days ago
    ten_days_ago = (now_utc - timedelta(days=10)).isoformat()
    t_10 = Task(
        name="Task Completed 10 Days Ago",
        difficulty=2,
        duration=30,
        importance=3,
        completed=True,
        completed_at=ten_days_ago,
        notes="Notes 10 days ago",
    )
    db.add_task(t_10, user_id=user_id, db_path=test_db)

    # 3. Task completed on 29th day ago (boundary of 30-day window)
    day_29_ago = (now_utc - timedelta(days=29)).isoformat()
    t_29 = Task(
        name="Task Completed 29 Days Ago",
        difficulty=1,
        duration=15,
        importance=2,
        completed=True,
        completed_at=day_29_ago,
    )
    db.add_task(t_29, user_id=user_id, db_path=test_db)

    # 4. Task completed 31 days ago (outside 30-day window)
    day_31_ago = (now_utc - timedelta(days=31)).isoformat()
    t_31 = Task(
        name="Task Completed 31 Days Ago (Old)",
        difficulty=4,
        duration=90,
        importance=5,
        completed=True,
        completed_at=day_31_ago,
    )
    db.add_task(t_31, user_id=user_id, db_path=test_db)

    # 5. Incomplete task (must be excluded)
    t_inc = Task(
        name="Incomplete Task",
        difficulty=3,
        duration=45,
        importance=3,
        completed=False,
    )
    db.add_task(t_inc, user_id=user_id, db_path=test_db)

    # Request /tasks/history
    res = client.get("/tasks/history", headers=headers)
    assert res.status_code == 200
    history = res.json()["history"]

    # History should contain exactly 3 tasks: today, 10 days ago, 29 days ago
    names = [t["name"] for t in history]
    assert "Task Completed Today" in names
    assert "Task Completed 10 Days Ago" in names
    assert "Task Completed 29 Days Ago" in names
    assert "Task Completed 31 Days Ago (Old)" not in names
    assert "Incomplete Task" not in names

    # Verify sorting: newest completions first
    assert history[0]["name"] == "Task Completed Today"
    assert history[1]["name"] == "Task Completed 10 Days Ago"
    assert history[2]["name"] == "Task Completed 29 Days Ago"

    # Verify fields
    assert history[0]["notes"] == "Notes for today"
    assert history[0]["duration"] == 60
    assert history[0]["importance"] == 4


def test_history_includes_utc_completion_at_local_30_day_boundary(isolated_client, monkeypatch):
    _, test_db = isolated_client
    user_id, _ = create_test_user(test_db, "local_boundary_user", "local_boundary@example.com")
    completed_at = datetime(2026, 12, 5, 18, 45, tzinfo=timezone.utc).isoformat()
    local_completion_date = datetime.fromisoformat(completed_at).astimezone().date()
    fixed_today = local_completion_date + timedelta(days=29)

    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(fixed_today.year, fixed_today.month, fixed_today.day)

    db.add_task(
        Task(
            name="Local Boundary Completion",
            difficulty=3,
            duration=30,
            importance=3,
            completed=True,
            completed_at=completed_at,
        ),
        user_id=user_id,
        db_path=test_db,
    )
    monkeypatch.setattr(db, "date", FixedDate)

    history = db.get_task_history(user_id=user_id, days=30, db_path=test_db)

    assert [task.name for task in history] == ["Local Boundary Completion"]


def test_history_user_isolation(isolated_client):
    client, test_db = isolated_client

    # User A
    user_a_id, headers_a = create_test_user(test_db, "user_alpha", "alpha@example.com")
    # User B
    user_b_id, headers_b = create_test_user(test_db, "user_beta", "beta@example.com")

    now_utc = datetime.now(timezone.utc).isoformat()
    t_a = Task(name="Alpha Private Task", difficulty=3, duration=30, importance=3, completed=True, completed_at=now_utc)
    t_b = Task(name="Beta Private Task", difficulty=3, duration=45, importance=3, completed=True, completed_at=now_utc)

    db.add_task(t_a, user_id=user_a_id, db_path=test_db)
    db.add_task(t_b, user_id=user_b_id, db_path=test_db)

    # Check User A history
    res_a = client.get("/tasks/history", headers=headers_a)
    assert res_a.status_code == 200
    names_a = [t["name"] for t in res_a.json()["history"]]
    assert "Alpha Private Task" in names_a
    assert "Beta Private Task" not in names_a

    # Check User B history
    res_b = client.get("/tasks/history", headers=headers_b)
    assert res_b.status_code == 200
    names_b = [t["name"] for t in res_b.json()["history"]]
    assert "Beta Private Task" in names_b
    assert "Alpha Private Task" not in names_b


def test_completion_and_reopen_lifecycle_in_history(isolated_client):
    client, test_db = isolated_client
    user_id, headers = create_test_user(test_db, "lifecycle_user", "lifecycle@example.com")

    # 1. Create task
    res = client.post("/tasks", json={
        "name": "Lifecycle Task",
        "difficulty": 3,
        "duration": 50,
        "importance": 4,
        "notes": "Testing completion lifecycle",
    }, headers=headers)
    task_id = res.json()["task"]["id"]

    # History initially empty
    hist_res = client.get("/tasks/history", headers=headers)
    assert len(hist_res.json()["history"]) == 0

    # 2. Complete task
    comp_res = client.patch(f"/tasks/{task_id}/completion", json={"completed": True}, headers=headers)
    assert comp_res.status_code == 200

    # Now in history
    hist_res2 = client.get("/tasks/history", headers=headers)
    assert len(hist_res2.json()["history"]) == 1
    assert hist_res2.json()["history"][0]["id"] == task_id
    assert hist_res2.json()["history"][0]["completed_at"] is not None

    # 3. Reopen task
    reopen_res = client.patch(f"/tasks/{task_id}/completion", json={"completed": False}, headers=headers)
    assert reopen_res.status_code == 200

    # History empty again
    hist_res3 = client.get("/tasks/history", headers=headers)
    assert len(hist_res3.json()["history"]) == 0


def test_legacy_database_migration_preserves_task_data(tmp_path: Path):
    legacy_db_file = tmp_path / "old_version.db"
    conn = sqlite3.connect(str(legacy_db_file))
    with conn:
        conn.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE,
                hashed_password TEXT,
                is_active INTEGER NOT NULL DEFAULT 1
            );
        """)
        conn.execute("INSERT INTO users (id, username) VALUES (1, 'legacy_owner');")
        # Legacy tasks table without completed_at or notes
        conn.execute("""
            CREATE TABLE tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                name TEXT NOT NULL,
                difficulty INTEGER NOT NULL,
                duration INTEGER NOT NULL,
                importance INTEGER NOT NULL,
                deadline TEXT,
                completed INTEGER NOT NULL DEFAULT 0
            );
        """)
        conn.execute("""
            INSERT INTO tasks (id, user_id, name, difficulty, duration, importance, deadline, completed)
            VALUES (1, 1, 'Legacy Important Task', 4, 75, 5, '2026-11-01', 0),
                   (2, 1, 'Legacy Completed Task', 2, 30, 3, NULL, 1);
        """)
    conn.close()

    # Now run init_db to migrate
    db.init_db(legacy_db_file)

    # Check table columns
    conn = sqlite3.connect(str(legacy_db_file))
    conn.row_factory = sqlite3.Row
    cursor = conn.execute("PRAGMA table_info(tasks)")
    col_names = {row["name"] for row in cursor.fetchall()}
    assert "completed_at" in col_names
    assert "notes" in col_names

    # Check preserved rows
    tasks = db.load_all(legacy_db_file, user_id=1)["tasks"]
    assert len(tasks) == 2
    assert tasks[0].name == "Legacy Important Task"
    assert tasks[0].duration == 75
    assert tasks[0].notes is None
    assert tasks[1].name == "Legacy Completed Task"
    assert tasks[1].completed is True
    conn.close()


def test_feedback_persists_id_and_created_at_and_migrates_legacy_table(isolated_client, tmp_path: Path):
    client, test_db = isolated_client
    _, headers = create_test_user(test_db, "fb_meta_user", "fb_meta@example.com")

    post_res = client.post("/feedback", json={
        "task_name": "Feedback Timestamp Check",
        "task_id": 1,
        "energy": 4,
        "difficulty": 3,
        "duration": 45,
        "actual_duration": 40,
        "importance": 4,
        "completed": True,
        "on_time": True,
        "rating": 5,
        "completion_status": "completed",
        "difficulty_feedback": "about_right",
        "timing_feedback": "good_time",
        "energy_impact": "energized",
    }, headers=headers)
    assert post_res.status_code == 200, post_res.text
    created = post_res.json()["feedback"]
    assert isinstance(created["id"], int) and created["id"] >= 1
    assert isinstance(created["created_at"], str) and len(created["created_at"]) > 0

    get_res = client.get("/feedback", headers=headers)
    assert get_res.status_code == 200
    items = get_res.json()
    assert len(items) == 1
    assert items[0]["id"] == created["id"]
    assert items[0]["created_at"] == created["created_at"]

    # Legacy feedback table without created_at column migrates cleanly
    legacy_fb_db = tmp_path / "legacy_feedback.db"
    conn = sqlite3.connect(str(legacy_fb_db))
    with conn:
        conn.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE,
                hashed_password TEXT,
                is_active INTEGER NOT NULL DEFAULT 1
            );
        """)
        conn.execute("INSERT INTO users (id, username) VALUES (1, 'legacy_owner');")
        conn.execute("""
            CREATE TABLE feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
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
            INSERT INTO feedback (id, user_id, task_name, task_id, energy, difficulty, duration, completed)
            VALUES (7, 1, 'Legacy Feedback Row', 12, 3, 3, 30, 1);
        """)
    conn.close()

    db.init_db(legacy_fb_db)
    loaded = db.load_all(legacy_fb_db, user_id=1)["feedback"]
    assert len(loaded) == 1
    assert loaded[0].id == 7
    assert loaded[0].task_name == "Legacy Feedback Row"
    assert loaded[0].created_at is None
