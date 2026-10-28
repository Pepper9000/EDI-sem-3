# DayPlan

> Adaptive, energy- and readiness-aware seven-day personal task planner.

DayPlan is a personal productivity and scheduling application designed to align daily workloads with biological readiness, personal energy levels, and time constraints. Rather than packing tasks into rigid calendars, DayPlan uses a strict seven-consecutive-day horizon to find feasible slots within user-defined availability windows, balancing deadlines, importance, task difficulty, and daily readiness.

---

## Architecture Overview

DayPlan operates as a lightweight, local client-server application:

- **Frontend:** Single-page application built with **React 19** (`^19.2.8`), **Vite** (`^8.3.0`), **Recharts** (`^3.10.1`), and **Tailwind CSS v4** (`^4.3.3`), with linting via **Oxlint** (`^1.81.0`). Communicates with the backend over REST JSON endpoints.
- **Backend:** **FastAPI** (`>=0.115.0`) service in Python 3.14 running on **Uvicorn** (`>=0.30.0`), utilizing **Pydantic v2** (`>=2.10.0`) for request/response validation and **scikit-learn** (`>=1.5.0`) for feedback learning.
- **Persistence:** Local **SQLite** database (`data/dayplan.db`) via Python's standard library `sqlite3` in Write-Ahead Logging (WAL) mode with foreign keys enabled (`PRAGMA foreign_keys = ON; PRAGMA journal_mode = WAL;`).

```
EDI sem 3/
├── backend/                  # FastAPI REST service and scheduling engine
│   ├── main.py               # API entry point and static frontend serving
│   ├── models/schemas.py     # Pydantic schemas (Task, DailyCheckIn, Feedback, etc.)
│   ├── routes/               # Modular route handlers (tasks, readiness, availability, etc.)
│   ├── services/             # Core business logic (scheduler, readiness, db, state, insights)
│   ├── ml/personalization.py # Logistic Regression feedback-learning path
│   ├── test_api.py           # Backend pytest suite (59 tests)
│   └── requirements.txt      # Python runtime dependencies
├── frontend/                 # React 19 Vite application
│   ├── src/                  # App components and CSS
│   ├── src/services/api.js   # REST API client
│   ├── src/services/insights.js # Client-side readiness & insights heuristics
│   ├── src/services/api.test.js # Frontend test suite (25 tests)
│   ├── package.json          # Node dependencies and scripts
│   └── vite.config.js        # Vite build configuration
├── data/dayplan.db           # Persistent SQLite database
└── docs/                     # Project documentation and specifications
    └── deep-research-specification/ # Preserved theoretical Chronos research report
```

---

## Implemented Features

### 1. Seven-Day Scheduler & Date Horizon
- **Strict Seven-Day Horizon:** Schedules across today and the subsequent 6 calendar days (exactly 7 consecutive dates). Future dates beyond the horizon or past dates are rejected.
- **Date Selection & Weekly Overview:** View detailed schedules for any individual date in the horizon (`GET /schedule?date=YYYY-MM-DD`) or inspect the 7-day overview card grid.
- **Single Placement Guarantee:** Tasks are scheduled at most once across the entire 7-day planning horizon.

### 2. Constraints & Slot Optimization
- **Availability Merging & Deduplication:** Overlapping or duplicate availability windows are merged and deduplicated.
- **Busy-Time Subtraction:** Configured busy blocks (`time_blocks`) are subtracted from availability to determine true free intervals.
- **End-of-Day Cutoff:** Tasks cannot be placed past the configured end-of-day cutoff time (configurable between `17:00` and `23:59`, default `22:00`).
- **Deadline Enforcement:** Hard constraint ensuring tasks are never scheduled past their deadline date. If a task cannot fit before its deadline, it is flagged as unscheduled with an explicit reason.
- **Non-Overlapping Intervals:** Sequential interval placement prevents task collisions, snapping to 15-minute increments.
- **Recovery Breaks:** Automatic 15-minute recovery breaks are inserted into schedule gaps of 30 minutes or greater between tasks.

### 3. Manual Calendar Placements & Trash Deletion
- **Drag-and-Drop Rescheduling:** Interactive calendar grid with 15-minute slot snapping. Moves are validated for deadline compatibility, availability fit, cutoff limits, and collisions before saving.
- **Placement Persistence:** Manual task placements persist to SQLite (`manual_placements` table) and take precedence over automated greedy placement during schedule recalculation.
- **Calendar Trash Bin:** Dragging any scheduled or unscheduled task to the sidebar trash bin removes it from SQLite and clears its placements.
- **Weekly Bulk Availability:** Create recurring availability windows across multiple weekdays in a single action, complete with preview and duplicate detection.

### 4. Readiness V1 Assessment & Persistent Check-In
- **0–100 Readiness Heuristic:** Evaluates self-reported energy (1–5), sleep duration (0–24h), and sleep quality (1–5) into a normalized score.
- **Dynamic Weight Rebalancing:**
  - Complete check-in (Energy + Duration + Quality): 40% energy, 35% sleep duration, 25% sleep quality.
  - Partial check-ins: Automatically normalizes available input weights (e.g. Energy 55% / Sleep Duration 45% when quality is omitted; 100% Energy for baseline check-ins).
- **SQLite Persistence:** Check-ins survive backend restarts via the `readiness_checkins` table.
- **Scheduling Influence:** Today's readiness score biases task selection toward demanding tasks when readiness is high ($\ge 70$) and lighter tasks when readiness is low ($< 40$). Hard constraints (deadlines, availability) strictly take precedence.
- **Future Dates Unknown:** Upcoming days (Day 2 to 7) remain classified as unknown readiness with explicit notes; the system does not invent future biological states.
- **Transparent Disclaimers:** Clear UI and API notices that readiness is an unvalidated planning heuristic, not a medical or cognitive measurement.

### 5. Task Outcomes & Productivity Insights
- **Rich Outcome Feedback:** Logs completion status (`completed`, `partial`, `skipped`), actual duration, importance, rating (1–5), difficulty perception, timing feedback, and energy impact.
- **Productivity Analytics:** Evaluates planned vs. actual duration estimation variance and computes completion rates for energy-matched vs. mismatched sessions with a minimum sample size gate ($N \ge 5$).

---

## Getting Started

### Prerequisites

- **Python:** 3.11+ (verified on Python 3.14.2)
- **Node.js:** 20+ (verified on Node.js v24.19.0)
- **PowerShell / Terminal** on Windows

---

### Startup Instructions

#### Option A: Running Development Servers (Recommended)

Run the backend and frontend in separate terminals:

**Terminal 1 — Backend API:**
```powershell
cd "C:\EDI sem 3\backend"
.\venv\Scripts\uvicorn.exe main:app --reload --host 127.0.0.1 --port 8000
```
*The FastAPI REST API will be available at `http://127.0.0.1:8000` (interactive documentation at `http://127.0.0.1:8000/docs`).*

**Terminal 2 — Frontend Application:**
```powershell
cd "C:\EDI sem 3\frontend"
npm.cmd run dev
```
*(If PowerShell script execution restricts `npm`, invoke Vite directly via `.\node_modules\.bin\vite.cmd`)*

*The Vite development server will open at `http://localhost:5173`.*

---

#### Option B: Single-Process Production Mode

You can also run DayPlan from a single backend process by serving the pre-built frontend:

1. Build the frontend production bundle:
   ```powershell
   cd "C:\EDI sem 3\frontend"
   .\node_modules\.bin\vite.cmd build
   ```
2. Start the backend:
   ```powershell
   cd "C:\EDI sem 3\backend"
   .\venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000
   ```
3. Open `http://127.0.0.1:8000/` in your browser. FastAPI will serve the compiled React SPA and static assets directly.

---

## Verification & Testing

All test suites and checks run locally without external service dependencies:

### 1. Backend Automated Tests (Pytest)
```powershell
cd "C:\EDI sem 3\backend"
.\venv\Scripts\pytest.exe -v
```
- **Test Suite:** 59 passing tests in `backend/test_api.py`.
- **Safety:** An autouse fixture redirects the database to a disposable temporary SQLite file (`tmp_path / "test_dayplan.db"`), ensuring user data in `data/dayplan.db` is never modified or cleared during testing.

### 2. Frontend Automated Tests (Node Test Runner)
```powershell
cd "C:\EDI sem 3\frontend"
node --test
```
- **Test Suite:** 25 passing unit and integration tests in `frontend/src/services/api.test.js`.

### 3. Frontend Linting (Oxlint)
```powershell
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\oxlint.cmd
```
- **Result:** 0 warnings, 0 errors across 104 rules.

### 4. Frontend Production Build
```powershell
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\vite.cmd build
```
- **Result:** Generates optimized bundles in `frontend/dist/`.

---

## Current Limitations

To maintain full transparency, the following technical boundaries are acknowledged:

1. **Single-User Architecture:** Designed as a single-user local tool. There are no user accounts, passwords, JWT tokens, or multi-tenant database partitions.
2. **Heuristic Readiness:** The 0–100 readiness score is an unvalidated heuristic intended for personal planning guidance. It is not a medical device or a clinically validated assessment of cognitive capacity.
3. **Minimal Machine Learning:** The ML personalization component in `backend/ml/personalization.py` is a 21-line in-memory `LogisticRegression` classifier on 3 features (`[energy, difficulty, duration]`), activated only after $\ge 4$ varied feedback records exist. There is currently no offline cross-validation pipeline, model persistence, or hyperparameter optimization.
4. **No Automated Health Connect Sync:** Wearable integration (`/wearable-data`) exists only as a simulated REST endpoint accepting manual JSON payloads. No direct Android Health Connect background sync or Apple HealthKit sync is implemented in the repository.
5. **No In-Place Task Editing:** Tasks cannot currently be edited in-place (updating name, duration, difficulty, importance); tasks must be deleted and re-created.
6. **Plain Storage:** The SQLite database is unencrypted at rest, and CORS is set to allow all origins for local development convenience (`allow_origins=["*"]`).

---

## Future Research Roadmap

The original conceptual research specification envisioned an expansive ecosystem ("Chronos"). This roadmap is preserved as a future research reference:

- **Phase 1 — Data-Driven Personal Models:** Implement offline cross-validation, hyperparameter tuning, model persistence (`joblib`), and additional features (circadian patterns, task category affinities).
- **Phase 2 — Biological Sensor Ingestion:** Develop an Android companion app utilizing Android Health Connect SDK and WorkManager to passively sync sleep stages, resting heart rate, and HRV.
- **Phase 3 — Context & Cognitive Load Modeling:** Account for caffeine intake half-life, continuous desk time, and cognitive task fatigue.
- **Phase 4 — Adaptive Schedule Recalculation:** Real-time intra-day schedule adjustments reacting to delayed task completions or midday check-in shifts.
- **Phase 5 — Secure Multi-User Infrastructure:** PostgreSQL/TimescaleDB backend, role-based access control, encrypted health data storage, and N-of-1 self-experimentation dashboards.

The complete theoretical specification and roadmap can be reviewed in:
- [Deep Research Specification Report](docs/deep-research-specification/deep-research-report.md)
