# Opening Courses Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pick a named opening, and learn it as a course: on your turn Blundr says what to play and
why, you play it, the opponent's likeliest replies at your level play themselves, variation after
variation, down to a depth you can extend.

**Architecture:**
- **Pure core:** a catalogue of the dataset's named lines (`opening_catalog.py`) and a course walk
  (`course_walk.py`), built on the builder's existing `walk()` with a new `start` line.
- **I/O:** `course_service.py` (recommendation, card introduction, the step logic), exposed by
  `routes/courses.py`.
- **Ahead of the user:** a course mode in `builder_prefetch.py`, plus direct-call explanations
  under a daily cap.
- **UI:** a "Learn an opening" section on the colour page and a `CourseView` with the board on
  the left and a panel on the right. Line practice moves to the same layout.

**Tech Stack:** FastAPI, async SQLAlchemy/aiosqlite, python-chess, httpx, Stockfish, Anthropic SDK,
React 18 + TypeScript + react-chessboard + chess.js.

**Spec:** [opening-course.md](opening-course.md). Read it first, in full. Background:
[repertoire-builder.md](repertoire-builder.md) (walk, explorer, prefetch).

## Global Constraints

- Branch off `main`. Every change goes through a PR with auto-merge (see CLAUDE.md). Never push to `main`.
- Rarity floor: 1 in 100 (`0.01`), relative to the course's entry point.
- Course depth: an even number from 4 to 20, or the spine's last move number if that's larger.
  Starts at `max(users.depth_<color>, spine's last move number)`. "Go deeper" adds 2.
- Recommendation: engine moves within 50 cp of the best; the best `level_score` among those with
  ≥ 50 games at the user's level; else the most-played master move among them; else engine rank 1.
- Course cards: first reviews spread at most 15 per user per day, starting tomorrow (UTC days).
  They don't count against `max_new_per_day`.
- Direct explanation calls: only for moves within the user's next 4 turns, at most
  `COURSE_EXPLANATIONS_PER_DAY = 200` a day across the app.
- `RepertoireMove.source = "course"` for moves learned in a course.
- Drill: a variation with at least one new move is replayed from the start until it has 2 clean
  runs in a row (`DRILL_CLEAN_RUNS = 2`); a run with a wrong move resets the count to 0. Drill runs
  grade no cards.
- Explanations (`PROMPT_VERSION = 2`): three parts, `their_move` / `why_this_move` / `plan`, one or
  two sentences each, about 60 words in all.
- No new list-typed settings; a new setting also goes into `docker-compose.yml`'s `environment:` block.
- Never log or return the user's Lichess token.

## Review Focus

1. **A course where the user's repertoire already differs on the spine.** Expect a 409 listing each
   conflict with the number of moves that would be removed, and no change made → Task 5 test
   `test_create_course_conflict_changes_nothing`.
2. **Explorer unavailable (no token, a 429, or a timeout).** The step still answers, using master
   data or the cache, never a 500 → Task 6 test `test_step_without_explorer_uses_masters`.
3. **A spine move that is illegal or doesn't parse** (dataset or request). Expect a 400 with a
   message, never a 500 → Task 5 test `test_create_course_bad_spine`.
4. **Picking the same opening twice** resumes the existing course, with no duplicate row → Task 5
   test `test_create_course_twice_resumes`.
5. **The explanation cap is reached mid-course.** The step shows the number-based line and makes
   no API call → Task 7 test `test_cap_reached_no_call`.
6. **Skipping the drill.** With a drill pending, a step from the start returns the drill, not the
   next variation, and a clean-run report for a line other than the drilled one is a 400 → Task 6
   tests `test_drill_blocks_next_variation`, `test_drill_run_wrong_line`.
7. **Old explanations during the rewrite.** A v1 Claude row keeps being served until its v2
   replacement is stored, and owner rows are never queued → Task 8 tests
   `test_v1_served_until_replaced`, `test_owner_rows_not_rewritten`.

---

### Task 1: Opening catalogue

**Files:**
- Create: `app/services/opening_catalog.py`
- Test: `tests/test_opening_catalog.py`

**Interfaces:**
- Consumes: `opening_book.read_rows() -> list[tuple[eco, name, pgn]]`.
- Produces:
  - `@dataclass NamedLine(eco: str, name: str, family: str, ucis: list[str], sans: list[str])`
  - `load_catalog() -> list[NamedLine]`, cached in a module global after the first call.
  - `family(name: str) -> str`: the text before the first `:`, stripped.
  - `search(query: str, limit: int = 20) -> list[NamedLine]`: case-insensitive match on all words;
    family-only names first, then shortest line first.
  - `entry_ply(line: NamedLine, names: Mapping[str, tuple[str, str]]) -> int`: the ply count after
    which the board's position first has a name in `line.family`. `names` is the
    `opening_names` map, position_key → (eco, name). If none, `len(line.ucis)`.

- [ ] **Step 1: Write the failing tests**
  - `test_family`: `family("Vienna Game: Vienna Gambit") == "Vienna Game"`, `family("Vienna Game") == "Vienna Game"`.
  - `test_search_vienna`: `search("vienna gambit")` is non-empty, and every result's name contains both words.
  - `test_ucis_replay`: for every `NamedLine` in `load_catalog()`, `ucis` replays legally from the start.
  - `test_entry_ply_vienna`: for the line named exactly "Vienna Game: Vienna Gambit", `entry_ply == 3`
    (after 1.e4 e5 2.Nc3). Use the names from `opening_book.build_book(read_rows())[0]`.
  - `test_entry_ply_najdorf`: for "Sicilian Defense: Najdorf Variation", `entry_ply == 2`.
- [ ] **Step 2: Run** `uv run pytest tests/test_opening_catalog.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `opening_catalog.py`. Parse each pgn with `opening_book._sans` and python-chess.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Opening catalogue: named lines with their moves"`

### Task 2: Course walk (pure)

**Files:**
- Modify: `app/services/repertoire_builder.py` (`walk()`)
- Create: `app/services/course_walk.py`
- Test: `tests/test_course_walk.py`, and keep `tests/test_repertoire_builder.py` green.

**Interfaces:**
- Produces:
  - `walk(..., start: Sequence[str] = ())`: the walk begins at the position after `start`, with
    likelihood 1 there, and every `Gap.line` still starts from the initial position. With
    `start=()` its behaviour is unchanged.
  - `course_walk(color: str, spine: list[str], entry_ply: int, repertoire: Mapping[str, str], replies: Mapping[str, list[tuple[str, int]]], depth: int) -> Walk`:
    the repertoire with the spine's user moves overriding it at spine positions, walked with
    `start=spine[:entry_ply]` and `floor=0.01`. At spine opponent positions, the spine's reply is
    ordered first. To do this, put spine gaps before others in `gaps` (the sort key gains a
    leading "not on spine" flag).
  - `next_target(result: Walk, line: list[str]) -> list[str] | None`: the first gap in
    `result.gaps` whose line extends `line`, or else the first gap overall. Returns its line, or
    `None` when there are no gaps.
  - `variation_counts(result: Walk) -> tuple[int, int]`: (done, total). A variation is an in-scope
    user-turn line (a gap or a prepared line) with no other such line extending it. Done = prepared.

- [ ] **Step 1: Write the failing tests** (fixture data in the test, as `test_repertoire_builder.py` does):
  - `test_start_resets_likelihood`: with `start=["e2e4","e7e5"]`, a reply holding 2% of games
    below the start is in scope at floor 0.01, and `walk(start=())` on the same data excludes it
    when 1.e4 e5 has 40% likelihood.
  - `test_spine_overrides_repertoire`: the repertoire has `g1f3` at the position after 1.e4 e5 and
    the spine has `b1c3`; the walk follows `b1c3`.
  - `test_spine_gap_first`: two gaps at equal depth, and the spine's one comes first even though it's less likely.
  - `test_next_target_prefers_current_line` and `test_next_target_none_when_complete`.
  - `test_variation_counts`: a hand-built tree with 3 leaves, 1 prepared, gives `(1, 3)`.
- [ ] **Step 2: Run** `uv run pytest tests/test_course_walk.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** both modules.
- [ ] **Step 4: Run** `uv run pytest tests/test_course_walk.py tests/test_repertoire_builder.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Course walk: a walk from a named line's entry point"`

### Task 3: Course model, recommendation and card introduction

**Files:**
- Modify: `app/models/db_models.py` (new `OpeningCourse`), `app/models/schemas.py`
- Create: `app/services/course_service.py`
- Test: `tests/test_course_service.py`

**Interfaces:**
- Produces:
  - `OpeningCourse` (`opening_courses`): `id`, `user_id` (FK, index), `color` String(5), `name`
    String(200), `eco` String(3), `spine_uci` String(400) (space-separated), `entry_ply` int,
    `depth` int, `created_at`, `finished_at` nullable, `drill_uci` String(400) nullable (null = no
    drill, `""` = pending until the variation's end is reached, else the drilled line),
    `drill_clean` int default 0. `UniqueConstraint(user_id, color, spine_uci)`.
    `create_all` makes the new table; no ALTER is needed.
  - `recommend(candidates: list[CandidateRow]) -> str | None`: the rule in Global Constraints. It
    reads `engine_rank`, `eval_cp`, `level_score`, `level_share`, `master_games`. It needs the
    level game counts, so add `level_games: int = 0` to `CandidateRow` and set it in
    `routes/repertoire._candidates`.
  - `first_due_day(user_id: int, db) -> date`: the earliest day from tomorrow with fewer than 15 of
    the user's opening cards whose `due_at` falls that day and whose `RepertoireMove.source == "course"`.
  - `introduce(card: ReviewCard, due: date) -> None`: sets `last_reviewed_at = now` and `due_at` to
    that day at 00:00 UTC. `repetitions` stays 0, and no `ReviewLog` is written. Because
    `last_reviewed_at` is set, the review queue treats the card as seen, so it doesn't use the
    daily new quota, and line practice doesn't show it as new.

- [ ] **Step 1: Write the failing tests:**
  - `test_recommend_best_level_score_within_50cp`: three engine moves at 30, 10 and −40 cp (the
    best is +30). The move at +10 has level_score 0.60 and 80 games, and the one at +30 has 0.52.
    → picks the +10 move. A move at −40 is 70 cp from the best, so it's excluded even with a
    score of 0.9.
  - `test_recommend_ignores_thin_level_data`: under 50 level games → most master games wins.
  - `test_recommend_engine_best_fallback`: no level or master data → engine rank 1.
  - `test_first_due_day_spreads`: 15 course cards already due tomorrow → day after tomorrow.
  - `test_introduced_card_not_new_in_line`: introduce a course card, then `GET /api/reviews/line`
    (once it's due) returns that move with `new == False`.
- [ ] **Step 2: Run** `uv run pytest tests/test_course_service.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** it, plus `tests/test_review_queues.py tests/test_line_practice.py`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Opening courses: model, recommendation, spread first reviews"`

### Task 4: Choosing an opening (search and suggestions)

**Files:**
- Create: `app/routes/courses.py` (router `prefix="/courses"`, registered in `main.py`)
- Test: `tests/test_courses_api.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `GET /api/courses/search?q=` → `list[NamedLineOut{eco, name, family, sans: list[str]}]`, at most 20.
  - `GET /api/courses/suggested?color=` → up to 5 `SuggestedFamily{family, games: int, prepared: float | None, line: NamedLineOut}`.
    - For each of the user's games as `color`, take the deepest named position within its first
      20 plies (from `AnalyzedGame.positions`; skip games without them), and count it under its
      family.
    - `line` is the family's own named line, its shortest one.
    - `prepared` is `repertoire_builder.completion()` under that line, or null when there's no walk data cached.
  - `GET /api/courses?color=` → the user's courses: `CourseOut{id, color, name, eco, depth, done, total, finished}`.

- [ ] **Step 1: Write the failing tests:**
  - `test_search_requires_auth` → 401.
  - `test_search_vienna` → the first result's family is "Vienna Game".
  - `test_suggested_counts_families`: seed 3 white games reaching 1.e4 e5 2.Nc3 and 1 reaching
    1.d4 d5. → "Vienna Game" first with `games == 3`.
- [ ] **Step 2–4:** run `uv run pytest tests/test_courses_api.py -v` (FAIL), implement, run again (PASS).
- [ ] **Step 5: Commit** `git commit -m "Courses: search and suggested openings"`

### Task 5: Starting a course, and conflicts

**Files:** Modify `app/routes/courses.py`. Test: `tests/test_courses_api.py`.

**Interfaces:**
- Consumes: Tasks 1–3. Uses `routes/repertoire.py`'s `_accepted_rows`, `_add_card`,
  `_delete_cards`, `_prune` and `reachable`. Import them, or move them to a shared module if the
  import would be circular.
- Produces: `POST /api/courses {color, spine_uci: list[str], replace: bool = false}` → `CourseOut`.
  - The spine must be one of the catalogue's lines and legal. Otherwise 400.
  - An existing (user, color, spine) course is returned as it is (resume).
  - Conflicts are user-turn spine positions where the repertoire holds a different move. Without
    `replace`, they give a 409 with `detail = {"conflicts": [{position_key, yours_san, course_san, removed_below: int}]}`,
    where `removed_below` is what `_prune` would remove, worked out on a copy without writing.
  - With `replace=true`, the spine's user moves are set (`source="course"`, cards introduced as in
    Task 3) and pruned.
  - Without conflicts, nothing is written to the repertoire until the user plays the moves.
  - Depth follows Global Constraints.

- [ ] **Step 1: Write the failing tests:** `test_create_course_conflict_changes_nothing` (409, and
  the repertoire rows are unchanged), `test_create_course_replace` (the old move and the moves
  below it are gone, and the spine move is present), `test_create_course_bad_spine` (400),
  `test_create_course_twice_resumes` (same id, one row), and `test_course_depth_at_least_spine`
  (a 14-move line → depth 14).
- [ ] **Step 2–4:** FAIL, implement, PASS.
- [ ] **Step 5: Commit** `git commit -m "Courses: start a course, ask before replacing moves"`

### Task 6: Stepping through a course

**Files:** Modify `app/routes/courses.py`, `app/services/course_service.py`. Test: `tests/test_course_steps.py`.

**Interfaces:**
- Produces:
  - `GET /api/courses/{id}/step?line=<comma-separated ucis>` → `CourseStep`:
    `{kind: "yours" | "theirs" | "end", fen, move_uci, move_san, known: bool, on_spine: bool,`
    `share: float | None, explanation: OpeningExplanationOut | None, why: str, options: list[CandidateRow],`
    `done: int, total: int, finished: bool, drill: Drill | None}`, with
    `Drill{line: list[str], clean_runs: int, needed: int}`.
    - **"yours":** the spine move, else the repertoire move, else `recommend()`. `known` is true when
      it's already in the repertoire.
    - **"theirs":** the reply on the way to `next_target(walk, line)`, with its share.
    - **"end":** `line` has no gaps below it. The client then starts again from the start.
    - `why` is the number-based line, e.g. "Engine's top move. Scores 58% at your level, played in
      41% of games." It is built from the move's `CandidateRow`.
    - `options` is filled only on "yours" off the spine.
    - The walk's reply data comes through `builder_service.next_gaps`-style fetching with the 3 s
      budget and the master fallback. Generalise `next_gaps` to take `start` and a spine, rather
      than copying it.
  - `POST /api/courses/{id}/play {line, move_uci, replace: bool = false}` → `CourseStep` for the
    position after the move:
    - Adds the move to the repertoire (`source="course"`) with an introduced card, if it isn't there.
    - A different move in a position that already has a repertoire move → 409 (same body shape as
      Task 5) unless `replace`.
    - A move off the spine at a spine position → 400.
    - Kicks explanations and re-checks games (as `set_position` does), and schedules the course prefetch (Task 7).
  - `POST /api/courses/{id}/deeper` → `CourseOut`, with depth + 2 (Global Constraints) and `finished_at` cleared.
  - `finished_at` is set when a step's walk has no gaps (and no drill is pending).
  - **The drill** (spec: Two clean runs before the next variation):
    - `/play` that adds a new move sets `drill_uci = ""` when it is null.
    - A step that returns "end" for `line` while `drill_uci == ""` sets `drill_uci` to that line
      and `drill_clean = 0`, and returns the `drill`.
    - While `drill_uci` holds a line, every step carries `drill`, and a step for a line that isn't a
      prefix of it returns the drill's own first step instead (kind "yours"/"theirs" along the
      drilled line, `known = true`, no `options`). So the next variation can't be started early.
    - `POST /api/courses/{id}/drill {line, clean: bool}` → `CourseStep` from the start. 400 unless
      `line` equals `drill_uci`. `clean` adds 1 to `drill_clean`, else resets it to 0; reaching
      `DRILL_CLEAN_RUNS` clears both columns, and the returned step is the next variation's.
      The client decides `clean` (it saw the wrong drops); it writes no `ReviewLog`.
    - `CourseOut` gains `drill: Drill | None`, so a resumed course opens in the drill.

- [ ] **Step 1: Write the failing tests** (stub the explorer through its cache table and the engine
  through the `engine_lines` cache rows, as `test_repertoire_builder_api.py` does):
  - `test_step_yours_on_spine`, `test_step_recommends_off_spine` (with cached candidates → the
    `recommend()` pick), `test_step_theirs_follows_likeliest_gap`, `test_step_end_of_variation`.
  - `test_play_adds_course_move_with_introduced_card`, `test_play_swap_needs_replace` (409 then 200).
  - `test_play_off_spine_rejected`, `test_deeper_extends_and_unfinishes`.
  - `test_step_without_explorer_uses_masters` (no token): the step answers 200.
  - `test_new_move_starts_drill_at_end`: play a new move, reach "end" → `drill.line` is that line,
    `clean_runs == 0`. `test_known_variation_no_drill`: a variation of moves already in the
    repertoire reaches "end" with `drill is None`.
  - `test_drill_blocks_next_variation`: with a drill pending, `step?line=` (the start) follows the
    drilled line, not the next gap.
  - `test_drill_needs_two_clean_in_a_row`: report clean, wrong, clean → still pending
    (`clean_runs == 1`); clean again → cleared, and the step is the next variation's first.
  - `test_drill_run_wrong_line` → 400. `test_course_out_carries_drill` (resume).
- [ ] **Step 2–4:** run `uv run pytest tests/test_course_steps.py -v` (FAIL), implement, run again (PASS).
- [ ] **Step 5: Commit** `git commit -m "Courses: step through variations, play, swap, go deeper, drill"`

### Task 7: Preparing ahead, and explanations now

**Files:** Modify `app/services/builder_prefetch.py`, `app/services/explanation_service.py`,
`app/config.py`, `docker-compose.yml`. Test: `tests/test_course_prefetch.py`.

**Interfaces:**
- Produces:
  - `schedule_course_prefetch(app, user_id: int, course_id: int, line: list[str]) -> None`. It
    shares the per-user job slot with `schedule_prefetch`, so a new one cancels the old. Going
    ahead from `line` along `next_target`, it prepares up to 4 user moves and 6 opponent replies
    each (explorer data, engine lines with `wait=0`). For each recommended user move in that window
    with no explanation, it calls `explain_now`. Off in tests via the existing `BUILDER_PREFETCH`.
  - `explain_now(db, claude: ClaudeClient | None, color: str, line: list[str], move_uci: str) -> bool`:
    - Builds the `ExplanationInput` from the line. Generalise `build_input` to take a line instead
      of the repertoire's maps.
    - Calls `claude.create_with_fallback` and stores the result with `_store(..., "claude", ...)`.
    - Returns False without calling the API when `claude` is None, the explanation already exists,
      or the day's count is at `settings.COURSE_EXPLANATIONS_PER_DAY`.
    - The count is in memory per UTC day, in the module. It resets on restart, which is acceptable,
      since restarts are deploys.
  - `COURSE_EXPLANATIONS_PER_DAY: int = 200` in `Settings`, and
    `COURSE_EXPLANATIONS_PER_DAY: ${COURSE_EXPLANATIONS_PER_DAY:-200}` in `docker-compose.yml`.

- [ ] **Step 1: Write the failing tests** with the fake Claude from `tests/test_explanations.py`:
  - `test_explain_now_stores`, `test_explain_now_skips_existing`.
  - `test_cap_reached_no_call` (set the setting to 1, call twice → the fake sees 1 call, and the
    second returns False).
  - `test_prefetch_window_limits` (the fake sees at most 4 calls).
- [ ] **Step 2–4:** run `uv run pytest tests/test_course_prefetch.py tests/test_explanations.py -v` (FAIL), implement, run again (PASS).
- [ ] **Step 5: Commit** `git commit -m "Courses: prepare ahead, explanations without waiting for a batch"`

### Task 8: Shorter explanations: their move, your move, the plan

Independent of Tasks 1–7 (it changes every explanation, not only courses); it can go first or in
parallel, but before Task 10, which shows the new parts.

**Files:**
- Modify: `app/services/explanation_service.py` (`SYSTEM_PROMPT`, `OUTPUT_SCHEMA`,
  `PROMPT_VERSION`, `parse_explanation`, `build_params`, `_pending`, `_store`),
  `app/models/schemas.py` (`ExplanationResponse`, `OwnerExplanationRequest`),
  `app/routes/openings.py` (`explanation_response`, `write_explanation`),
  `app/services/explanation_benchmark.py` (if it parses bodies),
  `frontend/src/types/index.ts` (`ExplanationInfo`), `frontend/src/components/ExplanationPanel.tsx`
  and `LineReview.tsx`.
- Test: `tests/test_explanations.py`, `tests/test_owner_notes.py`, and keep
  `tests/test_line_practice.py`, `tests/test_review_payloads.py`,
  `tests/test_explanation_benchmark.py` green.

**Interfaces:**
- Prompt (`PROMPT_VERSION = 2`): Claude writes three fields, each one or two plain sentences, about
  60 words in all:
  - `their_move`: what the opponent's last move (the last move of "Moves so far") does: its idea,
    threat or what it gives up, described by what it does in this position. Empty string when the
    player moves first (no opponent move yet).
  - `why_this_move`: why the player's move answers it.
  - `plan`: what the player aims for over the next few moves.
  - `build_params` adds a line naming the opponent's last move ("The opponent just played: 2...Nf6"),
    or "No opponent move yet." Drop `pawn_structure` from the prompt and schema.
- Body JSON: `{their_move: str | null, why_this_move, plan}`. `parse_explanation` requires
  `why_this_move` and `plan` non-empty; `their_move` may be empty (stored as null).
- `ExplanationResponse` gains `their_move: str | None`; `pawn_structure` stays, optional, filled
  only from old bodies, so old rows still render.
- `OwnerExplanationRequest`: `their_move: str = ""` (max 2000) replaces `pawn_structure`; an owner
  save writes the new body shape.
- Rewrite of old Claude text: `_pending` also returns accepted (position, move) whose only
  explanations are `source="claude"` rows with `prompt_version` < 2 (or null), unless an owner row
  exists. `_store` for "claude" updates the existing claude row in place (body, model,
  `prompt_version`, `updated_at`), so `report_count` and the row id survive. Until then the v1 row
  is served as it is. Owner rows are never queued.
- Frontend: `ExplanationPanel` shows "Their move" (when present), "Why <move>", "The plan", in
  that order; an old body with `pawn_structure` still shows it last. The owner's edit form has the
  three new fields.

- [ ] **Step 1: Write the failing tests:**
  - `test_prompt_v2_fields`: `OUTPUT_SCHEMA` requires exactly `their_move`, `why_this_move`, `plan`.
  - `test_build_params_names_last_move`: a line ending in Black's 2...Nf6 → the user message
    contains "The opponent just played: 2...Nf6"; an empty line as White → "No opponent move yet."
  - `test_parse_v2_empty_their_move` → `their_move is None`, the rest kept;
    `test_parse_v2_needs_plan` → None.
  - `test_v1_rows_queued_for_rewrite`: a v1 claude row on an accepted move is in `_pending`, a v2
    one isn't.
  - `test_v1_served_until_replaced`: `GET /api/openings/explanations` returns the v1 text (with
    `pawn_structure`), and after a cycle with the fake Claude returns the v2 text, same id.
  - `test_owner_rows_not_rewritten`: an owner row plus a v1 claude row → not in `_pending`.
  - `test_owner_writes_their_move` (in `test_owner_notes.py`): PUT with `their_move` round-trips.
- [ ] **Step 2: Run** `uv run pytest tests/test_explanations.py tests/test_owner_notes.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement**, then the frontend part; `cd frontend && npm run build` passes.
- [ ] **Step 4: Run** the tests above plus `tests/test_line_practice.py tests/test_review_payloads.py tests/test_explanation_benchmark.py`. Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Explanations: their move, your move, the plan, shorter"`

Note for the PR: on deploy the batch worker rewrites every existing Claude explanation once (half
price). Say how many rows that is (`SELECT count(*) FROM opening_explanations WHERE source='claude'`
on the backup) so the owner sees the cost before it merges.

### Task 9: Frontend — choosing an opening

**Files:**
- Modify: `frontend/src/services/api.ts`, `frontend/src/types.ts`,
  `frontend/src/components/repertoire/ColourHome.tsx`, `RepertoireTab.tsx`
- Create: `frontend/src/components/repertoire/OpeningPicker.tsx`

**Interfaces:**
- Produces:
  - api functions: `searchOpenings(q)`, `getSuggestedOpenings(color)`, `getCourses(color)`,
    `startCourse(color, spineUci, replace?)` (throws `ApiError` with status 409; the conflicts are
    in its `detail`), `getCourseStep(id, line)`, `playCourseMove(id, line, uci, replace?)`,
    `goDeeper(id)`, `reportDrillRun(id, line, clean)`.
  - `ApiError` must expose the raw `detail` object for the 409. Add a `detail?: unknown` field.
  - `OpeningPicker({color, onStart(course: CourseOut)})`:
    - Suggested cards ("Vienna Game · 34 games · 20% prepared"), a debounced search box, and the
      user's existing courses with "Resume".
    - Conflicts show a confirm dialog: "This course plays 2.Nc3 instead of your 2.Nf3. Replace it?
      23 of your moves below 2.Nf3 would be removed."
  - `ColourHome` shows "Learn an opening" (the picker) in place of the "Build" button. Remove
    `BuilderView`'s entry and its "Next unprepared position" button; the navigator and the overview stay.

- [ ] **Step 1:** Implement. Run `cd frontend && npm run build`. Expected: no type errors.
- [ ] **Step 2: Commit** `git commit -m "Colour page: learn an opening"`

### Task 10: Frontend — the course player, and the side panel in line practice

**Files:**
- Create: `frontend/src/components/repertoire/CourseView.tsx`, `frontend/src/components/BoardWithPanel.tsx`
- Modify: `frontend/src/components/OpeningPractice.tsx`, `RepertoireTab.tsx`, `frontend/src/index.css` (or wherever the styles live)

**Interfaces:**
- Produces:
  - `BoardWithPanel({board: ReactNode, panel: ReactNode})`: a two-column grid, board left and panel
    right. Below 768px wide, the panel stacks under the board. Used by both views.
  - `CourseView({course, onExit})`, a loop over steps:
    - **"theirs":** play the move after 450 ms (as `OPPONENT_MS`), and show "3...exf4 — 41% at your level".
    - **"yours", not `known`:** show the explanation (or `why`) and a green arrow. Accept only that
      move: a wrong drop snaps back with "Not this one — play …".
    - **"yours", `known`:** no arrow or explanation until a wrong move.
    - **"Other options"** (hidden on spine moves) lists `options`. Picking one calls `playCourseMove`
      with that move, handling the 409 confirm.
    - **"end":** with no `drill`: "Variation k of n done", then "Next variation", which starts
      again from the start. With a `drill`: "Now play it again, twice without a mistake", and
      the drill starts from the start.
    - **Drill mode** (while the step or `CourseOut` carries `drill`): every move of yours is played
      as a `known` one (no arrow, explanation or options); a wrong drop snaps back, shows the right
      move with its explanation, and marks the run unclean. At the drilled line's end, call
      `reportDrillRun(id, line, clean)` and continue from the step it returns. Panel shows
      "Replay 1 of 2" (`clean_runs + 1` of `needed`), and "Mistake — this run starts over" after a
      wrong move.
    - **`finished`:** "Course complete", with a "Go deeper: up to move N+2" button.
    - Panel header: the course name, then "Variation k of n" with a progress bar.
  - `OpeningPractice`: its explanation box moves into the panel through `BoardWithPanel`, and its
    behaviour is unchanged.

- [ ] **Step 1:** Implement. Run `cd frontend && npm run build`. Expected: no errors.
- [ ] **Step 2: Verify in the browser**:
  1. Start both servers (`.claude/launch.json` or `make dev`), sign in locally, open White, and
     search "vienna gambit".
  2. Play a full variation, swap one move, and confirm a conflict.
  3. At the variation's end, play the drill: one clean run, one with a wrong move (count resets),
     then two clean runs → the next variation starts. Leave mid-drill and resume → still in it.
  4. Check an explanation shows "Their move / Why … / The plan".
  5. Check the layout at 375px wide.
  6. Open Learn → Openings and check the panel sits to the right of the board.
- [ ] **Step 3: Commit** `git commit -m "Course player; board and panel side by side"`

### Task 11: Docs and ship

- [ ] Update `CLAUDE.md`:
  - Architecture: one line for `opening_catalog.py`, `course_walk.py` and `course_service.py` / `routes/courses.py`.
  - Data model: one line for `opening_courses` and `source="course"`.
  - Project log: this PR, the in-memory explanation cap, and any open follow-ups.
- [ ] Run `uv run pytest`, `make lint`, and `cd frontend && npm run build`. All pass.
- [ ] Back up the production DB as described in CLAUDE.md, since this adds a table, and say so in
  the PR. Push the branch and open a PR against `main` with auto-merge.
