# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Blundr: a full-stack app that fetches a user's Lichess games, runs them through Stockfish to detect
blunders, and turns each blunder into a spaced-repetition (SM-2) flashcard for training. Deployed at
blundr.ch.

Where it's going: personalized training built from the player's own games — openings, tactics,
endgames and strategy, not just blunders. `specs/` holds the plan: `mission.md` (the why),
`roadmap.md` (phases in order), and `features/<NN-name>/` (requirements, design and tasks per phase).
Read the relevant feature spec before working on a roadmap item.

## Commands

```bash
# Backend dev server (http://localhost:8000)
uv run python run.py                    # or: make backend
uv run uvicorn app.main:app --reload

# Frontend dev server (http://localhost:3000, proxies /api to :8000)
cd frontend && npm run dev               # or: make frontend

# Both at once
./run_dev.sh                              # or: make dev

# Backend tests
uv run pytest                             # or: make test
uv run pytest tests/test_games.py
uv run pytest tests/test_blundr_features.py::TestAuth::test_register_returns_token
uv run pytest --cov=app --cov-report=term # or: make test-cov

# Lint / format (ruff)
make lint          # uv run ruff check app tests
make lint-fix
make format

# Frontend build check and tests (Vitest + jsdom, `src/**/*.test.ts(x)`; CI runs both)
cd frontend && npm run build
cd frontend && npm test
```

Stockfish must be on `PATH` (`brew install stockfish`) for analysis to run — `run_analysis_job` /
`detect_blunders` will fail without it. Tests exercise the real engine (see `_StubEngine` in
`tests/test_blundr_features.py` for the cases that don't).

`tests/conftest.py` points `DATABASE_URL` at a throwaway `tests/test_blundr.db` and builds one
shared `TestClient` for the whole test session — this must happen before `app.config`/`app.main`
import anywhere, because `app.state.lichess_client`'s connection pool binds to whichever event loop
first touches it. Don't add a second module-level `TestClient`.

## Architecture

**Backend** (`app/`, FastAPI + async SQLAlchemy/aiosqlite): routes are thin; logic lives in
`services/`.

- `services/lichess_client.py` — Lichess API client. Sends a custom `User-Agent`
  (`Blundr/<version> (+https://blundr.ch)`); Lichess silently 404s requests with generic
  httpx/curl-default UAs on the games-export endpoint instead of a real 4xx, so don't drop this
  header. One `httpx.AsyncClient` + `LichessClient` is created once in `main.py`'s lifespan and
  shared via `app.state`, not per-request.
- `services/analysis_service.py` — the core loop: replay a game with python-chess, call
  `engine.analyse()` once per position (gets eval + best-move PV in one call), convert centipawns to
  win% with `win_prob()` (same sigmoid Lichess uses), and flag a blunder when win% drops by
  `BLUNDER_WINPROB_THRESHOLD` *and* the pre-move win% was still above `BLUNDER_MIN_WINPROB_BEFORE`
  (a big drop from an already-lost position isn't worth drilling). Runs as a background asyncio task
  per user (`AnalysisJob`, tracked in `app.state.analysis_jobs`), with games spread across
  `ANALYSIS_CONCURRENCY` parallel Stockfish processes via a shared queue. Each game's blunders are
  persisted as soon as that game finishes, so a mid-job crash keeps completed work.
  `analyze_game()` also returns the per-move data the loop computes anyway (eval after each move,
  engine's best move before it), saved on `AnalyzedGame.positions` — see below.
- `services/game_phase.py` — `game_phase(board, ply)`: opening / middlegame / endgame by piece count.
  The one place those thresholds live.
- `services/deviation_service.py` — checks each game once against the user's trained repertoire
  (course moves; the pure `first_deviation()` lives in `repertoire_service`): records where it
  first left it; when the user left a course line in a game played after that move's card was made,
  answers the card wrong (`apply_answer(card, False)`, `ReviewLog` "again"), once per game; makes a
  punish card when the opponent left it with a blunder. Runs after each analyzed game, each backfill
  batch, and each course change; a game whose colour has no repertoire yet stays unchecked until it does.
- `services/masters_service.py` — master move statistics from the offline 40H database, in their
  own SQLite file (`MASTERS_DB_PATH`, default `masters.sqlite` beside the main database): built in
  the background at startup from a pinned, checksummed archive (`MASTERS_AUTO_BUILD`, off in
  tests), read through `app.state.masters_book`; `is_theory()` is the one theory rule.
- `services/engine_lines.py` — Stockfish's top 4 moves for a position, cached in `engine_lines`,
  at most one run at a time across the app (a caller waiting over 5 s gets "engine busy";
  `wait=0` runs only if the engine is free).
- Reply data for courses (from the old step-by-step builder, specs/features/02-openings/
  repertoire-builder.md; its screens and routes were removed in W3, course-openings.md):
  - `services/explorer_service.py` — what players at the user's level reply, from the Lichess
    explorer with the user's own token; cached per position and rating band for 30 days in
    `explorer_cache`; one request at a time per user, 60 s back-off on a 429; never raises.
  - `services/repertoire_builder.py` — `walk()`, pure: best-first from the start, likelihood =
    product of the opponent replies' shares; a user-turn position in scope (≥ 1/goal) without a
    repertoire move is a gap.
  - `services/builder_service.py` — the walk's I/O: explorer data within a time budget, master
    games where the explorer can't answer. Used by the course step and the colour summary.
  - `services/builder_prefetch.py` — the course jobs only (`schedule_course_prefetch`,
    `schedule_course_explanations`); off in tests (`BUILDER_PREFETCH`).
- Opening courses (specs/features/02-openings/opening-course.md): pick a named line, learn it
  variation by variation. `services/opening_catalog.py` — the dataset's named lines with their
  moves (in memory), search, entry point. `services/course_walk.py` — pure: the builder's `walk()`
  started at the entry point (floor 1 in 100 from there), spine replies always followed, spine
  gaps first; a spine move is learned only once it's in the repertoire. `services/course_service.py`
  + `routes/courses.py` — recommendation off the spine (`recommend()`, specs/features/app-structure/
  course-review-learn.md C1: engine moves within `COURSE_WINDOW_CP` 50, theory within
  `COURSE_THEORY_WINDOW_CP` 100; the engine's top theory move within 50 cp, else its top move, switched only for
  a move scoring `COURSE_LEVEL_GAP` more at the user's level with `COURSE_LEVEL_MIN_GAMES` on both),
  the step / play / go-deeper endpoints, conflicts as a 409
  with the count `_prune` would remove. A variation with a new move is then drilled: replayed from
  the start until 2 clean runs in a row (`POST /courses/{id}/drill`; the client says whether a run
  was clean), and steps follow the drilled line until then. `builder_prefetch.schedule_course_prefetch` works 4 user
  moves ahead and calls `explanation_service.explain_now` (direct Claude calls, at most
  `COURSE_EXPLANATIONS_PER_DAY` a day, counted in memory, shielded from job cancellation).
- Also-good moves (course-review-learn C2): `course_service.also_good()` — the other moves
  `allowed_moves()` accepts, from stored engine lines only (`cached_engine_lines`, never a new run).
  Sent as `also_good` on each user move of `/reviews/line` and on a course's "yours" step; the
  boards show them in blue, take them back and don't grade or reveal the course move.
- Course variations (specs/features/02-openings/course-variations.md): `services/course_variations.py`,
  pure — `build_lines()` (each variation's full line and branch point, D6), `replay()` (a game's
  `follow_repertoire` plus the positions it reached) and `variation_stats()` (met / played to the
  end / left, last exit; the header counts early exits only in games that reached the entry).
  `GET /courses/{id}/variations` replays every analyzed game of the colour on read (no engine, no
  Lichess); screen `components/repertoire/CourseVariations.tsx`. A course's total is
  `course_service.shown_total()`: the larger of the live count and `OpeningCourse.planned_variations`,
  stored by the explanations job (`planned_complete` = its last walk was whole; "so far" shows only
  while it isn't; "go deeper" resets both).
- `services/theory_line.py` — `out_of_theory_at()`, pure: the first move of a line that isn't
  `is_theory()`, sent with a line and a course step for the "Out of theory" marker.
- `services/repertoire_graph.py` — `build_graph()`, pure: a colour's game tree merged with the
  trained repertoire, master moves and dataset theory, folded; the one mark is "you left theory".
  Behind `/repertoire/{color}/graph`, the read-only overview at `/openings/:color/repertoire`.
- `services/progress_service.py` — progress measures from stored game data: the weekly rate of
  tactical mistakes (plies with a missed or allowed tactic, once each) per 100 user moves
  (`/stats/tactic-rate`, `rate_by_week()`) and how often the user leaves their repertoire
  (`/stats/repertoire-depth`: of games that reached a prepared position on the user's turn, the %
  where they played another move; opponent exits don't count). The latter is replayed against
  the current repertoire on every request, never from the stored `repertoire_*` columns.
  `month_of()` / `last_months()` / `local_date()`: calendar months and days in `User.timezone`.
- `services/explanation_service.py` — opening explanations written by Claude (Anthropic SDK,
  Message Batches API at half price), grounded in engine and game data, in three short parts
  (`their_move` / `why_this_move` / `plan`, `PROMPT_VERSION` 4). Claude rows from an older
  version are rewritten in place by the batch worker and served until then; owner rows never
  are. Besides repertoire moves it explains the moves courses queue in `explanation_requests`
  (a course's whole tree, when it starts and on "go deeper"). A background worker
  started in `main.py`'s lifespan, off when `ANTHROPIC_API_KEY` is empty. Every API call goes
  through the `AnthropicClaude` adapter; tests use a fake and never call the API.
- Tactics (specs/features/03-tactics/):
  - `services/tactic_themes.py` — `tag(board, line)`: 18 theme keys, rules written from the
    definitions (never from lichess-puzzler, AGPL), gated at ≥ 0.90 precision on
    `tests/fixtures/lichess_puzzles_sample.csv` (3,000 CC0 Lichess puzzles; regenerate with
    `scripts/sample_lichess_puzzles.py` from a downloaded `lichess_db_puzzle.csv.zst`, never fetched
    by code). `quiet_move` (0.84) is in `DISABLED_THEMES`, so 17 ship; `hanging_piece` has the thinnest
    margin (0.909). `tag()` reads `board.move_stack` (intermezzo), so pass a board replayed from the game start.
  - `services/tactics_engine.py` — the line-finding engine work at `TACTICS_DEPTH`, up to `TACTICS_MAX_PLIES`:
    keeps trailing loser plies (an exchange isn't a win), never settles while the winner isn't
    ahead, never cuts mating steps, stalemate is never a tactic.
  - `services/tactics_service.py` — candidates from the stored positions, then the engine: "missed"
    (the user could have won material: gap ≥ `TACTICS_GAP_CP`, or `TACTICS_NO_THEME_GAP_CP` when no theme),
    "allowed" (the opponent's reply wins; position not already lost, `TACTICS_LOST_FLOOR_CP`), "found"
    (user played it). A no-theme "allowed" finding is one step (the opponent's best move). Moves within
    `TACTICS_ACCEPT_CP` of the best count as right. Creates the cards.
  - `services/tactics_backfill.py` — its own per-user job (`app.state.tactics_jobs`), started after a
    sync's move backfill (and by a skipped sync) and not part of the sync; progress is
    `tactics_total/done/running` in `/analysis/status` (`sync_running` covers the sync itself);
    restarts a dead engine. The first run after deploy re-analyses pre-Phase-1 games and re-points
    old blunder cards (below); a game without moves only gets its blunder cards moved onto
    fallback tactics (no engine), and is checked properly once the move backfill fills it.
  - `services/tactic_explanations.py` — Claude explains each `missed` / `allowed` tactic in
    two parts (`ai_best_move` / `ai_your_move` on `tactics`, `TACTIC_PROMPT_VERSION`), a third
    batch kind in the explanation worker (`ExplanationBatch.kind="tactic"`, custom ids
    `tc-<id>-<detector_version>`, at most 500 a batch); shown on the teaching card (`ai_explanation`,
    only while `ai_detector_version` matches), else the rule-built line
    (specs/features/03-tactics/tactics-polish.md).
  - `GET /reviews/tactic?after=<tactic id>`: never the same game moment (that tactic, or its
    game within 2 plies) right after it unless nothing else is due; `history.days` feeds the
    dot strip (`components/TacticHistoryStrip.tsx`).
  - `GET /stats/tactic-themes` in `routes/stats.py` (per-theme totals and monthly miss rate,
    specs/features/03-tactics/progress-stats.md; shown on `/stats/tactics`, `TacticsStatsPage`)
    and `GET /reviews/tactic` in `routes/reviews.py` (with the tactic's review `history`).
  - Teach first (specs/features/03-tactics/teach-first.md): `GET /reviews/tactic` sets `teach`
    (`TacticTeach`, `tactic_payload.teach_payload()`) when no served card of the tactic was ever
    reviewed or introduced; the frontend shows `TacticTeachCard` (ungraded, no ring run) instead
    of the puzzle. `POST /reviews/tactic/{id}/taught` sets `Tactic.taught_at` and introduces its
    cards for tomorrow (no `ReviewLog`); `_items_started_today` counts a tactic by `taught_at`
    and leaves a taught tactic's later answers out. The explanation is written about the game,
    so the quiz and Woodpecker don't show it (the Analyse board does that job); the one
    exception is repeating `played_uci` on a find/avoid card. Spot/avoid theme chips read
    "Their tactic: …".
  - `services/tactic_payload.py` — `tactic_payload(db, tactic, card_type, cards=None)`: the
    board payload of one tactic, shared by `/reviews/tactic` (with its cards) and Woodpecker
    (no cards: nothing graded).
  - Woodpecker drills (specs/features/03-tactics/woodpecker.md): `services/woodpecker_service.py`
    + `routes/woodpecker.py` (`/woodpecker/...`). A fixed, mixed set of 25/50/100 missed
    (`find`) / allowed (`spot`) tactics from a month (in `User.timezone`) or the most recent,
    solved cycle after cycle in a per-cycle shuffled order (`cycle_order`, seeded by set and
    cycle, then `respace()`d so no two neighbours share a game moment, `same_moment()`); done when a cycle is ≥ `WOODPECKER_DONE_ACCURACY` right first time at under
    `WOODPECKER_DONE_SECONDS` a position. One active set per user (partial unique index
    `ux_woodpecker_sets_active`, made in `create_tables()`). Attempts (`woodpecker_attempts`,
    one per item per cycle, first wins) **never touch `review_cards` / `review_logs`**. An item
    whose line can't be replayed is marked `skip` and left out of every cycle. Frontend: `/tactics`
    is `TacticsLayout` (tabs Review | Woodpecker), `WoodpeckerPage` and `WoodpeckerDrill`; the
    board is `components/TacticLinePlayer.tsx` (`mode` review | drill), shared with the review
    queue. A drill visit posts one tactics ring run (`woodpecker:<set id>`).
- Endgames (specs/features/04-endgames/; F1 missed endgames (#79), F2 play it out (PR pending)):
  - `services/endgame_outcome.py` — pure: expected result from an eval (`ENDGAME_WIN_CP` 300 /
    `ENDGAME_DRAW_CP` 100, the band between is the gap) or a tablebase category, the ending type
    (`ENDING_LABELS`: King and pawn, Rook, Minor piece, Queen, Rook and minor, Mixed) and
    `find_mistake()`: the target is the best result the window reached before a user move; the
    mistake is the user move after which it drops below that and doesn't come back.
  - `services/endgame_service.py` — `check_game()`: from the first endgame position, when the
    stored evals say the user stood better than the game ended, re-evaluates the window at
    `ENDGAME_DEPTH` (tablebase first at ≤ 7 pieces) and creates, updates in place or deletes the
    game's one `Endgame` row (a user move that was the engine's best is never the mistake); a
    game with `termination` NULL is skipped, version untouched; clock losses (`CLOCK_ENDINGS`)
    are never items. Run
    by the tactics backfill job (a game is picked when either version is behind). Engine and
    tablebase calls all come before any write (the tablebase caches in its own session).
    `conversion_by_month()` behind `GET /stats/endgames` (stored evals only, no engine);
    `GET /endgames` (`routes/endgames.py`) lists the items, with `in_tactics`. Keeps each row's
    one card (`_keep_card`): its type follows the target in place, none when `in_tactics` (R6.1).
  - `services/tablebase.py` — Lichess tablebase (`TABLEBASE_URL`, Blundr's User-Agent), one
    request at a time, 60 s back-off on a 429, cached forever in `tablebase_cache`; `probe()`
    never raises (`None` = ask the engine). Tests point `TABLEBASE_URL` at a dead local port.
  - `services/endgame_explanations.py` — Claude explains each item (`what_went_wrong` /
    `the_idea`, `ENDGAME_PROMPT_VERSION`), a second batch kind in the explanation worker
    (`ExplanationBatch.kind="endgame"`, custom ids `eg-<id>-<ply>-<best_uci>`, so a result for a
    row the detector has since changed isn't stored). Refused twice → `explanation_model=
    "refused"`, not re-sent until the prompt version changes.
  - `services/play_engine.py` — the engine runs are played against (`app.state.play_engine`):
    one Stockfish started lazily, one search at a time (`ENDGAME_PLAY_DEPTH` 18 capped at
    `ENDGAME_PLAY_MS` 1500), restarted if it dies; over 5 s waiting → `EngineBusy` (503). Not
    shared with analysis or `engine_lines`.
  - `services/endgame_run.py` — `step()` behind `POST /endgames/{id}/move` `{moves}` (every move
    since `fen_start`, at most 2 × `ENDGAME_SECURE_MOVES`; no run state on the server): fails
    only in a definite class below the target, secured on a game end at the target or after
    `ENDGAME_SECURE_MOVES` (10) moves (convert: still in the win class, the gap fails with no
    slip; hold: unless lost); a move that is the best one at its position never fails the run (no
    slip to blame, the run plays on); else the tablebase's or
    engine's reply. `GET /reviews/endgame` serves the most urgent card without type or
    explanation; `GET /endgames/{id}/reveal` gives them after the graded run.
  - Frontend: `/endgames` is `pages/EndgamesPage.tsx` (Train: due count and
    `components/EndgamePlayer.tsx`; the conversion chart, clock losses as a note, items grouped
    by ending type); `ComboChart` takes an optional dashed `line2`. The board's first finished
    run posts the grade once (never again, even if that post failed) and the ring run, then
    shows the type, the slip (played red, better green) and the explanation; "Play again" posts
    nothing and shows no explanation. A 503 takes the move back ("Engine busy — try again").
    Next waits for the grade's post to settle (else the same card comes back and is graded twice).
- `services/srs_service.py` — FSRS scheduling via py-fsrs (`fsrs`), right or wrong (no grade
  buttons; specs/features/fsrs/fsrs.md); the only module that imports `fsrs`.
  `apply_answer(card, correct)` mutates a `ReviewCard` in place: right is FSRS `Good`, wrong is
  `Again` (one 10-minute learning / relearning step). Default FSRS parameters, settings `SRS_*`
  (retention 0.9, max interval 365 days, fuzz, tuned parameters; fuzz off in tests). The SM-2
  columns are still filled for their readers (`repetitions` = right-answer streak, `lapses`,
  `interval_days` = interval just scheduled); `ease` is frozen. `replay()` rebuilds FSRS state
  from `ReviewLog` grades (`db._backfill_fsrs_state`, once per card). `POST /reviews/{id}`
  takes `{"correct": bool}` and logs `ReviewLog.grade` as "good" / "again".
- Daily rings (specs/features/app-structure/daily-rings.md): `routes/training.py`.
  `POST /training/runs {area, ref, run_id}` records an item played to its end (a tactic line, an
  opening variation: line review, course learn or drill run) in the append-only `training_runs`;
  `run_id` is the client's UUID, unique per user, so a retried post counts once.
  `GET /training/today` counts runs since the user's local midnight (`User.timezone`, IANA, sent
  by the browser after sign-in when it differs) against `User.goal_openings` / `goal_tactics` /
  `goal_endgames` (1–100, in `/settings`), one ring per area in `RING_AREAS` (schemas.py:
  openings, tactics, endgames — a graded endgame run, ref `endgame:<id>`; strategy joins when it
  ships). Frontend: `components/Rings.tsx` in Home's `#rings`, `postTrainingRun()`
  in `api.ts` (fire and forget, one retry), ring colours `--ring-*` in `styles/tokens.css`.
- `services/lichess_auth.py` + `routes/auth.py` — Sign in with Lichess, the only way in
  (specs/features/lichess-sign-in/design.md): OAuth 2 with PKCE, run by the server
  (`/auth/lichess/start` and `/callback`); the user's Lichess token is stored Fernet-encrypted
  (`LICHESS_TOKEN_KEY`), and every Lichess call made for a user gets it through
  `user_lichess_token()`. A token Lichess rejects is cleared and the app asks to sign in again.
  The callback hands Blundr's JWT to the browser in a `/#auth=` fragment. Never log or return the
  Lichess token.
- `services/auth_service.py` — Blundr's own JWT (pyjwt). Route-level auth is a single dependency,
  `deps.get_current_user`, decoding the Bearer token and loading the `User` row.

**Data model** (`app/models/db_models.py`): `User` → `AnalyzedGame` → `Blunder` → `ReviewCard`
(1:many at each level). `Blunder` rows are still written, but nothing reads them for stats any more (the
tactics stats replaced them); no new blunder cards are made, and `kind="blunder"` cards are never
served or counted.

`Tactic` (`tactics`, Phase 3) is a tactic in a game: `outcome` is `"missed"` (the user could have
played it), `"allowed"` (the opponent found one) or `"found"` (the user played it; no cards, kept so
a theme's miss rate has its denominator), with the theme, the winning line and the position. Cards
(`kind="tactic"`, source `tactic_id`): `find` for missed, `spot` + `avoid` for allowed; `step` is the
index among the winner's plies. The tactics backfill re-points old blunder cards in place (SM-2
state and `ReviewLog` kept); punish cards of missed tactics stay `kind="blunder"`, unserved.
`Endgame` (`endgames`, Phase 4) is a missed endgame, at most one per game: the user move (`ply`,
`fen_start` before it) that let the expected result (`target` win / draw) go when the game also
ended worse (`actual` draw / loss), the better move and its line, evals / tablebase categories,
`ending_type`, Claude's explanation and `detector_version`. One card each (`kind="endgame"`,
source `ReviewCard.endgame_id`, `card_type` "convert" for a win target, "hold" for a draw, step 0;
`db._backfill_endgame_cards` once for older rows), none when a themed missed/allowed tactic has
the same game and ply (R6.1). `AnalyzedGame.termination` is Lichess's `status` (NULL = not known yet, filled by the
move backfill; "unknown" = Lichess no longer has the game); `AnalyzedGame.endgames_version` is
the detector version a game was checked with. `ExplanationBatch.kind` is "opening" or
"endgame". `tablebase_cache` keeps raw tablebase answers by FEN without move counters.
Opening cards are practised as whole lines, per course (`GET /reviews/line?course_id=`,
`OpeningPractice.tsx` with `courseId`, the course page's Review): from the start to the end of the
branch holding the most urgent due card of that course, staying on that course's lines; the user plays every one of
their moves, only due ones are graded (one card each, once per session), a new move is shown with
its explanation first, and later explanations only appear after a wrong move. Punish cards keep the
one-position flow (`LineReview` with `kinds=['deviation']`, on the colour page).

`OpeningCourse` (`opening_courses`, unique on user + colour + spine) holds a course's named line,
entry point and depth, plus the drill (`drill_uci`: null = none, `""` = pending until the
variation's end, else the drilled line; `drill_clean`); what's learned is read from the repertoire. Moves learned in a course are
`RepertoireMove.source = "course"` with `RepertoireMove.course_id` set (backfilled once by
`db._backfill_course_ids` through `repertoire_service.course_of()`; one row per position, so a
shared start belongs to the oldest course). **Only rows with a `course_id` are trained**
(`db_models.TRAINED`, used by every reader of the repertoire: reviews, summary, graph, deviations,
the repertoire-depth chart, explanations, prefetch, courses). Builder (`"manual"`) and `"games"`
rows and their cards stay in the database, hidden (reversible); a course move at such a row's
position takes the row over. `GET /courses/{id}/summary` counts a course's variations (leaf lines
of its moves) due and new. Their cards are "introduced" (`last_reviewed_at` set, no
`ReviewLog`) with first reviews spread at most 15 a day from tomorrow, and course items don't
count against `max_new_per_day`.

`ReviewCard`'s FSRS state is `stability`, `difficulty`, `fsrs_state`, `fsrs_step` (NULL until FSRS
first schedules the card; cards answered before FSRS got it by replaying their `ReviewLog`, due
dates kept).

`ReviewLog` is an append-only history of grades, separate from `ReviewCard`'s current scheduling
state, so future analytics don't require a schema change.

`ReviewCard` is generic over the kind of training item it drills: `kind` (`"blunder"` retired,
`"tactic"`, plus the opening kinds)
plus one nullable source column per kind (`blunder_id`; later kinds add their own column and an
entry in `CARD_SOURCE_COLUMNS`), and `step` = which move of the item's line the card drills, so a
line is scheduled move by move (blunder cards are always step 0). Create cards with
`new_review_card()`, which checks exactly one matching source is set. The review queue
(`routes/reviews.py`) groups cards by item — `(kind, source id)` — so an item spends one slot of
`max_new_per_day` however many cards it has; `/stats/overview` reuses the same helpers.

`AnalyzedGame` also keeps the game's move data for games analyzed since Phase 1: `positions` (JSON,
one `{san, uci, eval_cp, best_uci}` per ply; FENs come from replaying), `user_moves`, `speed`,
`initial_eval_cp`. Games analyzed before Phase 1 get their moves from Lichess later (`services/backfill_service.py`,
run at the tail of each sync): for those, every `eval_cp` and `best_uci` is null and
`initial_eval_cp` stays NULL. Anything reading them must handle null; a game Lichess no longer
has keeps `positions` NULL.

**SQLite runs in WAL mode** (set in `create_tables()`): several sessions run at once (a builder
step, its Lichess lookup, the background job), and in the default journal a reader blocks another
session's commit ("database is locked"). The database directory therefore also holds
`blundr.db-wal` and `blundr.db-shm`; back up with the SQLite backup API (as below), not by
copying `blundr.db` alone.

**DB migrations**: no Alembic — `db.create_tables()` runs `Base.metadata.create_all` plus a series of
manual `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`-style checks (see `app/db.py`) for columns added
after the table already existed in production. Follow that pattern for new columns rather than
introducing a migration framework, unless this moves off SQLite. A change SQLite can't do in place
(dropping NOT NULL, changing a constraint) needs a table rebuild — see `_rebuild_review_cards()`
for the safe order (create new, copy, check row count, drop old, rename new; never rename the old
table aside, or SQLite rewrites other tables' foreign keys to follow it) and
`tests/test_migrations.py` for how to test one against the old schema.

**Frontend** (`frontend/src/`, React 18 + TypeScript + Vite, react-router-dom 6 pinned,
`BrowserRouter` in `main.tsx`): the routes are in `App.tsx` (table in
specs/features/app-structure/navigation-home.md) and each renders a page from `pages/` — Home,
Openings (`OpeningsPage.tsx`: `/openings/:color`, `…/courses/:courseId` (Review, then Learn),
`…/repertoire`), Tactics, Endgames (`EndgamesPage.tsx`: Train, then the stats), Strategy
("coming soon"), Settings. Navigate with `Link`/`NavLink`/`useNavigate`, not view state. Signed out, every path
shows the landing page. `App.tsx` reads the `#auth=` / `#auth_error=` fragment once on mount
after signing in with Lichess, then replaces the URL with `/`. nginx falls back to `index.html`,
so deep links work in production. `services/api.ts` is the sole fetch layer (JWT from storage, attached
as `Authorization: Bearer`). Chessboard UI (`TacticsPractice.tsx`, `OpeningPractice.tsx`) uses `react-chessboard` +
`chess.js`, distinct from the backend's `python-chess`. Every board's click-to-move comes from
`utils/clickToMove.ts`; a board's own square highlights go in as its `squareStyles`, never as a
`customSquareStyles` prop of its own (it would replace the selection; a test checks every board). `/tactics` is training
only (`TacticsPractice`); its stats are `/stats/tactics`, reached from Home's tactics chart
(`TacticRateChart`, shared by both). Every board's promotions go through `utils/promotion.ts` (modal dialog).
Analysis board (specs/features/analysis-board/): `components/AnalyseButton.tsx` opens
`AnalysisBoard.tsx` (modal; both sides move, one flat line of moves) at a board's position. A board
shows the button only while no graded or drilled answer is pending (the spec's table). The engine
runs in the browser: `utils/engine.ts`, one lazy Web Worker with Stockfish's single-threaded lite
WebAssembly build, MultiPV 3 to depth 20, never the server engine. Its files are committed in
`frontend/public/engine/` (GPL-3: `COPYING.txt` beside them, the board links to the source);
update them with `scripts/copy-engine.mjs` and `ENGINE_VERSION`.

**Theme** (specs/features/redesign/design.md): Material 3 tokens in our own CSS. `styles/tokens.css`
is generated by `frontend/scripts/make-theme.mjs` (change it there, never by hand): light on `:root`,
dark on `:root[data-theme="dark"]`. `utils/theme.ts` keeps the preference (`localStorage`
`blundr.theme`); a script in `index.html` applies it before first paint. Colours come only from
tokens: `noHexColours.test.ts` fails on a hex or `rgb()` in `.ts`/`.tsx` outside
`utils/boardColors.ts` (the board is the same in both themes). Code needing a colour string uses
`useThemeColors()`.

**Config** (`app/config.py`): a single pydantic-settings `Settings` object read from `.env`.
`CORS_ORIGINS` and `DEFAULT_GAME_TYPES` are comma-separated strings (not JSON arrays) via a custom
`NoDecode` + before-validator — keep new list-typed settings consistent with that if you add any.
`extra = "ignore"` is required because `.env` is shared with `docker-compose.yml` (`DOMAIN`,
`STOCKFISH_*` build args) which aren't `Settings` fields. In production the backend container gets
its settings **only** through the `environment:` block in `docker-compose.yml` (`.env` isn't
copied into the image), so a new setting must be added there too, or it silently keeps its
default on the VPS.

## Notes

- Three Docker containers in production (`backend`, `frontend`, `caddy`) plus an optional
  `goatcounter` analytics container — see the README's Docker section for the deployment details,
  and `.github/workflows/deploy.yml` for how a push to `main` reaches the VPS.
- `blundr.db` in the repo root is the local dev SQLite database — never the one tests use.
- Production VPS: `ssh blundr-vps` (alias in `~/.ssh/config` for `root@212.227.30.55`). The app is
  checked out at `/root/blundr` and runs as the compose project `blundr`; the production database
  is `/app/data/blundr.db` inside the `backend` container (volume `blundr_backend_data`). Back it up
  before any deploy that migrates the schema:
  `ssh blundr-vps 'cd /root/blundr && docker compose exec -T backend python -c "import sqlite3; s=sqlite3.connect(\"/app/data/blundr.db\"); d=sqlite3.connect(\"/app/data/blundr.db.backup\"); s.backup(d); d.close()"'`
  then `docker compose cp backend:/app/data/blundr.db.backup .` and `scp` it down, keeping the
  `blundr.db.*` name so `.gitignore` covers it locally. Deploys happen only
  through CI on `main`, never by editing files on the server.
- Production logs survive deploys in `/app/data/logs/blundr.log` (`LOG_FILE`, rotated at 10 MB, 5
  kept; `app/log_file.py`): `ssh blundr-vps 'cd /root/blundr && docker compose exec -T backend
  grep -h "database is locked" /app/data/logs/blundr.log*'`. `docker compose logs` only has the
  current container's.
- **Never push directly to `main`** (it auto-deploys, and branch protection blocks it). Every change
  goes on a branch and is opened as a pull request against `main`, with GitHub auto-merge turned on.
  `main` requires two checks: `test` (`deploy.yml`) and `review` (`claude-code-review.yml`), which
  passes only when Claude reviewed that commit and found no issues. So a clean PR merges and deploys
  by itself; anything else waits for the owner, who can merge by hand (admins bypass the checks).
  PRs that change the review workflow can't pass `review` (the action skips them), so they're merged
  by hand.

## How work is split across sessions

Long sessions are expensive: every step re-reads the whole conversation (measured 2026-11-28: 78%
of a week-long session's usage was re-reading its own history). So:

- **One planning session** for ideas and design. It ends with concrete files, not code: the spec in
  `specs/features/<NN-name>/` (requirements, design, decisions) and a plan with self-contained
  tasks (files, interfaces, exact tests). A task must make sense to someone who never saw the
  planning conversation.
- **Each feature is implemented in a new session**, started from its plan file, never by
  continuing the planning session. Inside it, tasks can go to subagents given only the task's
  text and the spec path, not the conversation.
- **Don't carry a session into an unrelated feature.** Start fresh instead; the project log below
  and the specs carry the context.
- **Models:** planning and review sessions run on Opus; implementation sessions (and their
  subagents) run on Sonnet (owner, 2026-12-04). Start an implementation session with the Sonnet
  model, from its plan file.
- **Reviews:** the GitHub review checks every PR (on Sonnet, ~$0.10 each). Run an extra in-session
  reviewer only for large or risky branches (data migrations, auth). While iterating, run the test
  files you touched; run the full suite before committing.
- **At the end of each feature**, add an entry to the project log: what shipped (PR), decisions a
  later session needs, follow-ups left open. One to three lines each, newest first; drop entries
  once they stop mattering.

## Project log

Newest first. What a fresh session needs to know that the code and specs don't already say.

- **2026-12-09 · Analysis board at depth 20; "Also good" after a tactic (PR pending).** No schema
  change. The board's lite net at depth 16 disagreed with puzzle solutions (server: SF 18 at depth
  18) on 6 of 82 production tactics, mostly equal alternatives; one missed mate (tactic 70) the
  lite net misses at any depth. A solved tactic now lists the first move's other accepted moves.

- **2026-12-06 · Redesign 4/4: onboarding (PR pending).** Schema change (`users.onboarded_at`, set
  for every existing user as the column is added): back up the production DB before deploy.
  `/welcome` (`WelcomePage.tsx`), `POST /api/onboarding/done`. A first sync (`last_synced_at` NULL)
  looks `FIRST_SYNC_DAYS` (365) back; one that
  finds nothing leaves it NULL. The plan's early tactics job wasn't built: `run_analysis_job`
  already checks each new game as it finishes (don't run the backfill beside it, it would check
  in-flight games twice).

- **2026-12-06 · Redesign 3/4: Home and today's training (PR pending).** No schema change.
  `GET /training/plan` (`done/goal/due/todo` per ring area, in ring units) drives Home's Next up and
  area cards and `/train` (openings → tactics → endgames, `utils/trainSession.ts`). The players call
  `onRunDone` when the user moves on from an item (not when the run is posted, so the result stays
  visible); `getTrainingPlan()` waits for a run still being posted. `EndgameQueue` is the endgame
  Train loop, shared with `/endgames`. No "Train" nav entry.

- **2026-12-06 · Redesign 2/4: the knight and the landing page (PR pending).** No schema change.
  `components/mascot/Knight.tsx` (`pose`, `size`; greens are the `--mascot-*` tokens, the same in
  both themes); `thinking`, `celebrating` and `asleep` are for Parts 3–4. The pointing knight is
  `CoachKnight` in `ExplanationPanel.tsx` (also on course / review explanations). Course cards use
  `MiniBoard` and the new `CourseOut.entry_fen`. Signed out there is no top bar.

- **2026-12-06 · Redesign 1/4: Material theme, light and dark (PR pending).** No schema change.
  Theme tokens, `blundr.theme`, the no-hex test, knight logo and area icons (see Theme above).
  `@material/material-color-utilities` is pinned to 0.3.0 (0.4.0 can't be imported by Node).
  `IconStrategy`, `IconWoodpecker`, `IconTrain`, `IconProgress` and the `.type-*`/`.card-*`/`.chip`
  classes are there for Parts 2–4.

- **2026-12-06 · Course variations (specs/features/02-openings/course-variations.md, PR pending).**
  Schema change (`opening_courses.planned_variations` / `planned_complete`): back up the production
  DB before deploy. The count grew because it came from cached explorer data and learned moves
  only; the explanations job now stores its whole-course count and existing courses are mapped on
  their next open (no backfill), so their total shows "so far" until then. New Variations screen per
  course. Follow-ups: stats inside Review/Learn, opponent exits per variation.

- **2026-12-06 · Tactics teach first (specs/features/03-tactics/teach-first.md, PR pending).**
  Schema change (`tactics.taught_at`): back up the production DB before deploy. A never-answered
  missed/allowed tactic is shown as an ungraded teaching card, then quizzed from the next day; the
  teaching card uses one of the day's new-item slots (so does the existing backlog of never-answered
  tactics, within `max_new_per_day`). Follow-ups: none planned.

- **2026-12-05 · Tactics polish (specs/features/03-tactics/tactics-polish.md, PR pending).**
  Schema change (five `tactics.ai_*` columns): back up the production DB before deploy. The first
  deploy explains up to 500 tactics per worker cycle until all are done. Puzzles from the same
  game moment are spaced apart, in the review queue and in Woodpecker's cycle order (a fixed
  respacing of the same shuffle, so existing sets' orders change once); the review history is a
  strip of dots.

- **2026-12-05 · Analysis board (#87, #89).** An Analyse button on the tactics, endgame, line practice,
  punish, course and repertoire boards opens a free board with Stockfish 19 (lite, single-threaded)
  in the browser. No schema change. The engine files are committed (~1.9 MB), not installed: the
  `stockfish` npm package is ~200 MB per `npm ci`. Follow-ups: a variation tree, a Lichess analysis link.

- **2026-12-06 · A best move never fails a run (PR pending).** A hold run failed with "You played
  Rxe6; better was Rxe6": an earlier slip (Bg3, -240) sat in the never-failing band, then a best move
  read past -300. Now a best move isn't blamed (one extra search only when failing); `slipped: null`.

- **2026-12-05 · Hold runs judged at 10 moves (#82).** A hold card failed on a drawn
  position read just past -100 at the limit, blaming the best move. Now the gap never fails a
  hold; a convert run failing at the limit has `slipped: null` and blames no move.

- **2026-12-05 · Play missed endgames out (Phase 4 F2, PR pending).** Schema change: back up the
  production DB before deploy. A card keeps its FSRS state when re-detection moves its ply or target;
  `/reviews/due` without `kind` also returns endgame cards (no payload). Follow-ups: a per-user limit
  on `POST /endgames/{id}/move`, a skip during a run, a quicker `due_count` query.

- **2026-12-05 · Tactic cards as plain puzzles.** No avoid card when the same move was also missed (the find card
  drills that position); existing ones and their `ReviewLog` rows are deleted at startup and on a re-tag
  (`tactics_service.delete_duplicate_avoid_cards`). Before solving, the board shows only the side to move; card
  type, opponent and game move come after. No schema change.

- **2026-12-05 · Missed endgames (Phase 4 F1, #79).** Schema change: back up the production DB
  before deploy. The first sync re-exports every game once for `termination`; the first backfill
  runs the depth-20 check on old lost/drawn endgames. Follow-ups: early stop in the detection
  window; re-check items judged by the engine during a tablebase back-off.

- **2026-12-04 · FSRS replaces SM-2 (specs/features/fsrs).** Answers are scheduled by
  py-fsrs on default parameters (Good / Again); four new `review_cards` columns, filled on deploy
  by replaying `ReviewLog` (due dates kept): back up the production DB before deploy. Four `SRS_*`
  settings (also in docker-compose). Follow-ups: an optimizer script for `SRS_FSRS_PARAMETERS`,
  solve time as a grade (Hard / Easy), a retention setting per user.

- **2026-12-04 · Tactics progress stats (#74).** `/stats/tactics` (from Home's tactics chart):
  the rate chart plus every theme's monthly miss rate (`GET /stats/tactic-themes`, null under 2
  moments); `/tactics/themes` and `WeakThemes` are gone, the Tactics tab is training only. After
  solving in review the board shows the game date and the tactic's review history (Woodpecker:
  date only). `ComboChart` now draws a lone value as a dot. No schema change.

- **2026-12-04 · Courses reach their own moves.** W3's backfill only claimed `source="course"` rows,
  so builder moves a course had taught (1...d5, 2...Nf6 in the Scandinavian) were hidden while the
  course moves below them stayed trained: the course saw a gap, picked another move and pruned the
  line. `db._adopt_hidden_ancestors` (every start) gives such a row the course below it;
  `repertoire_service.cut_off()` finds course moves not reached through course moves (logged). `DELETE /courses/{id}`
  (Delete on the colour page's course list) removes a course's moves, cards and history; a shared
  start other courses need moves to them.

- **2026-12-04 · Theory preferred only within 50 cp (#70).** A course prefers a theory move only within
  `COURSE_WINDOW_CP` of the best; 50–100 cp theory moves are also-good, never picked. The audit of
  production courses found the Vienna course's own picks mostly fine; moves aren't changed by
  code, the owner swaps them in Learn (Other options).

- **2026-12-04 · Course Review / Learn screens, also-good moves (#68).** Courses pick
  the engine's top move (theory up to 100 cp behind), only new picks change. A course's home has Review (due badge) and Learn as their own routes
  (`…/courses/:id/review`, `…/learn`), colour tabs hidden on both. "Why they played" shows in
  review and drill runs only after a wrong move. No schema change; four `COURSE_*` settings (also
  in docker-compose). `tests/test_course_steps.py::test_step_yours_on_spine` fails when run right
  after `test_line_practice.py` alone (an owner explanation at the start position leaks; also on
  `main`); the full suite passes.

- **2026-12-04 · Woodpecker drills (Phase 3 F3, #66).** A Woodpecker tab under Tactics:
  fixed mixed sets from your games, solved cycle after cycle against the clock. New tables only
  (`woodpecker_sets`, `woodpecker_set_items`, `woodpecker_attempts`), no migration of existing
  ones. The drill reloads the set and next position after each solve, so finishing, resuming and
  a cycle completed by skipping an unreplayable position share one path. Follow-ups: opening
  positions in Woodpecker (the tables have a `kind` column for it); tune
  `WOODPECKER_DONE_SECONDS` once real times exist.

- **2026-12-02 · Daily rings (W4 of specs/features/app-structure).** Home's rings count finished
  runs per area since the user's midnight. Runs are posted by the players, not derived from
  `ReviewLog` (a run can grade nothing). The app has only a dark theme, so the ring colours have
  one set. Runs use the course id as `ref` (review, learn and drill); a line review without a
  course would fall back to `"card:<id>"`. Adds `users.goal_tactics/goal_openings/timezone` and `training_runs`:
  back up the production DB before deploy.

- **2026-12-02 · Course-only openings (W3 of specs/features/app-structure).** `RepertoireMove.
  course_id` (migration + backfill: back up the production DB before deploy); only course moves are
  trained, builder/games moves hidden, not deleted. The builder's routes, prefetch and
  `BuilderView` are gone, and `/openings/practice` (punish cards moved to the colour page). A
  course page puts Review (`/reviews/line?course_id=`) above Learn. A course line left in a game
  played after its card was made resets the card; older games don't. `OpeningPractice` kept its
  props (W4 hooks into it); `RepertoireGraph`'s `gaps`/`thin` props and `.builder-*` CSS are unused.

- **2026-12-01 · Routed Home and four sections (W2 of specs/features/app-structure).**
  react-router replaces `App.tsx`'s view state; `LearnView` and `RepertoireTab` are gone. Home
  (`pages/HomePage.tsx`) has an empty `<div id="rings">` for W4. Stats are tactics now:
  `/stats/tactic-rate` replaced `/stats/blunder-rate`; overview has `tactics_missed/allowed/
  mastered`, timeline `tactics`. No "blunder" left in the UI (`/reviews/stats` still returns
  `total_blunders`, unused).

- **2026-12-01 · Right/wrong answers (W1 of specs/features/app-structure).** No grade buttons:
  the answer is sent as soon as the move is played; wrong resets the card, ease included, so every
  card climbs 1, 6, 15, 37.5… days. Old `ReviewLog` rows may still say "easy"; cards keep the ease
  they had until their next wrong answer.

- **2026-12-03 · Pawn forks (#63).** A tactic now needs a net material gain of 1, not 2 (the
  eval gap already says it matters), and a fork counts when a target worth more than the forker
  takes it and is taken back (b4 Bxb4 cxb4). `DETECTOR_VERSION` 2: the backfill re-checks every
  game once and updates tactics in place.

- **2026-12-01 · Tactics trainer (#57).** Learn → Tactics replaces Blunders: missed and allowed
  tactics from the user's games, tagged by theme, drilled as `find` / `spot` / `avoid` cards;
  Weak themes shows miss rate per theme (`found` rows are the denominator). Thresholds are
  `TACTICS_*` settings (also in docker-compose). 17 of 18 themes ship (`quiet_move` fails the 0.90
  gate). The deploy migrates review cards: the first tactics backfill re-points old blunder
  cards (~8 min for 49 games locally), so back up the production DB first. `/stats/overview`'s
  `blunders_mastered` now counts tactic items; Settings says "New cards per day". Follow-ups:
  `/analysis/best-reply` is unused; F2 (practice by theme) dropped 2026-12-04 (no theme clues: tactics are trained mixed), F3 (Woodpecker, mixed sets) is next; a
  `quiet_move` rule that passes the gate.

- **2026-11-30 · Open items fixed (#55).** `make lint` is clean, with ruff pinned to 0.15; keep it
  at 0 errors. The blunder tab's stats use `/reviews/stats?kind=blunder`. Production logs at INFO
  (httpx at WARNING). Course options include the user's own game moves. Shutdown waits up to 5 s
  for direct explanation calls. The test DB's `-wal`/`-shm` files are no longer tracked.

- **2026-11-30 · How often you leave your repertoire (#52).** The Dashboard's repertoire chart
  is now % of games where you left your repertoire (specs/features/02-openings/progress-measure.md),
  computed on read; the average-depth line and opponent exits are gone from it. The stored
  `repertoire_exit_ply` / `repertoire_plies` still drive deviation cards only.

- **2026-11-29 · Whole-course explanations, alternatives (#48).** Starting/resuming a course and
  "go deeper" queue every move the course will teach in `explanation_requests`
  (`builder_prefetch.schedule_course_explanations`, its own job slot); the batch worker
  explains them like repertoire moves. Prompt v4 lists the alternatives (cached engine lines,
  then theory) and says why this move over them, so Claude's explanations are rewritten again.
  Batches now record their prompt version (null = v3). Requests stay in the table once
  explained (settled by any explanation row); nothing prunes them.

- **2026-11-29 · Their move on their turn (#47).** "Why they played …" shows on the
  opponent's turn and stays for your reply, in courses (`CourseStep.their_move`, from
  `their_move_at`) and line practice (the next user move's explanation). Prompt v3 widens
  `their_move` to their idea and aim, so the worker rewrites Claude's explanations once more.

- **2026-11-29 · Course drill, three-part explanations (#46).** A course variation with a new
  move is replayed twice cleanly before the next; a swap on the drilled line restarts its drill,
  and `/play` off the drilled line is a 400. Explanations are now their move / why / the plan; on
  deploy the batch worker rewrites every older Claude explanation still in a repertoire, once.
  Old owner text keeps its `pawn_structure` until edited. `make lint` still fails on the same
  317 pre-existing errors.

- **2026-11-28 · Opening courses (#42).** "Learn an opening" on the colour page replaces the Build button
  and "Next unprepared position" (the navigator and overview stay). Course and line-practice
  boards have the panel on the right. The direct-explanation cap is in memory and resets on each
  deploy; direct explanations use cached engine lines only, so they are thinner than batch ones.
  `make lint` already failed on 317 errors before this branch (ruff unpinned). The prefetch
  imports `routes/courses.py` inside its functions on purpose (an import loop otherwise).

- **2026-11-28 · Line practice (#40), builder depth (#39).** Learn → Openings practises whole lines
  (`/reviews/line`): explanations on a move's first time, then only after a wrong move. The builder's
  goal is "up to move N" (4–12, default 6) with a fixed 1-in-100 floor at the user's level,
  shallowest gaps first; the old `goal_white/black` columns are unused. Wrong-move path checked
  in a browser on 2026-11-29.
- **2026-11-28 · Colour page (#38).** Repertoire opens on a page per colour: % complete (weighted by
  how often positions come up) and % mastered (opening cards with a 6+ day interval).
- **2026-11-27 · Navigator (#37), builder (#36).** The builder walks the tree Chessbook-style
  (named replies, moves played out). SQLite runs in WAL mode; backups must use the SQLite backup
  API. Learn queues are per kind with "Review more" (`extra_new`). The graph is only an overview now.
- **2026-11-27 · Sign in with Lichess (#35).** Only way in; tokens Fernet-encrypted
  (`LICHESS_TOKEN_KEY` in the VPS `.env`). The old password accounts were deleted on deploy; backup
  `blundr.db.backup-pre-lichess-signin` on the VPS and locally.
- **Open follow-ups:** Phase 3's "done when" (miss rate per theme falling) needs about a month of games. Phase 2's "done when" needs about a month of games on the new chart (#52)
  before it's judged.
