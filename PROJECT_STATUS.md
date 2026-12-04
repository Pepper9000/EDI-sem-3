# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** P0 functional checkpoint verified + Calendar grid stabilized (`M04.1`). `main` is ahead of `origin/main` by 21 commits (`TasksPage.jsx`, `index.css`, and `PROJECT_STATUS.md` uncommitted). All core P0 flows (auth, CRUD, availability, recurring busy rules, calendar grid, Move modal, drag-and-drop, readiness, today, insights, feedback) pass live browser smoke verification.

## Completed & Functional Features
- **Auth & Multi-Tenancy (Backend & Frontend Session Refresh):** Argon2id hashing (`pwdlib`), JWT access + refresh tokens preserved across `handleAuthSubmit` (`App.jsx:345-350`), automatic 401 refresh + retry (`api.js`), server-side `token_version` logout revocation, `slowapi` rate limiting, tenant-scoped SQLite schema & migrations, legacy owner bootstrap CLI (`backend/cli/bootstrap_owner.py`).
- **Task CRUD, Notes & History:** Create/list/edit (`PUT /tasks/{id}` with 409 conflict checks)/complete (`PATCH /tasks/{id}/completion`), atomic SQLite `AUTOINCREMENT` task IDs (`POST /tasks` + `db.add_task`), delete from `TasksPage.jsx` & Calendar trash drop, 500-char notes, and 30-day completion history (`GET /tasks/history` + `HistoryPage.jsx`).
- **7-Day Availability & Busy Blocks (Backend & UI):** Availability merging/deduplication, weekly bulk availability (`POST /availability/weekly`), window deletion (`AvailabilityPage.jsx`), single & recurring busy rules (`POST /time-blocks/weekly`, `recurring_rule_id` mapping fixed in `AvailabilityPage.jsx` & `CalendarPage.jsx`) with per-date exceptions (`DELETE /time-blocks/block`).
- **Calendar Grid, Move Modal & Drag-and-Drop:** 7-day time grid (`CalendarPage.jsx`), 15-min drag-and-drop rescheduling (`POST /tasks/{id}/reschedule`), accessible Move modal with explicit reschedule parameters (`App.jsx:851-868`), manual placement persistence, and sidebar trash-drop task deletion.
- **Readiness, Feedback & Insights:** `calculate_readiness` (0–100 heuristic), `GET /productivity-insights`, `GET /ml-status`, LOOCV `GET /ml/evaluation`, corrected `TodayPage.jsx`, `ReadinessPage.jsx`, `InsightsPage.jsx`, and `FeedbackPage.jsx` (`<option>` text & boolean `on_time`) bindings (ML status endpoints still pending in `api.js`).

## Known Defects (Verified)
1. **`InsightsPage.jsx` Hardcoded ML Status:** `L228–231` still infers ML training status from `totalFeedbackCount >= 5` because `api.js` does not yet expose `/ml-status` or `/ml/evaluation` (pending).
2. **Minor UI / Console Friction:** On `45m`/`60m` calendar task blocks, the `"Move…"` button can slightly overflow the bottom card edge; signing out from registration leaves `authMode` on `"Create an Account"` instead of `"Sign in"`; Feedback page logged `Uncaught IndexSizeError: Failed to execute 'setEnd' on 'Range'` in console.

## Missing / Incomplete Features
- **Scheduler Gaps:** No time-of-day circadian slot matching (`circadian_energy()` only uses `datetime.now().hour`), no proactive breaks between back-to-back auto tasks, no buffer time, no multi-day deadline feasibility check for Days 2–7, no past-time filtering on today, no auto-task reflow on manual drop, no context-switching penalties, and no recurring tasks.
- **UI & Settings Gaps:** No dedicated Settings page (only `end_of_day` on `AvailabilityPage`), no wearable UI (`/wearable-data` is stub-only), `POST /availability/weekly/preview` and `GET /readiness/history` unused in UI, `README.md` outdated.
- **Test Gaps:** Zero React component, DOM, or E2E tests.

## Baseline & Verification Results
- **M04.1 Calendar Stabilization (`oxlint` + `vite build` + live browser `http://127.0.0.1:8000/`, isolated temp DB, `caluser1`):**
  - `oxlint`: **0 warnings, 0 errors** (19 files, 104 rules); `vite build`: **Passed** (156ms).
  - Grid Layout & Task Names: **PASS** — All 7 `.calendar-day-track` columns measure `112.14px–112.15px` width aligned directly beneath `.calendar-day-header`; `"Cal Task One"`, `"Cal Task Two"`, and `"Busy 12:00–13:00"` render visibly.
  - Move Modal: **PASS** — Rescheduled `"Cal Task One"` to `2026-12-07 10:00` (`HTTP 200`, `"Manual"` badge).
  - Drag-and-Drop: **PASS** — Dragged `"Cal Task Two"` to `2026-12-04 14:00` (`POST /tasks/2/reschedule` `HTTP 200`, `"Manual"` badge, zero console errors).
- **P0 Checkpoint Frontend Suite (`node --test`):** **86 passed, 0 failed** (153ms, mocked `fetch`/`sessionStorage`).
- **P0 Checkpoint Live Browser Smoke (`smokeuser1`):** Register/Login/Logout, Task CRUD+Delete, Availability Create+Delete, Recurring Busy Rules (`This Day` & `Series`), Readiness (`84/100`), Today, Insights, and Feedback (`On Time`) all **PASS**.
- **M06 Full Backend Suite (`.\venv\Scripts\pytest.exe -q`, not re-run in M04.1):** **154 passed, 0 failed** (38.20s).

## Prioritized Milestones
- **M01–M06 & M04.1 (Completed — P0):** Fixed deletion (`TasksPage.jsx`, `AvailabilityPage.jsx`), auth refresh (`App.jsx`), page bindings (`TodayPage`, `ReadinessPage`, `InsightsPage`, `CalendarPage` Move modal, `FeedbackPage`), `test_api.py` isolation, atomic task IDs (`154/154` backend tests), and `.calendar-grid` CSS row placement (`index.css`).
- **M07 (Next — P0/P1):** Wire `/ml-status` + `/ml/evaluation` into `api.js` & `InsightsPage.jsx`, then begin core scheduling upgrades (slot-hour circadian matching, proactive breaks/buffers, Days 2–7 deadline feasibility, reflow on drop, recurring tasks, context-switching).
- **M08 (P2–P3):** Dedicated Settings/weekly summary UI, dead-code cleanup, React UI/E2E tests, and updated `README.md`.

## Next Task
**M07 — Wire ML status endpoints and begin P1 scheduling upgrades:**
1. Add `/ml-status` and `/ml/evaluation` client methods in `frontend/src/services/api.js` and bind `InsightsPage.jsx` to them.
2. Address P1 scheduling gaps in `backend/services/scheduler.py` (circadian slot matching, proactive breaks/buffers, Days 2–7 deadline capacity checks).
