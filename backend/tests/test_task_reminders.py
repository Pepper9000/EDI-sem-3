from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from services import reminders


def test_reminder_delivery_uses_local_timezone_and_claims_idempotency(monkeypatch):
    state = SimpleNamespace(user_id=7, db_path=None)
    schedule = {
        "days": [{
            "date": "2026-12-10",
            "schedule": [{
                "type": "task", "task_id": 41, "task": "Review notes",
                "start_time": "14:00", "completed": False,
            }],
        }],
    }
    monkeypatch.setattr(reminders, "generate_schedule_payload", lambda user_state: schedule)
    claims = set()

    def claim(user_id, task_id, scheduled_date, start_time, lead_hours, db_path=None):
        key = user_id, task_id, scheduled_date, start_time, lead_hours
        if key in claims:
            return False
        claims.add(key)
        return True

    finished = []
    monkeypatch.setattr(reminders.db, "claim_task_reminder", claim)
    monkeypatch.setattr(reminders.db, "finish_task_reminder", lambda *args, **kwargs: finished.append(args))
    sent = []
    mailer = lambda recipient, subject, body: sent.append((recipient, subject, body))
    now = datetime(2026, 12, 10, 7, 30, tzinfo=timezone.utc)  # 13:00 in Asia/Kolkata

    test_zone = timezone(timedelta(hours=5, minutes=30))
    first_count = reminders.deliver_due_for_state(state, "student@example.test", test_zone, now, mailer)
    second_count = reminders.deliver_due_for_state(state, "student@example.test", test_zone, now, mailer)

    assert first_count == 1
    assert second_count == 0
    assert len(sent) == 1
    assert "1 hour" in sent[0][1]
    assert "UTC+05:30" in sent[0][2]
    assert finished[0][-1] is True


def test_invalid_timezone_is_rejected_by_settings_model():
    from models.schemas import SettingsUpdate

    try:
        SettingsUpdate(timezone="Not/A_Real_Zone")
    except ValueError as error:
        assert "IANA" in str(error)
    else:
        raise AssertionError("invalid timezone should be rejected")
