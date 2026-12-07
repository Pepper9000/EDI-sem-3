# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** M00–M11.4 implementation is complete and verified for final academic demonstration. All planned backend, Node unit, Vitest component, and Playwright E2E suites pass across isolated temporary databases, `README.md` is refreshed against actual implementation, and `data/dayplan.db` remains untouched.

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
- **M10.1 (Dedicated Settings & Theme Consistency):**
  - Fixed the dark-mode top bar: `.page-header` used a hard-coded translucent light background (`rgba(247, 243, 235, 0.92)`). It now blends the active `--bg` theme token with transparency, retaining the original light appearance. Header text, icons, borders, and hover states were checked in both themes.
  - Added a compact Settings page with Light/Dark/System appearance, existing planning cutoff, continuous-work and recovery durations, account/sign-out controls, and an accurate “no external integrations configured” state. The duplicate sidebar theme control was removed; the header quick toggle remains.
  - Added validated, persistent per-user recovery settings using the existing SQLite settings table: 90-minute continuous-work and 15-minute recovery defaults; accepted ranges are 30–240 and 5–60 minutes. Existing users retain the former defaults. No schema migration or dependency was needed.
  - Scheduler capacity, deadline feasibility, recovery reservations, manual placements, and automatic reflow now use the requesting user’s recovery preferences. Updating settings persists the values and refreshes the schedule.
  - Theme choice persists in `localStorage`; System follows `prefers-color-scheme`. Existing cutoff-only API requests and the legacy string form of the frontend settings update remain supported.
  - Added backend regressions for defaults, persistence, isolation, validation, custom recovery feasibility, and manual placement/reflow; added frontend API and theme utility tests.
- **M10.2 (Manual Wearable Snapshot Integration + UI Stabilization):**
  - Added `DELETE /wearable-data` (`backend/routes/energy.py`) and `db.delete_setting` (`backend/services/db.py`), plus additive `has_wearable_snapshot` on `GET /biological-state`, completing the per-user `POST`/`GET`/`DELETE` persistence and validation lifecycle.
  - Replaced the Settings Integrations placeholder (`SettingsPage.jsx`) with a **Manual Wearable Snapshot** form (`No snapshot` / `Snapshot saved` labels, 5 validated metrics, sample-value loader, save/update, and clear actions) explicitly stating that wearable energy is a heuristic estimate, not a clinically validated measurement, and that no hardware or Health Connect sync is connected.
  - Added a **Biological Energy Breakdown** panel to `ReadinessPage.jsx` showing manual, circadian, heuristic wearable, and effective energy, updating the trust banner copy and linking directly to Settings. Saving or clearing a snapshot refreshes biological state and `/schedule` immediately, and logout clears wearable state from memory.
  - Fixed 375px mobile horizontal overflow on Tasks and Readiness (`index.css`: `minmax(0, 1fr)` responsive grid tracks, `min-width: 0` on columns/inputs/sliders, stacked `.two-fields`, wrapping task rows, and mobile-safe energy/breakdown/circadian grids).
  - Fixed dark-theme contrast on `.trust-banner`, `.meta-chip`, `.unified-add-time-panel`, `.insights-caution-box`, and `.calendar-day-track.track-today`, plus `system` theme pre-paint resolution in `frontend/index.html`.
  - Added `backend/tests/test_wearable_integration.py`, `frontend/src/utils/wearable.js`, `frontend/src/utils/wearable.test.js`, and wearable API/wiring tests in `frontend/src/services/api.test.js`.
- **M11.1 (Testing Infrastructure & Foundational Component Tests):**
  - Added `vitest`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom`, and `jsdom` devDependencies in `frontend/package.json` with `frontend/vitest.config.js` (`jsdom`, `include: ['src/**/*.test.jsx']`) and `frontend/src/vitestSetup.js` (DOM cleanup, `matchMedia`/storage polyfills, and default `fetch` rejection to prevent backend contact).
  - Separated Node test discovery (`test:unit` / `node --test` over `*.test.js` without shell globs) from Vitest (`test:components` / `vitest run` over `*.test.jsx`), and added combined `npm test`.
  - Added 14 real DOM component tests across 6 files: `Header.test.jsx` (3), `Sidebar.test.jsx` (2), `RecurrenceFields.test.jsx` (2), `TasksPage.test.jsx` (3), `ReadinessPage.test.jsx` (2), and `SettingsPage.test.jsx` (2).
- **M11.2 (Critical Workflow End-to-End Testing):**
  - Added `@playwright/test` (`1.65.0`, reusing cached Chromium binaries), `frontend/playwright.config.js`, `frontend/e2e/global-setup.js`, `frontend/e2e/helpers/testEnv.js`, and `test:e2e` / `test:all` scripts in `frontend/package.json` (plus Playwright artifact entries in `frontend/.gitignore`).
  - Configured strict per-run database and auth isolation: each E2E run provisions a unique temporary directory under `os.tmpdir()` (`DAYPLAN_DB_PATH` and generated `DAYPLAN_JWT_SECRET`), verifies Python backend resolution against `db.get_default_db_path()`, `state.get_active_db_path()`, and `auth.get_jwt_secret()` before starting dedicated test servers (`127.0.0.1:18001` / `127.0.0.1:14173`, `reuseExistingServer: false`, loopback `NO_PROXY`), and cleans up temporary files on exit without touching `data/dayplan.db`.
  - Added 12 Playwright E2E tests across 4 workflow specs: `e2e/auth.spec.js` (4 tests covering password length validation, registration/login/logout, session reload persistence, invalid credentials, expired access token refresh, expired refresh sign-out, and two-context User A/User B isolation), `e2e/tasks-and-recurrence.spec.js` (2 tests covering task CRUD, 500-char notes persistence, completion/reopen/archive, daily count and weekly weekday recurrence, and cancel/single-occurrence/future-series edits & deletes), `e2e/availability-and-calendar.spec.js` (3 tests covering availability creation/deletion, recurring weekly busy blocks with single-date exception deletion, 7-day calendar grid, Move modal cutoff/busy validation, manual lock + automatic reflow, 15-minute drag-and-drop snapping, and drag-to-trash cancel/confirm deletion), and `e2e/readiness-and-settings.spec.js` (3 tests covering manual energy + sleep interval readiness scoring, full Manual Wearable Snapshot lifecycle with Readiness biological-energy breakdown reflection, scheduling preference persistence, light/dark/system theme switching, and logout state wipe).
  - Documented and fixed a genuine UI defect discovered during recurring series editing in a `1280×720` viewport: `.modal-overlay` and `.modal-card` (`frontend/src/index.css`) lacked vertical scroll containment, pushing the `Edit Task` modal footer (`Save series changes`) outside the viewport when `RecurrenceFields` was expanded (`overflow-y: auto` on `.modal-overlay` and `max-height: calc(100dvh - 40px); overflow-y: auto` on `.modal-card`).
- **M11.3 (Responsive, Theme & Accessibility Regression Testing):**
  - **Modal & Drawer Accessibility (`ModalDialog.jsx`, `Sidebar.jsx`, `Header.jsx`, `App.jsx`, `CalendarPage.jsx`):** Extracted reusable `ModalDialog` (`role="dialog"`, `aria-modal="true"`, `Escape`-to-close, initial focus move, `Tab`/`Shift+Tab` focus trapping, backdrop dismissal, and focus restoration to trigger elements) across all 4 modal dialogs (`Mark Busy Block`, `Recurrence Scope`, `Edit Task`, `Move Task`); updated the mobile navigation drawer (`Sidebar.jsx`) with conditional `role="dialog"`, `aria-modal="true"`, `Escape` close, focus trap, focus restoration, `aria-expanded`/`aria-controls` on the Header trigger, and `visibility: hidden` + `height: 100dvh` when closed on `<900px` screens.
  - **Semantic & Keyboard Fixes (`TasksPage.jsx`, `CalendarPage.jsx`, `AvailabilityPage.jsx`, `ReadinessPage.jsx`, `HelpPage.jsx`):** Replaced the clickable `<div onClick>` Completed Archive header in `TasksPage.jsx` with a native `<button aria-expanded>` toggle; added `e.preventDefault()` on `Space`, nested-button event guards, `aria-label`s, and `:focus-visible` outlines on `.calendar-task-block` and `.unscheduled-card` (plus `textarea`); added `role="region"` (`Task details`), `aria-expanded` / `aria-pressed` states on Availability & Readiness toggles, and `aria-hidden="true"` on decorative chevrons/header SVGs.
  - **Responsive & Theme Contrast Fixes (`frontend/src/index.css`):** Resolved `1440×900` calendar horizontal clip (`727px` 7-column min-width vs `840px`), `375×812` mobile overflow on Header (`.header-right` wrap), Availability (`weekday-header-row`, `weekday-presets-row`, `busy-row-card` wrap), History empty actions, `panel-heading`, `focus-task-header`, `ml-status-row`, and `modal-actions`; added `color-scheme: light/dark`, dark-mode root tokens, dark `.calendar-hour-line`/`.horizon-bar-track`/`.sidebar-backdrop`/hover overrides, WCAG AA `--btn-primary-bg`/`--btn-secondary-bg`/`--accent-text`/`--muted` contrast improvements, and dark banner text `#F28B9B`.
  - **Regression Suites Added:** `frontend/e2e/responsive-and-theme.spec.js` (`4` E2E tests covering `1440×900` & `375×812` overflow across Auth + all 10 pages, light/dark/system pre-paint reload + contrast ratios, and keyboard/dialog `Escape`/trap/restoration), `frontend/src/components/ModalDialog.test.jsx` (`2` tests), `frontend/src/components/pages/CalendarPage.test.jsx` (`2` tests), and mobile drawer keyboard test in `frontend/src/components/Sidebar.test.jsx` (`+1` test).
- **M11.4 (Feedback Reliability, Test Isolation & Final Release Readiness):**
  - **Feedback Persistence, History Key Stability & Insights Sync:** Added optional `id` and `created_at` fields to `Feedback` (`backend/models/schemas.py`), additive `created_at` migration & UTC ISO timestamp recording in `backend/services/db.py`, returned persisted `Feedback` metadata from `POST/GET /feedback` (`backend/routes/feedback.py`), replaced unstable reversed-array index keys in `FeedbackPage.jsx` with deterministic ID/timestamp keys, and updated `handleFeedbackSubmit` in `App.jsx` to refresh `getMlStatus()` and `getMlEvaluation()` alongside `getFeedback()` and `getProductivityInsights()`.
  - **Clock Minute-Rollover Race Fix (`frontend/src/App.jsx`):** Stabilized `initialSleep` with a lazy `useState(() => getDefaultSleepInterval(pageDate))` initializer so system clock minute transitions (`XX:XX:00`) during renders no longer invalidate `clearSensitiveState` or re-trigger `initAuth()` / `loadDashboard()` and overwrite active drafts.
  - **Backend Test Isolation Hardening:** Updated `isolated_client` fixtures in `backend/tests/test_history_and_notes.py` and `backend/tests/test_pass1_fixes.py` to save/restore `state_module.active_db_path`, set isolated `DAYPLAN_JWT_SECRET`, clear `DAYPLAN_ENV`, reset `auth.reset_jwt_secret_cache()` and `limiter.reset()`, and added a backend persistence/migration regression test (`test_feedback_persists_id_and_created_at_and_migrates_legacy_table`).
  - **Feedback Tests & Documentation Refresh:** Added `frontend/src/components/pages/FeedbackPage.test.jsx` (`2` Vitest tests) and `frontend/e2e/feedback-and-insights.spec.js` (`1` Playwright E2E test covering validation, chips/rating/`actual_duration`/Enter submit, text selection across live rerenders, persisted timestamps, and Insights + ML sample counter updates); rewrote `README.md` with accurate architecture, env vars, DB initialization, CLI/startup commands (`.\venv\Scripts\python.exe -m uvicorn`), EDI mapping, limitations, and demo walkthrough.

---

## Architecture & Important File Locations
- **Backend Entry & Routers:** `backend/main.py`, `backend/routes/{auth,availability,energy,feedback,readiness,settings,tasks}.py`
- **Schemas & Persistence:** `backend/models/schemas.py`, `backend/services/db.py`, `backend/services/recurrence.py` (SQLite WAL, `data/dayplan.db` default, override via `DAYPLAN_DB_PATH`)
- **State, Readiness, Insights & Scheduling:** `backend/services/state.py`, `backend/services/readiness.py`, `backend/services/insights.py`, `backend/services/scheduler.py`
- **ML Pipeline & Evaluation:** `backend/ml/personalization.py` (`StandardScaler -> LogisticRegression` on `[energy, difficulty, duration]`; LOOCV gated at `>= 10` records and `>= 2` per class)
- **Backend Tests:** `backend/test_api.py`, `backend/tests/{test_concurrent_task_ids,test_deadline_scheduling,test_history_and_notes,test_pass1_fixes,test_recurring_tasks,test_user_settings,test_wearable_integration}.py`
- **Frontend Entry & API Client:** `frontend/src/App.jsx`, `frontend/src/services/api.js`, `frontend/src/services/insights.js`
- **Frontend Utilities & Pages:** `frontend/src/utils/{helpers,deadlineWarnings,mlInsights,theme,wearable}.js`, `frontend/src/components/{Header.jsx,ModalDialog.jsx,RecurrenceFields.jsx,Sidebar.jsx,pages/{TodayPage,CalendarPage,TasksPage,AvailabilityPage,ReadinessPage,InsightsPage,FeedbackPage,HistoryPage,HelpPage,SettingsPage}.jsx}`, `frontend/src/index.css`
- **Frontend Tests:** `frontend/src/services/api.test.js`, `frontend/src/utils/{deadlineWarnings,mlInsights,theme,wearable}.test.js`, `frontend/src/components/{Header,ModalDialog,Sidebar,RecurrenceFields}.test.jsx`, `frontend/src/components/pages/{CalendarPage,FeedbackPage,TasksPage,ReadinessPage,SettingsPage}.test.jsx`, and `frontend/e2e/{auth,tasks-and-recurrence,availability-and-calendar,feedback-and-insights,readiness-and-settings,responsive-and-theme}.spec.js`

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
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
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
- **M10.1 Focused Backend Tests:** `tests/test_user_settings.py` and `tests/test_deadline_scheduling.py`: **48 passed**.
- **M10.1 Full Backend Suite:** **221 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **M10.1 Frontend Tests:** **100 passed, 0 failed**.
- **M10.1 Frontend Lint:** **0 warnings, 0 errors**.
- **M10.1 Production Build:** Passed.
- **M10.1 Browser Verification:** On an isolated local database, checked the header’s computed background, title/icon colors, borders, and hover styling in both themes across all 10 tabs at desktop (1440px) and mobile (375px). Light mode retained its prior `0.92` translucent color; the header itself fit the mobile viewport. System preference reacted to simulated light/dark changes. The theme and changed scheduling settings (20:30 cutoff, 80-minute work interval, 12-minute recovery) persisted after refresh.
- **M10.1 Mobile Limitation:** At 375px, the Tasks content extends to 501px and Readiness content to 442px. Their page bodies overflow horizontally; the header and Settings page do not. This is outside the header/settings changes and was not redesigned in M10.1.
- **M10.1 Diff Check:** `git diff --check` passed.
- **M10.2 Focused Backend Tests:** `tests/test_wearable_integration.py`: **10 passed**.
- **M10.2 Full Backend Suite:** **231 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **M10.2 Frontend Tests:** **105 passed, 0 failed**.
- **M10.2 Frontend Lint:** **0 warnings, 0 errors** (29 files, 104 rules).
- **M10.2 Production Build:** Passed (37 modules).
- **M10.2 Browser Verification:** On an isolated temporary database (`http://127.0.0.1:8000/`), registered a user, saved sample wearable metrics in Settings (`No snapshot` → `Snapshot saved`), confirmed persistence across reload, verified Readiness Biological Energy Breakdown (`Manual`, `Circadian`, `Wearable (Heuristic)`, `Effective`), verified light/dark contrast across pages and `system` theme reload (`data-theme="dark"`), cleared the snapshot (`Snapshot saved` → `No snapshot` with fallback to manual energy), and confirmed zero horizontal overflow (`html` `width: 360px` with 15px scrollbar at `375×812`, `0` overflowing elements) on Tasks (with recurrence expanded), Settings, and Readiness.
- **M10.2 Diff Check:** `git diff --check` passed.
- **M11.1 Node Unit Tests (`node --test`):** **105 passed, 0 failed**.
- **M11.1 Vitest Component Tests (`npm run test:components`):** **6 files, 14 passed, 0 failed**.
- **M11.1 Combined Frontend Tests (`npm test`):** **119 passed, 0 failed** (`105` Node + `14` Vitest).
- **M11.1 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (37 files, 104 rules).
- **M11.1 Production Build (`vite build`):** Passed (37 modules).
- **M11.1 Full Backend Suite (`pytest -q`):** **231 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **M11.1 Diff Check:** `git diff --check` passed.
- **M11.2 Node Unit Tests (`npm run test:unit`):** **105 passed, 0 failed**.
- **M11.2 Vitest Component Tests (`npm run test:components`):** **6 files, 14 passed, 0 failed**.
- **M11.2 Playwright E2E Tests (`npm run test:e2e`):** **4 specs, 12 passed, 0 failed** (`chromium`).
- **M11.2 Combined Frontend Tests (`npm run test:all`):** **131 passed, 0 failed** (`105` Node + `14` Vitest + `12` Playwright).
- **M11.2 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (44 files, 104 rules).
- **M11.2 Production Build (`vite build`):** Passed (37 modules).
- **M11.2 Full Backend Suite (`pytest -q`):** **231 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **M11.2 Diff Check:** `git diff --check` passed.
- **M11.3 Node Unit Tests (`npm run test:unit`):** **105 passed, 0 failed**.
- **M11.3 Vitest Component Tests (`npm run test:components`):** **8 files, 19 passed, 0 failed**.
- **M11.3 Playwright E2E Tests (`npm run test:e2e`):** **5 specs, 16 passed, 0 failed** (`chromium`).
- **M11.3 Combined Frontend Tests (`npm run test:all`):** **140 passed, 0 failed** (`105` Node + `19` Vitest + `16` Playwright).
- **M11.3 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (48 files, 104 rules).
- **M11.3 Production Build (`vite build`):** Passed (38 modules).
- **M11.3 Full Backend Suite (`pytest -q`):** **231 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **M11.3 Diff Check:** `git diff --check` passed.
- **M11.4 Node Unit Tests (`npm run test:unit`):** **105 passed, 0 failed**.
- **M11.4 Vitest Component Tests (`npm run test:components`):** **9 files, 21 passed, 0 failed**.
- **M11.4 Playwright E2E Tests (`npm run test:e2e`):** **6 specs, 17 passed, 0 failed** (`chromium`).
- **M11.4 Combined Frontend Tests (`npm run test:all`):** **143 passed, 0 failed** (`105` Node + `21` Vitest + `17` Playwright).
- **M11.4 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (50 files, 104 rules).
- **M11.4 Production Build (`vite build`):** Passed (38 modules).
- **M11.4 Single-Process Startup Smoke Check:** `.\venv\Scripts\python.exe -m uvicorn main:app` served `GET /health` (`200 {"status":"ok"}`) and `GET /` (`200` compiled SPA HTML) against an isolated temp DB.
- **M11.4 Full Backend Suite (`pytest -q` & `pytest tests test_api.py -q`):** **232 passed, 0 failed** in both default and reversed orders (3 existing `slowapi` deprecation warnings).
- **M11.4 Diff Check:** `git diff --check` passed.

---

## Known Defects vs. Scheduler & Product Limitations

### Confirmed UI / Runtime Defect
1. **Feedback Page `IndexSizeError` (Unreproduced):** Neither code inspection (zero `Range.setEnd` / `setSelectionRange` calls in `frontend/src`) nor M08.1/M11.4 browser and text-selection rerender tests reproduced `IndexSizeError`. The root cause remains unconfirmed; no speculative workaround was introduced. Unstable history keys and missing `created_at` fields were resolved cleanly.

### Known Scheduler Limitations (Design Scope, Not Defects)
1. **Fixed Manual Placements:** Manual tasks remain locked and are never split or moved. An existing manual placement longer than 90 minutes cannot be interrupted by an inserted recovery break; automatic capacity is reserved around manual intervals where possible.
2. **Greedy `protected_tasks` Admission:** Under overloaded in-horizon deadlines, `protected_tasks` admits tasks greedily in `-score` order rather than maximizing completed task count or total weighted value.
3. **No Global Optimization:** Uses score-ordered forward allocation with an EDF feasibility guard rather than an exact ILP/CP-SAT global solver.
4. **Fixed Circadian Profile:** Slot matching uses the existing fixed hourly profile and is not personalized from biological measurements or learned predictions.
5. **Occurrence exception scope:** A skipped or individually deleted occurrence is permanent; this milestone does not add a per-occurrence restore action or recurrence-specific exception editing.

### Remaining Product & Test Gaps
- Dedicated component-level Vitest DOM suites remain absent for `App.jsx`, `TodayPage.jsx`, `AvailabilityPage.jsx`, `InsightsPage.jsx`, `HistoryPage.jsx`, and `HelpPage.jsx` (covered end-to-end by Playwright suites).
- Nested interactive button structure inside `.calendar-task-block` and `.unscheduled-card` (`CalendarPage.jsx`) stays wrapped for layout preservation (keyboard events guarded) and remains a future cleanup candidate.
- Unused `recharts` dependency in `frontend/package.json` and unused endpoints in UI (`/availability/weekly/preview`, `/readiness/history`).

---

## Prioritized Roadmap & Recommended Next Milestone
1. **M00–M11.4 Complete:** Ready for academic demonstration and release review. Future extensions (`docs/deep-research-specification/deep-research-report.md`): real wearable SDK synchronization, offline hyperparameter tuning, and refactoring nested calendar card buttons.

### M08 Acceptance Criteria
- M08.1 browser verification covers deadline warnings, Insights ML states, Calendar alignment, logout, and 375px layout; the reported Feedback exception remains unreproduced.
- M08.2 auto-scheduling never uses elapsed same-day clock time; current local time is rounded up to 15 minutes. Manual placements and future-day scheduling remain unchanged.
- M08.3 prefers compatible hours from the existing deterministic circadian profile, without overriding deadlines or feasibility; unavailable data preserves chronological fallback.
- Full backend verification and `git diff --check` pass. The Feedback `IndexSizeError` remains unreproduced; the circadian profile remains a fixed heuristic rather than a personalized biological measurement. Frontend tests, lint, and build were verified for M08.1.
