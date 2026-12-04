# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** ~60% complete. Branch `main` is 15 commits ahead of `origin/main` with **23 modified** and **4 untracked** source files in the working tree.

## Completed & Functional Features
- **Auth & Multi-Tenancy (Backend & Frontend Session Refresh):** Argon2id hashing (`pwdlib`), JWT access + refresh tokens preserved across `handleAuthSubmit` (`App.jsx:345-350`), automatic 401 refresh + retry (`api.js`), server-side `token_version` logout revocation, `slowapi` rate limiting, tenant-scoped SQLite schema & migrations, legacy owner bootstrap CLI (`backend/cli/bootstrap_owner.py`).
- **Task CRUD, Notes & History:** Create/list/edit (`PUT /tasks/{id}` with 409 conflict checks)/complete (`PATCH /tasks/{id}/completion`), delete from `TasksPage.jsx` & Calendar trash drop, 500-char notes, and 30-day completion history (`GET /tasks/history` + `HistoryPage.jsx`).
- **7-Day Availability & Busy Blocks (Backend & Window Deletion):** Availability merging/deduplication, weekly bulk availability (`POST /availability/weekly`), window deletion (`AvailabilityPage.jsx`), single & recurring busy rules (`POST /time-blocks/weekly`) with per-date exceptions (`DELETE /time-blocks/block`).
- **Calendar Grid & Drag-and-Drop:** 7-day time grid (`CalendarPage.jsx`), 15-min drag-and-drop rescheduling (`POST /tasks/{id}/reschedule`), manual placement persistence, and sidebar trash-drop task deletion.
- **Readiness & Insights (Backend & UI Bindings):** `calculate_readiness` (0–100 heuristic with partial-input weight normalization), `GET /productivity-insights`, `GET /ml-status`, LOOCV `GET /ml/evaluation` (`StandardScaler` + `LogisticRegression`), plus corrected `TodayPage.jsx`, `ReadinessPage.jsx`, and `InsightsPage.jsx` bindings (ML status endpoints still pending in `api.js`).

## Known Defects (Verified)
1. **Recurring Busy Rule Field Mismatch:** `AvailabilityPage.jsx:520–547` and `CalendarPage.jsx:432` check `b.rule_id`, whereas backend `TimeBlock` returns `recurring_rule_id` (`schemas.py:74`), hiding the series badge and "Series" delete button.
2. **`InsightsPage.jsx` Hardcoded ML Status:** `L228–231` still infers ML training status from `totalFeedbackCount >= 5` because `api.js` does not yet expose `/ml-status` or `/ml/evaluation` (pending).
3. **`CalendarPage.jsx` Move Modal Stale State:** `handleConfirmMove` (`L232–237`) calls `setRescheduleForm` / `setSelectedTaskDetails` then immediately awaits `handleExplicitReschedule`, reading stale state.
4. **`FeedbackPage.jsx` Rendering Bugs:** Raw HTML `<span>` string inside `<option>` (`L49`); checks `entry.on_time === 'yes'` against boolean `true`/`false` (`L153–155`), showing **"Delayed"** when `on_time === true`.
5. **Backend Concurrency & Test Isolation:** `UserState.load()` + `db.add_task()` pre-assigns `MAX(id)+1` (`db.py:762, 829`), risking silent row drops under concurrent multi-user inserts. `test_api.py` leaks `state_module.active_db_path`, breaking 7 tests in `backend/tests/` during full `pytest` runs.

## Missing / Incomplete Features
- **Scheduler Gaps:** No time-of-day circadian slot matching (`circadian_energy()` only uses `datetime.now().hour`), no proactive breaks between back-to-back auto tasks, no buffer time, no multi-day deadline feasibility check for Days 2–7, no past-time filtering on today, no auto-task reflow on manual drop, no context-switching penalties, and no recurring tasks.
- **UI & Settings Gaps:** No dedicated Settings page (only `end_of_day` on `AvailabilityPage`), no wearable UI (`/wearable-data` is stub-only), `POST /availability/weekly/preview` and `GET /readiness/history` unused in UI, `README.md` outdated.
- **Test Gaps:** Zero React component, DOM, or E2E tests.

## Baseline & Verification Results
- **M03 Bindings Frontend Lint (`.\node_modules\.bin\oxlint.cmd`):** **0 warnings, 0 errors** (19 files, 104 rules).
- **M03 Bindings Frontend Tests (`node --test --test-name-pattern="readiness|insights|split|schedule payload" src/services/api.test.js`):** **10 passed, 0 failed** (mocked `fetch`; no React DOM/E2E execution).
- **M03 Backend Contract Spot-Check (`pytest test_api.py -k "readiness_post_and_get or productivity_insights_empty_feedback or long_task_split_across_two_days" -q`):** **3 passed**, 140 deselected.
- **M02 Auth Checks:** `oxlint` (0 warnings/errors), frontend auth `node --test` (17 passed), backend auth `pytest` (1 + 10 passed).
- **M01 Deletion Checks:** `oxlint` (0 warnings/errors), frontend deletion `node --test` (6 passed), backend deletion `pytest` (3 passed).
- **Prior Baseline (Pre-M01):** Backend full `pytest` had 145 passed / 7 failed (`active_db_path` leak); `pytest tests -q` had 9 passed; `node --test` had 85 passed.

## Prioritized Milestones
- **M01 (Completed — P0):** Fixed task deletion (`TasksPage.jsx`) and availability window deletion (`AvailabilityPage.jsx`).
- **M02 (Completed — P0):** Fixed `App.jsx` refresh token preservation on login/register + regression test (`api.test.js`).
- **M03 (Completed — P0):** Fixed `TodayPage.jsx`, `ReadinessPage.jsx`, and `InsightsPage.jsx` API response bindings and removed fabricated readiness fallbacks; wiring `/ml-status` and `/ml/evaluation` into `api.js` remains pending.
- **M04 (Next — P0):** Fix remaining P0 UI/API & backend defects (`recurring_rule_id`, `CalendarPage` Move modal, `FeedbackPage`, `api.js` ML endpoints, `test_api.py` fixture isolation, `add_task` ID race).
- **M05 (P1–P3):** Core scheduling upgrades, dedicated Settings/weekly summary UI, dead-code cleanup, React UI/E2E tests, and updated `README.md`.

## Next Task
**M04 — Fix remaining P0 UI/API contract bugs and backend test isolation:**
1. Fix `recurring_rule_id` (`AvailabilityPage.jsx`, `CalendarPage.jsx`), `CalendarPage.jsx` Move modal stale state, `FeedbackPage.jsx` `<option>` HTML & `on_time` boolean check, and add `/ml-status` + `/ml/evaluation` support to `api.js` / `InsightsPage.jsx`.
2. Reset `state_module.set_active_db_path(None)` in `backend/test_api.py` teardown and fix `add_task` ID race in `backend/services/db.py`.
