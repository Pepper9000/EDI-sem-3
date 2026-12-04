import concurrent.futures
from pathlib import Path
import sqlite3
import sys
import threading

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest
from fastapi.testclient import TestClient

from main import app
from models.schemas import Task
from services import auth, db
from services import state as state_module

TEST_SECRET = "test-secret-key-32-chars-long-minimum-size!!"


@pytest.fixture
def isolated_client(tmp_path: Path, monkeypatch):
    previous_db_path = state_module.active_db_path
    test_db = tmp_path / "test_concurrent_tasks.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    monkeypatch.setenv("DAYPLAN_JWT_SECRET", TEST_SECRET)
    auth.reset_jwt_secret_cache()
    state_module.init_state(test_db)
    client = TestClient(app)
    try:
        yield client, test_db
    finally:
        state_module.set_active_db_path(previous_db_path)
        auth.reset_jwt_secret_cache()


def _create_user_headers(test_db: Path, username: str, email: str) -> tuple[int, dict[str, str]]:
    hashed = auth.hash_password("ValidPassword123!")
    user_id = db.create_user(username=username, email=email, hashed_password=hashed, db_path=test_db)
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1, secret=TEST_SECRET)
    return user_id, {"Authorization": f"Bearer {token}"}


def test_concurrent_task_creation_produces_distinct_ids_without_loss(isolated_client):
    client, test_db = isolated_client
    u1_id, h1 = _create_user_headers(test_db, "concurrent_u1", "cu1@example.com")
    u2_id, h2 = _create_user_headers(test_db, "concurrent_u2", "cu2@example.com")

    workers = 8
    total_requests = 32
    barrier = threading.Barrier(workers)

    def submit_task(index: int):
        is_u1 = (index % 2 == 0)
        headers = h1 if is_u1 else h2
        tag = f"U{1 if is_u1 else 2}-Task-{index}"
        if index < workers:
            barrier.wait(timeout=5)
        res = client.post(
            "/tasks",
            json={"name": tag, "difficulty": 3, "duration": 30, "importance": 3},
            headers=headers,
        )
        return is_u1, tag, res.status_code, res.json()

    created_ids: list[int] = []
    expected_u1_names: set[str] = set()
    expected_u2_names: set[str] = set()

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(submit_task, i) for i in range(total_requests)]
        for future in concurrent.futures.as_completed(futures):
            is_u1, tag, status_code, payload = future.result()
            assert status_code == 200, payload
            task_id = payload["task"]["id"]
            assert isinstance(task_id, int) and task_id > 0
            created_ids.append(task_id)
            if is_u1:
                expected_u1_names.add(tag)
            else:
                expected_u2_names.add(tag)

    # All generated task IDs must be strictly unique (zero collisions)
    assert len(created_ids) == total_requests
    assert len(set(created_ids)) == total_requests

    # Verify persistence and strict tenant isolation in SQLite
    u1_tasks = db.load_all(test_db, user_id=u1_id)["tasks"]
    u2_tasks = db.load_all(test_db, user_id=u2_id)["tasks"]
    assert {t.name for t in u1_tasks} == expected_u1_names
    assert {t.name for t in u2_tasks} == expected_u2_names
    assert {t.id for t in u1_tasks}.isdisjoint({t.id for t in u2_tasks})
    assert {t.id for t in u1_tasks} | {t.id for t in u2_tasks} == set(created_ids)


def test_post_tasks_ignores_client_id_and_db_rejects_cross_user_id_conflict(isolated_client):
    client, test_db = isolated_client
    u1_id, h1 = _create_user_headers(test_db, "owner_u1", "ou1@example.com")
    u2_id, h2 = _create_user_headers(test_db, "attacker_u2", "au2@example.com")

    res1 = client.post(
        "/tasks",
        json={"name": "Owner Task", "difficulty": 2, "duration": 30, "importance": 4},
        headers=h1,
    )
    assert res1.status_code == 200
    owner_task_id = res1.json()["task"]["id"]

    # Client supplying another user's task id to POST /tasks must still get a fresh atomic ID
    res2 = client.post(
        "/tasks",
        json={"id": owner_task_id, "name": "Second User Task", "difficulty": 3, "duration": 45, "importance": 3},
        headers=h2,
    )
    assert res2.status_code == 200
    second_task_id = res2.json()["task"]["id"]
    assert second_task_id != owner_task_id

    # Owner's task remains intact
    owner_task = db.get_task(owner_task_id, user_id=u1_id, db_path=test_db)
    assert owner_task is not None
    assert owner_task.name == "Owner Task"

    # Direct db.add_task with a conflicting cross-user ID must raise rather than silently drop
    with pytest.raises(sqlite3.IntegrityError):
        db.add_task(
            Task(id=owner_task_id, name="Silent Overwrite Attempt", difficulty=1, duration=15, importance=1),
            user_id=u2_id,
            db_path=test_db,
        )
