from datetime import date, timedelta
from typing import Iterator

from models.schemas import TaskRecurrence


def occurrence_index(
    rule: TaskRecurrence,
    start_date: date,
    occurrence_date: date,
) -> int | None:
    if occurrence_date < start_date:
        return None

    elapsed_days = (occurrence_date - start_date).days
    if rule.frequency == "daily":
        if elapsed_days % rule.interval_value:
            return None
        index = elapsed_days // rule.interval_value
    elif rule.frequency == "weekly":
        if occurrence_date.weekday() not in rule.weekdays:
            return None
        start_week = start_date - timedelta(days=start_date.weekday())
        occurrence_week = occurrence_date - timedelta(days=occurrence_date.weekday())
        week_index = (occurrence_week - start_week).days // 7
        first_weekdays = [day for day in sorted(rule.weekdays) if day >= start_date.weekday()]
        if week_index == 0:
            index = first_weekdays.index(occurrence_date.weekday())
        else:
            completed_occurrences = (
                len(first_weekdays) + (week_index - 1) * len(rule.weekdays)
            )
            current_week_occurrences = sum(
                weekday <= occurrence_date.weekday()
                for weekday in rule.weekdays
            )
            index = completed_occurrences + current_week_occurrences - 1
    else:
        interval_days = rule.interval_value * (7 if rule.interval_unit == "weeks" else 1)
        if elapsed_days % interval_days:
            return None
        index = elapsed_days // interval_days

    if rule.end_condition == "date" and occurrence_date > rule.end_date:
        return None
    if rule.end_condition == "count" and index >= rule.max_occurrences:
        return None
    return index


def occurrence_dates(
    rule: TaskRecurrence,
    start_date: date,
    first_date: date,
    last_date: date,
) -> Iterator[tuple[date, int]]:
    candidate = max(start_date, first_date)
    while candidate <= last_date:
        index = occurrence_index(rule, start_date, candidate)
        if index is not None:
            yield candidate, index
        candidate += timedelta(days=1)
