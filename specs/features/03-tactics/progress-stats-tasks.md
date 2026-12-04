# Tactics progress stats Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Home's tactics chart leads to a `/stats/tactics` page with each theme's miss rate over
time; the Tactics tab becomes training only; the review board shows the game date and the
position's review history after solving.

**Spec (read first):** [progress-stats.md](progress-stats.md). Decisions D1–D4 there are settled;
don't reopen them.

**Tech stack:** FastAPI, async SQLAlchemy/aiosqlite, React 18 + TypeScript, react-router-dom 6,
Vitest.

## Global constraints

- No schema change, no migration, no new setting.
- Tests write rows straight into the test DB with `sqlite3` (see `tests/test_tactics_api.py`'s
  helpers `_con`, `_game`, `_tactic` and `tests/helpers.py`'s `make_user`, `user_id`); use the
  shared `client` from `tests/conftest.py`, never a second `TestClient`.
- `make lint` stays at 0 errors. Run touched test files while iterating, `uv run pytest` before
  each commit, `cd frontend && npm run build && npm test` after frontend changes.
- Branch `claude/tactics-progress-stats` off `main`; one PR against `main`, auto-merge on.
- Woodpecker behaviour doesn't change (only its import of the month helper, Task 1).

## Task 1: month helper in progress_service

**Files:** `app/services/progress_service.py`, `app/services/woodpecker_service.py`,
`tests/test_tactic_rate.py` (or a new `tests/test_progress_months.py`).

- [ ] Move `woodpecker_service._month_of(played_at, tz_name) -> str` to
  `progress_service.month_of` unchanged (naive UTC in, `"YYYY-MM"` in the user's tz, bad tz →
  UTC). Woodpecker imports it.
- [ ] Add `last_months(now_utc: datetime, tz_name: str, n: int) -> list[str]`: the `n` calendar
  months ending with the current one in that tz, oldest first.
- [ ] Tests: `month_of` across a tz month boundary (`2026-11-30 23:30 UTC` in
  `Europe/Zurich` → `"2026-12"`); `last_months(…, 3)` on `2027-01-15` → `["2026-11", "2026-12",
  "2027-01"]`; invalid tz falls back to UTC. Woodpecker tests still pass.

## Task 2: `GET /stats/tactic-themes`, remove `/tactics/themes`

**Files:** `app/routes/stats.py`, `app/routes/tactics.py`, `app/models/schemas.py`,
`tests/test_tactics_api.py` (move the three `/tactics/themes` tests),
`tests/test_tactic_theme_stats.py` (new).

- [ ] Schemas: `ThemeMonth {month: str, missed: int, allowed: int, found: int,
  miss_rate: float | None}`; `ThemeTrend(ThemeStat) + by_month: list[ThemeMonth]`;
  `TacticThemesOut {months: list[str], themes: list[ThemeTrend]}`.
- [ ] Route `GET /stats/tactic-themes?months=12` (`Query(12, ge=1, le=36)`): select
  `Tactic.themes, Tactic.outcome, AnalyzedGame.played_at` for the user. Totals, the 3-moment
  rule and ordering exactly as the current `weak_themes` (reuse/move `_theme_stat` and
  `MIN_MOMENTS` into the stats route). `by_month`: one entry per `last_months(...)` month;
  tactics outside the window count in totals only. Month `miss_rate` =
  `round(missed / (missed + found), 2)` when `missed + found >= 2`, else `None`.
- [ ] Delete `weak_themes` from `routes/tactics.py` (drop the router if empty, and its
  `include_router` in `main.py`).
- [ ] Tests (new file): ordering and 3-moment rule (ported); multi-theme tactic counts in each;
  untagged → `theme: null` last; `by_month` length = `months` length and aligned; a month with
  one moment has `miss_rate: null`, one with 2 has a number; a tactic 13 months old is in the
  totals but no `by_month` entry; month bucketing uses the user's timezone (set
  `users.timezone`); other users' tactics excluded; 401 without a token.

## Task 3: `history` on `/reviews/tactic`

**Files:** `app/models/schemas.py`, `app/services/tactic_payload.py`, `app/routes/reviews.py`,
`tests/test_tactics_api.py`.

- [ ] Schema `TacticHistory {times: int, answers: int, right: int, last_wrong_at: str | None}`;
  `TacticPractice.history: TacticHistory | None = None`.
- [ ] `tactic_history(db, user, tactic_id) -> TacticHistory` in `tactic_payload.py`:
  `ReviewLog` joined to `ReviewCard` where `kind == "tactic"` and `tactic_id` matches and
  `ReviewLog.user_id == user.id`. `right` counts `good` and `easy`; `times` = distinct
  `month_of`-style local dates (add a `local_date` helper beside `month_of`, same tz rules);
  `last_wrong_at` = max `reviewed_at` with grade `again`, ISO.
- [ ] `next_tactic` sets `payload.history` after `tactic_payload(...)`. Woodpecker untouched
  (history stays `None`).
- [ ] Tests: a never-reviewed tactic → `{times: 0, answers: 0, right: 0, last_wrong_at: null}`;
  logs on two different cards (find step 0 and step 1) of the same tactic both count; logs of
  another tactic don't; `easy` counts as right; two answers the same local day = 1 time;
  Woodpecker's payload has `history: null`.

## Task 4: frontend — types, api, shared rate chart, Home link

**Files:** `frontend/src/types.ts` (or wherever `ThemeStat` lives — grep), `services/api.ts`,
`components/TacticRateChart.tsx` (new), `pages/HomePage.tsx`.

- [ ] Types for D3/D4 (`ThemeMonth`, `ThemeTrend`, `TacticThemes`, `TacticHistory`,
  `TacticPractice.history?: TacticHistory | null`). `getTacticThemes(months = 12)` in `api.ts`;
  remove `getThemeStats`.
- [ ] Extract Home's rate chart block (the `solidWeeks` rule, `RATE_*` constants, phase filter,
  placeholder card) into `TacticRateChart` with props `{ points, phase, onPhaseChange,
  titleLink?: string }`; when `titleLink` is set, the title is a `Link` and the header gets a
  "Themes →" `Link` (also in the placeholder card). Home passes `titleLink="/stats/tactics"`;
  data fetching stays in Home.

## Task 5: `/stats/tactics` page, Tactics tab cleanup

**Files:** `pages/TacticsStatsPage.tsx` (new), `components/Sparkline.tsx` (new), `App.tsx`,
`components/TacticsPractice.tsx`, `pages/TacticsPage.tsx`, delete `components/WeakThemes.tsx`,
CSS in the existing stylesheet, `components/Sparkline.test.tsx` (new),
`pages/TacticsStatsPage.test.tsx` (new).

- [ ] Route `/stats/tactics` → `TacticsStatsPage` in `App.tsx` (signed-in routes).
- [ ] Page per spec D1: back link to Home, `TacticRateChart` (own fetch of
  `getTacticRate(12, phase)`, no `titleLink`), themes table with a `Sparkline` column, selected
  theme via `useSearchParams` (`theme` key; `none` ↔ `null`), `ComboChart` for it
  (`bar` = missed + found, `line` = miss_rate × 100, `lineMax 100`, `lineSuffix '%'`), empty
  state text from the spec. Labels via `themeLabel()`.
- [ ] `Sparkline {values: (number | null)[], max?: number}`: inline SVG polyline, nulls break the
  line (separate segments), single isolated points drawn as a dot, `aria-hidden`, nothing
  rendered when every value is null.
- [ ] Remove `<WeakThemes />` from `TacticsPractice`, delete the component, fix the TacticsPage
  doc comment.
- [ ] Tests: Sparkline splits segments on null and renders nothing for all-null;
  TacticsStatsPage (mock `api.ts`) selects a theme on row click, sets `?theme=`, and a second
  click clears it; empty state shows when `themes` is empty.

## Task 6: game date and history on the tactic board

**Files:** `components/TacticLinePlayer.tsx`, `components/TacticLinePlayer.test.tsx` (new or
existing), CSS.

- [ ] In the `done` panel, the game line becomes "Your game vs {opponent} · {date} · move {n}"
  (one link). Date formatting per spec D4, in a small helper (`formatGameDate`).
- [ ] Below it, in `mode === 'review'` with `t.history` set, the history line per spec D4
  (first-time wording, plurals, omitted "last wrong" part; `last_wrong_at` formatted
  `{day: 'numeric', month: 'short'}`).
- [ ] Tests: the history line renders the three variants (first time; with last wrong; without);
  not rendered in drill mode or when `history` is null; the date shows in both modes.

## Task 7: wrap up

- [ ] Full `uv run pytest`, `make lint`, `cd frontend && npm run build && npm test`.
- [ ] Check in the browser (dev server): Home link → page, theme select/deselect, a review to the
  end shows date + history, Woodpecker drill shows the date and no history.
- [ ] Project-log entry in `CLAUDE.md` (what shipped, PR, that `/tactics/themes` is gone);
  update CLAUDE.md's "`routes/tactics.py` (`GET /tactics/themes` …)" line and the
  `/tactics is TacticsPractice + WeakThemes` note.
- [ ] PR against `main`, auto-merge on.
