import logging
import os
import threading
import time
from datetime import timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from routes.auth import router as auth_router
from routes.availability import router as availability_router
from routes.energy import router as energy_router
from routes.feedback import router as feedback_router
from routes.google_calendar import router as google_calendar_router
from routes.readiness import router as readiness_router
from routes.settings import router as settings_router
from routes.tasks import router as tasks_router
from services import auth
from services import db
from services.limiter import limiter, rate_limit_exceeded_handler
from services.scheduler import _local_now, generate_schedule_payload
from services.reminders import process_due_reminders
from services.state import UserState, get_user_state
from slowapi.errors import RateLimitExceeded

app = FastAPI(title="Chronos", version="1.0.0")
logger = logging.getLogger(__name__)
_reminder_worker_started = False
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

# Enforce fail-closed secret validation on startup when in production
if os.getenv("DAYPLAN_ENV", "").strip().lower() == "production":
    auth.get_jwt_secret()

allowed_origins_env = os.getenv("DAYPLAN_ALLOWED_ORIGINS")
if allowed_origins_env:
    allowed_origins = [orig.strip() for orig in allowed_origins_env.split(",") if orig.strip()]
else:
    allowed_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(google_calendar_router)
app.include_router(tasks_router)
app.include_router(energy_router)
app.include_router(readiness_router)
app.include_router(feedback_router)
app.include_router(availability_router)
app.include_router(settings_router)


@app.on_event("startup")
def start_task_reminder_worker():
    global _reminder_worker_started
    if _reminder_worker_started:
        return
    _reminder_worker_started = True

    def run_worker():
        while True:
            try:
                process_due_reminders()
            except Exception:
                logger.exception("Task reminder worker iteration failed")
            time.sleep(60)

    threading.Thread(target=run_worker, name="task-reminder-worker", daemon=True).start()


@app.get("/health")
def health():
    return {"status": "ok"}

frontend_dist = Path(__file__).parent.parent / "frontend" / "dist"
frontend_assets = frontend_dist / "assets"
if frontend_assets.is_dir():
    app.mount("/assets", StaticFiles(directory=frontend_assets), name="frontend-assets")


@app.get("/")
@app.get("/overview")
@app.get("/today")
@app.get("/calendar")
@app.get("/tasks")
@app.get("/history")
@app.get("/availability")
@app.get("/readiness")
@app.get("/feedback")
@app.get("/insights")
@app.get("/settings")
def home():
    frontend_index = frontend_dist / "index.html"
    if frontend_index.is_file():
        return FileResponse(frontend_index)
    return RedirectResponse(os.getenv("DAYPLAN_FRONTEND_URL", "http://127.0.0.1:5173"))


@app.get("/favicon.svg")
def favicon():
    favicon_path = frontend_dist / "favicon.svg"
    if favicon_path.is_file():
        return FileResponse(favicon_path)
    return {"message": "Frontend assets are not built"}


@app.get("/schedule")
def generate_schedule(date: str | None = None, user_state: UserState = Depends(get_user_state)):
    planning_start = _local_now().date()
    try:
        db.materialize_recurring_occurrences(
            user_id=user_state.user_id,
            planning_start=planning_start,
            horizon_end=planning_start + timedelta(days=6),
            db_path=user_state.db_path,
        )
        user_state = UserState.load(user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error materializing recurring tasks for schedule: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    return generate_schedule_payload(target_date_str=date, user_state=user_state)
