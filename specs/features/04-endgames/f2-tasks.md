# Phase 4 F2 — Play it out: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Starts after F1 ([f1-tasks.md](f1-tasks.md)) is merged.** It uses F1's `Endgame` rows, `endgame_outcome`, `Tablebase` and `/endgames` page.

**Goal:** the player trains each missed endgame by playing it out against the server from just before their mistake: one graded try per review (FSRS), ungraded replays, the game's explanation after the graded try, and an Endgames ring.

**Architecture:** each `Endgame` gets one `endgame` review card. A stateless `POST /endgames/{id}/move` replays the moves sent, judges the player's last move (tablebase at ≤ 7 pieces, else one search of a dedicated play engine) and answers with the reply and the run's status. The board posts the grade through the existing `POST /reviews/{id}` only for the first run.

**Tech Stack:** FastAPI, async SQLAlchemy, python-chess, React 18 + TypeScript, react-chessboard, chess.js, Vitest.

**Spec:** [requirements.md](requirements.md) R6–R9, [design.md](design.md) D9–D10 (and D1 for the result classes).

## Global Constraints

- Sonnet session, branch from `main`, PR with auto-merge; never push to `main`.
- New settings in `app/config.py` **and** `docker-compose.yml`: `ENDGAME_SECURE_MOVES` 10, `ENDGAME_PLAY_DEPTH` 18, `ENDGAME_PLAY_MS` 1500.
- Scheduling is FSRS through `srs_service.apply_answer(card, correct)` via `POST /reviews/{id}`; nothing in this plan touches `srs_service`. Replays never post a grade.
- Every board uses `utils/clickToMove.ts` and `utils/promotion.ts`; its square highlights go in as its `squareStyles`, never a `customSquareStyles` prop of its own (an existing test checks every board).
- The ending type and the explanation are never sent before the graded run ends (`GET /reviews/endgame` leaves them out).
- New columns via `db.create_tables()`'s `ADD COLUMN` helper; back up the production DB before deploy.
- `make lint` at 0 errors; full `uv run pytest`, `npm run build`, `npm test` before the PR.

## Review Focus

1. **A client sending a move list that's illegal from `fen_start`** (or for another user's endgame) → 400 / 404, never a 500. Test in Task 3.
2. **The reply itself ends the game** (opponent mates, or stalemates a convert card) → judged in the same response (mate against the player = failed; stalemate on a convert card = failed, on a hold card = secured). Test in Task 3.
3. **Engine busy for over 5 s** → 503, and the board says "Engine busy — try again" and lets the same move be resent. Test in Tasks 2 and 6.
4. **The graded post fails (network)** → the board still shows the result; the card is graded once at most (no second post on "Play again"). Test in Task 6.
5. **A promotion during a run** (K+P endings) goes through the promotion dialog and the UCI carries the piece (`e7e8q`). Test in Task 6.

---

### Task 1: Endgame cards

**Files:**
- Modify: `app/routes/endgames.py` + `app/models/schemas.py` (`EndgameItemOut.in_tactics: bool`), `frontend/src/pages/EndgamesPage.tsx` ("Trained in Tactics" on those items), `app/models/db_models.py` (`ReviewCard.endgame_id` FK nullable, relationship `endgame`; `Endgame.cards` with cascade; `CARD_SOURCE_COLUMNS["endgame"] = "endgame_id"`; unique index `ux_review_cards_endgame` on (`endgame_id`, `card_type`, `step`)), `app/db.py` (column, index, `_backfill_endgame_cards`), `app/services/endgame_service.py` (`check_game` creates the card for a new row), `app/routes/reviews.py` (`CARD_LOADS` and `cards_to_responses` include the new kind)
- Test: `tests/test_endgame_cards.py`

**Interfaces:**
- Produces: one card per `Endgame` **unless a `Tactic` with the same `game_id`, the same `ply`, `outcome` in ("missed", "allowed") and non-empty `themes` exists** (R6.1, design D10): `kind="endgame"`, `card_type` `"convert"` (target win) or `"hold"` (target draw), `step=0`, made with `new_review_card()`. `GET /reviews/due?kind=endgame` returns them; they count against `max_new_per_day` as one item each.

- [ ] **Step 1: Write the failing tests:**
  - `test_new_endgame_gets_card`: `check_game` on F1's qualifying fixture → one card, `kind="endgame"`, type matches target.
  - `test_backfill_cards_idempotent`: two `Endgame` rows without cards → `_backfill_endgame_cards` makes two; running it again makes none.
  - `test_rerun_keeps_card`: re-detecting in place keeps the card id and its FSRS columns; deleting the row deletes the card.
  - `test_due_queue_serves_endgame`: `GET /reviews/due?kind=endgame` returns the card; it uses one slot of `max_new_per_day`.
  - `test_answer_schedules_with_fsrs`: `POST /reviews/{id} {"correct": true}` → `stability` set, a `ReviewLog` "good".
  - `test_tactic_duplicate_gets_no_card`: an `Endgame` at ply 52 and a `Tactic` (outcome "missed", themes `["hanging_piece"]`) in the same game at ply 52 → no card, from both `check_game` and `_backfill_endgame_cards`; an "allowed" tactic there with themes `[]`, a `found` tactic at that ply, or a themed one at another ply doesn't stop the card.
  - `test_later_tactic_keeps_card`: a card already made stays when a matching tactic appears afterwards.
  - `test_list_marks_in_tactics`: `GET /endgames` returns `in_tactics: true` for the duplicate, `false` otherwise.
- [ ] **Step 2: Run** `uv run pytest tests/test_endgame_cards.py -v` → FAIL.
- [ ] **Step 3: Implement.** If the target changes on a re-detection, update `card_type` in place.
- [ ] **Step 4: Run** with `tests/test_review_queues.py tests/test_migrations.py` → PASS.
- [ ] **Step 5: Commit** `feat(endgames): an endgame review card per missed endgame`.

### Task 2: Play engine

**Files:**
- Create: `app/services/play_engine.py`
- Modify: `app/main.py` (create on startup lazily; quit on shutdown), `app/config.py`, `docker-compose.yml`
- Test: `tests/test_play_engine.py`

**Interfaces:**
- Produces: `class PlayEngine: async search(self, board: chess.Board) -> tuple[int | None, str | None]` (cp from the side to move, mate as ±10000; best move UCI; None, None when the game is over), at `ENDGAME_PLAY_DEPTH` with a `ENDGAME_PLAY_MS` time cap; one search at a time (asyncio lock); `class EngineBusy(Exception)` raised when the lock isn't free within 5 s; restarts the process after an `EngineError`. `async close()`. Shared as `app.state.play_engine`.

- [ ] **Step 1: Write the failing tests:** `test_search_finds_mate_in_one` (a mate-in-one FEN → that move, +10000); `test_busy_after_wait` (hold the lock, patch the wait to 0.1 s → `EngineBusy`); `test_restarts_after_crash` (kill the process; next search works).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (reuse `analysis_service._open_engine` / `_reopen_engine` / `_quit_engine`). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(endgames): play engine for endgame runs`.

### Task 3: Judging a run and the move endpoint

**Files:**
- Create: `app/services/endgame_run.py`
- Modify: `app/routes/endgames.py` (`POST /endgames/{id}/move`), `app/models/schemas.py` (`EndgameMoveIn {moves: list[str]}`, `EndgameMoveOut {status: "playing"|"secured"|"failed", reply_uci: str | None, slipped: SlipOut | None}`, `SlipOut {ply: int, played_uci: str, better_uci: str | None}`)
- Test: `tests/test_endgame_run.py`

**Interfaces:**
- Consumes: Task 2 `PlayEngine.search`, F1 `Tablebase.probe`, `endgame_outcome` (`expected_from_cp`, `expected_from_tb`, `flip_tb`, `RANK`).
- Produces: `async def step(db, eg: Endgame, moves: list[str], tb, engine) -> EndgameMoveOut` implementing D9:
  - replay from `fen_start`; any illegal move → `ValueError` (route: 400); `moves` empty → 400.
  - player's last move: game over → secured if the outcome (user's side) ranks ≥ target, else failed; else classify the position (tablebase when ≤ 7 pieces and not `unknown`, else the engine search). **Failed only when the class is definite and ranks below the target** (convert: draw or loss; hold: loss). `slipped.better_uci` = best move in the position before the player's last move (tablebase first move or engine best).
  - player moves made == `ENDGAME_SECURE_MOVES` → secured if the class is the target or better, else failed (the gap after 10 moves fails a convert card; owner 2026-12-05).
  - otherwise the reply: tablebase first move (≤ 7 pieces) or the search's best; apply it; if that ends the game, judge it the same way (mate against the player → failed; stalemate/insufficient material → secured for hold, failed for convert); else `playing`.
  - The engine search that classifies the player's move is the same one that gives the reply (one search per request when > 7 pieces).

- [ ] **Step 1: Write the failing tests** (fake tablebase keyed by `tb_key`, real or stubbed `PlayEngine`):
  - convert card, K+Q vs K start: a reasonable move → `playing` with a legal reply; a move hanging the queen → `failed` with `slipped.better_uci` set.
  - hold card, fake tablebase says `draw` then `loss` → second move `failed`.
  - convert card, engine reading in the gap (+200) on a move → `playing` (the gap never fails mid-run).
  - 10 player moves with the class still win → `secured`; with the gap → `failed`.
  - the player mates → `secured`; the reply mates the player → `failed`; the reply stalemates on a hold card → `secured`.
  - route: illegal move → 400; another user's endgame id → 404; `EngineBusy` → 503.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(endgames): judge a run move by move`.

### Task 4: The review payload and the reveal

**Files:**
- Modify: `app/routes/reviews.py` (`GET /reviews/endgame`), `app/routes/endgames.py` (`GET /endgames/{id}/reveal`), `app/models/schemas.py` (`EndgamePractice`, `EndgameReveal`)
- Test: `tests/test_endgame_review_api.py`

**Interfaces:**
- Produces:
  - `GET /reviews/endgame` → `EndgamePractice | None`: `{card_id, endgame_id, fen_start, target, player_color, played_at, opponent, due_count}` for the most urgent due endgame card (same due/new rules as `/reviews/due?kind=endgame`). No ending type, no explanation.
  - `GET /endgames/{id}/reveal` → `EndgameReveal`: `{ending_type, ending_label, explanation: {what_went_wrong, the_idea} | None, played_san, best_san, line_san: list[str]}`.

- [ ] **Step 1: Write the failing tests:** payload has no `ending_type` / `explanation` keys; nothing due → `null`; reveal returns the label and the parsed explanation, `null` explanation before it's written; another user's id → 404.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(endgames): review payload and reveal`.

### Task 5: The Endgames ring

**Files:**
- Modify: `app/models/schemas.py` (`RING_AREAS = ("openings", "tactics", "endgames")`, settings in/out `goal_endgames` 1–100), `app/models/db_models.py` + `app/db.py` (`User.goal_endgames` default 3), `app/routes/training.py:63` (goal map), `app/routes/settings.py`, `frontend/src/components/Rings.tsx` (`AREAS.endgames`: label "Endgames", unit "endgames", to `/endgames`), `frontend/src/components/SettingsView.tsx` (goal input), `frontend/src/types/index.ts`, `frontend/src/index.css` (or wherever `--ring-*` live: `--ring-endgames`)
- Test: `tests/test_training_rings.py`, `frontend/src/components/Rings.test.tsx` (create if missing)

- [ ] **Step 1: Write the failing tests:** `POST /training/runs {area: "endgames", ...}` accepted and counted by `/training/today` against `goal_endgames` (default 3); `PUT /settings {goal_endgames: 0}` → 422; Rings renders three rings when three areas come back.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(endgames): Endgames ring and daily goal`.

### Task 6: The board and the Train section

**Files:**
- Create: `frontend/src/components/EndgamePlayer.tsx`, `frontend/src/components/EndgamePlayer.test.tsx`
- Modify: `frontend/src/pages/EndgamesPage.tsx` ("Train" section above the stats: due count, the board, "Next"), `frontend/src/services/api.ts` (`getEndgamePractice()`, `postEndgameMove(id, moves)`, `getEndgameReveal(id)`), `frontend/src/types/index.ts`
- Docs: `CLAUDE.md` (architecture bullets for `play_engine`, `endgame_run`, the board; data model: endgame cards; project log entry), `specs/roadmap.md` (Phase 4 status "built", "done when" needs a month of games)

**Interfaces:**
- Consumes: Tasks 3–5 endpoints, `postTrainingRun()`, `POST /reviews/{id}` via the existing api function.
- Produces: `<EndgamePlayer practice={EndgamePractice} onNext={() => void} />`.

Behaviour (D10): the board starts at `fen_start`, oriented to `player_color`; a header says "Win this" (convert) or "Hold the draw" (hold). Each player move posts the full move list; the reply is animated in. While a request is open the board is locked. On the first run's end: post `{correct: status === "secured"}` once and `postTrainingRun({area: "endgames", ref: "endgame:<id>"})`; then fetch the reveal and show: the result ("Converted" / "Held" / "Slipped"), the ending label, if failed the slip position with the played move in red and the better move in green (via `squareStyles`), and the explanation's two parts. "Play again" resets to `fen_start`, posts nothing, shows no explanation (replays show the result and the slip only). "Next" calls `onNext`.

- [ ] **Step 1: Write the failing tests** (mock api): first run failing → one grade post `{correct:false}`, one training run, explanation shown; "Play again" then failing again → no second grade post, no explanation text; a 503 → "Engine busy — try again" and the move can be resent; a promotion move sends `e7e8q`; a failed grade post still shows the result and "Play again" still posts nothing.
- [ ] **Step 2: Run** `cd frontend && npm test -- EndgamePlayer` → FAIL.
- [ ] **Step 3: Implement** inside `BoardWithPanel`, like `TacticLinePlayer`.
- [ ] **Step 4: Run** `npm test && npm run build` → PASS. Play a convert and a hold card end to end in the browser preview against a local DB with detected rows; check the ring fills on Home.
- [ ] **Step 5: Update the docs**, run the full `uv run pytest` and `make lint`, commit `feat(endgames): play out missed endgames`, open the PR.
