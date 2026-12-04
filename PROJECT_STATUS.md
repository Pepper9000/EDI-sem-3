# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** ~60% complete. Branch `main` is 15 commits ahead of `origin/main` with **23 modified** and **4 untracked** source files in the working tree.

## Completed & Functional Features
- **Auth & Multi-Tenancy (Backend & Frontend Session Refresh):** Argon2id hashing (`pwdlib`), JWT access + refresh tokens preserved across `handleAuthSubmit` (`App.jsx:345-350`), automatic 401 refresh + retry (`api.js`), server-side `token_version` logout revocation, `slowapi` rate limiting, tenant-scoped SQLite schema & migrations, legacy owner bootstrap CLI (`backend/cli/bootstrap_owner.py`).
- **Task CRUD, Notes & History:** Create/list/edit (`PUT /tasks/{id}` with 409 conflict checks)/complete (`PATCH /tasks/{id}/completion`), delete from `TasksPage.jsx` & Calendar trash drop, 500-char notes, and 30-day completion history (`GET /tasks/history` + `HistoryPage.jsx`).
- **7-Day Availability & Busy Blocks (Backend & UI):** Availability merging/deduplication, weekly bulk availability (`POST /availability/weekly`), window deletion (`AvailabilityPage.jsx`), single & recurring busy rules (`POST /time-blocks/weekly`, `recurring_rule_id` mapping fixed in `AvailabilityPage.jsx` & `CalendarPage.jsx`) with per-date exceptions (`DELETE /time-blocks/block`).
- **Calendar Grid, Move Modal & Drag-and-Drop:** 7-day time grid (`CalendarPage.jsx`), 15-min drag-and-drop rescheduling (`POST /tasks/{id}/reschedule`), accessible Move modal with explicit reschedule parameters (`App.jsx:851-868`), manual placement persistence, and sidebar trash-drop task deletion.
- **Readiness, Feedback & Insights:** `calculate_readiness` (0–100 heuristic), `GET /productivity-insights`, `GET /ml-status`, LOOCV `GET /ml/evaluation`, corrected `TodayPage.jsx`, `ReadinessPage.jsx`, `InsightsPage.jsx`, and `FeedbackPage.jsx` (`<option>` text & boolean `on_time`) bindings (ML status endpoints still pending in `api.js`).

## Known Defects (Verified)
1. **`InsightsPage.jsx` Hardcoded ML Status:** `L228–231` still infers ML training status from `totalFeedbackCount >= 5` because `api.js` does not yet expose `/ml-status` or `/ml/evaluation` (pending).
2. **Backend Concurrency & Test Isolation:** `UserState.load()` + `db.add_task()` pre-assigns `MAX(id)+1` (`db.py:762, 829`), risking silent row drops under concurrent multi-user inserts. `test_api.py` leaks `state_module.active_db_path`, breaking 7 tests in `backend/tests/` during full `pytest` runs.

## Missing / Incomplete Features
- **Scheduler Gaps:** No time-of-day circadian slot matching (`circadian_energy()` only uses `datetime.now().hour`), no proactive breaks between back-to-back auto tasks, no buffer time, no multi-day deadline feasibility check for Days 2–7, no past-time filtering on today, no auto-task reflow on manual drop, no context-switching penalties, and no recurring tasks.
- **UI & Settings Gaps:** No dedicated Settings page (only `end_of_day` on `AvailabilityPage`), no wearable UI (`/wearable-data` is stub-only), `POST /availability/weekly/preview` and `GET /readiness/history` unused in UI, `README.md` outdated.
- **Test Gaps:** Zero React component, DOM, or E2E tests.

## Baseline & Verification Results
- **M04 Calendar & Feedback Frontend Lint (`.\node_modules\.bin\oxlint.cmd`):** **0 warnings, 0 errors** (19 files, 104 rules).
- **M04 Calendar & Feedback Frontend Tests (`node --test --test-name-pattern="reschedule|Move|busy|recurring" src/services/api.test.js`):** **12 passed, 0 failed** (mocked `fetch`; no React DOM/E2E execution).
- **M04 Backend Contract Spot-Check (`pytest test_api.py -k "reschedule_valid_move or recurring_busy_block_series_removal or rich_feedback_is_stored" -q`):** **3 passed**, 140 deselected.
- **M03 Bindings Checks:** `oxlint` (0 warnings/errors), frontend `node --test` (10 passed), backend `pytest` (3 passed).
- **M02 Auth Checks:** `oxlint` (0 warnings/errors), frontend auth `node --test` (17 passed), backend auth `pytest` (1 + 10 passed).
- **M01 Deletion Checks:** `oxlint` (0 warnings/errors), frontend deletion `node --test` (6 passed), backend deletion `pytest` (3 passed).
- **Prior Baseline (Pre-M01):** Backend full `pytest` had 145 passed / 7 failed (`active_db_path` leak); `pytest tests -q` had 9 passed; `node --test` had 85 passed.

## Prioritized Milestones
- **M01 (Completed — P0):** Fixed task deletion (`TasksPage.jsx`) and availability window deletion (`AvailabilityPage.jsx`).
- **M02 (Completed — P0):** Fixed `App.jsx` refresh token preservation on login/register + regression test (`api.test.js`).
- **M03 (Completed — P0):** Fixed `TodayPage.jsx`, `ReadinessPage.jsx`, and `InsightsPage.jsx` API response bindings and removed fabricated readiness fallbacks; wiring `/ml-status` and `/ml/evaluation` into `api.js` remains pending.
- **M04 (Completed — P0):** Fixed `CalendarPage.jsx` Move modal stale state via explicit reschedule params (`App.jsx`), corrected `recurring_rule_id` in `CalendarPage.jsx` & `AvailabilityPage.jsx`, and fixed `FeedbackPage.jsx` `<option>` text and boolean `on_time` rendering.
- **M05 (Next — P0):** Fix `test_api.py` `active_db_path` isolation leak, `db.add_task` ID race, and wire `/ml-status` + `/ml/evaluation` into `api.js` & `InsightsPage.jsx`.
- **M06 (P1–P3):** Core scheduling upgrades, dedicated Settings/weekly summary UI, dead-code cleanup, React UI/E2E tests, and updated `README.md`.

## Next Task
**M05 — Fix backend test isolation, task ID concurrency, and ML status wiring:**
1. Reset `state_module.set_active_db_path(None)` in `backend/test_api.py` teardown and let SQLite `AUTOINCREMENT` handle task IDs safely in `backend/services/db.py`.
2. Add `/ml-status` and `/ml/evaluation` client methods in `frontend/src/services/api.js` and bind `InsightsPage.jsx` to them.
