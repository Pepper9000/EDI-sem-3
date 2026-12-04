# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** ~60% complete. Branch `main` is 15 commits ahead of `origin/main` with **23 modified** and **4 untracked** source files in the working tree.

## Completed & Functional Features
- **Auth & Multi-Tenancy (Backend):** Argon2id hashing (`pwdlib`), JWT access + refresh tokens, server-side `token_version` logout revocation, `slowapi` rate limiting, tenant-scoped SQLite schema & migrations, legacy owner bootstrap CLI (`backend/cli/bootstrap_owner.py`).
- **Task CRUD, Notes & History:** Create/list/edit (`PUT /tasks/{id}` with 409 conflict checks)/complete (`PATCH /tasks/{id}/completion`), 500-char notes, and 30-day completion history (`GET /tasks/history` + `HistoryPage.jsx`).
- **7-Day Availability & Busy Blocks (Backend):** Availability merging/deduplication, weekly bulk availability (`POST /availability/weekly`), single & recurring busy rules (`POST /time-blocks/weekly`) with per-date exceptions (`DELETE /time-blocks/block`).
- **Calendar Grid & Drag-and-Drop:** 7-day time grid (`CalendarPage.jsx`), 15-min drag-and-drop rescheduling (`POST /tasks/{id}/reschedule`), manual placement persistence, and sidebar trash-drop task deletion.
- **Readiness & Insights (Backend):** `calculate_readiness` (0–100 heuristic with partial-input weight normalization), `GET /productivity-insights`, `GET /ml-status`, and LOOCV `GET /ml/evaluation` (`StandardScaler` + `LogisticRegression`).

## Known Defects (Verified)
1. **Broken Task Deletion on `TasksPage.jsx`:** Lines `227` and `311` pass `task.id` instead of the `task` object to `handleTaskDelete(task)` (`App.jsx:484`), causing `DELETE /tasks/undefined`.
2. **Broken Availability Deletion on `AvailabilityPage.jsx`:** Lines `434–445` key on `w.id` (undefined on `Availability` schema) and pass `w.id` to `handleAvailabilityDelete(window)` (`App.jsx:509`), throwing a `TypeError`.
3. **Recurring Busy Rule Field Mismatch:** `AvailabilityPage.jsx:520–547` and `CalendarPage.jsx:432` check `b.rule_id`, whereas backend `TimeBlock` returns `recurring_rule_id` (`schemas.py:74`), hiding the series badge and "Series" delete button.
4. **`TodayPage.jsx` Binding Bugs:** Reads `item.title` instead of `item.task` (`L205`), `split_session`/`total_sessions` instead of `session_count` (`L210`), and `readinessData.readiness_score` / `breakdown.explanation` instead of `readiness.score` / `readiness.summary` (`L29`, `L277`).
5. **`ReadinessPage.jsx` Binding & Fabricated Metric:** Reads `readiness_score` and `breakdown.*` instead of `readiness.*` (`L18–204`), and displays a hardcoded `+5%` `circadian_bonus` fallback (`L201`) not present in backend logic.
6. **`InsightsPage.jsx` Chart & ML Bugs:** Reads `scheduleData.horizon_days` instead of `days` (`L12`, rendering 0 bars), `readiness_score` instead of `readiness.score` (`L24`), and hardcodes ML status (`L228–231`) without calling `/ml-status` or `/ml/evaluation`.
7. **`CalendarPage.jsx` Move Modal Stale State:** `handleConfirmMove` (`L232–237`) calls `setRescheduleForm` / `setSelectedTaskDetails` then immediately awaits `handleExplicitReschedule`, reading stale state.
8. **`FeedbackPage.jsx` Rendering Bugs:** Raw HTML `<span>` string inside `<option>` (`L49`); checks `entry.on_time === 'yes'` against boolean `true`/`false` (`L153–155`), showing **"Delayed"** when `on_time === true`.
9. **`App.jsx` Refresh Token Wipe:** `handleAuthSubmit` (`L345–347`) calls `clearSensitiveState()` after `api.login`/`register` and only restores `access_token`, wiping `refresh_token`.
10. **Backend Concurrency & Test Isolation:** `UserState.load()` + `db.add_task()` pre-assigns `MAX(id)+1` (`db.py:762, 829`), risking silent row drops under concurrent multi-user inserts. `test_api.py` leaks `state_module.active_db_path`, breaking 7 tests in `backend/tests/` during full `pytest` runs.

## Missing / Incomplete Features
- **Scheduler Gaps:** No time-of-day circadian slot matching (`circadian_energy()` only uses `datetime.now().hour`), no proactive breaks between back-to-back auto tasks, no buffer time, no multi-day deadline feasibility check for Days 2–7, no past-time filtering on today, no auto-task reflow on manual drop, no context-switching penalties, and no recurring tasks.
- **UI & Settings Gaps:** No dedicated Settings page (only `end_of_day` on `AvailabilityPage`), no wearable UI (`/wearable-data` is stub-only), `POST /availability/weekly/preview` and `GET /readiness/history` unused in UI, `README.md` outdated.
- **Test Gaps:** Zero React component, DOM, or E2E tests.

## Baseline Test Results
- **Backend Full (`.\venv\Scripts\pytest.exe -q`):** **145 passed, 7 failed** (46.10s) — 7 failures in `tests/test_history_and_notes.py` and `tests/test_pass1_fixes.py` due to `active_db_path` leak from `test_api.py`.
- **Backend Isolated (`.\venv\Scripts\pytest.exe tests -q`):** **9 passed, 0 failed** (4.83s).
- **Frontend Unit (`node --test`):** **85 passed, 0 failed** (`frontend/src/services/api.test.js`, mocked `fetch`).
- **Frontend Lint (`.\node_modules\.bin\oxlint.cmd`):** **0 warnings, 0 errors** (19 files, 104 rules).

## Prioritized Milestones
- **M01 (Next — P0):** Fix task deletion (`TasksPage.jsx`) and availability deletion (`AvailabilityPage.jsx`).
- **M02 (P0):** Fix remaining UI/API regressions (`recurring_rule_id`, `TodayPage`, `ReadinessPage`, `InsightsPage`, `CalendarPage` Move modal, `FeedbackPage`, `App.jsx` refresh token) + `test_api.py` fixture isolation & `add_task` ID race.
- **M03 (P1):** Core scheduling upgrades (slot-hour circadian matching, proactive breaks/buffers, Days 2–7 deadline feasibility, reflow on drop, recurring tasks, context-switching).
- **M04 (P2–P3):** Dedicated Settings & weekly summary UI, dead-code cleanup (`recharts`, `helpers.js` dedup), React UI/E2E tests, and updated `README.md`.

## Next Task
**M01 — Fix task deletion and availability deletion:**
1. Update `frontend/src/components/pages/TasksPage.jsx` lines `227` and `311` to pass `task` (not `task.id`) to `handleTaskDelete`.
2. Update `frontend/src/components/pages/AvailabilityPage.jsx` lines `434–445` to use a deterministic composite key (e.g., `${w.date}-${w.start_time}-${w.end_time}`) and pass the window object `w` (not `w.id`) to `handleAvailabilityDelete`.
3. Verify both flows (and add regression test coverage in `frontend/src/services/api.test.js` or component tests if appropriate).
