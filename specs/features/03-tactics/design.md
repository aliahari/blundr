# Phase 3 — Tactics: Design (F1, tactics trainer)

Requirements: [requirements.md](requirements.md)

## Where things stand

- `analysis_service.analyze_game()` evaluates every position once at depth 12 and stores, per ply,
  `{san, uci, eval_cp, best_uci}` in `AnalyzedGame.positions` (`eval_cp` from the user's side, mate
  = ±`MATE_SCORE` 10000). Games analysed before Phase 1 have `positions` from the backfill with
  every `eval_cp`/`best_uci` null.
- `Blunder` rows (user moves with a 25+ win-% drop) hold `fen_before`, played/best move, a 4-ply
  `refutation_line` and `best_line`. Each has an "avoid" card and, if `refutation_uci` is set, a
  "punish" card (`ReviewCard.kind = "blunder"`, step 0). Grading accepts exactly one move.
- `ReviewCard` is generic: `kind`, one source column per kind (`CARD_SOURCE_COLUMNS`), `step`.
  `ReviewLog` points at `card_id`, so re-pointing a card keeps its history.
- Line practice (`GET /reviews/line`, `OpeningPractice.tsx`) already plays a line from the start,
  auto-plays the other side and grades only due steps.
- The blunder-rate chart (`/stats/blunder-rate`) reads `Blunder` rows.

## Approaches (picked: A)

- **A. Stored data → deeper check → own rules.** Candidates come free from `positions`; only
  candidates get a deeper engine look; python-chess rules name the theme. Engine cost is a few
  positions per game; rules are work to write but free, deterministic and testable. **Picked by
  the owner 2026-11-30.**
- B. Multi-line deep scan of every position. Most thorough, 10–20× engine time, days of backfill;
  little gain since depth 12 matched depth 20 when the blunder rule was tuned.
- C. Claude names themes. Quick, but paid per position, non-deterministic and can mislabel
  confidently, which breaks "honest analysis". At most a later helper for "no clear theme".

---

## D1 — Data model

New table `tactics` (one row per tactical moment on a user move), new card kind `"tactic"`:

| column | |
|---|---|
| `id`, `user_id`, `game_id`, `ply` | `ply` = the user's move (1-based, like `Blunder.ply`) |
| `outcome` | `"missed"` \| `"allowed"` \| `"found"` |
| `fen_before` | position the user faced |
| `played_uci/san`, `best_uci/san` | |
| `eval_best_cp`, `eval_played_cp` | user's side, clamped ±1000 (mate kept as ±10000) |
| `line` | JSON: the solution line, see D3 — whose tactic it is, the plies, accepted moves per step |
| `avoid_moves` | JSON list of UCIs accepted for the "avoid" card (allowed only) |
| `themes` | JSON list of theme keys, `[]` = no clear theme |
| `explanation` | the one-line text (R2.4) |
| `blunder_id` | nullable: the `Blunder` this replaced (migration and de-dupe) |
| `detector_version` | int, so a later rule change can re-tag |

Unique on `(game_id, ply, outcome)`. One user move can have both a missed and an allowed row
(you ignored your fork *and* hung a rook).

`ReviewCard.tactic_id` (new nullable FK, ADD COLUMN migration + unique index
`ux_review_cards_tactic` on `(tactic_id, card_type, step)`), `CARD_SOURCE_COLUMNS["tactic"] =
"tactic_id"`. Card types: `"find"` (missed), `"spot"` + `"avoid"` (allowed). `step` = index of the
trainee's move in `line` (0, 1, 2…); avoid is always step 0. `found` rows get no cards.

`Blunder` stays: the analysis loop keeps writing it (the blunder-rate chart, R5.3), but new
`Blunder` rows no longer get cards.

## D2 — Candidates from stored data

`services/tactics_service.py`, pure `find_candidates(positions, user_color) -> list[Candidate]`.
With `E(i)` = clamped eval after ply i (user's side; `E(0)` = `initial_eval_cp`), for each user
move at ply `p`:

- **gap** = `E(p-1) − E(p)` — what the played move cost vs best play. `gap ≥ 200` → candidate
  for *missed* and/or *allowed* (D3 decides which, or neither).
- **opportunity** = `E(p-1) − E(p-2)` (the opponent's last move handed the user ≥ 200) → if the
  user played `best_uci` (`gap < 50`), candidate for *found*.
- Skip when `E(p-1) ≤ −300` (still clearly lost after best play).
- A miss of the same tactic on consecutive user moves (each with `gap ≥ 200` and the same
  `best_uci` target square) keeps only the first.

## D3 — Deeper check (engine)

For each candidate, `services/tactics_engine.py` runs Stockfish at depth 18 (setting
`TACTICS_DEPTH`) with `multipv=3`:

1. **Tactic line.** From `fen_before` with the best move (missed/found), or from the position after
   the played move (allowed, the opponent to move), follow the PV until the material settles: no
   capture, check or promotion in the last ply and no piece en prise, at most 12 plies
   (`TACTICS_MAX_PLIES`). The **winner** is the side whose tactic it is.
2. **Is it a tactic?** Material (pawn 1, minor 3, rook 5, queen 9) at the end of the line minus at
   the start ≥ 1 for the winner (2026-12-03, was ≥ 2: the candidate's ≥ 2-pawn eval gap already
   says it matters, and a pawn fork answered by taking the pawn nets a piece for two pawns, +1),
   or the line ends in mate. Otherwise the candidate has no tactic
   in that direction. A gap with no tactic in either direction is kept as `missed`/`allowed` with
   `themes = []` only if `gap ≥ 300` (a real drop worth training as "no clear theme"); below that
   it is dropped.
3. **Accepted moves per winner step** (R3.3): of the `multipv=3` moves at that step, those within
   100 cp of the best, or still mating when the best mates. If all 3 qualify, re-run with
   `multipv=5`; if 5 qualify the step isn't forcing — the line is cut before it (a line with no
   steps left is dropped).
4. **Avoid moves** (allowed only): `multipv=5` at `fen_before`, moves within 100 cp of best.

`line` JSON: `{"winner": "user"|"opponent", "plies": [{"uci","san","accepted":[uci…]|null}]}` —
`accepted` set on the winner's plies, null on the loser's (auto-played).

Cost: about 1 + (winner plies) searches per candidate; typically 3–6 per game.

## D4 — Theme rules

`services/tactic_themes.py`, pure: `tag(board_before, line) -> list[(theme, explanation)]`. One
function per theme reading the line with python-chess (attacks, pins, `is_attacked_by`,
`attackers`, piece values). Written from the theme definitions, not from `lichess-puzzler`'s code.

- **hanging piece** — the first winner move captures a piece that was undefended or defended
  less than attacked, worth more than the capturer gives up, and no other theme applies.
- **fork** — a winner move after which one piece attacks two+ enemy pieces worth ≥ minor (or the
  king), and the line later wins one of them.
- **pin / skewer** — a winner move creates a line attack through a piece to a more (pin) or less
  (skewer) valuable one behind it, and the line exploits it.
- **discovered attack / double check**, **back-rank mate**, **mate** (≤ 5 winner moves),
  **promotion**, **trapped piece**, **removing the defender** — same pattern, each with its own
  definition written in the function's docstring.
- **deflection, attraction, clearance, interference, intermezzo, x-ray attack, quiet move**
  (added 2026-11-30) — likewise, each defined in its docstring from the motif's meaning. These
  are the hardest to tag precisely; any that miss the gate stay in `DISABLED_THEMES`.

**Precision gate (R2.2).** `tests/fixtures/lichess_puzzles_sample.csv`: ~3,000 puzzles from the
CC0 Lichess puzzle DB, stratified by theme, committed (with source and licence noted in the file
header). `tests/test_tactic_themes.py` runs every rule on them and asserts per-theme precision ≥
0.90 against Lichess's labels. A theme below that is listed in `DISABLED_THEMES` and never
returned. (Recall is reported, not asserted.)

The explanation is built by the rule that fired ("Nf7 forks the king and the queen"); several
themes → the first in list order. No theme → "Best was Nf7, winning a rook" / "…mating in 3".

## D5 — When it runs

- **New games:** at the end of `analyze_game`'s per-game persist, `tactics_service` runs D2–D4 for
  that game and writes `tactics` + cards, in the same worker (it already holds an engine).
- **Existing games:** a per-user background job (`tactics_backfill`, like `backfill_service`),
  started after each sync, resumable: a game is done when `AnalyzedGame.tactics_version`
  (new nullable int column) equals `DETECTOR_VERSION`. Games whose `positions` have null evals are
  re-analysed first with the normal `analyze_game` path (positions + evals only; their `Blunder`
  rows are left as they are).
  Games with no `positions` at all (Lichess no longer has them) can't be checked, but their
  blunder cards still move (R5): each blunder with cards becomes the no-theme fallback tactic
  (D6), without an engine, and the game is marked checked; the move backfill clears the mark
  when it fills a game's moves. A skipped sync (last sync < 24 h ago) starts the job too.
- Bumping `DETECTOR_VERSION` re-tags: rows are updated in place (themes, explanation, line),
  never deleted while they have cards with reviews.

## D6 — Migration of blunder cards (R5)

Runs in the backfill job once a game has been processed (not in `create_tables()`, it needs the
engine). For each `Blunder` with cards:

- Match the `tactics` row on `(game_id, ply)`. If none exists (the new rules found nothing), create
  one from the `Blunder` (`outcome="allowed"`, `themes=[]`, line from `refutation_line`) so no card
  is lost.
- **avoid** card → re-pointed in place: `kind="tactic"`, `tactic_id`, `blunder_id=NULL`,
  `card_type` = `"find"` if the row is *missed* else `"avoid"`, step 0. SM-2 fields and `ReviewLog`
  untouched.
- **punish** card → `"spot"` step 0 if the row is *allowed*; if *missed*, left as `kind="blunder"`
  (no longer served, R5.2).
- `kind="blunder"` cards are no longer served by `/reviews/*` once this ships.

Covered by `tests/test_migrations.py`-style tests on a database with the old shape.

## D7 — API and UI

- `GET /reviews/tactic` (its own endpoint; `LinePractice` is opening-shaped): the tactic holding
  the most urgent due card, as a line — start FEN, the trainee's colour, plies, which steps are
  due, accepted moves. `POST /reviews/{card_id}` unchanged for grading.
- `GET /tactics/themes`: per theme `{theme, missed, allowed, found, miss_rate}`, only themes with
  ≥ 3 moments (R4.2), plus a "no clear theme" count.
- Queue limits: a tactic is one item for `max_new_per_day` (existing grouping by `(kind, id)`).
- Frontend: Learn tab "Blunders" → "Tactics". The panel reuses the line-practice flow
  (`OpeningPractice` pattern, panel on the right): the board starts at `fen_before` (for spot: the
  position after the user's move, opponent's colour); after the last step, show the theme chip and
  the explanation, then the game context ("Your game vs X, move 23"). Weak-themes list on top of
  the tab. `ReviewPanel.tsx`'s blunder flow is removed once nothing serves `kind="blunder"`.

## Calls made by Claude (for the owner to check)

- 2-pawn bar, ±10 clamp, "still lost" floor −3, 100 cp acceptance window, depth 18, ≤ 12 plies.
- "No clear theme" kept only for drops ≥ 3 pawns, so small positional slips aren't drilled.
- The theme is shown after solving, not before.
- The blunder-rate chart stays as is; a theme miss-rate chart over time waits for data (F2).
- `found` moments are stored for the rate but never become cards.

## Left to the builder

Exact rule internals per theme, the puzzle-sample selection script, how the line endpoint's payload
is shared with the opening one, and performance tuning of the backfill (concurrency follows
`ANALYSIS_CONCURRENCY`).
