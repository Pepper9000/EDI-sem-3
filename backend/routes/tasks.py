from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import RescheduleTaskRequest, Task, TaskCompletionRequest, UpdateTaskRequest
from services import db
from services.scheduler import validate_task_reschedule, validate_task_update_placement
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/tasks")
def add_task(task: Task, user_state: UserState = Depends(get_user_state)):
    user_state.assign_task_id(task)
    try:
        db.add_task(task, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error adding task: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.tasks.append(task)
    return {"message": "Task added successfully", "task": task}


@router.get("/tasks")
def get_tasks(user_state: UserState = Depends(get_user_state)):
    return user_state.tasks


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
    existing_task = next((t for t in user_state.tasks if t.id == task_id), None)
    if existing_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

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
        deadline=request.deadline,
        completed=new_completed,
        completed_at=existing_task.completed_at,
        notes=request.notes,
    )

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
    existing_task.deadline = request.deadline
    existing_task.completed = new_completed
    existing_task.completed_at = updated_task.completed_at
    existing_task.notes = request.notes
    if new_completed and task_id in user_state.manual_placements:
        user_state.manual_placements.pop(task_id, None)

    return {"message": "Task updated successfully", "task": existing_task}


@router.patch("/tasks/{task_id}/completion")
def set_task_completion(task_id: int, request: TaskCompletionRequest, user_state: UserState = Depends(get_user_state)):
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
    user_state.next_task_id = 1
    return {"message": "All tasks cleared"}


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int, user_state: UserState = Depends(get_user_state)):
    for index, task in enumerate(user_state.tasks):
        if task.id == task_id:
            try:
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


@router.post("/tasks/{task_id}/reschedule")
def reschedule_task(task_id: int, request: RescheduleTaskRequest, user_state: UserState = Depends(get_user_state)):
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
