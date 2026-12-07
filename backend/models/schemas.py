from datetime import date as dt_date, time as dt_time
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

date = dt_date
time = dt_time

DEFAULT_CONTINUOUS_WORK_MINUTES = 90
DEFAULT_RECOVERY_BREAK_MINUTES = 15


class TaskRecurrence(BaseModel):
    frequency: Literal["daily", "weekly", "custom"] = "daily"
    interval_value: int = Field(default=1, ge=1, le=365)
    interval_unit: Literal["days", "weeks"] = "days"
    weekdays: list[int] = Field(default_factory=list)
    end_condition: Literal["never", "date", "count"] = "never"
    end_date: dt_date | None = None
    max_occurrences: int | None = Field(default=None, ge=1, le=10000)

    @model_validator(mode="after")
    def validate_recurrence(self) -> "TaskRecurrence":
        if len(set(self.weekdays)) != len(self.weekdays) or any(
            weekday not in range(7) for weekday in self.weekdays
        ):
            raise ValueError("Weekdays must be unique values from 0 (Monday) to 6 (Sunday).")
        if self.frequency == "daily" and (
            self.interval_value != 1 or self.interval_unit != "days" or self.weekdays
        ):
            raise ValueError("Daily recurrence uses a one-day interval and no weekday selection.")
        if self.frequency == "weekly" and (
            self.interval_value != 1 or self.interval_unit != "weeks" or not self.weekdays
        ):
            raise ValueError("Weekly recurrence requires one or more weekdays.")
        if self.frequency == "custom" and self.weekdays:
            raise ValueError("Custom interval recurrence is anchored to its start date, not selected weekdays.")
        if self.end_condition == "date" and self.end_date is None:
            raise ValueError("An end date is required for date-limited recurrence.")
        if self.end_condition != "date" and self.end_date is not None:
            raise ValueError("An end date is only valid for date-limited recurrence.")
        if self.end_condition == "count" and self.max_occurrences is None:
            raise ValueError("A maximum occurrence count is required for count-limited recurrence.")
        if self.end_condition != "count" and self.max_occurrences is not None:
            raise ValueError("A maximum occurrence count is only valid for count-limited recurrence.")
        return self


class Task(BaseModel):
    id: int | None = None
    name: str = Field(..., min_length=1)
    difficulty: int = Field(ge=1, le=5)
    duration: int = Field(gt=0)
    importance: int = Field(ge=1, le=5)
    deadline: dt_date | None = None
    completed: bool = False
    completed_at: str | None = None
    notes: str | None = Field(default=None, max_length=500)
    series_id: int | None = None
    occurrence_id: str | None = None
    occurrence_date: dt_date | None = None
    occurrence_status: Literal["active", "completed", "skipped", "deleted"] = "active"
    recurrence: TaskRecurrence | None = None
    recurrence_start_date: dt_date | None = None
    recurrence_first_deadline: dt_date | None = None
    recurrence_deadline_behavior: Literal["first_only_then_occurrence_date"] | None = None


class UpdateTaskRequest(BaseModel):
    id: int | None = None
    name: str = Field(..., min_length=1)
    difficulty: int = Field(ge=1, le=5)
    duration: int = Field(gt=0)
    importance: int = Field(ge=1, le=5)
    deadline: dt_date | None = None
    completed: bool | None = None
    notes: str | None = Field(default=None, max_length=500)
    recurrence: TaskRecurrence | None = None


class UpdateTaskSeriesRequest(UpdateTaskRequest):
    recurrence: TaskRecurrence


class TaskCompletionRequest(BaseModel):
    completed: bool


class Energy(BaseModel):
    level: int = Field(ge=1, le=5)


class DailyCheckIn(BaseModel):
    date: dt_date = Field(default_factory=dt_date.today)
    energy: int = Field(ge=1, le=5)
    sleep_hours: float | None = Field(default=None, ge=0.0, le=24.0)
    sleep_quality: int | None = Field(default=None, ge=1, le=5)
    sleep_start: str | None = None
    sleep_end: str | None = None


class Feedback(BaseModel):
    id: int | None = None
    task_name: str
    task_id: int | None = None
    energy: int = Field(ge=1, le=5)
    difficulty: int = Field(ge=1, le=5)
    duration: int = Field(gt=0)
    actual_duration: int | None = Field(default=None, gt=0)
    importance: int | None = Field(default=None, ge=1, le=5)
    completed: bool
    on_time: bool | None = None
    rating: int | None = Field(default=None, ge=1, le=5)
    completion_status: Literal["completed", "partial", "skipped"] | None = None
    difficulty_feedback: Literal["too_easy", "about_right", "too_hard"] | None = None
    timing_feedback: Literal["too_early", "good_time", "too_late"] | None = None
    energy_impact: Literal["energized", "same", "drained"] | None = None
    created_at: str | None = None


class TimeBlock(BaseModel):
    id: int | None = None
    date: date
    start_time: str
    end_time: str
    type: str = "busy"
    is_recurring: bool = False
    recurring_rule_id: int | None = None


class WeeklyTimeBlockRequest(BaseModel):
    weekdays: list[str | int] = Field(..., min_length=1)
    start_time: str
    end_time: str
    type: str = "busy"


class Availability(BaseModel):
    date: date
    start_time: str
    end_time: str


class WeeklyAvailabilityRequest(BaseModel):
    weekdays: list[str | int] = Field(..., min_length=1)
    start_time: str
    end_time: str


class EndOfDaySetting(BaseModel):
    end_of_day: str = "22:00"

    @field_validator("end_of_day")
    @classmethod
    def validate_end_of_day(cls, value: str) -> str:
        try:
            parsed = time.fromisoformat(value)
        except ValueError as error:
            raise ValueError("End of day must be a valid HH:MM time") from error
        if parsed.strftime("%H:%M") != value or value < "17:00":
            raise ValueError("End of day must be between 17:00 and 23:59")
        return value


class SettingsUpdate(BaseModel):
    end_of_day: str | None = None
    continuous_work_minutes: int | None = Field(default=None, ge=30, le=240)
    recovery_break_minutes: int | None = Field(default=None, ge=5, le=60)

    @field_validator("end_of_day")
    @classmethod
    def validate_end_of_day(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return EndOfDaySetting(end_of_day=value).end_of_day

    @model_validator(mode="after")
    def require_setting(self) -> "SettingsUpdate":
        if all(
            value is None
            for value in (self.end_of_day, self.continuous_work_minutes, self.recovery_break_minutes)
        ):
            raise ValueError("At least one setting must be provided.")
        return self


class WearableData(BaseModel):
    sleep_hours: float = Field(ge=0, le=24)
    resting_heart_rate: int = Field(gt=0)
    hrv: float = Field(ge=0)
    steps: int = Field(ge=0)
    active_minutes: int = Field(ge=0)


class RescheduleTaskRequest(BaseModel):
    date: date
    start_time: str

