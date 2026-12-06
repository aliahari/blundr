# Phase 4 — Endgames: Design

Requirements: [requirements.md](requirements.md) · Tasks: [f1-tasks.md](f1-tasks.md),
[f2-tasks.md](f2-tasks.md)

## Approaches considered (owner chose 1, 2026-12-05)

1. **Stockfish on the server plus the Lichess tablebase API** *(chosen)*. Each player move is posted
   to an endpoint that answers with the opponent's reply and the run's status. One dedicated play
   engine, apart from `engine_lines`' one-run slot, so analysis never blocks a run. Keeps the
   licence clean and reuses what exists.
2. **Stockfish in the browser (WASM).** Instant and no server load, but serves a GPL engine to
   users while Blundr is MIT. Ruled out.
3. **Lichess AI through the Board API.** No engine of ours, but needs a new token scope, every run
   lands as a game on the user's Lichess account, and the AI isn't full strength (wrong for "hold
   this against best play"). Ruled out.

Where a run starts and ends was also chosen (owner): from the mistake to a secure result, not the
whole endgame (too long for a 10-minute session), and one graded try with ungraded replays, not
"play until you succeed".

## D1 — Expected result of a position (`services/endgame_outcome.py`, pure)

`expected(cp_user) -> "win" | "draw" | "loss" | None`, from the user's side:
- win when cp ≥ `ENDGAME_WIN_CP` (300), loss when cp ≤ −300 (mate scores count as ±10000),
- draw when |cp| ≤ `ENDGAME_DRAW_CP` (100),
- `None` (unclear) in between: the gap. Detection carries the last known result through it (D3);
a run never fails in it (D9).

When the position has ≤ 7 pieces, the tablebase category wins over the engine: `win`,
`cursed-win` → draw (the 50-move rule decides it), `draw`, `blessed-loss` → draw, `loss`;
`maybe-win` / `maybe-loss` → `None` (the gap: the 50-move counter makes it uncertain), `unknown` →
fall back to the engine. Results are ranked loss < draw < win. *(Builder's call: the cp
thresholds; the tablebase mapping is fixed. Mapping of the `maybe-*` / `unknown` categories:
planner's call, 2026-12-05.)*

`ENDGAME_WIN_CP`, `ENDGAME_DRAW_CP` are settings (also in `docker-compose.yml`).

## D2 — How the game ended (F1)

- `AnalyzedGame.termination` (String(20), nullable): Lichess's `status` (`mate`, `resign`,
  `outoftime`, `draw`, `stalemate`, `timeout`, …). `LichessGame.end_status` is already parsed;
  the analysis path stores it on new games.
- Older games: the move backfill at the tail of each sync (`backfill_service`) already exports
  games by ID, but only picks games with `positions IS NULL`. Its query widens to
  `positions IS NULL OR termination IS NULL`; for a fetched game that already has positions,
  only `termination` is written (positions are never overwritten). A game Lichess no longer has
  gets `"unknown"`.
- Clock-like endings: `outoftime` and `timeout` (a player left; the other claimed the win) are
  both "not an endgame lesson" (R2.3). *(Planner's call: `timeout` treated like `outoftime`.)*
- Migration: one `ADD COLUMN` in `db.create_tables()`, the existing pattern.

## D3 — Detecting a missed endgame (F1, `services/endgame_service.py`)

Runs per game inside the tactics backfill job (`tactics_backfill`), because it already fills
missing evals and holds engines. Each game is checked once per `ENDGAME_DETECTOR_VERSION` (new
column `AnalyzedGame.endgames_version`, like `tactics_version`). **Both** the job's game query and
`_process_one`'s early return change: today they only look at `tactics_version`, and every
existing game is already at the current tactics version, so as is no old game would ever be
checked. A game is picked when its tactics version *or* its endgames version is behind; the
tactics step runs only if the tactics version is behind, the endgame step only if the endgames
version is behind (and the eval fill runs before either). A game with `termination` still NULL
is skipped by the endgame step (version left as is) and checked on a later run. New games are
reached the same way: the job runs after each sync.

For one game:
1. Replay `positions`. Find the first ply where `game_phase()` is "endgame". None → done.
2. The window starts at the user's last move before that ply (R2.2) and runs to the game's end.
3. **Screen first** with the stored (depth-12) evals: if no position in the window has a
   stored expected result ranked above the game's actual result (from `result` and
   `user_color`), or `termination` is `outoftime` / `timeout`, there is no item; stop without
   further engine work. *(Planner's call: keeps the one-time pass over old games to the few that
   can qualify.)*
4. Otherwise, for every position in the window, get the expected result (D1): re-evaluate with
   the engine at `ENDGAME_DEPTH` (20; depth 12 is too shallow for endgames) and ask the
   tablebase (D5) when ≤ 7 pieces. Carry the last known result through gap positions (`None`).
5. The **target** is the best known result reached at a position before a user move in the
   window, the first time it is reached; call that user move M0. The mistake is the **first user
   move from M0 on after which the position is no longer in the target class** (gap or lower),
   provided the carried result later settles *lower* than the target without coming back to it,
   and the game's actual result ranks lower than the target. If the result comes back to the
   target, look for the next such move. No qualifying move → no item. *(Planner's call: a slow
   slide +4 → +2 → 0 is caught at its first step, which is how won endgames are usually let go.)*
6. Write one `Endgame` row (D4). At most one per game (unique on `game_id`).

Item fields come from that move: start FEN (position before it, user to move), the target
(`expected(before)`: "win" → card type "convert", "draw" → "hold"), the played move, the better
move (tablebase best, else engine best), the engine/tablebase line after the better move (up to
10 plies), evals before/after, and the ending type (D6).

Re-running with a new detector version replaces the game's row in place (keep the id, so cards
and logs survive), or deletes it if the game no longer qualifies.

## D4 — Data model

`Endgame` (`endgames`):

| column | |
|---|---|
| `id`, `user_id` (index), `game_id` (unique, FK) | |
| `ply` | the user's mistake, 1-based like `Tactic.ply` |
| `fen_start` | position before the mistake, user to move |
| `target` | "win" \| "draw" |
| `actual` | "draw" \| "loss": the game's result for the user |
| `played_uci`, `played_san`, `best_uci`, `best_san` | |
| `line` | JSON list of UCIs after `best_uci` |
| `eval_before_cp`, `eval_after_cp` | user's side, clamped like tactics; null when only the tablebase spoke |
| `tb_before`, `tb_after` | tablebase category or null |
| `ending_type` | D6 key |
| `explanation` | JSON `{what_went_wrong, the_idea}`, null until written |
| `explanation_model`, `explanation_version` | |
| `detector_version`, `created_at` | |

F2 adds `ReviewCard.endgame_id` (nullable FK, `ADD COLUMN`), `CARD_SOURCE_COLUMNS["endgame"] =
"endgame_id"`, a unique index on (`endgame_id`, `card_type`, `step`), and
`User.goal_endgames` (default 3, 1–100).

## D5 — Tablebase client (`services/tablebase.py`)

`GET https://tablebase.lichess.ovh/standard?fen=<fen>`, no token, the same Blundr `User-Agent` as
`lichess_client`. One request at a time across the app, 60 s back-off after a 429, a few seconds'
timeout. Responses are cached forever in `tablebase_cache` (key: FEN without the move counters).
`probe(fen) -> TbResult | None` returns the category and the moves sorted best first; `None`
means "unavailable" and callers fall back to the engine (never raises). Only called for ≤ 7
pieces, no castling rights.

## D6 — Ending type (`endgame_outcome.ending_type(board)`, pure)

From the non-king, non-pawn pieces of both sides together: none → `pawn`; only rooks → `rook`;
only bishops/knights → `minor`; only queens → `queen`; rooks plus minors only → `rook_minor`;
anything else → `other`. Labels: "King and pawn", "Rook", "Minor piece", "Queen", "Rook and
minor", "Mixed".

## D7 — Explanations (F1)

A second job in the existing explanation worker (`explanation_service.run_explanation_cycle`),
same `ClaudeClient` adapter, same Batches API, same model setting: each cycle also batches
`Endgame` rows whose `explanation` is null or older than `ENDGAME_PROMPT_VERSION`. The prompt
gets the start FEN, the ending type, the played move and what it changed (evals/tablebase before
and after), the better move and its line, and the game's actual result. It asks for two short
parts (≤ 50 words each) as JSON: `what_went_wrong` (what the played move gave away) and
`the_idea` (the principle behind the better move: opposition, cutting the king off, the
right rook placement, …). Engine numbers may ground it but aren't quoted to the player. No
explanation is shown until it exists; a refusal or parse failure stores nothing and retries next
cycle (as openings). Tests use the fake client; never the API.

## D8 — Conversion stats (F1)

`GET /stats/endgames` (`routes/stats.py`, computed in `endgame_service.conversion_by_month()`):
for each of the last 12 months (`progress_service.last_months`, user timezone), over games with a
reached endgame whose expected result at the first endgame position (stored eval at analysis
depth, tablebase not called; cheap) was win or draw:
`{month, win_games, won, draw_games, held, clock_losses}`. A rate with fewer than 2 games is
null, as `tactic-themes` does. Plus `GET /endgames` (`routes/endgames.py`): the user's items,
newest first, `{id, played_at, ending_type, target, actual, explained: bool}`.

`/endgames` page (`pages/EndgamesPage.tsx`, replacing `ComingSoonPage` for that route): a
`ComboChart` of the two monthly rates, clock losses as a note under it, then the items grouped by
ending type. F1 has no Play button.

## D9 — The run (F2)

`POST /endgames/{id}/move` `{moves: [uci, ...]}`: every move since `fen_start`, the player's last
included. The server keeps no run state.
1. Replay from `fen_start`; an illegal move → 400.
2. Expected result after the player's last move (D1: tablebase if ≤ 7 pieces, else one play
   engine search at `ENDGAME_PLAY_DEPTH` (18) capped at `ENDGAME_PLAY_MS` (1500), the same search
   that picks the reply). The run **fails only when it lands in a definite worse class**: draw
   or loss for a "convert" card, loss for "hold". The gap never fails a run, so a quicker search
   reading +310 as +280 can't fail a correct move. → `{status: "failed", slipped: {ply,
   played_uci, better_uci}}`, where `better_uci` is the tablebase/engine best in the position
   before it.
3. Game over with the target or better → `{status: "secured"}`. After `ENDGAME_SECURE_MOVES` (10)
   player moves without failing, the run ends: a convert card is secured if still in the win
   class and failed in the gap (owner, 2026-12-05: still winning but not clearly is a fail),
   with `slipped: null` (no single move lost it); a hold card is secured unless lost (owner,
   2026-12-05: the gap never fails a hold, at the limit too). A player move that is the best one
   at its position (tablebase first, else one more search; EngineBusy → 503) never fails the
   run (2026-12-06: a slide through the band can read past the failing class on a best move);
   the run plays on, and a definite worse class at the limit then fails with `slipped: null`.
4. Otherwise the opponent's reply: the tablebase's first move (≤ 7 pieces: best for the defender
   is what it lists first from the side to move), else the play engine's best from the same
   search. → `{status: "playing", reply_uci}`. If the reply ends the game, that's judged the same
   way (a mate against the player is a fail).

**Play engine** (`services/play_engine.py`): one Stockfish process started lazily, an asyncio lock
so one search runs at a time, restarted if it dies. A caller waiting over 5 s gets 503 "engine
busy" and the board says "try again". Not shared with analysis or `engine_lines`.

Known limit: "kept the target for 10 moves" can be met by shuffling in a won position. Accepted
for v1; the tablebase's distance-to-zero could tighten it later.

## D10 — Grading, replays, explanation, ring (F2)

- Cards: one per `Endgame`, created by the detector from F2 on, and once for existing rows at
  startup (`db._backfill_endgame_cards`, idempotent). `kind="endgame"`, `card_type` "convert" or
  "hold", `step` 0, via `new_review_card()`. Served through `_served_filter` like other kinds;
  `/reviews/due?kind=endgame` gives the queue.
- **Duplicates with Tactics are skipped** (R6.1): no card is made when a `Tactic` exists with the
  same `game_id`, the same `ply`, `outcome` in ("missed", "allowed") and a non-empty `themes`
  list (both use the user's move, 1-based; `themes` is JSON text, `"[]"` = no theme). Checked when the card would be created, in the detector and in
  `_backfill_endgame_cards`; the tactics step runs before the endgame step for a game, so its
  tactics already exist. A card already made is never deleted by a later tactic. `GET /endgames`
  adds `in_tactics: bool` per item, and the list on `/endgames` shows "Trained in Tactics" for
  those.
- Scheduling is FSRS (specs/features/fsrs), untouched: the graded run calls
  `srs_service.apply_answer(card, correct)` through `POST /reviews/{id}` like every other kind;
  a new card's FSRS columns stay NULL until its first answer. Replays never call it.
- `GET /reviews/endgame` (`routes/reviews.py`): the most urgent due endgame card with its payload
  `{card_id, endgame_id, fen_start, target, player_color, played_at, opponent}`; type and
  explanation are **not** in it (shown after solving).
- `GET /endgames/{id}/reveal`: `{ending_type, explanation, played_san, best_san, line}`, called
  by the board after the graded run.
- The board (`components/EndgamePlayer.tsx`, `utils/clickToMove.ts` and `utils/promotion.ts` like
  every board) plays a run. The first finished run posts `POST /reviews/{card_id}`
  `{correct: status == "secured"}` and `postTrainingRun({area: "endgames", ref: "endgame:<id>"})`,
  then shows the result, the type, the slip (if failed: played move in red, better move in
  green on the slip position), and the explanation. "Play again" resets the board to `fen_start`
  and plays without posting or showing the explanation; "Next" loads the next due card.
- Rings: `"endgames"` joins `RING_AREAS`; `User.goal_endgames` in Settings; `Rings.tsx` draws a
  third ring with a new `--ring-endgames` colour.
- `/endgames` gets a "Train" section above the stats with the due count and the board.

## Settings

`ENDGAME_WIN_CP` 300, `ENDGAME_DRAW_CP` 100, `ENDGAME_DEPTH` 20, `ENDGAME_SECURE_MOVES` 10,
`ENDGAME_PLAY_DEPTH` 18, `ENDGAME_PLAY_MS` 1500, `TABLEBASE_URL` `https://tablebase.lichess.ovh`. Each also goes in
`docker-compose.yml`'s backend `environment:` block.

## Left to the builder

Exact thresholds if the test fixtures show 300/100 misjudge real endgames; the clamp values;
component layout within the existing `BoardWithPanel`; the chart's colours from the existing
palette.
