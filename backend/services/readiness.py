from typing import Any


def calculate_readiness(
    energy: int | None = None,
    sleep_hours: float | None = None,
    sleep_quality: int | None = None,
) -> dict[str, Any]:
    """Calculate a 0-100 planning-readiness estimate from available check-in inputs.

    Formula and Rationale:
    ----------------------
    1. Energy Component (0-100):
       Self-reported energy (1-5) scaled linearly: (energy - 1) / 4 * 100.
       Direct indicator of subjective subjective vigor and motivation.

    2. Sleep Duration Component (0-100):
       Optimal adult sleep duration is 7.0-9.0 hours (score 100).
       Mild sleep debt (6.0-7.0h) scales from 70 to 100.
       Moderate sleep debt (5.0-6.0h) scales from 40 to 70.
       Severe sleep deprivation (<5.0h) scales linearly from 0 to 40.
       Oversleep (>9.0h) tapers down gently (down to 60 at 12h) to reflect potential grogginess.

    3. Sleep Quality Component (0-100):
       Self-reported restorative quality (1-5) scaled linearly: (quality - 1) / 4 * 100.

    Weights by Data Availability:
    -----------------------------
    - Complete check-in (Energy + Duration + Quality):
      Energy 40%, Duration 35%, Quality 25%.
    - Energy + Duration only:
      Energy 55%, Duration 45%.
    - Energy + Quality only:
      Energy 60%, Quality 40%.
    - Energy only:
      Energy 100%.
    - Sleep fields only without energy:
      Duration 60%, Quality 40% (or 100% of single supplied metric).

    Limitations:
    ------------
    This readiness score is an unvalidated planning heuristic, not a medical
    measurement or scientifically validated prediction of cognitive performance.
    """
    sub_scores: dict[str, float] = {}
    components: dict[str, dict[str, Any]] = {}
    available_inputs: list[str] = []
    missing_inputs: list[str] = []

    # 1. Energy
    if energy is not None:
        e_clamped = max(1, min(5, energy))
        e_score = round(((e_clamped - 1) / 4.0) * 100.0, 1)
        sub_scores["energy"] = e_score
        components["energy"] = {"value": e_clamped, "score": e_score}
        available_inputs.append("energy")
    else:
        missing_inputs.append("energy")

    # 2. Sleep Hours
    if sleep_hours is not None:
        h = max(0.0, min(24.0, float(sleep_hours)))
        if 7.0 <= h <= 9.0:
            h_score = 100.0
        elif 6.0 <= h < 7.0:
            h_score = 70.0 + (h - 6.0) * 30.0
        elif 5.0 <= h < 6.0:
            h_score = 40.0 + (h - 5.0) * 30.0
        elif h < 5.0:
            h_score = max(0.0, h * 8.0)
        elif 9.0 < h <= 12.0:
            h_score = max(60.0, 100.0 - (h - 9.0) * 13.33)
        else:
            h_score = 50.0
        h_score = round(h_score, 1)
        sub_scores["sleep_hours"] = h_score
        components["sleep_hours"] = {"value": h, "score": h_score}
        available_inputs.append("sleep_hours")
    else:
        missing_inputs.append("sleep_hours")

    # 3. Sleep Quality
    if sleep_quality is not None:
        q_clamped = max(1, min(5, sleep_quality))
        q_score = round(((q_clamped - 1) / 4.0) * 100.0, 1)
        sub_scores["sleep_quality"] = q_score
        components["sleep_quality"] = {"value": q_clamped, "score": q_score}
        available_inputs.append("sleep_quality")
    else:
        missing_inputs.append("sleep_quality")

    if not available_inputs:
        return {
            "score": None,
            "level": "unknown",
            "is_complete": False,
            "available_inputs": [],
            "missing_inputs": ["energy", "sleep_hours", "sleep_quality"],
            "components": {},
            "summary": "No readiness data recorded for this date.",
            "formula_description": "Composite heuristic combining energy (40%), sleep duration (35%), and sleep quality (25%) when available.",
            "limitation_note": "This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.",
            "disclaimer": "This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.",
        }

    # Assign weights
    weights: dict[str, float] = {}
    is_complete = len(available_inputs) == 3

    if is_complete:
        weights = {"energy": 0.40, "sleep_hours": 0.35, "sleep_quality": 0.25}
    elif "energy" in sub_scores and "sleep_hours" in sub_scores:
        weights = {"energy": 0.55, "sleep_hours": 0.45}
    elif "energy" in sub_scores and "sleep_quality" in sub_scores:
        weights = {"energy": 0.60, "sleep_quality": 0.40}
    elif "energy" in sub_scores:
        weights = {"energy": 1.0}
    elif "sleep_hours" in sub_scores and "sleep_quality" in sub_scores:
        weights = {"sleep_hours": 0.60, "sleep_quality": 0.40}
    elif "sleep_hours" in sub_scores:
        weights = {"sleep_hours": 1.0}
    elif "sleep_quality" in sub_scores:
        weights = {"sleep_quality": 1.0}

    # Record weight into components
    for key, weight in weights.items():
        if key in components:
            components[key]["weight"] = weight

    raw_score = sum(sub_scores[k] * weights[k] for k in weights)
    score = max(0, min(100, int(round(raw_score))))

    if score >= 70:
        level = "high"
    elif score >= 40:
        level = "moderate"
    else:
        level = "low"

    # Construct descriptive summary
    if is_complete:
        summary = (
            f"Readiness is {level} ({score}/100) based on {sleep_hours}h sleep, "
            f"sleep quality {sleep_quality}/5, and energy {energy}/5."
        )
    elif "energy" in sub_scores and len(available_inputs) == 1:
        summary = (
            f"Readiness is {level} ({score}/100) based on reported energy {energy}/5. "
            "Sleep duration and quality were not recorded."
        )
    else:
        parts = []
        if energy is not None:
            parts.append(f"energy {energy}/5")
        if sleep_hours is not None:
            parts.append(f"{sleep_hours}h sleep")
        if sleep_quality is not None:
            parts.append(f"quality {sleep_quality}/5")
        missing_str = ", ".join(m.replace("_", " ") for m in missing_inputs)
        summary = (
            f"Partial check-in: readiness is {level} ({score}/100) based on {', '.join(parts)}. "
            f"Missing inputs: {missing_str}."
        )

    return {
        "score": score,
        "level": level,
        "is_complete": is_complete,
        "available_inputs": available_inputs,
        "missing_inputs": missing_inputs,
        "components": components,
        "summary": summary,
        "formula_description": "Composite heuristic combining energy (40%), sleep duration (35%), and sleep quality (25%) when available.",
        "limitation_note": "This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.",
        "disclaimer": "This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.",
    }
