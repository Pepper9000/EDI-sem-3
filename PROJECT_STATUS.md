# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** M00–M09.3 implementation is complete, including recurring task series with bounded, occurrence-specific scheduling. M08.1 browser verification confirmed the calendar, deadline warnings, Insights ML states, and 375px layout. M09.3 browser verification covered recurring task creation, editing, completion, deletion, and preservation of completed history. History filtering now uses local dates for timezone-aware completion timestamps; scheduler tests use a consistent fixed local date and clock. The full backend suite passes.

---

## Completed Milestones
- **M00–M06 & M04.1 (P0 Foundation & Stabilization):**
  - **Auth & Multi-Tenancy:** Argon2id password hashing (`pwdlib`), JWT access + refresh tokens with transparent 401 refresh (`frontend/src/services/api.js`), server-side `token_version` logout revocation, `slowapi` rate limiting, tenant-scoped SQLite WAL schema & migrations (`backend/services/db.py`), legacy owner bootstrap CLI (`backend/cli/bootstrap_owner.py`).
  - **Task CRUD, Notes & History:** Create/list/edit (`PUT /tasks/{id}` with HTTP 409 manual-placement conflict validation), completion toggle (`PATCH /tasks/{id}/completion`), atomic SQLite `AUTOINCREMENT` task IDs, delete from `TasksPage.jsx` & Calendar trash drop, 500-char notes, 30-day completion history (`GET /tasks/history` + `HistoryPage.jsx`).
  - **7-Day Availability & Busy Blocks:** Availability merging/deduplication, weekly bulk availability (`POST /availability/weekly`), single & recurring busy rules (`POST /time-blocks/weekly`) with per-date exceptions (`DELETE /time-blocks/block`).
  - **Calendar Grid, Move Modal & Drag-and-Drop:** 7-day grid (`CalendarPage.jsx`), 15-min drag-and-drop (`POST /tasks/{id}/reschedule`), Move modal, manual placement persistence, trash-drop deletion.
  - **Readiness, Feedback & Today:** `calculate_readiness` (0–100 heuristic), `GET /productivity-insights`, `TodayPage.jsx`, `ReadinessPage.jsx`, `FeedbackPage.jsx`.
- **M07 (P0/P1 — Deadline-Aware Scheduling, Warnings UI & ML Status Integration):**
  - **M07.1 (Multi-Day Deadline-Aware Scheduler — `backend/services/scheduler.py`):**
    - Computes Days 1–7 free contiguous chunks (`initial_chunks_by_date`) after manual placements, availability windows, busy blocks, and `end_of_day` cutoff.
    - Runs individual and cumulative Earliest-Deadline-First (EDF) feasibility checks (`_is_edf_set_feasible`) and computes `deadline_slack_minutes` for in-horizon deadline tasks.
    - Protects feasible deadline slots (`protected_tasks`) against starvation by undated or later-deadline tasks while preserving `importance`, `energy_fit`, ML probability, and weekday preference whenever slack permits.
    - Enforces chronological multi-day session numbering (`Part 1 .. Part N`) when weekend slots are also required (fixing weekend-to-weekday session ordering).
  - **M07.2 (Warning Semantics & Frontend Integration):**
    - Replaced binary-search chunk trimming with a monotonic-safe upper-bounded downward scan (avoiding `MIN_SESSION_DURATION = 30` non-monotonicity bugs).
    - Corrected `deadline_status` semantics: `missed` (past deadline with outstanding work), `at_risk` (today/future in-horizon deadline with insufficient scheduled capacity), `tight` (`0 <= slack <= 15m`, fully scheduled), `on_track` (`slack > 15m` or fully scheduled within 7 days for post-horizon deadlines), `unknown` (unscheduled/partial for `deadline > horizon_end`), `none` (no deadline).
    - Deduplicated `deadline_warnings` per task (`seen_warning_keys`) and integrated restrained status/slack/warning displays into `App.jsx`, `TodayPage.jsx`, `CalendarPage.jsx`, `index.css`, and `frontend/src/utils/deadlineWarnings.js` with graceful fallback for legacy payloads.
  - **M07.3 (ML Endpoint Integration):**
    - Wired `GET /ml-status` and `GET /ml/evaluation` into `frontend/src/services/api.js`, `App.jsx` (single fetch per `refreshDashboard`, zero polling), `frontend/src/utils/mlInsights.js`, and `InsightsPage.jsx`.
    - Replaced hardcoded `totalFeedbackCount >= 5` and inaccurate feature text with exact contract states (`trained`, `untrained`, `insufficient_data`, `unavailable`, `error`) and honest LOOCV metrics (`model_brier_score`, `baseline_brier_score`, `model_accuracy`, `model_balanced_accuracy`, `limitations`) without fabricating metrics when absent or failing.
- **M08.1 (UI Stabilization & Browser Verification):**
  - Fixed Calendar Move-button overflow on 45m/60m cards, reset auth mode to sign-in after logout, and corrected the 375px mobile overflow/layout issue; added targeted frontend regressions.
  - One focused browser session verified Today and Calendar deadline warnings, Insights ML status/evaluation, Calendar alignment, 375px mobile layout, and logout behavior. Feedback navigation, selection, submission, and history flows did not reproduce the reported `IndexSizeError`; no speculative Feedback change was made.
- **M08.2 (Same-Day Elapsed-Time Guard):**
  - Automatic scheduling and today capacity now begin at local current time rounded upward to the next 15-minute boundary. The same clipped chunks drive deadline feasibility/slack and allocation; future dates are unchanged.
  - Existing manual placements (including earlier same-day placements) and completed tasks remain preserved. A private local-clock seam supports deterministic tests.
- **M08.3 (Circadian Slot Matching):**
  - Reuses the existing fixed circadian energy profile and energy-fit score to prefer compatible start hours for tasks that fit within one available contiguous interval.
  - Circadian ranking is a soft, deterministic preference. Deadline-protection checks apply to preferred placements; if no preferred full placement is safe or circadian data is unavailable, the existing chronological allocator remains the fallback. Split-session numbering remains chronological.
- **M09.1 (Proactive Break and Buffer Reservation):**
  - Adds internal defaults of 90 minutes of continuous work followed by a 15-minute recovery period; no existing break configuration was available.
  - Reserves recovery intervals before EDF feasibility checks and automatic allocation, so deadline feasibility, slack, and reported available capacity use the same reduced work chunks.
  - Existing availability gaps of at least 15 minutes count as recovery. Manual placements remain fixed and are included when reserving surrounding recovery capacity; completed/historical sessions are not moved or deleted.
  - Emits the existing break response format only when scheduled work occurs on both sides of a reserved recovery interval. Existing idle-gap breaks are preserved, and unused trailing reservations do not become schedule events.
  - Keeps task splits at or above the 30-minute minimum where a split is required and numbers split sessions chronologically.
- **M09.2 (Automatic Task Reflow After Manual Calendar Placement):**
  - Manual placements continue to be validated against availability, busy blocks, deadlines, the seven-day horizon, the end-of-day cutoff, and other valid manual placements; overlap with generated automatic sessions is now allowed.
  - The existing deterministic scheduler treats every valid manual placement as fixed, recomputes automatic segments from the remaining availability, and retains existing deadline, weekday, energy-fit, elapsed-time, minimum-session, and M09.1 recovery rules.
  - Automatic work may split and move across days. Any remaining work is kept in the existing unscheduled response and deadline warning, with exact scheduled and shortfall durations.
  - Unaffected automatic slots remain stable when the existing scheduling priorities and remaining capacity still select those slots. Automatic schedules remain generated from current state rather than persisted separately.
  - Validation completes before the manual placement is written; rejected moves preserve stored and in-memory placements.
- **M09.3 (Recurring Tasks):**
  - Supports daily, weekly (selected weekdays), and custom day/week intervals, with never, inclusive end-date, or maximum-occurrence limits. Weekdays use Monday=0 through Sunday=6.
  - The first occurrence is today, or the first selected weekday on or after today. A supplied deadline applies to that first occurrence; subsequent occurrences are due on their scheduled local dates. Editing a future series restarts the revised rule from the current local date; completed history is not rewritten.
  - Persists recurrence rules in `recurrence_series` and occurrence identity/status on `tasks`. Stable UUID5 occurrence IDs plus unique series/date and occurrence-ID indexes make generation idempotent. Only the seven-day planning horizon is materialized; infinite series are never expanded beyond it.
  - Occurrences use the existing scheduler independently, including deadlines, energy matching, availability, busy blocks, splitting, recovery reservations, manual placement/reflow, and accurate unscheduled durations. Occurrences are constrained to their own dates; missed incomplete occurrences are tombstoned as skipped and never become backlog.
  - Individual occurrences can be edited, completed, or deleted. Series editing/deletion affects incomplete occurrences from today onward, while completed rows remain in history. Skipped and deleted rows are retained as tombstones so refreshes and restarts do not regenerate them.
  - Adds optional Repeat controls to task creation and editing, subtle indicators in Tasks, Calendar, and History, and scope prompts for editing/deleting one occurrence versus the future series. Completed occurrences remain protected while still allowing future-series deletion.
  - Adds recurrence regression coverage for intervals, weekdays, end conditions, calendar boundaries, horizon/idempotency, deadlines, occurrence lifecycle, manual placement/recovery, and insufficient capacity.

---

## Architecture & Important File Locations
- **Backend Entry & Routers:** `backend/main.py`, `backend/routes/{auth,availability,energy,feedback,readiness,settings,tasks}.py`
- **Schemas & Persistence:** `backend/models/schemas.py`, `backend/services/db.py`, `backend/services/recurrence.py` (SQLite WAL, `data/dayplan.db` default, override via `DAYPLAN_DB_PATH`)
- **State, Readiness, Insights & Scheduling:** `backend/services/state.py`, `backend/services/readiness.py`, `backend/services/insights.py`, `backend/services/scheduler.py`
- **ML Pipeline & Evaluation:** `backend/ml/personalization.py` (`StandardScaler -> LogisticRegression` on `[energy, difficulty, duration]`; LOOCV gated at `>= 10` records and `>= 2` per class)
- **Backend Tests:** `backend/test_api.py`, `backend/tests/test_concurrent_task_ids.py`, `backend/tests/test_history_and_notes.py`, `backend/tests/test_pass1_fixes.py`, `backend/tests/test_deadline_scheduling.py`
- **Frontend Entry & API Client:** `frontend/src/App.jsx`, `frontend/src/services/api.js`, `frontend/src/services/insights.js`
- **Frontend Utilities & Pages:** `frontend/src/utils/{helpers,deadlineWarnings,mlInsights}.js`, `frontend/src/components/{RecurrenceFields.jsx,pages/{TodayPage,CalendarPage,TasksPage,AvailabilityPage,ReadinessPage,InsightsPage,FeedbackPage,HistoryPage,HelpPage}.jsx}`, `frontend/src/index.css`
- **Frontend Tests:** `frontend/src/services/api.test.js`, `frontend/src/utils/deadlineWarnings.test.js`, `frontend/src/utils/mlInsights.test.js`

---

## Key API Contracts
- **Auth:** `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`
- **Tasks & Scheduling:** `GET/POST/DELETE /tasks`, `GET /tasks/history`, `PUT /tasks/{task_id}`, `PUT/DELETE /tasks/{task_id}/series`, `PATCH /tasks/{task_id}/completion`, `DELETE /tasks/{task_id}`, `POST /tasks/{task_id}/reschedule`, `GET /schedule`
  - Recurring tasks expose additive `series_id`, `occurrence_id`, `occurrence_date`, recurrence settings, and occurrence deadline metadata. One-off tasks continue to work with null recurrence metadata.
  - `/schedule` returns `days` (7 consecutive days), `schedule` (target day entries), `weekly_overview`, `unscheduled_tasks`, `deadline_warnings`, `horizon_start`, `horizon_end`, plus readiness/energy summary fields.
  - Task and unscheduled entries include `deadline_status` (`missed | at_risk | tight | on_track | unknown | none`) and `deadline_slack_minutes` (`int | null`).
- **Availability, Busy & Settings:** `GET/POST/DELETE /availability`, `DELETE /availability/window`, `POST /availability/weekly`, `POST /availability/weekly/preview`, `GET/POST/DELETE /time-blocks`, `DELETE /time-blocks/block`, `GET/POST /time-blocks/weekly`, `GET /time-blocks/recurring`, `DELETE /time-blocks/weekly/{rule_id}`, `DELETE /time-blocks/recurring/{rule_id}`, `GET /time-blocks/exceptions`, `GET/PUT /settings`
- **Biological State & Feedback/ML:** `GET/POST /energy`, `GET/POST /wearable-data`, `GET /biological-state`, `GET/POST /readiness`, `GET /readiness/history`, `GET/POST/DELETE /feedback`, `GET /ml-status`, `GET /ml/evaluation`, `GET /productivity-insights`, `GET /feedback/insights`

---

## Startup, Build & Verification Commands
```powershell
# Backend tests (full isolated suite)
cd "C:\EDI sem 3\backend"
.\venv\Scripts\pytest.exe -q

# Frontend unit & contract tests
cd "C:\EDI sem 3\frontend"
node --test

# Frontend lint & production build
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\oxlint.cmd
.\node_modules\.bin\vite.cmd build

# Separate dev servers
cd "C:\EDI sem 3\backend"
.\venv\Scripts\uvicorn.exe main:app --reload --host 127.0.0.1 --port 8000
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\vite.cmd
```

### Final Verification Counts (M09.3 Checkpoint)
- **Backend (`pytest -q`):** **186 passed, 0 failed** (3 existing `slowapi` deprecation warnings; M09.1).
- **Frontend (`node --test`):** **97 passed, 0 failed** (M08.1).
- **Linter (`oxlint`):** **0 warnings, 0 errors** (23 files, 104 rules).
- **Production Build (`vite build`):** **Passed** (M08.1).
- **M08.1 Browser Verification:** One focused session completed; no browser/page errors in exercised flows. The Feedback `IndexSizeError` remains unreproduced and unresolved.
- **M08.2 Targeted Tests:** `tests/test_deadline_scheduling.py` **19 passed**; `test_api.py` and `tests/test_pass1_fixes.py` **146 passed**.
- **M08.3 Targeted Tests:** `tests/test_deadline_scheduling.py` **24 passed**.
- **M08.3 Targeted + Manual-Placement Regression Tests:** **26 passed**.
- **Date/Clock Fixture Root Cause:** `test_api.py` used the real calendar date in API fixtures while scheduler time was separately frozen. On Sundays, existing weekday preference correctly chose a weekday before weekend capacity, contradicting Saturday-dependent expectations. The fixture now freezes test, scheduler, availability, readiness, and state dates/clocks consistently to Saturday 2026-12-05 at 08:00 local; production scheduling behavior is unchanged.
- **History Timezone Root Cause:** UTC completion timestamps were compared by their raw UTC date to a local-date cutoff, excluding a completion at the inclusive boundary near local midnight. Aware timestamps are now converted to local dates before filtering; naive timestamps retain their prior handling.
- **History Boundary Tests:** `test_history_30_day_boundary_and_sorting` and the deterministic UTC/local-boundary regression both pass.
- **Affected Scheduler/History Tests:** **13 passed**.
- **M09.1 Targeted Scheduler/API Tests:** **40 passed**; includes recovery thresholds, natural gaps, split sessions, deadline feasibility, manual placements, capacity reporting, and minimum session behavior.
- **M09.1 Full Backend Suite:** **186 passed, 0 failed**.
- **M09.1 Diff Check:** `git diff --check` passed.
- **M09.2 Focused Scheduler Tests:** `tests/test_deadline_scheduling.py` **37 passed, 0 failed**.
- **M09.2 Full Backend Suite:** **192 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **M09.2 Frontend Tests:** **97 passed, 0 failed**.
- **M09.2 Frontend Lint:** **0 warnings, 0 errors**.
- **M09.2 Frontend Production Build:** Passed.
- **M09.2 Diff Check:** `git diff --check` passed.
- **M09.3 Focused Recurrence Tests:** `tests/test_recurring_tasks.py` **18 passed, 0 failed**.
- **M09.3 Full Backend Suite:** **210 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **M09.3 Frontend Tests:** **98 passed, 0 failed**.
- **M09.3 Frontend Lint:** **0 warnings, 0 errors**.
- **M09.3 Production Build:** Passed.
- **M09.3 Browser Verification:** On an isolated local database, created a counted daily series, completed one occurrence, edited future occurrences, deleted an individual occurrence, and deleted future occurrences from active and completed occurrences. Also edited one active occurrence through the UI and confirmed the other six occurrences retained their original values. Completed history remained visible; the completed-occurrence dialog offered only future-series deletion.
- **M09.3 Diff Check:** `git diff --check` passed.

---

## Known Defects vs. Scheduler & Product Limitations

### Confirmed UI / Runtime Defect
1. **Feedback Page `IndexSizeError` (Unreproduced):** The reported `Range.setEnd` exception did not recur during one focused browser session covering Feedback navigation, task/answer selection, submission, and history rendering. The cause remains unconfirmed; no speculative source change was made.

### Known Scheduler Limitations (Design Scope, Not Defects)
1. **Fixed Manual Placements:** Manual tasks remain locked and are never split or moved. An existing manual placement longer than 90 minutes cannot be interrupted by an inserted recovery break; automatic capacity is reserved around manual intervals where possible.
2. **Greedy `protected_tasks` Admission:** Under overloaded in-horizon deadlines, `protected_tasks` admits tasks greedily in `-score` order rather than maximizing completed task count or total weighted value.
3. **No Global Optimization:** Uses score-ordered forward allocation with an EDF feasibility guard rather than an exact ILP/CP-SAT global solver.
4. **Fixed Circadian Profile:** Slot matching uses the existing fixed hourly profile and is not personalized from biological measurements or learned predictions.
5. **Occurrence exception scope:** A skipped or individually deleted occurrence is permanent; this milestone does not add a per-occurrence restore action or recurrence-specific exception editing.

### Remaining Product & Test Gaps
- Zero automated React DOM/Playwright/E2E component tests.
- Unused endpoints in UI: `/wearable-data`, `/availability/weekly/preview`, `/readiness/history`.
- `README.md` is outdated relative to M01–M07.

---

## Prioritized Roadmap & Recommended Next Milestone
1. **M10 (P2–P3 Polish & Testing):** Dedicated Settings/wearable UI, automated React component/E2E tests (Playwright or Vitest+RTL), dead-code cleanup (`backend/frontend/index.html` review), and `README.md` refresh.

### M08 Acceptance Criteria
- M08.1 browser verification covers deadline warnings, Insights ML states, Calendar alignment, logout, and 375px layout; the reported Feedback exception remains unreproduced.
- M08.2 auto-scheduling never uses elapsed same-day clock time; current local time is rounded up to 15 minutes. Manual placements and future-day scheduling remain unchanged.
- M08.3 prefers compatible hours from the existing deterministic circadian profile, without overriding deadlines or feasibility; unavailable data preserves chronological fallback.
- Full backend verification and `git diff --check` pass. The Feedback `IndexSizeError` remains unreproduced; the circadian profile remains a fixed heuristic rather than a personalized biological measurement. Frontend tests, lint, and build were verified for M08.1.
