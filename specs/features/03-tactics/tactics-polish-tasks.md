# Tactics polish: tasks

Spec: `specs/features/03-tactics/tactics-polish.md` (read it first). Three independent parts;
do them in this order, one commit each. Run the test files you touch while iterating
(`uv run pytest tests/<file>`, `cd frontend && npm test -- <file>`), the full suite
(`make test`, `make lint`, `cd frontend && npm run build && npm test`) before the PR.

**Schema change (task E1): back up the production DB before deploy** (CLAUDE.md, Notes).

## S1: spacing in `GET /reviews/tactic` (backend)

Files: `app/routes/reviews.py` (`next_tactic`), `tests/test_tactics_review.py` (or whichever
test file already covers `/reviews/tactic`: `grep -rln "reviews/tactic" tests`).

- Add `after: int | None = Query(None)`. Load the `after` tactic (ignore it if it isn't the
  user's or doesn't exist).
- Inside the existing `bad` retry loop: `candidates = await _due_card_list(db, user, 20,
  ["tactic"], extra_new, bad)`; keep those with a tactic; pick the first not close to `after`
  (close: same tactic id, or same `game_id` and `abs(ply - after.ply) <= 2`), else the first.
- Tests: (a) two due tactics from the same game at plies 20 and 21 plus one from another game,
  all due; with `after` = the ply-20 one, the other game's tactic is served; (b) only close
  tactics due → the first is served; (c) without `after` behaviour is unchanged; (d) `after`
  naming another user's tactic is ignored.

## S2: client passes `after`

Files: `frontend/src/services/api.ts` (`getTacticPractice(extraNew = 0, after?: number)` builds
the query with `URLSearchParams`), `frontend/src/components/TacticsPractice.tsx` (keep the last
shown `tactic_id` in a ref; pass it on `next` and `reviewMore`). Test in a new or existing
vitest file: mock `getTacticPractice`, click Next, assert it was called with the previous id.

## S3: Woodpecker cycle order respaced (added by the owner, 2026-12-05)

Files: `app/services/tactic_payload.py` (`moment()`, `same_moment()`: the one closeness rule,
also used by S1), `app/services/woodpecker_service.py` (`cycle_order(..., moments)`, pure
`respace(order, moments)`, `_moments()` loads each item's tactic id, game id and ply in
`next_item`), `tests/test_woodpecker_pure.py`.

- Algorithm per the spec's "Woodpecker (S3)"; deterministic for the same (set, cycle).
- Tests: (a) two close pairs, many sets and cycles: no close neighbours; (b) only close items:
  every item once; (c) same inputs, same order; (d) existing Woodpecker tests pass unchanged.

## H1: history days (backend)

Files: `app/models/schemas.py` (`TacticHistoryDay {date: str, right: int, wrong: int}`,
`TacticHistory.days: list[TacticHistoryDay] = []`), `app/services/tactic_payload.py`
(`tactic_history`: group the logs by `local_date(at, user.timezone)`, oldest first, last 20;
right = grade in `RIGHT_GRADES`). Test: three answers on two days → two entries with the right
counts; a user in a timezone where an answer crosses midnight lands on the local date.

## H2: `TacticHistoryStrip` (frontend)

Files: `frontend/src/types.ts` (types), new `frontend/src/components/TacticHistoryStrip.tsx`
(+ `.test.tsx`), `frontend/src/components/TacticLinePlayer.tsx`, `frontend/src/index.css` (or
wherever `.tactic-history` is styled).

- Props: `history: TacticHistory`, `today: 'right' | 'wrong'`, `graded: {right: number,
  answers: number}` (this run), `nextDue: string | null` (ISO).
- In `TacticLinePlayer` (review mode only): collect the `answerCard` responses' `due_at`
  (`save()` currently ignores the response; keep the latest) and this run's graded right/answers;
  render the strip in place of `historyLine(t.history)`.
- Rendering per the spec's "H: review history strip"; `nextDue` wording: under 1 hour "back in
  N minutes", under 1 day "back later today", 1 day "back tomorrow", else "back in N days".
- Tests: dots and colours from `days`; today's dot outlined and coloured by `today`; "9 of 12
  right" sums past and this run; first time text; no "back in" when `nextDue` is null.
- Remove `historyLine` if nothing else uses it; update `TacticLinePlayer.test.tsx`.

## E1: columns and payload

Files: `app/models/db_models.py` (`Tactic`: `ai_best_move`, `ai_your_move` Text,
`ai_model` String(50), `ai_version`, `ai_detector_version` Integer, all nullable),
`app/db.py` (`ADD COLUMN` checks, same pattern as the other added columns),
`app/models/schemas.py` (`TacticAiExplanation {best_move, your_move}`,
`TacticPractice.ai_explanation: TacticAiExplanation | None = None`),
`app/services/tactic_payload.py` (set it when both texts are present and
`ai_detector_version == detector_version`), `tests/test_migrations.py` (the columns are added to
an existing `tactics` table). Test the payload: shown when versions match, `None` when the
detector version moved or a text is NULL.

## E2: `services/tactic_explanations.py` and the worker

Model it on `app/services/endgame_explanations.py` (same structure, functions, retry and refusal
handling, `ExplanationBatch(kind="tactic", prompt_version=...)`). Files: new
`app/services/tactic_explanations.py`, `app/services/explanation_service.py`
(`explanation_worker`: add `("Tactic explanation", lambda: run_tactic_cycle(claude))`), new
`tests/test_tactic_explanations.py` (copy the fake-Claude setup from the endgame explanation
tests: `grep -rln run_endgame_cycle tests`).

- `TACTIC_PROMPT_VERSION = 1`, `KIND = "tactic"`, `MAX_PER_BATCH = 500`, `REFUSED = "refused"`.
- `custom_id(t) = f"tc-{t.id}-{t.detector_version}"`.
- `_pending(db)`: per the spec ("Which rows are pending"), oldest id first, limit
  `MAX_PER_BATCH`.
- `build_tactic_params(t, game, model)`: the prompt input and output schema from the spec;
  line plies come from `json.loads(t.line)["plies"]` (`uci`/`san`), replayed from `fen_before`
  (`missed`) or from after `played_uci` (`allowed`) as numbered SAN; theme labels from
  `app/services/tactic_themes.py` (use the same labels the frontend shows: check
  `frontend/src/utils/tacticThemes.ts`; a plain key → words fallback is fine).
- Storing a result: only when the row still exists and its `detector_version` matches the id;
  set both texts, `ai_model`, `ai_version`, `ai_detector_version`. Refused twice: texts NULL,
  `ai_model = "refused"`, versions set.
- Tests (fake client, never the API): pending selection (missed/allowed only, `found` never;
  older prompt version and moved detector version are pending; refused at current versions is
  not); a batch round trip stores both parts; a result for a changed detector version is dropped;
  refusal then retry then marker; params contain the played move, the line and no `eval` numbers
  in the system prompt's rules (check the system prompt says not to quote them).

## E3: display

Files: `frontend/src/types.ts`, `frontend/src/components/TacticLinePlayer.tsx`,
`frontend/src/components/TacticLinePlayer.test.tsx`, CSS.

- With `t.ai_explanation`: replace the `tactic-explanation` paragraph with two labelled parts
  (labels per spec: `spot` → "Their winning move", else "The best move"; second always "Your
  move in the game"). Without it, keep today's paragraph exactly.
- Both modes (review and drill). Never before `phase === 'done'`.
- Tests: parts shown after the last move, not before; fallback text when absent; `spot` label.

## Wrap-up

- CLAUDE.md: a line under Tactics for `tactic_explanations.py` (third batch kind) and the
  `after` parameter; project log entry (schema change, back up before deploy; first deploy
  explains up to 500 tactics per cycle; Woodpecker's cycle order is respaced too).
- PR against `main` with auto-merge on (CLAUDE.md, Notes).
