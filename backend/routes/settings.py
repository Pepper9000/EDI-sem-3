import logging

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import EndOfDaySetting
from services import db
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/settings")
def get_settings(user_state: UserState = Depends(get_user_state)):
    return {"end_of_day": user_state.end_of_day}


@router.put("/settings")
def update_settings(setting: EndOfDaySetting, user_state: UserState = Depends(get_user_state)):
    try:
        db.set_setting("end_of_day", setting.end_of_day, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error updating settings: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.end_of_day = setting.end_of_day
    return {"message": "Settings updated", "end_of_day": user_state.end_of_day}
