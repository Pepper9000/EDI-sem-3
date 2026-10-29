from datetime import datetime, date as dt_date
import logging
from fastapi import APIRouter, Depends, HTTPException, Query

from models.schemas import DailyCheckIn
from services import db
from services.readiness import calculate_readiness
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


def parse_sleep_interval(
    sleep_start: str, sleep_end: str, now: datetime | None = None
) -> tuple[float, dt_date]:
    try:
        start_dt = datetime.fromisoformat(sleep_start)
        end_dt = datetime.fromisoformat(sleep_end)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sleep datetime format: {exc}. Use ISO format (YYYY-MM-DDTHH:MM)."
        ) from exc

    if (start_dt.tzinfo is None) != (end_dt.tzinfo is None):
        raise HTTPException(
            status_code=400,
            detail="Cannot mix timezone-aware and timezone-naive sleep datetimes."
        )

    if end_dt <= start_dt:
        raise HTTPException(
            status_code=400,
            detail="Wake-up time must be after sleep start time."
        )

    duration_seconds = (end_dt - start_dt).total_seconds()
    duration_hours = round(duration_seconds / 3600.0, 2)
    if duration_hours <= 0.0 or duration_hours > 24.0:
        raise HTTPException(
            status_code=400,
            detail="Sleep duration must be greater than 0 and cannot exceed 24 hours."
        )

    current_now = (
        now
        if now is not None
        else (datetime.now(end_dt.tzinfo) if end_dt.tzinfo is not None else datetime.now())
    )
    if end_dt > current_now:
        raise HTTPException(
            status_code=400,
            detail="Wake-up time cannot be in the future. Check-ins record actual past or completed sleep."
        )

    return duration_hours, end_dt.date()


@router.post("/readiness")
def record_daily_checkin(checkin: DailyCheckIn, user_state: UserState = Depends(get_user_state)):
    if checkin.sleep_start and checkin.sleep_end:
        duration_hours, wake_date = parse_sleep_interval(checkin.sleep_start, checkin.sleep_end)
        checkin.sleep_hours = duration_hours
        checkin.date = wake_date
    elif checkin.sleep_start or checkin.sleep_end:
        raise HTTPException(
            status_code=400,
            detail="Both sleep_start and sleep_end must be provided together."
        )

    try:
        db.save_daily_checkin(checkin, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error saving daily checkin: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    # Sync state
    user_state.set_daily_checkin(checkin)

    if checkin.date == dt_date.today():
        try:
            db.set_setting(
                "current_energy", str(checkin.energy), user_id=user_state.user_id, db_path=user_state.db_path
            )
        except Exception as exc:
            logger.error("Database error updating energy setting from checkin: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="Database error: An internal database error occurred.",
            ) from exc

    readiness = calculate_readiness(
        energy=checkin.energy,
        sleep_hours=checkin.sleep_hours,
        sleep_quality=checkin.sleep_quality,
    )

    return {
        "status": "ok",
        "message": f"Readiness check-in recorded for {checkin.date}",
        "checkin": checkin,
        "readiness": readiness,
    }


@router.get("/readiness")
def get_readiness(date: str | None = Query(default=None), user_state: UserState = Depends(get_user_state)):
    if date:
        try:
            target_date = dt_date.fromisoformat(date)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="Invalid date format. Use YYYY-MM-DD."
            )
    else:
        target_date = dt_date.today()

    checkin = user_state.get_checkin_for_date(target_date)

    if checkin is not None:
        readiness = calculate_readiness(
            energy=checkin.energy,
            sleep_hours=checkin.sleep_hours,
            sleep_quality=checkin.sleep_quality,
        )
        return {
            "status": "ok",
            "has_checkin": True,
            "date": str(target_date),
            "checkin": checkin,
            "readiness": readiness,
        }

    # If no explicit check-in exists but target is today, return readiness from current energy
    if target_date == dt_date.today():
        readiness = calculate_readiness(
            energy=user_state.current_energy,
            sleep_hours=None,
            sleep_quality=None,
        )
        return {
            "status": "ok",
            "has_checkin": False,
            "date": str(target_date),
            "checkin": {
                "date": str(target_date),
                "energy": user_state.current_energy,
                "sleep_hours": None,
                "sleep_quality": None,
            },
            "readiness": readiness,
        }

    # Future or other date without recorded check-in
    return {
        "status": "ok",
        "has_checkin": False,
        "date": str(target_date),
        "checkin": None,
        "readiness": {
            "score": None,
            "level": "unknown",
            "is_complete": False,
            "available_inputs": [],
            "missing_inputs": ["energy", "sleep_hours", "sleep_quality"],
            "components": {},
            "summary": f"Energy readiness is unknown for {target_date}.",
            "formula_description": "Composite heuristic combining energy (40%), sleep duration (35%), and sleep quality (25%) when available.",
            "limitation_note": "This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.",
            "disclaimer": "This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.",
        },
    }


@router.get("/readiness/history")
def get_readiness_history(user_state: UserState = Depends(get_user_state)):
    return {
        "status": "ok",
        "checkins": sorted(
            user_state.daily_checkins.values(),
            key=lambda c: c.date,
            reverse=True,
        ),
    }
