import logging

from fastapi import APIRouter, Depends, HTTPException

from ml.personalization import evaluate_model, train_model
from models.schemas import Feedback
from services import db
from services.insights import calculate_productivity_insights
from services.state import UserState, get_user_state

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/feedback")
def add_feedback(feedback: Feedback, user_state: UserState = Depends(get_user_state)):
    try:
        saved_feedback = db.add_feedback(feedback, user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error recording feedback: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.feedback_data.append(saved_feedback)
    return {"message": "Feedback recorded successfully", "feedback": saved_feedback}


@router.get("/feedback")
def get_feedback(user_state: UserState = Depends(get_user_state)):
    return user_state.feedback_data


@router.delete("/feedback")
def clear_feedback(user_state: UserState = Depends(get_user_state)):
    try:
        db.clear_feedback(user_id=user_state.user_id, db_path=user_state.db_path)
    except Exception as exc:
        logger.error("Database error clearing feedback: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Database error: An internal database error occurred.",
        ) from exc
    user_state.feedback_data.clear()
    return {"message": "All feedback cleared"}


@router.get("/ml-status")
def get_ml_status(user_state: UserState = Depends(get_user_state)):
    model = train_model(user_state.feedback_data)
    feedback_count = len(user_state.feedback_data)
    eval_result = evaluate_model(user_state.feedback_data)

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
def get_ml_evaluation(user_state: UserState = Depends(get_user_state)):
    return evaluate_model(user_state.feedback_data)


@router.get("/productivity-insights")
@router.get("/feedback/insights")
def get_productivity_insights(user_state: UserState = Depends(get_user_state)):
    return calculate_productivity_insights(
        user_state.feedback_data,
        checkins=list(user_state.daily_checkins.values()),
    )
