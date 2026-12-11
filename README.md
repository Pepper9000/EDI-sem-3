# DayPlan (Chronos)

> Adaptive, deadline- and readiness-aware seven-day personal task planner built with FastAPI, SQLite, scikit-learn, and React 19.

DayPlan helps users organize tasks across a strict seven-consecutive-day horizon while balancing hard waking-day bounds (`start_of_day` to `end_of_day`), busy blocks, fixed external commitments, deadlines, and recurring rules alongside soft Preferred Hours, smooth time-of-day & feedback-adapted preferences, recovery intervals, circadian slot alignment, self-reported readiness, and historical task outcome analytics.

---

## Architecture Overview

DayPlan runs as a multi-tenant local client–server web application:

- **Frontend:** React 19 (`^19.2.8`) + Vite (`^8.3.0`) + Tailwind CSS v4 (`^4.3.3`), linted with Oxlint (`^1.81.0`). State hydrates through a Bearer JWT REST client ([api.js](frontend/src/services/api.js)) with transparent refresh-token rotation stored in `sessionStorage`. (`recharts` is listed in `package.json` but currently unused in UI components.)
- **Backend:** Python `3.14.2`, FastAPI (`>=0.115.0`), Pydantic v2 (`>=2.10.0`), Uvicorn (`>=0.30.0`), `pwdlib[argon2]`, `PyJWT`, `slowapi`, and `scikit-learn` (`>=1.5.0`). Entry point: `backend/main.py` (`app = FastAPI(title="Chronos", version="1.0.0")`), which also serves the built SPA from `frontend/dist/` in single-process mode.
- **Persistence:** SQLite (`data/dayplan.db` by default, configurable via `DAYPLAN_DB_PATH`) in WAL mode with `PRAGMA foreign_keys = ON`. All domain records are scoped per user (`user_id` foreign keys) and automatically initialized/migrated by `backend/services/db.py`.

```text
EDI sem 3/
├── backend/
│   ├── main.py                      # FastAPI entry point, CORS, static SPA serving, /schedule
│   ├── cli/bootstrap_owner.py       # One-time CLI to claim legacy users.id = 1
│   ├── ml/personalization.py        # StandardScaler + LogisticRegression + LOOCV evaluation
│   ├── models/schemas.py            # Pydantic v2 request/response contracts
│   ├── routes/                      # auth, availability, energy, feedback, google_calendar, readiness, settings, tasks
│   ├── services/                    # auth, db, google_calendar_oauth, google_calendar_sync, insights, limiter, profile_pictures, readiness, recurrence, scheduler, state, time_preferences
│   ├── tests/                       # Isolated pytest feature/regression modules (11 files)
│   ├── .env.example                 # Template env vars for Google Calendar OAuth & token encryption
│   ├── test_api.py                  # Core API & scheduler pytest suite
│   ├── requirements.txt             # Production Python dependencies
│   └── requirements-dev.txt         # Dev/test dependencies (pytest, httpx)
├── frontend/
│   ├── index.html                   # Pre-paint theme & motion resolver + favicons
│   ├── src/
│   │   ├── App.jsx                  # Root auth, dashboard hydration, modals, routing
│   │   ├── components/              # Header, NavigationWheel, ModalDialog, RecurrenceFields, editorial/, pages/
│   │   ├── services/                # REST API client & client-side insights helper
│   │   ├── utils/                   # deadlineWarnings, helpers, mlInsights, navigation, profilePicture, theme, wearable
│   │   ├── styles/editorial.css     # Editorial V2/V3 design system, hover highlights, cursor aura & ambient motion
│   │   └── index.css                # Base light/dark tokens, responsive layout, calendar & modal styles
│   ├── e2e/                         # Isolated Playwright E2E specs (7 files) + global setup
│   ├── playwright.config.js         # Dedicated-port ephemeral DB Playwright runner
│   ├── vitest.config.js             # Vitest + jsdom React Testing Library config
│   └── package.json                 # Node scripts & frontend dependencies
├── data/                            # Local runtime SQLite DB & .jwt_secret (not committed)
├── docs/deep-research-specification/ # Theoretical Chronos research specification
├── AGENTS.md                        # Repository engineering guidelines
└── PROJECT_STATUS.md                # Milestone ledger & verified test results
```

---

## Implemented Features

1. **Multi-User Authentication, Tenant Isolation, Profile Pictures & Google Calendar / Google Tasks Read-Only Sync**
   - Registration, login, and logout (`POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `GET /auth/me`) with Argon2id password hashing, 12-character minimum passwords, HS256 JWT access/refresh tokens, server-side `token_version` revocation, and `slowapi` rate limiting.
   - Authenticated profile picture management (`PUT /auth/profile-picture`, `DELETE /auth/profile-picture`) with JPEG/PNG/WebP validation (`<= 2 MB`, binary header & dimension verification), square centered avatar cropping, initial-avatar fallback, and strict `user_id` isolation stored in SQLite (never inside JWTs).
   - **Google Calendar Events & Google Tasks Read-Only OAuth 2.0 Sync:** Single-use hashed OAuth state authorization (`POST /auth/google-calendar/authorize`, `GET /auth/google-calendar/callback`, `GET /auth/google-calendar/status`, `POST /auth/google-calendar/sync`, `DELETE /auth/google-calendar`), exact DayPlan-to-Google email verification, least-privilege read-only scopes (`openid`, `userinfo.email`, `calendar.events.readonly`, `tasks.readonly`), Fernet encryption at rest via `GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY`, automatic 30-day synchronization on workspace open / reconnect / every 10 minutes / manual `Sync Now` with per-user promise/lock coalescing, Events API v3 (`singleEvents=true`) busy blocks (events, appointments, meetings with DST/timezone day slicing), Tasks API v1 read-only task reconciliation (`google_imported_tasks`) with HTTP 403 mutation protection, honest date-only `due` limitation handling (Google Tasks API discards time-of-day, so date-only tasks never claim Google-assigned times and instead receive transparent read-only `edi_fallback` placements across the flexible waking schedule before `due_date`), exact placement & reservation only when explicit start/end timestamps exist, and clean disconnect removal without modifying manual records or local tasks.
   - Strict `user_id` isolation across tasks, availability, time blocks, settings, readiness check-ins, wearable snapshots, and feedback.
2. **Task Queue, Notes, History & Recurring Series**
   - Full CRUD + in-place task editing (`PUT /tasks/{id}` with HTTP 409 manual-placement conflict protection), 500-character task notes, completion toggling (`PATCH /tasks/{id}/completion`), and 30-day completion history (`HistoryPage`).
   - Recurring task series (`daily`, `weekly` weekdays, or `custom` intervals with `never`, `date`, or `count` limits) materialized idempotently across the 7-day horizon via `recurrence_series` with single-occurrence vs. future-series edits/deletes.
3. **Flexible Waking-Day Scheduling & Adaptive Reflow**
   - Strict 7-day planning horizon (`today` through `today + 6`) bounded by configurable `start_of_day` (`00:00`–`16:59`, default `06:00`) and `end_of_day` (`17:00`–`23:59`, default `22:00`), busy-block subtraction, `boundary_conflicts` detection for fixed placements outside updated bounds, and same-day elapsed-time clipping to the next 15-minute boundary.
   - Soft **Preferred Hours** (optional preferred windows usable even with zero windows configured), smooth C-infinity time-of-day scoring with Bayesian feedback kernel adaptation (`time_preferences.py`, requiring `>= 3` timestamped feedback outcomes without fabricating missing history), individual & cumulative Earliest-Deadline-First (EDF) feasibility protection, `deadline_status` (`missed`, `at_risk`, `tight`, `on_track`, `unknown`, `none`) and `deadline_slack_minutes` warnings, deterministic circadian slot matching, proactive recovery break reservation (user-configurable continuous work `30`–`240` min and break `5`–`60` min), and automatic reflow around locked manual placements.
4. **Interactive 7-Day Calendar & Preferred Hours Management**
   - Single-date and weekly recurring Preferred Hours windows plus single-date and weekly recurring busy commitments with per-date exception deletion.
   - Calendar grid with 15-minute drag-and-drop snapping, keyboard-accessible `Move…` modal, manual lock badges, and sidebar trash deletion with confirmation.
5. **Daily Readiness & Manual Wearable Snapshot**
   - 0–100 readiness heuristic (`calculate_readiness`) combining manual energy (1–5) with optional sleep duration/quality/start-end times and dynamic weight normalization; future days remain explicitly unknown.
   - **Manual Wearable Snapshot** (`POST`/`GET`/`DELETE /wearable-data`) accepting manually entered metrics (`sleep_hours`, `resting_heart_rate`, `hrv`, `steps`, `active_minutes`) to compute a **heuristic wearable energy estimate** reflected in Readiness's Biological Energy Breakdown. **No physical smartwatch or Health Connect / HealthKit sync is connected.**
6. **Outcome Feedback, Productivity Insights & Local ML Evaluation**
   - Timestamped task feedback records (`id`, `created_at`, completion status, difficulty/timing fit, satisfaction rating, actual duration, energy impact).
   - Completion/on-time KPIs, planned-vs.-actual duration variance, energy compatibility metrics, and a `scikit-learn` `StandardScaler -> LogisticRegression` pipeline with Leave-One-Out Cross-Validation (LOOCV) gated at `>= 10` samples and `>= 2` outcomes per class (`GET /ml-status`, `GET /ml/evaluation`).
7. **Themes, Responsive Layout & Accessibility**
   - Light, Dark, and System themes with zero-flash pre-paint resolution (`frontend/index.html`) and native `color-scheme` alignment.
   - Desktop (`1440×900`) and mobile (`375×812`) layouts, WCAG AA contrast tokens, accessible modal/drawer focus trapping, `Escape` dismissal, focus restoration, and keyboard controls (`ModalDialog.jsx`).

---

## Setup, Environment Variables & Database Initialization

### Prerequisites
- **Python:** 3.11+ (verified on Python `3.14.2`) with virtual environment at `backend/venv`
- **Node.js & npm:** Node `20+` (verified on `v24.19.0`, npm `11.17.0`)

### Install Dependencies
```powershell
# Backend
cd "C:\EDI sem 3\backend"
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Frontend
cd "C:\EDI sem 3\frontend"
npm.cmd install
```

### Environment Variables

| Variable | Component | Default | Description |
| --- | --- | --- | --- |
| `DAYPLAN_ENV` | Backend | unset | Set to `production` to enforce fail-closed `DAYPLAN_JWT_SECRET` startup checks. |
| `DAYPLAN_JWT_SECRET` | Backend | `<db_dir>/.jwt_secret` | HS256 signing key (`>= 32` chars, `>= 4` unique chars). Required when `DAYPLAN_ENV=production`. |
| `DAYPLAN_JWT_EXPIRE_MINUTES` | Backend | `30` | Access token lifetime in minutes. |
| `DAYPLAN_JWT_REFRESH_EXPIRE_DAYS` | Backend | `7` | Refresh token lifetime in days. |
| `DAYPLAN_DB_PATH` | Backend | `data/dayplan.db` | SQLite database file path override (used for isolated test runs). |
| `DAYPLAN_ALLOWED_ORIGINS` | Backend | localhost origins (`5173`, `3000`, `8000`) | Comma-separated CORS allowlist. |
| `DAYPLAN_FRONTEND_URL` | Backend | `http://127.0.0.1:5173` | Redirect URL for `GET /` when `frontend/dist/index.html` is absent. |
| `GOOGLE_CLIENT_ID` | Backend | unset (`backend/.env`) | Google OAuth 2.0 Web Client ID for Calendar connection. |
| `GOOGLE_CLIENT_SECRET` | Backend | unset (`backend/.env`) | Google OAuth 2.0 Client Secret (never logged or returned to clients). |
| `GOOGLE_CALENDAR_REDIRECT_URI` | Backend | `http://localhost:8000/auth/google-calendar/callback` | Configured Google OAuth callback URL. |
| `GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY` | Backend | unset (`backend/.env`) | Required Fernet encryption key for Google access/refresh tokens at rest (`.\venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). Fail-closed if missing. |
| `VITE_API_BASE_URL` | Frontend | `http://127.0.0.1:8000` | Backend REST base URL consumed at Vite build/dev time. |

### Database Initialization & Legacy Owner CLI
- SQLite tables, WAL pragmas, and schema migrations are initialized automatically by `db.init_db()` on `/auth/register`, `/auth/login`, `UserState.load`, and `state.init_state()`.
- To bootstrap credentials for a pre-multi-tenant database's `users.id = 1` (`legacy_owner`) record:
  ```powershell
  cd "C:\EDI sem 3\backend"
  .\venv\Scripts\python.exe -m cli.bootstrap_owner --username owner
  ```
  Supports `--username` (`-u`), `--email` (`-e`), `--db-path`, and `--non-interactive`.

---

## Startup Commands

### Option A — Separate Dev Servers (Recommended for Development)
```powershell
# Terminal 1 — Backend API (http://127.0.0.1:8000, Swagger docs at /docs)
cd "C:\EDI sem 3\backend"
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend Vite Dev Server (http://localhost:5173)
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\vite.cmd
```

### Option B — Single-Process Mode (Recommended for Demo)
```powershell
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\vite.cmd build

cd "C:\EDI sem 3\backend"
.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000/` in your browser. FastAPI serves the compiled React SPA directly.

---

## Testing & Verification Commands

All automated tests run against isolated temporary SQLite databases and mocked/ephemeral environments so `data/dayplan.db` and `data/.jwt_secret` are never modified:

```powershell
# Backend full suite (tmp_path DBs)
cd "C:\EDI sem 3\backend"
.\venv\Scripts\pytest.exe -q

# Backend tests/ subdirectory isolated or reversed order
.\venv\Scripts\pytest.exe tests -q
.\venv\Scripts\pytest.exe tests test_api.py -q

# Frontend Node unit & contract tests
cd "C:\EDI sem 3\frontend"
npm.cmd run test:unit

# Frontend Vitest + React Testing Library component tests
npm.cmd run test:components

# Frontend Playwright E2E tests (isolated temp DB & dedicated ports 18001/14173)
npm.cmd run test:e2e

# Combined unit + component tests, or full unit + component + E2E pipeline
npm.cmd test
npm.cmd run test:all

# Frontend lint & production build
.\node_modules\.bin\oxlint.cmd
.\node_modules\.bin\vite.cmd build
```

---

## EDI / Course Concept Mapping

- **Web Architecture & Security Engineering:** Stateless REST API design (FastAPI, Pydantic v2), multi-tenant relational isolation (`user_id` foreign keys with `ON DELETE CASCADE`), Argon2id hashing, short-lived JWT access tokens + refresh rotation, server-side revocation (`token_version`), and CORS/rate-limit hardening.
- **Relational Persistence & Schema Evolution:** SQLite WAL configuration, atomic `AUTOINCREMENT` sequences, and backward-compatible additive migrations preserving legacy data (`_migrate_to_tenant_aware_schema`, `init_db`).
- **Scheduling Algorithms & Constraint Satisfaction:** Earliest-Deadline-First (EDF) cumulative feasibility verification, interval subtraction/merging, recovery-buffer reservation, circadian slot scoring, deterministic automatic reflow around locked manual blocks, and bounded 7-day recurring task expansion.
- **Applied Machine Learning & Evaluation:** Feature normalization (`StandardScaler`) + binary outcome prediction (`LogisticRegression`), `DummyClassifier` baseline comparison, Leave-One-Out Cross-Validation (LOOCV), Brier score probability calibration, and honest insufficient-sample gating.
- **Software Quality, Testing & Accessibility:** Multi-tier automated testing (pytest backend, Node unit contracts, Vitest/RTL DOM components, Playwright E2E workflows), responsive `1440×900` / `375×812` verification, WCAG AA theme contrast, and WAI-ARIA modal focus management.

---

## Known Limitations

1. **Heuristic Biological Readiness & Manual Wearable Snapshot:** Readiness scores and wearable energy estimates are unvalidated planning heuristics, not clinical assessments. `/wearable-data` accepts manual entries only; no live smartwatch, Health Connect, or HealthKit synchronization is implemented.
2. **Google Tasks API Due-Date Granularity:** The Google Tasks v1 API stores `due` as an RFC 3339 date-only timestamp (discarding time-of-day). Unless an imported task explicitly carries start/end timestamps (`fixed_time`), DayPlan never fabricates Google-assigned times and clearly distinguishes optional read-only `edi_fallback` slots from Google-fixed slots.
3. **Bounded Horizon & Deterministic Heuristic Allocation:** Uses score-ordered forward slot placement with an EDF feasibility check rather than an exact global ILP/CP-SAT solver; overloaded in-horizon deadlines are admitted greedily. Fixed manual placements cannot be split across recovery breaks.
4. **ML Cold-Start Gating:** LOOCV evaluation requires `>= 10` feedback outcomes with `>= 2` samples in both completed and non-completed classes; below that threshold, evaluation stays conservatively gated (`insufficient_data`).
5. **Previously Reported `IndexSizeError` (Unreproduced):** The historical Feedback page `Range.setEnd` `IndexSizeError` could not be reproduced across M08.1 or M11.4 investigation, text-selection rerender tests, and Playwright E2E runs; no speculative workaround was added. Unstable reversed-list keys and missing `created_at` persistence were fixed cleanly.
6. **Minor Remaining Technical Debt:**
   - `.calendar-task-block` and `.unscheduled-card` in `CalendarPage.jsx` keep `role="button"` card wrappers around nested `Move…` / `Move to…` buttons (keyboard events are guarded to prevent bubbling, though splitting them into sibling triggers remains cleaner).
   - Component-level Vitest suites cover 11 component/page modules (`Header`, `NavigationWheel`, `ModalDialog`, `RecurrenceFields`, `HomePage`, `TodayPage`, `TasksPage`, `CalendarPage`, `ReadinessPage`, `FeedbackPage`, `SettingsPage`), while remaining containers (`AvailabilityPage`, `InsightsPage`, `App`) rely on Playwright E2E coverage.
   - `recharts` in `frontend/package.json` and endpoints `/availability/weekly/preview` and `/readiness/history` are not currently wired in the active UI.

---

## Academic Demo Workflow

### Optional task email reminders

Users can opt in from **Settings**; their account must have an email address and a valid IANA timezone (for example, `Asia/Kolkata`). The backend checks schedules once per minute and records each reminder in SQLite so repeated polls do not resend it. Configure `TASK_REMINDER_SMTP_HOST`, `TASK_REMINDER_SMTP_PORT` (default `587`), and `TASK_REMINDER_FROM`; set `TASK_REMINDER_SMTP_USER` and `TASK_REMINDER_SMTP_PASSWORD` when the SMTP provider requires authentication. Delivery uses SMTP STARTTLS. Leave reminders disabled unless valid SMTP settings are configured. Automated tests use a mocked mailer and never send email.

1. **Start the app** in single-process mode (`vite build` + `.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000`) and open `http://127.0.0.1:8000/`.
2. **Account Isolation:** Register a new account (12+ character password) and verify landing on `Today's Briefing`.
3. **Preferred Hours & Busy:** Optionally open **Preferred Hours** -> `+ Add Time` to define Preferred Hours windows and a Weekly Recurring Busy Commitment (e.g., `12:00–13:00`), or leave Preferred Hours empty to schedule across `[start_of_day, end_of_day)`.
4. **Tasks & Recurrence:** Open **Tasks** -> create a high-importance deadline task with notes and a daily count-limited recurring task (`Repeat task` -> `Daily` -> `3` occurrences).
5. **Calendar Reflow & Keyboard Access:** Open **Calendar** -> inspect the 7-day aligned grid, drag or use `Move…` to lock a task manually (showing `Manual` badge and automatic reflow of remaining tasks), and toggle Dark/System themes via the Header or **Settings**.
6. **Readiness & Manual Wearable Snapshot:** In **Settings**, click `Load sample values` under **Manual Wearable Snapshot** and save -> inspect **Readiness**'s **Biological Energy Breakdown** and log a manual energy rating + sleep check-in.
7. **Feedback & Insights Loop:** Open **Feedback**, log a completed outcome with rating and actual duration (verifying timestamped `Logged Outcomes`), then open **Insights** to inspect updated completion metrics, duration accuracy, and ML sample status.
