from datetime import datetime, timedelta, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import (
    RescheduleTaskRequest,
    Task,
    TaskCompletionRequest,
    UpdateTaskRequest,
    UpdateTaskSeriesRequest,
)
from services import db
from services.recurrence import occurrence_dates, occurrence_index
from services.scheduler import (
    _local_now,
    validate_task_reschedule,
    validate_task_section_reschedule,
    validate_task_update_placement,
)
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


def _reject_if_read_only_google_task(task_id: int, user_state: UserState) -> None:
    if task_id < 0 and (
        any(t.id == task_id for t in user_state.external_tasks)
        or db.is_google_imported_task_id(task_id, user_state.user_id, db_path=user_state.db_path)
    ):
        raise HTTPException(
            status_code=403,
            detail="Imported Google Tasks are read-only and must be modified in Google Tasks.",
        )


@router.post("/tasks")
def add_task(task: Task, user_state: UserState = Depends(get_user_state)):
    task.id = None
    try:
        if task.deadline is not None and task.deadline < _local_now().date():
            raise HTTPException(status_code=422, detail="Task deadline cannot be in the past.")
        if task.recurrence and task.recurrence.end_date and task.recurrence.end_date < _local_now().date():
            raise HTTPException(status_code=422, detail="Recurrence end date cannot be in the past.")
        if task.recurrence is not None:
            if task.completed:
                raise HTTPException(status_code=400, detail="A recurring series must start with an active task.")
            start_date = _local_now().date()
            db.create_task_series(
                task,
                task.recurrence,
                start_date=start_date,
                user_id=user_state.user_id,
                db_path=user_state.db_path,
            )
            task = db.get_task(task.id, user_id=user_state.user_id, db_path=user_state.db_path)
            if task is None:
                raise RuntimeError("The first recurring task occurrence could not be loaded.")
        else:
            db.add_task(task, user_id=user_state.user_id, db_path=user_state.db_path)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Database error adding task or recurrence series: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.tasks.append(task)
    return {
        "message": "Recurring task series added successfully" if task.series_id else "Task added successfully",
        "task": task,
        "series_id": task.series_id,
    }


@router.get("/tasks")
def get_tasks(user_state: UserState = Depends(get_user_state)):
    planning_start = _local_now().date()
    try:
        db.materialize_recurring_occurrences(
            user_id=user_state.user_id,
            planning_start=planning_start,
            horizon_end=planning_start + timedelta(days=6),
            db_path=user_state.db_path,
        )
        refreshed_state = UserState.load(user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error materializing recurring tasks: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    return refreshed_state.tasks + refreshed_state.external_tasks


@router.get("/tasks/history")
def get_task_history(user_state: UserState = Depends(get_user_state)):
    try:
        history = db.get_task_history(user_id=user_state.user_id, days=30, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error retrieving task history: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    return {"history": history}


@router.put("/tasks/{task_id}")
def update_task(task_id: int, request: UpdateTaskRequest, user_state: UserState = Depends(get_user_state)):
    _reject_if_read_only_google_task(task_id, user_state)
    existing_task = next((t for t in user_state.tasks if t.id == task_id), None)
    if existing_task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if request.deadline is not None and request.deadline < _local_now().date():
        raise HTTPException(status_code=422, detail="Task deadline cannot be in the past.")
    if request.recurrence and request.recurrence.end_date and request.recurrence.end_date < _local_now().date():
        raise HTTPException(status_code=422, detail="Recurrence end date cannot be in the past.")

    is_valid, conflict_reason = validate_task_update_placement(
        task_id=task_id,
        new_duration=request.duration,
        new_deadline=request.deadline,
        user_state=user_state,
    )
    if not is_valid:
        raise HTTPException(status_code=409, detail=conflict_reason)

    new_completed = request.completed if request.completed is not None else existing_task.completed
    updated_task = Task(
        id=task_id,
        name=request.name,
        difficulty=request.difficulty,
        duration=request.duration,
        importance=request.importance,
        task_mode=request.task_mode or existing_task.task_mode,
        deadline=request.deadline,
        completed=new_completed,
        completed_at=existing_task.completed_at,
        notes=request.notes,
    )

    if request.recurrence is not None:
        if existing_task.series_id is not None:
            raise HTTPException(
                status_code=409,
                detail="Update recurrence settings through the future-series edit operation.",
            )
        if existing_task.completed or new_completed:
            raise HTTPException(status_code=409, detail="A completed task cannot be converted to a recurring series.")
        start_date = _local_now().date()
        first_occurrence = next(
            occurrence_dates(
                request.recurrence,
                start_date,
                start_date,
                start_date + timedelta(days=6),
            ),
            None,
        )
        placement = user_state.manual_placements.get(task_id)
        if placement and first_occurrence and placement["date"] != first_occurrence[0]:
            raise HTTPException(
                status_code=409,
                detail="A manually placed task can only become recurring when its placement matches the first occurrence date.",
            )
        try:
            series_id = db.convert_task_to_series(
                updated_task,
                request.recurrence,
                start_date=start_date,
                user_id=user_state.user_id,
                db_path=user_state.db_path,
            )
            if series_id is None:
                raise HTTPException(status_code=404, detail="Task not found or no longer active")
            persisted_task = db.get_task(task_id, user_id=user_state.user_id, db_path=user_state.db_path)
            if persisted_task is None:
                raise RuntimeError("The converted recurring task could not be loaded.")
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            logger.error("Database error converting task to recurring series: %s", exc)
            raise HTTPException(
                status_code=500,
                detail="Database error: An internal database error occurred.",
            ) from exc
        user_state.tasks = [task for task in user_state.tasks if task.id != task_id]
        user_state.tasks.append(persisted_task)
        return {
            "message": "Task converted to recurring series successfully",
            "task": persisted_task,
            "series_id": series_id,
        }

    try:
        db.update_task(updated_task, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error updating task: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    existing_task.name = request.name
    existing_task.difficulty = request.difficulty
    existing_task.duration = request.duration
    existing_task.importance = request.importance
    existing_task.task_mode = request.task_mode or existing_task.task_mode
    existing_task.deadline = request.deadline
    existing_task.completed = new_completed
    existing_task.completed_at = updated_task.completed_at
    existing_task.notes = request.notes
    if new_completed and task_id in user_state.manual_placements:
        user_state.manual_placements.pop(task_id, None)

    return {"message": "Task updated successfully", "task": existing_task}


@router.put("/tasks/{task_id}/series")
def update_task_series(
    task_id: int,
    request: UpdateTaskSeriesRequest,
    user_state: UserState = Depends(get_user_state),
):
    _reject_if_read_only_google_task(task_id, user_state)
    existing_task = next((task for task in user_state.tasks if task.id == task_id), None)
    if existing_task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if existing_task.series_id is None:
        raise HTTPException(status_code=409, detail="Task does not belong to a recurring series.")
    if request.recurrence.end_date and request.recurrence.end_date < _local_now().date():
        raise HTTPException(status_code=422, detail="Recurrence end date cannot be in the past.")

    start_date = _local_now().date()
    task = Task(
        id=task_id,
        name=request.name,
        difficulty=request.difficulty,
        duration=request.duration,
        importance=request.importance,
        task_mode=request.task_mode or existing_task.task_mode,
        deadline=request.deadline,
        completed=existing_task.completed,
        completed_at=existing_task.completed_at,
        notes=request.notes,
    )
    for occurrence in user_state.tasks:
        if (
            occurrence.series_id != existing_task.series_id
            or occurrence.completed
            or occurrence.occurrence_date is None
            or occurrence.occurrence_date < _local_now().date()
        ):
            continue
        occurrence_order = occurrence_index(
            request.recurrence,
            start_date,
            occurrence.occurrence_date,
        )
        if occurrence_order is None:
            continue
        occurrence_deadline = request.deadline if occurrence_order == 0 else occurrence.occurrence_date
        is_valid, conflict_reason = validate_task_update_placement(
            task_id=occurrence.id,
            new_duration=request.duration,
            new_deadline=occurrence_deadline,
            user_state=user_state,
        )
        if not is_valid:
            raise HTTPException(status_code=409, detail=conflict_reason)

    try:
        updated = db.update_task_series(
            task,
            request.recurrence,
            planning_start=_local_now().date(),
            user_id=user_state.user_id,
            db_path=user_state.db_path,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Recurring task series not found")
        persisted_task = db.get_task(task_id, user_id=user_state.user_id, db_path=user_state.db_path)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Database error updating recurring task series: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    return {
        "message": "Recurring task series updated successfully",
        "task": persisted_task,
        "series_id": existing_task.series_id,
    }


@router.patch("/tasks/{task_id}/completion")
def set_task_completion(task_id: int, request: TaskCompletionRequest, user_state: UserState = Depends(get_user_state)):
    _reject_if_read_only_google_task(task_id, user_state)
    existing_task = next((t for t in user_state.tasks if t.id == task_id), None)
    if existing_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    new_completed = request.completed

    try:
        success = db.set_task_completion(
            task_id=task_id,
            completed=new_completed,
            user_id=user_state.user_id,
            db_path=user_state.db_path,
        )
        if not success:
            raise HTTPException(status_code=404, detail="Task not found")
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Database error setting task completion: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    existing_task.completed = new_completed
    existing_task.completed_at = datetime.now(timezone.utc).isoformat() if new_completed else None
    if new_completed and task_id in user_state.manual_placements:
        user_state.manual_placements.pop(task_id, None)

    return {
        "message": "Task marked as completed" if new_completed else "Task reopened",
        "task": existing_task,
        "completed": new_completed,
    }


@router.delete("/tasks")
def clear_tasks(user_state: UserState = Depends(get_user_state)):
    try:
        db.clear_tasks(user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error clearing tasks: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.tasks.clear()
    user_state.manual_placements.clear()
    return {"message": "All tasks cleared"}


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int, user_state: UserState = Depends(get_user_state)):
    _reject_if_read_only_google_task(task_id, user_state)
    for index, task in enumerate(user_state.tasks):
        if task.id == task_id:
            try:
                if task.series_id is not None and task.completed:
                    raise HTTPException(
                        status_code=409,
                        detail="Completed occurrences are preserved in task history and cannot be deleted.",
                    )
                deleted = db.delete_task(task_id, user_id=user_state.user_id, db_path=user_state.db_path)
                if not deleted:
                    raise HTTPException(status_code=404, detail="Task not found")
            except HTTPException:
                raise
            except Exception as exc:
                logger.error("Database error deleting task: %s", exc)
                raise HTTPException(
                    status_code=500,
                    detail="Database error: An internal database error occurred.",
                ) from exc
            del user_state.tasks[index]
            user_state.manual_placements.pop(task_id, None)
            return {"message": f"Task {task_id} deleted successfully"}
    raise HTTPException(status_code=404, detail="Task not found")


@router.delete("/tasks/{task_id}/series")
def delete_task_series(task_id: int, user_state: UserState = Depends(get_user_state)):
    _reject_if_read_only_google_task(task_id, user_state)
    try:
        series_id = db.delete_task_series(
            task_id,
            planning_start=_local_now().date(),
            user_id=user_state.user_id,
            db_path=user_state.db_path,
        )
        if series_id is None:
            raise HTTPException(status_code=404, detail="Recurring task series not found")
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Database error deleting recurring task series: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    user_state.tasks = [
        task for task in user_state.tasks
        if task.series_id != series_id
        or task.completed
        or (task.occurrence_date is not None and task.occurrence_date < _local_now().date())
    ]
    return {
        "message": "Future recurring task occurrences deleted; completed history was preserved.",
        "series_id": series_id,
    }


@router.post("/tasks/{task_id}/reschedule")
def reschedule_task(task_id: int, request: RescheduleTaskRequest, user_state: UserState = Depends(get_user_state)):
    _reject_if_read_only_google_task(task_id, user_state)
    if request.move_scope == "section":
        is_valid, error_msg, start_min, end_min = validate_task_section_reschedule(
            task_id=task_id,
            section_index=request.section_index,
            source_date=request.source_date,
            source_start_time=request.source_start_time,
            target_date=request.date,
            target_start_time=request.start_time,
            user_state=user_state,
        )
        if not is_valid:
            raise HTTPException(status_code=409, detail=error_msg)
        try:
            db.save_manual_section_placement(
                task_id=task_id,
                section_index=request.section_index,
                source_date=request.source_date,
                source_start_time=request.source_start_time,
                target_date=request.date,
                target_start_time=request.start_time,
                user_id=user_state.user_id,
                db_path=user_state.db_path,
            )
        except Exception as exc:
            logger.error("Database error saving manual section placement: %s", exc)
            raise HTTPException(status_code=500, detail="Database error: An internal database error occurred.") from exc
        return {
            "message": f"Selected task section successfully moved to {request.date} at {request.start_time}; other sections retain their placements.",
            "task_id": task_id,
            "section_index": request.section_index,
            "date": str(request.date),
            "start_time": request.start_time,
            "end_time": user_state.minutes_to_time(end_min),
            "move_scope": "section",
        }

    is_valid, error_msg, start_min, end_min = validate_task_reschedule(
        task_id, request.date, request.start_time, user_state=user_state
    )
    if not is_valid:
        raise HTTPException(status_code=400, detail=error_msg)

    try:
        db.save_manual_placement(
            task_id, request.date, request.start_time, user_id=user_state.user_id, db_path=user_state.db_path
        )
    except Exception as exc:
        logger.error("Database error saving manual placement: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc

    user_state.manual_placements[task_id] = {
        "date": request.date,
        "start_time": request.start_time,
    }
    return {
        "message": f"Task {task_id} successfully rescheduled to {request.date} at {request.start_time}",
        "task_id": task_id,
        "date": str(request.date),
        "start_time": request.start_time,
        "end_time": user_state.minutes_to_time(end_min),
    }


@router.delete("/tasks/{task_id}/reschedule")
def unlock_task_placement(task_id: int, user_state: UserState = Depends(get_user_state)):
    _reject_if_read_only_google_task(task_id, user_state)
    if not any(task.id == task_id and not task.completed for task in user_state.tasks):
        raise HTTPException(status_code=404, detail="Active task not found")
    try:
        db.delete_manual_placement(task_id, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error unlocking manual placement: %s", exc)
        raise HTTPException(status_code=500, detail="Database error: An internal database error occurred.") from exc
    user_state.manual_placements.pop(task_id, None)
    return {"message": "Task unlocked; automatic scheduling may place it again.", "task_id": task_id}
