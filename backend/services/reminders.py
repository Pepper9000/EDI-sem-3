"""Optional SMTP task reminders backed by an idempotent SQLite delivery ledger."""

import logging
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from services import db
from services.scheduler import generate_schedule_payload
from services.state import UserState

logger = logging.getLogger(__name__)


def send_smtp_email(recipient: str, subject: str, body: str) -> None:
    host = os.getenv("TASK_REMINDER_SMTP_HOST", "").strip()
    sender = os.getenv("TASK_REMINDER_FROM", "").strip()
    if not host or not sender:
        raise RuntimeError("TASK_REMINDER_SMTP_HOST and TASK_REMINDER_FROM are required")
    port = int(os.getenv("TASK_REMINDER_SMTP_PORT", "587"))
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(host, port, timeout=15) as client:
        client.starttls(context=ssl.create_default_context())
        username = os.getenv("TASK_REMINDER_SMTP_USER", "")
        password = os.getenv("TASK_REMINDER_SMTP_PASSWORD", "")
        if username:
            client.login(username, password)
        client.send_message(message)


def deliver_due_for_state(
    user_state: UserState,
    recipient: str,
    tz: ZoneInfo,
    now_utc: datetime,
    mailer=send_smtp_email,
) -> int:
    if now_utc.tzinfo is None:
        raise ValueError("now_utc must be timezone-aware")
    local_now = now_utc.astimezone(tz)
    schedule = generate_schedule_payload(user_state=user_state)
    sent_or_attempted = 0
    for day in schedule.get("days", []):
        for entry in day.get("schedule", []):
            if entry.get("type") != "task" or entry.get("completed") or entry.get("task_id") is None:
                continue
            try:
                start = datetime.strptime(f"{day['date']} {entry['start_time']}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
            except (KeyError, ValueError):
                continue
            seconds_until = (start - local_now).total_seconds()
            for lead_hours in (3, 1):
                remaining = lead_hours * 3600 - seconds_until
                if remaining < 0 or remaining > 120:
                    continue
                date_key, start_key = day["date"], entry["start_time"]
                if not db.claim_task_reminder(user_state.user_id, entry["task_id"], date_key, start_key, lead_hours, db_path=user_state.db_path):
                    continue
                attempted = True
                try:
                    title = entry.get("original_task_name") or entry.get("task") or "Scheduled task"
                    when = start.strftime("%A, %B %d at %I:%M %p").replace(" 0", " ")
                    zone_label = getattr(tz, "key", str(tz))
                    mailer(recipient, f"Reminder: {title} in {lead_hours} hour{'s' if lead_hours != 1 else ''}",
                           f"{title} is scheduled for {when} ({zone_label}).")
                except Exception:
                    attempted = False
                    logger.exception("Task reminder delivery failed for user %s task %s", user_state.user_id, entry["task_id"])
                db.finish_task_reminder(user_state.user_id, entry["task_id"], date_key, start_key, lead_hours, attempted, db_path=user_state.db_path)
                sent_or_attempted += 1
    return sent_or_attempted


def process_due_reminders(now_utc: datetime | None = None, mailer=send_smtp_email) -> int:
    """Poll configured users; delivery records make repeated polls idempotent."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now_utc must be timezone-aware")
    processed = 0
    for user in db.list_email_reminder_users():
        try:
            state = UserState.load(user["id"])
            processed += deliver_due_for_state(state, user["email"], ZoneInfo(user["timezone"]), now, mailer)
        except Exception:
            logger.exception("Could not process task reminders for user %s", user["id"])
    return processed
