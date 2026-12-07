from datetime import date as dt_date
import logging

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import Energy, WearableData
from services import db
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/energy")
def set_energy(energy: Energy, user_state: UserState = Depends(get_user_state)):
    try:
        db.set_setting(
            "current_energy", str(energy.level), user_id=user_state.user_id, db_path=user_state.db_path
        )
    except Exception as exc:
        logger.error("Database error updating energy: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.current_energy = energy.level

    today = dt_date.today()
    today_checkin = user_state.daily_checkins.get(today)
    if today_checkin:
        today_checkin.energy = energy.level
        try:
            db.save_daily_checkin(today_checkin, user_id=user_state.user_id, db_path=user_state.db_path)
        except Exception as exc:
            logger.warning("Could not sync today checkin energy: %s", exc)

    return {"message": "Energy level updated", "energy": user_state.current_energy}


@router.get("/energy")
def get_energy(user_state: UserState = Depends(get_user_state)):
    return {"energy": user_state.current_energy}


@router.post("/wearable-data")
def add_wearable_data(data: WearableData, user_state: UserState = Depends(get_user_state)):
    try:
        db.set_setting(
            "wearable_data", data.model_dump_json(), user_id=user_state.user_id, db_path=user_state.db_path
        )
    except Exception as exc:
        logger.error("Database error saving wearable data: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.wearable_data = data
    return {"message": "Wearable data received successfully", "data": user_state.wearable_data}


@router.get("/wearable-data")
def get_wearable_data(user_state: UserState = Depends(get_user_state)):
    if user_state.wearable_data is None:
        return {"message": "No wearable data available"}
    return user_state.wearable_data


@router.delete("/wearable-data")
def clear_wearable_data(user_state: UserState = Depends(get_user_state)):
    try:
        db.delete_setting("wearable_data", user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error clearing wearable data: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.wearable_data = None
    return {"message": "Wearable snapshot cleared"}


@router.get("/biological-state")
def biological_state(user_state: UserState = Depends(get_user_state)):
    return {
        "manual_energy": user_state.current_energy,
        "current_energy": user_state.current_energy,
        "circadian_energy": user_state.circadian_energy(),
        "wearable_energy": user_state.wearable_energy(),
        "effective_energy": user_state.get_effective_energy(),
        "has_wearable_snapshot": user_state.wearable_data is not None,
    }
