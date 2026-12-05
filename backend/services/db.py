import json
import os
from pathlib import Path
import sqlite3
from typing import Any
from datetime import date, datetime, time as dt_time, timedelta, timezone

from models.schemas import Availability, DailyCheckIn, Feedback, Task, TimeBlock, WearableData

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
                        importance INTEGER
                    );
                """)
                has_act = "actual_duration" in fb_cols
                has_imp = "importance" in fb_cols
                act_expr = "actual_duration" if has_act else "NULL"
                imp_expr = "importance" if has_imp else "NULL"
                conn.execute(f"""
                    INSERT INTO feedback_new (id, user_id, task_name, task_id, energy, difficulty, duration, actual_duration, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, importance)
                    SELECT id, 1, task_name, task_id, energy, difficulty, duration, {act_expr}, completed, on_time, rating, completion_status, difficulty_feedback, timing_feedback, energy_impact, {imp_expr}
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
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
            """)

            cursor = conn.execute("PRAGMA table_info(users)")
            user_cols = {row["name"] for row in cursor.fetchall()}
            if "token_version" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1;")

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
                    importance INTEGER
                );
            """)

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
    finally:
        conn.close()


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
            "SELECT id, username, email, hashed_password, is_active, token_version, created_at FROM users WHERE id = ?",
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
            "SELECT id, username, email, hashed_password, is_active, token_version, created_at FROM users WHERE username = ? COLLATE NOCASE",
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
            "SELECT id, username, email, hashed_password, is_active, token_version, created_at FROM users WHERE email = ? COLLATE NOCASE",
            (email.strip(),),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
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
    set_setting("end_of_day", "22:00", user_id=user_id, db_path=db_path)


def load_all(db_path: Path | str | None = None, user_id: int = LEGACY_OWNER_ID) -> dict[str, Any]:
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        # Load tasks for user
        cursor = conn.execute(
            "SELECT id, name, difficulty, duration, importance, deadline, completed, completed_at, notes FROM tasks WHERE user_id = ? ORDER BY id",
            (user_id,),
        )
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
                    completed_at=row["completed_at"] if "completed_at" in row.keys() else None,
                    notes=row["notes"] if "notes" in row.keys() else None,
                )
            )

        # Load manual_placements for user's tasks
        cursor = conn.execute(
            """
            SELECT m.task_id, m.date, m.start_time
            FROM manual_placements m
            JOIN tasks t ON m.task_id = t.id
            WHERE t.user_id = ?
            """,
            (user_id,),
        )
        manual_placements: dict[int, dict] = {}
        for row in cursor.fetchall():
            manual_placements[row["task_id"]] = {
                "date": date.fromisoformat(row["date"]),
                "start_time": row["start_time"],
            }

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
                )
            )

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

        # Load feedback for user
        cursor = conn.execute(
            """
            SELECT task_name, task_id, energy, difficulty, duration,
                   actual_duration, completed, on_time, rating, completion_status,
                   difficulty_feedback, timing_feedback, energy_impact, importance
            FROM feedback WHERE user_id = ? ORDER BY id
            """,
            (user_id,),
        )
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
                    INSERT INTO tasks (user_id, name, difficulty, duration, importance, deadline, completed, completed_at, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    ),
                )
                if cursor.rowcount != 1 or not cursor.lastrowid:
                    raise RuntimeError("Database insert failed to persist task and generate an ID.")
                task.id = cursor.lastrowid
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO tasks (id, user_id, name, difficulty, duration, importance, deadline, completed, completed_at, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name,
                        difficulty=excluded.difficulty,
                        duration=excluded.duration,
                        importance=excluded.importance,
                        deadline=excluded.deadline,
                        completed=excluded.completed,
                        completed_at=excluded.completed_at,
                        notes=excluded.notes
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
                    ),
                )
                if cursor.rowcount == 0:
                    raise sqlite3.IntegrityError(f"Task ID {task.id} conflicts with another user's task.")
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
                    notes = ?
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
                    "UPDATE tasks SET completed = 1, completed_at = ? WHERE id = ? AND user_id = ?",
                    (timestamp, task_id, user_id),
                )
            else:
                cursor = conn.execute(
                    "UPDATE tasks SET completed = 0, completed_at = NULL WHERE id = ? AND user_id = ?",
                    (task_id, user_id),
                )
            if cursor.rowcount == 0:
                return False
            if completed:
                conn.execute(
                    "DELETE FROM manual_placements WHERE task_id = ?",
                    (task_id,),
                )
            return True
    finally:
        conn.close()


def get_task(task_id: int, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> Task | None:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "SELECT id, name, difficulty, duration, importance, deadline, completed, completed_at, notes FROM tasks WHERE id = ? AND user_id = ?",
            (task_id, user_id),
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
            completed_at=row["completed_at"] if "completed_at" in row.keys() else None,
            notes=row["notes"] if "notes" in row.keys() else None,
        )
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
            SELECT id, name, difficulty, duration, importance, deadline, completed, completed_at, notes
            FROM tasks
            WHERE user_id = ? AND completed = 1 AND completed_at IS NOT NULL
            ORDER BY completed_at DESC, id DESC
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

            d_val = date.fromisoformat(row["deadline"]) if row["deadline"] else None
            history.append(
                Task(
                    id=row["id"],
                    name=row["name"],
                    difficulty=row["difficulty"],
                    duration=row["duration"],
                    importance=row["importance"],
                    deadline=d_val,
                    completed=True,
                    completed_at=comp_at_str,
                    notes=row["notes"] if "notes" in row.keys() else None,
                )
            )
        return history
    finally:
        conn.close()


def delete_task(task_id: int, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> bool:
    conn = get_connection(db_path)
    try:
        with conn:
            owner_check = conn.execute("SELECT id FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)).fetchone()
            if not owner_check:
                return False
            conn.execute("DELETE FROM manual_placements WHERE task_id = ?", (task_id,))
            cursor = conn.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))
            return cursor.rowcount > 0
    finally:
        conn.close()


def clear_tasks(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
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


def get_setting(key: str, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> str | None:
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT value FROM settings WHERE user_id = ? AND key = ?", (user_id, key)).fetchone()
        return row["value"] if row else None
    finally:
        conn.close()


def get_all_settings(user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> dict[str, str]:
    conn = get_connection(db_path)
    try:
        cursor = conn.execute("SELECT key, value FROM settings WHERE user_id = ?", (user_id,))
        return {row["key"]: row["value"] for row in cursor.fetchall()}
    finally:
        conn.close()


def add_feedback(fb: Feedback, user_id: int = LEGACY_OWNER_ID, db_path: Path | str | None = None) -> None:
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO feedback (
                    user_id, task_name, task_id, energy, difficulty, duration,
                    actual_duration, completed, on_time, rating, completion_status,
                    difficulty_feedback, timing_feedback, energy_impact, importance
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                ),
            )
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
