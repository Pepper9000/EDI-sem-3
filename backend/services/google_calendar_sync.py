"""Google Calendar & Tasks read-only synchronization (Calendar Events v3 + Tasks v1)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone, tzinfo
import logging
from pathlib import Path
import threading
from typing import Any
from urllib.parse import quote

import httpx

from services import db
from services import google_calendar_oauth as gcal_oauth

logger = logging.getLogger(__name__)

GOOGLE_FREEBUSY_ENDPOINT = "https://www.googleapis.com/calendar/v3/freeBusy"
GOOGLE_EVENTS_ENDPOINT = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GOOGLE_TASKLISTS_ENDPOINT = "https://tasks.googleapis.com/tasks/v1/users/@me/lists"
GOOGLE_TASKS_ENDPOINT_TEMPLATE = "https://tasks.googleapis.com/tasks/v1/lists/{tasklist_id}/tasks"

SYNC_HORIZON_DAYS = 30
AUTO_SYNC_DEDUPE_SECONDS = 30
HTTP_TIMEOUT_SECONDS = 15.0

_REGISTRY_LOCK = threading.Lock()
_USER_SYNC_LOCKS: dict[int, threading.Lock] = {}


def _get_user_sync_lock(user_id: int) -> threading.Lock:
    with _REGISTRY_LOCK:
        lock = _USER_SYNC_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _USER_SYNC_LOCKS[user_id] = lock
        return lock


def _local_now_aware() -> datetime:
    return datetime.now().astimezone()


def _parse_rfc3339(value: str) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _format_minutes(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h:02d}:{m:02d}"


def _slice_aware_interval_to_local_days(
    start_dt: datetime,
    end_dt: datetime,
    *,
    window_start: datetime,
    window_end: datetime,
    local_tz: tzinfo,
) -> list[tuple[date, int, int, str, str]]:
    """Convert an aware [start_dt, end_dt) interval into local day (date, start_min, end_min, start_utc, end_utc) slices."""
    local_start = start_dt.astimezone(local_tz)
    local_end = end_dt.astimezone(local_tz)
    clipped_start = max(local_start, window_start)
    clipped_end = min(local_end, window_end)
    if clipped_start >= clipped_end:
        return []

    end_date_exclusive = window_end.date()
    cur_date = clipped_start.date()
    last_date = min((clipped_end - timedelta(microseconds=1)).date(), end_date_exclusive - timedelta(days=1))
    slices: list[tuple[date, int, int, str, str]] = []

    while cur_date <= last_date:
        day_start = datetime.combine(cur_date, time(0, 0), tzinfo=local_tz)
        next_day_start = datetime.combine(cur_date + timedelta(days=1), time(0, 0), tzinfo=local_tz)
        seg_start = max(clipped_start, day_start)
        seg_end = min(clipped_end, next_day_start)

        if seg_start < seg_end:
            start_min = seg_start.hour * 60 + seg_start.minute
            if seg_end >= next_day_start:
                end_min = 1440
            else:
                end_min = seg_end.hour * 60 + seg_end.minute
                if seg_end.second > 0 or seg_end.microsecond > 0:
                    end_min = min(1440, end_min + 1)
            # Guard DST fall-back fold so ambiguous local clock ordering keeps busy coverage
            if end_min <= start_min or seg_start.fold != seg_end.fold:
                start_min = min(start_min, end_min)
                end_min = max(end_min, start_min + 1)
                if seg_start.fold != seg_end.fold:
                    end_min = min(1440, max(end_min, 120))
            if end_min > start_min:
                day_dt_start = datetime.combine(cur_date, time(0, 0), tzinfo=local_tz) + timedelta(minutes=start_min)
                if end_min == 1440:
                    day_dt_end = next_day_start
                else:
                    day_dt_end = datetime.combine(cur_date, time(0, 0), tzinfo=local_tz) + timedelta(minutes=end_min)
                slices.append(
                    (
                        cur_date,
                        start_min,
                        end_min,
                        day_dt_start.astimezone(timezone.utc).isoformat(),
                        day_dt_end.astimezone(timezone.utc).isoformat(),
                    )
                )

        cur_date += timedelta(days=1)

    return slices


def normalize_freebusy_intervals(
    busy_items: list[dict[str, Any]],
    now_local: datetime | None = None,
    target_tz: tzinfo | None = None,
    horizon_days: int = SYNC_HORIZON_DAYS,
) -> list[dict[str, Any]]:
    """Clip anonymous FreeBusy intervals to the local window, slice by day, and merge overlaps."""
    ref_now = now_local or _local_now_aware()
    local_tz = target_tz or ref_now.tzinfo or timezone.utc
    ref_now = ref_now.replace(tzinfo=local_tz) if ref_now.tzinfo is None else ref_now.astimezone(local_tz)

    start_date = ref_now.date()
    window_start = datetime.combine(start_date, time(0, 0), tzinfo=local_tz)
    window_end = datetime.combine(start_date + timedelta(days=horizon_days), time(0, 0), tzinfo=local_tz)

    slices_by_date: dict[date, list[tuple[int, int]]] = defaultdict(list)
    for item in busy_items or []:
        start_dt = _parse_rfc3339(item.get("start", ""))
        end_dt = _parse_rfc3339(item.get("end", ""))
        if not start_dt or not end_dt or start_dt >= end_dt:
            continue
        for d, s_min, e_min, _su, _eu in _slice_aware_interval_to_local_days(
            start_dt, end_dt, window_start=window_start, window_end=window_end, local_tz=local_tz
        ):
            slices_by_date[d].append((s_min, e_min))

    normalized: list[dict[str, Any]] = []
    for d in sorted(slices_by_date):
        merged: list[tuple[int, int]] = []
        for s_min, e_min in sorted(slices_by_date[d]):
            if merged and s_min <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e_min))
            else:
                merged.append((s_min, e_min))

        for s_min, e_min in merged:
            day_dt_start = datetime.combine(d, time(0, 0), tzinfo=local_tz) + timedelta(minutes=s_min)
            day_dt_end = (
                datetime.combine(d + timedelta(days=1), time(0, 0), tzinfo=local_tz)
                if e_min == 1440
                else datetime.combine(d, time(0, 0), tzinfo=local_tz) + timedelta(minutes=e_min)
            )
            normalized.append(
                {
                    "google_event_id": None,
                    "title": "Google Calendar Busy",
                    "event_type": "busy",
                    "date_local": d.isoformat(),
                    "start_time_local": _format_minutes(s_min),
                    "end_time_local": "24:00" if e_min == 1440 else _format_minutes(e_min),
                    "start_utc": day_dt_start.astimezone(timezone.utc).isoformat(),
                    "end_utc": day_dt_end.astimezone(timezone.utc).isoformat(),
                }
            )
    return normalized


def _classify_event_type(item: dict[str, Any]) -> str:
    ev_type = str(item.get("eventType") or "default").strip()
    if ev_type == "outOfOffice":
        return "out_of_office"
    if ev_type == "focusTime":
        return "focus_time"
    if ev_type == "fromGmail":
        return "from_gmail"
    summary_lower = str(item.get("summary") or "").lower()
    if "appointment" in summary_lower or "meeting" in summary_lower:
        return "appointment"
    return "event"


def normalize_calendar_events(
    event_items: list[dict[str, Any]],
    now_local: datetime | None = None,
    target_tz: tzinfo | None = None,
    horizon_days: int = SYNC_HORIZON_DAYS,
) -> list[dict[str, Any]]:
    """Normalize Google Calendar Events API v3 items into read-only local busy block slices."""
    ref_now = now_local or _local_now_aware()
    local_tz = target_tz or ref_now.tzinfo or timezone.utc
    ref_now = ref_now.replace(tzinfo=local_tz) if ref_now.tzinfo is None else ref_now.astimezone(local_tz)

    start_date = ref_now.date()
    window_start = datetime.combine(start_date, time(0, 0), tzinfo=local_tz)
    window_end = datetime.combine(start_date + timedelta(days=horizon_days), time(0, 0), tzinfo=local_tz)

    normalized: list[dict[str, Any]] = []
    seen_keys: set[tuple[str | None, str, str, str]] = set()

    for item in event_items or []:
        if str(item.get("status") or "").lower() == "cancelled":
            continue
        if str(item.get("transparency") or "opaque").lower() == "transparent":
            continue
        if str(item.get("eventType") or "") == "workingLocation":
            continue

        start_obj = item.get("start") or {}
        end_obj = item.get("end") or {}
        start_dt: datetime | None = None
        end_dt: datetime | None = None

        if start_obj.get("dateTime") and end_obj.get("dateTime"):
            start_dt = _parse_rfc3339(str(start_obj["dateTime"]))
            end_dt = _parse_rfc3339(str(end_obj["dateTime"]))
        elif start_obj.get("date") and end_obj.get("date"):
            try:
                s_d = date.fromisoformat(str(start_obj["date"]))
                e_d = date.fromisoformat(str(end_obj["date"]))
                start_dt = datetime.combine(s_d, time(0, 0), tzinfo=local_tz)
                end_dt = datetime.combine(e_d, time(0, 0), tzinfo=local_tz)
            except ValueError:
                continue

        if not start_dt or not end_dt or start_dt >= end_dt:
            continue

        ev_id = str(item.get("id") or "") or None
        raw_title = str(item.get("summary") or "").strip()
        title = (raw_title[:120] if raw_title else "Google Calendar Event")
        event_type = _classify_event_type(item)

        for d, s_min, e_min, start_utc, end_utc in _slice_aware_interval_to_local_days(
            start_dt, end_dt, window_start=window_start, window_end=window_end, local_tz=local_tz
        ):
            start_str = _format_minutes(s_min)
            end_str = "24:00" if e_min == 1440 else _format_minutes(e_min)
            dedupe_key = (ev_id, d.isoformat(), start_str, end_str)
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)
            normalized.append(
                {
                    "google_event_id": ev_id,
                    "title": title,
                    "event_type": event_type,
                    "date_local": d.isoformat(),
                    "start_time_local": start_str,
                    "end_time_local": end_str,
                    "start_utc": start_utc,
                    "end_utc": end_utc,
                }
            )

    normalized.sort(key=lambda row: (row["date_local"], row["start_time_local"], row["google_event_id"] or ""))
    return normalized


def normalize_google_tasks(
    task_items: list[tuple[str, dict[str, Any]]],
    *,
    now_local: datetime | None = None,
    target_tz: tzinfo | None = None,
) -> list[dict[str, Any]]:
    """Normalize Google Tasks API v1 items cleanly without fabricating time-of-day from date-only due values."""
    ref_now = now_local or _local_now_aware()
    local_tz = target_tz or ref_now.tzinfo or timezone.utc
    normalized: list[dict[str, Any]] = []
    seen_ids: set[tuple[str, str]] = set()

    for list_id, item in task_items or []:
        if item.get("deleted"):
            continue
        raw_id = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        if not raw_id or not title:
            continue

        clean_list_id = str(list_id or "@default").strip() or "@default"
        key = (clean_list_id, raw_id)
        if key in seen_ids:
            continue
        seen_ids.add(key)

        due_raw = item.get("due")
        due_date: str | None = None
        if isinstance(due_raw, str) and len(due_raw.strip()) >= 10:
            candidate_date = due_raw.strip()[:10]
            try:
                date.fromisoformat(candidate_date)
                due_date = candidate_date
            except ValueError:
                due_date = None
        if due_date is None and isinstance(item.get("deadline"), dict):
            dl_date = item["deadline"].get("date")
            if isinstance(dl_date, dict):
                try:
                    due_date = date(
                        int(dl_date["year"]),
                        int(dl_date["month"]),
                        int(dl_date["day"]),
                    ).isoformat()
                except (KeyError, TypeError, ValueError):
                    due_date = None

        # Only populate fixed start/end time if a supported API payload explicitly supplies exact start/end dateTimes.
        # Standard Google Tasks API v1 `due` discards time-of-day (midnight UTC) and stays date-only.
        scheduled_date: str | None = None
        scheduled_start_time: str | None = None
        scheduled_end_time: str | None = None
        time_precision = "date_only" if due_date else "none"

        start_obj = item.get("start") if isinstance(item.get("start"), dict) else None
        end_obj = item.get("end") if isinstance(item.get("end"), dict) else None
        if start_obj and end_obj and start_obj.get("dateTime") and end_obj.get("dateTime"):
            s_dt = _parse_rfc3339(str(start_obj["dateTime"]))
            e_dt = _parse_rfc3339(str(end_obj["dateTime"]))
            if s_dt and e_dt and e_dt > s_dt:
                s_local = s_dt.astimezone(local_tz)
                e_local = e_dt.astimezone(local_tz)
                if s_local.date() == e_local.date():
                    s_min = s_local.hour * 60 + s_local.minute
                    e_min = e_local.hour * 60 + e_local.minute
                    if e_min > s_min:
                        scheduled_date = s_local.date().isoformat()
                        scheduled_start_time = _format_minutes(s_min)
                        scheduled_end_time = _format_minutes(e_min)
                        time_precision = "fixed_time"

        is_completed = str(item.get("status") or "").strip().lower() == "completed"
        completed_at_raw = item.get("completed")
        completed_at: str | None = None
        if is_completed:
            completed_at = str(completed_at_raw).strip() if completed_at_raw else datetime.now(timezone.utc).isoformat()

        raw_notes = item.get("notes")
        clean_notes = str(raw_notes).strip()[:500] if isinstance(raw_notes, str) and raw_notes.strip() else None

        normalized.append(
            {
                "google_tasklist_id": clean_list_id,
                "google_task_id": raw_id,
                "title": title[:200],
                "notes": clean_notes,
                "due_date": due_date,
                "completed": is_completed,
                "completed_at": completed_at,
                "scheduled_date": scheduled_date,
                "scheduled_start_time": scheduled_start_time,
                "scheduled_end_time": scheduled_end_time,
                "time_precision": time_precision,
                "updated_at_google": str(item.get("updated") or "") or None,
            }
        )

    return normalized


def _extract_google_api_error_reason(response: httpx.Response) -> str:
    try:
        payload = response.json()
        err = payload.get("error") or {}
        if isinstance(err, dict):
            errors_list = err.get("errors") or []
            if errors_list and isinstance(errors_list[0], dict):
                return str(errors_list[0].get("reason") or "")
            return str(err.get("status") or "")
    except Exception:
        pass
    return ""


def _fetch_primary_calendar_events(
    access_token: str,
    window_start: datetime,
    window_end: datetime,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page_token: str | None = None

    while True:
        params: dict[str, Any] = {
            "timeMin": window_start.astimezone(timezone.utc).isoformat(),
            "timeMax": window_end.astimezone(timezone.utc).isoformat(),
            "singleEvents": "true",
            "showDeleted": "false",
            "maxResults": "2500",
            "fields": "nextPageToken,items(id,recurringEventId,summary,status,transparency,eventType,start,end)",
        }
        if page_token:
            params["pageToken"] = page_token

        try:
            with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
                response = client.get(
                    GOOGLE_EVENTS_ENDPOINT,
                    params=params,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
        except httpx.HTTPError as exc:
            logger.warning("Network failure querying Google Calendar Events API.")
            raise gcal_oauth.GoogleCalendarError(
                "network_error",
                "Could not reach Google Calendar Events service. Preserved last synced schedule.",
                status_code=502,
            ) from exc

        if response.status_code == 401:
            raise gcal_oauth.GoogleCalendarError("unauthorized", "Google access token expired.", status_code=401)

        if response.status_code == 403:
            reason = _extract_google_api_error_reason(response)
            if reason in ("accessNotConfigured", "SERVICE_DISABLED"):
                raise gcal_oauth.GoogleCalendarError(
                    "calendar_api_disabled",
                    "Google Calendar API is not enabled in Google Cloud Console (enable calendar-json.googleapis.com).",
                    status_code=503,
                )
            if reason in ("insufficientPermissions", "PERMISSION_DENIED"):
                raise gcal_oauth.GoogleCalendarError(
                    "insufficient_scope",
                    "Additional read-only Google Calendar Events permission is required. Reconnect Google Calendar.",
                    status_code=403,
                )
            raise gcal_oauth.GoogleCalendarError(
                "events_forbidden",
                "Google Calendar Events access was denied.",
                status_code=403,
            )

        if response.status_code == 404:
            logger.warning("Google Calendar Events API returned HTTP 404 for primary calendar.")
            raise gcal_oauth.GoogleCalendarError(
                "calendar_not_found",
                "Primary Google Calendar could not be found (HTTP 404 from Google Calendar API).",
                status_code=502,
            )

        if response.status_code != 200:
            reason = _extract_google_api_error_reason(response)
            logger.warning("Google Calendar Events API returned HTTP %s (%s).", response.status_code, reason or "unknown")
            raise gcal_oauth.GoogleCalendarError(
                "events_api_error",
                "Google Calendar Events request failed. Preserved last synced schedule.",
                status_code=502,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise gcal_oauth.GoogleCalendarError(
                "events_api_error",
                "Invalid response from Google Calendar Events API.",
                status_code=502,
            ) from exc

        items.extend(payload.get("items") or [])
        page_token = payload.get("nextPageToken")
        if not page_token:
            break

    return items


def _fetch_google_tasks(access_token: str) -> list[tuple[str, dict[str, Any]]]:
    tasklist_ids: list[str] = []
    list_page_token: str | None = None

    while True:
        params: dict[str, Any] = {"maxResults": "100"}
        if list_page_token:
            params["pageToken"] = list_page_token
        try:
            with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
                response = client.get(
                    GOOGLE_TASKLISTS_ENDPOINT,
                    params=params,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
        except httpx.HTTPError as exc:
            logger.warning("Network failure querying Google Tasks lists API.")
            raise gcal_oauth.GoogleCalendarError(
                "network_error",
                "Could not reach Google Tasks service. Preserved last synced tasks.",
                status_code=502,
            ) from exc

        if response.status_code == 401:
            raise gcal_oauth.GoogleCalendarError("unauthorized", "Google access token expired.", status_code=401)

        if response.status_code == 403:
            reason = _extract_google_api_error_reason(response)
            if reason in ("accessNotConfigured", "SERVICE_DISABLED"):
                raise gcal_oauth.GoogleCalendarError(
                    "tasks_api_disabled",
                    "Google Tasks API is not enabled in Google Cloud Console (enable tasks.googleapis.com).",
                    status_code=503,
                )
            if reason in ("insufficientPermissions", "PERMISSION_DENIED"):
                raise gcal_oauth.GoogleCalendarError(
                    "insufficient_scope",
                    "Additional read-only Google Tasks permission is required. Reconnect Google Calendar.",
                    status_code=403,
                )
            raise gcal_oauth.GoogleCalendarError(
                "tasks_forbidden",
                "Google Tasks access was denied.",
                status_code=403,
            )

        if response.status_code == 404:
            logger.warning("Google Tasks lists API returned HTTP 404.")
            raise gcal_oauth.GoogleCalendarError(
                "tasks_not_found",
                "Google Tasks lists endpoint returned HTTP 404.",
                status_code=502,
            )

        if response.status_code != 200:
            reason = _extract_google_api_error_reason(response)
            logger.warning("Google Tasks lists API returned HTTP %s (%s).", response.status_code, reason or "unknown")
            raise gcal_oauth.GoogleCalendarError(
                "tasks_api_error",
                "Google Tasks request failed. Preserved last synced tasks.",
                status_code=502,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise gcal_oauth.GoogleCalendarError(
                "tasks_api_error",
                "Invalid response from Google Tasks API.",
                status_code=502,
            ) from exc

        for tl in payload.get("items") or []:
            tl_id = str(tl.get("id") or "").strip()
            if tl_id:
                tasklist_ids.append(tl_id)

        list_page_token = payload.get("nextPageToken")
        if not list_page_token:
            break

    all_tasks: list[tuple[str, dict[str, Any]]] = []
    for tl_id in tasklist_ids:
        task_page_token: str | None = None
        while True:
            t_params: dict[str, Any] = {
                "showCompleted": "true",
                "showHidden": "true",
                "showDeleted": "false",
                "maxResults": "100",
            }
            if task_page_token:
                t_params["pageToken"] = task_page_token

            url = GOOGLE_TASKS_ENDPOINT_TEMPLATE.format(tasklist_id=quote(tl_id, safe=""))
            try:
                with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
                    t_resp = client.get(
                        url,
                        params=t_params,
                        headers={"Authorization": f"Bearer {access_token}"},
                    )
            except httpx.HTTPError as exc:
                raise gcal_oauth.GoogleCalendarError(
                    "network_error",
                    "Could not reach Google Tasks service. Preserved last synced tasks.",
                    status_code=502,
                ) from exc

            if t_resp.status_code == 401:
                raise gcal_oauth.GoogleCalendarError("unauthorized", "Google access token expired.", status_code=401)
            if t_resp.status_code == 403:
                reason = _extract_google_api_error_reason(t_resp)
                if reason in ("accessNotConfigured", "SERVICE_DISABLED"):
                    raise gcal_oauth.GoogleCalendarError(
                        "tasks_api_disabled",
                        "Google Tasks API is not enabled in Google Cloud Console (enable tasks.googleapis.com).",
                        status_code=503,
                    )
                if reason in ("insufficientPermissions", "PERMISSION_DENIED"):
                    raise gcal_oauth.GoogleCalendarError(
                        "insufficient_scope",
                        "Additional read-only Google Tasks permission is required. Reconnect Google Calendar.",
                        status_code=403,
                    )
                raise gcal_oauth.GoogleCalendarError(
                    "tasks_forbidden",
                    "Google Tasks access was denied.",
                    status_code=403,
                )
            if t_resp.status_code == 404:
                logger.warning("Google Tasks list %s returned HTTP 404; skipping missing list.", tl_id)
                break
            if t_resp.status_code != 200:
                reason = _extract_google_api_error_reason(t_resp)
                logger.warning("Google Tasks items API returned HTTP %s (%s).", t_resp.status_code, reason or "unknown")
                raise gcal_oauth.GoogleCalendarError(
                    "tasks_api_error",
                    "Google Tasks request failed. Preserved last synced tasks.",
                    status_code=502,
                )

            t_payload = t_resp.json()
            for item in t_payload.get("items") or []:
                all_tasks.append((tl_id, item))

            task_page_token = t_payload.get("nextPageToken")
            if not task_page_token:
                break

    return all_tasks


def sync_google_calendar(
    user_id: int,
    *,
    force: bool = True,
    db_path: Path | str | None = None,
    now_local: datetime | None = None,
) -> dict[str, Any]:
    """Synchronize 30-day primary Google Calendar events/appointments + Google Tasks read-only."""
    lock = _get_user_sync_lock(user_id)
    if not lock.acquire(blocking=force):
        status = gcal_oauth.get_google_calendar_status(user_id, db_path=db_path)
        return {
            **status,
            "synced": False,
            "skipped": True,
            "synced_intervals_count": status.get("busy_interval_count", 0),
            "synced_tasks_count": status.get("imported_tasks_count", 0),
        }

    try:
        conn = db.get_google_calendar_connection(user_id, db_path=db_path)
        if not conn:
            raise gcal_oauth.GoogleCalendarError(
                "not_connected",
                "Google Calendar is not connected.",
                status_code=404,
            )

        now_utc = datetime.now(timezone.utc)
        scopes = [s for s in str(conn.get("scopes") or "").split() if s]
        if not gcal_oauth.has_required_sync_scopes(scopes):
            db.record_google_calendar_sync_error(
                user_id=user_id,
                error_code="scope_upgrade_required",
                error_message="Additional read-only Google Calendar Events & Tasks permissions are required. Reconnect Google Calendar.",
                now_iso=now_utc.isoformat(),
                needs_reauth=True,
                db_path=db_path,
            )
            status = gcal_oauth.get_google_calendar_status(user_id, db_path=db_path)
            return {
                **status,
                "synced": False,
                "skipped": False,
                "synced_intervals_count": status.get("busy_interval_count", 0),
                "synced_tasks_count": status.get("imported_tasks_count", 0),
            }

        if not force and conn.get("last_synced_at") and conn.get("last_sync_status") == "ok":
            try:
                last_dt = datetime.fromisoformat(conn["last_synced_at"])
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                if (now_utc - last_dt).total_seconds() < AUTO_SYNC_DEDUPE_SECONDS:
                    status = gcal_oauth.get_google_calendar_status(user_id, db_path=db_path)
                    return {
                        **status,
                        "synced": False,
                        "skipped": True,
                        "synced_intervals_count": status.get("busy_interval_count", 0),
                        "synced_tasks_count": status.get("imported_tasks_count", 0),
                    }
            except ValueError:
                pass

        ref_now = now_local or _local_now_aware()
        local_tz = ref_now.tzinfo or timezone.utc
        start_date = ref_now.date()
        window_start = datetime.combine(start_date, time(0, 0), tzinfo=local_tz)
        window_end = datetime.combine(start_date + timedelta(days=SYNC_HORIZON_DAYS), time(0, 0), tzinfo=local_tz)

        def run_google_fetches(token: str) -> tuple[list[dict[str, Any]], list[tuple[str, dict[str, Any]]]]:
            ev_items = _fetch_primary_calendar_events(token, window_start, window_end)
            tk_items = _fetch_google_tasks(token)
            return ev_items, tk_items

        try:
            access_token = gcal_oauth.refresh_google_access_token(user_id, db_path=db_path)
            try:
                raw_events, raw_tasks = run_google_fetches(access_token)
            except gcal_oauth.GoogleCalendarError as exc:
                if exc.reason == "unauthorized":
                    access_token = gcal_oauth.refresh_google_access_token(
                        user_id, db_path=db_path, force_refresh=True
                    )
                    raw_events, raw_tasks = run_google_fetches(access_token)
                else:
                    raise
        except gcal_oauth.GoogleCalendarError as exc:
            needs_reauth = (
                True
                if exc.reason in ("token_revoked", "unauthorized", "token_decrypt_failed", "insufficient_scope")
                else None
            )
            db.record_google_calendar_sync_error(
                user_id=user_id,
                error_code=exc.reason,
                error_message=exc.message,
                now_iso=now_utc.isoformat(),
                needs_reauth=needs_reauth,
                db_path=db_path,
            )
            status = gcal_oauth.get_google_calendar_status(user_id, db_path=db_path)
            return {
                **status,
                "synced": False,
                "skipped": False,
                "synced_intervals_count": status.get("busy_interval_count", 0),
                "synced_tasks_count": status.get("imported_tasks_count", 0),
            }

        normalized_intervals = normalize_calendar_events(
            raw_events, now_local=ref_now, target_tz=local_tz, horizon_days=SYNC_HORIZON_DAYS
        )
        normalized_tasks = normalize_google_tasks(raw_tasks, now_local=ref_now, target_tz=local_tz)
        synced_at_iso = datetime.now(timezone.utc).isoformat()
        busy_count, tasks_count = db.save_google_sync_snapshot(
            user_id=user_id,
            busy_intervals=normalized_intervals,
            tasks=normalized_tasks,
            synced_at_iso=synced_at_iso,
            db_path=db_path,
        )
        status = gcal_oauth.get_google_calendar_status(user_id, db_path=db_path)
        return {
            **status,
            "synced": True,
            "skipped": False,
            "synced_intervals_count": busy_count,
            "synced_tasks_count": tasks_count,
        }
    finally:
        lock.release()
