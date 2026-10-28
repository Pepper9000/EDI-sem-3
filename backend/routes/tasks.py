from fastapi import APIRouter, HTTPException

from models.schemas import RescheduleTaskRequest, Task, TaskCompletionRequest, UpdateTaskRequest
from services import db
from services import state as state_module
from services.scheduler import validate_task_reschedule, validate_task_update_placement

router = APIRouter()


@router.post("/tasks")
def add_task(task: Task):
    state_module.assign_task_id(task)
    try:
        db.add_task(task, db_path=state_module.active_db_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc
    state_module.tasks.append(task)
    return {"message": "Task added successfully", "task": task}


@router.get("/tasks")
def get_tasks():
    return state_module.tasks


@router.put("/tasks/{task_id}")
def update_task(task_id: int, request: UpdateTaskRequest):
    existing_task = next((t for t in state_module.tasks if t.id == task_id), None)
    if existing_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    is_valid, conflict_reason = validate_task_update_placement(
        task_id=task_id,
        new_duration=request.duration,
        new_deadline=request.deadline,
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
    )

    try:
        db.update_task(updated_task, db_path=state_module.active_db_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc

    existing_task.name = request.name
    existing_task.difficulty = request.difficulty
    existing_task.duration = request.duration
    existing_task.importance = request.importance
    existing_task.deadline = request.deadline
    existing_task.completed = new_completed
    if new_completed and task_id in state_module.manual_placements:
        state_module.manual_placements.pop(task_id, None)

    return {"message": "Task updated successfully", "task": existing_task}


@router.patch("/tasks/{task_id}/completion")
def set_task_completion(task_id: int, request: TaskCompletionRequest):
    existing_task = next((t for t in state_module.tasks if t.id == task_id), None)
    if existing_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    new_completed = request.completed

    try:
        success = db.set_task_completion(
            task_id=task_id,
            completed=new_completed,
            db_path=state_module.active_db_path,
        )
        if not success:
            raise HTTPException(status_code=404, detail="Task not found")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc

    existing_task.completed = new_completed
    if new_completed and task_id in state_module.manual_placements:
        state_module.manual_placements.pop(task_id, None)

    return {
        "message": "Task marked as completed" if new_completed else "Task reopened",
        "task": existing_task,
        "completed": new_completed,
    }


@router.delete("/tasks")
def clear_tasks():
    try:
        db.clear_tasks(db_path=state_module.active_db_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc
    state_module.tasks.clear()
    state_module.manual_placements.clear()
    state_module.next_task_id = 1
    return {"message": "All tasks cleared"}


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int):
    for index, task in enumerate(state_module.tasks):
        if task.id == task_id:
            try:
                db.delete_task(task_id, db_path=state_module.active_db_path)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc
            del state_module.tasks[index]
            state_module.manual_placements.pop(task_id, None)
            return {"message": f"Task {task_id} deleted successfully"}
    raise HTTPException(status_code=404, detail="Task not found")


@router.post("/tasks/{task_id}/reschedule")
def reschedule_task(task_id: int, request: RescheduleTaskRequest):
    is_valid, error_msg, start_min, end_min = validate_task_reschedule(
        task_id, request.date, request.start_time
    )
    if not is_valid:
        raise HTTPException(status_code=400, detail=error_msg)

    try:
        db.save_manual_placement(
            task_id, request.date, request.start_time, db_path=state_module.active_db_path
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc

    state_module.manual_placements[task_id] = {
        "date": request.date,
        "start_time": request.start_time,
    }
    return {
        "message": f"Task {task_id} successfully rescheduled to {request.date} at {request.start_time}",
        "task_id": task_id,
        "date": str(request.date),
        "start_time": request.start_time,
        "end_time": state_module.minutes_to_time(end_min),
    }


