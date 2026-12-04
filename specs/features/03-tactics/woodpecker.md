# Phase 3 F3 — Woodpecker drills

Roadmap: [Phase 3](../../roadmap.md#phase-3--tactics) · Requirements: [requirements.md](requirements.md#f3--woodpecker-drills)
· Tasks: [woodpecker-tasks.md](woodpecker-tasks.md) · Planned 2026-12-04 with the owner.

## Why

The SM-2 queue brings a tactic back when it's about to be forgotten. Woodpecker trains something
else: **speed and intuition**. You take a fixed set of positions from your own games, solve them
all, then solve the same set again, faster each cycle, until the right move comes without
thinking. Blundr times every position and every cycle and shows the set getting faster.

Sets are never chosen by theme (owner, 2026-12-04): a real game gives no clue, so a set mixes
themes and a position's theme is named only after solving, as in the trainer.

## Decisions

Owner's decisions (2026-12-04), each with the option picked:

1. **Set size: 25, 50 or 100 positions, default 50.** The source (a month, or your most recent
   tactics) picks the positions, and the size caps the set. With fewer than 10 positions
   available, no set is made ("sync more games first"). For scale: the owner's 61 games
   (Nov 20 – Dec 1) gave 106 positions.
2. **Target time: solving time, soft target of half the previous cycle.** The clock runs only
   while a position is on the board, so pauses between sessions don't count. From cycle 2, the
   drill shows "Cycle 1: 48 min. Aim for under 24." Missing it changes nothing. Times are also
   shown per position.
3. **A set is done** when one cycle has **≥ 90% of positions right first time** and an **average
   under 10 s per position** (solving time). You can also stop a set at any time. A stopped or
   done set keeps its history.
4. **Attempts never touch SM-2.** Every attempt goes in its own table (`woodpecker_attempts`),
   never in `ReviewLog`; cards and due dates are untouched.
5. **Tactics only in F3.** Opening positions come later, with their own small spec. The tables
   carry a `kind` column (`"tactic"` now) so they can join without a migration.
6. **One position per tactic: missed → find, allowed → spot.** Avoid stays in the SM-2 queue
   (many safe moves are accepted, so there's nothing to recognise fast).
7. **A Woodpecker tab inside Tactics, one active set at a time.** A new set can be made only once
   the current one is done or stopped.
8. **The tactics ring counts a drill session as one run**, however many positions it covers.
9. **Build approach A** (below): three new tables, its own route and service, and the trainer's
   player shared between review and drill.

Claude's calls (for the owner to check):

- `WOODPECKER_DONE_SECONDS=10` and `WOODPECKER_DONE_ACCURACY=0.9` are settings (in
  `app/config.py` **and** `docker-compose.yml`), so they can be tuned once real times exist.
- **Session** (for the ring): one visit to the drill page in which at least one position is
  solved. The run is posted at the first solve of the visit with a `run_id` made once per visit.
  A page reload is a new visit.
- **Order:** shuffled for each cycle (stored as the set's per-cycle seed), so the sequence can't
  be learned.
- **When a month has more tactics than the set size, the most recent are taken.**
- **"Right first time"** = every trainee move in the line played correctly at the first try. A
  wrong move shows the answer, as in the trainer, and the line goes on once it is played. The
  position is then wrong for this cycle; its time still counts until the line's end.
- **Solving time** = from the moment the position is ready for the first trainee move to the
  last trainee move played, measured in the browser, capped at 600 s per attempt (a tab left
  open isn't a 3-hour solve). The other side's auto-played moves (≈ 0.4 s each) are inside it.
  That is small next to 10 s and the same in every cycle, so it is left in.
- **Set names** are made by Blundr: "November 2026 · 50 positions" / "50 most recent".
  Months come from the game's `played_at` in the user's timezone (`User.timezone`).
- **Which tactics qualify:** outcome `missed` or `allowed`, with at least one trainee step in
  its line (`accepted` not null). Not `found`. Whether the tactic has live cards doesn't matter.
- **A position that can't be replayed** (a bad stored line, as `/reviews/tactic` already
  guards against) is marked skipped and logged, never blocking a cycle. It counts as neither
  right nor wrong, and leaves the set's position count.
- **Repeating a set after it's done** isn't offered. Make a new set from the same source
  instead.

## Requirements

**W1 — Make a set.** Sources: **a month** (calendar month in the user's timezone, any month with
qualifying tactics, listed with counts) or **my most recent** (by game date). Size 25 / 50 / 100,
default 50. Fewer than 10 qualifying → refused with a message. More than the size → the most
recent. The set's positions are fixed when it is made: later games never add to it.

**W2 — Drill a cycle.** Positions come one at a time in the cycle's shuffled order. Each plays as
in the tactics trainer (find from the user's side, spot from the opponent's), with no grading and
a clock. After the last move the theme and explanation show, as in the trainer (R3.5), then
"Next". Leaving and coming back continues where you left off; a position half-played when you
left is served again.

**W3 — Cycle end.** When every position of the cycle has an attempt: the cycle's solving time,
% right first time, and the comparison with the previous cycle (time and accuracy), plus the
5 slowest positions. If the done rule holds, the set is marked done; otherwise "Start cycle N+1"
with the target (half of this cycle's time).

**W4 — Sets page.** The active set (name, cycle, progress "31 / 50", last cycle's time,
Continue), the done and stopped sets (collapsed, each with its cycles' times and accuracy), and
"New set" when there's no active set. "Stop set" on the active one (with a confirm).

**W5 — The ring.** First solved position in a visit → `postTrainingRun('tactics',
'woodpecker:<set id>')`, once per visit.

**Acceptance**

- A user with 30 qualifying tactics in November makes "November, 50": the set has 30 positions
  (all of them); with 8, the request is refused.
- Making a set never creates, changes or reschedules a `review_cards` or `review_logs` row.
- Two cycles of a 12-position set: every position appears once per cycle; the second cycle's
  order differs from the first (fixed seeds in tests); the cycle summary shows both cycles.
- A cycle with 11 / 12 right first time and 8 s average marks the set done; 10 / 12 doesn't.
- A second active set is refused (409).
- One drill visit solving 5 positions adds one tactics run.

## Design

### Data model (`app/models/db_models.py`, new tables via `create_all`, no migration of old ones)

`woodpecker_sets` — `WoodpeckerSet`

| column | |
|---|---|
| `id`, `user_id` (FK, index) | |
| `name` | str(100), made by Blundr |
| `source` | `"month"` \| `"recent"` |
| `source_month` | str(7) `"2026-11"`, null for recent |
| `size` | int, the size asked for (25/50/100) |
| `status` | `"active"` \| `"done"` \| `"stopped"` |
| `cycle` | int, the current cycle, 1-based |
| `created_at`, `finished_at` (null until done/stopped) | |

At most one `active` set per user: checked in the service (and a partial unique index
`ux_woodpecker_sets_active` on `(user_id) WHERE status = 'active'`, created in `create_tables()`
with `CREATE UNIQUE INDEX IF NOT EXISTS`).

`woodpecker_set_items` — `WoodpeckerItem`

| column | |
|---|---|
| `id`, `set_id` (FK, index) | |
| `kind` | `"tactic"` (openings later) |
| `tactic_id` | FK `tactics.id`, nullable (one source column per kind, like `ReviewCard`) |
| `card_type` | `"find"` \| `"spot"` (from the outcome) |
| `position` | int, 0-based order of creation (the shuffle works on these) |
| `skip` | bool, default false: the tactic can't be replayed, left out of every cycle |

Unique on `(set_id, tactic_id, card_type)`.

`woodpecker_attempts` — `WoodpeckerAttempt` (append-only, like `ReviewLog`)

| column | |
|---|---|
| `id`, `user_id`, `set_id` (FK, index), `item_id` (FK) | |
| `cycle` | int |
| `correct` | bool, right first time |
| `seconds` | float, solving time, 0 < s ≤ 600 |
| `attempted_at` | UTC |

Unique on `(item_id, cycle)`: one attempt per position per cycle, the first one recorded wins
(a retried post is ignored with `on_conflict_do_nothing`, as `training_runs`).

### Service (`app/services/woodpecker_service.py`)

Pure helpers (unit-tested without the DB):

- `cycle_order(item_ids: list[int], set_id: int, cycle: int) -> list[int]` — shuffled with
  `random.Random(f"{set_id}:{cycle}")`; cycle 1 shuffled too.
- `cycle_summary(attempts: list[tuple[int, bool, float]]) -> CycleStats` — `(item_id, correct,
  seconds)` in, `positions, correct, accuracy, total_seconds, avg_seconds, slowest` (5 item ids,
  slowest first) out.
- `is_done(stats, *, accuracy=settings.WOODPECKER_DONE_ACCURACY, seconds=settings.WOODPECKER_DONE_SECONDS) -> bool`
  — `accuracy >= 0.9 and avg_seconds < 10`; false for an empty cycle.
- `set_name(source, month, size, count) -> str`.

DB functions (async, take a session):

- `qualifying_tactics(db, user) -> select` — missed/allowed tactics of the user, joined to their
  game, newest game first; the trainee-step filter (≥ 1 ply with `accepted`) is done in Python on
  the `line` JSON.
- `available_months(db, user) -> list[(month, count)]` — months in `User.timezone`, newest first.
- `create_set(db, user, source, month, size) -> WoodpeckerSet` — raises `ActiveSetExists` (→ 409)
  or `TooFewPositions` (→ 400, message with the count).
- `next_item(db, set) -> WoodpeckerItem | None` — first non-skipped item in `cycle_order` with
  no attempt for the current cycle; None = the cycle is finished.
- `record_attempt(db, user, set, item_id, correct, seconds) -> CycleEnd | None` — inserts the
  attempt (idempotent); if that completes the cycle, computes the summary and either marks the set
  done (`status="done"`, `finished_at`) or leaves it waiting for "next cycle". Returns the cycle
  end, or None.
- `start_next_cycle(db, set)` — only when the current cycle is complete and the set isn't done:
  `cycle += 1`.
- `stop_set(db, set)` — `status="stopped"`, `finished_at`.

### API (`app/routes/woodpecker.py`, prefix `/woodpecker`, registered in `main.py`)

| method | path | |
|---|---|---|
| GET | `/woodpecker/sources` | `{months: [{month, count}], recent: count}` |
| GET | `/woodpecker/sets` | `[SetOut]`, active first, then by `created_at` desc |
| POST | `/woodpecker/sets` | `{source, month?, size}` → `SetOut`; 409 active exists, 400 too few, 422 bad size |
| GET | `/woodpecker/sets/{id}` | `SetOut` with `cycles: [CycleOut]` |
| GET | `/woodpecker/sets/{id}/next` | `WoodpeckerPosition \| null` (null = cycle complete or set not active) |
| POST | `/woodpecker/sets/{id}/attempts` | `{item_id, cycle, correct, seconds}` → `{cycle_end: CycleOut \| null, set: SetOut}`; 409 when `cycle` isn't the current one |
| POST | `/woodpecker/sets/{id}/next-cycle` | → `SetOut`; 409 if the cycle isn't complete or the set isn't active |
| POST | `/woodpecker/sets/{id}/stop` | → `SetOut` |

Another user's set is a 404. Schemas in `app/models/schemas.py`:

- `SetOut {id, name, source, source_month, size, positions, status, cycle, done_in_cycle: int,
  cycle_complete: bool, last_cycle: CycleOut | null, target_seconds: float | null, created_at,
  finished_at}` — `target_seconds` = half the previous complete cycle's total, null in cycle 1.
- `CycleOut {cycle, positions, correct, accuracy, total_seconds, avg_seconds, slowest:
  [{item_id, seconds, san, themes}]}`.
- `WoodpeckerPosition {item_id, set_id, cycle, index (0-based in the cycle), positions,
  practice: TacticPractice}` — `practice` built by the code behind `/reviews/tactic`: a
  `tactic_payload(db, tactic, card_type, cards=None)` helper split out of
  `reviews._tactic_practice` / `_tactic_moves` so no card is looked up. With no cards, every
  trainee move has `card_id=None, graded=False`; the drill ignores `graded` and asks every
  trainee move. An unreplayable tactic (ValueError/AssertionError/KeyError) gets
  `skip = true` on its item (a boolean column on `woodpecker_set_items`, default false), is
  logged, and the next item is tried (at most 3 per request, as `TACTIC_MAX_BAD`). Skipped
  items are left out of every cycle, of "positions" and of the done check.

### Frontend

- **Player:** move the board-and-panel logic of `components/TacticsPractice.tsx` into
  `components/TacticLinePlayer.tsx`: props `{practice: TacticPractice, mode: 'review' | 'drill',
  onFinished(result: {correct: boolean, seconds: number}): void, onNext(): void}`. Review mode
  behaves exactly as today (grades due steps through `answerCard`, posts the training run).
  Drill mode asks **every** trainee move, never calls `answerCard`, starts its clock when the
  first trainee move is asked, stops it on the last trainee move, and reports
  `correct = no wrong try`. `TacticsPractice.tsx` keeps loading, the empty states and Weak themes,
  and renders the player.
- **Routes** (`App.tsx`): `/tactics` → `TacticsLayout` (tabs "Review" | "Woodpecker", the
  `learn-tabs` nav as on Openings, `<Outlet/>`), index → today's `TacticsPage`,
  `woodpecker` → `WoodpeckerPage` (sets), `woodpecker/:setId` → `WoodpeckerDrill`.
- **`pages/WoodpeckerPage.tsx`:** the active set card (Continue), done/stopped sets (details
  element with each cycle's time and accuracy), and the New set form when no set is active:
  source radio (a month select from `/sources`, or most recent), size 25/50/100 (50 checked),
  Make set. Errors from the API shown inline.
- **`pages/WoodpeckerDrill.tsx`:** header "Cycle 2 · 32 / 50 · target 24 min · this cycle 11:20"
  (time so far = sum of this cycle's attempts, from the set), the player in drill mode; on
  finish posts the attempt, posts the ring run once per visit, shows the cycle end when returned
  (summary table: this cycle vs the previous, the 5 slowest with their moves) with "Start
  cycle N+1" or "Set done". Stop set behind a confirm.
- `services/api.ts`: `getWoodpeckerSources`, `getWoodpeckerSets`, `createWoodpeckerSet`,
  `getWoodpeckerSet`, `getWoodpeckerNext`, `postWoodpeckerAttempt`, `startWoodpeckerCycle`,
  `stopWoodpeckerSet`; types in `src/types` beside `TacticPractice`.
- Durations shown as `m:ss` under an hour, `h:mm:ss` above.

## Approaches (picked: A, owner 2026-12-04)

- **A. Three tables, own route and service, shared player.** Per-position stats across cycles are
  plain SQL; `kind` lets openings join later; review and drill share one board component.
- B. The set's positions as a JSON list on the set row. One table fewer, but stats across cycles
  need JSON parsing in Python and adding openings later is messier.
- C. Drill items as `ReviewCard`s of a new kind. Ruled out by decision 4: every queue reader would
  have to exclude them.

## Out of scope

- Opening positions (decision 5; follow-up spec).
- Sets by theme (owner, 2026-12-04), puzzles from outside the user's games, a puzzle rating.
- Calendar targets or deadlines; reminders.
- Editing a set's positions after it's made.

## Left to the builder

CSS, exact wording beyond what's quoted here, how the shared player's code is split internally,
and the month select's look.
