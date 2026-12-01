# W4 — Daily rings and goals

Part of [app-structure](requirements.md) (decision 8). Start after W2 is merged (Home has a
`<div id="rings">` slot); can run alongside W3.

## Design

**What a ring counts:** items finished today, against the user's goal for that area.
- **Tactics:** a tactic line played to its end in the trainer (any card type, right or wrong).
- **Openings:** an opening variation played to its end: a review run, or a learn/drill run in a
  course.
- A ring is closed when `done ≥ goal`. Past the goal it shows full, with the count ("12 / 10").
- Only areas that have training get a ring: `openings`, `tactics` now; `endgames` and `strategy`
  are added by their phases (the area list is one constant, `RING_AREAS`).

**Day boundary:** the user's own midnight. `User.timezone` (IANA name, default `"UTC"`); the
frontend sends `Intl.DateTimeFormat().resolvedOptions().timeZone` through `PUT /settings` once
after sign-in when it differs from the stored one.

**Data:**
- `User.goal_tactics` (int, default 10), `User.goal_openings` (int, default 5); ADD COLUMN
  migrations; both in `GET/PUT /settings` (range 1–100).
- New table `training_runs`: `id, user_id, area ("tactics"|"openings"), ref (str: tactic id or
  course id), run_id (client UUID, unique), finished_at (UTC)`. Append-only, like `ReviewLog`.

**API:**
- `POST /training/runs {area, ref, run_id}` → 204; a repeated `run_id` is ignored (no double
  count on a retry).
- `GET /training/today` → `[{area, done, goal}]` for `RING_AREAS`, `done` = runs since the
  user's local midnight.

**UI:**
- Home: concentric rings, one per area (outer = openings, inner = tactics), as inline SVG
  (`stroke-dasharray`), each with its own colour token in `:root` (light and dark), a label and
  "done / goal" beside it. Each ring and label links to its section. Closed ring: full stroke and
  a check mark. Fits at 375 px.
- The tactics trainer and the opening players (course review, course learn/drill) post a run when
  a line ends.
- Settings: "Daily goals" with the two numbers.

## Tasks

### Task 1: Backend

**Files:** `app/models/db_models.py`, `app/db.py`, `app/routes/settings.py`, new
`app/routes/training.py` (registered in `app/main.py`), `app/models/schemas.py`, tests
`tests/test_training_rings.py` (new), `tests/test_migrations.py`.

**Interfaces:** `RING_AREAS = ("openings", "tactics")`; `TrainingRun` model;
`RingOut(area: str, done: int, goal: int)`.

- [ ] Failing tests:
  - `test_post_run_idempotent`: same `run_id` twice → one row.
  - `test_today_counts_local_day`: user in `"America/New_York"`, runs at 03:00 UTC and 06:00 UTC
    on Dec 2 → at 12:00 UTC Dec 2, `done == 1` (03:00 UTC is still Dec 1 in New York).
  - `test_today_defaults`: new user → `[{openings, 0, 5}, {tactics, 0, 10}]`.
  - `test_goals_in_settings`: `PUT /settings {goal_tactics: 15}` → `GET /training/today` shows
    goal 15; `goal_tactics: 0` → 422.
  - `test_timezone_validated`: `PUT /settings {timezone: "Mars/Base"}` → 422.
  - `test_migration_adds_goal_columns`.
- [ ] Implement (`zoneinfo` for the day boundary); `uv run pytest`, `make lint` pass.
- [ ] Commit `Daily rings: goals, training runs, today's progress`.

### Task 2: Frontend

**Files:** new `frontend/src/components/Rings.tsx`, `frontend/src/pages/HomePage.tsx`,
`frontend/src/services/api.ts` (`postTrainingRun`, `getToday`), the tactics trainer and opening
players (post a run when a line ends), Settings (goals), `App.tsx` (send the timezone after
sign-in), colour tokens in the stylesheet.

- [ ] Implement; `npm run build` passes.
- [ ] Browser check: finish one tactic and one opening variation → both rings move; set the tactics
  goal to 1 → the tactics ring closes; dark mode; 375 px width. Screenshots.
- [ ] Commit `Home: daily rings`; CLAUDE.md (architecture bullet, log line); PR with auto-merge.
