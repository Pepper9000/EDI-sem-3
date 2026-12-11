"""Google Calendar OAuth 2.0 routes (Phase 1: authorization, callback, status, disconnect)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from services import db
from services import google_calendar_oauth as gcal_oauth
from services import google_calendar_sync as gcal_sync
from services.state import get_active_db_path, get_current_user

router = APIRouter(prefix="/auth/google-calendar", tags=["google-calendar"])


class GoogleCalendarAuthorizeRequest(BaseModel):
    return_origin: str | None = Field(default=None, max_length=200)


class GoogleCalendarAuthorizeResponse(BaseModel):
    authorization_url: str


class GoogleCalendarSyncRequest(BaseModel):
    force: bool = True


class GoogleCalendarStatusResponse(BaseModel):
    configured: bool
    connected: bool
    google_email: str | None = None
    scopes: list[str] = Field(default_factory=list)
    needs_reauth: bool = False
    requires_scope_upgrade: bool = False
    last_synced_at: str | None = None
    last_sync_status: str | None = None
    last_sync_error: str | None = None
    busy_interval_count: int = 0
    imported_tasks_count: int = 0
    connected_at: str | None = None
    updated_at: str | None = None
    token_expires_at: str | None = None


class GoogleCalendarSyncResponse(GoogleCalendarStatusResponse):
    synced: bool
    skipped: bool = False
    synced_intervals_count: int = 0
    synced_tasks_count: int = 0


def _get_allowed_origins() -> list[str]:
    env_val = os.getenv("DAYPLAN_ALLOWED_ORIGINS")
    if env_val:
        return [orig.strip() for orig in env_val.split(",") if orig.strip()]
    return [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]


def _get_fallback_frontend_origin() -> str:
    explicit = os.getenv("DAYPLAN_FRONTEND_URL")
    if explicit and explicit.strip():
        return explicit.strip().rstrip("/")
    frontend_index = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist" / "index.html"
    if frontend_index.is_file():
        return "http://localhost:8000"
    return "http://localhost:5173"


@router.post("/authorize", response_model=GoogleCalendarAuthorizeResponse)
def authorize_google_calendar(
    body: GoogleCalendarAuthorizeRequest | None = None,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """Create a cryptographically random, single-use OAuth state and return Google's consent URL."""
    active_db = get_active_db_path()
    db.init_db(active_db)
    try:
        auth_url = gcal_oauth.start_google_authorization(
            user=current_user,
            return_origin=body.return_origin if body else None,
            allowed_origins=_get_allowed_origins(),
            fallback_origin=_get_fallback_frontend_origin(),
            db_path=active_db,
        )
    except gcal_oauth.GoogleCalendarError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return GoogleCalendarAuthorizeResponse(authorization_url=auth_url)


@router.get("/callback")
def google_calendar_callback(
    request: Request,
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
):
    """Validate Google callback state, exchange code, verify account email, and redirect to Settings."""
    active_db = get_active_db_path()
    db.init_db(active_db)

    allowed = _get_allowed_origins()
    fallback = _get_fallback_frontend_origin()
    success, redirect_origin, reason = gcal_oauth.complete_google_oauth_callback(
        state=state,
        code=code,
        error=error,
        allowed_origins=allowed,
        fallback_origin=fallback,
        db_path=active_db,
    )

    if success:
        params = urlencode({"google_calendar": "connected"})
    else:
        params = urlencode({"google_calendar": "error", "reason": reason})

    return RedirectResponse(
        url=f"{redirect_origin}/settings?{params}",
        status_code=302,
    )


@router.get("/status", response_model=GoogleCalendarStatusResponse)
def google_calendar_status(current_user: dict[str, Any] = Depends(get_current_user)):
    """Return current user's Google Calendar connection metadata without exposing tokens."""
    active_db = get_active_db_path()
    db.init_db(active_db)
    status_payload = gcal_oauth.get_google_calendar_status(current_user["id"], db_path=active_db)
    return GoogleCalendarStatusResponse(**status_payload)


@router.delete("", response_model=GoogleCalendarStatusResponse)
def disconnect_google_calendar(current_user: dict[str, Any] = Depends(get_current_user)):
    """Revoke Google token best-effort and remove locally stored Google Calendar credentials."""
    active_db = get_active_db_path()
    db.init_db(active_db)
    status_payload = gcal_oauth.disconnect_google_calendar(current_user["id"], db_path=active_db)
    return GoogleCalendarStatusResponse(**status_payload)


@router.post("/sync", response_model=GoogleCalendarSyncResponse)
def sync_google_calendar_slots(
    body: GoogleCalendarSyncRequest | None = None,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """Synchronize 30-day primary Google Calendar busy intervals for the authenticated user."""
    active_db = get_active_db_path()
    db.init_db(active_db)
    force = body.force if body is not None else True
    try:
        sync_payload = gcal_sync.sync_google_calendar(
            current_user["id"],
            force=force,
            db_path=active_db,
        )
    except gcal_oauth.GoogleCalendarError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return GoogleCalendarSyncResponse(**sync_payload)
