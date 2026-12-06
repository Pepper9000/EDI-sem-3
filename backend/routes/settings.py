import logging

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import SettingsUpdate
from services import db
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/settings")
def get_settings(user_state: UserState = Depends(get_user_state)):
    return {
        "end_of_day": user_state.end_of_day,
        "continuous_work_minutes": user_state.continuous_work_minutes,
        "recovery_break_minutes": user_state.recovery_break_minutes,
    }


@router.put("/settings")
def update_settings(setting: SettingsUpdate, user_state: UserState = Depends(get_user_state)):
    values = {
        key: str(value)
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
        if key == "end_of_day":
            user_state.end_of_day = value
        elif key == "continuous_work_minutes":
            user_state.continuous_work_minutes = int(value)
        elif key == "recovery_break_minutes":
            user_state.recovery_break_minutes = int(value)
    return {"message": "Settings updated", **get_settings(user_state)}
