from datetime import date as dt_date, time as dt_time
from typing import Literal

from pydantic import BaseModel, Field, field_validator

date = dt_date
time = dt_time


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


class UpdateTaskRequest(BaseModel):
    id: int | None = None
    name: str = Field(..., min_length=1)
    difficulty: int = Field(ge=1, le=5)
    duration: int = Field(gt=0)
    importance: int = Field(ge=1, le=5)
    deadline: dt_date | None = None
    completed: bool | None = None
    notes: str | None = Field(default=None, max_length=500)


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


class WearableData(BaseModel):
    sleep_hours: float = Field(ge=0, le=24)
    resting_heart_rate: int = Field(gt=0)
    hrv: float = Field(ge=0)
    steps: int = Field(ge=0)
    active_minutes: int = Field(ge=0)


class RescheduleTaskRequest(BaseModel):
    date: date
    start_time: str

