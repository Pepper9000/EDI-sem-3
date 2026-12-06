from datetime import date, datetime, timedelta
from typing import Any

from ml.personalization import train_model
from models.schemas import DEFAULT_CONTINUOUS_WORK_MINUTES, DEFAULT_RECOVERY_BREAK_MINUTES
from services.readiness import calculate_readiness
from services.state import UserState, get_user_state


def _local_now() -> datetime:
    return datetime.now()


def _ceil_to_quarter_hour(now: datetime) -> int:
    minute_of_day = now.hour * 60 + now.minute
    if now.second or now.microsecond:
        minute_of_day += 1
    return ((minute_of_day + 14) // 15) * 15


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

    end_min = start_min + task.duration
    cutoff = state.time_to_minutes(state.end_of_day)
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
            "Proposed time slot is outside your configured availability windows or conflicts with a busy block.",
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

    p_end_min = p_start_min + new_duration
    cutoff = state.time_to_minutes(state.end_of_day)

    # 2. Cutoff check: task cannot exceed the configured end of day
    if p_end_min > cutoff:
        return (
            False,
            f"Cannot update task: with duration {new_duration}m, manually placed slot on {p_date} ends at {state.minutes_to_time(p_end_min)}, exceeding the {state.end_of_day} cutoff.",
        )

    # 3. Availability and busy intervals check
    if not state.interval_is_available(p_start_min, p_end_min, p_date):
        return (
            False,
            f"Cannot update task: with duration {new_duration}m, manually placed slot on {p_date} ({p_start_str} - {state.minutes_to_time(p_end_min)}) falls outside configured availability or conflicts with a busy block.",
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
) -> str:
    if is_manual:
        return f"Manually placed at {start_time} on {target_date}. This placement was chosen manually by you."

    if not is_today:
        parts = [f"Scheduled at {start_time} on {target_date} because this was the earliest feasible slot within your availability"]
        if urgency >= 4 and task.deadline:
            parts.append(f"the task is approaching its deadline ({task.deadline})")
        elif task.importance >= 4:
            parts.append("the task has high priority")
        elif task.importance <= 2:
            parts.append("the task has lower priority")
        else:
            parts.append("the task has standard priority")
        parts_str = ", ".join(parts)
        return f"{parts_str}, and energy readiness is unknown for future dates."

    # Today
    slot_desc = f"Scheduled at {start_time} because this was the earliest feasible slot"
    if has_busy_avoided:
        slot_desc += " avoiding existing busy blocks"

    factors = [slot_desc]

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
    cutoff = state.time_to_minutes(state.end_of_day)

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

    # If no availability windows exist at all in the system
    if not state.availability_windows:
        horizon_end = horizon_dates[-1]
        unscheduled_tasks = []
        deadline_warnings = []
        for task in active_tasks:
            indiv_slack = (
                -task.duration
                if task.deadline is not None and planning_start <= task.deadline <= horizon_end
                else None
            )
            d_status, d_slack = _compute_deadline_status_and_slack(
                task=task,
                planning_start=planning_start,
                horizon_end=horizon_end,
                scheduled_duration=0,
                indiv_slack=indiv_slack,
                edf_slack=None,
                is_manual=False,
            )
            entry = {
                "task_id": task.id,
                **_task_occurrence_metadata(task),
                "task": task.name,
                "difficulty": task.difficulty,
                "importance": task.importance,
                "duration": task.duration,
                "total_duration": task.duration,
                "session_index": 1,
                "session_count": 1,
                "deadline": str(task.deadline) if task.deadline else None,
                "deadline_status": d_status,
                "deadline_slack_minutes": d_slack,
                "type": "unscheduled",
                "reason": "No availability windows have been configured yet.",
                "explanation": "No availability windows have been configured yet.",
            }
            unscheduled_tasks.append(entry)
            if d_status in {"missed", "at_risk"}:
                deadline_warnings.append({
                    "task_id": task.id,
                    "task": task.name,
                    "deadline": str(task.deadline),
                    "deadline_status": d_status,
                    "required_minutes": task.duration,
                    "scheduled_minutes": 0,
                    "shortfall_minutes": task.duration,
                    "deadline_slack_minutes": d_slack,
                    "reason": "No availability windows have been configured yet.",
                })

        days = []
        for d in horizon_dates:
            day_schedule = unscheduled_tasks if d == target_date else []
            days.append({
                "date": str(d),
                "day_name": d.strftime("%A"),
                "short_date": d.strftime("%b %d"),
                "is_today": d == planning_start,
                "readiness": "known" if d == planning_start else "unknown",
                "readiness_score": today_readiness_score if d == planning_start else None,
                "available_minutes": 0,
                "scheduled_minutes": 0,
                "unused_minutes": 0,
                "unscheduled_count": len(unscheduled_tasks) if d == target_date else 0,
                "schedule": day_schedule,
            })

        weekly_overview = [{
            "date": str(d),
            "day_name": d.strftime("%A"),
            "short_date": d.strftime("%b %d"),
            "is_today": d == planning_start,
            "available_minutes": 0,
            "scheduled_minutes": 0,
            "unused_minutes": 0,
            "tasks": [],
        } for d in horizon_dates]

        target_day = next(day for day in days if day["date"] == str(target_date))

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
            "end_of_day": state.end_of_day,
            "available_minutes": 0,
            "scheduled_minutes": 0,
            "unused_minutes": 0,
            "unscheduled_count": len(unscheduled_tasks),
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
            "message": "No availability windows have been configured yet. Add one or more free windows before generating a schedule.",
        }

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
    manual_entries_by_key: dict[tuple[str, int], dict] = {}

    # Lock in manual placements that remain valid without conflicts
    for task_id, placement in list(state.manual_placements.items()):
        task = next((t for t in state.tasks if t.id == task_id), None)
        if task is None or task.completed:
            continue
        p_date = placement.get("date")
        p_start_str = placement.get("start_time")
        if not p_date or not p_start_str or p_date not in horizon_dates:
            continue
        if task.occurrence_date is not None and p_date != task.occurrence_date:
            continue
        if task.deadline is not None and p_date > task.deadline:
            continue
        try:
            p_start = state.time_to_minutes(p_start_str)
        except Exception:
            continue
        p_end = p_start + task.duration
        if p_end > cutoff:
            continue
        if not state.interval_is_available(p_start, p_end, p_date):
            continue
        if state.conflicts_with_reserved(p_start, p_end, day_reserved[p_date]):
            continue

        day_reserved[p_date].append((p_start, p_end))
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

        entry = {
            "task_id": task.id,
            **_task_occurrence_metadata(task),
            "task": task.name,
            "difficulty": task.difficulty,
            "importance": task.importance,
            "duration": task.duration,
            "total_duration": task.duration,
            "session_index": 1,
            "session_count": 1,
            "deadline": str(task.deadline) if task.deadline else None,
            "deadline_status": "none",
            "deadline_slack_minutes": None,
            "start_time": p_start_str,
            "end_time": state.minutes_to_time(p_end),
            "date": str(p_date),
            "type": "task",
            "energy_fit": state.energy_fit_score(task, user_energy) if is_today else None,
            "urgency": task_urgency,
            "predicted_success": 0.5,
            "explanation": explanation,
            "reason": reason,
            "start_minute": p_start,
            "end_minute": p_end,
            "is_manual": True,
        }
        day_scheduled_tasks[p_date].append(entry)
        manually_placed_ids.add(task.id)
        t_key = _task_key(task)
        manually_placed_keys.add(t_key)
        manual_entries_by_key[t_key] = entry

    # 1. Calculate actual available scheduling capacity for Days 1-7 after manual placements & hard constraints
    initial_chunks_by_date: dict[date, list[tuple[int, int]]] = {}
    recovery_breaks_by_date: dict[date, list[tuple[int, int]]] = {}
    free_minutes_by_date: dict[date, int] = {}
    manual_minutes_by_date: dict[date, int] = {}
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
        initial_chunks_by_date[d] = work_chunks
        recovery_breaks_by_date[d] = recovery_breaks

    # Update deadline status & slack for manually placed tasks
    for t_key, entry in manual_entries_by_key.items():
        task = next((t for t in active_tasks if _task_key(t) == t_key), None)
        if task is None:
            continue
        indiv_slack: int | None = None
        if task.deadline is not None and planning_start <= task.deadline <= horizon_end:
            feas_d = _feasible_dates_for_task(task, horizon_dates, planning_start)
            indiv_slack = _usable_minutes_for_duration(task.duration, initial_chunks_by_date, feas_d)
        d_status, d_slack = _compute_deadline_status_and_slack(
            task=task,
            planning_start=planning_start,
            horizon_end=horizon_end,
            scheduled_duration=task.duration,
            indiv_slack=indiv_slack,
            edf_slack=None,
            is_manual=True,
        )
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
            indiv_alloc, _ = _allocate_in_chunks_sim(task.duration, initial_chunks_by_date, feas_d)
            usable_cap = _usable_minutes_for_duration(task.duration, initial_chunks_by_date, feas_d)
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
        if _is_edf_set_feasible(protected_tasks + [candidate], initial_chunks_by_date, horizon_dates, planning_start):
            protected_tasks.append(candidate)
            protected_keys.add(c_key)

    # Compute cumulative EDF slack per in-horizon deadline task
    edf_slack_by_key: dict[tuple[str, int], int | None] = {}
    for item in in_horizon_deadline_scored:
        task = item["task"]
        t_key = _task_key(task)
        feas_d = _feasible_dates_for_task(task, horizon_dates, planning_start)
        up_to_deadline = [p for p in protected_tasks if p.deadline <= task.deadline]
        sim_chunks = {d: list(chunks) for d, chunks in initial_chunks_by_date.items()}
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
        test_chunks = {d: list(chunks) for d, chunks in current_chunks_by_date.items()}
        test_chunks[c_date] = _consume_chunk_interval(
            test_chunks[c_date], c_idx, alloc_mins, alloc_start
        )
        check_list = list(other_prot)
        if cur_is_prot and rem_after > 0:
            check_list.append(_RemainderTask(cur_task.id, rem_after, cur_task.deadline))
        return _is_edf_set_feasible(check_list, test_chunks, horizon_dates, planning_start)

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

        # Allocate feasible sessions across candidate dates with deadline-slot protection
        for candidate_date in candidate_dates:
            if remaining_duration <= 0:
                break

            day_chunks = current_chunks_by_date[candidate_date]
            preferred_slots: list[tuple[int, int, int | None]] = []
            # Neutral difficulty keeps its existing chronological allocation behavior.
            circadian_available = task.difficulty != 3
            if circadian_available:
                for chunk_idx, (c_start, c_end) in enumerate(day_chunks):
                    latest_start = c_end - remaining_duration
                    if latest_start < c_start:
                        continue
                    slot_starts = {c_start}
                    slot_starts.update(
                        hour * 60
                        for hour in range(c_start // 60 + 1, 24)
                        if hour * 60 <= latest_start
                    )
                    for slot_start in slot_starts:
                        circadian_energy = state.circadian_energy_for_hour(slot_start // 60)
                        if circadian_energy is None:
                            circadian_available = False
                        fit = (
                            state.energy_fit_score(task, circadian_energy)
                            if circadian_energy is not None
                            else None
                        )
                        preferred_slots.append((slot_start, chunk_idx, fit))

            if circadian_available and preferred_slots:
                preferred_slots.sort(
                    key=lambda slot: (
                        -(slot[2] or 0),
                        slot[0],
                        slot[1],
                    )
                )
            else:
                preferred_slots.sort(key=lambda slot: (slot[0], slot[1]))

            for slot_start, chunk_idx, _ in preferred_slots:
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
                day_reserved[candidate_date].append((slot_start, slot_end))
                current_chunks_by_date[candidate_date] = _consume_chunk_interval(
                    day_chunks,
                    chunk_idx,
                    remaining_duration,
                    slot_start,
                )
                task_sessions.append(
                    (candidate_date, slot_start, slot_end, remaining_duration)
                )
                remaining_duration = 0
                break

            if remaining_duration <= 0:
                break

            chunk_idx = 0
            while chunk_idx < len(day_chunks) and remaining_duration > 0:
                c_start, c_end = day_chunks[chunk_idx]
                chunk_len = c_end - c_start
                if chunk_len <= 0:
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
                    search_hi = min(max_split, chunk_len - needed_in_chunk)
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
                day_reserved[candidate_date].append((s_start, s_end))
                current_chunks_by_date[candidate_date] = _consume_chunk_interval(day_chunks, chunk_idx, alloc)
                day_chunks = current_chunks_by_date[candidate_date]
                task_sessions.append((candidate_date, s_start, s_end, alloc))
                remaining_duration -= alloc

                if alloc < chunk_len:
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
            if (
                gap >= 2 * state.recovery_break_minutes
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
            - sum(end - start for start, end in recovery_breaks_by_date[d])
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
        "end_of_day": state.end_of_day,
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
        "message": "Seven-day schedule generated from energy fit, task priority, and availability.",
    }
