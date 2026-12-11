import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import os
from pathlib import Path
from typing import Any

from fastapi import Depends, Header, HTTPException, Request, status

from models.schemas import (
    DEFAULT_CONTINUOUS_WORK_MINUTES,
    DEFAULT_END_OF_DAY,
    DEFAULT_RECOVERY_BREAK_MINUTES,
    DEFAULT_START_OF_DAY,
    Availability,
    DailyCheckIn,
    Feedback,
    Task,
    TimeBlock,
    WearableData,
)
from services import auth, db


@dataclass
class UserState:
    user_id: int
    db_path: Path
    tasks: list[Task] = field(default_factory=list)
    manual_placements: dict[int, dict] = field(default_factory=dict)
    manual_section_placements: list[dict] = field(default_factory=list)
    availability_windows: list[Availability] = field(default_factory=list)
    time_blocks: list[TimeBlock] = field(default_factory=list)
    external_busy_blocks: list[TimeBlock] = field(default_factory=list)
    external_tasks: list[Task] = field(default_factory=list)
    recurring_busy_rules: list[dict] = field(default_factory=list)
    recurring_busy_exceptions: set[tuple[int, str]] = field(default_factory=set)
    current_energy: int = 3
    start_of_day: str = DEFAULT_START_OF_DAY
    end_of_day: str = DEFAULT_END_OF_DAY
    continuous_work_minutes: int = DEFAULT_CONTINUOUS_WORK_MINUTES
    recovery_break_minutes: int = DEFAULT_RECOVERY_BREAK_MINUTES
    wearable_data: WearableData | None = None
    feedback_data: list[Feedback] = field(default_factory=list)
    daily_checkins: dict[date, DailyCheckIn] = field(default_factory=dict)
    next_task_id: int = 1

    @classmethod
    def load(cls, user_id: int = db.LEGACY_OWNER_ID, db_path: Path | str | None = None) -> "UserState":
        target_path = Path(db_path).resolve() if db_path else get_active_db_path()
        data = db.load_all(target_path, user_id=user_id)
        daily_checkins = data.get("daily_checkins", {})
        current_energy = data["settings"]["current_energy"]
        today_checkin = daily_checkins.get(date.today())
        if today_checkin:
            current_energy = today_checkin.energy

        return cls(
            user_id=user_id,
            db_path=target_path,
            tasks=data["tasks"],
            manual_placements=data["manual_placements"],
            manual_section_placements=data.get("manual_section_placements", []),
            availability_windows=data["availability"],
            time_blocks=data["time_blocks"],
            external_busy_blocks=data.get("external_busy_blocks", []),
            external_tasks=data.get("external_tasks", []),
            recurring_busy_rules=data.get("recurring_busy_rules", []),
            recurring_busy_exceptions=set(data.get("recurring_busy_exceptions", set())),
            current_energy=current_energy,
            start_of_day=data["settings"].get("start_of_day", DEFAULT_START_OF_DAY),
            end_of_day=data["settings"].get("end_of_day", DEFAULT_END_OF_DAY),
            continuous_work_minutes=data["settings"]["continuous_work_minutes"],
            recovery_break_minutes=data["settings"]["recovery_break_minutes"],
            wearable_data=data["settings"]["wearable_data"],
            feedback_data=data["feedback"],
            daily_checkins=daily_checkins,
            next_task_id=data["next_task_id"],
        )

    def get_checkin_for_date(self, target_date: date) -> DailyCheckIn | None:
        return self.daily_checkins.get(target_date)

    def set_daily_checkin(self, checkin: DailyCheckIn) -> None:
        self.daily_checkins[checkin.date] = checkin
        if checkin.date == date.today():
            self.current_energy = checkin.energy

    def assign_task_id(self, task: Task) -> None:
        """Retained for compatibility; new tasks receive atomic IDs in db.add_task."""
        if task.id is not None and task.id >= self.next_task_id:
            self.next_task_id = task.id + 1

    @staticmethod
    def time_to_minutes(value: str) -> int:
        hour, minute = map(int, value.split(":"))
        return hour * 60 + minute

    @staticmethod
    def minutes_to_time(minutes: int) -> str:
        hour = minutes // 60
        minute = minutes % 60
        return f"{hour:02d}:{minute:02d}"

    @staticmethod
    def circadian_energy_for_hour(hour: int) -> int | None:
        if not 0 <= hour < 24:
            return None
        if 9 <= hour < 12:
            return 5
        if 12 <= hour < 14:
            return 3
        if 14 <= hour < 17:
            return 4
        if 17 <= hour < 20:
            return 3
        if 20 <= hour < 22:
            return 2
        return 1

    def circadian_energy(self) -> int:
        energy = self.circadian_energy_for_hour(datetime.now().hour)
        return energy if energy is not None else 1

    def wearable_energy(self) -> int:
        if self.wearable_data is None:
            return self.current_energy

        score = 0
        if self.wearable_data.sleep_hours >= 8:
            score += 2
        elif self.wearable_data.sleep_hours >= 6:
            score += 1
        if self.wearable_data.resting_heart_rate < 65:
            score += 1
        if self.wearable_data.hrv >= 50:
            score += 1
        if self.wearable_data.steps >= 7000:
            score += 1
        return max(1, min(5, score))

    def get_effective_energy(self) -> int:
        time_energy = self.circadian_energy()
        watch_energy = self.wearable_energy()
        return max(1, min(5, round((self.current_energy + time_energy + watch_energy) / 3)))

    @staticmethod
    def urgency_score(task: Task, current_date: date | None = None) -> int:
        if task.deadline is None:
            return 0
        today = current_date or date.today()
        remaining_days = (task.deadline - today).days
        if remaining_days <= 0:
            return 5
        if remaining_days == 1:
            return 4
        if remaining_days <= 3:
            return 3
        if remaining_days <= 7:
            return 2
        return 1

    @staticmethod
    def energy_fit_score(task: Task, energy_level: int) -> int:
        return max(1, min(5, 6 - abs(task.difficulty - energy_level)))

    def add_availability_window(self, window: Availability) -> bool:
        for existing in self.availability_windows:
            if (
                existing.date == window.date
                and existing.start_time == window.start_time
                and existing.end_time == window.end_time
            ):
                return False
        self.availability_windows.append(window)
        return True

    def _reserved_external_intervals_for_date(self, schedule_date: date) -> list[tuple[int, int]]:
        """Return minute intervals reserved by Google busy blocks and fixed-time imported tasks."""
        intervals = [
            (self.time_to_minutes(block.start_time), self.time_to_minutes(block.end_time))
            for block in self.get_effective_time_blocks_for_date(schedule_date)
            if block.type == "busy"
        ]
        for ext_task in self.external_tasks:
            if (
                not ext_task.completed
                and ext_task.time_precision == "fixed_time"
                and ext_task.scheduled_date == schedule_date
                and ext_task.scheduled_start_time
                and ext_task.scheduled_end_time
            ):
                s_min = self.time_to_minutes(ext_task.scheduled_start_time)
                e_min = self.time_to_minutes(ext_task.scheduled_end_time)
                if e_min > s_min:
                    intervals.append((s_min, e_min))
        return intervals

    def conflicts_with_busy(self, start: int, end: int, schedule_date: date) -> bool:
        for block_start, block_end in self._reserved_external_intervals_for_date(schedule_date):
            if start < block_end and end > block_start:
                return True
        return False

    def get_waking_day_bounds(self) -> tuple[int, int]:
        """Return validated (start_of_day_min, cutoff_min) bounds for a planning day."""
        try:
            day_start = self.time_to_minutes(self.start_of_day)
        except Exception:
            day_start = self.time_to_minutes(DEFAULT_START_OF_DAY)
        try:
            cutoff = self.time_to_minutes(self.end_of_day)
        except Exception:
            cutoff = self.time_to_minutes(DEFAULT_END_OF_DAY)
        if day_start >= cutoff:
            return self.time_to_minutes(DEFAULT_START_OF_DAY), self.time_to_minutes(DEFAULT_END_OF_DAY)
        return day_start, cutoff

    def get_merged_availability_intervals(self, schedule_date: date) -> list[tuple[int, int]]:
        """Return merged preferred-hours windows on schedule_date clipped to waking bounds."""
        day_start, cutoff = self.get_waking_day_bounds()
        intervals: list[tuple[int, int]] = []
        for window in self.availability_windows:
            if window.date != schedule_date:
                continue
            start = max(self.time_to_minutes(window.start_time), day_start)
            end = min(self.time_to_minutes(window.end_time), cutoff)
            if start < end:
                intervals.append((start, end))

        if not intervals:
            return []

        merged: list[tuple[int, int]] = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        return merged

    def interval_preference_overlap(self, start: int, end: int, schedule_date: date) -> float:
        """Return the fraction [0.0, 1.0] of [start, end) falling inside Preferred Hours."""
        dur = end - start
        if dur <= 0:
            return 0.0
        preferred = self.get_merged_availability_intervals(schedule_date)
        if not preferred:
            return 0.0
        covered = 0
        for p_start, p_end in preferred:
            overlap_start = max(start, p_start)
            overlap_end = min(end, p_end)
            if overlap_end > overlap_start:
                covered += overlap_end - overlap_start
        return min(1.0, covered / dur)

    def get_effective_time_blocks(self, horizon_dates: list[date] | None = None) -> list[TimeBlock]:
        if horizon_dates is None:
            planning_start = date.today()
            horizon_dates = [planning_start + timedelta(days=i) for i in range(7)]

        result: list[TimeBlock] = list(self.time_blocks)
        existing_keys = {
            (str(b.date), b.start_time, b.end_time, b.type)
            for b in result
        }

        for rule in self.recurring_busy_rules:
            rule_id = rule.get("id")
            target_weekdays = set(rule.get("weekdays", []))
            for d in horizon_dates:
                date_str = str(d)
                if rule_id is not None and (rule_id, date_str) in self.recurring_busy_exceptions:
                    continue
                if d.weekday() in target_weekdays:
                    key = (date_str, rule["start_time"], rule["end_time"], rule.get("type", "busy"))
                    if key not in existing_keys:
                        existing_keys.add(key)
                        result.append(
                            TimeBlock(
                                date=d,
                                start_time=rule["start_time"],
                                end_time=rule["end_time"],
                                type=rule.get("type", "busy"),
                                is_recurring=True,
                                recurring_rule_id=rule.get("id"),
                            )
                        )
        horizon_set = set(horizon_dates)
        for ext_block in self.external_busy_blocks:
            if ext_block.date in horizon_set:
                result.append(ext_block)
        result.sort(key=lambda b: (b.date, b.start_time))
        return result

    def get_effective_time_blocks_for_date(self, target_date: date) -> list[TimeBlock]:
        blocks_for_date = [b for b in self.time_blocks if b.date == target_date]
        existing_keys = {
            (b.start_time, b.end_time, b.type)
            for b in blocks_for_date
        }
        date_str = str(target_date)
        for rule in self.recurring_busy_rules:
            rule_id = rule.get("id")
            if rule_id is not None and (rule_id, date_str) in self.recurring_busy_exceptions:
                continue
            if target_date.weekday() in set(rule.get("weekdays", [])):
                key = (rule["start_time"], rule["end_time"], rule.get("type", "busy"))
                if key not in existing_keys:
                    existing_keys.add(key)
                    blocks_for_date.append(
                        TimeBlock(
                            date=target_date,
                            start_time=rule["start_time"],
                            end_time=rule["end_time"],
                            type=rule.get("type", "busy"),
                            is_recurring=True,
                            recurring_rule_id=rule.get("id"),
                        )
                    )
        for ext_block in self.external_busy_blocks:
            if ext_block.date == target_date:
                blocks_for_date.append(ext_block)
        blocks_for_date.sort(key=lambda b: b.start_time)
        return blocks_for_date

    def get_free_intervals(self, schedule_date: date) -> list[tuple[int, int]]:
        """Return schedulable intervals across [start_of_day, end_of_day) minus busy/external blocks."""
        day_start, cutoff = self.get_waking_day_bounds()
        if day_start >= cutoff:
            return []

        raw_busy = self._reserved_external_intervals_for_date(schedule_date)
        merged_busy: list[tuple[int, int]] = []
        for start, end in sorted(raw_busy):
            if start >= end:
                continue
            if merged_busy and start <= merged_busy[-1][1]:
                merged_busy[-1] = (merged_busy[-1][0], max(merged_busy[-1][1], end))
            else:
                merged_busy.append((start, end))

        free_intervals: list[tuple[int, int]] = []
        cursor = day_start
        for b_start, b_end in merged_busy:
            if b_end <= cursor or b_start >= cutoff:
                continue
            if b_start > cursor:
                free_intervals.append((cursor, min(b_start, cutoff)))
            cursor = max(cursor, min(b_end, cutoff))
            if cursor >= cutoff:
                break
        if cursor < cutoff:
            free_intervals.append((cursor, cutoff))

        return free_intervals

    def interval_is_available(self, start: int, end: int, schedule_date: date) -> bool:
        for free_start, free_end in self.get_free_intervals(schedule_date):
            if free_start <= start and end <= free_end:
                return True
        return False

    @staticmethod
    def conflicts_with_reserved(start: int, end: int, reserved_intervals: list[tuple[int, int]] | None) -> bool:
        if not reserved_intervals:
            return False
        for reserved_start, reserved_end in reserved_intervals:
            if start < reserved_end and end > reserved_start:
                return True
        return False

    def find_task_slot(self, task_duration: int, schedule_date: date, reserved_intervals: list[tuple[int, int]] | None = None) -> int | None:
        for free_start, free_end in self.get_free_intervals(schedule_date):
            start_candidate = free_start
            while start_candidate + task_duration <= free_end:
                candidate_end = start_candidate + task_duration
                if not self.conflicts_with_reserved(start_candidate, candidate_end, reserved_intervals):
                    return start_candidate
                start_candidate += 15
        return None

    def available_minutes(self, schedule_date: date) -> int:
        return sum(end - start for start, end in self.get_free_intervals(schedule_date))

    @staticmethod
    def build_reason_list(
        task: Task,
        energy_level: int | None = None,
        urgency: int = 0,
        probability: float = 0.5,
        is_today: bool = True,
        is_manual: bool = False,
    ) -> list[str]:
        reasons: list[str] = []
        if is_manual:
            reasons.append("Manual placement")
        if task.difficulty >= 4:
            reasons.append("High difficulty")
        if task.importance >= 4:
            reasons.append("High importance")
        if urgency >= 3:
            reasons.append("Deadline approaching")
        if not is_manual:
            if is_today and energy_level is not None:
                if abs(task.difficulty - energy_level) <= 1:
                    reasons.append("Good energy match")
                elif task.difficulty > energy_level:
                    reasons.append("Scheduled despite lower energy")
                else:
                    reasons.append("Lower complexity fits current energy")
            elif not is_today:
                reasons.append("Readiness unknown for future date")
        if is_today and probability >= 0.7:
            reasons.append("Strong completion likelihood")
        elif is_today and probability < 0.4:
            reasons.append("Model confidence is still modest")
        return reasons[:4]


# Active context and seams
active_db_path: Path | None = None
active_user_id: int = db.LEGACY_OWNER_ID

_test_user_id_ctx: contextvars.ContextVar[int | None] = contextvars.ContextVar("_test_user_id_ctx", default=None)


def get_active_db_path() -> Path:
    global active_db_path
    if active_db_path is not None:
        return active_db_path
    return db.get_default_db_path()


def set_active_db_path(p: Path | str | None) -> None:
    global active_db_path
    active_db_path = Path(p).resolve() if p else None


def init_state(db_path: Path | str | None = None) -> None:
    target_path = Path(db_path).resolve() if db_path else db.get_default_db_path()
    set_active_db_path(target_path)
    db.init_db(target_path)


@contextmanager
def user_scope(user_id: int):
    token = _test_user_id_ctx.set(user_id)
    try:
        yield
    finally:
        _test_user_id_ctx.reset(token)


def get_current_user(
    request: Request = None,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    # In-process test context override seam (e.g. user_scope)
    ctx_uid = _test_user_id_ctx.get()
    if ctx_uid is not None:
        target_path = Path(db_path).resolve() if db_path else get_active_db_path()
        user = db.get_user_by_id(ctx_uid, db_path=target_path)
        if user:
            if not user.get("is_active", 1):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User account is inactive",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return user
        return {"id": ctx_uid, "username": f"user_{ctx_uid}", "email": None, "is_active": 1}

    auth_header = authorization
    if not auth_header and request is not None:
        auth_header = request.headers.get("Authorization")

    if not auth_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    parts = auth_header.strip().split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication scheme",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = parts[1]
    payload = auth.decode_access_token(token)

    sub = payload.get("sub")
    if sub is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = int(sub)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    target_path = Path(db_path).resolve() if db_path else get_active_db_path()
    user = db.get_user_by_id(user_id, db_path=target_path)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.get("is_active", 1):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_version = payload.get("token_version", 1)
    user_token_version = user.get("token_version", 1)
    if token_version != user_token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def get_current_user_id(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> int:
    if isinstance(current_user, dict) and "id" in current_user:
        return current_user["id"]
    if isinstance(current_user, int):
        return current_user
    ctx_uid = _test_user_id_ctx.get()
    return ctx_uid if ctx_uid is not None else active_user_id


def get_user_state(
    request: Request = None,
    user_id: int = Depends(get_current_user_id),
    db_path: Path | str | None = None,
) -> UserState:
    if isinstance(user_id, int):
        uid = user_id
    elif isinstance(user_id, dict) and "id" in user_id:
        uid = user_id["id"]
    else:
        ctx_uid = _test_user_id_ctx.get()
        uid = ctx_uid if ctx_uid is not None else active_user_id
    return UserState.load(user_id=uid, db_path=db_path or get_active_db_path())


# Backward-compatible static functions
time_to_minutes = UserState.time_to_minutes
minutes_to_time = UserState.minutes_to_time
urgency_score = UserState.urgency_score
energy_fit_score = UserState.energy_fit_score
conflicts_with_reserved = UserState.conflicts_with_reserved
build_reason_list = UserState.build_reason_list


# Backward-compatible delegation functions
def get_checkin_for_date(target_date: date) -> DailyCheckIn | None:
    return get_user_state().get_checkin_for_date(target_date)


def set_daily_checkin(checkin: DailyCheckIn) -> None:
    get_user_state().set_daily_checkin(checkin)


def assign_task_id(task: Task) -> None:
    get_user_state().assign_task_id(task)


def circadian_energy() -> int:
    return get_user_state().circadian_energy()


def wearable_energy() -> int:
    return get_user_state().wearable_energy()


def get_effective_energy() -> int:
    return get_user_state().get_effective_energy()


def add_availability_window(window: Availability) -> bool:
    return get_user_state().add_availability_window(window)


def conflicts_with_busy(start: int, end: int, schedule_date: date) -> bool:
    return get_user_state().conflicts_with_busy(start, end, schedule_date)


def get_merged_availability_intervals(schedule_date: date) -> list[tuple[int, int]]:
    return get_user_state().get_merged_availability_intervals(schedule_date)


def get_effective_time_blocks(horizon_dates: list[date] | None = None) -> list[TimeBlock]:
    return get_user_state().get_effective_time_blocks(horizon_dates)


def get_effective_time_blocks_for_date(target_date: date) -> list[TimeBlock]:
    return get_user_state().get_effective_time_blocks_for_date(target_date)


def get_free_intervals(schedule_date: date) -> list[tuple[int, int]]:
    return get_user_state().get_free_intervals(schedule_date)


def interval_is_available(start: int, end: int, schedule_date: date) -> bool:
    return get_user_state().interval_is_available(start, end, schedule_date)


def find_task_slot(task_duration: int, schedule_date: date, reserved_intervals: list[tuple[int, int]] | None = None) -> int | None:
    return get_user_state().find_task_slot(task_duration, schedule_date, reserved_intervals)


def available_minutes(schedule_date: date) -> int:
    return get_user_state().available_minutes(schedule_date)


# Module-level __getattr__ for legacy property access (no mutable globals stored)
def __getattr__(name: str) -> Any:
    if name in (
        "tasks", "current_energy", "feedback_data", "time_blocks",
        "recurring_busy_rules", "recurring_busy_exceptions", "availability_windows",
        "wearable_data", "next_task_id", "end_of_day", "continuous_work_minutes",
        "recovery_break_minutes", "manual_placements",
        "daily_checkins",
    ):
        state = get_user_state()
        return getattr(state, name)
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
