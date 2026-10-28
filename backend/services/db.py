import json
import os
from pathlib import Path
import sqlite3
from typing import Any
from datetime import date

from models.schemas import Availability, DailyCheckIn, Feedback, Task, TimeBlock, WearableData


def get_default_db_path() -> Path:
    env_path = os.getenv("DAYPLAN_DB_PATH")
    if env_path:
        return Path(env_path).resolve()
    return Path(__file__).resolve().parent.parent.parent / "data" / "dayplan.db"


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    target_path = Path(db_path).resolve() if db_path else get_default_db_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 1 AND 5),
                    duration INTEGER NOT NULL CHECK(duration > 0),
                    importance INTEGER NOT NULL CHECK(importance BETWEEN 1 AND 5),
                    deadline TEXT,
                    completed INTEGER NOT NULL DEFAULT 0
                );
            """)

            # Ensure completed column exists in tasks if table was already created
            cursor = conn.execute("PRAGMA table_info(tasks)")
            task_columns = {row["name"] for row in cursor.fetchall()}
            if "completed" not in task_columns:
                conn.execute("ALTER TABLE tasks ADD COLUMN completed INTEGER NOT NULL DEFAULT 0;")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS manual_placements (
                    task_id INTEGER PRIMARY KEY,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS availability (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    UNIQUE(date, start_time, end_time)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS time_blocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    type TEXT NOT NULL DEFAULT 'busy',
                    UNIQUE(date, start_time, end_time, type)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS recurring_busy_blocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    weekdays TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    type TEXT NOT NULL DEFAULT 'busy',
                    UNIQUE(weekdays, start_time, end_time, type)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS recurring_busy_exceptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_id INTEGER NOT NULL,
                    exception_date TEXT NOT NULL,
                    UNIQUE(rule_id, exception_date),
                    FOREIGN KEY(rule_id) REFERENCES recurring_busy_blocks(id) ON DELETE CASCADE
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_name TEXT NOT NULL,
                    task_id INTEGER,
                    energy INTEGER NOT NULL,
                    difficulty INTEGER NOT NULL,
                    duration INTEGER NOT NULL,
                    actual_duration INTEGER,
                    completed INTEGER NOT NULL,
                    on_time INTEGER,
                    rating INTEGER,
                    completion_status TEXT,
                    difficulty_feedback TEXT,
                    timing_feedback TEXT,
                    energy_impact TEXT,
                    importance INTEGER
                );
            """)

            # Ensure columns exist if table was already created in an existing database
            cursor = conn.execute("PRAGMA table_info(feedback)")
            columns = {row["name"] for row in cursor.fetchall()}
            if "actual_duration" not in columns:
                conn.execute("ALTER TABLE feedback ADD COLUMN actual_duration INTEGER;")
            if "importance" not in columns:
                conn.execute("ALTER TABLE feedback ADD COLUMN importance INTEGER;")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS readiness_checkins (
                    date TEXT PRIMARY KEY,
                    energy INTEGER NOT NULL CHECK(energy BETWEEN 1 AND 5),
                    sleep_hours REAL CHECK(sleep_hours IS NULL OR (sleep_hours >= 0.0 AND sleep_hours <= 24.0)),
                    sleep_quality INTEGER CHECK(sleep_quality IS NULL OR (sleep_quality BETWEEN 1 AND 5)),
                    sleep_start TEXT,
                    sleep_end TEXT
                );
            """)

            cursor = conn.execute("PRAGMA table_info(readiness_checkins)")
            rc_columns = {row["name"] for row in cursor.fetchall()}
            if "sleep_start" not in rc_columns:
                conn.execute("ALTER TABLE readiness_checkins ADD COLUMN sleep_start TEXT;")
            if "sleep_end" not in rc_columns:
                conn.execute("ALTER TABLE readiness_checkins ADD COLUMN sleep_end TEXT;")
    finally:
        conn.close()


def load_all(db_path: Path | str | None = None) -> dict[str, Any]:
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        # Load tasks
        cursor = conn.execute("SELECT id, name, difficulty, duration, importance, deadline, completed FROM tasks ORDER BY id")
        tasks: list[Task] = []
        for row in cursor.fetchall():
            d_val = date.fromisoformat(row["deadline"]) if row["deadline"] else None
            tasks.append(
                Task(
                    id=row["id"],
                    name=row["name"],
                    difficulty=row["difficulty"],
                    duration=row["duration"],
                    importance=row["importance"],
                    deadline=d_val,
                    completed=bool(row["completed"]),
                )
            )

        # Load manual_placements
        cursor = conn.execute("SELECT task_id, date, start_time FROM manual_placements")
        manual_placements: dict[int, dict] = {}
        for row in cursor.fetchall():
            manual_placements[row["task_id"]] = {
                "date": date.fromisoformat(row["date"]),
                "start_time": row["start_time"],
            }

        # Load availability
        cursor = conn.execute("SELECT date, start_time, end_time FROM availability ORDER BY date, start_time")
        availability: list[Availability] = []
        for row in cursor.fetchall():
            availability.append(
                Availability(
                    date=date.fromisoformat(row["date"]),
                    start_time=row["start_time"],
                    end_time=row["end_time"],
                )
            )

        # Load time_blocks
        cursor = conn.execute("SELECT date, start_time, end_time, type FROM time_blocks ORDER BY date, start_time")
        time_blocks: list[TimeBlock] = []
        for row in cursor.fetchall():
            time_blocks.append(
                TimeBlock(
                    date=date.fromisoformat(row["date"]),
                    start_time=row["start_time"],
                    end_time=row["end_time"],
                    type=row["type"],
                )
            )

        # Load recurring_busy_blocks
        cursor = conn.execute("SELECT id, weekdays, start_time, end_time, type FROM recurring_busy_blocks ORDER BY id")
        recurring_busy_rules: list[dict[str, Any]] = []
        for row in cursor.fetchall():
            try:
                w_list = json.loads(row["weekdays"])
            except Exception:
                w_list = [int(x) for x in row["weekdays"].split(",") if x.strip().isdigit()]
            recurring_busy_rules.append({
                "id": row["id"],
                "weekdays": w_list,
                "start_time": row["start_time"],
                "end_time": row["end_time"],
                "type": row["type"],
            })

        # Load recurring_busy_exceptions
        cursor = conn.execute("SELECT rule_id, exception_date FROM recurring_busy_exceptions")
        recurring_busy_exceptions: set[tuple[int, str]] = {
            (row["rule_id"], row["exception_date"]) for row in cursor.fetchall()
        }

        # Load settings
        cursor = conn.execute("SELECT key, value FROM settings")
        settings: dict[str, Any] = {}
        for row in cursor.fetchall():
            settings[row["key"]] = row["value"]

        parsed_settings: dict[str, Any] = {
            "current_energy": int(settings.get("current_energy", 3)),
            "end_of_day": settings.get("end_of_day", "22:00"),
            "wearable_data": None,
        }
        if "wearable_data" in settings and settings["wearable_data"]:
            try:
                parsed_settings["wearable_data"] = WearableData.model_validate_json(settings["wearable_data"])
            except Exception:
                parsed_settings["wearable_data"] = None

        # Load feedback
        cursor = conn.execute("""
            SELECT task_name, task_id, energy, difficulty, duration,
                   actual_duration, completed, on_time, rating, completion_status,
                   difficulty_feedback, timing_feedback, energy_impact, importance
            FROM feedback ORDER BY id
        """)
        feedback: list[Feedback] = []
        for row in cursor.fetchall():
            feedback.append(
                Feedback(
                    task_name=row["task_name"],
                    task_id=row["task_id"],
                    energy=row["energy"],
                    difficulty=row["difficulty"],
                    duration=row["duration"],
                    actual_duration=row["actual_duration"],
                    completed=bool(row["completed"]),
                    on_time=None if row["on_time"] is None else bool(row["on_time"]),
                    rating=row["rating"],
                    completion_status=row["completion_status"],
                    difficulty_feedback=row["difficulty_feedback"],
                    timing_feedback=row["timing_feedback"],
                    energy_impact=row["energy_impact"],
                    importance=row["importance"],
                )
            )

        next_task_id = max((t.id for t in tasks if t.id is not None), default=0) + 1

        # Load readiness_checkins
        cursor = conn.execute("SELECT date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end FROM readiness_checkins ORDER BY date")
        daily_checkins: dict[date, DailyCheckIn] = {}
        for row in cursor.fetchall():
            d = date.fromisoformat(row["date"])
            daily_checkins[d] = DailyCheckIn(
                date=d,
                energy=row["energy"],
                sleep_hours=row["sleep_hours"],
                sleep_quality=row["sleep_quality"],
                sleep_start=row["sleep_start"],
                sleep_end=row["sleep_end"],
            )

        return {
            "tasks": tasks,
            "manual_placements": manual_placements,
            "availability": availability,
            "time_blocks": time_blocks,
            "recurring_busy_rules": recurring_busy_rules,
            "recurring_busy_exceptions": recurring_busy_exceptions,
            "settings": parsed_settings,
            "feedback": feedback,
            "daily_checkins": daily_checkins,
            "next_task_id": next_task_id,
        }
    finally:
        conn.close()


def add_task(task: Task, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO tasks (id, name, difficulty, duration, importance, deadline, completed)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    difficulty=excluded.difficulty,
                    duration=excluded.duration,
                    importance=excluded.importance,
                    deadline=excluded.deadline,
                    completed=excluded.completed
                """,
                (
                    task.id,
                    task.name,
                    task.difficulty,
                    task.duration,
                    task.importance,
                    str(task.deadline) if task.deadline else None,
                    1 if task.completed else 0,
                ),
            )
    finally:
        conn.close()


def update_task(task: Task, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE tasks
                SET name = ?,
                    difficulty = ?,
                    duration = ?,
                    importance = ?,
                    deadline = ?,
                    completed = ?
                WHERE id = ?
                """,
                (
                    task.name,
                    task.difficulty,
                    task.duration,
                    task.importance,
                    str(task.deadline) if task.deadline else None,
                    1 if task.completed else 0,
                    task.id,
                ),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def set_task_completion(
    task_id: int, completed: bool, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE tasks SET completed = ? WHERE id = ?",
                (1 if completed else 0, task_id),
            )
            if cursor.rowcount == 0:
                return False
            if completed:
                conn.execute("DELETE FROM manual_placements WHERE task_id = ?", (task_id,))
            return True
    finally:
        conn.close()


def get_task(task_id: int, db_path: Path | str | None = None) -> Task | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, name, difficulty, duration, importance, deadline, completed FROM tasks WHERE id = ?",
            (task_id,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        d_val = date.fromisoformat(row["deadline"]) if row["deadline"] else None
        return Task(
            id=row["id"],
            name=row["name"],
            difficulty=row["difficulty"],
            duration=row["duration"],
            importance=row["importance"],
            deadline=d_val,
            completed=bool(row["completed"]),
        )
    finally:
        conn.close()


def delete_task(task_id: int, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM manual_placements WHERE task_id = ?", (task_id,))
            cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cursor.rowcount > 0
    finally:
        conn.close()


def clear_tasks(db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM manual_placements")
            conn.execute("DELETE FROM tasks")
    finally:
        conn.close()


def save_manual_placement(
    task_id: int, target_date: date, start_time: str, db_path: Path | str | None = None
) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO manual_placements (task_id, date, start_time)
                VALUES (?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    date=excluded.date,
                    start_time=excluded.start_time
                """,
                (
                    task_id,
                    str(target_date),
                    start_time,
                ),
            )
    finally:
        conn.close()


def delete_manual_placement(task_id: int, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM manual_placements WHERE task_id = ?", (task_id,))
    finally:
        conn.close()


def add_availability(window: Availability, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO availability (date, start_time, end_time)
                VALUES (?, ?, ?)
                """,
                (
                    str(window.date),
                    window.start_time,
                    window.end_time,
                ),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def add_availability_batch(
    windows: list[Availability], db_path: Path | str | None = None
) -> int:
    if not windows:
        return 0
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.executemany(
                """
                INSERT OR IGNORE INTO availability (date, start_time, end_time)
                VALUES (?, ?, ?)
                """,
                [(str(w.date), w.start_time, w.end_time) for w in windows],
            )
            return cursor.rowcount
    finally:
        conn.close()


def delete_availability_window(
    date_str: str, start_time: str, end_time: str, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM availability WHERE date = ? AND start_time = ? AND end_time = ?",
                (date_str, start_time, end_time),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def clear_availability(db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM availability")
    finally:
        conn.close()


def add_time_block(block: TimeBlock, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO time_blocks (date, start_time, end_time, type)
                VALUES (?, ?, ?, ?)
                """,
                (
                    str(block.date),
                    block.start_time,
                    block.end_time,
                    block.type,
                ),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def delete_time_block(
    date_str: str, start_time: str, end_time: str, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM time_blocks WHERE date = ? AND start_time = ? AND end_time = ?",
                (date_str, start_time, end_time),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def add_recurring_busy_rule(
    weekdays: list[int | str], start_time: str, end_time: str, type_str: str = "busy", db_path: Path | str | None = None
) -> int:
    conn = get_connection(db_path)
    try:
        with conn:
            weekdays_json = json.dumps(weekdays)
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO recurring_busy_blocks (weekdays, start_time, end_time, type)
                VALUES (?, ?, ?, ?)
                """,
                (weekdays_json, start_time, end_time, type_str),
            )
            if cursor.rowcount > 0:
                return cursor.lastrowid
            row = conn.execute(
                "SELECT id FROM recurring_busy_blocks WHERE weekdays = ? AND start_time = ? AND end_time = ? AND type = ?",
                (weekdays_json, start_time, end_time, type_str),
            ).fetchone()
            return row["id"] if row else 0
    finally:
        conn.close()


def get_recurring_busy_rules(db_path: Path | str | None = None) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute("SELECT id, weekdays, start_time, end_time, type FROM recurring_busy_blocks ORDER BY id")
        rules = []
        for row in cursor.fetchall():
            try:
                w_list = json.loads(row["weekdays"])
            except Exception:
                w_list = [int(x) for x in row["weekdays"].split(",") if x.strip().isdigit()]
            rules.append({
                "id": row["id"],
                "weekdays": w_list,
                "start_time": row["start_time"],
                "end_time": row["end_time"],
                "type": row["type"],
            })
        return rules
    finally:
        conn.close()


def delete_recurring_busy_rule(rule_id: int, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM recurring_busy_exceptions WHERE rule_id = ?", (rule_id,))
            cursor = conn.execute("DELETE FROM recurring_busy_blocks WHERE id = ?", (rule_id,))
            return cursor.rowcount > 0
    finally:
        conn.close()


def add_recurring_busy_exception(
    rule_id: int, exception_date: str, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO recurring_busy_exceptions (rule_id, exception_date)
                VALUES (?, ?)
                """,
                (rule_id, exception_date),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def get_recurring_busy_exceptions(
    rule_id: int | None = None, db_path: Path | str | None = None
) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        if rule_id is not None:
            cursor = conn.execute(
                "SELECT id, rule_id, exception_date FROM recurring_busy_exceptions WHERE rule_id = ? ORDER BY exception_date",
                (rule_id,),
            )
        else:
            cursor = conn.execute(
                "SELECT id, rule_id, exception_date FROM recurring_busy_exceptions ORDER BY rule_id, exception_date"
            )
        return [
            {"id": row["id"], "rule_id": row["rule_id"], "exception_date": row["exception_date"]}
            for row in cursor.fetchall()
        ]
    finally:
        conn.close()


def delete_recurring_busy_exception(
    rule_id: int, exception_date: str, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM recurring_busy_exceptions WHERE rule_id = ? AND exception_date = ?",
                (rule_id, exception_date),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def update_recurring_busy_rule_weekdays(
    rule_id: int, weekdays: list[int | str], db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE recurring_busy_blocks SET weekdays = ? WHERE id = ?",
                (json.dumps(weekdays), rule_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def clear_time_blocks(db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM recurring_busy_exceptions")
            conn.execute("DELETE FROM recurring_busy_blocks")
            conn.execute("DELETE FROM time_blocks")
    finally:
        conn.close()


def set_setting(key: str, value: str, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (key, value),
            )
    finally:
        conn.close()


def add_feedback(fb: Feedback, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO feedback (
                    task_name, task_id, energy, difficulty, duration,
                    actual_duration, completed, on_time, rating, completion_status,
                    difficulty_feedback, timing_feedback, energy_impact, importance
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fb.task_name,
                    fb.task_id,
                    fb.energy,
                    fb.difficulty,
                    fb.duration,
                    fb.actual_duration,
                    1 if fb.completed else 0,
                    None if fb.on_time is None else (1 if fb.on_time else 0),
                    fb.rating,
                    fb.completion_status,
                    fb.difficulty_feedback,
                    fb.timing_feedback,
                    fb.energy_impact,
                    fb.importance,
                ),
            )
    finally:
        conn.close()


def clear_feedback(db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM feedback")
    finally:
        conn.close()


def save_daily_checkin(checkin: DailyCheckIn, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO readiness_checkins (date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET
                    energy=excluded.energy,
                    sleep_hours=excluded.sleep_hours,
                    sleep_quality=excluded.sleep_quality,
                    sleep_start=excluded.sleep_start,
                    sleep_end=excluded.sleep_end
                """,
                (
                    str(checkin.date),
                    checkin.energy,
                    checkin.sleep_hours,
                    checkin.sleep_quality,
                    checkin.sleep_start,
                    checkin.sleep_end,
                ),
            )
    finally:
        conn.close()


def get_daily_checkin(checkin_date: date, db_path: Path | str | None = None) -> DailyCheckIn | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end FROM readiness_checkins WHERE date = ?",
            (str(checkin_date),),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return DailyCheckIn(
            date=date.fromisoformat(row["date"]),
            energy=row["energy"],
            sleep_hours=row["sleep_hours"],
            sleep_quality=row["sleep_quality"],
            sleep_start=row["sleep_start"],
            sleep_end=row["sleep_end"],
        )
    finally:
        conn.close()


def get_all_daily_checkins(db_path: Path | str | None = None) -> list[DailyCheckIn]:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end FROM readiness_checkins ORDER BY date"
        )
        return [
            DailyCheckIn(
                date=date.fromisoformat(row["date"]),
                energy=row["energy"],
                sleep_hours=row["sleep_hours"],
                sleep_quality=row["sleep_quality"],
                sleep_start=row["sleep_start"],
                sleep_end=row["sleep_end"],
            )
            for row in cursor.fetchall()
        ]
    finally:
        conn.close()


def clear_daily_checkins(db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM readiness_checkins")
    finally:
        conn.close()

