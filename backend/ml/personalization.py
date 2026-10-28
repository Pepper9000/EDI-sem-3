"""Personalization and task completion probability estimation for DayPlan.

Model Specification:
- Pipeline: StandardScaler -> LogisticRegression(max_iter=1000)
- Features: [energy (1-5), difficulty (1-5), duration (>0 minutes)]
- Target: binary completion (1 if completed, 0 if skipped or partial)

Note on Energy Quantities:
- Training: 'feedback.energy' is the user's subjective reported energy (1-5)
  recorded when logging feedback.
- Inference: 'effective_energy' is the composite tri-factor estimate (1-5)
  combining current manual energy, circadian rhythm, and wearable metrics.
  Both quantities share the 1-5 integer scale and represent physical/mental
  vigor, but effective_energy incorporates biological state unavailable in
  raw manual logs.
"""

from typing import Any
import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, brier_score_loss
from sklearn.model_selection import LeaveOneOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from services import state as state_module


def train_model(feedback_data: list | None = None) -> Pipeline | None:
    """Train a scaled Logistic Regression pipeline on feedback data.

    Returns:
        Pipeline with StandardScaler and LogisticRegression, or None if
        training conditions are not met (at least 4 records and 2 distinct classes).
    """
    data = feedback_data if feedback_data is not None else state_module.get_user_state().feedback_data
    if len(data) < 4:
        return None

    X = []
    y = []
    for feedback in data:
        X.append([float(feedback.energy), float(feedback.difficulty), float(feedback.duration)])
        y.append(1 if feedback.completed else 0)

    if len(set(y)) < 2:
        return None

    pipeline = Pipeline([
        ("scaler", StandardScaler()),
        ("classifier", LogisticRegression(max_iter=1000)),
    ])
    pipeline.fit(X, y)
    return pipeline


def evaluate_model(feedback_data: list | None = None) -> dict[str, Any]:
    """Evaluate the personalization pipeline using Leave-One-Out Cross-Validation (LOOCV).

    Evaluation is gated by strict eligibility requirements:
    - At least 10 usable feedback records.
    - At least 2 examples of both positive (completed) and negative (not completed) classes.

    Returns:
        Structured evaluation dictionary containing sample size, class distribution,
        Brier scores, accuracies, and honest status/limitations.
    """
    data = feedback_data if feedback_data is not None else state_module.get_user_state().feedback_data
    total_records = len(data)

    y_all = [1 if f.completed else 0 for f in data]
    pos_count = sum(1 for label in y_all if label == 1)
    neg_count = sum(1 for label in y_all if label == 0)

    if total_records < 10:
        return {
            "evaluation_status": "insufficient_sample",
            "data_status": "insufficient_sample",
            "sample_size": total_records,
            "positive_class_count": pos_count,
            "negative_class_count": neg_count,
            "class_distribution": {"completed": pos_count, "not_completed": neg_count},
            "model_brier_score": None,
            "baseline_brier_score": None,
            "model_accuracy": None,
            "baseline_accuracy": None,
            "model_balanced_accuracy": None,
            "baseline_balanced_accuracy": None,
            "brier_score_improved": None,
            "message": (
                f"Insufficient feedback records for offline evaluation. "
                f"A minimum sample size of 10 records is required (currently {total_records})."
            ),
            "limitations": (
                "Evaluation requires at least 10 records and at least two examples of each completion "
                "class to support Leave-One-Out Cross-Validation without zero-variance training folds."
            ),
        }

    if pos_count < 2 or neg_count < 2:
        return {
            "evaluation_status": "insufficient_class_diversity",
            "data_status": "insufficient_class_diversity",
            "sample_size": total_records,
            "positive_class_count": pos_count,
            "negative_class_count": neg_count,
            "class_distribution": {"completed": pos_count, "not_completed": neg_count},
            "model_brier_score": None,
            "baseline_brier_score": None,
            "model_accuracy": None,
            "baseline_accuracy": None,
            "model_balanced_accuracy": None,
            "baseline_balanced_accuracy": None,
            "brier_score_improved": None,
            "message": (
                f"Insufficient class diversity for offline evaluation. "
                f"At least 2 completed and 2 not-completed records are required "
                f"(currently {pos_count} completed, {neg_count} not completed)."
            ),
            "limitations": (
                "Leave-One-Out cross-validation requires multiple examples of each class "
                "to ensure both classes remain present when individual observations are held out."
            ),
        }

    X = np.array(
        [[float(f.energy), float(f.difficulty), float(f.duration)] for f in data],
        dtype=float,
    )
    y = np.array(y_all, dtype=int)

    loo = LeaveOneOut()
    y_true: list[int] = []
    model_probs: list[float] = []
    model_preds: list[int] = []
    baseline_probs: list[float] = []
    baseline_preds: list[int] = []

    for train_idx, test_idx in loo.split(X):
        X_train, X_test = X[train_idx], X[test_idx]
        y_train, y_test = y[train_idx], y[test_idx]

        # Pipeline fitted strictly on train_idx
        pipeline = Pipeline([
            ("scaler", StandardScaler()),
            ("classifier", LogisticRegression(max_iter=1000)),
        ])
        pipeline.fit(X_train, y_train)

        # Baseline fitted strictly on same train_idx
        dummy = DummyClassifier(strategy="prior")
        dummy.fit(X_train, y_train)

        m_prob = _get_positive_class_probability(pipeline, X_test)
        m_pred = int(pipeline.predict(X_test)[0])

        b_prob = _get_positive_class_probability(dummy, X_test)
        b_pred = int(dummy.predict(X_test)[0])

        y_true.append(int(y_test[0]))
        model_probs.append(m_prob)
        model_preds.append(m_pred)
        baseline_probs.append(b_prob)
        baseline_preds.append(b_pred)

    model_brier = float(brier_score_loss(y_true, model_probs))
    baseline_brier = float(brier_score_loss(y_true, baseline_probs))
    model_acc = float(accuracy_score(y_true, model_preds))
    baseline_acc = float(accuracy_score(y_true, baseline_preds))
    model_bal_acc = float(balanced_accuracy_score(y_true, model_preds))
    baseline_bal_acc = float(balanced_accuracy_score(y_true, baseline_preds))

    brier_improved = model_brier < baseline_brier

    return {
        "evaluation_status": "evaluated",
        "data_status": "sufficient_sample",
        "sample_size": total_records,
        "positive_class_count": pos_count,
        "negative_class_count": neg_count,
        "class_distribution": {"completed": pos_count, "not_completed": neg_count},
        "model_brier_score": round(model_brier, 4),
        "baseline_brier_score": round(baseline_brier, 4),
        "model_accuracy": round(model_acc, 4),
        "baseline_accuracy": round(baseline_acc, 4),
        "model_balanced_accuracy": round(model_bal_acc, 4),
        "baseline_balanced_accuracy": round(baseline_bal_acc, 4),
        "brier_score_improved": brier_improved,
        "message": (
            f"Evaluated on {total_records} records using Leave-One-Out Cross-Validation. "
            f"Model Brier score: {round(model_brier, 4)} vs Baseline Brier score: {round(baseline_brier, 4)}."
        ),
        "limitations": (
            "Evaluation reflects Leave-One-Out Cross-Validation on past observational feedback. "
            "A lower Brier score indicates better empirical probability calibration on recorded data, "
            "but does not guarantee generalization across changing user habits or tasks."
        ),
    }


def _get_positive_class_probability(estimator, X_record: np.ndarray) -> float:
    probs = estimator.predict_proba(X_record)[0]
    classes = list(estimator.classes_)
    if 1 in classes:
        return float(probs[classes.index(1)])
    return 0.0
