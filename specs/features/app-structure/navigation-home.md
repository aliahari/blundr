# W2 — Router, Home, four sections, tactics stats

Part of [app-structure](requirements.md) (decisions 1–3, 9). Start after W1 is merged.

## Design

**Today:** `App.tsx` keeps `view: 'dashboard' | 'learn' | 'repertoire' | 'settings'` in
`useState` and a `learnTab`; `LearnView.tsx` holds the tactics/openings tabs; `Dashboard.tsx`
shows stats and charts from `/stats/overview`, `/stats/timeline`, `/stats/blunder-rate`,
`/stats/repertoire-depth`. `App.tsx` reads `#auth=` / `#auth_error=` once on mount.

**Routes** (`react-router-dom` 6.x, exact version pinned in `package.json`, `BrowserRouter`):

| Path | Page |
|---|---|
| `/` | Home: stats, rings slot (W4 fills it) |
| `/openings` | redirects to `/openings/white` |
| `/openings/:color` | the colour page (today's `ColourHome` and course list; W3 reworks it) |
| `/openings/:color/courses/:courseId` | redirects to `/openings/:color`, whose course list has Review and Learn (course-review-learn.md C3) |
| `/openings/:color/courses/:courseId/review` | the course's line review (`OpeningPractice`), no colour tabs |
| `/openings/:color/courses/:courseId/learn` | the course board (`CourseView`), no colour tabs |
| `/openings/:color/repertoire` | the repertoire overview (today's `OverviewView`) |
| `/openings/practice` | today's whole-line practice (`OpeningPractice`), until W3 moves review into courses |
| `/tactics` | the tactics trainer and weak themes (from #57) |
| `/strategy`, `/endgames` | "Coming soon" page: one sentence on what the area will train (from the mission's table) |
| `/settings` | Settings |
| `*` | redirect to `/` |

- Top nav: Home · Openings · Tactics · Strategy · Endgames, profile → Settings; `NavLink` marks
  the active one. Works at phone width (wraps or scrolls, no horizontal page scroll).
- Signed out: the landing page at every path. The `#auth=` fragment is still read once on mount
  and stripped (`history.replaceState`), then the user lands on `/`.
- **Home:** today's Dashboard content without blunders: games analysed, tactics found
  (missed / allowed), due now per area, and the charts: **tactical mistakes per 100 of your
  moves per week** (replaces the blunder rate) and **% of games where you left your repertoire**.
  A `<div id="rings">` slot at the top, empty until W4.
- **Stats API, renamed to tactics:**
  - `GET /stats/tactic-rate?weeks=&phase=` → same shape as today's blunder-rate points with
    `tactics` instead of `blunders`, counting `Tactic` rows with outcome `missed` or `allowed`
    (one per ply even if both). `progress_service.blunder_rate_by_week` is generalised to take the
    set of plies per game, so both counts share it.
  - `GET /stats/overview`: `total_blunders` → `tactics_missed`, `tactics_allowed`;
    `blunders_mastered` → `tactics_mastered` (tactics whose cards all have ≥ 3 consecutive right
    answers).
  - `GET /stats/timeline`: `blunders` → `tactics`.
  - `GET /stats/blunder-rate` is removed.
- CLAUDE.md's Frontend paragraph: "no router" → react-router, routes in `App.tsx`.

## Tasks

### Task 1: Tactics stats API

**Files:** `app/services/progress_service.py`, `app/routes/stats.py`, `app/models/schemas.py`,
`tests/test_blunder_rate.py` → `tests/test_tactic_rate.py`, tests touching overview/timeline.

- [ ] Failing tests: `test_tactic_rate_counts_missed_and_allowed` (a week with 40 user moves, one
  missed, one allowed at another ply, one found → `tactics == 2`, `rate == 5.0`);
  `test_same_ply_counts_once` (missed + allowed at one ply → 1); `test_overview_tactic_fields`;
  `test_timeline_tactics`; `test_blunder_rate_gone` (404).
- [ ] Implement; `uv run pytest`, `make lint` pass.
- [ ] Commit `Stats: tactics replace blunders`.

### Task 2: Router and sections

**Files:** `frontend/package.json`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, new
`frontend/src/pages/` (`HomePage.tsx`, `OpeningsPage.tsx`, `TacticsPage.tsx`,
`ComingSoonPage.tsx`, `SettingsPage.tsx` wrapping existing components), delete
`LearnView.tsx`; `RepertoireTab.tsx` splits into the routed pages (its internal view state goes).

- [ ] Add `react-router-dom` (exact version); routes as in the table; nav with `NavLink`.
- [ ] Move the existing components under their routes, replacing callbacks like `onOpenLearn`
  with links.
- [ ] `cd frontend && npm run build` passes.
- [ ] Commit `Frontend: routed Home and four sections`.

### Task 3: Home

**Files:** `frontend/src/pages/HomePage.tsx` (from `Dashboard.tsx`), `frontend/src/services/api.ts`,
`frontend/src/types/index.ts`.

- [ ] Rename the stats to tactics (Task 1's shapes), the rate chart to "Tactical mistakes per 100
  moves", remove every "blunder" string in `frontend/src` (`grep -ri blunder frontend/src` returns
  nothing user-visible), add the empty rings slot.
- [ ] Build passes. In the browser: every nav item, Back and Forward, a refresh on
  `/openings/black` and on a course URL, the sign-in redirect landing on `/`, phone width (375 px).
  Screenshot each page.
- [ ] Commit `Home: tactics stats`; CLAUDE.md (Frontend paragraph, log line); PR with auto-merge.
