# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** **M00–M07 completed** (including `M04.1` calendar stabilization and `M07.1–M07.4` deadline-aware scheduling, deadline warnings UI, ML endpoint integration, and Copilot handover). All automated backend (`167/167`) and frontend (`94/94`) tests, `oxlint` (`0` warnings / `0` errors), and `vite build` pass. Live browser verification for M07 was unavailable in this environment due to browser-agent host DNS failure (`daily-cloudcode-pa.googleapis.com: no such host`) and remains the first verification item in M08.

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

---

## Architecture & Important File Locations
- **Backend Entry & Routers:** `backend/main.py`, `backend/routes/{auth,availability,energy,feedback,readiness,settings,tasks}.py`
- **Schemas & Persistence:** `backend/models/schemas.py`, `backend/services/db.py` (SQLite WAL, `data/dayplan.db` default, override via `DAYPLAN_DB_PATH`)
- **State, Readiness, Insights & Scheduling:** `backend/services/state.py`, `backend/services/readiness.py`, `backend/services/insights.py`, `backend/services/scheduler.py`
- **ML Pipeline & Evaluation:** `backend/ml/personalization.py` (`StandardScaler -> LogisticRegression` on `[energy, difficulty, duration]`; LOOCV gated at `>= 10` records and `>= 2` per class)
- **Backend Tests:** `backend/test_api.py`, `backend/tests/test_concurrent_task_ids.py`, `backend/tests/test_history_and_notes.py`, `backend/tests/test_pass1_fixes.py`, `backend/tests/test_deadline_scheduling.py`
- **Frontend Entry & API Client:** `frontend/src/App.jsx`, `frontend/src/services/api.js`, `frontend/src/services/insights.js`
- **Frontend Utilities & Pages:** `frontend/src/utils/{helpers,deadlineWarnings,mlInsights}.js`, `frontend/src/components/pages/{TodayPage,CalendarPage,TasksPage,AvailabilityPage,ReadinessPage,InsightsPage,FeedbackPage,HistoryPage,HelpPage}.jsx`, `frontend/src/index.css`
- **Frontend Tests:** `frontend/src/services/api.test.js`, `frontend/src/utils/deadlineWarnings.test.js`, `frontend/src/utils/mlInsights.test.js`

---

## Key API Contracts
- **Auth:** `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`
- **Tasks & Scheduling:** `GET/POST/DELETE /tasks`, `GET /tasks/history`, `PUT /tasks/{task_id}`, `PATCH /tasks/{task_id}/completion`, `DELETE /tasks/{task_id}`, `POST /tasks/{task_id}/reschedule`, `GET /schedule`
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

### Final Verification Counts (M07 Checkpoint)
- **Backend (`pytest -q`):** **167 passed, 0 failed** (3 existing `slowapi` deprecation warnings, `33.41s`).
- **Frontend (`node --test`):** **94 passed, 0 failed** (`157.52ms`, mocked `fetch`/`sessionStorage` + source contracts).
- **Linter (`oxlint`):** **0 warnings, 0 errors** (23 files, 104 rules).
- **Production Build (`vite build`):** **Passed** (`166ms`, 33 modules).
- **Live Browser Verification:** Not executed for M07 (`browser` subagent failed to start due to external host DNS outage: `lookup daily-cloudcode-pa.googleapis.com: no such host`). Visual layout and runtime DOM interaction for M07 UI additions remain unverified in a live browser.

---

## Known Defects vs. Scheduler & Product Limitations

### Confirmed UI / Runtime Defects (Unresolved from M04.1)
1. **`45m`/`60m` Calendar Card Overflow:** On shorter calendar task blocks (`45m`/`60m`), the `"Move…"` button can slightly overflow the bottom card edge.
2. **Auth Mode Reset After Logout:** Signing out after registering leaves `authMode` on `"Create an Account"` instead of `"Sign in"`.
3. **Feedback Page Console Error:** `FeedbackPage` previously logged `Uncaught IndexSizeError: Failed to execute 'setEnd' on 'Range'` in the browser console.
4. **M07 Browser Smoke Pending:** Live browser verification of M07 deadline warnings, task detail metadata, mobile `375px` layout, and `InsightsPage` ML panels could not run in M07.4.

### Known Scheduler Limitations (Design Scope, Not Defects)
1. **Elapsed Clock Times Today:** Today's scheduler does not filter out already-elapsed clock times on `date.today()`.
2. **No Proactive Break Reservation:** Breaks are inserted post-hoc only when a `>= 30m` gap already exists between placed tasks; back-to-back auto tasks do not reserve buffer/break time.
3. **Greedy `protected_tasks` Admission:** Under overloaded in-horizon deadlines, `protected_tasks` admits tasks greedily in `-score` order rather than maximizing completed task count or total weighted value.
4. **No Global Optimization:** Uses score-ordered forward allocation with an EDF feasibility guard rather than an exact ILP/CP-SAT global solver.
5. **No Circadian Slot Matching:** `UserState.circadian_energy()` uses `datetime.now().hour` instead of scoring candidate slot start hours against circadian curves.
6. **No Auto-Task Reflow on Manual Drop:** Manual placements lock a slot and reject overlaps via 400/409 rather than reflowing displaced auto tasks around the manual block.
7. **No Recurring Tasks:** Only recurring busy rules are supported; tasks themselves do not recur.

### Remaining Product & Test Gaps
- Zero automated React DOM/Playwright/E2E component tests.
- Unused endpoints in UI: `/wearable-data`, `/availability/weekly/preview`, `/readiness/history`.
- `README.md` is outdated relative to M01–M07.

---

## Prioritized Roadmap & Recommended Next Milestone
1. **M08 (Recommended Next — Live M07 Browser Smoke + P1 Same-Day & Circadian Scheduling):**
   - Run live browser smoke verification on `CalendarPage`, `TodayPage`, `InsightsPage` (ML status + LOOCV), and mobile (`375px`) layout, and fix the 3 confirmed minor UI defects (`Move…` overflow, `authMode` reset on logout, Feedback `Range` error).
   - Implement P1 scheduler upgrades: same-day elapsed-time filtering (`today` slots `>= current_time` rounded to 15m) and slot-hour circadian matching (`circadian_energy_for_hour(hour)`).
2. **M09 (P1 Scheduling Extensions):** Proactive break/buffer reservation between long continuous work blocks, auto-task reflow on manual drop, and recurring tasks.
3. **M10 (P2–P3 Polish & Testing):** Dedicated Settings/wearable UI, React component/E2E tests (Playwright or Vitest+RTL), dead-code cleanup (`backend/frontend/index.html` review), and `README.md` refresh.

### M08 Acceptance Criteria
- Live browser run confirms M07 `TodayPage`, `CalendarPage`, `InsightsPage` ML states, and `375px` mobile layout render cleanly with zero console errors; the 3 confirmed M04.1 minor UI defects are resolved.
- Auto-scheduler never places new tasks into elapsed clock times on `date.today()` (with explicit test clock seam so tests stay deterministic).
- Hard tasks (`difficulty >= 4`) prefer high-circadian-energy slot hours over low-energy evening hours when slack and deadlines allow, without violating any existing deadline/EDF invariants.
- Full `pytest`, `node --test`, `oxlint`, and `vite build` pass cleanly.
