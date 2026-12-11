# PROJECT_STATUS.md — DayPlan (Chronos)

**Overall Status:** M00–M12, **Editorial UI/UX Redesign (V1–V3)**, and **Google Calendar Events & Google Tasks Integration (Phases 1–2 + Expanded Scope)** are complete and verified. All planned backend, Node unit, Vitest component, and Playwright E2E suites pass across isolated temporary databases, `README.md` matches the implementation, and `data/dayplan.db` remains untouched.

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
- **Editorial UI/UX Redesign (Level A Poster Narrative & Today's Briefing Workspace):**
  - **Design Tokens, Typography & Motion System (`frontend/index.html`, `frontend/src/index.css`, `frontend/src/styles/editorial.css`):** Adopted Cormorant (`--font-display`), Lato (`--font-body`), and Red Hat Mono (`--font-mono`) with editorial paper/ink/vermilion/forest-green light (`#F7F4EE`, `#C84321`, `#A62B09`, `#1E6B5A`, `#1C1B19`) and dark (`#141311`, `#23211E`, `#FFB4A2`, `#8FD3C2`, `#E6E2DE`) palettes, architectural grid backgrounds, persistent `Motion: On / Reduced` (`.reduced-motion` + `dayplan_motion`) toggle, fine-pointer hover/press microinteractions (disabled on touch and reduced motion), and cursor-reactive paper texture (`PaperTextureLayer.jsx`, `requestAnimationFrame` CSS vars, zero React re-renders).
  - **Narrative Public Homepage (`frontend/src/components/pages/HomePage.jsx`, `ArtworkOrnaments.jsx`, `VerticalClock.jsx`, `useRevealOnScroll.js`):** Implemented the four-chapter narrative landing experience (`01 TIME`, `02 ENERGY`, `03 REFLOW`, `04 CONTROL`) with sweeping `HomepageArtworkSVG`, live `VerticalClock`, interactive 24h circadian curve simulator (`2/5`, `4/5`, `5/5`), interactive schedule reflow toggle, `IntersectionObserver` scroll reveals, theme/motion controls, and smooth bridge into Auth / Briefing.
  - **Redesigned Today's Briefing & Editorial Shell (`frontend/src/components/pages/TodayPage.jsx`, `Header.jsx`, `Sidebar.jsx`, `App.jsx`):** Replaced Today with the asymmetric `Today's Briefing` layout featuring a distinct upper-right arch-to-spiral `BriefingArtworkSVG`, live KPI cards (`Scheduled Tasks`, `Focus Time`, `Daily Readiness`, `Cutoff`), collapsible rationale & notes on Next Priority Task with real completion action, Today's Timeline, Horological Readiness Dial with real quick energy actions (`2/5`, `4/5`, `5/5`), Quick Actions, and profile strip; added `01`–`10` sidebar indices and `Narrative Overview` navigation while preserving all 10 routes, modals, and secondary page contracts.
  - **Verification Suites Added:** Added `frontend/src/components/pages/HomePage.test.jsx` (`2` Vitest tests), `frontend/src/components/pages/TodayPage.test.jsx` (`2` Vitest tests), `frontend/e2e/editorial-redesign.spec.js` (`2` Playwright tests), and updated `auth.spec.js` + `responsive-and-theme.spec.js` (including `768×1024` tablet responsiveness alongside `1440×900` and `375×812`).

- **Editorial UI/UX Refinement (V2 — Rotating Navigation Wheel, Header Menus, Combined Tasks/History & Logo/Favicon):**
  - **Rotating Navigation Wheel (`frontend/src/components/NavigationWheel.jsx`, `frontend/src/utils/navigation.js`, `frontend/src/styles/editorial.css`):** Completely removed the permanently visible `Sidebar.jsx` and implemented a left-edge horological semicircular wheel hidden by default, revealed via desktop cursor proximity (`<= 26px`, 160ms dwell) or a visible left-edge trigger button for touch/keyboard/mobile. Displays one prominent selected destination label (`01 / TODAY` .. `07 / INSIGHTS`) in Cormorant + Red Hat Mono beside a fixed vermilion selection indicator, while concentric rings, 72 radial ticks, and small `01`–`07` numbered markers rotate mechanically (`320ms`). Controlled wheel-event handling (`24px` delta threshold + `220ms` cooldown lock) ensures one physical scroll gesture advances one destination without blocking normal page scrolling when closed. Supports `ArrowUp/Down/Left/Right`, `Home/End`, `Enter`, `Escape` focus restoration, touch swipes, previous/next steppers, outside tap dismissal, and reduced-motion mode.
  - **Upper-Right Account & Kebab Menus (`frontend/src/components/Header.jsx`):** Added the clickable DayPlan logo in the upper-left header (returning to the four-chapter Narrative Overview), moved Account controls (`username`, avatar, `Settings & Profile`, `Narrative Overview`, `Log out`) to the upper-right header, and added a vertical three-dot kebab menu containing `Settings`, `Theme preference` (`Light`, `Dark`, `System`), and `Motion preference` (`Full motion` / `Reduced motion`) with full keyboard navigation, `Escape`, and outside-click dismissal. Removed redundant account controls from Today's Briefing (`TodayPage.jsx`).
  - **Merged Tasks & History + Removed Help (`frontend/src/components/pages/TasksPage.jsx`, `frontend/src/App.jsx`):** Merged `HistoryPage` into `TasksPage` behind a compact `Active Tasks | History` editorial tab switcher with keyword/type (`All`, `One-off`, `Recurring`) history filtering while preserving unsaved task form drafts in `App.jsx` across tab switches. Redirected any `'history'` navigation calls to Tasks → History and removed `HelpPage.jsx`, `HistoryPage.jsx`, `Sidebar.jsx`, and `Sidebar.test.jsx`.
  - **Supplied DayPlan Logo & Favicons (`frontend/public/{favicon.ico,favicon-16x16.png,favicon-32x32.png,favicon-48x48.png,apple-touch-icon.png,dayplan-logo.png}`, `frontend/src/assets/dayplan-logo.png`, `frontend/index.html`):** Generated multi-size PNG/ICO favicons and logo assets directly from the supplied DayPlan emblem (black serif D, vermilion orbital ring, vermilion dot on warm cream) and applied it across `Header.jsx`, `HomePage.jsx`, `App.jsx` auth card, and browser tab metadata.
  - **Text Audit & Disclosures (`HomePage.jsx`, `TodayPage.jsx`, `CalendarPage.jsx`, `AvailabilityPage.jsx`, `ReadinessPage.jsx`, `FeedbackPage.jsx`, `InsightsPage.jsx`):** Shortened the Narrative Overview manifesto to two concise lines, trimmed redundant instructional copy across workspace pages, and moved secondary explanations into click-to-expand `<details>` disclosures while preserving essential labels, validation messages, deadline/ML disclosures, and wearable heuristic notices.
  - **V2 Verification Suites Updated & Added:** Added `NavigationWheel.test.jsx` (`3` tests), updated `Header.test.jsx` (`3` tests), `TasksPage.test.jsx` (`4` tests), `TodayPage.test.jsx` (`2` tests), `e2e/helpers/testEnv.js`, `e2e/auth.spec.js`, `e2e/responsive-and-theme.spec.js`, and `e2e/editorial-redesign.spec.js` (`3` tests covering default `/` Narrative Overview, Enter Workspace, DayPlan logo return, favicon HTTP 200 loading, wheel proximity/scroll/keyboard/mobile navigation, Tasks/History draft preservation, kebab menu, and account logout).

- **Editorial Visual Polish & Profile Picture Support (V3):**
  - **Replaced Paper Crumpling With Subtle Cursor Aura (`CursorAuraLayer.jsx`, removed `PaperTextureLayer.jsx`, `editorial.css`):** Removed mouse-driven paper deformation/wrinkling layers and `--paper-*` filters while keeping static grid/grain light & dark themes. Added pointer-transparent vermilion cursor aura (`pointer-events: none`, ~46px radius radial gradient with soft edge and low opacity, driven via `requestAnimationFrame` + `--aura-x`/`--aura-y` CSS vars with zero React re-renders, disabled on coarse/touch pointers and reduced motion).
  - **Button Hover Highlights Without Tilt (`editorial.css`):** Removed all `rotate(...)` button hover/active transforms across desktop rules and applied uniform `180ms` hover highlights (warm background tint, sharper border contrast, subtle vermilion highlight, crisp `:focus-visible`, distinct destructive styling on `.button-danger-quiet`/`.dropdown-menu-item-danger`, and restrained `1.025` hover scale excluding dense calendar blocks, inline quick-move buttons, and polar-transformed wheel markers).
  - **Restrained Continuous Ambient Motion (`ArtworkOrnaments.jsx`, `editorial.css`):** Added `8–20s` GPU-friendly keyframe animations (transform/opacity only) across Narrative Homepage orbs/squiggles/orbital rings/crosshairs, Today's Briefing arch-to-spiral artwork and readiness dial pulse, and secondary workspace header accents (`WorkspaceAccentSVG`), leaving forms, tables, tasks, and calendar blocks completely steady and respecting `.reduced-motion` + `prefers-reduced-motion`.
  - **Authenticated Profile Picture Support (`backend/services/{db,profile_pictures}.py`, `backend/routes/auth.py`, `frontend/src/utils/profilePicture.js`, `Header.jsx`, `SettingsPage.jsx`, `App.jsx`, `api.js`):** Added backward-compatible `users.profile_picture` SQLite column, pure-Python JPEG/PNG/WebP container/dimension & `<= 2 MiB` validation (strictly outside JWTs and scoped per `user_id`), authenticated `PUT/DELETE /auth/profile-picture` endpoints, client-side centered square crop (`profilePicture.js`), and upload/preview/save/replace/remove controls in `SettingsPage.jsx` with automatic avatar rendering across `Header.jsx` and fallback to initials.
  - **V3 Verification Added:** `backend/tests/test_profile_picture.py` (`4` pytest tests covering PNG/JPEG/WebP persistence across `/auth/me`/login/refresh, invalid/oversize rejections, tenant isolation, and legacy DB migration), `frontend/src/utils/profilePicture.test.js` (`2` Node unit tests), updated `Header.test.jsx` (`4` tests) & `SettingsPage.test.jsx` (`3` tests), plus `2` Playwright E2E V3 tests in `editorial-redesign.spec.js`.

- **Google Calendar Integration (Phase 1: OAuth 2.0):**
  - **Encrypted Storage & Single-Use State Schema (`backend/services/db.py`, `backend/.env.example`):** Added `google_oauth_states` (SHA-256 hashed 10-minute single-use states bound to initiating `user_id` and validated return origin) and `google_calendar_connections` (Fernet-encrypted access & refresh tokens scoped per `user_id` via `GOOGLE_OAUTH_TOKEN_ENCRYPTION_KEY`; fail-closed if missing or invalid).
  - **OAuth Service & Routes (`backend/services/google_calendar_oauth.py`, `backend/routes/google_calendar.py`, `backend/main.py`):** Added `POST /auth/google-calendar/authorize`, `GET /auth/google-calendar/callback`, `GET /auth/google-calendar/status`, and `DELETE /auth/google-calendar` requesting least-privilege scopes (`openid`, `userinfo.email`, `calendar.freebusy`), verifying exact email match against the authenticated DayPlan user's email, preserving existing encrypted refresh tokens on reauth/refresh when omitted by Google, handling `invalid_grant`/revocation (`needs_reauth`), revoking tokens best-effort on mismatch/disconnect, and never placing Google tokens in JWTs or redirect URLs. Added SPA fallback routes in `main.py` for `/settings` callback redirects in single-process mode.
  - **Settings UI (`frontend/src/components/pages/SettingsPage.jsx`, `App.jsx`, `api.js`):** Added compact Google Calendar section showing `Not connected` / `Connected` badge, connected Google email, concise loading/error notices parsed cleanly from callback query params, `Connect Google Calendar`, and `Disconnect`, while clearing connection state on logout. No busy-slot sync or scheduler changes added in Phase 1.

- **Google Calendar Integration (Phase 2: Automatic 30-Day Busy-Slot Synchronization):**
  - **Isolated External Busy Snapshot (`backend/services/db.py`, `backend/models/schemas.py`):** Added `google_calendar_busy_intervals` table (`user_id`, `start_utc`, `end_utc`, `date_local`, `start_time_local`, `end_time_local`, `source='google_calendar'`, `synced_at`), sync status columns on `google_calendar_connections` (`last_synced_at`, `last_sync_status`, `last_sync_error`, `last_sync_error_code`), and additive `source` field on `TimeBlock`. Manual `time_blocks`, `recurring_busy_blocks`, and `availability` stay strictly separate and untouched.
  - **FreeBusy Sync Engine & Concurrency Guard (`backend/services/google_calendar_sync.py`, `backend/routes/google_calendar.py`):** Queries `https://www.googleapis.com/calendar/v3/freeBusy` for the primary calendar across the next 30 local days (including today), normalizes/clips multi-day all-day, overlapping, and DST-spanning intervals into merged local day slices without fetching event titles/descriptions/attendees, atomically swaps each user's snapshot inside a SQLite transaction, preserves the last good snapshot on API/network failures, refreshes expired access tokens transparently (`force_refresh` on 401), prevents duplicate/concurrent per-user syncs via `threading.Lock` + cooldown dedupe, cleans up imported intervals on `DELETE /auth/google-calendar`, and exposes `POST /auth/google-calendar/sync`.
  - **Scheduler, Validation & Automatic Frontend Triggers (`backend/services/state.py`, `App.jsx`, `SettingsPage.jsx`, `AvailabilityPage.jsx`, `CalendarPage.jsx`):** Included `external_busy_blocks` in `UserState.get_effective_time_blocks()` / `get_effective_time_blocks_for_date()` so existing auto-allocation, EDF feasibility, recovery reservation, manual move conflicts, and task reflow respect Google busy intervals while keeping `AvailabilityPage` manual `Busy Commitments` editable-only and rendering read-only `Google Busy` blocks on `CalendarPage`. Wired auto-sync on workspace open, OAuth reconnect, every 10 minutes while open, and `Sync Now` / `Last synced` / error reporting in `SettingsPage.jsx`.

- **Google Calendar Integration (Expanded Scope: Events v3, Appointments/Meetings & Read-Only Google Tasks v1):**
  - **Minimal Read-Only Scope Upgrade (`backend/services/google_calendar_oauth.py`, `backend/routes/google_calendar.py`):** Upgraded OAuth scopes to `openid`, `https://www.googleapis.com/auth/userinfo.email`, `https://www.googleapis.com/auth/calendar.events.readonly`, and `https://www.googleapis.com/auth/tasks.readonly` (no write permissions). Existing FreeBusy-only connections cleanly detect `requires_scope_upgrade=True` / `needs_reauth=True` and prompt `Reconnect Google Calendar` in Settings without losing existing snapshots.
  - **Events API v3 + Google Tasks API v1 Reconciliation (`backend/services/db.py`, `backend/services/google_calendar_sync.py`):** Extended `google_calendar_busy_intervals` with `google_event_id`, `title`, and `event_type` (`event`, `appointment`, `out_of_office`, `focus_time`, `from_gmail`) filtered cleanly for `status != 'cancelled'`, `transparency != 'transparent'`, and `eventType != 'workingLocation'` with `singleEvents=true` recurrence expansion over the 30-day horizon. Added `google_imported_tasks` table (`user_id`, `google_tasklist_id`, `google_task_id`, `title`, `notes`, `due_date`, `completed`, `completed_at`, `scheduled_*`, `time_precision`, `updated_at_google`) reconciled in SQLite per user, returned in `GET /tasks` and `GET /tasks/history` with negative synthetic IDs and `source='google_tasks'`, `read_only=True`, and deleted cleanly alongside busy intervals on `DELETE /auth/google-calendar`.
  - **Date-Only vs. Fixed-Time Scheduling & HTTP 403 Protection (`backend/services/state.py`, `backend/services/scheduler.py`, `backend/routes/tasks.py`):** Confirmed against Google Tasks v1 docs that `due` discards time-of-day (`date_only` stays unscheduled with explicit API limitation reason and never fabricates durations/times). Fixed-time external tasks (`time_precision='fixed_time'`) render at exact timestamps (`is_external=True`, `read_only=True`), stay excluded from automatic reflow, and reserve intervals in `UserState._reserved_external_intervals_for_date` so local tasks never overlap them. Every task mutation route (`PUT`, `PUT /series`, `PATCH /completion`, `DELETE`, `DELETE /series`, `POST /reschedule`) rejects imported Google Task IDs with HTTP `403`.
  - **Frontend Read-Only Indicators, Event Labels & Sync Coalescing (`frontend/src/App.jsx`, `SettingsPage.jsx`, `CalendarPage.jsx`, `TasksPage.jsx`, `TodayPage.jsx`, `editorial.css`):** Displayed `Google · <Event/Appointment Title>` on Calendar busy blocks, `Google Task · Read-only` badges and date-only due limitation notices across Tasks, History, Today, and Calendar, disabled checkboxes/Reopen/Edit/Delete/drag/`Move…`/`Move to…`/Reschedule controls for read-only Google items, surfaced `imported_tasks_count` and scope-upgrade state in Settings, refreshed tasks + history + schedule + time blocks together on sync/disconnect, and coalesced quiet background syncs with explicit `Sync Now` via in-flight promise waiting.

---

## Architecture & Important File Locations
- **Backend Entry & Routers:** `backend/main.py`, `backend/routes/{auth,availability,energy,feedback,google_calendar,readiness,settings,tasks}.py`
- **Schemas & Persistence:** `backend/models/schemas.py`, `backend/services/db.py`, `backend/services/google_calendar_oauth.py`, `backend/services/google_calendar_sync.py`, `backend/services/profile_pictures.py`, `backend/services/recurrence.py` (SQLite WAL, `data/dayplan.db` default, override via `DAYPLAN_DB_PATH`)
- **State, Readiness, Insights & Scheduling:** `backend/services/state.py`, `backend/services/readiness.py`, `backend/services/insights.py`, `backend/services/scheduler.py`
- **ML Pipeline & Evaluation:** `backend/ml/personalization.py` (`StandardScaler -> LogisticRegression` on `[energy, difficulty, duration]`; LOOCV gated at `>= 10` records and `>= 2` per class)
- **Backend Tests:** `backend/test_api.py`, `backend/tests/{test_concurrent_task_ids,test_deadline_scheduling,test_google_calendar_oauth,test_google_calendar_sync,test_history_and_notes,test_pass1_fixes,test_profile_picture,test_recurring_tasks,test_user_settings,test_wearable_integration}.py`
- **Frontend Entry & API Client:** `frontend/src/App.jsx`, `frontend/src/services/api.js`, `frontend/src/services/insights.js`
- **Frontend Utilities & Pages:** `frontend/src/utils/{helpers,deadlineWarnings,mlInsights,navigation,profilePicture,theme,wearable}.js`, `frontend/src/components/{Header.jsx,ModalDialog.jsx,NavigationWheel.jsx,RecurrenceFields.jsx,editorial/{ArtworkOrnaments,CursorAuraLayer,VerticalClock,useRevealOnScroll}.{jsx,js},pages/{HomePage,TodayPage,CalendarPage,TasksPage,AvailabilityPage,ReadinessPage,InsightsPage,FeedbackPage,SettingsPage}.jsx}`, `frontend/src/index.css`, `frontend/src/styles/editorial.css`
- **Frontend Tests:** `frontend/src/services/api.test.js`, `frontend/src/utils/{deadlineWarnings,mlInsights,navigation,profilePicture,theme,wearable}.test.js`, `frontend/src/components/{Header,ModalDialog,NavigationWheel,RecurrenceFields}.test.jsx`, `frontend/src/components/pages/{HomePage,TodayPage,CalendarPage,FeedbackPage,TasksPage,ReadinessPage,SettingsPage}.test.jsx`, and `frontend/e2e/{auth,editorial-redesign,tasks-and-recurrence,availability-and-calendar,feedback-and-insights,readiness-and-settings,responsive-and-theme}.spec.js`

---

## Key API Contracts
- **Auth & Google Calendar Sync:** `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`, `PUT /auth/profile-picture`, `DELETE /auth/profile-picture`, `POST /auth/google-calendar/authorize`, `GET /auth/google-calendar/callback`, `GET /auth/google-calendar/status`, `POST /auth/google-calendar/sync`, `DELETE /auth/google-calendar`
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
- **Editorial Redesign Node Unit Tests (`npm run test:unit`):** **105 passed, 0 failed**.
- **Editorial Redesign Vitest Component Tests (`npm run test:components`):** **11 files, 25 passed, 0 failed**.
- **Editorial Redesign Playwright E2E Tests (`npm run test:e2e`):** **7 specs, 20 passed, 0 failed** (`chromium`).
- **Editorial Redesign Combined Frontend Tests (`npm run test:all`):** **150 passed, 0 failed** (`105` Node + `25` Vitest + `20` Playwright).
- **Editorial Redesign Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (58 files, 104 rules).
- **Editorial Redesign Production Build (`vite build`):** Passed (44 modules).
- **Editorial Redesign Backend Regression (`pytest -q`):** **232 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **Editorial Redesign Diff Check:** `git diff --check` passed.
- **Editorial V2 Node Unit Tests (`npm run test:unit`):** **105 passed, 0 failed**.
- **Editorial V2 Vitest Component Tests (`npm run test:components`):** **11 files, 26 passed, 0 failed**.
- **Editorial V2 Playwright E2E Tests (`npm run test:e2e`):** **7 specs, 21 passed, 0 failed** (`chromium`).
- **Editorial V2 Combined Frontend Tests (`npm run test:all`):** **152 passed, 0 failed** (`105` Node + `26` Vitest + `21` Playwright).
- **Editorial V2 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (57 files, 104 rules).
- **Editorial V2 Production Build (`vite build`):** Passed (44 modules).
- **Editorial V2 Backend Regression (`pytest -q`):** **232 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **Editorial V2 Diff Check:** `git diff --check` passed.
- **Editorial V3 Node Unit Tests (`npm run test:unit`):** **109 passed, 0 failed**.
- **Editorial V3 Vitest Component Tests (`npm run test:components`):** **11 files, 28 passed, 0 failed**.
- **Editorial V3 Playwright E2E Tests (`npm run test:e2e`):** **7 specs, 24 passed, 0 failed** (`chromium`).
- **Editorial V3 Combined Frontend Tests (`npm run test:all`):** **161 passed, 0 failed** (`109` Node + `28` Vitest + `24` Playwright).
- **Editorial V3 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (60 files, 104 rules).
- **Editorial V3 Production Build (`vite build`):** Passed (45 modules).
- **Editorial V3 Full Backend Suite (`pytest -q`):** **236 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **Editorial V3 Diff Check:** `git diff --check` passed.
- **Google Calendar Phase 1 Node Unit Tests (`npm run test:unit`):** **110 passed, 0 failed**.
- **Google Calendar Phase 1 Vitest Component Tests (`npm run test:components`):** **11 files, 29 passed, 0 failed**.
- **Google Calendar Phase 1 Playwright E2E Tests (`npm run test:e2e`):** **7 specs, 25 passed, 0 failed** (`chromium`).
- **Google Calendar Phase 1 Combined Frontend Tests (`npm run test:all`):** **164 passed, 0 failed** (`110` Node + `29` Vitest + `25` Playwright).
- **Google Calendar Phase 1 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (60 files, 104 rules).
- **Google Calendar Phase 1 Production Build (`vite build`):** Passed (45 modules).
- **Google Calendar Phase 1 Full Backend Suite (`pytest -q`):** **240 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **Google Calendar Phase 1 Diff Check:** `git diff --check` passed.
- **Google Calendar Phase 2 Node Unit Tests (`npm run test:unit`):** **110 passed, 0 failed**.
- **Google Calendar Phase 2 Vitest Component Tests (`npm run test:components`):** **11 files, 30 passed, 0 failed**.
- **Google Calendar Phase 2 Playwright E2E Tests (`npm run test:e2e`):** **7 specs, 25 passed, 0 failed** (`chromium`).
- **Google Calendar Phase 2 Combined Frontend Tests (`npm run test:all`):** **165 passed, 0 failed** (`110` Node + `30` Vitest + `25` Playwright).
- **Google Calendar Phase 2 Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (60 files, 104 rules).
- **Google Calendar Phase 2 Production Build (`vite build`):** Passed (45 modules).
- **Google Calendar Phase 2 Full Backend Suite (`pytest -q`):** **244 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **Google Calendar Phase 2 Diff Check:** `git diff --check` passed.
- **Google Expanded Scope Node Unit Tests (`npm run test:unit`):** **110 passed, 0 failed**.
- **Google Expanded Scope Vitest Component Tests (`npm run test:components`):** **11 files, 32 passed, 0 failed**.
- **Google Expanded Scope Playwright E2E Tests (`npm run test:e2e`):** **7 specs, 25 passed, 0 failed** (`chromium`).
- **Google Expanded Scope Combined Frontend Tests (`npm run test:all`):** **167 passed, 0 failed** (`110` Node + `32` Vitest + `25` Playwright).
- **Google Expanded Scope Frontend Lint (`oxlint`):** **0 warnings, 0 errors** (60 files, 104 rules).
- **Google Expanded Scope Production Build (`vite build`):** Passed (45 modules).
- **Google Expanded Scope Full Backend Suite (`pytest -q`):** **244 passed, 0 failed** (3 existing `slowapi` deprecation warnings).
- **Google Expanded Scope Diff Check:** `git diff --check` passed.
- **M12 Flexible Scheduling & Start-of-Day Node Unit Tests (`npm run test:unit`):** **112 passed, 0 failed**.
- **M12 Vitest Component Tests (`npm run test:components`):** **11 files, 33 passed, 0 failed**.
- **M12 Playwright E2E Tests (`npm run test:e2e`):** **7 specs, 26 passed, 0 failed** (`chromium`).
- **M12 Combined Frontend Tests (`npm run test:all`):** **171 passed, 0 failed** (`112` Node + `33` Vitest + `26` Playwright).
- **M12 Frontend Lint (`oxlint`):** **0 errors, 2 pre-existing `react(purity)` warnings on `App.jsx`** (60 files, 104 rules).
- **M12 Production Build (`vite build`):** Passed (45 modules).
- **M12 Full Backend Suite (`pytest -q` & `pytest tests test_api.py -q`):** **255 passed, 0 failed** in both default and reversed module orders (3 existing `slowapi` deprecation warnings).
- **M12 Diff Check:** `git diff --check` passed.
- **M12.1 Manual Calendar Moves & Preferred Hours Layout:** The Add Time panel wraps long titles and controls without horizontal overflow at desktop/mobile widths. Whole-task moves preview each work segment and recovery break; rejected moves retain the dialog and show the server validation detail. Partial moves preserve scheduled/unscheduled duration, allow moving a single scheduled slice, and present chronological Part labels while retaining stable section identity.
- **M12.1 Focused Backend Tests:** `tests/test_requested_task_behaviors.py` **8 passed**.
- **M12.1 Focused Calendar Component Tests:** `CalendarPage.test.jsx` **9 passed**; full Vitest suite **11 files, 39 passed**.
- **M12.1 Frontend Unit Tests:** **112 passed**. Preferred Hours layout E2E: **1 passed** at desktop and mobile widths, including long content.
- **M12.1 Frontend Lint & Build:** `oxlint` **0 errors, 2 existing `react(purity)` warnings**; production build passed.
- **M12.1 Focused Backend Regressions:** `tests/test_requested_task_behaviors.py` + `tests/test_deadline_scheduling.py`: **45 passed, 0 failed** (5 deprecation warnings). Test clocks now freeze both the scheduler and the task route's imported clock; production date validation is unchanged.
- **Final Full Backend Suite (`pytest -q`):** **267 passed, 0 failed** (5 existing deprecation warnings).
- **Final Frontend Suite (`npm run test:all`):** **178 passed, 0 failed** (`112` Node unit + `39` Vitest component + `27` Playwright E2E).
- **Final Frontend Lint (`oxlint`):** **0 errors, 2 existing `react(purity)` warnings** in `App.jsx`.
- **Final Production Build (`vite build`):** Passed.
- **Final Diff Check (`git diff --check`):** Passed.

---

## Known Defects vs. Scheduler & Product Limitations

### Confirmed UI / Runtime Defect
1. **Feedback Page `IndexSizeError` (Unreproduced):** Neither code inspection (zero `Range.setEnd` / `setSelectionRange` calls in `frontend/src`) nor M08.1/M11.4 browser and text-selection rerender tests reproduced `IndexSizeError`. The root cause remains unconfirmed; no speculative workaround was introduced. Unstable history keys and missing `created_at` fields were resolved cleanly.

### Known Scheduler Limitations (Design Scope, Not Defects)
1. **Fixed Manual Placements:** Manual placements stay fixed during automatic reflow. Placements longer than the configured continuous-work limit are represented as work sections with the required recovery break; a move is rejected if the full placement and break cannot fit.
2. **Greedy `protected_tasks` Admission:** Under overloaded in-horizon deadlines, `protected_tasks` admits tasks greedily in `-score` order rather than maximizing completed task count or total weighted value.
3. **No Global Optimization:** Uses score-ordered forward allocation with an EDF feasibility guard rather than an exact ILP/CP-SAT global solver.
4. **Fixed Circadian Profile:** Slot matching uses the existing fixed hourly profile and is not personalized from biological measurements or learned predictions.
5. **Occurrence exception scope:** A skipped or individually deleted occurrence is permanent; this milestone does not add a per-occurrence restore action or recurrence-specific exception editing.

### Remaining Product & Test Gaps
- Dedicated component-level Vitest DOM suites remain absent for `App.jsx`, `AvailabilityPage.jsx`, and `InsightsPage.jsx` (covered end-to-end by Playwright suites).
- Nested interactive button structure inside `.calendar-task-block` and `.unscheduled-card` (`CalendarPage.jsx`) stays wrapped for layout preservation (keyboard events guarded) and remains a future cleanup candidate.
- Unused `recharts` dependency in `frontend/package.json` and unused endpoints in UI (`/availability/weekly/preview`, `/readiness/history`).

---

## Prioritized Roadmap & Recommended Next Milestone
1. **M00–M12 Complete:** Ready for academic demonstration, Phase 3 Google Calendar write synchronization, and release review. Future extensions (`docs/deep-research-specification/deep-research-report.md`): Google Calendar Phase 3 write-back, real wearable SDK synchronization, offline hyperparameter tuning, and refactoring nested calendar card buttons.

### M08 Acceptance Criteria
- M08.1 browser verification covers deadline warnings, Insights ML states, Calendar alignment, logout, and 375px layout; the reported Feedback exception remains unreproduced.
- M08.2 auto-scheduling never uses elapsed same-day clock time; current local time is rounded up to 15 minutes. Manual placements and future-day scheduling remain unchanged.
- M08.3 prefers compatible hours from the existing deterministic circadian profile, without overriding deadlines or feasibility; unavailable data preserves chronological fallback.
- Full backend verification and `git diff --check` pass. The Feedback `IndexSizeError` remains unreproduced; the circadian profile remains a fixed heuristic rather than a personalized biological measurement. Frontend tests, lint, and build were verified for M08.1.
