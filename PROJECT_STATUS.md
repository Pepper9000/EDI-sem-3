# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** ~60% complete. Branch `main` is 15 commits ahead of `origin/main` with **23 modified** and **4 untracked** source files in the working tree.

## Completed & Functional Features
- **Auth & Multi-Tenancy (Backend & Frontend Session Refresh):** Argon2id hashing (`pwdlib`), JWT access + refresh tokens preserved across `handleAuthSubmit` (`App.jsx:345-350`), automatic 401 refresh + retry (`api.js`), server-side `token_version` logout revocation, `slowapi` rate limiting, tenant-scoped SQLite schema & migrations, legacy owner bootstrap CLI (`backend/cli/bootstrap_owner.py`).
- **Task CRUD, Notes & History:** Create/list/edit (`PUT /tasks/{id}` with 409 conflict checks)/complete (`PATCH /tasks/{id}/completion`), delete from `TasksPage.jsx` & Calendar trash drop, 500-char notes, and 30-day completion history (`GET /tasks/history` + `HistoryPage.jsx`).
- **7-Day Availability & Busy Blocks (Backend & Window Deletion):** Availability merging/deduplication, weekly bulk availability (`POST /availability/weekly`), window deletion (`AvailabilityPage.jsx`), single & recurring busy rules (`POST /time-blocks/weekly`) with per-date exceptions (`DELETE /time-blocks/block`).
- **Calendar Grid & Drag-and-Drop:** 7-day time grid (`CalendarPage.jsx`), 15-min drag-and-drop rescheduling (`POST /tasks/{id}/reschedule`), manual placement persistence, and sidebar trash-drop task deletion.
- **Readiness & Insights (Backend):** `calculate_readiness` (0–100 heuristic with partial-input weight normalization), `GET /productivity-insights`, `GET /ml-status`, and LOOCV `GET /ml/evaluation` (`StandardScaler` + `LogisticRegression`).

## Known Defects (Verified)
1. **Recurring Busy Rule Field Mismatch:** `AvailabilityPage.jsx:520–547` and `CalendarPage.jsx:432` check `b.rule_id`, whereas backend `TimeBlock` returns `recurring_rule_id` (`schemas.py:74`), hiding the series badge and "Series" delete button.
2. **`TodayPage.jsx` Binding Bugs:** Reads `item.title` instead of `item.task` (`L205`), `split_session`/`total_sessions` instead of `session_count` (`L210`), and `readinessData.readiness_score` / `breakdown.explanation` instead of `readiness.score` / `readiness.summary` (`L29`, `L277`).
3. **`ReadinessPage.jsx` Binding & Fabricated Metric:** Reads `readiness_score` and `breakdown.*` instead of `readiness.*` (`L18–204`), and displays a hardcoded `+5%` `circadian_bonus` fallback (`L201`) not present in backend logic.
4. **`InsightsPage.jsx` Chart & ML Bugs:** Reads `scheduleData.horizon_days` instead of `days` (`L12`, rendering 0 bars), `readiness_score` instead of `readiness.score` (`L24`), and hardcodes ML status (`L228–231`) without calling `/ml-status` or `/ml/evaluation`.
5. **`CalendarPage.jsx` Move Modal Stale State:** `handleConfirmMove` (`L232–237`) calls `setRescheduleForm` / `setSelectedTaskDetails` then immediately awaits `handleExplicitReschedule`, reading stale state.
6. **`FeedbackPage.jsx` Rendering Bugs:** Raw HTML `<span>` string inside `<option>` (`L49`); checks `entry.on_time === 'yes'` against boolean `true`/`false` (`L153–155`), showing **"Delayed"** when `on_time === true`.
7. **Backend Concurrency & Test Isolation:** `UserState.load()` + `db.add_task()` pre-assigns `MAX(id)+1` (`db.py:762, 829`), risking silent row drops under concurrent multi-user inserts. `test_api.py` leaks `state_module.active_db_path`, breaking 7 tests in `backend/tests/` during full `pytest` runs.

## Missing / Incomplete Features
- **Scheduler Gaps:** No time-of-day circadian slot matching (`circadian_energy()` only uses `datetime.now().hour`), no proactive breaks between back-to-back auto tasks, no buffer time, no multi-day deadline feasibility check for Days 2–7, no past-time filtering on today, no auto-task reflow on manual drop, no context-switching penalties, and no recurring tasks.
- **UI & Settings Gaps:** No dedicated Settings page (only `end_of_day` on `AvailabilityPage`), no wearable UI (`/wearable-data` is stub-only), `POST /availability/weekly/preview` and `GET /readiness/history` unused in UI, `README.md` outdated.
- **Test Gaps:** Zero React component, DOM, or E2E tests.

## Baseline & Verification Results
- **M02 Auth Frontend Lint (`.\node_modules\.bin\oxlint.cmd`):** **0 warnings, 0 errors** (19 files, 104 rules).
- **M02 Auth Frontend Tests (`node --test --test-name-pattern="auth|login|register|logout|refresh|token|sessionStorage|clearing sensitive" src/services/api.test.js`):** **17 passed, 0 failed** (mocked `fetch` & `sessionStorage`; no React DOM/E2E execution).
- **M02 Auth Backend Tests:** `pytest tests/test_pass1_fixes.py -k "session_refresh" -q` (**1 passed**, 2 deselected); `pytest test_api.py -k "auth or token or logout" -q` (**10 passed**, 133 deselected).
- **M01 Targeted Checks:** `oxlint` (0 warnings/errors), `node --test` deletion subset (6 passed), `pytest` deletion subset (3 passed).
- **Prior Baseline (Pre-M01):** Backend full `pytest` had 145 passed / 7 failed (`active_db_path` leak); `pytest tests -q` had 9 passed; `node --test` had 85 passed.

## Prioritized Milestones
- **M01 (Completed — P0):** Fixed task deletion (`TasksPage.jsx:227,311` passes `task`) and availability window deletion (`AvailabilityPage.jsx:434-445` uses composite key `${w.date}-${w.start_time}-${w.end_time}` and passes `w`).
- **M02 (In Progress — P0):** Fixed `App.jsx` refresh token preservation on login/register + regression test (`api.test.js`). Remaining: `recurring_rule_id`, `TodayPage`, `ReadinessPage`, `InsightsPage`, `CalendarPage` Move modal, `FeedbackPage`, `test_api.py` fixture isolation, and `add_task` ID race.
- **M03 (P1):** Core scheduling upgrades (slot-hour circadian matching, proactive breaks/buffers, Days 2–7 deadline feasibility, reflow on drop, recurring tasks, context-switching).
- **M04 (P2–P3):** Dedicated Settings & weekly summary UI, dead-code cleanup (`recharts`, `helpers.js` dedup), React UI/E2E tests, and updated `README.md`.

## Next Task
**Complete remaining M02 P0 UI/API contract regressions and test isolation:**
1. Fix `recurring_rule_id` (`AvailabilityPage.jsx`, `CalendarPage.jsx`), `TodayPage.jsx`, `ReadinessPage.jsx`, `InsightsPage.jsx`, `CalendarPage.jsx` Move modal, and `FeedbackPage.jsx`.
2. Reset `state_module.set_active_db_path(None)` in `backend/test_api.py` teardown and fix `add_task` ID race in `backend/services/db.py`.
