from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
import sys
import threading

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
import pytest

import main
from main import app
from models.schemas import TimeBlock
from routes import availability as availability_routes, tasks as task_routes
from services import (
    auth,
    db,
    google_calendar_oauth as gcal_oauth,
    google_calendar_sync as gcal_sync,
    scheduler,
    state as state_module,
)

FIXED_DATE = date(2026, 12, 8)
FIXED_LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


class _FixedLocalDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed_time = time(8, 0)
        if tz is not None:
            return cls.combine(FIXED_DATE, fixed_time, tzinfo=tz)
        return cls.combine(FIXED_DATE, fixed_time)


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class _FakeHttpxClient:
    def __init__(self, handler, *args, **kwargs):
        self._handler = handler

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def post(self, url, data=None, json=None, headers=None):
        return self._handler("POST", url, data=data, json_body=json, params=None, headers=headers or {})

    def get(self, url, params=None, headers=None):
        return self._handler("GET", url, data=None, json_body=None, params=params or {}, headers=headers or {})


@pytest.fixture
def sync_client(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "gcal_sync.db"
    monkeypatch.setenv("DAYPLAN_DB_PATH", str(test_db))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-value")
    monkeypatch.setenv("GOOGLE_CALENDAR_REDIRECT_URI", "http://localhost:8000/auth/google-calendar/callback")
    monkeypatch.setenv("GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setattr(gcal_oauth, "_ENV_FILE_PATH", tmp_path / "absent.env")

    fixed_naive = datetime.combine(FIXED_DATE, time(8, 0))
    fixed_aware = datetime.combine(FIXED_DATE, time(8, 0), tzinfo=FIXED_LOCAL_TZ)
    monkeypatch.setattr(scheduler, "_local_now", lambda: fixed_naive)
    monkeypatch.setattr(task_routes, "_local_now", lambda: fixed_naive)
    monkeypatch.setattr(main, "_local_now", lambda: fixed_naive)
    monkeypatch.setattr(gcal_sync, "_local_now_aware", lambda: fixed_aware)
    monkeypatch.setattr(availability_routes, "datetime", _FixedLocalDateTime)

    state_module.set_active_db_path(test_db)
    db.init_db(test_db)
    client = TestClient(app)
    try:
        yield client, test_db
    finally:
        state_module.set_active_db_path(None)


def _create_connected_user(
    test_db: Path,
    username: str,
    email: str,
    *,
    scopes: tuple[str, ...] = gcal_oauth.GOOGLE_CALENDAR_SCOPES,
):
    user_id = db.create_user(
        username=username,
        email=email,
        hashed_password=auth.hash_password("StrongPassword123!"),
        db_path=test_db,
    )
    now = datetime.now(timezone.utc)
    db.upsert_google_calendar_connection(
        user_id=user_id,
        google_email=email,
        encrypted_access_token=gcal_oauth.encrypt_token(f"access-{username}"),
        encrypted_refresh_token=gcal_oauth.encrypt_token(f"refresh-{username}"),
        token_expires_at=(now + timedelta(hours=1)).isoformat(),
        scopes=" ".join(scopes),
        now_iso=now.isoformat(),
        db_path=test_db,
    )
    token = auth.create_access_token(user_id=user_id, username=username, token_version=1)
    return user_id, {"Authorization": f"Bearer {token}"}


def test_sync_events_appointments_tasks_manual_isolation_and_user_isolation(sync_client, monkeypatch):
    client, test_db = sync_client
    uid_a, headers_a = _create_connected_user(test_db, "sync_alpha", "alpha@example.com")
    uid_b, headers_b = _create_connected_user(test_db, "sync_beta", "beta@example.com")

    # Add manual busy commitment + local task for User A
    tomorrow_str = (FIXED_DATE + timedelta(days=1)).isoformat()
    res_manual = client.post(
        "/time-blocks",
        json={"date": tomorrow_str, "start_time": "21:00", "end_time": "22:00", "type": "busy"},
        headers=headers_a,
    )
    assert res_manual.status_code == 200
    assert "block" in res_manual.json()

    local_task_res = client.post(
        "/tasks",
        json={"name": "Local Task Stays Intact", "difficulty": 2, "duration": 30, "importance": 3, "deadline": tomorrow_str},
        headers=headers_a,
    )
    assert local_task_res.status_code == 200

    # Snapshot 1 -> 2 -> 3
    event_snapshots = [
        [
            {
                "id": "ev-standup-1",
                "summary": "Engineering Meeting",
                "status": "confirmed",
                "eventType": "default",
                "start": {"dateTime": "2026-12-08T09:00:00+05:30"},
                "end": {"dateTime": "2026-12-08T10:30:00+05:30"},
            },
            {
                "id": "ev-allday-1",
                "summary": "Offsite Retreat",
                "status": "confirmed",
                "eventType": "default",
                "start": {"date": "2026-12-09"},
                "end": {"date": "2026-12-11"},
            },
            # Free/transparent & cancelled & workingLocation must be skipped
            {
                "id": "ev-free",
                "summary": "Optional FYI",
                "transparency": "transparent",
                "start": {"dateTime": "2026-12-08T13:00:00+05:30"},
                "end": {"dateTime": "2026-12-08T14:00:00+05:30"},
            },
            {
                "id": "ev-cancelled",
                "summary": "Cancelled Sync",
                "status": "cancelled",
                "start": {"dateTime": "2026-12-08T14:00:00+05:30"},
                "end": {"dateTime": "2026-12-08T15:00:00+05:30"},
            },
            {
                "id": "ev-wloc",
                "summary": "Home Office",
                "eventType": "workingLocation",
                "start": {"date": "2026-12-08"},
                "end": {"date": "2026-12-09"},
            },
        ],
        # Snapshot 2: previous events replaced by appointment on Dec 8 15:00-16:00
        [
            {
                "id": "ev-dentist",
                "summary": "Dentist Appointment",
                "status": "confirmed",
                "eventType": "default",
                "start": {"dateTime": "2026-12-08T15:00:00+05:30"},
                "end": {"dateTime": "2026-12-08T16:00:00+05:30"},
            }
        ],
        # Snapshot 3: empty events
        [],
    ]
    task_snapshots = [
        [
            {
                "id": "gtask-date-only",
                "title": "Submit Passport Renewal",
                "notes": "Bring photos",
                "due": "2026-12-10T00:00:00.000Z",
                "status": "needsAction",
                "updated": "2026-12-08T06:00:00Z",
            },
            {
                "id": "gtask-done-1",
                "title": "Pay Electricity Bill",
                "status": "completed",
                "completed": "2026-12-07T18:00:00Z",
                "updated": "2026-12-07T18:00:00Z",
            },
        ],
        # Snapshot 2: task edited in Google + gtask-done-1 deleted in Google
        [
            {
                "id": "gtask-date-only",
                "title": "Submit Passport Renewal (Updated)",
                "due": "2026-12-11T00:00:00.000Z",
                "status": "completed",
                "completed": "2026-12-08T12:00:00Z",
                "updated": "2026-12-08T12:00:00Z",
            }
        ],
        # Snapshot 3: all tasks removed in Google
        [],
    ]
    sync_turn = {"i": 0}
    captured_event_params = []

    def handler(method, url, data=None, json_body=None, params=None, headers=None):
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            captured_event_params.append(params)
            items = event_snapshots[sync_turn["i"]]
            return _FakeResponse(200, {"items": items})
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(200, {"items": [{"id": "list-primary", "title": "My Tasks"}]})
        if url == gcal_sync.GOOGLE_TASKS_ENDPOINT_TEMPLATE.format(tasklist_id="list-primary"):
            items = task_snapshots[sync_turn["i"]]
            sync_turn["i"] += 1
            return _FakeResponse(200, {"items": items})
        if url == gcal_oauth.GOOGLE_REVOKE_ENDPOINT:
            return _FakeResponse(200, {})
        raise AssertionError(f"Unexpected HTTP call: {method} {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(handler))
    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(handler))

    # 1. Sync 1: 30-day window + Events + Tasks reconciled cleanly
    sync1 = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers_a)
    assert sync1.status_code == 200, sync1.text
    s1 = sync1.json()
    assert s1["synced"] is True
    assert s1["last_sync_status"] == "ok"
    assert s1["busy_interval_count"] == 3  # Dec 8 (standup), Dec 9 (allday slice), Dec 10 (allday slice)
    assert s1["imported_tasks_count"] == 2
    assert captured_event_params[0]["singleEvents"] == "true"
    assert captured_event_params[0]["showDeleted"] == "false"
    tmin = datetime.fromisoformat(captured_event_params[0]["timeMin"])
    tmax = datetime.fromisoformat(captured_event_params[0]["timeMax"])
    assert (tmax - tmin).days == 30

    # Verify /tasks includes read-only Google task WITHOUT overwriting local task, and /tasks/history shows completed Google task
    tasks_a = client.get("/tasks", headers=headers_a).json()
    google_tasks_a = [t for t in tasks_a if t.get("source") == "google_tasks"]
    local_tasks_a = [t for t in tasks_a if t.get("source") != "google_tasks"]
    assert len(local_tasks_a) == 1
    assert len(google_tasks_a) == 2
    active_gtask = next(t for t in google_tasks_a if t["external_id"] == "gtask-date-only")
    assert active_gtask["read_only"] is True
    assert active_gtask["id"] < 0
    assert active_gtask["time_precision"] == "date_only"
    assert active_gtask["deadline"] == "2026-12-10"
    assert active_gtask["scheduled_start_time"] is None

    history_a = client.get("/tasks/history", headers=headers_a).json()["history"]
    assert any(h.get("source") == "google_tasks" and h["name"] == "Pay Electricity Bill" for h in history_a)

    # Tenant B remains isolated (0 intervals, 0 imported tasks)
    status_b = client.get("/auth/google-calendar/status", headers=headers_b).json()
    assert status_b["busy_interval_count"] == 0
    assert status_b["imported_tasks_count"] == 0
    assert db.get_google_imported_tasks(uid_b, db_path=test_db) == []

    # 2. Sync 2: edited Google task updates by stable external ID, deleted task disappears, event replaced by Appointment
    sync2 = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers_a)
    assert sync2.status_code == 200
    s2 = sync2.json()
    assert s2["busy_interval_count"] == 1
    assert s2["imported_tasks_count"] == 1
    stored_intervals = db.get_google_calendar_busy_intervals(uid_a, db_path=test_db)
    assert len(stored_intervals) == 1
    assert stored_intervals[0]["title"] == "Dentist Appointment"
    assert stored_intervals[0]["event_type"] == "appointment"

    stored_gtasks = db.get_google_imported_tasks(uid_a, db_path=test_db)
    assert len(stored_gtasks) == 1
    assert stored_gtasks[0]["title"] == "Submit Passport Renewal (Updated)"
    assert bool(stored_gtasks[0]["completed"]) is True

    # Deleting all manual time blocks leaves imported Google busy interval untouched
    assert client.delete("/time-blocks", headers=headers_a).status_code == 200
    assert len(db.get_google_calendar_busy_intervals(uid_a, db_path=test_db)) == 1

    # Re-add manual block before empty sync + disconnect verification
    assert client.post(
        "/time-blocks",
        json={"date": tomorrow_str, "start_time": "21:00", "end_time": "22:00", "type": "busy"},
        headers=headers_a,
    ).status_code == 200

    # 3. Sync 3: empty events & tasks clear imported state cleanly while keeping manual records & local tasks
    sync3 = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers_a)
    assert sync3.status_code == 200
    assert sync3.json()["busy_interval_count"] == 0
    assert sync3.json()["imported_tasks_count"] == 0

    # Disconnect removes Google connection + any imported state while keeping manual block & local task
    assert client.delete("/auth/google-calendar", headers=headers_a).status_code == 200
    blocks_after = client.get("/time-blocks", headers=headers_a).json()
    assert len(blocks_after) == 1
    assert blocks_after[0]["source"] == "manual"
    tasks_after = client.get("/tasks", headers=headers_a).json()
    assert len(tasks_after) == 1
    assert tasks_after[0]["name"] == "Local Task Stays Intact"


class _EasternDSTZone(tzinfo):
    """Self-contained US Eastern tzinfo for deterministic DST transition tests without tzdata."""

    @staticmethod
    def _dst_bounds(year: int) -> tuple[datetime, datetime]:
        mar1 = datetime(year, 3, 1, 2, 0)
        first_sun_mar = mar1 + timedelta(days=(6 - mar1.weekday()) % 7)
        dst_start = first_sun_mar + timedelta(days=7)
        nov1 = datetime(year, 11, 1, 2, 0)
        dst_end = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
        return dst_start, dst_end

    def dst(self, dt: datetime | None) -> timedelta:
        if dt is None:
            return timedelta(0)
        naive = dt.replace(tzinfo=None)
        dst_start, dst_end = self._dst_bounds(naive.year)
        if dst_start <= naive < dst_end:
            return timedelta(hours=1)
        return timedelta(0)

    def utcoffset(self, dt: datetime | None) -> timedelta:
        return timedelta(hours=-5) + self.dst(dt)

    def tzname(self, dt: datetime | None) -> str:
        return "EDT" if self.dst(dt) else "EST"


def test_normalize_events_respects_timezones_and_dst_transitions():
    ny_tz = _EasternDSTZone()

    # Spring forward: 2026-03-08 (-05:00 -> -04:00, 23-hour day)
    spring_now = datetime(2026, 3, 8, 7, 0, tzinfo=ny_tz)
    spring_events = [
        {
            "id": "spring-allday",
            "summary": "Spring Conference",
            "status": "confirmed",
            "start": {"date": "2026-03-08"},
            "end": {"date": "2026-03-09"},
        },
        {
            "id": "spring-timed",
            "summary": "Weekly Meeting",
            "status": "confirmed",
            "start": {"dateTime": "2026-03-09T13:00:00Z"},  # 09:00 EDT (-04:00)
            "end": {"dateTime": "2026-03-09T14:30:00Z"},
        },
    ]
    spring_out = gcal_sync.normalize_calendar_events(spring_events, now_local=spring_now, target_tz=ny_tz)
    assert (spring_out[0]["date_local"], spring_out[0]["start_time_local"], spring_out[0]["end_time_local"]) == (
        "2026-03-08",
        "00:00",
        "24:00",
    )
    assert (spring_out[1]["date_local"], spring_out[1]["start_time_local"], spring_out[1]["end_time_local"]) == (
        "2026-03-09",
        "09:00",
        "10:30",
    )
    assert spring_out[1]["event_type"] == "appointment"

    # Fall back: 2026-11-01 (-04:00 -> -05:00, 25-hour day)
    fall_now = datetime(2026, 11, 1, 7, 0, tzinfo=ny_tz)
    fall_events = [
        {
            "id": "fall-allday",
            "summary": "Fall Holiday",
            "status": "confirmed",
            "start": {"dateTime": "2026-11-01T04:00:00Z"},
            "end": {"dateTime": "2026-11-02T05:00:00Z"},
        },
        {
            "id": "fall-timed",
            "summary": "Architecture Sync",
            "status": "confirmed",
            "start": {"dateTime": "2026-11-02T14:00:00Z"},  # 09:00 EST (-05:00)
            "end": {"dateTime": "2026-11-02T15:00:00Z"},
        },
    ]
    fall_out = gcal_sync.normalize_calendar_events(fall_events, now_local=fall_now, target_tz=ny_tz)
    assert (fall_out[0]["date_local"], fall_out[0]["start_time_local"], fall_out[0]["end_time_local"]) == (
        "2026-11-01",
        "00:00",
        "24:00",
    )
    assert (fall_out[1]["date_local"], fall_out[1]["start_time_local"], fall_out[1]["end_time_local"]) == (
        "2026-11-02",
        "09:00",
        "10:00",
    )


def test_scheduling_reflow_reschedule_and_readonly_google_task_enforcement(sync_client, monkeypatch):
    client, test_db = sync_client
    _uid, headers = _create_connected_user(test_db, "sched_gcal", "sched@example.com")

    # Configure availability 09:00-14:00 on today (08:00 local fixed clock)
    assert client.post(
        "/availability",
        json={"date": FIXED_DATE.isoformat(), "start_time": "09:00", "end_time": "14:00"},
        headers=headers,
    ).status_code == 200

    # Create a local 60m task
    task_res = client.post(
        "/tasks",
        json={"name": "Deep Spec Work", "difficulty": 3, "duration": 60, "importance": 5, "deadline": FIXED_DATE.isoformat()},
        headers=headers,
    )
    assert task_res.status_code == 200
    local_task_id = task_res.json()["task"]["id"]

    # Sync:
    # - Calendar event 09:00-11:00 -> busy block
    # - Fixed-time Google Task 11:00-11:45 -> exact fixed placement & reserved slot
    # - Date-only Google Task due today -> unscheduled with limitation notice
    def sync_handler(method, url, data=None, json_body=None, params=None, headers=None):
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            return _FakeResponse(
                200,
                {
                    "items": [
                        {
                            "id": "ev-standup",
                            "summary": "Team Standup Meeting",
                            "status": "confirmed",
                            "start": {"dateTime": "2026-12-08T09:00:00+05:30"},
                            "end": {"dateTime": "2026-12-08T11:00:00+05:30"},
                        }
                    ]
                },
            )
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(200, {"items": [{"id": "@default", "title": "Default"}]})
        if url == gcal_sync.GOOGLE_TASKS_ENDPOINT_TEMPLATE.format(tasklist_id="%40default"):
            return _FakeResponse(
                200,
                {
                    "items": [
                        {
                            "id": "gtask-fixed",
                            "title": "Payroll Sign-off",
                            "status": "needsAction",
                            "start": {"dateTime": "2026-12-08T11:00:00+05:30"},
                            "end": {"dateTime": "2026-12-08T11:45:00+05:30"},
                        },
                        {
                            "id": "gtask-due-only",
                            "title": "Review Quarterly Docs",
                            "due": "2026-12-08T00:00:00.000Z",
                            "status": "needsAction",
                        },
                    ]
                },
            )
        if url == gcal_oauth.GOOGLE_REVOKE_ENDPOINT:
            return _FakeResponse(200, {})
        raise AssertionError(f"Unexpected call {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(sync_handler))
    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(sync_handler))

    assert client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers).status_code == 200

    # Auto-schedule places fixed Google Task at 11:00-11:45, shifts local task to 11:45-12:45,
    # and assigns EDI fallback slot to date-only Google Task at 12:45-13:15 without overlap!
    sched_res = client.get(f"/schedule?date={FIXED_DATE.isoformat()}", headers=headers)
    assert sched_res.status_code == 200
    sched_json = sched_res.json()
    scheduled_slots = sched_json["schedule"]
    fixed_gtask_slot = next(s for s in scheduled_slots if s["task"] == "Payroll Sign-off")
    local_slot = next(s for s in scheduled_slots if s["task_id"] == local_task_id)
    fallback_gtask_slot = next(s for s in scheduled_slots if s["task"] == "Review Quarterly Docs")
    assert (fixed_gtask_slot["start_time"], fixed_gtask_slot["end_time"]) == ("11:00", "11:45")
    assert fixed_gtask_slot["read_only"] is True
    assert fixed_gtask_slot["placement_source"] == "google_fixed"
    assert fixed_gtask_slot["is_edi_fallback"] is False
    assert (local_slot["start_time"], local_slot["end_time"]) == ("11:45", "12:45")
    assert fallback_gtask_slot["start_time"] >= local_slot["end_time"]
    assert fallback_gtask_slot["end_time"] <= "14:00"
    assert fallback_gtask_slot["duration"] == 30
    assert fallback_gtask_slot["read_only"] is True
    assert fallback_gtask_slot["time_precision"] == "date_only"
    assert fallback_gtask_slot["placement_source"] == "edi_fallback"
    assert fallback_gtask_slot["is_edi_fallback"] is True
    assert "edi-assigned fallback" in fallback_gtask_slot["explanation"].lower()
    assert not [u for u in sched_json["unscheduled_tasks"] if u.get("task") == "Review Quarterly Docs"]

    # Manual reschedule of local task into Google event (09:30) or fixed Google task (11:15) is rejected
    assert client.post(
        f"/tasks/{local_task_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "09:30"},
        headers=headers,
    ).status_code == 400
    assert client.post(
        f"/tasks/{local_task_id}/reschedule",
        json={"date": FIXED_DATE.isoformat(), "start_time": "11:15"},
        headers=headers,
    ).status_code == 400

    # Every mutation on imported Google Task ID fails cleanly with HTTP 403 read-only
    gtask_id = fixed_gtask_slot["task_id"]
    assert gtask_id < 0
    for method_call in (
        lambda: client.put(f"/tasks/{gtask_id}", json={"name": "Hack", "difficulty": 1, "duration": 15, "importance": 1, "deadline": FIXED_DATE.isoformat()}, headers=headers),
        lambda: client.put(f"/tasks/{gtask_id}/series", json={"name": "Hack", "difficulty": 1, "duration": 15, "importance": 1, "deadline": FIXED_DATE.isoformat(), "recurrence": {"frequency": "daily"}}, headers=headers),
        lambda: client.patch(f"/tasks/{gtask_id}/completion", json={"completed": True}, headers=headers),
        lambda: client.delete(f"/tasks/{gtask_id}", headers=headers),
        lambda: client.delete(f"/tasks/{gtask_id}/series", headers=headers),
        lambda: client.post(f"/tasks/{gtask_id}/reschedule", json={"date": FIXED_DATE.isoformat(), "start_time": "12:30"}, headers=headers),
    ):
        resp = method_call()
        assert resp.status_code == 403, f"Expected 403 read-only, got {resp.status_code}: {resp.text}"
        assert "read-only" in resp.text.lower()

    # Disconnect removes Google busy event + both Google tasks and restores Preferred Hours capacity for local task
    assert client.delete("/auth/google-calendar", headers=headers).status_code == 200
    sched_after_disconnect = client.get(f"/schedule?date={FIXED_DATE.isoformat()}", headers=headers).json()
    assert len(sched_after_disconnect["schedule"]) == 1
    restored_local = sched_after_disconnect["schedule"][0]
    assert restored_local["task_id"] == local_task_id
    assert "09:00" <= restored_local["start_time"]
    assert restored_local["end_time"] <= "14:00"
    assert restored_local["outside_preferred_hours"] is False
    assert not any(u.get("source") == "google_tasks" for u in sched_after_disconnect["unscheduled_tasks"])


def test_sync_handles_scope_upgrade_disabled_api_token_refresh_revocation_failure_preservation_and_concurrency(
    sync_client, monkeypatch
):
    client, test_db = sync_client

    # 0. Legacy FreeBusy-only connection triggers scope_upgrade_required & requires_scope_upgrade=True cleanly
    _legacy_uid, legacy_headers = _create_connected_user(
        test_db,
        "legacy_gcal",
        "legacy@example.com",
        scopes=("openid", "https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/calendar.freebusy"),
    )
    legacy_status = client.get("/auth/google-calendar/status", headers=legacy_headers).json()
    assert legacy_status["requires_scope_upgrade"] is True
    assert legacy_status["needs_reauth"] is True
    legacy_sync = client.post("/auth/google-calendar/sync", json={"force": True}, headers=legacy_headers).json()
    assert legacy_sync["synced"] is False
    assert legacy_sync["last_sync_status"] == "error"
    assert "permissions are required" in legacy_sync["last_sync_error"].lower()
    assert db.get_google_calendar_connection(_legacy_uid, db_path=test_db)["last_sync_error_code"] == "scope_upgrade_required"
    assert legacy_sync["requires_scope_upgrade"] is True

    # Full-scope user for resilience tests
    uid, headers = _create_connected_user(test_db, "resilient_gcal", "resilient@example.com")

    # 1. Seed successful snapshot first
    def initial_ok(method, url, data=None, json_body=None, params=None, headers=None):
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            return _FakeResponse(
                200,
                {
                    "items": [
                        {
                            "id": "ev-seed",
                            "summary": "Seeded Block",
                            "status": "confirmed",
                            "start": {"dateTime": "2026-12-08T14:00:00+05:30"},
                            "end": {"dateTime": "2026-12-08T15:00:00+05:30"},
                        }
                    ]
                },
            )
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(200, {"items": []})
        raise AssertionError(f"Unexpected URL {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(initial_ok))
    assert client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers).json()["busy_interval_count"] == 1

    # Duplicate non-forced auto-sync within 30s is coalesced cleanly without calling Google
    monkeypatch.setattr(
        gcal_sync.httpx,
        "Client",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Auto-sync dedupe should have skipped HTTP call")),
    )
    skipped = client.post("/auth/google-calendar/sync", json={"force": False}, headers=headers).json()
    assert skipped["synced"] is False
    assert skipped["skipped"] is True

    # Tasks API not enabled in Cloud project (403 accessNotConfigured) fails gracefully and preserves snapshot
    def tasks_disabled(method, url, data=None, json_body=None, params=None, headers=None):
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            return _FakeResponse(200, {"items": []})
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(
                403,
                {"error": {"code": 403, "errors": [{"reason": "accessNotConfigured", "message": "Tasks API disabled"}]}},
            )
        raise AssertionError(f"Unexpected URL {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(tasks_disabled))
    disabled_res = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers).json()
    assert disabled_res["synced"] is False
    assert disabled_res["last_sync_status"] == "error"
    assert "not enabled" in disabled_res["last_sync_error"].lower()
    assert db.get_google_calendar_connection(uid, db_path=test_db)["last_sync_error_code"] == "tasks_api_disabled"
    assert db.get_google_calendar_busy_intervals(uid, db_path=test_db)[0]["start_time_local"] == "14:00"

    # Forced sync hitting network error preserves previous 14:00-15:00 snapshot cleanly
    def net_fail(method, url, data=None, json_body=None, params=None, headers=None):
        raise httpx.ConnectError("Network down")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(net_fail))
    fail_res = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers).json()
    assert fail_res["synced"] is False
    assert fail_res["last_sync_status"] == "error"
    assert fail_res["busy_interval_count"] == 1
    assert db.get_google_calendar_busy_intervals(uid, db_path=test_db)[0]["start_time_local"] == "14:00"

    # 2. HTTP 401 from Events triggers forced token refresh -> succeeds on retry
    events_attempts = {"count": 0}

    def refresh_then_ok(method, url, data=None, json_body=None, params=None, headers=None):
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            events_attempts["count"] += 1
            if events_attempts["count"] == 1:
                return _FakeResponse(401, {"error": {"code": 401}})
            assert headers.get("Authorization") == "Bearer fresh-token-after-401"
            return _FakeResponse(
                200,
                {
                    "items": [
                        {
                            "id": "ev-after-refresh",
                            "summary": "Refreshed Block",
                            "status": "confirmed",
                            "start": {"dateTime": "2026-12-08T16:00:00+05:30"},
                            "end": {"dateTime": "2026-12-08T17:00:00+05:30"},
                        }
                    ]
                },
            )
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(200, {"items": []})
        if url == gcal_oauth.GOOGLE_TOKEN_ENDPOINT:
            return _FakeResponse(200, {"access_token": "fresh-token-after-401", "expires_in": 3600})
        raise AssertionError(f"Unexpected call {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(refresh_then_ok))
    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(refresh_then_ok))
    ok_after_refresh = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers).json()
    assert ok_after_refresh["synced"] is True
    assert events_attempts["count"] == 2
    assert db.get_google_calendar_busy_intervals(uid, db_path=test_db)[0]["start_time_local"] == "16:00"

    # 3. Concurrent sync requests on same user: non-blocking secondary auto-sync skips while lock held
    entered = threading.Event()
    release = threading.Event()

    def slow_handler(method, url, data=None, json_body=None, params=None, headers=None):
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            entered.set()
            release.wait(timeout=2.0)
            return _FakeResponse(200, {"items": []})
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(200, {"items": []})
        raise AssertionError(f"Unexpected URL {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(slow_handler))
    results = {}

    def worker_force():
        results["force"] = gcal_sync.sync_google_calendar(uid, force=True, db_path=test_db)

    t1 = threading.Thread(target=worker_force)
    t1.start()
    assert entered.wait(timeout=1.5)
    concurrent_auto = gcal_sync.sync_google_calendar(uid, force=False, db_path=test_db)
    assert concurrent_auto["skipped"] is True
    release.set()
    t1.join(timeout=2.0)
    assert results["force"]["synced"] is True

    # 4. Revoked refresh token (invalid_grant) marks needs_reauth = True cleanly
    def revoked_handler(method, url, data=None, json_body=None, params=None, headers=None):
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            return _FakeResponse(401, {})
        if url == gcal_oauth.GOOGLE_TOKEN_ENDPOINT:
            return _FakeResponse(400, {"error": "invalid_grant"})
        raise AssertionError(f"Unexpected call {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(revoked_handler))
    monkeypatch.setattr(gcal_oauth.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(revoked_handler))
    revoked_res = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers).json()
    assert revoked_res["synced"] is False
    assert revoked_res["needs_reauth"] is True


def test_legacy_phase1_schema_migration_route_registration_and_google_404_403_errors(
    tmp_path: Path, monkeypatch
):
    import sqlite3

    legacy_db = tmp_path / "legacy_phase1.db"
    db.init_db(legacy_db)

    # Simulate Phase 1 table layout without Phase 2 sync metadata columns
    conn = sqlite3.connect(legacy_db)
    try:
        with conn:
            conn.execute("DROP TABLE google_calendar_connections")
            conn.execute(
                """
                CREATE TABLE google_calendar_connections (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    google_email TEXT NOT NULL,
                    encrypted_access_token TEXT NOT NULL,
                    encrypted_refresh_token TEXT NOT NULL,
                    token_expires_at TEXT,
                    scopes TEXT NOT NULL,
                    needs_reauth INTEGER NOT NULL DEFAULT 0,
                    connected_at TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )
    finally:
        conn.close()

    monkeypatch.setenv("DAYPLAN_DB_PATH", str(legacy_db))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-value")
    monkeypatch.setenv("GOOGLE_CALENDAR_REDIRECT_URI", "http://localhost:8000/auth/google-calendar/callback")
    monkeypatch.setenv("GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setattr(gcal_oauth, "_ENV_FILE_PATH", tmp_path / "absent.env")
    state_module.set_active_db_path(legacy_db)

    try:
        db.init_db(legacy_db)
        uid, headers = _create_connected_user(
            legacy_db,
            "migrated_user",
            "migrated@example.com",
            scopes=("openid", "https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/calendar.freebusy"),
        )
        client = TestClient(app)

        # Verify backend exposes POST /auth/google-calendar/sync in OpenAPI (never HTTP 404 on valid route)
        openapi_paths = client.get("/openapi.json").json().get("paths", {})
        assert "/auth/google-calendar/sync" in openapi_paths
        assert "post" in openapi_paths["/auth/google-calendar/sync"]

        # Status & sync succeed at HTTP level and report scope upgrade cleanly after Phase 1 -> Expanded migration
        status_json = client.get("/auth/google-calendar/status", headers=headers).json()
        assert status_json["connected"] is True
        assert status_json["requires_scope_upgrade"] is True
        assert status_json["needs_reauth"] is True

        sync_resp = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers)
        assert sync_resp.status_code == 200
        assert sync_resp.json()["synced"] is False
        assert db.get_google_calendar_connection(uid, db_path=legacy_db)["last_sync_error_code"] == "scope_upgrade_required"

        # Upgrade scopes to inspect Google upstream 404 / 403 diagnostics
        uid2, headers2 = _create_connected_user(legacy_db, "api_err_user", "apierr@example.com")

        def events_404_handler(method, url, data=None, json_body=None, params=None, headers=None):
            if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
                return _FakeResponse(404, {"error": {"code": 404, "message": "Not Found"}})
            raise AssertionError(f"Unexpected call {url}")

        monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(events_404_handler))
        ev_404 = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers2)
        assert ev_404.status_code == 200
        assert ev_404.json()["synced"] is False
        assert "http 404" in ev_404.json()["last_sync_error"].lower()
        assert db.get_google_calendar_connection(uid2, db_path=legacy_db)["last_sync_error_code"] == "calendar_not_found"

        def tasklist_404_skips_missing_list(method, url, data=None, json_body=None, params=None, headers=None):
            if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
                return _FakeResponse(200, {"items": []})
            if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
                return _FakeResponse(200, {"items": [{"id": "gone-list"}, {"id": "active-list"}]})
            if url == gcal_sync.GOOGLE_TASKS_ENDPOINT_TEMPLATE.format(tasklist_id="gone-list"):
                return _FakeResponse(404, {"error": {"code": 404}})
            if url == gcal_sync.GOOGLE_TASKS_ENDPOINT_TEMPLATE.format(tasklist_id="active-list"):
                return _FakeResponse(200, {"items": [{"id": "t1", "title": "Valid List Task", "status": "needsAction"}]})
            raise AssertionError(f"Unexpected call {url}")

        monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(tasklist_404_skips_missing_list))
        partial_ok = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers2)
        assert partial_ok.status_code == 200
        assert partial_ok.json()["synced"] is True
        assert partial_ok.json()["imported_tasks_count"] == 1
    finally:
        state_module.set_active_db_path(None)


def test_edi_fallback_schedules_date_only_google_tasks_respects_due_dates_and_recalculates_on_availability_change(
    sync_client, monkeypatch
):
    client, test_db = sync_client
    uid, headers = _create_connected_user(test_db, "fallback_gcal", "fallback@example.com")

    today_str = FIXED_DATE.isoformat()
    tomorrow_str = (FIXED_DATE + timedelta(days=1)).isoformat()
    yesterday_str = (FIXED_DATE - timedelta(days=1)).isoformat()

    # Initial availability: today 10:00-11:30, tomorrow 15:00-17:00
    assert client.post(
        "/availability",
        json={"date": today_str, "start_time": "10:00", "end_time": "11:30"},
        headers=headers,
    ).status_code == 200
    assert client.post(
        "/availability",
        json={"date": tomorrow_str, "start_time": "15:00", "end_time": "17:00"},
        headers=headers,
    ).status_code == 200

    # Manual busy block tomorrow 15:00-16:00
    assert client.post(
        "/time-blocks",
        json={"date": tomorrow_str, "start_time": "15:00", "end_time": "16:00", "type": "busy"},
        headers=headers,
    ).status_code == 200

    # Sync:
    # - Google event today 10:00-11:00
    # - Date-only task 1: due tomorrow (using deadline.date object fallback!) -> fits today 11:00-11:30 initially
    # - Date-only task 2: due yesterday (past due) -> MUST stay unscheduled (missed), never scheduled past due date
    # - Track all Google HTTP methods to ensure NO write calls ever happen
    http_methods = []

    def handler(method, url, data=None, json_body=None, params=None, headers=None):
        http_methods.append((method, url))
        if url == gcal_sync.GOOGLE_EVENTS_ENDPOINT:
            return _FakeResponse(
                200,
                {
                    "items": [
                        {
                            "id": "ev-morning",
                            "summary": "Client Sync",
                            "status": "confirmed",
                            "start": {"dateTime": "2026-12-08T10:00:00+05:30"},
                            "end": {"dateTime": "2026-12-08T11:00:00+05:30"},
                        }
                    ]
                },
            )
        if url == gcal_sync.GOOGLE_TASKLISTS_ENDPOINT:
            return _FakeResponse(200, {"items": [{"id": "primary-list"}]})
        if url == gcal_sync.GOOGLE_TASKS_ENDPOINT_TEMPLATE.format(tasklist_id="primary-list"):
            return _FakeResponse(
                200,
                {
                    "items": [
                        {
                            "id": "gtask-deadline-obj",
                            "title": "Send Budget Sheet",
                            "status": "needsAction",
                            "deadline": {"date": {"year": 2026, "month": 12, "day": 9}},
                        },
                        {
                            "id": "gtask-past-due",
                            "title": "Overdue Filing",
                            "status": "needsAction",
                            "due": f"{yesterday_str}T00:00:00.000Z",
                        },
                    ]
                },
            )
        raise AssertionError(f"Unexpected call: {method} {url}")

    monkeypatch.setattr(gcal_sync.httpx, "Client", lambda *a, **kw: _FakeHttpxClient(handler))
    sync_resp = client.post("/auth/google-calendar/sync", json={"force": True}, headers=headers)
    assert sync_resp.status_code == 200
    assert sync_resp.json()["synced"] is True
    assert all(m == "GET" for m, _u in http_methods)

    # Confirm DB never fabricated Google scheduled_start_time
    stored = {r["google_task_id"]: r for r in db.get_google_imported_tasks(uid, db_path=test_db)}
    assert stored["gtask-deadline-obj"]["due_date"] == tomorrow_str
    assert stored["gtask-deadline-obj"]["scheduled_start_time"] is None
    assert stored["gtask-deadline-obj"]["time_precision"] == "date_only"

    # Initial schedule: Send Budget Sheet -> today 11:00-11:30 (avoiding 10:00-11:00 event); Overdue Filing -> unscheduled
    sched1 = client.get(f"/schedule?date={today_str}", headers=headers).json()
    today_slots = [s for s in sched1["schedule"] if s.get("source") == "google_tasks" and s.get("type") == "task"]
    assert len(today_slots) == 1
    assert today_slots[0]["task"] == "Send Budget Sheet"
    assert (today_slots[0]["start_time"], today_slots[0]["end_time"]) == ("11:00", "11:30")
    assert today_slots[0]["placement_source"] == "edi_fallback"
    assert today_slots[0]["is_edi_fallback"] is True

    unsched1 = [u for u in sched1["unscheduled_tasks"] if u["task"] == "Overdue Filing"]
    assert len(unsched1) == 1
    assert unsched1[0]["deadline_status"] == "missed"

    # Change availability: delete today's 10:00-11:30 window -> Send Budget Sheet recalculates dynamically to tomorrow 16:00-16:30 (avoiding tomorrow 15:00-16:00 manual busy!)
    assert client.delete(
        f"/availability/window?date={today_str}&start_time=10:00&end_time=11:30",
        headers=headers,
    ).status_code == 200

    sched2_tomorrow = client.get(f"/schedule?date={tomorrow_str}", headers=headers).json()
    tmw_slots = [s for s in sched2_tomorrow["schedule"] if s.get("source") == "google_tasks" and s.get("type") == "task"]
    assert len(tmw_slots) == 1
    assert tmw_slots[0]["task"] == "Send Budget Sheet"
    assert (tmw_slots[0]["date"], tmw_slots[0]["start_time"], tmw_slots[0]["end_time"]) == (tomorrow_str, "16:00", "16:30")
    assert tmw_slots[0]["placement_source"] == "edi_fallback"

    # Remove tomorrow's Preferred Hours -> M12 still schedules inside flexible waking day before due date!
    assert client.delete(
        f"/availability/window?date={tomorrow_str}&start_time=15:00&end_time=17:00",
        headers=headers,
    ).status_code == 200
    sched3 = client.get(f"/schedule?date={today_str}", headers=headers).json()
    flex_slots = [
        item for day in sched3["days"] for item in day["schedule"]
        if item.get("task") == "Send Budget Sheet" and item.get("type") == "task"
    ]
    assert len(flex_slots) == 1
    assert flex_slots[0]["date"] in {today_str, tomorrow_str}
    assert flex_slots[0]["placement_source"] == "edi_fallback"

    # Block remaining waking hours on today and tomorrow -> genuinely no capacity before due date -> moves to unscheduled_tasks!
    db.add_time_block(
        TimeBlock(date=FIXED_DATE, start_time="06:00", end_time="22:00", type="busy"),
        user_id=uid,
        db_path=test_db,
    )
    db.add_time_block(
        TimeBlock(date=FIXED_DATE + timedelta(days=1), start_time="06:00", end_time="22:00", type="busy"),
        user_id=uid,
        db_path=test_db,
    )
    sched4 = client.get(f"/schedule?date={today_str}", headers=headers).json()
    assert not any(
        item.get("task") == "Send Budget Sheet" and item.get("type") == "task"
        for day in sched4["days"] for item in day["schedule"]
    )
    assert any(u["task"] == "Send Budget Sheet" and u["source"] == "google_tasks" for u in sched4["unscheduled_tasks"])
