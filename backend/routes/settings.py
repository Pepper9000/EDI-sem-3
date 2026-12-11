import logging

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import SettingsUpdate
from services import db
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/settings")
def get_settings(user_state: UserState = Depends(get_user_state)):
    stored = db.get_all_settings(user_id=user_state.user_id, db_path=user_state.db_path)
    return {
        "start_of_day": user_state.start_of_day,
        "end_of_day": user_state.end_of_day,
        "continuous_work_minutes": user_state.continuous_work_minutes,
        "recovery_break_minutes": user_state.recovery_break_minutes,
        "email_reminders": stored.get("email_reminders", "false").lower() == "true",
        "timezone": stored.get("timezone", "UTC"),
    }


@router.put("/settings")
def update_settings(setting: SettingsUpdate, user_state: UserState = Depends(get_user_state)):
    effective_start = setting.start_of_day or user_state.start_of_day
    effective_end = setting.end_of_day or user_state.end_of_day
    if user_state.time_to_minutes(effective_start) >= user_state.time_to_minutes(effective_end):
        raise HTTPException(
            status_code=422,
            detail="Start of day must be before end of day cutoff.",
        )
    values = {
        key: ("true" if value else "false") if isinstance(value, bool) else str(value)
        for key, value in setting.model_dump(exclude_unset=True).items()
        if value is not None
    }
    try:
        db.set_settings(values, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error updating settings: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    for key, value in values.items():
        if key == "start_of_day":
            user_state.start_of_day = value
        elif key == "end_of_day":
            user_state.end_of_day = value
        elif key == "continuous_work_minutes":
            user_state.continuous_work_minutes = int(value)
        elif key == "recovery_break_minutes":
            user_state.recovery_break_minutes = int(value)
    return {"message": "Settings updated", **get_settings(user_state)}
