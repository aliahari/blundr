# Course Variations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** (A) a course's variation total that stops growing once the course is mapped, labelled
"so far" until then; (B) a Variations screen per course: each learned variation with how often
it came up in the user's games and the last time the user left it.

**Architecture:** (A) the course-explanations job already walks the whole course with every
move assumed learned; it stores that walk's variation count on the course, and one helper shows
`max(live, planned)`. (B) a pure module builds each variation's full line and branch point, then
classifies every game of the colour with the existing `follow_repertoire`; a read-only endpoint
serves it, computed on read; a new route renders it.

**Tech Stack:** FastAPI, async SQLAlchemy (SQLite), python-chess, React 18 + TypeScript,
react-router-dom 6, Vitest.

**Spec:** [course-variations.md](course-variations.md). Read it first; D1–D10 refer to it.

## Global Constraints

- Schema: only `opening_courses.planned_variations` (INTEGER NULL) and
  `opening_courses.planned_complete` (INTEGER DEFAULT '0' NOT NULL), added with
  `_add_missing_columns` in `app/db.py` beside `drill_uci`, and as mapped columns on
  `OpeningCourse`. No other table changes.
- Part B never runs the engine, never calls Lichess, stores nothing.
- Don't touch `deviation_service.py`, `repertoire_exit_ply`, `repertoire_checked_at`,
  `repertoire_plies`.
- "Trained" rows only: filter `RepertoireMove` with `db_models.TRAINED`, as every repertoire
  reader does.
- Run the test files you touch while iterating; `uv run pytest`, `make lint`,
  `cd frontend && npm run build && npm test` before committing.

## Review Focus

1. **The job cancelled mid-walk** (a newer job replaces it) writes nothing → Task 1
   `test_cancelled_job_writes_no_plan`.
2. **Total never shrinks below what's learned**: a hand-picked move ("Other options") that opens
   replies the plan didn't assume still counts → Task 1 `test_shown_total_takes_the_larger`.
3. **Go deeper** resets the plan → Task 1 `test_deeper_resets_plan`.
4. **Transposition**: a game reaching a branch point by another move order counts as met →
   Task 2 `test_transposition_meets_variation`.
5. **Exit before the split** is counted in the header, not on any row → Task 2
   `test_exit_before_split_goes_to_header`.
6. **Opponent exit** is never "you left it" → Task 2 `test_opponent_exit_not_counted`.
7. **Shared start owned by an older course** (its rows have another `course_id`): lines are
   still built from the start → Task 2 `test_line_through_other_course_rows`.

---

### Task 1: Backend — planned course size (Part A)

**Files:**
- Modify: `app/models/db_models.py` (`OpeningCourse`: two columns), `app/db.py` (migration),
  `app/services/builder_prefetch.py` (`_run_course_explanations`), `app/services/course_service.py`
  (`shown_total`, used where `CourseStep` gets `total`), `app/routes/courses.py` (`_course_out`,
  `go_deeper`), `app/models/schemas.py` (`CourseOut.complete`, `CourseStep.complete`)
- Test: `tests/test_course_prefetch.py`, `tests/test_course_service.py`,
  `tests/test_courses_api.py`, `tests/test_migrations.py`

**Interfaces:**
- `OpeningCourse.planned_variations: Mapped[int | None]`, `planned_complete: Mapped[int]` (0/1).
- `course_service.shown_total(course: OpeningCourse, live_total: int) -> tuple[int, bool]`:
  `(max(live_total, course.planned_variations or 0), bool(course.planned_complete))`.
- `CourseOut.complete: bool = False`, `CourseStep.complete: bool = False`; their `total` is
  `shown_total(...)[0]`.

**Steps:**
- [ ] Write failing tests:
  - `test_course_prefetch.py::test_course_explanations_store_the_plan` — reuse
    `test_course_explanations_queue_the_whole_course`'s setup (two replies everywhere, depth 4);
    after `_run_course_explanations`, the course has `planned_variations > 1` (two replies at every opponent turn) and `planned_complete == 1`.
  - `test_plan_incomplete_when_capped` — monkeypatch `COURSE_EXPLAIN_MAX = 2`:
    `planned_complete == 0`, `planned_variations` set.
  - `test_cancelled_job_writes_no_plan` — make `explanation_service.request_explanations` raise
    `asyncio.CancelledError`; the columns stay NULL / 0.
  - `test_course_service.py::test_shown_total_takes_the_larger` — planned 5, live 7 → (7, …);
    planned None, live 3 → (3, False); planned 9 complete → (9, True).
  - `test_courses_api.py::test_deeper_resets_plan` — set planned 9 / complete 1, POST
    `/courses/{id}/deeper`: both reset (NULL, 0).
  - `test_courses_api.py::test_course_out_uses_plan` — set planned 50 / complete 1: `GET
    /courses?color=…` returns `total == 50`, `complete is True`; `GET /courses/{id}/step` too.
  - `test_migrations.py`: an old `opening_courses` without the columns gets them, rows kept.
- [ ] Implement. In `_run_course_explanations`, keep the last `result` of the loop; after the
  loop (before `request_explanations`), set `course.planned_variations =
  variation_counts(result)[1]` and `course.planned_complete = int(not result.missing and not
  result.gaps)` and commit in the same session (also when nothing new is queued). Re-load the
  course in that session if it was expired. Nothing is written on `CancelledError` or on the
  `except Exception` path.
- [ ] `go_deeper`: set both columns to NULL / 0 before `schedule_course_explanations`.
- [ ] `_course_out` and the `CourseStep` builder in `course_service` (around `step()`,
  `variation_counts(result)`) use `shown_total`.
- [ ] Run the touched test files, then commit.

### Task 2: Backend — variation stats (Part B)

**Files:**
- Create: `app/services/course_variations.py` (pure), `tests/test_course_variations.py`
- Modify: `app/routes/courses.py` (`GET /courses/{course_id}/variations`; reuse
  `_variations()`, `_accepted_rows`, `_own_course`), `app/models/schemas.py`
- Test: `tests/test_course_variations.py` (pure + API, using the shared `TestClient` from
  `conftest.py`; no second client)

**Interfaces (pure, `course_variations.py`):**
- `@dataclass VariationLine(leaf_key: str, line: list[str], branch_ply: int, end_ply: int)`:
  `line` = uci from the start through the variation's last user move; `branch_ply` = number of
  plies before the branch point (D6), i.e. the branch point is the position after
  `line[:branch_ply]`; `end_ply = len(line)`.
- `build_lines(color: str, repertoire: Mapping[str, str], chains: list[list[str]], entry_ply: int,
  spine: list[str]) -> list[VariationLine]` — `chains` = each variation's user position keys from
  the start (from `_variations()`, but including other courses' rows on the path: build the key
  path with `reachable()`'s parents from the leaf up). Between consecutive user positions the
  opponent move is the unique legal move from `(position, repertoire move)` reaching the next key.
  Branch point per D6; returned in D10's order (compare lines ply by ply: the spine's move
  first, then other moves by uci).
- `@dataclass GameResult(game_id: int, lichess_id: str, played_at: datetime, reached: set[str],
  deviation: Deviation | None, positions: list[dict])` and
  `replay(positions: list[dict], color: str, repertoire: Mapping[str, str]) -> tuple[set[str],
  Deviation | None]` — `follow_repertoire`, then the EPDs after plies 0 … followed.
- `variation_stats(lines: list[VariationLine], games: list[GameResult], entry_key: str) ->
  tuple[CourseHeader, list[VariationStats]]`:
  - `VariationStats(leaf_key, met: int, completed: int, exits: int, last_exit: Exit | None)`
  - `CourseHeader(games: int, early_exits: int, last_early_exit: Exit | None)`
  - `Exit(game_id, lichess_id, played_at, ply, played_uci, expected_uci, position_key)`
  - met / completed / left per the spec's "Games (D7)"; "last" = latest `played_at`.
  - Header: `games` = games with `entry_key` in `reached`; early exits = user deviations of those
    games that met no variation.

**Endpoint:** `GET /courses/{course_id}/variations` → `CourseVariations`:
```
{ games: int, early_exits: int, last_early_exit: ExitOut | null,
  to_learn: int,                      # total - done, from _course_out's numbers
  variations: [{ moves: [san...], branch_ply: int, opening: {eco, name} | null, due: bool,
                 met: int, completed: int, exits: int, last_exit: ExitOut | null }] }
ExitOut = { played_at, lichess_url, ply, played_san, expected_san, before_learned: bool }
```
- `lichess_url` = `https://lichess.org/{lichess_game_id}#{ply}`; SANs from replaying the line
  to `ply - 1`; `before_learned` = `played_at <` the `RepertoireMove.created_at` of the row at
  `position_key` (False when no such row any more).
- `opening` = `course_service.opening_at(db, line)` for the variation's line.
- Games: `AnalyzedGame` of the user, `user_color == course.color`, `positions IS NOT NULL`;
  load only `id, lichess_game_id, played_at, positions`.
- 404 for another user's course (as `_own_course`).

**Steps:**
- [ ] Failing tests (`tests/test_course_variations.py`), with small hand-built repertoires
  (White, 1.e4 e5 2.Nf3 with replies 2…Nc6 / 2…d6 → two variations):
  - `test_build_lines_two_variations` — full uci lines, branch at the reply that differs.
  - `test_single_variation_branch_after_entry` — one variation: branch_ply == entry_ply.
  - `test_line_through_other_course_rows` — the first row belongs to another course: lines
    still start at ply 0.
  - `test_game_meets_and_completes` — a game following 2…Nc6 to the end: that row met 1,
    completed 1; the other met 0.
  - `test_transposition_meets_variation` — reaching the branch position by another order.
  - `test_user_exit_recorded_with_latest` — two games leaving the same variation; `exits == 2`,
    `last_exit` is the later game.
  - `test_exit_before_split_goes_to_header` — user leaves at move 2 (before the split):
    header `early_exits == 1`, no row's `exits`.
  - `test_opponent_exit_not_counted` — opponent leaves: no exit anywhere, met counts kept.
  - `test_illegal_stored_move_stops_cleanly` — corrupt `uci` mid-game: no exception.
  - API: `test_variations_endpoint` (shape, `lichess_url`, `before_learned` True for a game
    played before the row's `created_at`), `test_variations_other_users_course_404`,
    `test_variations_no_games` (all zeros, rows still listed).
- [ ] Implement the pure module, then the route and schemas.
- [ ] Run the touched test files, then commit.

### Task 3: Frontend — the Variations screen and the "so far" label

**Files:**
- Create: `frontend/src/components/repertoire/CourseVariations.tsx`,
  `frontend/src/components/repertoire/CourseVariations.test.tsx`
- Modify: `frontend/src/types/index.ts` (`CourseOut.complete`, `CourseStep.complete`,
  `CourseVariations` types), `frontend/src/services/api.ts` (`getCourseVariations(id)`),
  `frontend/src/App.tsx` (route `courses/:courseId/variations`),
  `frontend/src/pages/OpeningsPage.tsx` (`CourseVariationsPage`, like `CourseReviewPage`: uses
  `useCourse()`, back link to the colour), `frontend/src/components/repertoire/OpeningPicker.tsx`
  (`CourseScreen` gains `'variations'`; a Variations button between Learn and Delete),
  `frontend/src/components/repertoire/CourseView.tsx` (label), `frontend/src/styles/index.css`
  if needed.

**Behaviour:**
- Course list row: "· {done} of {total}" plus " so far" when `!complete`.
- Learn (`CourseView`, line ~394): keep "so far" only when `!complete`; when `!complete` add a
  muted "still mapping the course" title/tooltip.
- Variations screen: header line (D9), then one row per variation (D8): folded moves (moves
  before `branch_ply` as "…", then numbered SAN from there), opening name, due badge,
  "Met in N games · played to the end in M" or "Not met in your games yet", and the last-exit
  sentence with a link (`target="_blank" rel="noreferrer"`), "(before you learned it)" when
  flagged, "· left K times" when K > 1. Footer: "{to_learn} variations still to learn" when > 0.
- Loading and error states as `CourseLoading`.

**Steps:**
- [ ] Failing Vitest tests (`CourseVariations.test.tsx`, mock `api.ts` as other tests do):
  renders folded moves from `branch_ply`; "Not met in your games yet" for `met == 0`; the exit
  link's href is `lichess_url`; "(before you learned it)" shown only when flagged; header early
  exits shown only when > 0. One test for the course list's "so far" toggling on `complete`.
- [ ] Implement; check every board rule in CLAUDE.md is untouched (this screen has no board).
- [ ] `npm run build && npm test`, then check the screen in the browser preview against a dev
  database with a course and some games.
- [ ] Commit; add the project-log entry in `CLAUDE.md` (schema change: back up the production DB
  before deploy) and a line on `course_variations.py` in its Architecture section.
