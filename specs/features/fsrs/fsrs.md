# FSRS replaces SM-2

Owner decision, 2026-12-04 (settles the open question in roadmap Phase 2: "FSRS is still an open
question for a later phase"). Implementation plan: [fsrs-tasks.md](fsrs-tasks.md).

## Why

Since right/wrong answers (W1, [pass-fail-grading.md](../app-structure/pass-fail-grading.md)),
SM-2 in Blundr is a fixed ladder: a right answer keeps the ease, a wrong one resets it to 2.5, so
every card goes 1 → 6 → 15 → 37.5 days, and one slip on a 37-day card starts it over at 10
minutes. Every card gets the same intervals however easy or hard it is for this user, and a card
answered right after being overdue gets no credit for the extra time.

FSRS (Free Spaced Repetition Scheduler, Anki's recommended scheduler) models each card's
**stability** (days until recall falls to 90%) and **difficulty**, and schedules each review for
a target recall probability. Published benchmarks show about 20–30% fewer reviews than SM-2 at
the same retention. A wrong answer lowers stability instead of erasing it, and overdue reviews
answered right raise it more.

## Goals

- G1. Every answer (`POST /reviews/{id}`, and a deviation's automatic wrong answer) is scheduled
  by FSRS through the `fsrs` package (py-fsrs, MIT, ≥ 6.3).
- G2. Existing cards keep their history: each card's FSRS state is rebuilt once by replaying
  its `ReviewLog`, and its current `due_at` is kept, so nothing piles up on deploy day.
- G3. Target retention is a setting (`SRS_DESIRED_RETENTION`, default 0.9).
- G4. Nothing outside `srs_service` and the migration has to change: the stats, "mastered" and
  the review queues keep reading the same columns, which `apply_answer` keeps filling.

## Non-goals

- **Grading stays right/wrong.** FSRS gets `Again` or `Good` only. Inferring `Hard`/`Easy` from
  solve time is a later step (see Follow-ups).
- **No per-user parameter tuning yet.** FSRS's default parameters are used for everyone; the
  optimizer (`fsrs[optimizer]`) is left out of the production image.
- No change to Woodpecker (never touches review cards), to line practice's rule that only due
  cards are graded, to course "introduced" cards or their first-review spreading, or to the UI.
- No user-facing retention setting yet.

## Anti-goals

- Don't move the due dates of existing cards in the migration.
- Don't drop or stop writing the SM-2 columns (`ease`, `interval_days`, `repetitions`,
  `lapses`): readers depend on them, and keeping them lets us switch back.

## Design

### Card state

New nullable columns on `review_cards` (added by `_add_missing_columns` in `create_tables()`):

| column | type | meaning |
|---|---|---|
| `stability` | REAL NULL | FSRS stability in days; NULL = FSRS has never scheduled this card |
| `difficulty` | REAL NULL | FSRS difficulty, 1–10 |
| `fsrs_state` | INTEGER NULL | `fsrs.State`: 1 Learning, 2 Review, 3 Relearning |
| `fsrs_step` | INTEGER NULL | the learning or relearning step index (py-fsrs `Card.step`) |

The existing columns keep their meaning for readers and are updated by `apply_answer` as follows:

- `repetitions`: consecutive right answers (right +1, wrong → 0). `/stats/overview` and
  `mastered_percentage_by_day` (`MASTERED_REPETITIONS` 3) and `LineReview`'s first-time check keep working.
- `lapses`: wrong answers, +1 each (unchanged).
- `interval_days`: the interval just scheduled, `(due − now)` in days, rounded to 0.1.
  `MASTERED_DAYS` 6 (colour page, course summary) keeps meaning "next review at least 6 days out".
- `ease`: no longer read or written by the scheduler; it keeps its last value.
- `due_at`, `last_reviewed_at`: as now (naive UTC in the database).

### The scheduler

`srs_service` builds one module-level `fsrs.Scheduler`:

- `parameters`: FSRS defaults, or `SRS_FSRS_PARAMETERS` when set (comma-separated floats, read
  like `CORS_ORIGINS`; empty = defaults). The hook for tuned parameters later.
- `desired_retention = settings.SRS_DESIRED_RETENTION` (0.9).
- `learning_steps = (10 min,)`, `relearning_steps = (10 min,)`: a wrong answer on a new or
  learned card brings it back in 10 minutes, as today; a right answer on a new card graduates it
  at once, with FSRS's initial stability for `Good` (about 2.3 days with the defaults, instead
  of SM-2's 1 day).
- `maximum_interval = settings.SRS_MAX_INTERVAL_DAYS` (365): a chess position not seen for over a
  year is worth seeing again.
- `enable_fuzzing = settings.SRS_FUZZ` (true; tests set it false): spreads cards that would fall
  due on the same day.

### `apply_answer(card, correct, now=None)`

Same signature and callers (`routes/reviews.py`, `deviation_service`).

1. Build an `fsrs.Card` from the row (`to_fsrs_card`): if `stability` is NULL, a new card
   (`State.Learning`, step 0, no `last_review`), whatever `last_reviewed_at` says (a course
   "introduced" card has `last_reviewed_at` set without a review); else the four FSRS columns plus
   `due = due_at` and `last_review = last_reviewed_at`, both made UTC-aware.
2. `scheduler.review_card(card, Rating.Good if correct else Rating.Again, review_datetime=now)`.
3. Write back (`from_fsrs_card`): the four FSRS columns, `due_at` (naive UTC), `last_reviewed_at
   = now`, then `repetitions`, `lapses` and `interval_days` as above.

py-fsrs works in UTC-aware datetimes only; the conversion happens in these two helpers and
nowhere else.

### Migration: replay each card's history

`db._backfill_fsrs_state(conn)`, run from `create_tables()` after the columns exist. It is
idempotent: it only touches cards with `stability IS NULL` that have at least one `ReviewLog`
row, so a second run does nothing. For each such card:

1. Start from a new `fsrs.Card`. Replay its `ReviewLog` rows ordered by `reviewed_at`, `id`:
   `"again"` → `Again`, `"good"` → `Good`, `"easy"` → `Easy` (rows from before W1).
2. Write `stability`, `difficulty`, `fsrs_state`, `fsrs_step` only. **`due_at`, `interval_days`,
   `repetitions`, `lapses`, `ease` and `last_reviewed_at` are left as they are.** The next answer
   is scheduled by FSRS from the stored `last_reviewed_at`.

Cards with no `ReviewLog` (new cards, introduced course cards) stay NULL and start as new FSRS
cards at their first answer. The replay is pure Python over two queries (cards, logs), in
batches of 500 cards per `UPDATE … executemany`; on the production database (thousands of
cards) it takes seconds. Back up the production database before deploy, as with every migration.

### Settings

Added to `app/config.py` and to the backend `environment:` block in `docker-compose.yml`:
`SRS_DESIRED_RETENTION` (0.9), `SRS_MAX_INTERVAL_DAYS` (365), `SRS_FUZZ` (true),
`SRS_FSRS_PARAMETERS` ("").

## Decisions

1. **Keep due dates on migration** (G2): FSRS would move most cards later, some earlier; leaving
   them avoids a deploy-day pile and lets the change show gradually.
2. **One 10-minute (re)learning step**: same feel as today; FSRS's own first intervals take over
   from the first right answer.
3. **Defaults first, tuning later**: per-user tuning needs a few hundred reviews per user and
   pulls a training framework into the image. Default parameters already beat SM-2.
4. **Keep the SM-2 columns filled**: the readers (stats, mastered, queues, payloads) stay as
   they are, and switching back is a one-function change.
5. **Max interval 365 days**, owner can change it by setting.

## Follow-ups (not in this plan)

- `scripts/fsrs_optimize.py`: run locally against a production backup, fit parameters from all
  `ReviewLog` rows, print them for `SRS_FSRS_PARAMETERS`. Per-user parameters once users have
  ~1,000 reviews each.
- Solve time as a grade: fast right → `Easy`, slow right → `Hard` (needs the time sent with the
  answer).
- A retention slider in Settings (per-user `desired_retention`).
- Count ungraded plays of non-due cards in line practice as early reviews.
