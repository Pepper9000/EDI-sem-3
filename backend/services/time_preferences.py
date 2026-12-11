"""Smooth time-of-day productivity preferences and Bayesian feedback adaptation.

Default behavior uses a continuous C-infinity curve over local waking time:
- Gently discourages immediate post-wake early-morning slots after ``start_of_day``.
- Prefers reasonable daytime (~10:45) and afternoon (~15:00) focus hours.
- Tapers softly near evening cutoff without hard-banning any waking hour.

When real task completion/feedback timestamps exist (>= 3 observations),
a Gaussian kernel smoother blended via Bayesian shrinkage (prior weight = 6.0)
gradually adapts time-of-day scores toward the user's observed productivity without
overreacting to isolated records or inventing missing data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any

MIN_OBSERVATIONS_FOR_ADAPTATION = 3
PRIOR_WEIGHT = 6.0
KERNEL_BANDWIDTH_HOURS = 1.5


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def default_time_of_day_score(
    minute_of_day: float,
    day_start_min: int = 360,
    cutoff_min: int = 1320,
) -> float:
    """Compute a smooth default time-of-day preference score in [-1.0, +1.0]."""
    hour = minute_of_day / 60.0
    hours_since_wake = max(0.0, (minute_of_day - day_start_min) / 60.0)

    # Smooth post-wake warm-up penalty immediately after start_of_day
    wake_ramp_penalty = -0.85 * math.exp(-((hours_since_wake / 1.35) ** 2))

    # Broad daytime morning + afternoon productivity bell
    morning_focus = 0.65 * math.exp(-(((hour - 10.75) / 2.2) ** 2))
    afternoon_focus = 0.55 * math.exp(-(((hour - 15.0) / 2.5) ** 2))

    # Gentle late-evening taper approaching bedtime/cutoff
    cutoff_hour = max(17.0, cutoff_min / 60.0)
    taper_center = max(18.5, cutoff_hour - 1.75)
    evening_taper = -0.35 / (1.0 + math.exp(-(hour - taper_center) * 1.4))

    return round(_clamp(wake_ramp_penalty + morning_focus + afternoon_focus + evening_taper), 4)


def _parse_hhmm_to_hour(value: str | None) -> float | None:
    if not value or not isinstance(value, str) or ":" not in value:
        return None
    try:
        parts = value.strip().split(":")
        h = int(parts[0])
        m = int(parts[1])
        if 0 <= h < 24 and 0 <= m < 60:
            return h + m / 60.0
    except (ValueError, IndexError):
        return None
    return None


def _parse_iso_to_local_hour(raw_ts: str | None) -> float | None:
    if not raw_ts or not isinstance(raw_ts, str):
        return None
    cleaned = raw_ts.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.hour + dt.minute / 60.0


def _score_feedback_observation(fb: Any) -> float:
    status = getattr(fb, "completion_status", None)
    if status == "completed" or (status is None and getattr(fb, "completed", False)):
        base = 0.55
    elif status == "partial":
        base = -0.15
    else:
        base = -0.70

    rating = getattr(fb, "rating", None)
    if rating is not None:
        base += ((float(rating) - 3.0) / 2.0) * 0.35

    on_time = getattr(fb, "on_time", None)
    if on_time is True:
        base += 0.15
    elif on_time is False:
        base -= 0.20

    timing = getattr(fb, "timing_feedback", None)
    if timing == "good_time":
        base += 0.35
    elif timing in ("too_early", "too_late"):
        base -= 0.40

    energy_impact = getattr(fb, "energy_impact", None)
    if energy_impact == "energized":
        base += 0.15
    elif energy_impact == "drained":
        base -= 0.15

    return _clamp(base)


def extract_feedback_time_observations(
    feedback_data: list[Any],
    tasks: list[Any] | None = None,
    manual_placements: dict[int, dict[str, Any]] | None = None,
) -> list[tuple[float, float]]:
    """Extract genuine (local_hour, score) pairs from feedback and task records without inventing times."""
    task_by_id = {t.id: t for t in (tasks or []) if getattr(t, "id", None) is not None}
    placements = manual_placements or {}
    observations: list[tuple[float, float]] = []

    for fb in feedback_data or []:
        hour: float | None = _parse_hhmm_to_hour(getattr(fb, "scheduled_start_time", None))
        t_id = getattr(fb, "task_id", None)
        if hour is None and t_id is not None and t_id in placements:
            hour = _parse_hhmm_to_hour(placements[t_id].get("start_time"))
        if hour is None and t_id is not None and t_id in task_by_id:
            hour = _parse_iso_to_local_hour(getattr(task_by_id[t_id], "completed_at", None))
        if hour is None:
            hour = _parse_iso_to_local_hour(getattr(fb, "created_at", None))
        if hour is None:
            continue

        obs_score = _score_feedback_observation(fb)
        observations.append((hour, obs_score))

    return observations


@dataclass
class TimePreferenceProfile:
    day_start_min: int
    cutoff_min: int
    observations: list[tuple[float, float]]
    adaptive_active: bool

    def components_at(self, minute_of_day: float) -> tuple[float, float, float]:
        """Return (blended_score, default_score, blend_weight) at minute_of_day."""
        prior = default_time_of_day_score(
            minute_of_day,
            day_start_min=self.day_start_min,
            cutoff_min=self.cutoff_min,
        )
        if not self.adaptive_active or not self.observations:
            return prior, prior, 0.0

        query_hour = minute_of_day / 60.0
        weighted_sum = 0.0
        weight_total = 0.0
        for obs_hour, obs_score in self.observations:
            dist = abs(query_hour - obs_hour)
            w = math.exp(-0.5 * ((dist / KERNEL_BANDWIDTH_HOURS) ** 2))
            if w < 1e-4:
                continue
            weighted_sum += w * obs_score
            weight_total += w

        if weight_total <= 0.0:
            return prior, prior, 0.0

        observed_mean = weighted_sum / weight_total
        blend = weight_total / (weight_total + PRIOR_WEIGHT)
        blended = _clamp(prior * (1.0 - blend) + observed_mean * blend)
        return round(blended, 4), prior, round(blend, 4)

    def score_interval(self, start_min: int, end_min: int) -> float:
        mid = (start_min + end_min) / 2.0
        score, _, _ = self.components_at(mid)
        return score

    def summary(self) -> dict[str, Any]:
        sample_count = len(self.observations)
        peak_hour: str | None = None
        if self.adaptive_active and self.day_start_min < self.cutoff_min:
            best_m = max(
                range(self.day_start_min, self.cutoff_min, 30),
                key=lambda m: self.components_at(m)[0],
            )
            h, m = divmod(best_m, 60)
            peak_hour = f"{h:02d}:{m:02d}"
        return {
            "mode": "adaptive" if self.adaptive_active else "default",
            "sample_size": sample_count,
            "minimum_samples_required": MIN_OBSERVATIONS_FOR_ADAPTATION,
            "peak_preferred_time": peak_hour,
        }


def build_time_of_day_preference_profile(user_state: Any) -> TimePreferenceProfile:
    day_start_min, cutoff_min = user_state.get_waking_day_bounds()
    observations = extract_feedback_time_observations(
        feedback_data=getattr(user_state, "feedback_data", []),
        tasks=getattr(user_state, "tasks", []),
        manual_placements=getattr(user_state, "manual_placements", {}),
    )
    return TimePreferenceProfile(
        day_start_min=day_start_min,
        cutoff_min=cutoff_min,
        observations=observations,
        adaptive_active=len(observations) >= MIN_OBSERVATIONS_FOR_ADAPTATION,
    )
