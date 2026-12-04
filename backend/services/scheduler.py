from datetime import date, timedelta
from typing import Any

from ml.personalization import train_model
from services.readiness import calculate_readiness
from services.state import UserState, get_user_state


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

    planning_start = date.today()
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
                if item.get("type") == "task" and item.get("task_id") != task_id:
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
) -> list[tuple[int, int]]:
    """Returns sorted non-overlapping (start_minute, end_minute) free contiguous intervals."""
    state = user_state or get_user_state()
    free_intervals = state.get_free_intervals(candidate_date)
    if not free_intervals:
        return []

    reserved = sorted(reserved_intervals or [])
    chunks: list[tuple[int, int]] = []

    for win_start, win_end in free_intervals:
        effective_end = min(win_end, cutoff)
        if win_start >= effective_end:
            continue

        overlapping: list[tuple[int, int]] = []
        for r_start, r_end in reserved:
            if r_end > win_start and r_start < effective_end:
                overlapping.append((max(win_start, r_start), min(effective_end, r_end)))

        cursor = win_start
        for o_start, o_end in sorted(overlapping):
            if o_start > cursor:
                chunks.append((cursor, o_start))
            cursor = max(cursor, o_end)
        if cursor < effective_end:
            chunks.append((cursor, effective_end))

    return [c for c in chunks if c[1] > c[0]]


def generate_schedule_payload(
    target_date_str: str | None = None,
    user_state: UserState | None = None,
) -> dict:
    state = user_state or get_user_state()
    planning_start = date.today()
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
        unscheduled_tasks = [{
            "task_id": task.id,
            "task": task.name,
            "difficulty": task.difficulty,
            "importance": task.importance,
            "duration": task.duration,
            "total_duration": task.duration,
            "session_index": 1,
            "session_count": 1,
            "deadline": str(task.deadline) if task.deadline else None,
            "type": "unscheduled",
            "reason": "No availability windows have been configured yet.",
            "explanation": "No availability windows have been configured yet.",
        } for task in active_tasks]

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

    scored_tasks.sort(key=lambda item: item["score"], reverse=True)

    day_reserved: dict[date, list[tuple[int, int]]] = {d: [] for d in horizon_dates}
    day_scheduled_tasks: dict[date, list[dict]] = {d: [] for d in horizon_dates}
    unscheduled_tasks: list[dict] = []
    unscheduled_by_date: dict[date, list[dict]] = {d: [] for d in horizon_dates}
    manually_placed_ids: set[int] = set()

    # Lock in manual placements that remain valid without conflicts
    for task_id, placement in list(state.manual_placements.items()):
        task = next((t for t in state.tasks if t.id == task_id), None)
        if task is None or task.completed:
            continue
        p_date = placement.get("date")
        p_start_str = placement.get("start_time")
        if not p_date or not p_start_str or p_date not in horizon_dates:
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

        day_scheduled_tasks[p_date].append({
            "task_id": task.id,
            "task": task.name,
            "difficulty": task.difficulty,
            "importance": task.importance,
            "duration": task.duration,
            "total_duration": task.duration,
            "session_index": 1,
            "session_count": 1,
            "deadline": str(task.deadline) if task.deadline else None,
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
        })
        manually_placed_ids.add(task.id)

    # Schedule remaining unplaced tasks
    MIN_SESSION_DURATION = 30

    for item in scored_tasks:
        task = item["task"]
        if task.id in manually_placed_ids:
            continue

        # Soft weekday preference: partition feasible dates before deadline into weekdays then weekends
        feasible_dates = [d for d in horizon_dates if task.deadline is None or d <= task.deadline]
        weekdays = [d for d in feasible_dates if d.weekday() < 5]
        weekends = [d for d in feasible_dates if d.weekday() >= 5]
        candidate_dates = weekdays + weekends

        task_sessions: list[tuple[date, int, int, int]] = []
        remaining_duration = task.duration

        # If deadline is today and today cannot hold the full task, respect strict deadline constraint:
        if task.deadline is not None and task.deadline == planning_start:
            today_capacity = sum(
                (c[1] - c[0])
                for c in get_free_contiguous_chunks(planning_start, day_reserved[planning_start], cutoff, user_state=state)
            )
            if today_capacity < task.duration:
                # Cannot complete before today's deadline; leave unscheduled
                candidate_dates = []

        # Allocate feasible sessions across candidate dates
        for candidate_date in candidate_dates:
            if remaining_duration <= 0:
                break

            chunks = get_free_contiguous_chunks(candidate_date, day_reserved[candidate_date], cutoff, user_state=state)
            if not chunks:
                continue

            for c_start, c_end in chunks:
                if remaining_duration <= 0:
                    break
                chunk_len = c_end - c_start
                if chunk_len <= 0:
                    continue

                if chunk_len >= remaining_duration:
                    alloc = remaining_duration
                elif remaining_duration > 30 and chunk_len >= 30:
                    alloc = chunk_len
                    leftover = remaining_duration - alloc
                    if 0 < leftover < 30 and (remaining_duration - 30) >= 30:
                        alloc = remaining_duration - 30
                    if alloc < 30:
                        continue
                else:
                    continue

                s_start = c_start
                s_end = c_start + alloc
                day_reserved[candidate_date].append((s_start, s_end))
                task_sessions.append((candidate_date, s_start, s_end, alloc))
                remaining_duration -= alloc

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
                "task": session_task_name,
                "original_task_name": task.name,
                "difficulty": task.difficulty,
                "importance": task.importance,
                "duration": s_dur,
                "total_duration": task.duration,
                "session_index": s_idx,
                "session_count": total_sessions,
                "deadline": str(task.deadline) if task.deadline else None,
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
                unplaced_entry = {
                    "task_id": task.id,
                    "task": task.name,
                    "difficulty": task.difficulty,
                    "importance": task.importance,
                    "duration": task.duration,
                    "total_duration": task.duration,
                    "deadline": str(task.deadline) if task.deadline else None,
                    "type": "unscheduled",
                    "reason": reason,
                    "explanation": reason,
                }
            else:
                remainder_reason = f"Only {task.duration - remaining_duration} of {task.duration}m scheduled; {remaining_duration}m unscheduled due to limited capacity before deadline."
                unplaced_entry = {
                    "task_id": task.id,
                    "task": f"{task.name} (Remainder)",
                    "original_task_name": task.name,
                    "difficulty": task.difficulty,
                    "importance": task.importance,
                    "duration": remaining_duration,
                    "total_duration": task.duration,
                    "scheduled_duration": task.duration - remaining_duration,
                    "unscheduled_duration": remaining_duration,
                    "deadline": str(task.deadline) if task.deadline else None,
                    "type": "unscheduled",
                    "reason": remainder_reason,
                    "explanation": remainder_reason,
                }
            unscheduled_tasks.append(unplaced_entry)
            unscheduled_by_date[target_day_for_unplaced].append(unplaced_entry)

    # Build schedules with recovery breaks for each day
    days = []
    weekly_overview = []

    for d in horizon_dates:
        tasks_on_day = sorted(day_scheduled_tasks[d], key=lambda item: item.get("start_minute", 9999))
        final_day_schedule = []

        for index, item in enumerate(tasks_on_day):
            if index > 0 and final_day_schedule and final_day_schedule[-1]["type"] == "task":
                gap = item["start_minute"] - final_day_schedule[-1]["end_minute"]
                if gap >= 30:
                    break_start = final_day_schedule[-1]["end_minute"]
                    break_end = break_start + 15
                    if state.interval_is_available(break_start, break_end, d):
                        final_day_schedule.append({
                            "task": "Break",
                            "duration": 15,
                            "start_time": state.minutes_to_time(break_start),
                            "end_time": state.minutes_to_time(break_end),
                            "date": str(d),
                            "type": "break",
                            "reason": ["15-minute recovery break between work blocks"],
                            "explanation": "15-minute recovery break between work blocks.",
                        })
            final_day_schedule.append(item)

        # Include unplaced tasks assigned to this date
        final_day_schedule.extend(unscheduled_by_date[d])

        available_cap = state.available_minutes(d)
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
        "horizon_start": str(horizon_dates[0]),
        "horizon_end": str(horizon_dates[-1]),
        "message": "Seven-day schedule generated from energy fit, task priority, and availability.",
    }
