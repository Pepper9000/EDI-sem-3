import json
import os
from pathlib import Path
import sqlite3
from typing import Any
from datetime import date, datetime, time as dt_time, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

from models.schemas import (
    DEFAULT_CONTINUOUS_WORK_MINUTES,
    DEFAULT_END_OF_DAY,
    DEFAULT_RECOVERY_BREAK_MINUTES,
    DEFAULT_START_OF_DAY,
    Availability,
    DailyCheckIn,
    Feedback,
    Task,
    TaskRecurrence,
    TimeBlock,
    WearableData,
)


def _sanitize_day_bounds(raw_start: Any, raw_end: Any) -> tuple[str, str]:
    start_val = DEFAULT_START_OF_DAY
    end_val = DEFAULT_END_OF_DAY
    if isinstance(raw_start, str):
        try:
            parsed_s = dt_time.fromisoformat(raw_start)
            if parsed_s.strftime("%H:%M") == raw_start and raw_start <= "16:59":
                start_val = raw_start
        except ValueError:
            pass
    if isinstance(raw_end, str):
        try:
            parsed_e = dt_time.fromisoformat(raw_end)
            if parsed_e.strftime("%H:%M") == raw_end and raw_end >= "17:00":
                end_val = raw_end
        except ValueError:
            pass
    if start_val >= end_val:
        return DEFAULT_START_OF_DAY, DEFAULT_END_OF_DAY
    return start_val, end_val
from services.recurrence import occurrence_dates, occurrence_index

LEGACY_OWNER_ID = 1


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


def _needs_tenant_migration(conn: sqlite3.Connection) -> bool:
    cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
    if not cursor.fetchone():
        # If any user-data table exists, we need migration
        check_tables = ["tasks", "availability", "time_blocks", "recurring_busy_blocks", "settings", "feedback", "readiness_checkins"]
        for tbl in check_tables:
            if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                return True
        return False

    # If users table exists, check if user_id column exists on tasks and availability
    cursor = conn.execute("PRAGMA table_info(tasks)")
    task_cols = {row["name"] for row in cursor.fetchall()}
    if task_cols and "user_id" not in task_cols:
        return True

    cursor = conn.execute("PRAGMA table_info(availability)")
    avail_cols = {row["name"] for row in cursor.fetchall()}
    if avail_cols and "user_id" not in avail_cols:
        return True

    return False


def _migrate_to_tenant_aware_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        with conn:
            # 1. users table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                    email TEXT UNIQUE COLLATE NOCASE,
                    hashed_password TEXT,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    token_version INTEGER NOT NULL DEFAULT 1,
                    profile_picture TEXT DEFAULT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
            """)
            conn.execute("""
                INSERT OR IGNORE INTO users (id, username, email, hashed_password, is_active)
                VALUES (1, 'legacy_owner', NULL, NULL, 1);
            """)

            # 2. tasks table
            cursor = conn.execute("PRAGMA table_info(tasks)")
            task_cols = {row["name"] for row in cursor.fetchall()}
            if task_cols and "user_id" not in task_cols:
                conn.execute("""
                    CREATE TABLE tasks_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        name TEXT NOT NULL,
                        difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 1 AND 5),
                        duration INTEGER NOT NULL CHECK(duration > 0),
                        importance INTEGER NOT NULL CHECK(importance BETWEEN 1 AND 5),
                        deadline TEXT,
                        completed INTEGER NOT NULL DEFAULT 0,
                        completed_at TEXT,
                        notes TEXT
                    );
                """)
                has_comp = "completed" in task_cols
                comp_expr = "completed" if has_comp else "0"
                has_comp_at = "completed_at" in task_cols
                comp_at_expr = "completed_at" if has_comp_at else "NULL"
                has_notes = "notes" in task_cols
                notes_expr = "notes" if has_notes else "NULL"
                conn.execute(f"""
                    INSERT INTO tasks_new (id, user_id, name, difficulty, duration, importance, deadline, completed, completed_at, notes)
                    SELECT id, 1, name, difficulty, duration, importance, deadline, {comp_expr}, {comp_at_expr}, {notes_expr}
                    FROM tasks;
                """)
                conn.execute("DROP TABLE tasks;")
                conn.execute("ALTER TABLE tasks_new RENAME TO tasks;")

            cursor = conn.execute("PRAGMA table_info(tasks)")
            task_cols = {row["name"] for row in cursor.fetchall()}
            if task_cols:
                if "completed_at" not in task_cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN completed_at TEXT DEFAULT NULL;")
                if "notes" not in task_cols:
                    conn.execute("ALTER TABLE tasks ADD COLUMN notes TEXT DEFAULT NULL;")

            # 3. availability table
            cursor = conn.execute("PRAGMA table_info(availability)")
            avail_cols = {row["name"] for row in cursor.fetchall()}
            if avail_cols and "user_id" not in avail_cols:
                conn.execute("""
                    CREATE TABLE availability_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        date TEXT NOT NULL,
                        start_time TEXT NOT NULL,
                        end_time TEXT NOT NULL,
                        UNIQUE(user_id, date, start_time, end_time)
                    );
                """)
                conn.execute("""
                    INSERT INTO availability_new (id, user_id, date, start_time, end_time)
                    SELECT id, 1, date, start_time, end_time
                    FROM availability;
                """)
                conn.execute("DROP TABLE availability;")
                conn.execute("ALTER TABLE availability_new RENAME TO availability;")

            # 4. time_blocks table
            cursor = conn.execute("PRAGMA table_info(time_blocks)")
            tb_cols = {row["name"] for row in cursor.fetchall()}
            if tb_cols and "user_id" not in tb_cols:
                conn.execute("""
                    CREATE TABLE time_blocks_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        date TEXT NOT NULL,
                        start_time TEXT NOT NULL,
                        end_time TEXT NOT NULL,
                        type TEXT NOT NULL DEFAULT 'busy',
                        UNIQUE(user_id, date, start_time, end_time, type)
                    );
                """)
                conn.execute("""
                    INSERT INTO time_blocks_new (id, user_id, date, start_time, end_time, type)
                    SELECT id, 1, date, start_time, end_time, type
                    FROM time_blocks;
                """)
                conn.execute("DROP TABLE time_blocks;")
                conn.execute("ALTER TABLE time_blocks_new RENAME TO time_blocks;")

            # 5. recurring_busy_blocks table
            cursor = conn.execute("PRAGMA table_info(recurring_busy_blocks)")
            rbb_cols = {row["name"] for row in cursor.fetchall()}
            if rbb_cols and "user_id" not in rbb_cols:
                conn.execute("""
                    CREATE TABLE recurring_busy_blocks_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        weekdays TEXT NOT NULL,
                        start_time TEXT NOT NULL,
                        end_time TEXT NOT NULL,
                        type TEXT NOT NULL DEFAULT 'busy',
                        UNIQUE(user_id, weekdays, start_time, end_time, type)
                    );
                """)
                conn.execute("""
                    INSERT INTO recurring_busy_blocks_new (id, user_id, weekdays, start_time, end_time, type)
                    SELECT id, 1, weekdays, start_time, end_time, type
                    FROM recurring_busy_blocks;
                """)
                conn.execute("DROP TABLE recurring_busy_blocks;")
                conn.execute("ALTER TABLE recurring_busy_blocks_new RENAME TO recurring_busy_blocks;")

            # 6. recurring_busy_exceptions table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS recurring_busy_exceptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_id INTEGER NOT NULL,
                    exception_date TEXT NOT NULL,
                    UNIQUE(rule_id, exception_date),
                    FOREIGN KEY(rule_id) REFERENCES recurring_busy_blocks(id) ON DELETE CASCADE
                );
            """)

            # 7. settings table
            cursor = conn.execute("PRAGMA table_info(settings)")
            sett_cols = {row["name"] for row in cursor.fetchall()}
            if sett_cols and "user_id" not in sett_cols:
                conn.execute("""
                    CREATE TABLE settings_new (
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        key TEXT NOT NULL,
                        value TEXT NOT NULL,
                        PRIMARY KEY (user_id, key)
                    );
                """)
                conn.execute("""
                    INSERT INTO settings_new (user_id, key, value)
                    SELECT 1, key, value
                    FROM settings;
                """)
                conn.execute("DROP TABLE settings;")
                conn.execute("ALTER TABLE settings_new RENAME TO settings;")

            # 8. feedback table
            cursor = conn.execute("PRAGMA table_info(feedback)")
            fb_cols = {row["name"] for row in cursor.fetchall()}
            if fb_cols and "user_id" not in fb_cols:
                conn.execute("""
                    CREATE TABLE feedback_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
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
                        importance INTEGER,
                        created_at TEXT DEFAULT NULL
                    );
                """)
                has_act = "actual_duration" in fb_cols
                has_imp = "importance" in fb_cols
                has_created = "created_at" in fb_cols
                act_expr = "actual_duration" if has_act else "NULL"
                imp_expr = "importance" if has_imp else "NULL"
                created_expr = "created_at" if has_created else "NULL"
                conn.execute(f"""
                    INSERT INTO feedback_new (id, user_id, task_name, task_id, energy, difficulty, duration, actual_duration, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, importance, created_at)
                    SELECT id, 1, task_name, task_id, energy, difficulty, duration, {act_expr}, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, {imp_expr}, {created_expr}
                    FROM feedback;
                """)
                conn.execute("DROP TABLE feedback;")
                conn.execute("ALTER TABLE feedback_new RENAME TO feedback;")

            # 9. readiness_checkins table
            cursor = conn.execute("PRAGMA table_info(readiness_checkins)")
            rc_cols = {row["name"] for row in cursor.fetchall()}
            if rc_cols and "user_id" not in rc_cols:
                conn.execute("""
                    CREATE TABLE readiness_checkins_new (
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        date TEXT NOT NULL,
                        energy INTEGER NOT NULL CHECK(energy BETWEEN 1 AND 5),
                        sleep_hours REAL CHECK(sleep_hours IS NULL OR (sleep_hours >= 0.0 AND sleep_hours <= 24.0)),
                        sleep_quality INTEGER CHECK(sleep_quality IS NULL OR (sleep_quality BETWEEN 1 AND 5)),
                        sleep_start TEXT,
                        sleep_end TEXT,
                        PRIMARY KEY (user_id, date)
                    );
                """)
                has_ss = "sleep_start" in rc_cols
                has_se = "sleep_end" in rc_cols
                ss_expr = "sleep_start" if has_ss else "NULL"
                se_expr = "sleep_end" if has_se else "NULL"
                conn.execute(f"""
                    INSERT INTO readiness_checkins_new (user_id, date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end)
                    SELECT 1, date, energy, sleep_hours, sleep_quality, {ss_expr}, {se_expr}
                    FROM readiness_checkins;
                """)
                conn.execute("DROP TABLE readiness_checkins;")
                conn.execute("ALTER TABLE readiness_checkins_new RENAME TO readiness_checkins;")

            # 10. manual_placements table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS manual_placements (
                    task_id INTEGER PRIMARY KEY,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );
            """)

            # 11. Indexes (only create for tables that exist in the database)
            def _table_exists(t: str) -> bool:
                return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None

            if _table_exists("tasks"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_user_id ON tasks(user_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_user_completed_at ON tasks(user_id, completed_at);")
            if _table_exists("availability"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_availability_user_date ON availability(user_id, date);")
            if _table_exists("time_blocks"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_time_blocks_user_date ON time_blocks(user_id, date);")
            if _table_exists("recurring_busy_blocks"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_busy_user ON recurring_busy_blocks(user_id);")
            if _table_exists("recurring_busy_exceptions"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_exceptions_rule ON recurring_busy_exceptions(rule_id);")
            if _table_exists("settings"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_settings_user ON settings(user_id);")
            if _table_exists("feedback"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id);")
            if _table_exists("readiness_checkins"):
                conn.execute("CREATE INDEX IF NOT EXISTS idx_readiness_user_date ON readiness_checkins(user_id, date);")

        violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if violations:
            raise RuntimeError(f"Database migration foreign key check failed with violations: {violations}")
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def init_db(db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        if _needs_tenant_migration(conn):
            _migrate_to_tenant_aware_schema(conn)

        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                    email TEXT UNIQUE COLLATE NOCASE,
                    hashed_password TEXT,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    token_version INTEGER NOT NULL DEFAULT 1,
                    profile_picture TEXT DEFAULT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
            """)

            cursor = conn.execute("PRAGMA table_info(users)")
            user_cols = {row["name"] for row in cursor.fetchall()}
            if "token_version" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1;")
            if "profile_picture" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN profile_picture TEXT DEFAULT NULL;")

            conn.execute("""
                INSERT OR IGNORE INTO users (id, username, email, hashed_password, is_active, token_version)
                VALUES (1, 'legacy_owner', NULL, NULL, 1, 1);
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 1 AND 5),
                    duration INTEGER NOT NULL CHECK(duration > 0),
                    importance INTEGER NOT NULL CHECK(importance BETWEEN 1 AND 5),
                    deadline TEXT,
                    completed INTEGER NOT NULL DEFAULT 0,
                    completed_at TEXT,
                    notes TEXT
                );
            """)

            cursor = conn.execute("PRAGMA table_info(tasks)")
            task_cols = {row["name"] for row in cursor.fetchall()}
            if "completed_at" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN completed_at TEXT DEFAULT NULL;")
            if "notes" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN notes TEXT DEFAULT NULL;")
            if "series_id" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN series_id INTEGER;")
            if "occurrence_id" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN occurrence_id TEXT;")
            if "occurrence_date" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN occurrence_date TEXT;")
            if "occurrence_status" not in task_cols:
                conn.execute(
                    "ALTER TABLE tasks ADD COLUMN occurrence_status TEXT NOT NULL DEFAULT 'active';"
                )
            if "task_mode" not in task_cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN task_mode TEXT NOT NULL DEFAULT 'active';")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS manual_placements (
                    task_id INTEGER PRIMARY KEY,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS recurrence_series (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    frequency TEXT NOT NULL CHECK(frequency IN ('daily', 'weekly', 'custom')),
                    interval_value INTEGER NOT NULL CHECK(interval_value BETWEEN 1 AND 365),
                    interval_unit TEXT NOT NULL CHECK(interval_unit IN ('days', 'weeks')),
                    weekdays TEXT NOT NULL DEFAULT '[]',
                    start_date TEXT NOT NULL,
                    end_condition TEXT NOT NULL CHECK(end_condition IN ('never', 'date', 'count')),
                    end_date TEXT,
                    max_occurrences INTEGER,
                    deadline_behavior TEXT NOT NULL DEFAULT 'first_only_then_occurrence_date',
                    first_deadline TEXT,
                    template_name TEXT NOT NULL,
                    template_difficulty INTEGER NOT NULL CHECK(template_difficulty BETWEEN 1 AND 5),
                    template_duration INTEGER NOT NULL CHECK(template_duration > 0),
                    template_importance INTEGER NOT NULL CHECK(template_importance BETWEEN 1 AND 5),
                    template_notes TEXT,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
            """)

            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_occurrence_date "
                "ON tasks(series_id, occurrence_date) WHERE series_id IS NOT NULL;"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_occurrence_id "
                "ON tasks(occurrence_id) WHERE occurrence_id IS NOT NULL;"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurrence_series_user_active ON recurrence_series(user_id, active);")
            series_cols = {row["name"] for row in conn.execute("PRAGMA table_info(recurrence_series)").fetchall()}
            if "template_task_mode" not in series_cols:
                conn.execute("ALTER TABLE recurrence_series ADD COLUMN template_task_mode TEXT NOT NULL DEFAULT 'active';")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS task_reminder_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    task_id INTEGER NOT NULL,
                    scheduled_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    lead_hours INTEGER NOT NULL CHECK(lead_hours IN (1, 3)),
                    status TEXT NOT NULL CHECK(status IN ('sending', 'sent', 'failed')),
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    UNIQUE(user_id, task_id, scheduled_date, start_time, lead_hours)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS manual_section_placements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    section_index INTEGER NOT NULL CHECK(section_index > 0),
                    source_date TEXT NOT NULL,
                    source_start_time TEXT NOT NULL,
                    target_date TEXT NOT NULL,
                    target_start_time TEXT NOT NULL,
                    UNIQUE(user_id, task_id, section_index, source_date, source_start_time)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS availability (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    UNIQUE(user_id, date, start_time, end_time)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS time_blocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    type TEXT NOT NULL DEFAULT 'busy',
                    UNIQUE(user_id, date, start_time, end_time, type)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS recurring_busy_blocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    weekdays TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    type TEXT NOT NULL DEFAULT 'busy',
                    UNIQUE(user_id, weekdays, start_time, end_time, type)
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
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    PRIMARY KEY (user_id, key)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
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
                    importance INTEGER,
                    created_at TEXT DEFAULT NULL
                );
            """)

            cursor = conn.execute("PRAGMA table_info(feedback)")
            feedback_cols = {row["name"] for row in cursor.fetchall()}
            if "created_at" not in feedback_cols:
                conn.execute("ALTER TABLE feedback ADD COLUMN created_at TEXT DEFAULT NULL;")
            if "scheduled_start_time" not in feedback_cols:
                conn.execute("ALTER TABLE feedback ADD COLUMN scheduled_start_time TEXT DEFAULT NULL;")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS readiness_checkins (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    date TEXT NOT NULL,
                    energy INTEGER NOT NULL CHECK(energy BETWEEN 1 AND 5),
                    sleep_hours REAL CHECK(sleep_hours IS NULL OR (sleep_hours >= 0.0 AND sleep_hours <= 24.0)),
                    sleep_quality INTEGER CHECK(sleep_quality IS NULL OR (sleep_quality BETWEEN 1 AND 5)),
                    sleep_start TEXT,
                    sleep_end TEXT,
                    PRIMARY KEY (user_id, date)
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS google_oauth_states (
                    state_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    return_origin TEXT,
                    expires_at TEXT NOT NULL,
                    used_at TEXT DEFAULT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS google_calendar_connections (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    google_email TEXT NOT NULL,
                    encrypted_access_token TEXT NOT NULL,
                    encrypted_refresh_token TEXT NOT NULL,
                    token_expires_at TEXT,
                    scopes TEXT NOT NULL,
                    needs_reauth INTEGER NOT NULL DEFAULT 0,
                    last_synced_at TEXT DEFAULT NULL,
                    last_sync_status TEXT DEFAULT NULL,
                    last_sync_error TEXT DEFAULT NULL,
                    last_sync_error_code TEXT DEFAULT NULL,
                    connected_at TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
            """)

            cursor = conn.execute("PRAGMA table_info(google_calendar_connections)")
            gcal_cols = {row["name"] for row in cursor.fetchall()}
            if "last_synced_at" not in gcal_cols:
                conn.execute("ALTER TABLE google_calendar_connections ADD COLUMN last_synced_at TEXT DEFAULT NULL;")
            if "last_sync_status" not in gcal_cols:
                conn.execute("ALTER TABLE google_calendar_connections ADD COLUMN last_sync_status TEXT DEFAULT NULL;")
            if "last_sync_error" not in gcal_cols:
                conn.execute("ALTER TABLE google_calendar_connections ADD COLUMN last_sync_error TEXT DEFAULT NULL;")
            if "last_sync_error_code" not in gcal_cols:
                conn.execute("ALTER TABLE google_calendar_connections ADD COLUMN last_sync_error_code TEXT DEFAULT NULL;")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS google_calendar_busy_intervals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    google_event_id TEXT DEFAULT NULL,
                    title TEXT DEFAULT NULL,
                    event_type TEXT NOT NULL DEFAULT 'busy',
                    start_utc TEXT NOT NULL,
                    end_utc TEXT NOT NULL,
                    date_local TEXT NOT NULL,
                    start_time_local TEXT NOT NULL,
                    end_time_local TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'google_calendar',
                    synced_at TEXT NOT NULL
                );
            """)

            cursor = conn.execute("PRAGMA table_info(google_calendar_busy_intervals)")
            gcal_busy_cols = {row["name"] for row in cursor.fetchall()}
            if "google_event_id" not in gcal_busy_cols:
                conn.execute("ALTER TABLE google_calendar_busy_intervals ADD COLUMN google_event_id TEXT DEFAULT NULL;")
            if "title" not in gcal_busy_cols:
                conn.execute("ALTER TABLE google_calendar_busy_intervals ADD COLUMN title TEXT DEFAULT NULL;")
            if "event_type" not in gcal_busy_cols:
                conn.execute("ALTER TABLE google_calendar_busy_intervals ADD COLUMN event_type TEXT NOT NULL DEFAULT 'busy';")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS google_imported_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    google_task_id TEXT NOT NULL,
                    google_tasklist_id TEXT NOT NULL DEFAULT '@default',
                    title TEXT NOT NULL,
                    notes TEXT DEFAULT NULL,
                    due_date TEXT DEFAULT NULL,
                    completed INTEGER NOT NULL DEFAULT 0,
                    completed_at TEXT DEFAULT NULL,
                    scheduled_date TEXT DEFAULT NULL,
                    scheduled_start_time TEXT DEFAULT NULL,
                    scheduled_end_time TEXT DEFAULT NULL,
                    time_precision TEXT NOT NULL DEFAULT 'date_only',
                    updated_at_google TEXT DEFAULT NULL,
                    synced_at TEXT NOT NULL,
                    UNIQUE(user_id, google_tasklist_id, google_task_id)
                );
            """)

            # Ensure indexes exist
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_user_id ON tasks(user_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_user_completed_at ON tasks(user_id, completed_at);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_availability_user_date ON availability(user_id, date);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_time_blocks_user_date ON time_blocks(user_id, date);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_busy_user ON recurring_busy_blocks(user_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_exceptions_rule ON recurring_busy_exceptions(rule_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_settings_user ON settings(user_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_readiness_user_date ON readiness_checkins(user_id, date);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_google_oauth_states_user ON google_oauth_states(user_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_google_oauth_states_expires ON google_oauth_states(expires_at);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_gcal_busy_user_date ON google_calendar_busy_intervals(user_id, date_local);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_gcal_tasks_user ON google_imported_tasks(user_id);")
    finally:
        conn.close()


def _series_recurrence(row: sqlite3.Row) -> TaskRecurrence:
    return TaskRecurrence(
        frequency=row["frequency"],
        interval_value=row["interval_value"],
        interval_unit=row["interval_unit"],
        weekdays=json.loads(row["weekdays"]),
        end_condition=row["end_condition"],
        end_date=date.fromisoformat(row["end_date"]) if row["end_date"] else None,
        max_occurrences=row["max_occurrences"],
    )


def _series_values(
    task: Task,
    recurrence: TaskRecurrence,
    start_date: date,
    user_id: int,
) -> tuple[Any, ...]:
    if recurrence.end_condition == "date" and recurrence.end_date < start_date:
        raise ValueError("Recurrence end date cannot be before its first occurrence date.")
    return (
        user_id,
        recurrence.frequency,
        recurrence.interval_value,
        recurrence.interval_unit,
        json.dumps(sorted(recurrence.weekdays)),
        str(start_date),
        recurrence.end_condition,
        str(recurrence.end_date) if recurrence.end_date else None,
        recurrence.max_occurrences,
        str(task.deadline) if task.deadline else None,
        task.name,
        task.difficulty,
        task.duration,
        task.importance,
        task.notes,
        task.task_mode,
    )


def _occurrence_identifier(user_id: int, series_id: int, occurrence_date: date) -> str:
    return str(uuid5(NAMESPACE_URL, f"dayplan:{user_id}:{series_id}:{occurrence_date.isoformat()}"))


def _materialize_series(
    conn: sqlite3.Connection,
    series: sqlite3.Row,
    first_date: date,
    last_date: date,
) -> int:
    rule = _series_recurrence(series)
    series_start = date.fromisoformat(series["start_date"])
    created = 0
    for occurrence_date, index in occurrence_dates(rule, series_start, first_date, last_date):
        deadline = (
            series["first_deadline"] if index == 0 else str(occurrence_date)
        )
        cursor = conn.execute(
            """
            INSERT INTO tasks (
                user_id, name, difficulty, duration, importance, deadline, completed,
                completed_at, notes, series_id, occurrence_id, occurrence_date, occurrence_status, task_mode
            )
            VALUES (?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?, ?, 'active', ?)
            ON CONFLICT(series_id, occurrence_date) WHERE series_id IS NOT NULL DO NOTHING
            """,
            (
                series["user_id"],
                series["template_name"],
                series["template_difficulty"],
                series["template_duration"],
                series["template_importance"],
                deadline,
                series["template_notes"],
                series["id"],
                _occurrence_identifier(series["user_id"], series["id"], occurrence_date),
                str(occurrence_date),
                series["template_task_mode"],
            ),
        )
        created += cursor.rowcount
    return created


def materialize_recurring_occurrences(
    user_id: int,
    planning_start: date,
    horizon_end: date,
    db_path: Path | str | None = None,
) -> int:
    """Create missing occurrences only in the requested date range and expire missed work."""
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                DELETE FROM manual_placements
                WHERE task_id IN (
                    SELECT id FROM tasks
                    WHERE user_id = ? AND series_id IS NOT NULL
                      AND occurrence_status = 'active' AND completed = 0
                      AND occurrence_date < ?
                )
                """,
                (user_id, str(planning_start)),
            )
            conn.execute(
                """
                UPDATE tasks
                SET occurrence_status = 'skipped'
                WHERE user_id = ? AND series_id IS NOT NULL
                  AND occurrence_status = 'active' AND completed = 0
                  AND occurrence_date < ?
                """,
                (user_id, str(planning_start)),
            )
            series_rows = conn.execute(
                """
                SELECT * FROM recurrence_series
                WHERE user_id = ? AND active = 1
                ORDER BY id
                """,
                (user_id,),
            ).fetchall()
            return sum(
                _materialize_series(conn, series, planning_start, horizon_end)
                for series in series_rows
            )
    finally:
        conn.close()


def _task_from_row(row: sqlite3.Row) -> Task:
    series_id = row["series_id"]
    recurrence = None
    recurrence_start_date = None
    deadline_behavior = None
    if series_id is not None and row["frequency"] is not None:
        recurrence = _series_recurrence(row)
        recurrence_start_date = date.fromisoformat(row["recurrence_start_date"])
        recurrence_first_deadline = (
            date.fromisoformat(row["recurrence_first_deadline"])
            if row["recurrence_first_deadline"]
            else None
        )
        deadline_behavior = row["deadline_behavior"]
    else:
        recurrence_first_deadline = None
    return Task(
        id=row["id"],
        name=row["name"],
        difficulty=row["difficulty"],
        duration=row["duration"],
        importance=row["importance"],
        task_mode=row["task_mode"] if "task_mode" in row.keys() else "active",
        deadline=date.fromisoformat(row["deadline"]) if row["deadline"] else None,
        completed=bool(row["completed"]),
        completed_at=row["completed_at"],
        notes=row["notes"],
        series_id=series_id,
        occurrence_id=row["occurrence_id"],
        occurrence_date=date.fromisoformat(row["occurrence_date"]) if row["occurrence_date"] else None,
        occurrence_status=row["occurrence_status"],
        recurrence=recurrence,
        recurrence_start_date=recurrence_start_date,
        recurrence_first_deadline=recurrence_first_deadline,
        recurrence_deadline_behavior=deadline_behavior,
    )


def create_user(
    username: str,
    email: str | None = None,
    hashed_password: str | None = None,
    is_active: bool = True,
    db_path: Path | str | None = None,
) -> int:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO users (username, email, hashed_password, is_active)
                VALUES (?, ?, ?, ?)
                """,
                (username.strip(), email.strip() if email else None, hashed_password, 1 if is_active else 0),
            )
            return cursor.lastrowid
    finally:
        conn.close()


def get_user_by_id(user_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, username, email, hashed_password, is_active, token_version, profile_picture, created_at FROM users WHERE id = ?",
            (user_id,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_username(username: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, username, email, hashed_password, is_active, token_version, profile_picture, created_at FROM users WHERE username = ? COLLATE NOCASE",
            (username.strip(),),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_email(email: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, username, email, hashed_password, is_active, token_version, profile_picture, created_at FROM users WHERE email = ? COLLATE NOCASE",
            (email.strip(),),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_user_profile_picture(
    user_id: int,
    profile_picture: str | None,
    db_path: Path | str | None = None,
) -> bool:
    """Persist or clear the authenticated user's normalized profile picture data URI."""
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE users SET profile_picture = ? WHERE id = ?",
                (profile_picture, user_id),
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def increment_token_version(user_id: int, db_path: Path | str | None = None) -> int:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE users SET token_version = token_version + 1 WHERE id = ?",
                (user_id,),
            )
            if cursor.rowcount == 0:
                return 0
            cur = conn.execute("SELECT token_version FROM users WHERE id = ?", (user_id,))
            row = cur.fetchone()
            return row["token_version"] if row else 0
    finally:
        conn.close()


def claim_legacy_owner(
    username: str,
    hashed_password: str,
    email: str | None = None,
    db_path: Path | str | None = None,
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE users
                SET username = ?, hashed_password = ?, email = COALESCE(?, email)
                WHERE id = ? AND hashed_password IS NULL
                """,
                (username.strip(), hashed_password, email.strip() if email else None, LEGACY_OWNER_ID),
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def update_user_credentials(
    user_id: int,
    username: str,
    hashed_password: str,
    email: str | None = None,
    db_path: Path | str | None = None,
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE users
                SET username = ?, hashed_password = ?, email = COALESCE(?, email)
                WHERE id = ?
                """,
                (username.strip(), hashed_password, email.strip() if email else None, user_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def init_user_default_settings(user_id: int, db_path: Path | str | None = None) -> None:
    set_setting("current_energy", "3", user_id=user_id, db_path=db_path)
    set_setting("start_of_day", DEFAULT_START_OF_DAY, user_id=user_id, db_path=db_path)
    set_setting("end_of_day", DEFAULT_END_OF_DAY, user_id=user_id, db_path=db_path)
    set_setting(
        "continuous_work_minutes",
        str(DEFAULT_CONTINUOUS_WORK_MINUTES),
        user_id=user_id,
        db_path=db_path,
    )
    set_setting(
        "recovery_break_minutes",
        str(DEFAULT_RECOVERY_BREAK_MINUTES),
        user_id=user_id,
        db_path=db_path,
    )


def load_all(db_path: Path | str | None = None, user_id: int = LEGACY_OWNER_ID) -> dict[str, Any]:
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        # Load tasks for user
        cursor = conn.execute(
            """
            SELECT t.id, t.name, t.difficulty, t.duration, t.importance, t.deadline, t.task_mode,
                   t.completed, t.completed_at, t.notes, t.series_id, t.occurrence_id,
                   t.occurrence_date, t.occurrence_status,
                   s.frequency, s.interval_value, s.interval_unit, s.weekdays,
                   s.end_condition, s.end_date, s.max_occurrences,
                   s.start_date AS recurrence_start_date, s.first_deadline AS recurrence_first_deadline,
                   s.deadline_behavior
            FROM tasks t
            LEFT JOIN recurrence_series s ON s.id = t.series_id AND s.user_id = t.user_id
            WHERE t.user_id = ? AND t.occurrence_status IN ('active', 'completed')
            ORDER BY t.id
            """,
            (user_id,),
        )
        tasks = [_task_from_row(row) for row in cursor.fetchall()]

        # Load manual_placements for user's tasks
        cursor = conn.execute(
            """
            SELECT m.task_id, m.date, m.start_time
            FROM manual_placements m
            JOIN tasks t ON m.task_id = t.id
            WHERE t.user_id = ? AND t.occurrence_status IN ('active', 'completed')
            """,
            (user_id,),
        )
        manual_placements: dict[int, dict] = {}
        for row in cursor.fetchall():
            manual_placements[row["task_id"]] = {
                "date": date.fromisoformat(row["date"]),
                "start_time": row["start_time"],
            }

        cursor = conn.execute(
            """
            SELECT m.task_id, m.section_index, m.source_date, m.source_start_time,
                   m.target_date, m.target_start_time
            FROM manual_section_placements m
            JOIN tasks t ON m.task_id = t.id AND m.user_id = t.user_id
            WHERE m.user_id = ? AND t.occurrence_status = 'active'
            ORDER BY m.id
            """,
            (user_id,),
        )
        manual_section_placements = [
            {
                "task_id": row["task_id"],
                "section_index": row["section_index"],
                "source_date": date.fromisoformat(row["source_date"]),
                "source_start_time": row["source_start_time"],
                "target_date": date.fromisoformat(row["target_date"]),
                "target_start_time": row["target_start_time"],
            }
            for row in cursor.fetchall()
        ]

        # Load availability for user
        cursor = conn.execute(
            "SELECT date, start_time, end_time FROM availability WHERE user_id = ? ORDER BY date, start_time",
            (user_id,),
        )
        availability: list[Availability] = []
        for row in cursor.fetchall():
            availability.append(
                Availability(
                    date=date.fromisoformat(row["date"]),
                    start_time=row["start_time"],
                    end_time=row["end_time"],
                )
            )

        # Load time_blocks for user
        cursor = conn.execute(
            "SELECT date, start_time, end_time, type FROM time_blocks WHERE user_id = ? ORDER BY date, start_time",
            (user_id,),
        )
        time_blocks: list[TimeBlock] = []
        for row in cursor.fetchall():
            time_blocks.append(
                TimeBlock(
                    date=date.fromisoformat(row["date"]),
                    start_time=row["start_time"],
                    end_time=row["end_time"],
                    type=row["type"],
                    source="manual",
                )
            )

        # Load external Google Calendar busy intervals for user
        ext_cursor = conn.execute(
            """
            SELECT date_local, start_time_local, end_time_local, source, title, event_type, google_event_id
            FROM google_calendar_busy_intervals
            WHERE user_id = ?
            ORDER BY date_local, start_time_local
            """,
            (user_id,),
        )
        external_busy_blocks: list[TimeBlock] = []
        for row in ext_cursor.fetchall():
            external_busy_blocks.append(
                TimeBlock(
                    date=date.fromisoformat(row["date_local"]),
                    start_time=row["start_time_local"],
                    end_time=row["end_time_local"],
                    type="busy",
                    source=row["source"] or "google_calendar",
                    title=row["title"],
                    event_type=row["event_type"] or "busy",
                    google_event_id=row["google_event_id"],
                )
            )

        # Load external read-only Google Tasks for user
        ext_task_cursor = conn.execute(
            """
            SELECT id, google_task_id, title, notes, due_date, completed, completed_at,
                   scheduled_date, scheduled_start_time, scheduled_end_time, time_precision
            FROM google_imported_tasks
            WHERE user_id = ?
            ORDER BY COALESCE(due_date, '9999-12-31'), id
            """,
            (user_id,),
        )
        external_tasks = [_imported_task_from_row(row) for row in ext_task_cursor.fetchall()]

        # Load recurring_busy_blocks for user
        cursor = conn.execute(
            "SELECT id, weekdays, start_time, end_time, type FROM recurring_busy_blocks WHERE user_id = ? ORDER BY id",
            (user_id,),
        )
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

        # Load recurring_busy_exceptions constrained through user's rules
        cursor = conn.execute(
            """
            SELECT e.rule_id, e.exception_date
            FROM recurring_busy_exceptions e
            JOIN recurring_busy_blocks r ON e.rule_id = r.id
            WHERE r.user_id = ?
            """,
            (user_id,),
        )
        recurring_busy_exceptions: set[tuple[int, str]] = {
            (row["rule_id"], row["exception_date"]) for row in cursor.fetchall()
        }

        # Load settings for user
        cursor = conn.execute("SELECT key, value FROM settings WHERE user_id = ?", (user_id,))
        settings: dict[str, Any] = {}
        for row in cursor.fetchall():
            settings[row["key"]] = row["value"]

        safe_start_of_day, safe_end_of_day = _sanitize_day_bounds(
            settings.get("start_of_day", DEFAULT_START_OF_DAY),
            settings.get("end_of_day", DEFAULT_END_OF_DAY),
        )
        parsed_settings: dict[str, Any] = {
            "current_energy": int(settings.get("current_energy", 3)),
            "start_of_day": safe_start_of_day,
            "end_of_day": safe_end_of_day,
            "continuous_work_minutes": int(
                settings.get("continuous_work_minutes", DEFAULT_CONTINUOUS_WORK_MINUTES)
            ),
            "recovery_break_minutes": int(
                settings.get("recovery_break_minutes", DEFAULT_RECOVERY_BREAK_MINUTES)
            ),
            "wearable_data": None,
        }
        if "wearable_data" in settings and settings["wearable_data"]:
            try:
                parsed_settings["wearable_data"] = WearableData.model_validate_json(settings["wearable_data"])
            except Exception:
                parsed_settings["wearable_data"] = None

        # Load feedback for user
        cursor = conn.execute(
            """
            SELECT id, task_name, task_id, energy, difficulty, duration,
                   actual_duration, completed, on_time, rating, completion_status,
                   difficulty_feedback, timing_feedback, energy_impact, importance,
                   scheduled_start_time, created_at
            FROM feedback WHERE user_id = ? ORDER BY id
            """,
            (user_id,),
        )
        feedback: list[Feedback] = []
        for row in cursor.fetchall():
            feedback.append(
                Feedback(
                    id=row["id"],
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
                    scheduled_start_time=row["scheduled_start_time"],
                    created_at=row["created_at"],
                )
            )

        next_task_id = (max((t.id or 0) for t in tasks) + 1) if tasks else 1

        # Load readiness_checkins for user
        cursor = conn.execute(
            "SELECT date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end FROM readiness_checkins WHERE user_id = ? ORDER BY date",
            (user_id,),
        )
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
            "manual_section_placements": manual_section_placements,
            "availability": availability,
            "time_blocks": time_blocks,
            "external_busy_blocks": external_busy_blocks,
            "external_tasks": external_tasks,
            "recurring_busy_rules": recurring_busy_rules,
            "recurring_busy_exceptions": recurring_busy_exceptions,
            "settings": parsed_settings,
            "feedback": feedback,
            "daily_checkins": daily_checkins,
            "next_task_id": next_task_id,
        }
    finally:
        conn.close()


def add_task(task: Task, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            comp_at = task.completed_at
            if task.completed and not comp_at:
                comp_at = datetime.now(timezone.utc).isoformat()
                task.completed_at = comp_at

            if task.id is None:
                cursor = conn.execute(
                    """
                    INSERT INTO tasks (user_id, name, difficulty, duration, importance, deadline, completed, completed_at, notes, task_mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        task.name,
                        task.difficulty,
                        task.duration,
                        task.importance,
                        str(task.deadline) if task.deadline else None,
                        1 if task.completed else 0,
                        comp_at,
                        task.notes,
                        task.task_mode,
                    ),
                )
                if cursor.rowcount != 1 or not cursor.lastrowid:
                    raise RuntimeError("Database insert failed to persist task and generate an ID.")
                task.id = cursor.lastrowid
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO tasks (id, user_id, name, difficulty, duration, importance, deadline, completed, completed_at, notes, task_mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name,
                        difficulty=excluded.difficulty,
                        duration=excluded.duration,
                        importance=excluded.importance,
                        deadline=excluded.deadline,
                        completed=excluded.completed,
                        completed_at=excluded.completed_at,
                        notes=excluded.notes,
                        task_mode=excluded.task_mode
                    WHERE tasks.user_id = excluded.user_id
                    """,
                    (
                        task.id,
                        user_id,
                        task.name,
                        task.difficulty,
                        task.duration,
                        task.importance,
                        str(task.deadline) if task.deadline else None,
                        1 if task.completed else 0,
                        comp_at,
                        task.notes,
                        task.task_mode,
                    ),
                )
                if cursor.rowcount == 0:
                    raise sqlite3.IntegrityError(f"Task ID {task.id} conflicts with another user's task.")
    finally:
        conn.close()


def create_task_series(
    task: Task,
    recurrence: TaskRecurrence,
    start_date: date,
    user_id: int = LEGACY_OWNER_ID,
    db_path: Path | str | None = None,
) -> int:
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO recurrence_series (
                    user_id, frequency, interval_value, interval_unit, weekdays, start_date,
                    end_condition, end_date, max_occurrences, first_deadline, template_name,
                    template_difficulty, template_duration, template_importance, template_notes, template_task_mode
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _series_values(task, recurrence, start_date, user_id),
            )
            series_id = cursor.lastrowid
            series = conn.execute(
                "SELECT * FROM recurrence_series WHERE id = ? AND user_id = ?",
                (series_id, user_id),
            ).fetchone()
            if series is None:
                raise RuntimeError("Recurring task series was not persisted.")

            _materialize_series(conn, series, start_date, start_date + timedelta(days=6))
            first_occurrence = conn.execute(
                """
                SELECT id, occurrence_id, occurrence_date FROM tasks
                WHERE series_id = ? AND user_id = ?
                ORDER BY occurrence_date, id
                LIMIT 1
                """,
                (series_id, user_id),
            ).fetchone()
            if first_occurrence is None:
                raise RuntimeError("Recurring task series did not produce an occurrence in its initial horizon.")
            task.id = first_occurrence["id"]
            task.series_id = series_id
            task.occurrence_id = first_occurrence["occurrence_id"]
            task.occurrence_date = date.fromisoformat(first_occurrence["occurrence_date"])
            task.occurrence_status = "active"
            task.recurrence = recurrence
            task.recurrence_start_date = start_date
            task.recurrence_deadline_behavior = "first_only_then_occurrence_date"
            return series_id
    finally:
        conn.close()


def convert_task_to_series(
    task: Task,
    recurrence: TaskRecurrence,
    start_date: date,
    user_id: int = LEGACY_OWNER_ID,
    db_path: Path | str | None = None,
) -> int | None:
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        with conn:
            existing = conn.execute(
                """
                SELECT id FROM tasks
                WHERE id = ? AND user_id = ? AND completed = 0 AND series_id IS NULL
                """,
                (task.id, user_id),
            ).fetchone()
            if existing is None:
                return None
            cursor = conn.execute(
                """
                INSERT INTO recurrence_series (
                    user_id, frequency, interval_value, interval_unit, weekdays, start_date,
                    end_condition, end_date, max_occurrences, first_deadline, template_name,
                    template_difficulty, template_duration, template_importance, template_notes, template_task_mode
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _series_values(task, recurrence, start_date, user_id),
            )
            series_id = cursor.lastrowid
            series = conn.execute(
                "SELECT * FROM recurrence_series WHERE id = ? AND user_id = ?",
                (series_id, user_id),
            ).fetchone()
            first_occurrence = next(
                occurrence_dates(recurrence, start_date, start_date, start_date + timedelta(days=6)),
                None,
            )
            if series is None or first_occurrence is None:
                raise RuntimeError("Recurring task series did not produce an occurrence in its initial horizon.")
            occurrence_date, _ = first_occurrence
            conn.execute(
                """
                UPDATE tasks
                SET name = ?, difficulty = ?, duration = ?, importance = ?, deadline = ?, notes = ?, task_mode = ?,
                    series_id = ?, occurrence_id = ?, occurrence_date = ?, occurrence_status = 'active'
                WHERE id = ? AND user_id = ?
                """,
                (
                    task.name,
                    task.difficulty,
                    task.duration,
                    task.importance,
                    str(task.deadline) if task.deadline else None,
                    task.notes,
                    task.task_mode,
                    series_id,
                    _occurrence_identifier(user_id, series_id, occurrence_date),
                    str(occurrence_date),
                    task.id,
                    user_id,
                ),
            )
            task.series_id = series_id
            task.occurrence_id = _occurrence_identifier(user_id, series_id, occurrence_date)
            task.occurrence_date = occurrence_date
            task.occurrence_status = "active"
            task.recurrence = recurrence
            task.recurrence_start_date = start_date
            task.recurrence_deadline_behavior = "first_only_then_occurrence_date"
            _materialize_series(series=series, conn=conn, first_date=start_date, last_date=start_date + timedelta(days=6))
            return series_id
    finally:
        conn.close()


def update_task_series(
    task: Task,
    recurrence: TaskRecurrence,
    planning_start: date,
    user_id: int = LEGACY_OWNER_ID,
    db_path: Path | str | None = None,
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            occurrence = conn.execute(
                """
                SELECT series_id FROM tasks
                WHERE id = ? AND user_id = ? AND series_id IS NOT NULL
                """,
                (task.id, user_id),
            ).fetchone()
            if occurrence is None:
                return False
            series_id = occurrence["series_id"]
            series = conn.execute(
                "SELECT * FROM recurrence_series WHERE id = ? AND user_id = ? AND active = 1",
                (series_id, user_id),
            ).fetchone()
            if series is None:
                return False

            start_date = planning_start
            values = _series_values(task, recurrence, start_date, user_id)
            conn.execute(
                """
                UPDATE recurrence_series
                SET frequency = ?, interval_value = ?, interval_unit = ?, weekdays = ?,
                    start_date = ?, end_condition = ?, end_date = ?, max_occurrences = ?,
                    first_deadline = ?, template_name = ?, template_difficulty = ?,
                    template_duration = ?, template_importance = ?, template_notes = ?, template_task_mode = ?,
                    updated_at = datetime('now')
                WHERE id = ? AND user_id = ?
                """,
                (*values[1:6], *values[6:], series_id, user_id),
            )
            updated_series = conn.execute(
                "SELECT * FROM recurrence_series WHERE id = ? AND user_id = ?",
                (series_id, user_id),
            ).fetchone()
            future_occurrences = conn.execute(
                """
                SELECT id, occurrence_date FROM tasks
                WHERE series_id = ? AND user_id = ? AND occurrence_status = 'active'
                  AND completed = 0 AND occurrence_date >= ?
                ORDER BY occurrence_date
                """,
                (series_id, user_id, str(planning_start)),
            ).fetchall()
            rule = _series_recurrence(updated_series)
            for existing in future_occurrences:
                occurrence_date = date.fromisoformat(existing["occurrence_date"])
                index = occurrence_index(rule, start_date, occurrence_date)
                if index is None:
                    conn.execute(
                        "UPDATE tasks SET occurrence_status = 'deleted' WHERE id = ? AND user_id = ?",
                        (existing["id"], user_id),
                    )
                    conn.execute("DELETE FROM manual_placements WHERE task_id = ?", (existing["id"],))
                    conn.execute(
                        "DELETE FROM manual_section_placements WHERE task_id = ? AND user_id = ?",
                        (existing["id"], user_id),
                    )
                    continue
                deadline = task.deadline if index == 0 else str(occurrence_date)
                conn.execute(
                    """
                    UPDATE tasks
                    SET name = ?, difficulty = ?, duration = ?, importance = ?, deadline = ?, notes = ?, task_mode = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (
                        task.name,
                        task.difficulty,
                        task.duration,
                        task.importance,
                        str(deadline) if deadline else None,
                        task.notes,
                        task.task_mode,
                        existing["id"],
                        user_id,
                    ),
                )

            _materialize_series(
                conn,
                updated_series,
                planning_start,
                planning_start + timedelta(days=6),
            )
            return True
    finally:
        conn.close()


def update_task(task: Task, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cur = conn.execute("SELECT completed, completed_at FROM tasks WHERE id = ? AND user_id = ?", (task.id, user_id))
            row = cur.fetchone()
            if not row:
                return False
            was_completed = bool(row["completed"])
            existing_comp_at = row["completed_at"]

            if task.completed:
                if was_completed and existing_comp_at:
                    comp_at = existing_comp_at
                else:
                    comp_at = task.completed_at or datetime.now(timezone.utc).isoformat()
            else:
                comp_at = None

            task.completed_at = comp_at

            cursor = conn.execute(
                """
                UPDATE tasks
                SET name = ?,
                    difficulty = ?,
                    duration = ?,
                    importance = ?,
                    deadline = ?,
                    completed = ?,
                    completed_at = ?,
                    notes = ?,
                    task_mode = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    task.name,
                    task.difficulty,
                    task.duration,
                    task.importance,
                    str(task.deadline) if task.deadline else None,
                    1 if task.completed else 0,
                    comp_at,
                    task.notes,
                    task.task_mode,
                    task.id,
                    user_id,
                ),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def set_task_completion(
    task_id: int, completed: bool, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None, completed_at: str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            if completed:
                timestamp = completed_at or datetime.now(timezone.utc).isoformat()
                cursor = conn.execute(
                    """
                    UPDATE tasks
                    SET completed = 1, completed_at = ?,
                        occurrence_status = CASE WHEN series_id IS NULL THEN occurrence_status ELSE 'completed' END
                    WHERE id = ? AND user_id = ?
                    """,
                    (timestamp, task_id, user_id),
                )
            else:
                cursor = conn.execute(
                    """
                    UPDATE tasks
                    SET completed = 0, completed_at = NULL,
                        occurrence_status = CASE WHEN series_id IS NULL THEN occurrence_status ELSE 'active' END
                    WHERE id = ? AND user_id = ?
                    """,
                    (task_id, user_id),
                )
            if cursor.rowcount == 0:
                return False
            if completed:
                conn.execute(
                    "DELETE FROM manual_placements WHERE task_id = ?",
                    (task_id,),
                )
                conn.execute("DELETE FROM manual_section_placements WHERE task_id = ? AND user_id = ?", (task_id, user_id))
            return True
    finally:
        conn.close()


def get_task(task_id: int, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> Task | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            SELECT t.id, t.name, t.difficulty, t.duration, t.importance, t.deadline, t.task_mode,
                   t.completed, t.completed_at, t.notes, t.series_id, t.occurrence_id,
                   t.occurrence_date, t.occurrence_status,
                   s.frequency, s.interval_value, s.interval_unit, s.weekdays,
                   s.end_condition, s.end_date, s.max_occurrences,
                   s.start_date AS recurrence_start_date, s.first_deadline AS recurrence_first_deadline,
                   s.deadline_behavior
            FROM tasks t
            LEFT JOIN recurrence_series s ON s.id = t.series_id AND s.user_id = t.user_id
            WHERE t.id = ? AND t.user_id = ?
            """,
            (task_id, user_id),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return _task_from_row(row)
    finally:
        conn.close()


def get_task_history(
    user_id: int = LEGACY_OWNER_ID,
    days: int = 30,
    db_path: Path | str | None = None,
) -> list[Task]:
    conn = get_connection(db_path)
    try:
        today = date.today()
        cutoff_date = today - timedelta(days=days - 1)

        cursor = conn.execute(
            """
            SELECT t.id, t.name, t.difficulty, t.duration, t.importance, t.deadline, t.task_mode,
                   t.completed, t.completed_at, t.notes, t.series_id, t.occurrence_id,
                   t.occurrence_date, t.occurrence_status,
                   s.frequency, s.interval_value, s.interval_unit, s.weekdays,
                   s.end_condition, s.end_date, s.max_occurrences,
                   s.start_date AS recurrence_start_date, s.first_deadline AS recurrence_first_deadline,
                   s.deadline_behavior
            FROM tasks t
            LEFT JOIN recurrence_series s ON s.id = t.series_id AND s.user_id = t.user_id
            WHERE t.user_id = ? AND t.completed = 1 AND t.completed_at IS NOT NULL
              AND t.occurrence_status IN ('active', 'completed')
            ORDER BY t.completed_at DESC, t.id DESC
            """,
            (user_id,),
        )
        history: list[Task] = []
        for row in cursor.fetchall():
            comp_at_str = row["completed_at"]
            if not comp_at_str:
                continue
            try:
                comp_dt = datetime.fromisoformat(comp_at_str)
                comp_date = (
                    comp_dt.astimezone().date()
                    if comp_dt.tzinfo is not None
                    else comp_dt.date()
                )
            except ValueError:
                continue

            if comp_date < cutoff_date:
                continue

            history.append(_task_from_row(row))

        ext_cursor = conn.execute(
            """
            SELECT id, google_task_id, title, notes, due_date, completed, completed_at,
                   scheduled_date, scheduled_start_time, scheduled_end_time, time_precision
            FROM google_imported_tasks
            WHERE user_id = ? AND completed = 1 AND completed_at IS NOT NULL
            ORDER BY completed_at DESC, id DESC
            """,
            (user_id,),
        )
        for row in ext_cursor.fetchall():
            comp_at_str = row["completed_at"]
            if not comp_at_str:
                continue
            try:
                comp_dt = datetime.fromisoformat(comp_at_str.replace("Z", "+00:00"))
                comp_date = comp_dt.astimezone().date() if comp_dt.tzinfo is not None else comp_dt.date()
            except ValueError:
                continue
            if comp_date < cutoff_date:
                continue
            history.append(_imported_task_from_row(row))

        history.sort(key=lambda t: t.completed_at or "", reverse=True)
        return history
    finally:
        conn.close()


def delete_task(task_id: int, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            owner_check = conn.execute(
                "SELECT id, series_id, completed FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
            if not owner_check:
                return False
            if owner_check["series_id"] is not None:
                if owner_check["completed"]:
                    return False
                conn.execute(
                    "UPDATE tasks SET occurrence_status = 'deleted' WHERE id = ? AND user_id = ?",
                    (task_id, user_id),
                )
                conn.execute("DELETE FROM manual_placements WHERE task_id = ?", (task_id,))
                conn.execute("DELETE FROM manual_section_placements WHERE task_id = ? AND user_id = ?", (task_id, user_id))
                return True
            conn.execute("DELETE FROM manual_placements WHERE task_id = ?", (task_id,))
            cursor = conn.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))
            return cursor.rowcount > 0
    finally:
        conn.close()


def delete_task_series(
    task_id: int,
    planning_start: date,
    user_id: int = LEGACY_OWNER_ID,
    db_path: Path | str | None = None,
) -> int | None:
    conn = get_connection(db_path)
    try:
        with conn:
            row = conn.execute(
                """
                SELECT t.series_id
                FROM tasks t
                JOIN recurrence_series s ON s.id = t.series_id AND s.user_id = t.user_id
                WHERE t.id = ? AND t.user_id = ?
                """,
                (task_id, user_id),
            ).fetchone()
            if row is None:
                return None
            series_id = row["series_id"]
            conn.execute(
                """
                UPDATE recurrence_series
                SET active = 0, updated_at = datetime('now')
                WHERE id = ? AND user_id = ?
                """,
                (series_id, user_id),
            )
            conn.execute(
                """
                DELETE FROM manual_placements
                WHERE task_id IN (
                    SELECT id FROM tasks
                    WHERE series_id = ? AND user_id = ? AND completed = 0
                      AND occurrence_status = 'active' AND occurrence_date >= ?
                )
                """,
                (series_id, user_id, str(planning_start)),
            )
            conn.execute(
                """
                DELETE FROM manual_section_placements
                WHERE user_id = ? AND task_id IN (
                    SELECT id FROM tasks
                    WHERE series_id = ? AND user_id = ? AND completed = 0
                      AND occurrence_status = 'active' AND occurrence_date >= ?
                )
                """,
                (user_id, series_id, user_id, str(planning_start)),
            )
            conn.execute(
                """
                UPDATE tasks SET occurrence_status = 'deleted'
                WHERE series_id = ? AND user_id = ? AND completed = 0
                  AND occurrence_status = 'active' AND occurrence_date >= ?
                """,
                (series_id, user_id, str(planning_start)),
            )
            return series_id
    finally:
        conn.close()


def clear_tasks(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM recurrence_series WHERE user_id = ?", (user_id,))
            conn.execute(
                "DELETE FROM manual_placements WHERE task_id IN (SELECT id FROM tasks WHERE user_id = ?)",
                (user_id,),
            )
            conn.execute("DELETE FROM tasks WHERE user_id = ?", (user_id,))
    finally:
        conn.close()


def save_manual_placement(
    task_id: int, target_date: date, start_time: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            row = conn.execute("SELECT id FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)).fetchone()
            if not row:
                raise ValueError(f"Task {task_id} not found for user {user_id}")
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
            conn.execute("DELETE FROM manual_section_placements WHERE user_id = ? AND task_id = ?", (user_id, task_id))
    finally:
        conn.close()


def delete_manual_placement(task_id: int, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "DELETE FROM manual_placements WHERE task_id IN (SELECT id FROM tasks WHERE id = ? AND user_id = ?)",
                (task_id, user_id),
            )
            conn.execute("DELETE FROM manual_section_placements WHERE task_id = ? AND user_id = ?", (task_id, user_id))
    finally:
        conn.close()


def save_manual_section_placement(
    task_id: int,
    section_index: int,
    source_date: date,
    source_start_time: str,
    target_date: date,
    target_start_time: str,
    user_id: int = LEGACY_OWNER_ID,
    db_path: Path | str | None = None,
) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            row = conn.execute(
                "SELECT id FROM tasks WHERE id = ? AND user_id = ? AND completed = 0 AND occurrence_status = 'active'",
                (task_id, user_id),
            ).fetchone()
            if not row:
                raise ValueError(f"Active task {task_id} not found for user {user_id}")
            existing = conn.execute(
                "SELECT id FROM manual_section_placements WHERE user_id = ? AND task_id = ? AND section_index = ?",
                (user_id, task_id, section_index),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE manual_section_placements SET target_date = ?, target_start_time = ? WHERE id = ?",
                    (str(target_date), target_start_time, existing["id"]),
                )
                return
            conn.execute(
                """
                INSERT INTO manual_section_placements
                    (user_id, task_id, section_index, source_date, source_start_time, target_date, target_start_time)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, task_id, section_index, source_date, source_start_time)
                DO UPDATE SET target_date = excluded.target_date, target_start_time = excluded.target_start_time
                """,
                (user_id, task_id, section_index, str(source_date), source_start_time, str(target_date), target_start_time),
            )
    finally:
        conn.close()


def add_availability(window: Availability, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO availability (user_id, date, start_time, end_time)
                VALUES (?, ?, ?, ?)
                """,
                (
                    user_id,
                    str(window.date),
                    window.start_time,
                    window.end_time,
                ),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def add_availability_batch(
    windows: list[Availability], user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> int:
    if not windows:
        return 0
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.executemany(
                """
                INSERT OR IGNORE INTO availability (user_id, date, start_time, end_time)
                VALUES (?, ?, ?, ?)
                """,
                [(user_id, str(w.date), w.start_time, w.end_time) for w in windows],
            )
            return cursor.rowcount
    finally:
        conn.close()


def delete_availability_window(
    date_str: str, start_time: str, end_time: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM availability WHERE user_id = ? AND date = ? AND start_time = ? AND end_time = ?",
                (user_id, date_str, start_time, end_time),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def clear_availability(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM availability WHERE user_id = ?", (user_id,))
    finally:
        conn.close()


def add_time_block(block: TimeBlock, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO time_blocks (user_id, date, start_time, end_time, type)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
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
    date_str: str, start_time: str, end_time: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM time_blocks WHERE user_id = ? AND date = ? AND start_time = ? AND end_time = ?",
                (user_id, date_str, start_time, end_time),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def add_recurring_busy_rule(
    weekdays: list[int | str], start_time: str, end_time: str, type_str: str = "busy", user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> int:
    conn = get_connection(db_path)
    try:
        with conn:
            weekdays_json = json.dumps(weekdays)
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO recurring_busy_blocks (user_id, weekdays, start_time, end_time, type)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, weekdays_json, start_time, end_time, type_str),
            )
            if cursor.rowcount > 0:
                return cursor.lastrowid
            row = conn.execute(
                "SELECT id FROM recurring_busy_blocks WHERE user_id = ? AND weekdays = ? AND start_time = ? AND end_time = ? AND type = ?",
                (user_id, weekdays_json, start_time, end_time, type_str),
            ).fetchone()
            return row["id"] if row else 0
    finally:
        conn.close()


def get_recurring_busy_rules(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, weekdays, start_time, end_time, type FROM recurring_busy_blocks WHERE user_id = ? ORDER BY id",
            (user_id,),
        )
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


def delete_recurring_busy_rule(rule_id: int, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            rule_check = conn.execute("SELECT id FROM recurring_busy_blocks WHERE id = ? AND user_id = ?", (rule_id, user_id)).fetchone()
            if not rule_check:
                return False
            conn.execute("DELETE FROM recurring_busy_exceptions WHERE rule_id = ?", (rule_id,))
            cursor = conn.execute("DELETE FROM recurring_busy_blocks WHERE id = ? AND user_id = ?", (rule_id, user_id))
            return cursor.rowcount > 0
    finally:
        conn.close()


def add_recurring_busy_exception(
    rule_id: int, exception_date: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            rule_check = conn.execute("SELECT id FROM recurring_busy_blocks WHERE id = ? AND user_id = ?", (rule_id, user_id)).fetchone()
            if not rule_check:
                return False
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
    rule_id: int | None = None, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        if rule_id is not None:
            cursor = conn.execute(
                """
                SELECT e.id, e.rule_id, e.exception_date
                FROM recurring_busy_exceptions e
                JOIN recurring_busy_blocks r ON e.rule_id = r.id
                WHERE r.user_id = ? AND e.rule_id = ?
                ORDER BY e.exception_date
                """,
                (user_id, rule_id),
            )
        else:
            cursor = conn.execute(
                """
                SELECT e.id, e.rule_id, e.exception_date
                FROM recurring_busy_exceptions e
                JOIN recurring_busy_blocks r ON e.rule_id = r.id
                WHERE r.user_id = ?
                ORDER BY e.rule_id, e.exception_date
                """,
                (user_id,),
            )
        return [
            {"id": row["id"], "rule_id": row["rule_id"], "exception_date": row["exception_date"]}
            for row in cursor.fetchall()
        ]
    finally:
        conn.close()


def delete_recurring_busy_exception(
    rule_id: int, exception_date: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                DELETE FROM recurring_busy_exceptions
                WHERE rule_id IN (SELECT id FROM recurring_busy_blocks WHERE id = ? AND user_id = ?)
                  AND exception_date = ?
                """,
                (rule_id, user_id, exception_date),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def update_recurring_busy_rule_weekdays(
    rule_id: int, weekdays: list[int | str], user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE recurring_busy_blocks SET weekdays = ? WHERE id = ? AND user_id = ?",
                (json.dumps(weekdays), rule_id, user_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def clear_time_blocks(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "DELETE FROM recurring_busy_exceptions WHERE rule_id IN (SELECT id FROM recurring_busy_blocks WHERE user_id = ?)",
                (user_id,),
            )
            conn.execute("DELETE FROM recurring_busy_blocks WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM time_blocks WHERE user_id = ?", (user_id,))
    finally:
        conn.close()


def set_setting(key: str, value: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO settings (user_id, key, value)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value
                """,
                (user_id, key, value),
            )
    finally:
        conn.close()


def set_settings(values: dict[str, str], user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    if not values:
        return
    conn = get_connection(db_path)
    try:
        with conn:
            conn.executemany(
                """
                INSERT INTO settings (user_id, key, value)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value
                """,
                [(user_id, key, value) for key, value in values.items()],
            )
    finally:
        conn.close()


def get_setting(key: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> str | None:
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT value FROM settings WHERE user_id = ? AND key = ?", (user_id, key)).fetchone()
        return row["value"] if row else None
    finally:
        conn.close()


def delete_setting(key: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute("DELETE FROM settings WHERE user_id = ? AND key = ?", (user_id, key))
            return cursor.rowcount > 0
    finally:
        conn.close()


def get_all_settings(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> dict[str, str]:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute("SELECT key, value FROM settings WHERE user_id = ?", (user_id,))
        return {row["key"]: row["value"] for row in cursor.fetchall()}
    finally:
        conn.close()


def list_email_reminder_users(db_path: Path | str | None = None) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT u.id, u.email,
                   COALESCE((SELECT value FROM settings WHERE user_id = u.id AND key = 'timezone'), 'UTC') AS timezone
            FROM users u
            WHERE u.is_active = 1 AND u.email IS NOT NULL AND trim(u.email) != ''
              AND EXISTS (SELECT 1 FROM settings s WHERE s.user_id = u.id
                          AND s.key = 'email_reminders' AND lower(s.value) = 'true')
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def claim_task_reminder(
    user_id: int, task_id: int, scheduled_date: str, start_time: str, lead_hours: int,
    db_path: Path | str | None = None,
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO task_reminder_deliveries
                    (user_id, task_id, scheduled_date, start_time, lead_hours, status)
                VALUES (?, ?, ?, ?, ?, 'sending')
                ON CONFLICT(user_id, task_id, scheduled_date, start_time, lead_hours)
                DO UPDATE SET status = 'sending', created_at = datetime('now')
                WHERE task_reminder_deliveries.status = 'failed'
                """,
                (user_id, task_id, scheduled_date, start_time, lead_hours),
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def finish_task_reminder(
    user_id: int, task_id: int, scheduled_date: str, start_time: str, lead_hours: int,
    sent: bool, db_path: Path | str | None = None,
) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                UPDATE task_reminder_deliveries SET status = ?
                WHERE user_id = ? AND task_id = ? AND scheduled_date = ? AND start_time = ? AND lead_hours = ?
                """,
                ("sent" if sent else "failed", user_id, task_id, scheduled_date, start_time, lead_hours),
            )
    finally:
        conn.close()


def add_feedback(fb: Feedback, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> Feedback:
    created_at = fb.created_at or datetime.now(timezone.utc).isoformat()
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO feedback (
                    user_id, task_name, task_id, energy, difficulty, duration,
                    actual_duration, completed, on_time, rating, completion_status,
                    difficulty_feedback, timing_feedback, energy_impact, importance,
                    scheduled_start_time, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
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
                    fb.scheduled_start_time,
                    created_at,
                ),
            )
            fb_id = int(cursor.lastrowid) if cursor.lastrowid is not None else fb.id
            return fb.model_copy(update={"id": fb_id, "created_at": created_at})
    finally:
        conn.close()


def clear_feedback(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM feedback WHERE user_id = ?", (user_id,))
    finally:
        conn.close()


def save_daily_checkin(checkin: DailyCheckIn, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO readiness_checkins (user_id, date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, date) DO UPDATE SET
                    energy=excluded.energy,
                    sleep_hours=excluded.sleep_hours,
                    sleep_quality=excluded.sleep_quality,
                    sleep_start=excluded.sleep_start,
                    sleep_end=excluded.sleep_end
                """,
                (
                    user_id,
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


def get_daily_checkin(checkin_date: date, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> DailyCheckIn | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end FROM readiness_checkins WHERE user_id = ? AND date = ?",
            (user_id, str(checkin_date)),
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


def get_all_daily_checkins(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> list[DailyCheckIn]:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT date, energy, sleep_hours, sleep_quality, sleep_start, sleep_end FROM readiness_checkins WHERE user_id = ? ORDER BY date",
            (user_id,),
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


def clear_daily_checkins(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM readiness_checkins WHERE user_id = ?", (user_id,))
    finally:
        conn.close()


def create_google_oauth_state(
    state_hash: str,
    user_id: int,
    return_origin: str | None,
    expires_at: str,
    now_iso: str,
    db_path: Path | str | None = None,
) -> None:
    """Persist a single-use hashed OAuth state token bound strictly to user_id."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "DELETE FROM google_oauth_states WHERE expires_at <= ?",
                (now_iso,),
            )
            conn.execute(
                """
                INSERT INTO google_oauth_states (state_hash, user_id, return_origin, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (state_hash, user_id, return_origin, expires_at, now_iso),
            )
    finally:
        conn.close()


def consume_google_oauth_state(
    state_hash: str,
    now_iso: str,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Atomically validate and mark an OAuth state token as used."""
    conn = get_connection(db_path)
    try:
        with conn:
            row = conn.execute(
                "SELECT state_hash, user_id, return_origin, expires_at, used_at FROM google_oauth_states WHERE state_hash = ?",
                (state_hash,),
            ).fetchone()
            if row is None:
                return {"status": "missing", "user_id": None, "return_origin": None}
            if row["used_at"] is not None:
                return {
                    "status": "reused",
                    "user_id": row["user_id"],
                    "return_origin": row["return_origin"],
                }

            cursor = conn.execute(
                "UPDATE google_oauth_states SET used_at = ? WHERE state_hash = ? AND used_at IS NULL",
                (now_iso, state_hash),
            )
            if cursor.rowcount != 1:
                return {
                    "status": "reused",
                    "user_id": row["user_id"],
                    "return_origin": row["return_origin"],
                }

            if str(row["expires_at"]) <= now_iso:
                return {
                    "status": "expired",
                    "user_id": row["user_id"],
                    "return_origin": row["return_origin"],
                }

            return {
                "status": "valid",
                "user_id": row["user_id"],
                "return_origin": row["return_origin"],
            }
    finally:
        conn.close()


def get_google_calendar_connection(
    user_id: int,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Fetch encrypted Google Calendar connection metadata for a single authenticated user."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT user_id, google_email, encrypted_access_token, encrypted_refresh_token,
                   token_expires_at, scopes, needs_reauth,
                   last_synced_at, last_sync_status, last_sync_error, last_sync_error_code,
                   connected_at, updated_at
            FROM google_calendar_connections
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def upsert_google_calendar_connection(
    user_id: int,
    google_email: str,
    encrypted_access_token: str,
    encrypted_refresh_token: str,
    token_expires_at: str | None,
    scopes: str,
    now_iso: str,
    db_path: Path | str | None = None,
) -> None:
    """Create or update an encrypted Google Calendar connection for user_id."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO google_calendar_connections (
                    user_id, google_email, encrypted_access_token, encrypted_refresh_token,
                    token_expires_at, scopes, needs_reauth, connected_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    google_email = excluded.google_email,
                    encrypted_access_token = excluded.encrypted_access_token,
                    encrypted_refresh_token = excluded.encrypted_refresh_token,
                    token_expires_at = excluded.token_expires_at,
                    scopes = excluded.scopes,
                    needs_reauth = 0,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    google_email,
                    encrypted_access_token,
                    encrypted_refresh_token,
                    token_expires_at,
                    scopes,
                    now_iso,
                    now_iso,
                ),
            )
    finally:
        conn.close()


def update_google_calendar_tokens(
    user_id: int,
    encrypted_access_token: str,
    encrypted_refresh_token: str,
    token_expires_at: str | None,
    now_iso: str,
    db_path: Path | str | None = None,
) -> bool:
    """Update encrypted access/refresh tokens after refresh without altering connection identity."""
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE google_calendar_connections
                SET encrypted_access_token = ?,
                    encrypted_refresh_token = ?,
                    token_expires_at = ?,
                    needs_reauth = 0,
                    updated_at = ?
                WHERE user_id = ?
                """,
                (encrypted_access_token, encrypted_refresh_token, token_expires_at, now_iso, user_id),
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def set_google_calendar_reauth_required(
    user_id: int,
    needs_reauth: bool,
    now_iso: str,
    db_path: Path | str | None = None,
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "UPDATE google_calendar_connections SET needs_reauth = ?, updated_at = ? WHERE user_id = ?",
                (1 if needs_reauth else 0, now_iso, user_id),
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def _imported_task_from_row(row: sqlite3.Row) -> Task:
    """Convert a google_imported_tasks SQLite row into a read-only Task contract."""
    sched_date_raw = row["scheduled_date"]
    sched_start = row["scheduled_start_time"]
    sched_end = row["scheduled_end_time"]
    duration = 30
    if sched_start and sched_end and ":" in sched_start and ":" in sched_end:
        try:
            sh, sm = map(int, sched_start.split(":"))
            eh, em = map(int, sched_end.split(":"))
            diff = (eh * 60 + em) - (sh * 60 + sm)
            if diff > 0:
                duration = diff
        except ValueError:
            pass
    return Task(
        id=-int(row["id"]),
        name=row["title"],
        difficulty=3,
        duration=duration,
        importance=3,
        deadline=date.fromisoformat(row["due_date"]) if row["due_date"] else None,
        completed=bool(row["completed"]),
        completed_at=row["completed_at"],
        notes=(row["notes"] or "")[:500] or None,
        source="google_tasks",
        external_id=row["google_task_id"],
        read_only=True,
        time_precision=row["time_precision"] or "date_only",
        scheduled_date=date.fromisoformat(sched_date_raw) if sched_date_raw else None,
        scheduled_start_time=sched_start,
        scheduled_end_time=sched_end,
    )


def delete_google_calendar_connection(
    user_id: int,
    db_path: Path | str | None = None,
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "DELETE FROM google_calendar_busy_intervals WHERE user_id = ?",
                (user_id,),
            )
            conn.execute(
                "DELETE FROM google_imported_tasks WHERE user_id = ?",
                (user_id,),
            )
            cursor = conn.execute(
                "DELETE FROM google_calendar_connections WHERE user_id = ?",
                (user_id,),
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def is_google_imported_task_id(
    task_id: int,
    user_id: int,
    db_path: Path | str | None = None,
) -> bool:
    if task_id >= 0:
        return False
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM google_imported_tasks WHERE id = ? AND user_id = ?",
            (-task_id, user_id),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def get_google_imported_tasks(
    user_id: int,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return imported Google Tasks rows scoped strictly to user_id."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, user_id, google_task_id, google_tasklist_id, title, notes, due_date,
                   completed, completed_at, scheduled_date, scheduled_start_time, scheduled_end_time,
                   time_precision, updated_at_google, synced_at
            FROM google_imported_tasks
            WHERE user_id = ?
            ORDER BY COALESCE(due_date, '9999-12-31'), id
            """,
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_google_calendar_busy_intervals(
    user_id: int,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return stored Google Calendar busy interval slices scoped to user_id."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, user_id, google_event_id, title, event_type, start_utc, end_utc,
                   date_local, start_time_local, end_time_local, source, synced_at
            FROM google_calendar_busy_intervals
            WHERE user_id = ?
            ORDER BY date_local, start_time_local
            """,
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def replace_google_calendar_busy_intervals(
    user_id: int,
    intervals: list[dict[str, Any]],
    synced_at_iso: str,
    db_path: Path | str | None = None,
    *,
    mark_sync_ok: bool = True,
) -> int:
    """Atomically replace user_id's imported Google Calendar busy snapshot without touching manual records."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "DELETE FROM google_calendar_busy_intervals WHERE user_id = ?",
                (user_id,),
            )
            if intervals:
                conn.executemany(
                    """
                    INSERT INTO google_calendar_busy_intervals (
                        user_id, google_event_id, title, event_type,
                        start_utc, end_utc, date_local, start_time_local, end_time_local, source, synced_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'google_calendar', ?)
                    """,
                    [
                        (
                            user_id,
                            item.get("google_event_id"),
                            item.get("title"),
                            item.get("event_type") or "busy",
                            item["start_utc"],
                            item["end_utc"],
                            item["date_local"],
                            item["start_time_local"],
                            item["end_time_local"],
                            synced_at_iso,
                        )
                        for item in intervals
                    ],
                )
            if mark_sync_ok:
                conn.execute(
                    """
                    UPDATE google_calendar_connections
                    SET last_synced_at = ?,
                        last_sync_status = 'ok',
                        last_sync_error = NULL,
                        last_sync_error_code = NULL,
                        needs_reauth = 0,
                        updated_at = ?
                    WHERE user_id = ?
                    """,
                    (synced_at_iso, synced_at_iso, user_id),
                )
            return len(intervals)
    finally:
        conn.close()


def reconcile_google_imported_tasks(
    user_id: int,
    tasks: list[dict[str, Any]],
    synced_at_iso: str,
    db_path: Path | str | None = None,
) -> int:
    """Atomically reconcile user_id's imported Google Tasks using stable (tasklist_id, google_task_id) keys."""
    conn = get_connection(db_path)
    try:
        with conn:
            existing_rows = conn.execute(
                """
                SELECT id, google_tasklist_id, google_task_id
                FROM google_imported_tasks
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchall()
            existing_by_key = {
                (r["google_tasklist_id"], r["google_task_id"]): r["id"]
                for r in existing_rows
            }
            seen_keys: set[tuple[str, str]] = set()

            for item in tasks:
                list_id = str(item.get("google_tasklist_id") or "@default")
                task_ext_id = str(item["google_task_id"])
                key = (list_id, task_ext_id)
                seen_keys.add(key)

                if key in existing_by_key:
                    conn.execute(
                        """
                        UPDATE google_imported_tasks
                        SET title = ?,
                            notes = ?,
                            due_date = ?,
                            completed = ?,
                            completed_at = ?,
                            scheduled_date = ?,
                            scheduled_start_time = ?,
                            scheduled_end_time = ?,
                            time_precision = ?,
                            updated_at_google = ?,
                            synced_at = ?
                        WHERE id = ? AND user_id = ?
                        """,
                        (
                            item["title"],
                            item.get("notes"),
                            item.get("due_date"),
                            1 if item.get("completed") else 0,
                            item.get("completed_at"),
                            item.get("scheduled_date"),
                            item.get("scheduled_start_time"),
                            item.get("scheduled_end_time"),
                            item.get("time_precision") or "date_only",
                            item.get("updated_at_google"),
                            synced_at_iso,
                            existing_by_key[key],
                            user_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO google_imported_tasks (
                            user_id, google_task_id, google_tasklist_id, title, notes, due_date,
                            completed, completed_at, scheduled_date, scheduled_start_time, scheduled_end_time,
                            time_precision, updated_at_google, synced_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            user_id,
                            task_ext_id,
                            list_id,
                            item["title"],
                            item.get("notes"),
                            item.get("due_date"),
                            1 if item.get("completed") else 0,
                            item.get("completed_at"),
                            item.get("scheduled_date"),
                            item.get("scheduled_start_time"),
                            item.get("scheduled_end_time"),
                            item.get("time_precision") or "date_only",
                            item.get("updated_at_google"),
                            synced_at_iso,
                        ),
                    )

            stale_ids = [row_id for key, row_id in existing_by_key.items() if key not in seen_keys]
            if stale_ids:
                placeholders = ",".join("?" for _ in stale_ids)
                conn.execute(
                    f"DELETE FROM google_imported_tasks WHERE user_id = ? AND id IN ({placeholders})",
                    [user_id, *stale_ids],
                )
            return len(tasks)
    finally:
        conn.close()


def save_google_sync_snapshot(
    user_id: int,
    busy_intervals: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    synced_at_iso: str,
    db_path: Path | str | None = None,
) -> tuple[int, int]:
    """Atomically reconcile busy events, imported tasks, and sync timestamp in one transaction."""
    busy_count = replace_google_calendar_busy_intervals(
        user_id=user_id,
        intervals=busy_intervals,
        synced_at_iso=synced_at_iso,
        db_path=db_path,
        mark_sync_ok=False,
    )
    tasks_count = reconcile_google_imported_tasks(
        user_id=user_id,
        tasks=tasks,
        synced_at_iso=synced_at_iso,
        db_path=db_path,
    )
    mark_google_sync_ok(user_id=user_id, synced_at_iso=synced_at_iso, db_path=db_path)
    return busy_count, tasks_count


def mark_google_sync_ok(
    user_id: int,
    synced_at_iso: str,
    db_path: Path | str | None = None,
) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE google_calendar_connections
                SET last_synced_at = ?,
                    last_sync_status = 'ok',
                    last_sync_error = NULL,
                    last_sync_error_code = NULL,
                    needs_reauth = 0,
                    updated_at = ?
                WHERE user_id = ?
                """,
                (synced_at_iso, synced_at_iso, user_id),
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def record_google_calendar_sync_error(
    user_id: int,
    error_code: str,
    error_message: str,
    now_iso: str,
    needs_reauth: bool | None = None,
    db_path: Path | str | None = None,
) -> bool:
    """Record sync failure status while preserving the last successful busy-interval snapshot."""
    conn = get_connection(db_path)
    try:
        with conn:
            if needs_reauth is None:
                cursor = conn.execute(
                    """
                    UPDATE google_calendar_connections
                    SET last_sync_status = 'error',
                        last_sync_error = ?,
                        last_sync_error_code = ?,
                        updated_at = ?
                    WHERE user_id = ?
                    """,
                    (error_message, error_code, now_iso, user_id),
                )
            else:
                cursor = conn.execute(
                    """
                    UPDATE google_calendar_connections
                    SET last_sync_status = 'error',
                        last_sync_error = ?,
                        last_sync_error_code = ?,
                        needs_reauth = ?,
                        updated_at = ?
                    WHERE user_id = ?
                    """,
                    (error_message, error_code, 1 if needs_reauth else 0, now_iso, user_id),
                )
            return cursor.rowcount == 1
    finally:
        conn.close()
