# Teach first: tasks

Spec: `specs/features/03-tactics/teach-first.md` (read it first). Do the tasks in this order,
one commit each. Run the test files you touch while iterating (`uv run pytest tests/<file>`,
`cd frontend && npm test -- <file>`), the full suite (`make test`, `make lint`,
`cd frontend && npm run build && npm test`) before the PR.

**Schema change (task B1, `tactics.taught_at`): back up the production DB before deploy**
(CLAUDE.md, Notes).

## B1: `taught_at`, the teach payload

Files: `app/models/db_models.py` (`Tactic.taught_at: DateTime, nullable`), `app/db.py`
(`ADD COLUMN` check, same pattern as the other added columns), `app/models/schemas.py`
(`TacticTeachMove {uci, san}`, `TacticTeach` per the spec's table,
`TacticPractice.teach: TacticTeach | None = None`, `TacticPractice.played_uci: str`),
`app/services/tactic_payload.py` (`teach_payload(tactic) -> TacticTeach`; `tactic_payload` sets
`played_uci`), `app/routes/reviews.py` (`next_tactic`: when every served card of the picked
tactic has `last_reviewed_at` NULL, set `payload.teach`), `tests/test_migrations.py`.

- `teach_payload`: `missed` → `better` = `best_uci`/`best_san`, `line` = the line's plies from
  `fen_before`; `allowed` → `better` = `best_uci`/`best_san` (the safer move), `line` = the game
  move then the line's plies (they start after `played_uci`). SAN as stored; check each move is
  legal while replaying (raise like `tactic_moves` does, so the route's `bad` skipping covers it).
- Tests (whichever file covers `/reviews/tactic`: `grep -rln "reviews/tactic" tests`): a fresh
  missed tactic is served with `teach` (outcome, fen = `fen_before`, played, better, line); an
  allowed one's `line` starts with the game move; a tactic with one answered card has `teach`
  None; `played_uci` is always set; Woodpecker's payload has `teach` None.

## B2: `POST /reviews/tactic/{tactic_id}/taught` and the quota

Files: `app/routes/reviews.py` (new route; `_items_started_today`), tests as B1.

- Route per the spec ("T1", the endpoint): 404 for another user's or a missing tactic; sets
  `taught_at` once; introduces every served card of the tactic with `last_reviewed_at` NULL
  (`last_reviewed_at = now`, `due_at` = tomorrow's UTC midnight); writes no `ReviewLog`;
  returns `{"due_at": iso}`. A second call changes nothing.
- `_items_started_today`: add the tactics with `date(taught_at) == today` (as `("tactic", id)`
  items, de-duplicated against the `ReviewLog` count), and leave out of the `ReviewLog` count the
  cards whose tactic has `taught_at` set.
- Tests: after `taught`, `/reviews/tactic` doesn't serve that tactic today, and it's due tomorrow
  (move the clock or set `due_at` back); `max_new_per_day = 1`: teach one, the next call serves
  no new tactic; the next day, answering the taught tactic's first card does not use the day's
  new slot (another fresh tactic is still served); calling `taught` twice keeps the first
  `taught_at`; no `ReviewLog` row is written.

## F1: teaching card (frontend)

Files: `frontend/src/types.ts`, `frontend/src/services/api.ts` (`markTaught(tacticId)`), new
`frontend/src/components/TacticTeachCard.tsx` (+ `.test.tsx`), `frontend/src/components/
TacticsPractice.tsx` (render `TacticTeachCard` when `t.teach` is set, else `TacticLinePlayer`;
"Got it" → `markTaught`, then the same next-load as Next, passing `after`), CSS.

- Per the spec ("T1", Display): board at `teach.fen`, not movable, red arrow for the game move,
  green for the better one; ◀ ▶ buttons and arrow keys step through `teach.line`; heading by
  outcome; the two explanation parts in the spec's order and labels, or the fallback text (reuse
  `gameNote` and `asSentence` from `TacticLinePlayer`: export them); theme chips per T3; game
  link. Board squares go through `squareStyles` and arrows through the board's arrow prop
  (CLAUDE.md, Frontend: no `customSquareStyles`).
- No `postTrainingRun`, no `answerCard`.
- Tests: heading and labels by outcome; fallback text without `ai_explanation`; ▶ steps the line,
  ◀ goes back to the start; "Got it" calls `markTaught` once and then the next load; a failed
  post shows an error and keeps the card; no training run posted.

## F2: quiz changes and theme chip

Files: `frontend/src/components/TacticLinePlayer.tsx` (+ its test), CSS.

- Extract the explanation block (two parts or fallback) into a small component used by both
  the teaching card and the player.
- Review mode only: on the first asked move of a `find` or `avoid` card, a move equal to
  `t.played_uci` → in the `wrong` phase show "That's the move you played in the game." and the
  explanation block above today's text. Other wrong moves: a "Why?" button that toggles the
  block. After solving: the block behind "Why?", open when it was shown during this run.
  Drill mode (Woodpecker) unchanged.
- T3: chips on `spot` / `avoid` cards labelled "Their tactic: <label>".
- Tests: playing the game move on a find card shows the game-move line and the explanation;
  another wrong move shows only "Why?", which opens it; after a clean solve the explanation is
  hidden until "Why?"; spot card: no game-move text; avoid chips prefixed, find chips not; drill
  mode shows neither.

## Wrap-up

- CLAUDE.md: under Tactics, a line for the teaching card (`teach` payload, `/taught`,
  `taught_at` counted as the item's start); project log entry (schema change, back up before
  deploy; never-answered tactics are taught first, within the daily new limit).
- PR against `main` with auto-merge on (CLAUDE.md, Notes).
