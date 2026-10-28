from datetime import date as dt_date
from fastapi import APIRouter, HTTPException, Query

from models.schemas import DailyCheckIn
from services import db
from services import state as state_module
from services.readiness import calculate_readiness

router = APIRouter()


@router.post("/readiness")
def record_daily_checkin(checkin: DailyCheckIn):
    try:
        db.save_daily_checkin(checkin, db_path=state_module.active_db_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc

    # Sync state
    state_module.set_daily_checkin(checkin)

    if checkin.date == dt_date.today():
        try:
            db.set_setting(
                "current_energy", str(checkin.energy), db_path=state_module.active_db_path
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc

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
def get_readiness(date: str | None = Query(default=None)):
    if date:
        try:
            target_date = dt_date.fromisoformat(date)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="Invalid date format. Use YYYY-MM-DD."
            )
    else:
        target_date = dt_date.today()

    checkin = state_module.get_checkin_for_date(target_date)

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
            energy=state_module.current_energy,
            sleep_hours=None,
            sleep_quality=None,
        )
        return {
            "status": "ok",
            "has_checkin": False,
            "date": str(target_date),
            "checkin": {
                "date": str(target_date),
                "energy": state_module.current_energy,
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
def get_readiness_history():
    return {
        "status": "ok",
        "checkins": sorted(
            state_module.daily_checkins.values(),
            key=lambda c: c.date,
            reverse=True,
        ),
    }
