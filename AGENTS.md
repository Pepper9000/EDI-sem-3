# AGENTS.md — DayPlan (Chronos) Engineering Guide

## Architecture
- **Frontend:** React 19 (`^19.2.8`), Vite (`^8.3.0`), Tailwind CSS v4 (`@tailwindcss/vite`), Oxlint (`^1.81.0`). Entry: `frontend/index.html` → `frontend/src/main.jsx` → `frontend/src/App.jsx`. REST client in `frontend/src/services/api.js` (Bearer JWT in `sessionStorage`). `recharts` is installed in `package.json` but currently unused.
- **Backend:** Python 3.14.2, FastAPI, Pydantic v2, Uvicorn, `pwdlib[argon2]`, `PyJWT`, `slowapi`, `scikit-learn`. Entry: `backend/main.py` (`app = FastAPI(title="Chronos", version="1.0.0")`). Also serves built SPA from `frontend/dist/`.
- **Database:** SQLite (`data/dayplan.db`, override via `DAYPLAN_DB_PATH`) in WAL mode with `PRAGMA foreign_keys = ON`. Schema & migrations live in `backend/services/db.py` (tenant-scoped via `user_id`).
- **State & Auth Flow:** Every protected endpoint resolves `get_current_user` → `get_current_user_id` → `get_user_state` (`UserState.load(user_id, db_path)` in `backend/services/state.py`), loading fresh user state per request.
- **Scheduling & ML:** `backend/services/scheduler.py` (`generate_schedule_payload`, `validate_task_reschedule`, `validate_task_update_placement`), `backend/services/readiness.py`, `backend/services/insights.py`, `backend/ml/personalization.py`.
- **Legacy / CLI:** `backend/cli/bootstrap_owner.py` claims legacy `users.id = 1`. `backend/frontend/index.html` is an unused legacy prototype.

## Startup Commands
### Separate Dev Servers (Recommended)
```powershell
# Terminal 1 — Backend API (http://127.0.0.1:8000, docs at /docs)
cd "C:\EDI sem 3\backend"
.\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend Vite (http://localhost:5173)
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\vite.cmd
```
### Single-Process Mode (`http://127.0.0.1:8000/`)
```powershell
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\vite.cmd build

cd "C:\EDI sem 3\backend"
.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

## Testing & Linting Commands
```powershell
# Backend full suite (uses isolated tmp_path DBs)
cd "C:\EDI sem 3\backend"
.\venv\Scripts\pytest.exe -q

# Backend tests/ subdirectory isolated or reversed order
.\venv\Scripts\pytest.exe tests -q
.\venv\Scripts\pytest.exe tests test_api.py -q

# Frontend unit, Vitest component, and Playwright E2E tests
cd "C:\EDI sem 3\frontend"
npm.cmd run test:unit
npm.cmd run test:components
npm.cmd run test:e2e
npm.cmd run test:all

# Frontend linter
cd "C:\EDI sem 3\frontend"
.\node_modules\.bin\oxlint.cmd
```

## Development Constraints
1. **Protect Local Data & Secrets:** Never commit, delete, or mutate `data/dayplan.db`, `data/*.db`, or `data/.jwt_secret`. When `DAYPLAN_ENV=production`, `DAYPLAN_JWT_SECRET` (≥32 chars) is required.
2. **Tenant Isolation:** All DB queries and state mutations must remain strictly scoped to `user_id` (`get_user_state` / `get_current_user`).
3. **Test Isolation:** `backend/test_api.py` sets `state_module.active_db_path` via `init_state(test_db)`. New tests using `DAYPLAN_DB_PATH` must also set `state_module.set_active_db_path(...)` (or reset it to `None` in teardown) so `get_active_db_path()` does not leak across modules.
4. **Contract Verification:** Whenever editing frontend pages or backend payloads, verify exact JSON keys against `backend/routes/*.py`, `backend/models/schemas.py`, and `backend/services/scheduler.py`, and keep Vitest component and Playwright E2E suites aligned.
5. **Scope Hygiene:** Do not edit `docs/deep-research-specification/deep-research-report.md` or `backend/frontend/index.html` unless explicitly requested.
