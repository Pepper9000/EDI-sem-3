from fastapi import APIRouter, HTTPException

from ml.personalization import evaluate_model, train_model
from models.schemas import Feedback
from services import db
from services import state as state_module
from services.insights import calculate_productivity_insights

router = APIRouter()


@router.post("/feedback")
def add_feedback(feedback: Feedback):
    try:
        db.add_feedback(feedback, db_path=state_module.active_db_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc
    state_module.feedback_data.append(feedback)
    return {"message": "Feedback recorded successfully", "feedback": feedback}


@router.get("/feedback")
def get_feedback():
    return state_module.feedback_data


@router.delete("/feedback")
def clear_feedback():
    try:
        db.clear_feedback(db_path=state_module.active_db_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc
    state_module.feedback_data.clear()
    return {"message": "All feedback cleared"}


@router.get("/ml-status")
def get_ml_status():
    model = train_model()
    feedback_count = len(state_module.feedback_data)
    eval_result = evaluate_model(state_module.feedback_data)

    if model is not None:
        return {
            "status": "ready",
            "feedback_records": feedback_count,
            "model_status": "Ready",
            "learning_signal": "Task completion prediction",
            "message": "The current model can use feedback to predict whether a task is likely to be completed.",
            "can_train": True,
            "can_evaluate": eval_result["evaluation_status"] == "evaluated",
            "evaluation_status": eval_result["evaluation_status"],
        }

    return {
        "status": "collecting_feedback",
        "feedback_records": feedback_count,
        "model_status": "Collecting feedback",
        "learning_signal": "Task completion prediction",
        "message": "Collecting feedback. The model needs more varied feedback before training.",
        "can_train": False,
        "can_evaluate": False,
        "evaluation_status": eval_result["evaluation_status"],
    }


@router.get("/ml/evaluation")
def get_ml_evaluation():
    return evaluate_model(state_module.feedback_data)


@router.get("/productivity-insights")
@router.get("/feedback/insights")
def get_productivity_insights():
    return calculate_productivity_insights(state_module.feedback_data)
