# Phase 4 F1 — Missed endgames: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** find the endgames in a user's games where the result was worse than the position, explain each with Claude, and show monthly conversion rates on `/endgames`. Nothing playable yet (that is F2, [f2-tasks.md](f2-tasks.md)).

**Architecture:** a pure module decides expected results, ending types and the mistake; an I/O module classifies positions (engine at depth 20, Lichess tablebase at ≤ 7 pieces) and writes one `Endgame` row per game. It runs inside the existing tactics backfill job, keyed on its own `endgames_version`. Explanations run as their own batch kind in the explanation worker. A stats endpoint and a new page show the result.

**Tech Stack:** FastAPI, async SQLAlchemy/aiosqlite, python-chess, httpx, Anthropic SDK (via the existing `ClaudeClient` adapter), React 18 + TypeScript, Vitest.

**Spec:** [requirements.md](requirements.md), [design.md](design.md) (D1–D8). Read both before starting; section numbers below refer to them.

## Global Constraints

- Start the session on the Sonnet model, on a branch from `main`; open a PR against `main` with auto-merge on. Never push to `main`.
- No Alembic: new columns go through `db.create_tables()`'s `ADD COLUMN` helper (`app/db.py:188`), new tables through `create_all`.
- Every new setting goes in `app/config.py` **and** the backend `environment:` block of `docker-compose.yml`: `ENDGAME_WIN_CP` 300, `ENDGAME_DRAW_CP` 100, `ENDGAME_DEPTH` 20, `TABLEBASE_URL` `https://tablebase.lichess.ovh`.
- Tablebase requests send the same `User-Agent` as `services/lichess_client.py` (`Blundr/<version> (+https://blundr.ch)`).
- Tests never call the Anthropic API (use `FakeClaude` from `tests/test_explanations.py` or an equivalent fake) and never call the real tablebase (use `httpx.MockTransport`).
- No "blunder" in any UI text. Ending types are shown with labels: "King and pawn", "Rook", "Minor piece", "Queen", "Rook and minor", "Mixed".
- `make lint` stays at 0 errors; run the test files you touched while iterating, the full `uv run pytest` and `cd frontend && npm run build && npm test` before the PR.
- Back up the production DB before deploy (schema change): note it in the PR description.

## Review Focus

1. **A game whose termination is still NULL** (old game, move backfill not run yet) must be skipped by the endgame step without bumping its `endgames_version`, so it is checked later. Test in Task 5.
2. **A game the tactics step already finished** (`tactics_version` current) must still be picked for the endgame step; and a game with both versions current is not touched. Test in Task 5.
3. **Tablebase down or rate-limited** must never fail detection: `probe()` returns `None` and the engine decides. Test in Task 3.
4. **A game that never reaches an endgame, or ends in one the user won as expected,** produces no row and no engine work beyond the screen. Test in Task 4.
5. **A detector re-run on a game that already has a row** updates the row in place (same id) or deletes it if no longer qualifying. Test in Task 4.

---

### Task 1: Store how each game ended

**Files:**
- Modify: `app/models/db_models.py` (`AnalyzedGame`), `app/db.py` (analyzed_games column list near line 125), `app/services/analysis_service.py:399` (new games), `app/services/backfill_service.py:61` (`backfill_moves`)
- Test: `tests/test_move_backfill.py`

**Interfaces:**
- Produces: `AnalyzedGame.termination: str | None` (Lichess `status`, e.g. `"mate"`, `"resign"`, `"outoftime"`, `"timeout"`, `"draw"`, `"stalemate"`; `"unknown"` when Lichess no longer has the game).

- [ ] **Step 1: Write the failing tests** in `tests/test_move_backfill.py`, following the file's existing fake exporter:
  - `test_backfill_fills_termination_on_games_with_moves`: a game with `positions` set and `termination` NULL; the fake exporter returns it with `end_status="outoftime"` → after `backfill_moves`, `termination == "outoftime"` and `positions` is byte-for-byte unchanged, `tactics_version` unchanged.
  - `test_backfill_sets_termination_with_moves`: a game with `positions` NULL → gets positions and `termination` from the same fetch.
  - `test_backfill_missing_game_termination_unknown`: a game with positions, termination NULL, absent from the export → `termination == "unknown"`.
- [ ] **Step 2: Run** `uv run pytest tests/test_move_backfill.py -v` → the three new tests FAIL.
- [ ] **Step 3: Implement.** Add the column (`String(20)`, nullable) and the `("termination", "VARCHAR(20)")` entry in `create_tables()`. Set `termination=game.end_status` where `analysis_service` creates `AnalyzedGame`. In `backfill_moves` pick games where `positions IS NULL OR termination IS NULL`; for each fetched game write `termination` always, and positions/user_moves/speed/`tactics_version = None` only when `positions` was NULL. A game with positions that Lichess doesn't return gets `"unknown"`; a game *without* positions that Lichess doesn't return stays as today (NULL, asked again). `job.backfill_total` counts all picked games.
- [ ] **Step 4: Run** `uv run pytest tests/test_move_backfill.py tests/test_migrations.py -v` → PASS.
- [ ] **Step 5: Commit** `feat(endgames): store how each game ended`.

### Task 2: Expected results and ending types (pure)

**Files:**
- Create: `app/services/endgame_outcome.py`
- Modify: `app/config.py`, `docker-compose.yml` (`ENDGAME_WIN_CP`, `ENDGAME_DRAW_CP`, `ENDGAME_DEPTH`, `TABLEBASE_URL`)
- Test: `tests/test_endgame_outcome.py`

**Interfaces:**
- Produces:
  - `Result = Literal["win", "draw", "loss"]`; `RANK: dict[str, int] = {"loss": 0, "draw": 1, "win": 2}`
  - `expected_from_cp(cp_user: int) -> Result | None` (D1; mate scores are passed as ±10000)
  - `expected_from_tb(category: str) -> Result | None | Literal["engine"]`: `win`→win, `cursed-win`→draw, `draw`→draw, `blessed-loss`→draw, `loss`→loss, `maybe-win`/`maybe-loss`→None, `unknown`→`"engine"`. Categories are from the side to move; the caller flips to the user's side (`flip_tb(category)` swaps win↔loss, cursed-win↔blessed-loss, maybe-win↔maybe-loss).
  - `user_result(result: str, user_color: str) -> Result` (`"1-0"`, `"0-1"`, `"1/2-1/2"`)
  - `ending_type(board: chess.Board) -> str` (D6 keys: `pawn`, `rook`, `minor`, `queen`, `rook_minor`, `other`) and `ENDING_LABELS: dict[str, str]`
  - `CLOCK_ENDINGS = frozenset({"outoftime", "timeout"})`
  - `find_mistake(steps: list[Step]) -> int | None`, where `Step = (ply: int, is_user_move: bool, before: Result | None, after: Result | None)`, one per ply of the window, in order; returns the index into `steps` of the mistake (D3 steps 5), or None. It does **not** check the game result; the caller does.

- [ ] **Step 1: Write the failing tests** in `tests/test_endgame_outcome.py`:
  - `expected_from_cp`: 300→win, 299→None, 100→draw, −100→draw, −101→None, −300→loss, 10000→win.
  - `expected_from_tb` for all eight categories as above; `flip_tb("cursed-win") == "blessed-loss"`.
  - `user_result("1-0","black") == "loss"`, `("1/2-1/2","white") == "draw"`.
  - `ending_type`: `8/8/4k3/8/3P4/8/4K3/8 w - - 0 1` → pawn; `8/8/4k3/r7/3P4/8/4K2R/8 w - - 0 1` → rook; a bishop vs knight position → minor; KQ vs KR → other; KR+B vs KR → rook_minor.
  - `find_mistake` (results shown as before→after for user moves; opponent plies carry the same results):
    - `win→win, win→draw` → index of the second user move.
    - Slide: `win→None, None→draw` → the **first** (`win→None`), because the carried result later settles lower.
    - Recovery: `win→None, None→win, win→draw` → the third.
    - Never settles lower: `win→None, None→None` → None.
    - Draw target: `draw→loss` → that move; `None→None, None→draw, draw→loss` → the third (the target is first reached at the third's before).
    - Best result first reached later: `draw→draw, draw→win, win→draw` → the third (target win). (D3 step 5: the target is the best known result.)
- [ ] **Step 2: Run** `uv run pytest tests/test_endgame_outcome.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** the functions and add the four settings to `config.py` (with a `# specs/features/04-endgames` comment) and `docker-compose.yml`. `find_mistake`: carry the last non-None result across steps; the target is the maximum carried result seen at a user move's `before`; a candidate is a user move from then on whose own `after` is None or ranks below the target; keep the candidate only if, scanning on, the carried result reaches a value below the target before it returns to the target; if it returns to the target first, drop the candidate and continue; the target can rise (a later better result re-bases it).
- [ ] **Step 4: Run** the test file → PASS.
- [ ] **Step 5: Commit** `feat(endgames): expected results, ending types, the mistake rule`.

### Task 3: Tablebase client

**Files:**
- Create: `app/services/tablebase.py`
- Modify: `app/models/db_models.py` (new `TablebaseCache`: `fen` String primary key, `body` Text, `fetched_at` DateTime)
- Test: `tests/test_tablebase.py`

**Interfaces:**
- Consumes: `endgame_outcome` nothing; settings `TABLEBASE_URL`.
- Produces: `@dataclass TbResult(category: str, moves: list[TbMove])`, `TbMove(uci: str, category: str)` (category from the side to move *after* that move, as the API gives it); `class Tablebase: __init__(self, client: httpx.AsyncClient, base_url: str)`, `async probe(self, db, board: chess.Board) -> TbResult | None`. `tb_key(board) -> str` = `" ".join(board.fen().split()[:4])`. Shared instance `app.state.tablebase`, created in `main.py`'s lifespan with its own `httpx.AsyncClient(timeout=5, headers={"User-Agent": ...})`.

- [ ] **Step 1: Write the failing tests** with `httpx.MockTransport`:
  - `test_probe_returns_category_and_moves`: response `{"category":"win","moves":[{"uci":"e1d2","category":"loss"}, ...]}` → `TbResult("win", [...])`, moves in API order.
  - `test_probe_cached`: second probe of the same position makes no request (count transport calls); the row is in `tablebase_cache`.
  - `test_probe_skips_big_or_castling`: 8 pieces, or castling rights → `None`, no request.
  - `test_probe_429_backs_off`: a 429 → `None`; a probe within 60 s makes no request.
  - `test_probe_error_returns_none`: 500 / timeout / bad JSON → `None`, nothing cached.
- [ ] **Step 2: Run** `uv run pytest tests/test_tablebase.py -v` → FAIL.
- [ ] **Step 3: Implement.** `GET {base_url}/standard?fen=<board.fen() with spaces as _ or URL-encoded>`; one module-level `asyncio.Lock` so one request runs at a time; a back-off timestamp set on 429; cache the raw JSON. Never raises.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(endgames): Lichess tablebase client with cache`.

### Task 4: The `Endgame` row and detection for one game

**Files:**
- Create: `app/services/endgame_service.py`
- Modify: `app/models/db_models.py` (`Endgame`, D4; `AnalyzedGame.endgames_version` Integer nullable), `app/db.py` (`endgames_version` column)
- Test: `tests/test_endgame_detection.py`, fixture `tests/fixtures/endgame_games.json`

**Interfaces:**
- Consumes: Task 2 (`expected_from_cp`, `expected_from_tb`, `flip_tb`, `find_mistake`, `user_result`, `ending_type`, `CLOCK_ENDINGS`), Task 3 (`Tablebase.probe`), `game_phase()`, `analysis_service.win_prob` not needed.
- Produces:
  - `ENDGAME_DETECTOR_VERSION = 1`
  - `async def classify(engine, tb: Tablebase | None, db, board: chess.Board, user_color: chess.Color) -> tuple[Result | None, int | None, str | None, str | None]`: (expected result from the user's side, engine cp from the user's side or None, tablebase category from the user's side or None, best move UCI). Tablebase first when ≤ 7 pieces and it answers with something other than `unknown`; else the engine at `ENDGAME_DEPTH`.
  - `async def check_game(db, engine, tb: Tablebase | None, game: AnalyzedGame) -> Endgame | None`: D3 steps 1–6; writes/updates/deletes the row, sets `game.endgames_version = ENDGAME_DETECTOR_VERSION`; returns the row or None. Returns None **without** setting the version when `game.termination is None`.
  - Line: up to 10 plies after `best_uci`, from the tablebase's first moves while ≤ 7 pieces, else the engine's PV at the same search.

- [ ] **Step 1: Build the fixture.** From the owner's local backup (`blundr.db.backup-pre-daily-rings`, read-only), take 3 games as `{lichess_game_id, user_color, result, termination, positions}` into `tests/fixtures/endgame_games.json`: one that qualifies (at the first position where `game_phase()` is "endgame", the stored eval from the user's side is ≥ +300 with a draw or loss, or within ±100 with a loss; `termination` not `outoftime`/`timeout`), one that reaches an endgame and ends as expected, one that never reaches an endgame. Record in the fixture, for the qualifying game, the mistake ply the detector finds once (Step 4), so the test pins it.
- [ ] **Step 2: Write the failing tests** (real Stockfish, `tb=None` unless stated):
  - `test_qualifying_game_makes_one_row`: the qualifying fixture → one `Endgame`, `ply` equals the pinned ply, `target` in (`win`,`draw`), `actual` ranks below `target`, `fen_start` is the position before `ply` with the user to move, `ending_type` set, `line` a JSON list, `game.endgames_version == 1`.
  - `test_expected_result_no_row` and `test_no_endgame_no_row`: no row, version set.
  - `test_clock_loss_no_row`: the qualifying game with `termination="outoftime"` → no row, version set; and no engine call (pass a stub engine whose `analyse` raises).
  - `test_termination_null_skipped`: `termination=None` → None, version stays NULL.
  - `test_rerun_updates_in_place`: run twice with the version reset in between → same `Endgame.id`; then change `result` so it no longer qualifies, reset version, run → row deleted.
  - `test_tablebase_wins_over_engine`: `classify` on `8/8/8/8/8/2k5/2p5/2K5 w - - 0 1`-style position with a fake `Tablebase` returning `draw` → `"draw"` even when the engine says otherwise; with the fake returning `None` → the engine decides.
- [ ] **Step 3: Run** `uv run pytest tests/test_endgame_detection.py -v` → FAIL.
- [ ] **Step 4: Implement** the model (D4 columns, unique `game_id`, `cards` relationship left for F2), the column migration, `classify` and `check_game`. The screen (D3 step 3) uses the stored `eval_cp` (user's side already) through `expected_from_cp`; positions with a NULL stored eval count as None. Then run once on the qualifying fixture and pin its ply in the JSON.
- [ ] **Step 5: Run** → PASS. **Commit** `feat(endgames): detect missed endgames per game`.

### Task 5: Run detection in the tactics backfill job

**Files:**
- Modify: `app/services/tactics_backfill.py` (`tactics_backfill` query, `_process_one`), `app/main.py` (pass the shared tablebase; the job reads `app.state.tablebase` through a module-level setter or a parameter of `start_tactics_backfill`, builder's choice)
- Test: `tests/test_endgame_backfill.py`

**Interfaces:**
- Consumes: Task 4 `check_game`, `ENDGAME_DETECTOR_VERSION`.
- Produces: the job picks a game when `tactics_version` **or** `endgames_version` is NULL or behind; `_process_one` fills missing evals, runs `process_game` only if tactics is behind, `check_game` only if endgames is behind; one commit per game.

- [ ] **Step 1: Write the failing tests** (stub `process_game` / `check_game` with recorders via monkeypatch; follow `tests/test_tactics_pipeline.py` for job setup):
  - `test_game_with_current_tactics_gets_endgame_check`: tactics current, endgames NULL → only `check_game` called.
  - `test_both_current_untouched`: neither called, not counted in `job.total`.
  - `test_tactics_behind_only`: only `process_game` called.
  - `test_null_termination_stays_pending`: real `check_game`, `termination` NULL → after the job, `endgames_version` still NULL; a second job run picks it again.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the query (`or_` over both versions) and `_process_one` changes.
- [ ] **Step 4: Run** `uv run pytest tests/test_endgame_backfill.py tests/test_tactics_pipeline.py -v` → PASS.
- [ ] **Step 5: Commit** `feat(endgames): check games for missed endgames in the backfill job`.

### Task 6: Explanations of the game's mistake

**Files:**
- Create: `app/services/endgame_explanations.py`
- Modify: `app/models/db_models.py` (`ExplanationBatch.kind` String(10), default `"opening"`), `app/db.py` (`("kind", "VARCHAR(10) DEFAULT 'opening' NOT NULL")` on `explanation_batches`), `app/services/explanation_service.py` (`run_explanation_cycle` and `explanation_worker`)
- Test: `tests/test_endgame_explanations.py`

**Interfaces:**
- Consumes: `ClaudeClient` (`create_batch`, `batch_status`, `batch_results`, `create_with_fallback`), `settings.EXPLANATION_MODEL`, Task 4's `Endgame`.
- Produces: `ENDGAME_PROMPT_VERSION = 1`; `build_endgame_params(eg: Endgame, model: str) -> dict`; `parse_endgame_explanation(message) -> dict[str, str] | None` (needs both `what_went_wrong` and `the_idea`, non-empty); `async run_endgame_cycle(claude: ClaudeClient | None) -> dict` (same shape as `run_explanation_cycle`'s summary); custom ids `eg-<endgame id>`. The opening cycle only looks at batches with `kind == "opening"`; the worker calls `run_endgame_cycle` after `run_explanation_cycle` each tick.

- [ ] **Step 1: Write the failing tests** with `FakeClaude`:
  - `test_pending_endgames_submitted`: two rows with `explanation` NULL → one batch, `kind="endgame"`, two requests with ids `eg-<id>`.
  - `test_results_stored`: batch ended with valid JSON for one and a refusal for the other → first row gets `explanation` (JSON with both keys), `explanation_model`, `explanation_version == 1`; the second is retried once with `create_with_fallback`; still unusable → stays NULL (asked again next cycle).
  - `test_old_version_rewritten`: a row with `explanation_version == 0` is pending.
  - `test_opening_cycle_ignores_endgame_batches`: an open endgame batch doesn't stop the opening cycle from submitting, and vice versa.
  - `test_prompt_fields`: `build_endgame_params` mentions the FEN, the ending label, the played SAN, the best SAN and the line in SAN, and the actual result; asks for JSON with `what_went_wrong` and `the_idea`, ≤ 50 words each, no engine numbers quoted.
  - `test_no_key_skips`: `claude=None` → `{"skipped": "no API key"}`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**, modelled on `run_explanation_cycle` (open batch → collect; else submit pending). The system prompt says: a club-level coach; explain from the user's side; plain words; principles by name where they apply (opposition, cutting off the king, rook behind the passed pawn, …).
- [ ] **Step 4: Run** `uv run pytest tests/test_endgame_explanations.py tests/test_explanations.py -v` → PASS.
- [ ] **Step 5: Commit** `feat(endgames): Claude explains each missed endgame`.

### Task 7: Conversion stats and the item list

**Files:**
- Create: `app/routes/endgames.py` (router `/endgames`, registered in `main.py` like the others)
- Modify: `app/services/endgame_service.py` (`conversion_by_month`), `app/routes/stats.py` (`GET /stats/endgames`), `app/models/schemas.py` (`EndgameMonthOut`, `EndgameItemOut`)
- Test: `tests/test_endgame_stats.py`

**Interfaces:**
- Produces:
  - `GET /stats/endgames` → `list[EndgameMonthOut]`, 12 months oldest first: `{month: "YYYY-MM", win_games: int, won: int, win_rate: float | None, draw_games: int, held: int, held_rate: float | None, clock_losses: int}`. A game counts in the month it was played (`progress_service.month_of`, user timezone) when its first endgame position's stored eval gives win (→ `win_games`, `won` if the user won) or draw (→ `draw_games`, `held` if draw or win). A game with `termination` in `CLOCK_ENDINGS` and a result below its expected result counts in `clock_losses` only. Rates are % with one decimal, null when the denominator is under 2.
  - `GET /endgames` → `list[EndgameItemOut]` newest first: `{id, played_at, ending_type, ending_label, target, actual, explained: bool}`.

- [ ] **Step 1: Write the failing tests** (insert games with hand-made `positions` that reach ≤ 6 pieces; follow `tests/test_tactic_theme_stats.py` for setup):
  - three win-expected games in one month, two won → `win_games 3, won 2, win_rate 66.7`; one draw-expected game → `held_rate` null.
  - a win-expected game lost on time → `clock_losses 1`, not in `win_games`.
  - month boundaries in the user's timezone (a game at 23:30 UTC on the last day lands in the next month for `Europe/Zurich`).
  - `/endgames` returns only the user's rows, newest first, `explained` false until `explanation` is set; another user's rows never appear.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(endgames): conversion stats and missed-endgame list`.

### Task 8: The Endgames page

**Files:**
- Create: `frontend/src/pages/EndgamesPage.tsx`, `frontend/src/pages/EndgamesPage.test.tsx`
- Modify: `frontend/src/App.tsx:176` (route), `frontend/src/services/api.ts` (`getEndgameStats()`, `getEndgames()`), `frontend/src/types/index.ts`
- Docs: `CLAUDE.md` (architecture bullets for `endgame_outcome`, `endgame_service`, `tablebase`, `endgame_explanations`; data model paragraph for `Endgame`; project log entry), `specs/roadmap.md` (Phase 4: spec link, status "F1 built")

**Interfaces:**
- Consumes: Task 7's two endpoints.

- [ ] **Step 1: Write the failing test** (Vitest, mock `api.ts` as other page tests do): renders a chart titled "Endgames converted" with two series (Won from winning, Held from drawn), the note "N lost on time, not counted" when `clock_losses` sums above 0, and the list grouped under the ending labels with date and "Win → Loss"-style result; an empty state "No missed endgames yet" with no items.
- [ ] **Step 2: Run** `cd frontend && npm test -- EndgamesPage` → FAIL.
- [ ] **Step 3: Implement** with `ComboChart` (as `TacticRateChart` uses it) and the route replacing `ComingSoonPage area="endgames"`.
- [ ] **Step 4: Run** `npm test && npm run build` → PASS. Check the page in the browser preview against a local DB with detected rows.
- [ ] **Step 5: Update the docs**, run the full `uv run pytest` and `make lint`, commit `feat(endgames): Endgames page with conversion stats`, open the PR.
