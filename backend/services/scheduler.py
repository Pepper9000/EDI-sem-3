from datetime import date, datetime, timedelta
from typing import Any

from ml.personalization import train_model
from models.schemas import DEFAULT_CONTINUOUS_WORK_MINUTES, DEFAULT_RECOVERY_BREAK_MINUTES
from services.readiness import calculate_readiness
from services.state import UserState, get_user_state
from services.time_preferences import build_time_of_day_preference_profile


def _local_now() -> datetime:
    return datetime.now()


def _ceil_to_quarter_hour(now: datetime) -> int:
    minute_of_day = now.hour * 60 + now.minute
    if now.second or now.microsecond:
        minute_of_day += 1
    return ((minute_of_day + 14) // 15) * 15


def _manual_work_plan(start_minute: int, duration: int, work_limit: int, break_minutes: int):
    """Split a fixed manual task into work sections with explicit recovery gaps."""
    sections: list[tuple[int, int]] = []
    breaks: list[tuple[int, int]] = []
    remaining = duration
    cursor = start_minute
    while remaining > 0:
        work = min(remaining, work_limit)
        sections.append((cursor, cursor + work))
        cursor += work
        remaining -= work
        if remaining > 0:
            breaks.append((cursor, cursor + break_minutes))
            cursor += break_minutes
    return sections, breaks


def validate_task_reschedule(
    task_id: int,
    target_date: date,
    start_time: str,
    user_state: UserState | None = None,
) -> tuple[bool, str | None, int, int]:
    state = user_state or get_user_state()
    task = next((t for t in state.tasks if t.id == task_id), None)
    if task is None:
        return False, "Task not found.", 0, 0
    if task.completed:
        return False, "Cannot reschedule a completed task.", 0, 0

    planning_start = _local_now().date()
    horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]

    if target_date < planning_start or target_date > horizon_dates[-1]:
        return (
            False,
            f"Proposed date {target_date} is outside the strict seven-day planning horizon ({planning_start} to {horizon_dates[-1]}).",
            0,
            0,
        )

    try:
        start_min = state.time_to_minutes(start_time)
    except Exception:
        return False, "Invalid start time format. Use HH:MM.", 0, 0

    if start_min % 15 != 0:
        return False, "Proposed start time must be aligned to 15-minute increments.", 0, 0

    if target_date == planning_start:
        earliest_start = _ceil_to_quarter_hour(_local_now())
        if start_min < earliest_start:
            return (
                False,
                f"Cannot schedule a task in the past. Choose a start time at or after {state.minutes_to_time(earliest_start)}.",
                0,
                0,
            )

    if task.deadline is not None and target_date > task.deadline:
        return (
            False,
            f"Cannot schedule task after its deadline ({task.deadline}).",
            0,
            0,
        )

    occurrence_date = getattr(task, "occurrence_date", None)
    if occurrence_date is not None and target_date != occurrence_date:
        return (
            False,
            f"Recurring occurrence can only be placed on its scheduled date ({occurrence_date}).",
            0,
            0,
        )

    _sections, breaks = _manual_work_plan(
        start_min, task.duration, state.continuous_work_minutes, state.recovery_break_minutes
    )
    end_min = start_min + task.duration + sum(e - s for s, e in breaks)
    day_start, cutoff = state.get_waking_day_bounds()
    if start_min < day_start:
        return (
            False,
            f"Proposed start time {start_time} is before your {state.start_of_day} start of day.",
            0,
            0,
        )
    if end_min > cutoff:
        return (
            False,
            f"Task ends at {state.minutes_to_time(end_min)}, which exceeds the {state.end_of_day} cutoff.",
            0,
            0,
        )

    if not state.interval_is_available(start_min, end_min, target_date):
        return (
            False,
            "Proposed time slot conflicts with a busy block or falls outside waking-day bounds.",
            0,
            0,
        )

    # Check overlaps against other tasks on target_date
    saved_placement = state.manual_placements.pop(task_id, None)
    try:
        schedule_payload = generate_schedule_payload(user_state=state)
        target_day = next(
            (day for day in schedule_payload["days"] if day["date"] == str(target_date)),
            None,
        )
        if target_day:
            for item in target_day["schedule"]:
                if (
                    item.get("type") == "task"
                    and item.get("is_manual") is True
                    and item.get("task_id") != task_id
                ):
                    o_start = item["start_minute"]
                    o_end = item["end_minute"]
                    if start_min < o_end and end_min > o_start:
                        return (
                            False,
                            f"Proposed slot ({start_time} - {state.minutes_to_time(end_min)}) overlaps with task '{item['task']}' ({item['start_time']} - {item['end_time']}).",
                            0,
                            0,
                        )
    finally:
        if saved_placement is not None:
            state.manual_placements[task_id] = saved_placement

    return True, None, start_min, end_min


def validate_task_section_reschedule(
    task_id: int,
    section_index: int,
    source_date: date,
    source_start_time: str,
    target_date: date,
    target_start_time: str,
    user_state: UserState | None = None,
) -> tuple[bool, str | None, int, int]:
    state = user_state or get_user_state()
    task = next((item for item in state.tasks if item.id == task_id), None)
    if task is None or task.completed:
        return False, "Active task not found.", 0, 0
    horizon_start = _local_now().date()
    horizon = {horizon_start + timedelta(days=offset) for offset in range(7)}
    if target_date not in horizon:
        return False, "Selected section must stay inside the seven-day planning horizon.", 0, 0
    if task.deadline is not None and target_date > task.deadline:
        return False, f"Selected section would move past the task deadline ({task.deadline}).", 0, 0
    if task.occurrence_date is not None and target_date != task.occurrence_date:
        return False, f"Recurring occurrence can only stay on {task.occurrence_date}.", 0, 0
    try:
        start_min = state.time_to_minutes(target_start_time)
    except (ValueError, TypeError):
        return False, "Invalid start time. Use HH:MM.", 0, 0
    if start_min % 15:
        return False, "Start time must align to a 15-minute interval.", 0, 0
    if target_date == horizon_start and start_min < _ceil_to_quarter_hour(_local_now()):
        return False, "Cannot move a section to a time that has already passed.", 0, 0

    schedule = generate_schedule_payload(user_state=state)
    source_entry = next((
        entry
        for day in schedule["days"]
        if day["date"] == str(source_date)
        for entry in day["schedule"]
        if entry.get("type") == "task"
        and entry.get("task_id") == task_id
        and entry.get("session_index") == section_index
        and entry.get("start_time") == source_start_time
    ), None)
    if source_entry is None:
        return False, "The selected section has changed. Refresh the calendar and choose it again.", 0, 0
    duration = source_entry["duration"]
    if (
        source_entry.get("session_count", 1) <= 1
        and source_entry.get("total_duration", duration) <= duration
    ):
        return False, "This task has no separate sections to move.", 0, 0
    end_min = start_min + duration
    day_start, cutoff = state.get_waking_day_bounds()
    if start_min < day_start or end_min > cutoff:
        return False, "Selected section would fall outside your waking-day bounds.", start_min, end_min
    if duration > state.continuous_work_minutes:
        return False, "This section exceeds the continuous-work limit and cannot be moved without splitting it further.", start_min, end_min
    if not state.interval_is_available(start_min, end_min, target_date):
        return False, "Selected section conflicts with a busy block or falls outside available hours.", start_min, end_min

    day = next((item for item in schedule["days"] if item["date"] == str(target_date)), None)
    occupied = [entry for entry in (day or {}).get("schedule", []) if entry.get("type") == "task"]
    for other in occupied:
        if (
            other.get("task_id") == task_id
            and other.get("session_index") == section_index
            and other.get("date") == str(source_date)
            and other.get("start_time") == source_start_time
        ):
            continue
        if start_min < other["end_minute"] and end_min > other["start_minute"]:
            return False, f"Selected section would overlap '{other.get('task', 'another task')}'.", start_min, end_min

    planned = [
        (entry["start_minute"], entry["end_minute"], entry["duration"], False)
        for entry in occupied
        if not (
            entry.get("task_id") == task_id
            and entry.get("session_index") == section_index
            and entry.get("date") == str(source_date)
            and entry.get("start_time") == source_start_time
        )
    ]
    planned.append((start_min, end_min, duration, True))
    cluster_duration = 0
    previous_end = None
    for planned_start, planned_end, planned_duration, includes_moved in sorted(planned):
        if previous_end is None or planned_start - previous_end >= state.recovery_break_minutes:
            cluster_duration = planned_duration
        else:
            cluster_duration += planned_duration
        previous_end = max(previous_end or planned_end, planned_end)
        if includes_moved and cluster_duration > state.continuous_work_minutes:
            return False, "Moving this section would exceed the continuous-work limit without a recovery break.", start_min, end_min
    return True, None, start_min, end_min


def validate_task_update_placement(
    task_id: int,
    new_duration: int,
    new_deadline: date | None,
    user_state: UserState | None = None,
) -> tuple[bool, str | None]:
    state = user_state or get_user_state()
    placement = state.manual_placements.get(task_id)
    if not placement:
        return True, None

    p_date = placement.get("date")
    p_start_str = placement.get("start_time")
    if not p_date or not p_start_str:
        return True, None

    # 1. Deadline check: placement date cannot be after the new deadline
    if new_deadline is not None and p_date > new_deadline:
        return (
            False,
            f"Cannot update task: new deadline ({new_deadline}) is before its manually placed slot on {p_date}.",
        )

    try:
        p_start_min = state.time_to_minutes(p_start_str)
    except Exception:
        return False, "Invalid manual placement start time."

    _sections, placement_breaks = _manual_work_plan(
        p_start_min, new_duration, state.continuous_work_minutes, state.recovery_break_minutes
    )
    p_end_min = p_start_min + new_duration + sum(e - s for s, e in placement_breaks)
    day_start, cutoff = state.get_waking_day_bounds()

    # 2. Waking-day bounds check: start_of_day .. end_of_day
    if p_start_min < day_start:
        return (
            False,
            f"Cannot update task: manually placed slot on {p_date} ({p_start_str}) starts before your {state.start_of_day} start of day.",
        )
    if p_end_min > cutoff:
        return (
            False,
            f"Cannot update task: with duration {new_duration}m, manually placed slot on {p_date} ends at {state.minutes_to_time(p_end_min)}, exceeding the {state.end_of_day} cutoff.",
        )

    # 3. Busy intervals & hard bounds check
    if not state.interval_is_available(p_start_min, p_end_min, p_date):
        return (
            False,
            f"Cannot update task: with duration {new_duration}m, manually placed slot on {p_date} ({p_start_str} - {state.minutes_to_time(p_end_min)}) conflicts with a busy block or waking-day bounds.",
        )

    # 4. Overlap with other manually placed tasks on the same date
    for other_id, other_placement in state.manual_placements.items():
        if other_id == task_id:
            continue
        if other_placement.get("date") != p_date:
            continue
        other_task = next((t for t in state.tasks if t.id == other_id), None)
        if not other_task:
            continue
        try:
            o_start = state.time_to_minutes(other_placement["start_time"])
            o_end = o_start + other_task.duration
            if p_start_min < o_end and p_end_min > o_start:
                return (
                    False,
                    f"Cannot update task: duration {new_duration}m causes manual placement ({p_start_str} - {state.minutes_to_time(p_end_min)}) to overlap with manually placed task '{other_task.name}' ({other_placement['start_time']} - {state.minutes_to_time(o_end)}).",
                )
        except Exception:
            continue

    return True, None


def build_task_explanation(
    task: Any,
    target_date: date,
    start_time: str,
    is_manual: bool,
    user_energy: int,
    effective_energy: int,
    urgency: int,
    probability: float,
    is_model_trained: bool,
    is_today: bool,
    has_busy_avoided: bool = False,
    readiness_info: dict | None = None,
    has_sleep_data: bool = False,
    preferred_hours_overlap: float | None = None,
    has_preferred_hours: bool = False,
    time_pref_score: float = 0.0,
    is_adaptive_pref: bool = False,
    is_early_morning: bool = False,
) -> str:
    if is_manual:
        return f"Manually placed at {start_time} on {target_date}. This placement was chosen manually by you."

    pref_clause = ""
    if has_preferred_hours and preferred_hours_overlap is not None:
        if preferred_hours_overlap >= 0.99:
            pref_clause = " inside your preferred hours"
        elif preferred_hours_overlap > 0.0:
            pref_clause = " partially inside your preferred hours"
        else:
            pref_clause = " outside your preferred hours within your waking-day schedule"

    if not is_today:
        parts = [
            f"Scheduled at {start_time} on {target_date}{pref_clause or ' within your waking-day schedule'} based on priority and capacity"
        ]
        if urgency >= 4 and task.deadline:
            parts.append(f"the task is approaching its deadline ({task.deadline})")
        elif task.importance >= 4:
            parts.append("the task has high priority")
        elif task.importance <= 2:
            parts.append("the task has lower priority")
        else:
            parts.append("the task has standard priority")
        if is_adaptive_pref and time_pref_score >= 0.25:
            parts.append("your past feedback shows stronger productivity around this time")
        elif is_early_morning and time_pref_score < 0.0:
            parts.append("early waking capacity was used to keep deadlines feasible")
        parts_str = ", ".join(parts)
        return f"{parts_str}, and energy readiness is unknown for future dates."

    # Today
    slot_desc = f"Scheduled at {start_time}{pref_clause or ' within your waking-day schedule'}"
    if has_busy_avoided:
        slot_desc += " avoiding busy commitments"

    factors = [slot_desc]

    if is_adaptive_pref and time_pref_score >= 0.25:
        factors.append("past feedback indicates higher productivity around this time of day")
    elif is_early_morning and time_pref_score < 0.0:
        factors.append("early waking capacity was needed alongside other commitments and deadlines")

    if urgency >= 4:
        if task.deadline:
            factors.append(f"the task is urgent (due {task.deadline})")
        else:
            factors.append("the task has urgent priority")
    elif task.importance >= 4:
        factors.append("the task has high priority")
    elif task.importance <= 2:
        factors.append("the task has lower priority")
    else:
        factors.append("the task has standard priority")

    # Readiness / Energy compatibility factor
    if has_sleep_data and readiness_info and readiness_info.get("score") is not None:
        r_score = readiness_info["score"]
        r_level = readiness_info["level"]
        if r_score >= 70 and task.difficulty >= 4:
            factors.append(f"your readiness score of {r_score}/100 ({r_level}) is well-suited for its difficulty of {task.difficulty}/5")
        elif r_score < 40 and task.difficulty >= 4:
            factors.append(f"scheduled to meet deadline and planning constraints despite lower readiness (score {r_score}/100 vs. difficulty {task.difficulty}/5)")
        elif r_score < 40 and task.difficulty <= 2:
            factors.append(f"your readiness score of {r_score}/100 ({r_level}) can accommodate this lighter task (difficulty {task.difficulty}/5)")
        else:
            factors.append(f"your readiness score of {r_score}/100 ({r_level}) aligns with its difficulty of {task.difficulty}/5")
    else:
        if abs(task.difficulty - user_energy) <= 1:
            factors.append(f"your reported energy level of {user_energy}/5 is compatible with its difficulty of {task.difficulty}/5")
        elif user_energy <= 2 and task.difficulty >= 4:
            factors.append(f"scheduled to meet deadline and planning constraints despite lower reported energy ({user_energy}/5 vs. difficulty {task.difficulty}/5)")
        elif user_energy >= 4 and task.difficulty <= 2:
            factors.append(f"your reported energy level of {user_energy}/5 can accommodate this lighter task (difficulty {task.difficulty}/5)")
        else:
            factors.append(f"your reported energy level of {user_energy}/5 aligns with its difficulty of {task.difficulty}/5")

    explanation = ", and ".join([", ".join(factors[:-1]), factors[-1]]) if len(factors) > 1 else factors[0]
    explanation += "."

    if is_model_trained:
        if probability >= 0.7:
            explanation += f" Past feedback indicates a high completion likelihood ({int(round(probability * 100))}%)."
        elif probability < 0.4:
            explanation += f" Past feedback suggests completion may be challenging ({int(round(probability * 100))}% likelihood)."

    return explanation


def get_free_contiguous_chunks(
    candidate_date: date,
    reserved_intervals: list[tuple[int, int]] | None,
    cutoff: int,
    user_state: UserState | None = None,
    not_before: int = 0,
) -> list[tuple[int, int]]:
    """Returns sorted non-overlapping (start_minute, end_minute) free contiguous intervals."""
    state = user_state or get_user_state()
    free_intervals = state.get_free_intervals(candidate_date)
    if not free_intervals:
        return []

    reserved = sorted(reserved_intervals or [])
    chunks: list[tuple[int, int]] = []

    for win_start, win_end in free_intervals:
        effective_start = max(win_start, not_before)
        effective_end = min(win_end, cutoff)
        if effective_start >= effective_end:
            continue

        overlapping: list[tuple[int, int]] = []
        for r_start, r_end in reserved:
            if r_end > effective_start and r_start < effective_end:
                overlapping.append((max(effective_start, r_start), min(effective_end, r_end)))

        cursor = effective_start
        for o_start, o_end in sorted(overlapping):
            if o_start > cursor:
                chunks.append((cursor, o_start))
            cursor = max(cursor, o_end)
        if cursor < effective_end:
            chunks.append((cursor, effective_end))

    return [c for c in chunks if c[1] > c[0]]


MIN_SESSION_DURATION = 30


def _reserve_recovery_chunks(
    free_chunks: list[tuple[int, int]],
    manual_intervals: list[tuple[int, int]] | None = None,
    continuous_work_limit_minutes: int = DEFAULT_CONTINUOUS_WORK_MINUTES,
    recovery_break_minutes: int = DEFAULT_RECOVERY_BREAK_MINUTES,
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    events = (
        [(start, end, "free") for start, end in free_chunks]
        + [(start, end, "manual") for start, end in (manual_intervals or [])]
    )
    events.sort(key=lambda event: (event[0], event[1], event[2]))

    work_chunks: list[tuple[int, int]] = []
    recovery_breaks: list[tuple[int, int]] = []
    work_streak = 0
    previous_end: int | None = None

    for event_index, (start, end, event_type) in enumerate(events):
        if previous_end is not None and start - previous_end >= recovery_break_minutes:
            work_streak = 0

        if event_type == "manual":
            work_streak = min(
                continuous_work_limit_minutes,
                work_streak + end - start,
            )
            previous_end = end
            continue

        local_work: list[tuple[int, int]] = []
        local_breaks: list[tuple[int, int]] = []
        cursor = start
        streak = work_streak
        while cursor < end:
            if streak >= continuous_work_limit_minutes:
                if end - cursor < recovery_break_minutes:
                    break
                local_breaks.append((cursor, cursor + recovery_break_minutes))
                cursor += recovery_break_minutes
                streak = 0

            work_end = min(
                end,
                cursor + continuous_work_limit_minutes - streak,
            )
            if work_end > cursor:
                local_work.append((cursor, work_end))
                streak += work_end - cursor
                cursor = work_end

            if cursor < end and streak >= continuous_work_limit_minutes:
                if end - cursor < recovery_break_minutes:
                    break
                local_breaks.append((cursor, cursor + recovery_break_minutes))
                cursor += recovery_break_minutes
                streak = 0

        next_manual = next(
            (
                later
                for later in events[event_index + 1:]
                if later[2] == "manual" and later[0] - end < recovery_break_minutes
            ),
            None,
        )
        if (
            next_manual is not None
            and streak + next_manual[1] - next_manual[0] > continuous_work_limit_minutes
        ):
            break_start = end - recovery_break_minutes
            if break_start >= start:
                trimmed_work: list[tuple[int, int]] = []
                for work_start, work_end in local_work:
                    if work_end <= break_start:
                        trimmed_work.append((work_start, work_end))
                    elif work_start < break_start:
                        trimmed_work.append((work_start, break_start))
                local_work = trimmed_work
                local_breaks = [
                    interval
                    for interval in local_breaks
                    if interval[1] <= break_start or interval[0] >= end
                ]
                local_breaks.append((break_start, end))
                streak = 0
            else:
                local_work = []
                local_breaks = []
                streak = work_streak

        work_chunks.extend(local_work)
        recovery_breaks.extend(local_breaks)
        work_streak = streak
        previous_end = end

    return work_chunks, recovery_breaks


def _task_key(task: Any) -> tuple[str, int]:
    return ("id", task.id) if getattr(task, "id", None) is not None else ("obj", id(task))


def _task_occurrence_metadata(task: Any) -> dict[str, Any]:
    if getattr(task, "series_id", None) is None:
        return {}
    recurrence = getattr(task, "recurrence", None)
    return {
        "series_id": task.series_id,
        "occurrence_id": task.occurrence_id,
        "occurrence_date": str(task.occurrence_date) if task.occurrence_date else None,
        "recurrence": recurrence.model_dump(mode="json") if recurrence is not None else None,
    }


def _consume_chunk_interval(
    chunks: list[tuple[int, int]],
    chunk_index: int,
    alloc: int,
    start_minute: int | None = None,
) -> list[tuple[int, int]]:
    c_start, c_end = chunks[chunk_index]
    alloc_start = c_start if start_minute is None else start_minute
    alloc_end = alloc_start + alloc
    new_chunks = list(chunks)
    remaining = []
    if c_start < alloc_start:
        remaining.append((c_start, alloc_start))
    if alloc_end < c_end:
        remaining.append((alloc_end, c_end))
    new_chunks[chunk_index:chunk_index + 1] = remaining
    return new_chunks


def _allocate_in_chunks_sim(
    task_duration: int,
    chunks_by_date: dict[date, list[tuple[int, int]]],
    candidate_dates: list[date],
    min_session: int = MIN_SESSION_DURATION,
) -> tuple[int, dict[date, list[tuple[int, int]]]]:
    """Simulate allocating task_duration across candidate_dates using scheduler chunk rules."""
    sim_chunks = {d: list(chunks) for d, chunks in chunks_by_date.items()}
    remaining = task_duration

    for d in candidate_dates:
        if remaining <= 0:
            break
        day_chunks = sim_chunks.get(d, [])
        idx = 0
        while idx < len(day_chunks) and remaining > 0:
            c_start, c_end = day_chunks[idx]
            chunk_len = c_end - c_start
            if chunk_len <= 0:
                idx += 1
                continue

            if chunk_len >= remaining:
                alloc = remaining
            elif remaining > min_session and chunk_len >= min_session:
                alloc = chunk_len
                leftover = remaining - alloc
                if 0 < leftover < min_session and (remaining - min_session) >= min_session:
                    alloc = remaining - min_session
                if alloc < min_session:
                    idx += 1
                    continue
            else:
                idx += 1
                continue

            if c_start + alloc < c_end:
                day_chunks[idx] = (c_start + alloc, c_end)
            else:
                day_chunks.pop(idx)
            remaining -= alloc

    return task_duration - remaining, sim_chunks


def _is_edf_set_feasible(
    tasks_subset: list[Any],
    chunks_by_date: dict[date, list[tuple[int, int]]],
    horizon_dates: list[date],
    planning_start: date,
) -> bool:
    """Return True iff every task in tasks_subset can be completely scheduled on/before its deadline."""
    if not tasks_subset:
        return True

    sim_chunks = {d: list(chunks) for d, chunks in chunks_by_date.items()}
    ordered = sorted(
        tasks_subset,
        key=lambda t: (
            t.deadline,
            t.duration < MIN_SESSION_DURATION,
            -t.duration,
            t.id if getattr(t, "id", None) is not None else 0,
        ),
    )

    for task in ordered:
        if task.deadline is None or task.deadline < planning_start:
            return False
        feasible_d = _feasible_dates_for_task(task, horizon_dates, planning_start)
        allocated, sim_chunks = _allocate_in_chunks_sim(task.duration, sim_chunks, feasible_d)
        if allocated < task.duration:
            return False

    return True


def _usable_minutes_for_duration(
    task_duration: int,
    chunks_by_date: dict[date, list[tuple[int, int]]],
    candidate_dates: list[date],
    min_session: int = MIN_SESSION_DURATION,
) -> int:
    min_chunk = task_duration if task_duration <= min_session else min_session
    return sum(
        c_end - c_start
        for d in candidate_dates
        for c_start, c_end in chunks_by_date.get(d, [])
        if (c_end - c_start) >= min_chunk
    )


def _feasible_dates_for_task(
    task: Any,
    horizon_dates: list[date],
    planning_start: date,
) -> list[date]:
    occurrence_date = getattr(task, "occurrence_date", None)
    if occurrence_date is not None:
        return [
            target_date
            for target_date in horizon_dates
            if target_date == occurrence_date
            and (task.deadline is None or target_date <= task.deadline)
        ]
    if task.deadline is None:
        return list(horizon_dates)
    if task.deadline < planning_start:
        return []
    return [target_date for target_date in horizon_dates if target_date <= task.deadline]


def _compute_deadline_status_and_slack(
    task: Any,
    planning_start: date,
    horizon_end: date,
    scheduled_duration: int,
    indiv_slack: int | None,
    edf_slack: int | None,
    is_manual: bool = False,
) -> tuple[str, int | None]:
    if task.deadline is None:
        return "none", None
    if task.deadline < planning_start:
        return "missed", -task.duration
    if task.deadline > horizon_end:
        if scheduled_duration >= task.duration:
            return "on_track", None
        return "unknown", None

    if is_manual:
        slack = max(0, indiv_slack) if indiv_slack is not None else 0
        return ("tight" if slack <= 15 else "on_track"), slack

    if scheduled_duration >= task.duration:
        if indiv_slack is not None and edf_slack is not None:
            slack = min(indiv_slack, edf_slack)
        elif edf_slack is not None:
            slack = edf_slack
        else:
            slack = indiv_slack if indiv_slack is not None else 0
        slack = max(0, slack)
        return ("tight" if slack <= 15 else "on_track"), slack

    # Partially scheduled or completely unscheduled for current/future in-horizon deadline
    if indiv_slack is not None and edf_slack is not None:
        slack = min(indiv_slack, edf_slack)
    elif edf_slack is not None:
        slack = edf_slack
    elif indiv_slack is not None:
        slack = indiv_slack
    else:
        slack = -(task.duration - scheduled_duration)
    if slack >= 0:
        slack = -(task.duration - scheduled_duration)

    return "at_risk", slack


def _append_external_google_tasks(
    state: UserState,
    horizon_dates: list[date],
    days: list[dict],
    weekly_overview: list[dict],
    unscheduled_tasks: list[dict],
    *,
    include_fallback_unscheduled: bool = True,
) -> None:
    """Place fixed-time Google Tasks without reflow and optionally list unscheduled fallback tasks (e.g. when no availability exists)."""
    active_ext = [t for t in getattr(state, "external_tasks", []) if not t.completed]
    if not active_ext:
        return

    day_by_str = {day["date"]: day for day in days}
    overview_by_str = {item["date"]: item for item in weekly_overview}
    horizon_set = set(horizon_dates)

    for ext_task in active_ext:
        if (
            ext_task.time_precision == "fixed_time"
            and ext_task.scheduled_date in horizon_set
            and ext_task.scheduled_start_time
            and ext_task.scheduled_end_time
        ):
            s_min = state.time_to_minutes(ext_task.scheduled_start_time)
            e_min = state.time_to_minutes(ext_task.scheduled_end_time)
            dur = max(1, e_min - s_min)
            date_str = str(ext_task.scheduled_date)
            entry = {
                "task_id": ext_task.id,
                "task": ext_task.name,
                "original_task_name": ext_task.name,
                "difficulty": ext_task.difficulty,
                "importance": ext_task.importance,
                "duration": dur,
                "total_duration": dur,
                "session_index": 1,
                "session_count": 1,
                "deadline": str(ext_task.deadline) if ext_task.deadline else None,
                "deadline_status": "none",
                "deadline_slack_minutes": None,
                "start_time": ext_task.scheduled_start_time,
                "end_time": ext_task.scheduled_end_time,
                "date": date_str,
                "type": "task",
                "source": "google_tasks",
                "external_id": ext_task.external_id,
                "read_only": True,
                "time_precision": "fixed_time",
                "placement_source": "google_fixed",
                "is_edi_fallback": False,
                "explanation": "Fixed time imported from Google (read-only).",
                "reason": ["Fixed time imported from Google (read-only)."],
                "start_minute": s_min,
                "end_minute": e_min,
                "is_manual": False,
                "is_external": True,
            }
            day_obj = day_by_str.get(date_str)
            if day_obj is not None:
                scheduled_items = [it for it in day_obj["schedule"] if it.get("type") != "unscheduled"]
                unsched_items = [it for it in day_obj["schedule"] if it.get("type") == "unscheduled"]
                scheduled_items.append(entry)
                scheduled_items.sort(key=lambda it: it.get("start_minute", 9999))
                day_obj["schedule"] = scheduled_items + unsched_items
                day_obj["scheduled_minutes"] = day_obj.get("scheduled_minutes", 0) + dur
                ov_obj = overview_by_str.get(date_str)
                if ov_obj is not None:
                    ov_obj["tasks"].append({
                        "task_id": ext_task.id,
                        "name": ext_task.name,
                        "duration": dur,
                        "start_time": ext_task.scheduled_start_time,
                        "end_time": ext_task.scheduled_end_time,
                        "explanation": entry["explanation"],
                    })
                    ov_obj["scheduled_minutes"] = ov_obj.get("scheduled_minutes", 0) + dur
        elif include_fallback_unscheduled:
            reason_text = (
                "No availability windows configured for EDI fallback scheduling (Google Tasks API provides date-only due date without scheduled times)."
                if ext_task.time_precision == "date_only"
                else "No availability windows configured for EDI fallback scheduling (Google Tasks item has no scheduled time)."
            )
            unplaced_entry = {
                "task_id": ext_task.id,
                "task": ext_task.name,
                "difficulty": ext_task.difficulty,
                "importance": ext_task.importance,
                "duration": ext_task.duration,
                "total_duration": ext_task.duration,
                "deadline": str(ext_task.deadline) if ext_task.deadline else None,
                "deadline_status": "none",
                "deadline_slack_minutes": None,
                "type": "unscheduled",
                "source": "google_tasks",
                "external_id": ext_task.external_id,
                "read_only": True,
                "is_external": True,
                "time_precision": ext_task.time_precision,
                "placement_source": "edi_fallback",
                "is_edi_fallback": True,
                "reason": reason_text,
                "explanation": reason_text,
            }
            unscheduled_tasks.append(unplaced_entry)
            target_d = ext_task.deadline if (ext_task.deadline in horizon_set) else horizon_dates[0]
            day_obj = day_by_str.get(str(target_d))
            if day_obj is not None:
                day_obj["schedule"].append(unplaced_entry)
                day_obj["unscheduled_count"] = day_obj.get("unscheduled_count", 0) + 1


def _merged_work_streak(
    s_start: int,
    s_end: int,
    existing_work: list[tuple[int, int]],
    break_len: int,
) -> tuple[int, int, int]:
    """Return (cluster_start, cluster_end, active_work_minutes) containing [s_start, s_end)."""
    all_work = sorted([*existing_work, (s_start, s_end)])
    clusters: list[tuple[int, int, int]] = []
    for w_start, w_end in all_work:
        if clusters and (w_start - clusters[-1][1]) < break_len:
            prev_s, prev_e, prev_mins = clusters[-1]
            clusters[-1] = (prev_s, max(prev_e, w_end), prev_mins + (w_end - w_start))
        else:
            clusters.append((w_start, w_end, w_end - w_start))
    for c_s, c_e, c_mins in clusters:
        if c_s <= s_start and s_end <= c_e:
            return c_s, c_e, c_mins
    return s_start, s_end, (s_end - s_start)


def _rank_single_chunk_candidates(
    *,
    state: UserState,
    time_profile: Any,
    duration: int,
    candidate_dates: list[date],
    horizon_dates: list[date],
    chunks_by_date: dict[date, list[tuple[int, int]]],
    difficulty: int,
    is_urgent: bool,
    day_start_min: int,
    work_intervals_by_date: dict[date, list[tuple[int, int]]] | None = None,
) -> list[tuple[float, int, int, int, date]]:
    """Rank feasible contiguous slots across candidate_dates by Preferred Hours, smooth time-of-day/feedback, circadian energy, and urgency."""
    candidates: list[tuple[float, int, int, int, date]] = []
    work_map = work_intervals_by_date or {}
    work_limit = state.continuous_work_minutes
    break_len = state.recovery_break_minutes

    for candidate_date in candidate_dates:
        day_idx = horizon_dates.index(candidate_date)
        day_chunks = chunks_by_date.get(candidate_date, [])
        pref_windows = state.get_merged_availability_intervals(candidate_date)
        existing_work = work_map.get(candidate_date, [])

        for chunk_idx, (c_start, c_end) in enumerate(day_chunks):
            latest_start = c_end - duration
            if latest_start < c_start:
                continue

            slot_starts = {c_start}
            slot_starts.update(
                hour * 60
                for hour in range(c_start // 60 + 1, 24)
                if hour * 60 <= latest_start
            )
            for p_start, p_end in pref_windows:
                if c_start <= p_start <= latest_start:
                    slot_starts.add(p_start)
                aligned_end_start = p_end - duration
                if c_start <= aligned_end_start <= latest_start:
                    slot_starts.add(aligned_end_start)
            for _w_start, w_end in existing_work:
                after_break = w_end + break_len
                if c_start <= after_break <= latest_start:
                    slot_starts.add(after_break)

            for slot_start in sorted(slot_starts):
                slot_end = slot_start + duration
                if duration <= work_limit and existing_work:
                    _cs, _ce, streak_mins = _merged_work_streak(
                        slot_start, slot_end, existing_work, break_len
                    )
                    if streak_mins > work_limit:
                        continue
                pref_overlap = state.interval_preference_overlap(slot_start, slot_end, candidate_date)
                tod_score = time_profile.score_interval(slot_start, slot_end)

                circadian_bonus = 0.0
                if difficulty != 3:
                    circ_e = state.circadian_energy_for_hour(slot_start // 60)
                    if circ_e is not None:
                        fit_rating = state.energy_fit_score(
                            type("_T", (), {"difficulty": difficulty})(),
                            circ_e,
                        )
                        circadian_bonus = (fit_rating - 3.0) * 0.50

                urgency_day_term = (1.8 / (day_idx + 1)) if is_urgent else (-0.18 * day_idx)
                weekend_term = -0.50 if (candidate_date.weekday() >= 5 and not is_urgent) else 0.0
                daytime_anchor = day_start_min + 150
                early_tie = (
                    -0.07 * max(0.0, (slot_start - daytime_anchor) / 60.0)
                    if slot_start >= daytime_anchor
                    else 0.0
                )
                gap_before = slot_start - c_start
                is_after_mandatory_break = any(
                    w_end == c_start and slot_start == w_end + break_len
                    for _w_start, w_end in existing_work
                )
                fragment_penalty = 0.0
                if gap_before > 0 and not is_after_mandatory_break:
                    # Discourage middle-of-chunk Swiss-cheese holes unless justified by stronger regime gains;
                    # penalize unusable sliver gaps (< MIN_SESSION_DURATION) more strongly.
                    fragment_penalty = -0.90 if gap_before < MIN_SESSION_DURATION else -0.45

                merit = (
                    2.4 * pref_overlap
                    + 1.25 * tod_score
                    + circadian_bonus
                    + urgency_day_term
                    + weekend_term
                    + fragment_penalty
                    + early_tie
                )
                candidates.append((round(merit, 6), day_idx, slot_start, chunk_idx, candidate_date))

    candidates.sort(key=lambda c: (-c[0], c[1], c[2], c[3]))
    return candidates


def _schedule_edi_fallback_google_tasks(
    state: UserState,
    horizon_dates: list[date],
    planning_start: date,
    current_chunks_by_date: dict[date, list[tuple[int, int]]],
    day_reserved: dict[date, list[tuple[int, int]]],
    day_scheduled_tasks: dict[date, list[dict]],
    unscheduled_tasks: list[dict],
    unscheduled_by_date: dict[date, list[dict]],
    time_profile: Any | None = None,
) -> None:
    """Dynamically allocate date-only/unscheduled read-only Google Tasks via EDI flexible scheduling after local tasks."""
    fallback_tasks = sorted(
        (
            t for t in getattr(state, "external_tasks", [])
            if not t.completed and t.time_precision != "fixed_time"
        ),
        key=lambda t: (t.deadline is None, t.deadline or date.max, t.id or 0),
    )
    if not fallback_tasks:
        return

    active_profile = time_profile or build_time_of_day_preference_profile(state)
    day_start_min, _ = state.get_waking_day_bounds()
    has_preferred_hours = bool(state.availability_windows)
    horizon_end = horizon_dates[-1]
    horizon_set = set(horizon_dates)

    for ext_task in fallback_tasks:
        if ext_task.deadline is not None and ext_task.deadline < planning_start:
            missed_reason = (
                f"Google task due date {ext_task.deadline} has already passed "
                "(Google Tasks API provides date-only due date without scheduled times)."
            )
            unplaced = {
                "task_id": ext_task.id,
                "task": ext_task.name,
                "difficulty": ext_task.difficulty,
                "importance": ext_task.importance,
                "duration": ext_task.duration,
                "total_duration": ext_task.duration,
                "deadline": str(ext_task.deadline),
                "deadline_status": "missed",
                "deadline_slack_minutes": -ext_task.duration,
                "type": "unscheduled",
                "source": "google_tasks",
                "external_id": ext_task.external_id,
                "read_only": True,
                "is_external": True,
                "time_precision": ext_task.time_precision,
                "placement_source": "edi_fallback",
                "is_edi_fallback": True,
                "reason": missed_reason,
                "explanation": missed_reason,
            }
            unscheduled_tasks.append(unplaced)
            unscheduled_by_date[planning_start].append(unplaced)
            continue

        feasible_dates = _feasible_dates_for_task(ext_task, horizon_dates, planning_start)
        is_urgent_ext = bool(ext_task.deadline is not None and (ext_task.deadline - planning_start).days <= 1)
        ranked = _rank_single_chunk_candidates(
            state=state,
            time_profile=active_profile,
            duration=ext_task.duration,
            candidate_dates=feasible_dates,
            horizon_dates=horizon_dates,
            chunks_by_date=current_chunks_by_date,
            difficulty=ext_task.difficulty,
            is_urgent=is_urgent_ext,
            day_start_min=day_start_min,
        )

        placed = False
        for _merit, _day_idx, s_start, chunk_idx, candidate_date in ranked:
            s_end = s_start + ext_task.duration
            if state.conflicts_with_reserved(s_start, s_end, day_reserved[candidate_date]):
                continue

            day_chunks = current_chunks_by_date[candidate_date]
            day_reserved[candidate_date].append((s_start, s_end))
            current_chunks_by_date[candidate_date] = _consume_chunk_interval(
                day_chunks, chunk_idx, ext_task.duration, s_start
            )
            pref_overlap = state.interval_preference_overlap(s_start, s_end, candidate_date)
            pref_clause = (
                "inside preferred hours"
                if (has_preferred_hours and pref_overlap >= 0.99)
                else "outside preferred hours in waking schedule"
                if has_preferred_hours
                else "across waking schedule"
            )
            due_note = (
                f"respect due date {ext_task.deadline}, {pref_clause}"
                if ext_task.deadline is not None
                else f"across horizon availability, {pref_clause}"
            )
            expl = (
                f"EDI-assigned fallback slot ({due_note}): Google Tasks API provides "
                "date-only due dates without scheduled start/end times. Read-only in DayPlan and not written to Google."
            )

            indiv_slack: int | None = None
            if ext_task.deadline is not None and planning_start <= ext_task.deadline <= horizon_end:
                indiv_slack = _usable_minutes_for_duration(
                    ext_task.duration, current_chunks_by_date, feasible_dates
                )
            d_status, d_slack = _compute_deadline_status_and_slack(
                task=ext_task,
                planning_start=planning_start,
                horizon_end=horizon_end,
                scheduled_duration=ext_task.duration,
                indiv_slack=indiv_slack,
                edf_slack=None,
                is_manual=False,
            )

            day_scheduled_tasks[candidate_date].append({
                "task_id": ext_task.id,
                "task": ext_task.name,
                "original_task_name": ext_task.name,
                "difficulty": ext_task.difficulty,
                "importance": ext_task.importance,
                "duration": ext_task.duration,
                "total_duration": ext_task.duration,
                "session_index": 1,
                "session_count": 1,
                "deadline": str(ext_task.deadline) if ext_task.deadline else None,
                "deadline_status": d_status,
                "deadline_slack_minutes": d_slack,
                "start_time": state.minutes_to_time(s_start),
                "end_time": state.minutes_to_time(s_end),
                "date": str(candidate_date),
                "type": "task",
                "source": "google_tasks",
                "external_id": ext_task.external_id,
                "read_only": True,
                "time_precision": ext_task.time_precision,
                "placement_source": "edi_fallback",
                "is_edi_fallback": True,
                "preferred_hours_overlap": round(pref_overlap, 2),
                "outside_preferred_hours": bool(has_preferred_hours and pref_overlap < 1.0),
                "explanation": expl,
                "reason": [expl],
                "start_minute": s_start,
                "end_minute": s_end,
                "is_manual": False,
                "is_external": True,
            })
            placed = True
            break

        if not placed:
            if ext_task.deadline is not None and ext_task.deadline in horizon_set:
                cap_reason = (
                    f"Insufficient free capacity before Google due date {ext_task.deadline} "
                    "(EDI fallback; Google Tasks API does not provide scheduled start/end times)."
                )
                target_unsched_d = ext_task.deadline
            else:
                cap_reason = (
                    "Insufficient free capacity within the 7-day horizon for EDI fallback "
                    "(Google Tasks API provides date-only due date without scheduled start/end times)."
                )
                target_unsched_d = planning_start

            d_status, d_slack = _compute_deadline_status_and_slack(
                task=ext_task,
                planning_start=planning_start,
                horizon_end=horizon_end,
                scheduled_duration=0,
                indiv_slack=-ext_task.duration if ext_task.deadline and ext_task.deadline <= horizon_end else None,
                edf_slack=None,
                is_manual=False,
            )
            unplaced = {
                "task_id": ext_task.id,
                "task": ext_task.name,
                "difficulty": ext_task.difficulty,
                "importance": ext_task.importance,
                "duration": ext_task.duration,
                "total_duration": ext_task.duration,
                "deadline": str(ext_task.deadline) if ext_task.deadline else None,
                "deadline_status": d_status,
                "deadline_slack_minutes": d_slack,
                "type": "unscheduled",
                "source": "google_tasks",
                "external_id": ext_task.external_id,
                "read_only": True,
                "is_external": True,
                "time_precision": ext_task.time_precision,
                "placement_source": "edi_fallback",
                "is_edi_fallback": True,
                "reason": cap_reason,
                "explanation": cap_reason,
            }
            unscheduled_tasks.append(unplaced)
            unscheduled_by_date[target_unsched_d].append(unplaced)


def generate_schedule_payload(
    target_date_str: str | None = None,
    user_state: UserState | None = None,
) -> dict:
    state = user_state or get_user_state()
    now = _local_now()
    planning_start = now.date()
    earliest_today_start = _ceil_to_quarter_hour(now)
    horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]
    effective_energy = state.get_effective_energy()
    user_energy = state.current_energy
    day_start, cutoff = state.get_waking_day_bounds()
    time_profile = build_time_of_day_preference_profile(state)
    has_preferred_hours = bool(state.availability_windows)

    target_date = planning_start
    if target_date_str:
        try:
            parsed = date.fromisoformat(target_date_str)
            if parsed in horizon_dates:
                target_date = parsed
        except ValueError:
            target_date = planning_start

    today_checkin = state.get_checkin_for_date(planning_start)
    if today_checkin:
        today_readiness = calculate_readiness(
            energy=today_checkin.energy,
            sleep_hours=today_checkin.sleep_hours,
            sleep_quality=today_checkin.sleep_quality,
        )
    else:
        today_readiness = calculate_readiness(
            energy=user_energy,
            sleep_hours=None,
            sleep_quality=None,
        )
    has_sleep_data = today_checkin is not None and (
        today_checkin.sleep_hours is not None or today_checkin.sleep_quality is not None
    )
    today_readiness_score = today_readiness["score"]
    active_tasks = [t for t in state.tasks if not t.completed]

    model = train_model(state.feedback_data)
    is_model_trained = model is not None
    scored_tasks = []

    for task in active_tasks:
        if is_model_trained:
            probability = model.predict_proba([[effective_energy, task.difficulty, task.duration]])[0][1]
        else:
            probability = 0.5

        urgency = state.urgency_score(task, planning_start)
        energy_fit = state.energy_fit_score(task, user_energy)

        # Energy / Readiness difficulty alignment preference
        if has_sleep_data and today_readiness_score is not None:
            if today_readiness_score >= 70:
                difficulty_bias = (task.difficulty - 3) * 0.75
            elif today_readiness_score < 40:
                difficulty_bias = (3 - task.difficulty) * 0.75
            else:
                difficulty_bias = 0.0
        else:
            if user_energy >= 4:
                difficulty_bias = (task.difficulty - 3) * 0.75
            elif user_energy <= 2:
                difficulty_bias = (3 - task.difficulty) * 0.75
            else:
                difficulty_bias = 0.0

        model_term = probability * 0.5 if is_model_trained else 0.0

        score = (
            model_term
            + energy_fit * 0.60
            + difficulty_bias
            + task.importance * 1.5
            + urgency * 2.5
        )
        scored_tasks.append({
            "task": task,
            "score": score,
            "probability": probability,
            "energy_fit": energy_fit,
            "urgency": urgency,
        })

    scored_tasks.sort(
        key=lambda item: (
            -item["score"],
            item["task"].deadline if item["task"].deadline is not None else date.max,
            item["task"].id if item["task"].id is not None else 0,
        )
    )

    horizon_end = horizon_dates[-1]
    day_reserved: dict[date, list[tuple[int, int]]] = {d: [] for d in horizon_dates}
    day_scheduled_tasks: dict[date, list[dict]] = {d: [] for d in horizon_dates}
    unscheduled_tasks: list[dict] = []
    unscheduled_by_date: dict[date, list[dict]] = {d: [] for d in horizon_dates}
    manually_placed_ids: set[int] = set()
    manually_placed_keys: set[tuple[str, int]] = set()
    manual_entries_by_key: dict[tuple[str, int], list[dict]] = {}
    manual_breaks_by_date: dict[date, list[tuple[int, int]]] = {d: [] for d in horizon_dates}
    boundary_conflicts: list[dict] = []

    # Check fixed-time external Google commitments against day boundaries cleanly
    for ext_t in getattr(state, "external_tasks", []):
        if (
            not ext_t.completed
            and ext_t.time_precision == "fixed_time"
            and ext_t.scheduled_date in set(horizon_dates)
            and ext_t.scheduled_start_time
            and ext_t.scheduled_end_time
        ):
            es = state.time_to_minutes(ext_t.scheduled_start_time)
            ee = state.time_to_minutes(ext_t.scheduled_end_time)
            if es < day_start or ee > cutoff:
                boundary_conflicts.append({
                    "task_id": ext_t.id,
                    "task": ext_t.name,
                    "date": str(ext_t.scheduled_date),
                    "start_time": ext_t.scheduled_start_time,
                    "end_time": ext_t.scheduled_end_time,
                    "reason": (
                        f"Fixed-time Google task ({ext_t.scheduled_start_time}–{ext_t.scheduled_end_time}) "
                        f"extends outside your configured waking bounds ({state.start_of_day}–{state.end_of_day})."
                    ),
                })

    # Lock in manual placements that remain valid without conflicts
    for task_id, placement in list(state.manual_placements.items()):
        task = next((t for t in state.tasks if t.id == task_id), None)
        if task is None or task.completed:
            continue
        t_key = _task_key(task)
        p_date = placement.get("date")
        p_start_str = placement.get("start_time")
        if not p_date or not p_start_str:
            continue
        if p_date not in horizon_dates:
            boundary_conflicts.append({
                "task_id": task.id,
                "task": task.name,
                "date": str(p_date),
                "start_time": p_start_str,
                "reason": f"Locked placement on {p_date} is outside the current seven-day planning horizon.",
            })
            continue
        if task.occurrence_date is not None and p_date != task.occurrence_date:
            continue
        if task.deadline is not None and p_date > task.deadline:
            boundary_conflicts.append({
                "task_id": task.id,
                "task": task.name,
                "date": str(p_date),
                "start_time": p_start_str,
                "reason": f"Manual placement on {p_date} is past task deadline ({task.deadline}).",
            })
            continue
        try:
            p_start = state.time_to_minutes(p_start_str)
        except Exception:
            continue
        sections, task_breaks = _manual_work_plan(
            p_start, task.duration, state.continuous_work_minutes, state.recovery_break_minutes
        )
        p_end = sections[-1][1] if sections else p_start
        if p_start < day_start:
            boundary_conflicts.append({
                "task_id": task.id,
                "task": task.name,
                "date": str(p_date),
                "start_time": p_start_str,
                "end_time": state.minutes_to_time(p_end),
                "reason": f"Manual placement ({p_start_str}) starts before your start of day ({state.start_of_day}).",
            })
            continue
        if p_end > cutoff:
            boundary_conflicts.append({
                "task_id": task.id,
                "task": task.name,
                "date": str(p_date),
                "start_time": p_start_str,
                "end_time": state.minutes_to_time(p_end),
                "reason": f"Manual placement ends at {state.minutes_to_time(p_end)}, exceeding the {state.end_of_day} cutoff.",
            })
            continue
        if not state.interval_is_available(p_start, p_end, p_date):
            boundary_conflicts.append({
                "task_id": task.id,
                "task": task.name,
                "date": str(p_date),
                "start_time": p_start_str,
                "end_time": state.minutes_to_time(p_end),
                "reason": f"Manual placement ({p_start_str}–{state.minutes_to_time(p_end)}) conflicts with a busy interval.",
            })
            continue
        if state.conflicts_with_reserved(p_start, p_end, day_reserved[p_date]):
            conflicting_interval = next(
                ((s, e) for s, e in day_reserved[p_date] if p_start < e and p_end > s),
                None,
            )
            boundary_conflicts.append({
                "task_id": task.id,
                "task": task.name,
                "date": str(p_date),
                "start_time": p_start_str,
                "end_time": state.minutes_to_time(p_end),
                "reason": (
                    f"Locked placement conflicts with another reserved task or interval "
                    f"({state.minutes_to_time(conflicting_interval[0])}-{state.minutes_to_time(conflicting_interval[1])})."
                    if conflicting_interval else "Locked placement conflicts with another reserved task or interval."
                ),
            })
            continue

        day_reserved[p_date].append((p_start, p_end))
        manual_breaks_by_date[p_date].extend(task_breaks)
        task_urgency = state.urgency_score(task, planning_start)
        is_today = (p_date == planning_start)

        explanation = f"Manually placed at {p_start_str} on {p_date}. This placement was chosen manually by you."
        reason = state.build_reason_list(
            task=task,
            energy_level=user_energy if is_today else None,
            urgency=task_urgency,
            probability=0.5,
            is_today=is_today,
            is_manual=True,
        )

        total_sessions = len(sections)
        for section_index, (section_start, section_end) in enumerate(sections, 1):
            entry = {
                "task_id": task.id,
                **_task_occurrence_metadata(task),
                "original_task_name": task.name,
                "task": task.name if total_sessions == 1 else f"{task.name} (Part {section_index})",
                "difficulty": task.difficulty,
                "importance": task.importance,
            "task_mode": task.task_mode,
                "duration": section_end - section_start,
                "total_duration": task.duration,
                "session_index": section_index,
                "session_count": total_sessions,
                "deadline": str(task.deadline) if task.deadline else None,
                "deadline_status": "none",
                "deadline_slack_minutes": None,
                "start_time": state.minutes_to_time(section_start),
                "end_time": state.minutes_to_time(section_end),
                "date": str(p_date),
                "type": "task",
                "energy_fit": state.energy_fit_score(task, user_energy) if is_today else None,
                "urgency": task_urgency,
                "predicted_success": 0.5,
                "explanation": explanation,
                "reason": reason,
                "start_minute": section_start,
                "end_minute": section_end,
                "is_manual": True,
            }
            day_scheduled_tasks[p_date].append(entry)
            manual_entries_by_key.setdefault(t_key, []).append(entry)
        manual_breaks_by_date[p_date].extend(task_breaks)
        manually_placed_ids.add(task.id)
        manually_placed_keys.add(t_key)

    # 1. Calculate actual available scheduling capacity for Days 1-7 after manual placements & hard constraints
    initial_chunks_by_date: dict[date, list[tuple[int, int]]] = {}
    theoretical_work_by_date: dict[date, list[tuple[int, int]]] = {}
    recovery_breaks_by_date: dict[date, list[tuple[int, int]]] = {}
    free_minutes_by_date: dict[date, int] = {}
    manual_minutes_by_date: dict[date, int] = {}
    theoretical_break_minutes_by_date: dict[date, int] = {}
    work_intervals_by_date: dict[date, list[tuple[int, int]]] = {d: list(day_reserved[d]) for d in horizon_dates}
    for d in horizon_dates:
        free_chunks = get_free_contiguous_chunks(
            d,
            day_reserved[d],
            cutoff,
            user_state=state,
            not_before=earliest_today_start if d == planning_start else 0,
        )
        free_minutes_by_date[d] = sum(end - start for start, end in free_chunks)
        manual_intervals = list(day_reserved[d])
        manual_minutes_by_date[d] = sum(end - start for start, end in manual_intervals)
        work_chunks, recovery_breaks = _reserve_recovery_chunks(
            free_chunks,
            manual_intervals,
            state.continuous_work_minutes,
            state.recovery_break_minutes,
        )
        theoretical_work_by_date[d] = work_chunks
        theoretical_break_minutes_by_date[d] = sum(end - start for start, end in recovery_breaks)
        initial_chunks_by_date[d] = free_chunks
        manual_recovery_breaks: list[tuple[int, int]] = list(manual_breaks_by_date[d])
        for idx_m, (m_start, m_end) in enumerate(sorted(manual_intervals)):
            associated_task = next((
                task for task_id, placement in state.manual_placements.items()
                if placement.get("date") == d
                and state.time_to_minutes(placement.get("start_time", "00:00")) == m_start
                for task in state.tasks if task.id == task_id
            ), None)
            if associated_task and associated_task.duration > state.continuous_work_minutes:
                continue
            _ms, _me, m_streak = _merged_work_streak(
                m_start,
                m_end,
                manual_intervals[:idx_m] + manual_intervals[idx_m + 1 :],
                state.recovery_break_minutes,
            )
            if m_streak >= state.continuous_work_minutes:
                brk_s = m_end
                brk_e = m_end + state.recovery_break_minutes
                if (
                    state.interval_is_available(brk_s, brk_e, d)
                    and not state.conflicts_with_reserved(brk_s, brk_e, manual_intervals)
                ):
                    manual_recovery_breaks.append((brk_s, brk_e))
        recovery_breaks_by_date[d] = sorted(set(manual_recovery_breaks))

    # Update deadline status & slack for manually placed tasks
    for t_key, entries in manual_entries_by_key.items():
        task = next((t for t in active_tasks if _task_key(t) == t_key), None)
        if task is None:
            continue
        indiv_slack: int | None = None
        if task.deadline is not None and planning_start <= task.deadline <= horizon_end:
            feas_d = _feasible_dates_for_task(task, horizon_dates, planning_start)
            indiv_slack = _usable_minutes_for_duration(task.duration, theoretical_work_by_date, feas_d)
        d_status, d_slack = _compute_deadline_status_and_slack(
            task=task,
            planning_start=planning_start,
            horizon_end=horizon_end,
            scheduled_duration=task.duration,
            indiv_slack=indiv_slack,
            edf_slack=None,
            is_manual=True,
        )
        for entry in entries:
            entry["deadline_status"] = d_status
            entry["deadline_slack_minutes"] = d_slack

    # 2. Individual & cumulative Earliest-Deadline-First (EDF) feasibility checks
    auto_scored = [
        item for item in scored_tasks
        if _task_key(item["task"]) not in manually_placed_keys
    ]

    indiv_slack_by_key: dict[tuple[str, int], int | None] = {}
    for item in auto_scored:
        task = item["task"]
        t_key = _task_key(task)
        if task.deadline is None or task.deadline > horizon_end:
            indiv_slack_by_key[t_key] = None
        elif task.deadline < planning_start:
            indiv_slack_by_key[t_key] = -task.duration
        else:
            feas_d = _feasible_dates_for_task(task, horizon_dates, planning_start)
            indiv_alloc, _ = _allocate_in_chunks_sim(task.duration, theoretical_work_by_date, feas_d)
            usable_cap = _usable_minutes_for_duration(task.duration, theoretical_work_by_date, feas_d)
            if indiv_alloc < task.duration:
                indiv_slack_by_key[t_key] = -(task.duration - indiv_alloc)
            else:
                indiv_slack_by_key[t_key] = max(0, usable_cap - task.duration)

    # Build maximal jointly EDF-feasible protected deadline task set (in score-priority order)
    in_horizon_deadline_scored = [
        item for item in auto_scored
        if item["task"].deadline is not None and planning_start <= item["task"].deadline <= horizon_end
    ]
    protected_tasks: list[Any] = []
    protected_keys: set[tuple[str, int]] = set()
    for item in in_horizon_deadline_scored:
        candidate = item["task"]
        c_key = _task_key(candidate)
        if (indiv_slack_by_key.get(c_key) or 0) < 0:
            continue
        if _is_edf_set_feasible(protected_tasks + [candidate], theoretical_work_by_date, horizon_dates, planning_start):
            protected_tasks.append(candidate)
            protected_keys.add(c_key)

    # Compute cumulative EDF slack per in-horizon deadline task
    edf_slack_by_key: dict[tuple[str, int], int | None] = {}
    for item in in_horizon_deadline_scored:
        task = item["task"]
        t_key = _task_key(task)
        feas_d = _feasible_dates_for_task(task, horizon_dates, planning_start)
        up_to_deadline = [p for p in protected_tasks if p.deadline <= task.deadline]
        sim_chunks = {d: list(chunks) for d, chunks in theoretical_work_by_date.items()}
        for p in sorted(
            up_to_deadline,
            key=lambda x: (
                x.deadline,
                x.duration < MIN_SESSION_DURATION,
                -x.duration,
                x.id if getattr(x, "id", None) is not None else 0,
            ),
        ):
            p_feas = _feasible_dates_for_task(p, horizon_dates, planning_start)
            _, sim_chunks = _allocate_in_chunks_sim(p.duration, sim_chunks, p_feas)
        if t_key in protected_keys:
            edf_slack_by_key[t_key] = _usable_minutes_for_duration(task.duration, sim_chunks, feas_d)
        else:
            alloc_left, _ = _allocate_in_chunks_sim(task.duration, sim_chunks, feas_d)
            edf_slack_by_key[t_key] = -(task.duration - alloc_left)

    # 3. Capacity-aware scheduling preserving score & weekday preference where feasible
    current_chunks_by_date: dict[date, list[tuple[int, int]]] = {
        d: list(chunks) for d, chunks in initial_chunks_by_date.items()
    }
    handled_keys: set[tuple[str, int]] = set(manually_placed_keys)
    deadline_warnings: list[dict] = []
    seen_warning_keys: set[tuple[str, int]] = set()

    class _RemainderTask:
        def __init__(self, task_id: int | None, duration: int, deadline: date) -> None:
            self.id = task_id
            self.duration = duration
            self.deadline = deadline

    def _is_commit_safe(
        c_date: date,
        c_idx: int,
        alloc_mins: int,
        cur_task: Any,
        rem_after: int,
        other_prot: list[Any],
        cur_is_prot: bool,
        alloc_start: int | None = None,
    ) -> bool:
        if not other_prot and (not cur_is_prot or rem_after <= 0):
            return True
        alloc_start_eff = alloc_start if alloc_start is not None else current_chunks_by_date[c_date][c_idx][0]
        test_chunks = {d: list(chunks) for d, chunks in current_chunks_by_date.items()}
        test_chunks[c_date] = _consume_chunk_interval(
            test_chunks[c_date], c_idx, alloc_mins, alloc_start
        )
        test_work_chunks = {
            d: _reserve_recovery_chunks(
                chunks,
                work_intervals_by_date[d]
                + ([(alloc_start_eff, alloc_start_eff + alloc_mins)] if d == c_date else []),
                state.continuous_work_minutes,
                state.recovery_break_minutes,
            )[0]
            for d, chunks in test_chunks.items()
        }
        check_list = list(other_prot)
        if cur_is_prot and rem_after > 0:
            check_list.append(_RemainderTask(cur_task.id, rem_after, cur_task.deadline))
        return _is_edf_set_feasible(check_list, test_work_chunks, horizon_dates, planning_start)

    for item in scored_tasks:
        task = item["task"]
        t_key = _task_key(task)
        if t_key in manually_placed_keys:
            continue

        is_protected_task = t_key in protected_keys
        other_protected = [
            p for p in protected_tasks
            if _task_key(p) != t_key and _task_key(p) not in handled_keys
        ]

        feasible_dates = _feasible_dates_for_task(task, horizon_dates, planning_start)
        if task.deadline is not None and task.deadline < planning_start:
            candidate_dates = []
        elif task.deadline is not None and task.deadline == planning_start:
            today_alloc, _ = _allocate_in_chunks_sim(task.duration, current_chunks_by_date, [planning_start])
            candidate_dates = [planning_start] if today_alloc >= task.duration else []
        else:
            weekdays = [d for d in feasible_dates if d.weekday() < 5]
            weekends = [d for d in feasible_dates if d.weekday() >= 5]
            weekday_alloc, _ = _allocate_in_chunks_sim(task.duration, current_chunks_by_date, weekdays)
            if weekday_alloc >= task.duration:
                # Soft weekday preference when weekday capacity can hold the task
                candidate_dates = weekdays + weekends
            else:
                # Chronological order when weekend slots are also required
                candidate_dates = feasible_dates

        task_sessions: list[tuple[date, int, int, int]] = []
        remaining_duration = task.duration
        is_urgent_task = bool(
            item["urgency"] >= 4
            or (task.deadline is not None and (task.deadline - planning_start).days <= 1)
        )

        # First attempt single-session placement across candidate_dates ranked by Preferred Hours,
        # smooth time-of-day / feedback preference, circadian energy fit, and deadline urgency.
        # Keep single contiguous sessions <= continuous_work_minutes so recovery breaks remain respected.
        if candidate_dates and remaining_duration > 0 and remaining_duration <= state.continuous_work_minutes:
            ranked_slots = _rank_single_chunk_candidates(
                state=state,
                time_profile=time_profile,
                duration=remaining_duration,
                candidate_dates=candidate_dates,
                horizon_dates=horizon_dates,
                chunks_by_date=current_chunks_by_date,
                difficulty=task.difficulty,
                is_urgent=is_urgent_task,
                day_start_min=day_start,
                work_intervals_by_date=work_intervals_by_date,
            )
            for _merit, _day_idx, slot_start, chunk_idx, candidate_date in ranked_slots:
                if not _is_commit_safe(
                    candidate_date,
                    chunk_idx,
                    remaining_duration,
                    task,
                    0,
                    other_protected,
                    is_protected_task,
                    slot_start,
                ):
                    continue
                slot_end = slot_start + remaining_duration
                day_chunks = current_chunks_by_date[candidate_date]
                day_reserved[candidate_date].append((slot_start, slot_end))
                work_intervals_by_date[candidate_date].append((slot_start, slot_end))
                current_chunks_by_date[candidate_date] = _consume_chunk_interval(
                    day_chunks,
                    chunk_idx,
                    remaining_duration,
                    slot_start,
                )
                task_sessions.append((candidate_date, slot_start, slot_end, remaining_duration))
                _c_s, _c_e, cluster_mins = _merged_work_streak(
                    slot_start,
                    slot_end,
                    work_intervals_by_date[candidate_date][:-1],
                    state.recovery_break_minutes,
                )
                if cluster_mins >= state.continuous_work_minutes:
                    brk_start = slot_end
                    brk_end = slot_end + state.recovery_break_minutes
                    for idx_b, (b_cs, b_ce) in enumerate(current_chunks_by_date[candidate_date]):
                        if b_cs <= brk_start < b_ce and b_ce >= brk_end:
                            current_chunks_by_date[candidate_date] = _consume_chunk_interval(
                                current_chunks_by_date[candidate_date],
                                idx_b,
                                state.recovery_break_minutes,
                                brk_start,
                            )
                            day_reserved[candidate_date].append((brk_start, brk_end))
                            recovery_breaks_by_date[candidate_date].append((brk_start, brk_end))
                            break
                remaining_duration = 0
                break

        # Multi-session split fallback across candidate dates when no single chunk can hold the task
        for candidate_date in candidate_dates:
            if remaining_duration <= 0:
                break

            day_chunks = current_chunks_by_date[candidate_date]
            chunk_idx = 0
            while chunk_idx < len(day_chunks) and remaining_duration > 0:
                c_start, c_end = day_chunks[chunk_idx]
                chunk_len = min(c_end - c_start, state.continuous_work_minutes)
                if c_end - c_start <= 0 or chunk_len <= 0:
                    chunk_idx += 1
                    continue

                if chunk_len >= remaining_duration:
                    alloc = remaining_duration
                elif remaining_duration > MIN_SESSION_DURATION and chunk_len >= MIN_SESSION_DURATION:
                    alloc = chunk_len
                    leftover = remaining_duration - alloc
                    if 0 < leftover < MIN_SESSION_DURATION:
                        if remaining_duration - MIN_SESSION_DURATION >= MIN_SESSION_DURATION:
                            alloc = remaining_duration - MIN_SESSION_DURATION
                        else:
                            chunk_idx += 1
                            continue
                    if alloc < MIN_SESSION_DURATION:
                        chunk_idx += 1
                        continue
                else:
                    chunk_idx += 1
                    continue

                if not _is_commit_safe(
                    candidate_date,
                    chunk_idx,
                    alloc,
                    task,
                    remaining_duration - alloc,
                    other_protected,
                    is_protected_task,
                ):
                    # Try the largest valid split prefix (>= 30m) that preserves protected deadlines.
                    # Feasibility is NOT guaranteed monotonic due to MIN_SESSION_DURATION fragmentation,
                    # so scan downward from a sound capacity upper bound instead of binary searching.
                    max_split = min(alloc - 1, remaining_duration - MIN_SESSION_DURATION)
                    needed_in_chunk = 0
                    for d_dl in {p.deadline for p in other_protected if p.deadline >= candidate_date}:
                        demand_by_d = sum(p.duration for p in other_protected if p.deadline <= d_dl)
                        other_raw_by_d = sum(
                            e - s
                            for d in horizon_dates
                            if d <= d_dl
                            for idx_c, (s, e) in enumerate(current_chunks_by_date[d])
                            if not (d == candidate_date and idx_c == chunk_idx)
                        )
                        needed_in_chunk = max(needed_in_chunk, max(0, demand_by_d - other_raw_by_d))
                    search_hi = min(max_split, (c_end - c_start) - needed_in_chunk)
                    chosen_sub = 0
                    for candidate_sub in range(search_hi, MIN_SESSION_DURATION - 1, -1):
                        if _is_commit_safe(
                            candidate_date,
                            chunk_idx,
                            candidate_sub,
                            task,
                            remaining_duration - candidate_sub,
                            other_protected,
                            is_protected_task,
                        ):
                            chosen_sub = candidate_sub
                            break
                    if chosen_sub < MIN_SESSION_DURATION:
                        chunk_idx += 1
                        continue
                    alloc = chosen_sub

                s_start = c_start
                s_end = c_start + alloc
                prev_work = work_intervals_by_date[candidate_date]
                _cs, _ce, streak_with_alloc = _merged_work_streak(
                    s_start, s_end, prev_work, state.recovery_break_minutes
                )
                if streak_with_alloc > state.continuous_work_minutes:
                    existing_head = streak_with_alloc - alloc
                    allowed_in_cluster = state.continuous_work_minutes - existing_head
                    if allowed_in_cluster < MIN_SESSION_DURATION:
                        # Advance past recovery break gap before starting fresh cluster
                        gap_len = min(state.recovery_break_minutes, c_end - c_start)
                        current_chunks_by_date[candidate_date] = _consume_chunk_interval(day_chunks, chunk_idx, gap_len)
                        day_chunks = current_chunks_by_date[candidate_date]
                        continue
                    alloc = allowed_in_cluster
                    s_end = s_start + alloc

                day_reserved[candidate_date].append((s_start, s_end))
                work_intervals_by_date[candidate_date].append((s_start, s_end))
                current_chunks_by_date[candidate_date] = _consume_chunk_interval(day_chunks, chunk_idx, alloc)
                day_chunks = current_chunks_by_date[candidate_date]
                reserved_break_after_alloc = False
                if streak_with_alloc >= state.continuous_work_minutes:
                    brk_start = s_end
                    brk_end = s_end + state.recovery_break_minutes
                    for idx_b, (b_cs, b_ce) in enumerate(day_chunks):
                        if b_cs <= brk_start < b_ce and b_ce >= brk_end:
                            current_chunks_by_date[candidate_date] = _consume_chunk_interval(
                                day_chunks,
                                idx_b,
                                state.recovery_break_minutes,
                                brk_start,
                            )
                            day_chunks = current_chunks_by_date[candidate_date]
                            day_reserved[candidate_date].append((brk_start, brk_end))
                            recovery_breaks_by_date[candidate_date].append((brk_start, brk_end))
                            reserved_break_after_alloc = True
                            break
                task_sessions.append((candidate_date, s_start, s_end, alloc))
                remaining_duration -= alloc

                if alloc < chunk_len and not reserved_break_after_alloc and chunk_idx < len(day_chunks):
                    chunk_idx += 1

        handled_keys.add(t_key)

        # Ensure multi-day sessions are numbered in chronological order
        task_sessions.sort(key=lambda s: (s[0], s[1]))
        scheduled_total = task.duration - remaining_duration
        d_status, d_slack = _compute_deadline_status_and_slack(
            task=task,
            planning_start=planning_start,
            horizon_end=horizon_end,
            scheduled_duration=scheduled_total,
            indiv_slack=indiv_slack_by_key.get(t_key),
            edf_slack=edf_slack_by_key.get(t_key),
            is_manual=False,
        )

        # Convert task_sessions to schedule entries
        total_sessions = len(task_sessions)
        for s_idx, (s_date, s_start, s_end, s_dur) in enumerate(task_sessions, 1):
            session_task_name = (
                task.name if total_sessions == 1 else f"{task.name} (Part {s_idx})"
            )
            start_time_str = state.minutes_to_time(s_start)
            end_time_str = state.minutes_to_time(s_end)
            is_today = (s_date == planning_start)

            has_busy_avoided = any(
                block.type == "busy" and block.date == s_date
                for block in state.get_effective_time_blocks_for_date(s_date)
            )
            pref_overlap = state.interval_preference_overlap(s_start, s_end, s_date)
            tod_score = time_profile.score_interval(s_start, s_end)
            is_early = s_start < (day_start + 150)

            base_explanation = build_task_explanation(
                task=task,
                target_date=s_date,
                start_time=start_time_str,
                is_manual=False,
                user_energy=user_energy,
                effective_energy=effective_energy,
                urgency=item["urgency"],
                probability=item["probability"],
                is_model_trained=is_model_trained,
                is_today=is_today,
                has_busy_avoided=has_busy_avoided,
                readiness_info=today_readiness if is_today else None,
                has_sleep_data=has_sleep_data if is_today else False,
                preferred_hours_overlap=pref_overlap,
                has_preferred_hours=has_preferred_hours,
                time_pref_score=tod_score,
                is_adaptive_pref=time_profile.adaptive_active,
                is_early_morning=is_early,
            )
            explanation = (
                f"Work session {s_idx} of {total_sessions} ({s_dur}m of {task.duration}m total). {base_explanation}"
                if total_sessions > 1
                else base_explanation
            )

            reason = state.build_reason_list(
                task=task,
                energy_level=user_energy if is_today else None,
                urgency=item["urgency"],
                probability=item["probability"] if (is_today and is_model_trained) else 0.5,
                is_today=is_today,
                is_manual=False,
            )

            day_scheduled_tasks[s_date].append({
                "task_id": task.id,
                **_task_occurrence_metadata(task),
                "task": session_task_name,
                "original_task_name": task.name,
                "difficulty": task.difficulty,
                "importance": task.importance,
                "task_mode": task.task_mode,
                "duration": s_dur,
                "total_duration": task.duration,
                "session_index": s_idx,
                "session_count": total_sessions,
                "deadline": str(task.deadline) if task.deadline else None,
                "deadline_status": d_status,
                "deadline_slack_minutes": d_slack,
                "start_time": start_time_str,
                "end_time": end_time_str,
                "date": str(s_date),
                "type": "task",
                "energy_fit": item["energy_fit"] if is_today else None,
                "urgency": item["urgency"],
                "predicted_success": round(item["probability"], 2) if (is_today and is_model_trained) else None,
                "preferred_hours_overlap": round(pref_overlap, 2),
                "outside_preferred_hours": bool(has_preferred_hours and pref_overlap < 1.0),
                "explanation": explanation,
                "reason": reason,
                "start_minute": s_start,
                "end_minute": s_end,
                "is_manual": False,
            })

        # Handle unplaced task or unplaced remainder
        warning_reason = "Deadline capacity shortfall."
        if remaining_duration > 0:
            if task.deadline is not None and task.deadline < planning_start:
                reason = f"Deadline {task.deadline} has already passed."
                target_day_for_unplaced = planning_start
            elif task.deadline is not None and task.deadline == planning_start:
                reason = "Does not fit in today's availability and deadline prevents scheduling on future dates."
                target_day_for_unplaced = planning_start
            elif task.deadline is not None and task.deadline in horizon_dates:
                reason = f"No suitable time slot before deadline {task.deadline} within the seven-day planning horizon."
                target_day_for_unplaced = task.deadline
            else:
                reason = "No suitable time slot available within the strict seven-day planning horizon."
                target_day_for_unplaced = planning_start

            if total_sessions == 0:
                warning_reason = reason
                unplaced_entry = {
                    "task_id": task.id,
                    **_task_occurrence_metadata(task),
                    "task": task.name,
                    "difficulty": task.difficulty,
                    "importance": task.importance,
                "task_mode": task.task_mode,
                    "duration": task.duration,
                    "total_duration": task.duration,
                    "deadline": str(task.deadline) if task.deadline else None,
                    "deadline_status": d_status,
                    "deadline_slack_minutes": d_slack,
                    "type": "unscheduled",
                    "reason": reason,
                    "explanation": reason,
                }
            else:
                remainder_reason = f"Only {task.duration - remaining_duration} of {task.duration}m scheduled; {remaining_duration}m unscheduled due to limited capacity before deadline."
                warning_reason = remainder_reason
                unplaced_entry = {
                    "task_id": task.id,
                    **_task_occurrence_metadata(task),
                    "task": f"{task.name} (Remainder)",
                    "original_task_name": task.name,
                    "difficulty": task.difficulty,
                    "importance": task.importance,
                    "duration": remaining_duration,
                    "total_duration": task.duration,
                    "scheduled_duration": task.duration - remaining_duration,
                    "unscheduled_duration": remaining_duration,
                    "deadline": str(task.deadline) if task.deadline else None,
                    "deadline_status": d_status,
                    "deadline_slack_minutes": d_slack,
                    "type": "unscheduled",
                    "reason": remainder_reason,
                    "explanation": remainder_reason,
                }
            unscheduled_tasks.append(unplaced_entry)
            unscheduled_by_date[target_day_for_unplaced].append(unplaced_entry)

        if d_status in {"missed", "at_risk"} and t_key not in seen_warning_keys:
            seen_warning_keys.add(t_key)
            deadline_warnings.append({
                "task_id": task.id,
                "task": task.name,
                "deadline": str(task.deadline),
                "deadline_status": d_status,
                "required_minutes": task.duration,
                "scheduled_minutes": scheduled_total,
                "shortfall_minutes": remaining_duration,
                "deadline_slack_minutes": d_slack,
                "reason": warning_reason,
            })

    # A passive task may share one low-difficulty active session, while still being
    # scheduled normally when no eligible partner exists.
    overlapped_active_ids: set[int] = set()
    for task in active_tasks:
        if task.task_mode != "passive" or task.duration > state.continuous_work_minutes:
            continue
        passive_entry = next((
            entry for day in horizon_dates for entry in day_scheduled_tasks[day]
            if entry.get("task_id") == task.id and entry.get("task_mode") == "passive"
        ), None)
        if passive_entry is None or passive_entry.get("duration") != task.duration:
            continue
        passive_date = date.fromisoformat(passive_entry["date"])
        if task.deadline is not None and passive_date > task.deadline:
            continue
        active_candidates = [
            entry
            for entry in day_scheduled_tasks[passive_date]
            if entry.get("task_mode") == "active"
            and entry.get("difficulty", 5) <= 2
            and entry.get("duration", 0) >= task.duration
            and entry.get("task_id") not in overlapped_active_ids
        ]
        if not active_candidates:
            continue
        partner = min(active_candidates, key=lambda entry: (entry["duration"], entry["start_minute"]))
        original_start, original_end = passive_entry["start_minute"], passive_entry["end_minute"]
        day_scheduled_tasks[passive_date].remove(passive_entry)
        day_reserved[passive_date] = [
            interval for interval in day_reserved[passive_date]
            if interval != (original_start, original_end)
        ]
        work_intervals_by_date[passive_date] = [
            interval for interval in work_intervals_by_date[passive_date]
            if interval != (original_start, original_end)
        ]
        current_chunks_by_date[passive_date].append((original_start, original_end))
        merged_chunks: list[tuple[int, int]] = []
        for chunk_start, chunk_end in sorted(current_chunks_by_date[passive_date]):
            if merged_chunks and chunk_start <= merged_chunks[-1][1]:
                merged_chunks[-1] = (merged_chunks[-1][0], max(merged_chunks[-1][1], chunk_end))
            else:
                merged_chunks.append((chunk_start, chunk_end))
        current_chunks_by_date[passive_date] = merged_chunks

        shared_start = partner["start_minute"]
        passive_entry.update({
            "start_minute": shared_start,
            "end_minute": shared_start + task.duration,
            "start_time": state.minutes_to_time(shared_start),
            "end_time": state.minutes_to_time(shared_start + task.duration),
            "overlap_with_task_id": partner["task_id"],
            "explanation": f"Scheduled alongside low-difficulty task '{partner['task']}'.",
        })
        day_scheduled_tasks[passive_date].append(passive_entry)
        overlapped_active_ids.add(partner["task_id"])

    # 4. Separate EDI-managed fallback scheduling for date-only / unscheduled Google Tasks
    _schedule_edi_fallback_google_tasks(
        state=state,
        horizon_dates=horizon_dates,
        planning_start=planning_start,
        current_chunks_by_date=current_chunks_by_date,
        day_reserved=day_reserved,
        day_scheduled_tasks=day_scheduled_tasks,
        unscheduled_tasks=unscheduled_tasks,
        unscheduled_by_date=unscheduled_by_date,
        time_profile=time_profile,
    )

    # Apply per-section manual moves after automatic allocation so the other
    # sections remain exactly where they were generated.
    for placement in getattr(state, "manual_section_placements", []):
        task_id = placement["task_id"]
        source_date = placement["source_date"]
        source_start = placement["source_start_time"]
        target_date_for_section = placement["target_date"]
        target_start = placement["target_start_time"]
        section_index = placement["section_index"]
        original = next((
            entry
            for entry in day_scheduled_tasks.get(source_date, [])
            if entry.get("type") == "task"
            and entry.get("task_id") == task_id
            and entry.get("session_index") == section_index
            and entry.get("start_time") == source_start
        ), None)
        task = next((item for item in active_tasks if item.id == task_id), None)
        reason = None
        if original is None or task is None:
            reason = "The saved section move no longer matches the current scheduled section. Reopen the calendar and move the current section again."
        elif (
            original.get("session_count", 1) <= 1
            and original.get("total_duration", original["duration"]) <= original["duration"]
        ):
            reason = "The saved move targets a task that is no longer split into sections."
        elif target_date_for_section not in horizon_dates:
            reason = "The saved section move is outside the current seven-day planning horizon."
        else:
            target_start_min = state.time_to_minutes(target_start)
            target_end_min = target_start_min + original["duration"]
            if task.deadline is not None and target_date_for_section > task.deadline:
                reason = f"The saved section move is after the task deadline ({task.deadline})."
            elif task.occurrence_date is not None and target_date_for_section != task.occurrence_date:
                reason = f"The saved recurring section must remain on {task.occurrence_date}."
            elif target_date_for_section == planning_start and target_start_min < earliest_today_start:
                reason = "The saved section move is now in the past. Move it to a future time."
            elif (
                target_start_min % 15
                or target_start_min < day_start
                or target_end_min > cutoff
                or not state.interval_is_available(target_start_min, target_end_min, target_date_for_section)
            ):
                reason = "The saved section move conflicts with availability or waking-day bounds."
            else:
                other_entries = [
                    item for item in day_scheduled_tasks[target_date_for_section]
                    if item is not original and item.get("type") == "task"
                ]
                overlapping = next((
                    item for item in other_entries
                    if target_start_min < item["end_minute"] and target_end_min > item["start_minute"]
                ), None)
                if overlapping:
                    reason = f"The saved section move conflicts with '{overlapping.get('task', 'another task')}'."
                else:
                    ordered = sorted(
                        [(item["start_minute"], item["end_minute"], item["duration"], False) for item in other_entries]
                        + [(target_start_min, target_end_min, original["duration"], True)]
                    )
                    streak = 0
                    previous_end = None
                    for slot_start, slot_end, slot_duration, is_moved in ordered:
                        if previous_end is None or slot_start - previous_end >= state.recovery_break_minutes:
                            streak = slot_duration
                        else:
                            streak += slot_duration
                        previous_end = max(previous_end or slot_end, slot_end)
                        if is_moved and streak > state.continuous_work_minutes:
                            reason = "The saved section move would break the continuous-work limit without a recovery break."
                            break

        if reason:
            boundary_conflicts.append({
                "task_id": task_id,
                "task": task.name if task else "Task section",
                "date": str(target_date_for_section),
                "start_time": target_start,
                "reason": reason,
            })
            continue

        old_start, old_end = original["start_minute"], original["end_minute"]
        day_scheduled_tasks[source_date].remove(original)
        recovery_breaks_by_date[source_date] = [
            (break_start, break_end)
            for break_start, break_end in recovery_breaks_by_date[source_date]
            if break_end != old_start and break_start != old_end
        ]
        original.update({
            "date": str(target_date_for_section),
            "start_time": state.minutes_to_time(target_start_min),
            "end_time": state.minutes_to_time(target_end_min),
            "start_minute": target_start_min,
            "end_minute": target_end_min,
            "is_manual": True,
            "is_manual_section_move": True,
            "explanation": f"Part {section_index} was manually moved; the other task sections retain their placements.",
        })
        day_scheduled_tasks[target_date_for_section].append(original)

    local_task_names = {task.id: task.name for task in active_tasks}
    task_segments: dict[int, list[dict[str, Any]]] = {}
    for day in horizon_dates:
        for entry in day_scheduled_tasks[day]:
            if entry.get("type") == "task" and entry.get("task_id") in local_task_names:
                task_segments.setdefault(entry["task_id"], []).append(entry)

    for task_id, segments in task_segments.items():
        if len(segments) <= 1:
            continue
        segments.sort(key=lambda item: (item["date"], item["start_minute"]))
        task_name = local_task_names[task_id]
        for display_index, entry in enumerate(segments, 1):
            entry["display_session_index"] = display_index
            entry["display_session_count"] = len(segments)
            entry["original_task_name"] = task_name
            entry["task"] = f"{task_name} (Part {display_index})"
            if entry.get("is_manual_section_move"):
                entry["explanation"] = (
                    f"Part {display_index} was manually moved; the other task sections retain their placements."
                )
            elif entry.get("explanation", "").startswith("Work session "):
                explanation_tail = entry["explanation"].split(". ", 1)
                if len(explanation_tail) == 2:
                    entry["explanation"] = (
                        f"Work session {display_index} of {len(segments)} "
                        f"({entry['duration']}m of {entry['total_duration']}m total). "
                        f"{explanation_tail[1]}"
                    )

    # Build schedules with recovery breaks for each day
    days = []
    weekly_overview = []

    for d in horizon_dates:
        tasks_on_day = sorted(day_scheduled_tasks[d], key=lambda item: item.get("start_minute", 9999))
        break_events: list[tuple[int, dict]] = []

        for break_start, break_end in recovery_breaks_by_date[d]:
            preceding = [
                item for item in tasks_on_day
                if item["end_minute"] <= break_start
            ]
            following = [
                item for item in tasks_on_day
                if item["start_minute"] >= break_end
            ]
            if not preceding or not following:
                continue
            previous = max(preceding, key=lambda item: item["end_minute"])
            next_item = min(following, key=lambda item: item["start_minute"])
            if (
                break_start - previous["end_minute"] >= state.recovery_break_minutes
                or next_item["start_minute"] - break_end >= state.recovery_break_minutes
            ):
                continue
            break_duration = break_end - break_start
            break_events.append((break_start, {
                "task": "Break",
                "duration": break_duration,
                "start_time": state.minutes_to_time(break_start),
                "end_time": state.minutes_to_time(break_end),
                "date": str(d),
                "type": "break",
                "reason": [f"{break_duration}-minute recovery break between work blocks"],
                "explanation": f"{break_duration}-minute recovery break between work blocks.",
            }))

        for previous, following in zip(tasks_on_day, tasks_on_day[1:]):
            gap = following["start_minute"] - previous["end_minute"]
            break_start = previous["end_minute"]
            break_end = break_start + state.recovery_break_minutes
            overlaps_reserved_break = any(
                break_start < reserved_end and break_end > reserved_start
                for reserved_start, reserved_end in recovery_breaks_by_date[d]
            )
            _prev_cluster_s, _prev_cluster_e, prev_cluster_mins = _merged_work_streak(
                previous["start_minute"],
                previous["end_minute"],
                [
                    (it["start_minute"], it["end_minute"])
                    for it in tasks_on_day
                    if it is not previous
                ],
                state.recovery_break_minutes,
            )
            needs_gap_break = (
                gap >= 2 * state.recovery_break_minutes
                or (
                    gap == state.recovery_break_minutes
                    and (
                        prev_cluster_mins >= state.continuous_work_minutes
                        or prev_cluster_mins + following["duration"] > state.continuous_work_minutes
                    )
                )
            )
            if (
                needs_gap_break
                and not overlaps_reserved_break
                and state.interval_is_available(break_start, break_end, d)
            ):
                break_events.append((break_start, {
                    "task": "Break",
                    "duration": state.recovery_break_minutes,
                    "start_time": state.minutes_to_time(break_start),
                    "end_time": state.minutes_to_time(break_end),
                    "date": str(d),
                    "type": "break",
                    "reason": [
                        f"{state.recovery_break_minutes}-minute recovery break between work blocks"
                    ],
                    "explanation": (
                        f"{state.recovery_break_minutes}-minute recovery break between work blocks."
                    ),
                }))

        final_day_schedule = sorted(
            [(item["start_minute"], item) for item in tasks_on_day] + break_events,
            key=lambda event: event[0],
        )
        final_day_schedule = [item for _, item in final_day_schedule]

        # Include unplaced tasks assigned to this date
        final_day_schedule.extend(unscheduled_by_date[d])

        available_cap = (
            free_minutes_by_date[d]
            - theoretical_break_minutes_by_date[d]
            + manual_minutes_by_date[d]
        )
        scheduled_mins = sum(
            entry["duration"] for entry in final_day_schedule if entry.get("type") == "task"
        )
        unused_mins = max(0, available_cap - scheduled_mins)
        unscheduled_cnt = sum(
            1 for entry in final_day_schedule if entry.get("type") == "unscheduled"
        )

        days.append({
            "date": str(d),
            "day_name": d.strftime("%A"),
            "short_date": d.strftime("%b %d"),
            "is_today": d == planning_start,
            "readiness": "known" if d == planning_start else "unknown",
            "readiness_score": today_readiness_score if d == planning_start else None,
            "readiness_details": today_readiness if d == planning_start else None,
            "available_minutes": available_cap,
            "scheduled_minutes": scheduled_mins,
            "unused_minutes": unused_mins,
            "unscheduled_count": unscheduled_cnt,
            "schedule": final_day_schedule,
        })

        weekly_overview.append({
            "date": str(d),
            "day_name": d.strftime("%A"),
            "short_date": d.strftime("%b %d"),
            "is_today": d == planning_start,
            "available_minutes": available_cap,
            "scheduled_minutes": scheduled_mins,
            "unused_minutes": unused_mins,
            "tasks": [
                {
                    "task_id": t["task_id"],
                    "name": t["task"],
                    "duration": t["duration"],
                    "start_time": t["start_time"],
                    "end_time": t["end_time"],
                    "explanation": t.get("explanation"),
                }
                for t in final_day_schedule
                if t.get("type") == "task"
            ],
        })

    _append_external_google_tasks(
        state,
        horizon_dates,
        days,
        weekly_overview,
        unscheduled_tasks,
        include_fallback_unscheduled=False,
    )
    target_day = next((day for day in days if day["date"] == str(target_date)), days[0])

    is_target_today = (target_date == planning_start)
    return {
        "date": str(target_date),
        "energy": state.current_energy if is_target_today else None,
        "circadian_energy": state.circadian_energy() if is_target_today else None,
        "wearable_energy": state.wearable_energy() if is_target_today else None,
        "effective_energy": effective_energy if is_target_today else None,
        "readiness": "known" if is_target_today else "unknown",
        "readiness_score": today_readiness_score if is_target_today else None,
        "readiness_details": today_readiness if is_target_today else None,
        "current_energy": state.current_energy,
        "start_of_day": state.start_of_day,
        "end_of_day": state.end_of_day,
        "time_preference_profile": time_profile.summary(),
        "boundary_conflicts": boundary_conflicts,
        "available_minutes": target_day["available_minutes"],
        "scheduled_minutes": target_day["scheduled_minutes"],
        "unused_minutes": target_day["unused_minutes"],
        "unscheduled_count": target_day["unscheduled_count"],
        "tasks_total": len(active_tasks),
        "active_tasks_count": len(active_tasks),
        "completed_tasks_count": len(state.tasks) - len(active_tasks),
        "schedule": target_day["schedule"],
        "days": days,
        "weekly_overview": weekly_overview,
        "unscheduled_tasks": unscheduled_tasks,
        "deadline_warnings": deadline_warnings,
        "horizon_start": str(horizon_dates[0]),
        "horizon_end": str(horizon_dates[-1]),
        "message": "Seven-day schedule generated from waking hours, preferred hours, energy fit, priority, and feedback.",
    }
