from datetime import date, datetime, timedelta
import logging
from fastapi import APIRouter, Depends, HTTPException

from models.schemas import Availability, TimeBlock, WeeklyAvailabilityRequest
from services import db
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()

WEEKDAY_NAME_TO_INT = {
    "monday": 0, "mon": 0, "0": 0,
    "tuesday": 1, "tue": 1, "1": 1,
    "wednesday": 2, "wed": 2, "2": 2,
    "thursday": 3, "thu": 3, "3": 3,
    "friday": 4, "fri": 4, "4": 4,
    "saturday": 5, "sat": 5, "5": 5,
    "sunday": 6, "sun": 6, "6": 6,
}


def parse_weekdays(weekdays_input: list[str | int]) -> set[int]:
    result: set[int] = set()
    for item in weekdays_input:
        if isinstance(item, int):
            if 0 <= item <= 6:
                result.add(item)
        else:
            val = str(item).strip().lower()
            if val in WEEKDAY_NAME_TO_INT:
                result.add(WEEKDAY_NAME_TO_INT[val])
    return result


@router.post("/time-blocks")
def add_time_block(block: TimeBlock, user_state: UserState = Depends(get_user_state)):
    if block.start_time >= block.end_time:
        return {"message": "End time must be after start time"}
    now = datetime.now()
    today = now.date()
    now_time_str = now.strftime("%H:%M")
    if block.date < today or (block.date == today and block.start_time < now_time_str):
        return {"message": "Cannot add a busy block for a time that has already passed."}
    for existing in user_state.time_blocks:
        if (
            existing.date == block.date
            and existing.start_time == block.start_time
            and existing.end_time == block.end_time
            and existing.type == block.type
        ):
            return {"message": "Time block already exists", "block": block}
    try:
        db.add_time_block(block, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error adding time block: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.time_blocks.append(block)
    return {"message": "Time block added successfully", "block": block}


@router.get("/time-blocks")
def get_time_blocks(user_state: UserState = Depends(get_user_state)):
    return user_state.get_effective_time_blocks()


@router.delete("/time-blocks")
def clear_time_blocks(user_state: UserState = Depends(get_user_state)):
    try:
        db.clear_time_blocks(user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error clearing time blocks: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.time_blocks.clear()
    user_state.recurring_busy_rules.clear()
    user_state.recurring_busy_exceptions.clear()
    return {"message": "All time blocks cleared"}


@router.delete("/time-blocks/block")
def delete_time_block(
    date: str,
    start_time: str,
    end_time: str,
    rule_id: int | None = None,
    user_state: UserState = Depends(get_user_state),
):
    if rule_id is not None:
        rule = next((r for r in user_state.recurring_busy_rules if r["id"] == rule_id), None)
        if rule and rule["start_time"] == start_time and rule["end_time"] == end_time:
            try:
                db.add_recurring_busy_exception(rule["id"], date, user_id=user_state.user_id, db_path=user_state.db_path)
            except Exception as exc:
                logger.error("Database error adding recurring busy exception: %s", exc)
                raise HTTPException(
                    status_code=500,
                    detail="Database error: An internal database error occurred.",
                ) from exc
            user_state.recurring_busy_exceptions.add((rule["id"], date))
            return {
                "message": f"Busy block occurrence removed for {date}",
                "rule_id": rule["id"],
                "date": date,
            }

    matching = any(
        str(b.date) == date and b.start_time == start_time and b.end_time == end_time
        for b in user_state.time_blocks
    )
    if not matching:
        # Check if it corresponds to a recurring rule
        for rule in list(user_state.recurring_busy_rules):
            if rule["start_time"] == start_time and rule["end_time"] == end_time:
                try:
                    d_obj = datetime.strptime(date, "%Y-%m-%d").date()
                    target_weekday = d_obj.weekday()
                    if target_weekday in set(rule.get("weekdays", [])):
                        try:
                            db.add_recurring_busy_exception(rule["id"], date, user_id=user_state.user_id, db_path=user_state.db_path)
                        except Exception as exc:
                            logger.error("Database error adding recurring busy exception: %s", exc)
                            raise HTTPException(
                                status_code=500,
                                detail="Database error: An internal database error occurred.",
                            ) from exc
                        user_state.recurring_busy_exceptions.add((rule["id"], date))
                        return {
                            "message": f"Busy block occurrence removed for {date}",
                            "rule_id": rule["id"],
                            "date": date,
                        }
                except Exception:
                    pass
        raise HTTPException(status_code=404, detail="Time block not found")

    try:
        db.delete_time_block(date, start_time, end_time, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error deleting time block: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    user_state.time_blocks = [
        b
        for b in user_state.time_blocks
        if not (str(b.date) == date and b.start_time == start_time and b.end_time == end_time)
    ]
    return {"message": "Time block removed"}


@router.post("/time-blocks/weekly")
def add_weekly_time_blocks(request: WeeklyAvailabilityRequest, user_state: UserState = Depends(get_user_state)):
    try:
        s_min = user_state.time_to_minutes(request.start_time)
        e_min = user_state.time_to_minutes(request.end_time)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid time format. Use HH:MM.") from exc

    if s_min >= e_min:
        raise HTTPException(status_code=400, detail="End time must be after start time.")

    target_weekdays = parse_weekdays(request.weekdays)
    if not target_weekdays:
        raise HTTPException(status_code=400, detail="At least one valid weekday must be selected.")

    sorted_weekdays = sorted(list(target_weekdays))
    try:
        rule_id = db.add_recurring_busy_rule(
            sorted_weekdays, request.start_time, request.end_time, "busy", user_id=user_state.user_id, db_path=user_state.db_path
        )
    except Exception as exc:
        logger.error("Database error adding recurring busy rule: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    rule_dict = {
        "id": rule_id,
        "weekdays": sorted_weekdays,
        "start_time": request.start_time,
        "end_time": request.end_time,
        "type": "busy",
    }
    if not any(r["id"] == rule_id for r in user_state.recurring_busy_rules):
        user_state.recurring_busy_rules.append(rule_dict)

    planning_start = date.today()
    horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]
    matching_dates = [d for d in horizon_dates if d.weekday() in target_weekdays]

    return {
        "message": f"Weekly recurring busy block created across {len(matching_dates)} dates in current horizon.",
        "rule": rule_dict,
        "matching_dates": [str(d) for d in matching_dates],
    }


@router.get("/time-blocks/weekly")
@router.get("/time-blocks/recurring")
def get_recurring_time_blocks(user_state: UserState = Depends(get_user_state)):
    return user_state.recurring_busy_rules


@router.delete("/time-blocks/weekly/{rule_id}")
@router.delete("/time-blocks/recurring/{rule_id}")
def delete_recurring_time_block(rule_id: int, user_state: UserState = Depends(get_user_state)):
    matching = next((r for r in user_state.recurring_busy_rules if r["id"] == rule_id), None)
    if not matching:
        raise HTTPException(status_code=404, detail="Recurring busy rule not found")
    try:
        db.delete_recurring_busy_rule(rule_id, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error deleting recurring busy rule: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    user_state.recurring_busy_rules = [
        r for r in user_state.recurring_busy_rules if r["id"] != rule_id
    ]
    user_state.recurring_busy_exceptions = {
        (rid, ed) for (rid, ed) in user_state.recurring_busy_exceptions if rid != rule_id
    }
    return {"message": "Recurring busy rule removed successfully"}


@router.get("/time-blocks/exceptions")
def get_time_block_exceptions(rule_id: int | None = None, user_state: UserState = Depends(get_user_state)):
    if rule_id is not None:
        return [
            {"rule_id": rid, "exception_date": ed}
            for (rid, ed) in sorted(user_state.recurring_busy_exceptions)
            if rid == rule_id
        ]
    return [
        {"rule_id": rid, "exception_date": ed}
        for (rid, ed) in sorted(user_state.recurring_busy_exceptions)
    ]


@router.post("/availability")
def add_availability(window: Availability, user_state: UserState = Depends(get_user_state)):
    if window.start_time >= window.end_time:
        return {"message": "End time must be after start time"}
    for existing in user_state.availability_windows:
        if (
            existing.date == window.date
            and existing.start_time == window.start_time
            and existing.end_time == window.end_time
        ):
            return {"message": "Availability window already exists", "window": window}
    try:
        added = db.add_availability(window, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error adding availability: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    if not added:
        return {"message": "Availability window already exists", "window": window}
    user_state.availability_windows.append(window)
    return {"message": "Availability window added successfully", "window": window}


@router.get("/availability")
def get_availability(user_state: UserState = Depends(get_user_state)):
    return user_state.availability_windows


@router.delete("/availability")
def clear_availability(user_state: UserState = Depends(get_user_state)):
    try:
        db.clear_availability(user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error clearing availability: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.availability_windows.clear()
    return {"message": "All availability windows cleared"}


@router.delete("/availability/window")
def delete_availability_window(date: str, start_time: str, end_time: str, user_state: UserState = Depends(get_user_state)):
    matching = any(
        str(window.date) == date
        and window.start_time == start_time
        and window.end_time == end_time
        for window in user_state.availability_windows
    )
    if not matching:
        raise HTTPException(status_code=404, detail="Availability window not found")

    try:
        db.delete_availability_window(
            date, start_time, end_time, user_id=user_state.user_id, db_path=user_state.db_path
        )
    except Exception as exc:
        logger.error("Database error deleting availability window: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    user_state.availability_windows = [
        window
        for window in user_state.availability_windows
        if not (
            str(window.date) == date
            and window.start_time == start_time
            and window.end_time == end_time
        )
    ]
    return {"message": "Availability window removed"}


@router.post("/availability/weekly/preview")
def preview_weekly_availability(request: WeeklyAvailabilityRequest, user_state: UserState = Depends(get_user_state)):
    try:
        s_min = user_state.time_to_minutes(request.start_time)
        e_min = user_state.time_to_minutes(request.end_time)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid time format. Use HH:MM.") from exc

    if s_min >= e_min:
        raise HTTPException(status_code=400, detail="End time must be after start time.")

    target_weekdays = parse_weekdays(request.weekdays)
    if not target_weekdays:
        raise HTTPException(status_code=400, detail="At least one valid weekday must be selected.")

    planning_start = date.today()
    horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]
    matching_dates = [d for d in horizon_dates if d.weekday() in target_weekdays]

    preview_items: list[dict] = []
    will_add_count = 0
    already_exists_count = 0

    for d in matching_dates:
        is_duplicate = any(
            w.date == d
            and w.start_time == request.start_time
            and w.end_time == request.end_time
            for w in user_state.availability_windows
        )
        if is_duplicate:
            already_exists_count += 1
            preview_items.append({
                "date": str(d),
                "day_name": d.strftime("%A"),
                "short_date": d.strftime("%b %d"),
                "status": "already_exists",
                "start_time": request.start_time,
                "end_time": request.end_time,
                "message": "Window already exists on this date",
            })
        else:
            will_add_count += 1
            preview_items.append({
                "date": str(d),
                "day_name": d.strftime("%A"),
                "short_date": d.strftime("%b %d"),
                "status": "will_add",
                "start_time": request.start_time,
                "end_time": request.end_time,
                "message": "Will be added",
            })

    return {
        "matching_dates": preview_items,
        "will_add_count": will_add_count,
        "already_exists_count": already_exists_count,
        "total_matching": len(preview_items),
    }


@router.post("/availability/weekly")
def add_weekly_availability(request: WeeklyAvailabilityRequest, user_state: UserState = Depends(get_user_state)):
    try:
        s_min = user_state.time_to_minutes(request.start_time)
        e_min = user_state.time_to_minutes(request.end_time)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid time format. Use HH:MM.") from exc

    if s_min >= e_min:
        raise HTTPException(status_code=400, detail="End time must be after start time.")

    target_weekdays = parse_weekdays(request.weekdays)
    if not target_weekdays:
        raise HTTPException(status_code=400, detail="At least one valid weekday must be selected.")

    planning_start = date.today()
    horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]
    matching_dates = [d for d in horizon_dates if d.weekday() in target_weekdays]

    created: list[dict] = []
    skipped: list[dict] = []
    to_create_objs: list[Availability] = []

    for d in matching_dates:
        is_duplicate = any(
            w.date == d
            and w.start_time == request.start_time
            and w.end_time == request.end_time
            for w in user_state.availability_windows
        )
        if is_duplicate:
            skipped.append({
                "date": str(d),
                "day_name": d.strftime("%A"),
                "start_time": request.start_time,
                "end_time": request.end_time,
                "reason": "Window already exists on this date",
            })
        else:
            win_obj = Availability(
                date=d,
                start_time=request.start_time,
                end_time=request.end_time,
            )
            to_create_objs.append(win_obj)
            created.append({
                "date": str(d),
                "day_name": d.strftime("%A"),
                "start_time": request.start_time,
                "end_time": request.end_time,
            })

    if to_create_objs:
        try:
            db.add_availability_batch(to_create_objs, user_id=user_state.user_id, db_path=user_state.db_path)
        except Exception as exc:
            logger.error("Database error adding availability batch: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="Database error: An internal database error occurred.",
            ) from exc

        user_state.availability_windows.extend(to_create_objs)

    return {
        "message": f"Created {len(created)} availability windows, skipped {len(skipped)} duplicates.",
        "created": created,
        "skipped": skipped,
        "total_created": len(created),
        "total_skipped": len(skipped),
    }
