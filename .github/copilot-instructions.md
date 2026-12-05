# GitHub Copilot Repository Instructions — DayPlan (Chronos)

## 1. Architecture & Tech Stack
- **Backend:** Python 3.14.2, FastAPI, Pydantic v2, Uvicorn, SQLite (WAL mode, `PRAGMA foreign_keys = ON`), `pwdlib[argon2]`, `PyJWT`, `slowapi`, `scikit-learn`. Entry: `backend/main.py`.
- **Frontend:** React 19, Vite 8, Tailwind CSS v4 (`@tailwindcss/vite`), Oxlint. Entry: `frontend/src/App.jsx`, API client in `frontend/src/services/api.js` (Bearer JWT + refresh token in `sessionStorage`).
- **Database & Auth:** Default DB `data/dayplan.db` (override via `DAYPLAN_DB_PATH`). Every protected endpoint resolves `get_current_user` -> `get_user_state` (`UserState.load(user_id, db_path)` in `backend/services/state.py`). All queries and state mutations MUST remain strictly scoped to `user_id`.

## 2. Coding & UI Conventions
- **Scope discipline:** Make targeted, minimal edits. Do not add new dependencies or perform unrelated refactoring. Do not edit `docs/deep-research-specification/deep-research-report.md` or `backend/frontend/index.html` unless explicitly requested.
- **Secrets & local data:** Never commit, delete, or modify `data/dayplan.db`, `data/*.db`, or `data/.jwt_secret`. When `DAYPLAN_ENV=production`, `DAYPLAN_JWT_SECRET` (`>= 32` chars) is required.
- **Pure JS utilities for testable logic:** Keep schedule/deadline/ML formatting and state-mapping logic in pure ESM modules under `frontend/src/utils/` (e.g., `deadlineWarnings.js`, `mlInsights.js`) so `node --test` can cover them directly.
- **Visual design:** Reuse Chronos CSS custom properties (`--teal`, `--amber`, `--danger`, `--elevated`, `--border-subtle`) and existing `.panel`, `.status-tag`, `.subtle-pill`, and `.meta-chip` classes in `frontend/src/index.css`. Avoid permanent alert banners, redundant cards, or changes that break `.calendar-grid` row/column alignment and 15-min drag-and-drop.
- **ML honesty:** Never fabricate ML metrics, confidence scores, or training thresholds in the UI. Always reflect actual `GET /ml-status` and `GET /ml/evaluation` responses, and degrade gracefully to `'unavailable'` / `'error'` without breaking `InsightsPage`.

## 3. Scheduler Invariants (`backend/services/scheduler.py`)
Preserve these invariants whenever editing scheduling logic:
- **7-day strict horizon:** `[date.today() + timedelta(days=i) for i in range(7)]`. Never schedule auto or manual tasks on Day 8+.
- **Manual placements locked first:** Never split or moved by auto-scheduling; validated via `validate_task_reschedule` (400) and `validate_task_update_placement` (409).
- **Hard constraints:** Respect merged availability windows, single & recurring busy blocks (minus per-date exceptions), `end_of_day` cutoff, `MIN_SESSION_DURATION = 30`, and `target_date <= task.deadline`.
- **Day-0 full-fit rule:** Tasks with `deadline == today` that cannot fit completely today must remain unscheduled (`"deadline prevents scheduling on future dates"`).
- **Capacity protection & non-monotonicity:** Keep `protected_tasks` EDF feasibility protection and the downward scan (do not reintroduce binary search for chunk splitting — `MIN_SESSION_DURATION` makes split feasibility non-monotonic).
- **Chronological sessions & weekday preference:** Prefer weekdays (`weekdays + weekends`) only when weekday capacity can hold the task; fall back to chronological `feasible_dates` when weekend slots are needed, and sort multi-day sessions chronologically before numbering `(Part 1 .. Part N)`.
- **Deadline statuses & warnings:** Keep exact status meanings (`missed` = past deadline with outstanding work; `at_risk` = current/future in-horizon deadline with insufficient capacity; `tight` = fully scheduled with `0 <= slack <= 15`; `on_track` = fully scheduled with `slack > 15` or scheduled within horizon for `deadline > horizon_end`; `unknown` = unscheduled/partial with `deadline > horizon_end`; `none` = no deadline). Emit at most one `deadline_warnings` entry per task (`task_id`), and make no feasibility claims beyond the 7-day horizon.

## 4. API Compatibility
- Never remove or rename existing JSON keys in `/schedule`, `/tasks`, `/ml-status`, `/ml/evaluation`, `/readiness`, `/availability`, `/time-blocks`, or `/auth/*`. Additive fields must be backward-compatible, and frontend consumers must handle legacy payloads missing `deadline_status`, `deadline_slack_minutes`, or `deadline_warnings`.
- Always cross-check payload shapes against `backend/models/schemas.py`, `backend/routes/*.py`, and `backend/services/scheduler.py`.

## 5. Testing, Linting & Isolation Commands
```powershell
# Backend full suite
cd "C:\EDI sem 3\backend"
.\venv\Scripts\pytest.exe -q

# Frontend tests, linter, and production build
cd "C:\EDI sem 3\frontend"
node --test
.\node_modules\.bin\oxlint.cmd
.\node_modules\.bin\vite.cmd build
```
- **Test DB isolation rule:** Any backend test using `tmp_path` + `DAYPLAN_DB_PATH` MUST call `state_module.set_active_db_path(test_db)` in setup and `state_module.set_active_db_path(None)` in `finally` teardown so `get_active_db_path()` never leaks across test modules (`backend/test_api.py` uses `init_state`).

## 6. Incremental Milestone Workflow
- Work in small, verifiable sub-milestones (e.g., `M08.1`, `M08.2`), keeping `PROJECT_STATUS.md` accurate after each milestone.
- Run `pytest -q`, `node --test`, `oxlint`, `vite build`, and `git diff --check` before every commit.
