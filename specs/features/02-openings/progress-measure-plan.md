# Phase 2 Progress Measure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Dashboard's "Moves in your repertoire" chart with "How often you leave your
repertoire": per week, the % of games that reached a prepared position where you then played a
different move.

**Architecture:** A pure function in `progress_service.py` classifies one game (counted? left?)
with the existing `follow_repertoire`; `/stats/repertoire-depth` replays the week's games against
the current repertoire on every request (nothing stored); the Dashboard chart reads the new fields.

**Tech Stack:** FastAPI, async SQLAlchemy, python-chess, React 18 + TypeScript.

**Spec:** [progress-measure.md](progress-measure.md). Read it first.

## Global Constraints

- A game **counts** when, replayed against the current repertoire of its colour, at least one of
  the user's moves was played from a prepared position. It **left** when `follow_repertoire`
  returns a `Deviation` with `side == "user"`. Opponent exits are not counted or shown.
- Computed on read from `AnalyzedGame.positions`; games without `positions` are skipped. Do not
  read or change `repertoire_exit_ply`, `repertoire_plies`, `repertoire_checked_at`, or the
  deviation check (`deviation_service.py`).
- Weeks are Monday-based by `played_at`, via `progress_service.week_start`.
- The chart appears once there are `RATE_MIN_WEEKS` weeks with at least `RATE_MIN_GAMES` counted games.
- Out of scope: `avg_moves_in_repertoire` on the overview graph (`routes/repertoire.py`) stays as it is.

## Review Focus

1. **A colour with no repertoire.** That colour's games are skipped, not counted as "left" →
   Task 1 test `test_endpoint_skips_colour_without_repertoire`.
2. **Opponent leaves on move 1 as Black** (1.d4 when Black only prepared against 1.e4): not
   counted → Task 1 test `test_opponent_exit_before_prepared_not_counted`.
3. **Repertoire changes after a game was checked:** the endpoint reflects the new repertoire at
   once, without a recheck → Task 1 test `test_endpoint_follows_current_repertoire`.
4. **Corrupt or illegal stored move:** the game is classified up to that point, never a 500
   (`follow_repertoire` already stops there) → Task 1 test `test_illegal_move_stops_cleanly`.
5. **Weeks with games but none counted:** `left_pct` is None (a gap), not 0 → Task 1 test
   `test_week_without_counted_games_is_gap`.

---

### Task 1: Backend — classify games and change the endpoint

**Files:**
- Modify: `app/services/progress_service.py` (replace `CheckedGame` and `repertoire_depth_by_week`),
  `app/models/schemas.py` (`RepertoireDepthPoint`), `app/routes/stats.py` (`repertoire_depth`)
- Test: `tests/test_repertoire_depth.py` (rewrite `TestDepthByWeek` and `TestDepthEndpoint`; keep
  `TestPliesFollowed`, which tests `follow_repertoire`)

**Interfaces:**
- Produces:
  - `left_repertoire(positions: list[dict], color: str, repertoire: Mapping[str, str]) -> tuple[bool, bool]`
    in `progress_service.py`: `(counted, left)`. Built on `repertoire_service.follow_repertoire`.
    Counted = a user deviation, or at least one user move among the `followed` plies (White's
    moves are odd plies, Black's even).
  - `@dataclass RepertoireGame(played_at: datetime, counted: bool, left: bool)`.
  - `left_by_week(games: list[RepertoireGame], *, first_week: date, weeks: int) -> list[dict]`:
    one point per week, oldest first, `{week, games, left, left_pct}`. `games` = counted games,
    `left` = how many of them left, `left_pct = round(100 * left / games, 1)` or None when
    `games == 0`. Uncounted games are ignored.
  - `RepertoireDepthPoint{week: str, games: int, left: int, left_pct: float | None}` (drop
    `avg_moves`). Same route, `GET /api/stats/repertoire-depth?weeks=` (1–52, default 12).
  - The route loads the user's `RepertoireMove` rows into `{color: {position_key: move_uci}}`
    (as `deviation_service.check_games` does), then the user's games in range with `positions`
    not null and a colour that has a repertoire, decodes `positions`, and classifies each.

- [ ] **Step 1: Write the failing tests** (reuse `_positions`, `WHITE`, `BLACK` from
  `tests/test_deviations.py` and `_user_with_games`/`set_line` as the current endpoint tests do):
  - `test_user_deviation_counts_and_left`: repertoire 1.e4 e5 2.Nf3 (White); game 1.e4 e5 2.Bc4
    → `(True, True)`.
  - `test_followed_then_out_of_book_counts_not_left`: same repertoire, game 1.e4 e5 2.Nf3 Nc6
    3.Bb5 (repertoire ends at 2.Nf3) → `(True, False)`.
  - `test_opponent_exit_after_prepared_move_counts`: White, game 1.e4 c5 → `(True, False)`.
  - `test_opponent_exit_before_prepared_not_counted`: Black repertoire 1.e4 e5 only; game 1.d4
    → `(False, False)`.
  - `test_illegal_move_stops_cleanly`: positions with an illegal second move → no exception,
    result `(True, False)` for White's prepared 1.e4.
  - `test_left_by_week`: two counted games in one week (one left) and one uncounted →
    `games == 2, left == 1, left_pct == 50.0`.
  - `test_week_without_counted_games_is_gap`: a week with only uncounted games → `games == 0`,
    `left_pct is None`.
  - `test_endpoint_follows_current_repertoire`: a game 1.e4 e5 2.Bc4 with repertoire 2.Nf3
    → `left == 1`; set the repertoire move to 2.Bc4 (`set_line`) → `left == 0`, same request
    otherwise, with no recheck call in between.
  - `test_endpoint_skips_colour_without_repertoire`: games as Black, repertoire only for White →
    every week `games == 0`.
  - `test_endpoint_requires_auth` → 401.
- [ ] **Step 2: Run** `uv run pytest tests/test_repertoire_depth.py -v`. Expected: FAIL (names missing).
- [ ] **Step 3: Implement** the interfaces above; remove `CheckedGame` and `repertoire_depth_by_week`
  (grep for other uses first; there should be none outside this test file).
- [ ] **Step 4: Run** `uv run pytest tests/test_repertoire_depth.py tests/test_deviations.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Progress: how often you leave your repertoire, from the current repertoire"`

### Task 2: Frontend — the chart

**Files:**
- Modify: `frontend/src/types/index.ts` (`RepertoireDepthPoint`), `frontend/src/components/Dashboard.tsx`

**Interfaces:**
- Consumes: Task 1's `RepertoireDepthPoint{week, games, left, left_pct}`.
- Produces:
  - `RepertoireDepthPoint` in TypeScript matches Task 1 (drop `avg_moves`, add `left: number`).
  - The `ComboChart` becomes: title "How often you leave your repertoire", bars = `games`
    (label "Games that reached your repertoire"), line = `left_pct` (label "% where you left it").
  - The empty-state note: no counted games → "Once your games reach positions you've prepared,
    this shows how often you leave your repertoire."; otherwise the existing "Not enough games
    yet…" text, saying "games that reached your repertoire" instead of "games checked against
    your repertoire".
  - `depthSolidWeeks` / `depthGames` keep their rule, now over counted games.

- [ ] **Step 1: Implement.** Run `cd frontend && npm run build`. Expected: no type errors.
- [ ] **Step 2: Verify in the browser:** start both servers (`.claude/launch.json` or `make dev`),
  sign in locally, open the Dashboard, and check the chart or its note shows the new wording, and
  that `/api/stats/repertoire-depth` returns `left`/`left_pct` (network tab).
- [ ] **Step 3: Commit** `git commit -m "Dashboard: how often you leave your repertoire"`

### Task 3: Docs and ship

- [ ] Update `specs/features/02-openings/requirements.md` R7.2 to point at
  [progress-measure.md](progress-measure.md) ("superseded 2026-11-30").
- [ ] `CLAUDE.md`: in Architecture, update the `progress_service.py` line (blunder rate and how often
  you leave your repertoire, computed on read); add a project-log entry with the PR number.
- [ ] Run `uv run pytest` and `cd frontend && npm run build`. All pass (`make lint` has 317
  pre-existing errors; check only that this branch adds none:
  `uv run ruff check app/services/progress_service.py app/routes/stats.py tests/test_repertoire_depth.py`).
- [ ] No schema change, so no DB backup is needed. Push the branch and open a PR against `main`
  with auto-merge.
