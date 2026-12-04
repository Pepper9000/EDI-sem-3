# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** ~60% complete. Branch `main` is 15 commits ahead of `origin/main` with **23 modified** and **4 untracked** source files in the working tree.

## Completed & Functional Features
- **Auth & Multi-Tenancy (Backend & Frontend Session Refresh):** Argon2id hashing (`pwdlib`), JWT access + refresh tokens preserved across `handleAuthSubmit` (`App.jsx:345-350`), automatic 401 refresh + retry (`api.js`), server-side `token_version` logout revocation, `slowapi` rate limiting, tenant-scoped SQLite schema & migrations, legacy owner bootstrap CLI (`backend/cli/bootstrap_owner.py`).
- **Task CRUD, Notes & History:** Create/list/edit (`PUT /tasks/{id}` with 409 conflict checks)/complete (`PATCH /tasks/{id}/completion`), atomic SQLite `AUTOINCREMENT` task IDs (`POST /tasks` + `db.add_task`), delete from `TasksPage.jsx` & Calendar trash drop, 500-char notes, and 30-day completion history (`GET /tasks/history` + `HistoryPage.jsx`).
- **7-Day Availability & Busy Blocks (Backend & UI):** Availability merging/deduplication, weekly bulk availability (`POST /availability/weekly`), window deletion (`AvailabilityPage.jsx`), single & recurring busy rules (`POST /time-blocks/weekly`, `recurring_rule_id` mapping fixed in `AvailabilityPage.jsx` & `CalendarPage.jsx`) with per-date exceptions (`DELETE /time-blocks/block`).
- **Calendar Grid, Move Modal & Drag-and-Drop:** 7-day time grid (`CalendarPage.jsx`), 15-min drag-and-drop rescheduling (`POST /tasks/{id}/reschedule`), accessible Move modal with explicit reschedule parameters (`App.jsx:851-868`), manual placement persistence, and sidebar trash-drop task deletion.
- **Readiness, Feedback & Insights:** `calculate_readiness` (0–100 heuristic), `GET /productivity-insights`, `GET /ml-status`, LOOCV `GET /ml/evaluation`, corrected `TodayPage.jsx`, `ReadinessPage.jsx`, `InsightsPage.jsx`, and `FeedbackPage.jsx` (`<option>` text & boolean `on_time`) bindings (ML status endpoints still pending in `api.js`).

## Known Defects (Verified)
1. **`InsightsPage.jsx` Hardcoded ML Status:** `L228–231` still infers ML training status from `totalFeedbackCount >= 5` because `api.js` does not yet expose `/ml-status` or `/ml/evaluation` (pending).

## Missing / Incomplete Features
- **Scheduler Gaps:** No time-of-day circadian slot matching (`circadian_energy()` only uses `datetime.now().hour`), no proactive breaks between back-to-back auto tasks, no buffer time, no multi-day deadline feasibility check for Days 2–7, no past-time filtering on today, no auto-task reflow on manual drop, no context-switching penalties, and no recurring tasks.
- **UI & Settings Gaps:** No dedicated Settings page (only `end_of_day` on `AvailabilityPage`), no wearable UI (`/wearable-data` is stub-only), `POST /availability/weekly/preview` and `GET /readiness/history` unused in UI, `README.md` outdated.
- **Test Gaps:** Zero React component, DOM, or E2E tests.

## Baseline & Verification Results
- **M06 Targeted Concurrency & Persistence Tests:** `tests/test_concurrent_task_ids.py` (**2 passed**), `test_api.py` targeted subset (**3 passed**, 140 deselected).
- **M06 Full Backend Suite (`.\venv\Scripts\pytest.exe -q`):** **154 passed, 0 failed** (38.20s; 3 `slowapi` Python 3.16 deprecation warnings).
- **M05 Full Backend Suite:** 152 passed, 0 failed (before M06 additions).
- **M04 Calendar & Feedback Checks:** `oxlint` (0 warnings/errors), frontend `node --test` (12 passed), backend `pytest` (3 passed).
- **M03 Bindings Checks:** `oxlint` (0 warnings/errors), frontend `node --test` (10 passed), backend `pytest` (3 passed).
- **M02 Auth Checks:** `oxlint` (0 warnings/errors), frontend auth `node --test` (17 passed), backend auth `pytest` (1 + 10 passed).
- **M01 Deletion Checks:** `oxlint` (0 warnings/errors), frontend deletion `node --test` (6 passed), backend deletion `pytest` (3 passed).
- **Frontend Unit Baseline:** `node --test` had 85 passed (plus 1 regression test added in M02 = 86 total, not re-run in full since M01/M02).

## Prioritized Milestones
- **M01 (Completed — P0):** Fixed task deletion (`TasksPage.jsx`) and availability window deletion (`AvailabilityPage.jsx`).
- **M02 (Completed — P0):** Fixed `App.jsx` refresh token preservation on login/register + regression test (`api.test.js`).
- **M03 (Completed — P0):** Fixed `TodayPage.jsx`, `ReadinessPage.jsx`, and `InsightsPage.jsx` API response bindings and removed fabricated readiness fallbacks; wiring `/ml-status` and `/ml/evaluation` into `api.js` remains pending.
- **M04 (Completed — P0):** Fixed `CalendarPage.jsx` Move modal stale state via explicit reschedule params (`App.jsx`), corrected `recurring_rule_id` in `CalendarPage.jsx` & `AvailabilityPage.jsx`, and fixed `FeedbackPage.jsx` `<option>` text and boolean `on_time` rendering.
- **M05 (Completed — P0):** Fixed `use_temp_sqlite_db` `active_db_path` teardown leak in `backend/test_api.py` (`152 passed` full `pytest` run).
- **M06 (Completed — P0):** Replaced unsafe `MAX(id)+1` task ID allocation with atomic SQLite `AUTOINCREMENT` IDs (`routes/tasks.py`, `state.py`, `db.py`) and added concurrency regression tests (`tests/test_concurrent_task_ids.py`, `154 passed` full `pytest` run).
- **M07 (Next — P0/P1):** Wire `/ml-status` + `/ml/evaluation` into `api.js` & `InsightsPage.jsx`, then begin core scheduling upgrades (slot-hour circadian matching, proactive breaks/buffers, Days 2–7 deadline feasibility, reflow on drop, recurring tasks, context-switching).
- **M08 (P2–P3):** Dedicated Settings/weekly summary UI, dead-code cleanup, React UI/E2E tests, and updated `README.md`.

## Next Task
**M07 — Wire ML status endpoints and begin P1 scheduling upgrades:**
1. Add `/ml-status` and `/ml/evaluation` client methods in `frontend/src/services/api.js` and bind `InsightsPage.jsx` to them.
2. Address P1 scheduling gaps in `backend/services/scheduler.py` (circadian slot matching, proactive breaks/buffers, Days 2–7 deadline capacity checks).
