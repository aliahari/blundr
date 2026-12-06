# Course variations: how they met your games, and a count that stops growing

Status: design proposed 2026-12-06, the owner's go-ahead on the recommendations below; plan in
[course-variations-plan.md](course-variations-plan.md). Builds on
[opening-course.md](opening-course.md) and
[../app-structure/course-review-learn.md](../app-structure/course-review-learn.md).

## Why

Two things the owner asked for (2026-12-06):

1. **Per-variation stats.** For each variation of a course: how often it came up in your own
   games, and the last time you didn't play the course's move. Right now a course shows only
   counts (done of total, due), so you can't tell which lines matter in practice or which ones
   you still get wrong over the board.
2. **"When I open a course the number of variations starts to increase."** The total in
   "Variation X of Y so far" (Learn) and "· done of total" (the colour page's course list)
   grows while you watch.

### Why the count grows (found 2026-12-06)

The total is `variation_counts()` of a walk run on **cached reply data only**
(`routes/courses.py` `_cached_walk`, `budget_s=0`), from the **real** repertoire. Two things
add variations to it after the course opens:

- **The cache fills.** Opening a course (start or resume, `create_course`) schedules
  `builder_prefetch.schedule_course_explanations`, which walks the whole course and fetches
  explorer data for it in rounds. Each round leaves more replies cached, so the next count
  reaches positions the last one couldn't (`Walk.missing`) and finds more variations.
  The step-by-step prefetch (`schedule_course_prefetch`, 4 moves ahead) adds to it too.
- **Learning opens lines.** The walk stops at a user-turn position without a repertoire
  move (a gap). The replies below a move only count once that move is learned, so each move
  learned can turn one variation into several.

Nothing is wrong with the numbers; they are "known so far", shown as if they were the course's
size.

## The design

### Part A: a course's planned size

The course-explanations job (`_run_course_explanations`) already walks the course to its end
with every move the course will choose **assumed learned** (`assumed`). Its last walk is the
course's whole tree as far as the data allows, so its variation count is the planned size.

- **D1.** Two new columns on `opening_courses`: `planned_variations` (INTEGER, NULL = not
  mapped yet) and `planned_complete` (INTEGER 0/1, default 0). The job writes both when it
  ends normally (not on cancel or error): `planned_variations = variation_counts(last walk)[1]`;
  `planned_complete = 1` when that last walk has no `missing` positions and no gaps left without a
  chosen move (the loop ended because the tree was done, not because of the round or move cap or
  an engine that was busy).
- **D2.** The total shown is `max(live total, planned_variations or 0)`; the live total still
  counts moves picked by hand ("Other options") that the plan didn't assume. One helper decides it
  (`course_service.shown_total`), used by `CourseOut` and `CourseStep`, so the colour page and
  Learn always agree.
- **D3.** `CourseOut` and `CourseStep` gain `complete: bool` (= `planned_complete`). The UI
  keeps "so far" and adds "still mapping the course" only while it's false; once true, the
  total is just "Variation 3 of 12".
- **D4.** "Go deeper" changes the depth, so it resets both columns (NULL, 0) before scheduling
  the job again. A swap of a move doesn't (D2's max covers it; the next open re-maps).
- **D5.** The first open of a new course still starts unmapped, and the total can still grow
  until the job ends: that's the honest state, and the label says so. Existing courses are
  mapped on their next open (no backfill job).

### Part B: per-variation stats

A new screen, **Variations**, per course: `/openings/:color/courses/:courseId/variations`,
opened by a third button in the course list row (Review · Learn · Variations · Delete).

**What a variation is:** as today (`_variations()` in `routes/courses.py`): a leaf of the
course's learned moves, with the moves from the start down to it. Only learned variations are
listed (unlearned ones aren't in the repertoire yet); the screen's footer says how many are still
to learn (`total - done`).

**Its line:** the full move sequence from the start, user and opponent moves. Built from the
trained repertoire of the colour (all courses: a shared start belongs to the oldest course,
`course_of()`), going up `reachable()`'s parents; between two consecutive user positions the
opponent's move is the one legal move from (position + user move) that leads to the next
position.

**Its branch point (D6):** the shallowest position on its line, at or after the course's entry
point (`spine[:entry_ply]`), that is on no other variation's line of this course. That's
where the variation becomes itself; for the course's only variation, it's the position after the
entry point. Positions are compared by EPD (`board.epd()`, as `position_key`), so a game that
reaches it by transposition counts.

**Games (D7):** every analyzed game of the course's colour with `positions`, any date (owner's
call: any game, not only games played after the move was learned). Each one is replayed once
with the existing `repertoire_service.follow_repertoire(positions, color, repertoire)` against the
colour's **whole current trained repertoire** (as the repertoire-depth chart does, computed on
read, nothing stored). `reached` = the EPDs after plies 0 … `followed`.

- A game **met** a variation when its branch point is in `reached`.
- It **played it to the end** when the position after the variation's last user move is in
  `reached`.
- **You left it** when the game's deviation is `side == "user"` and `deviation.position_key` is
  on the variation's line at or after its branch point.
- Opponent exits aren't counted or shown (as in progress-measure.md: "only when I leave").

**Per variation, shown (D8):**

- The moves, with the part before the branch point folded ("… 3.e5 Bf5 4.Nf3 e6") and the
  named opening at its end when the catalogue has one.
- "Met in 7 games · played to the end in 3". "Not met in your games yet" when 0.
- "You last left it on 12 Nov: you played 5.c3, the course plays 5.Be2" with a link to the
  game on Lichess at that ply (`https://lichess.org/<id>#<ply>`), and "(before you learned
  it)" when the game was played before that course move's `RepertoireMove.created_at`. Plus "left
  4 times" when more than once.
- The due badge when the variation holds a due card (as `_due_variations`).

**Course header (D9):** "This course came up in 23 of your games" (games whose `reached` has
the entry position) and, when some games left before any variation's branch point, "4 times
you left it before the variations split (last on …: you played …, the course plays …)" with
its link. Those exits sit on moves every variation shares, so they belong to no single row.

**Order (D10):** the spine's variation first, then the others in line order (compared ply
by ply: the spine's move first, then other moves by uci), so variations sharing a start sit
together and the list reads like the course tree.

## Decisions and constraints

- Read-only and computed on read; no new table. Part A's two columns are the only schema change
  (`_add_missing_columns`, as `drill_uci`): back up the production DB before deploy.
- Never runs the engine or calls Lichess (Part A's job already does both, in the background).
- `repertoire_exit_ply` / `repertoire_checked_at` and the deviation cards are untouched.
- Games without `positions`, or whose stored move is illegal, are replayed up to where
  `follow_repertoire` stops; never a 500.
- A colour with no trained moves gives an empty list, not an error.

## Non-goals (follow-ups if wanted)

- Showing a variation's stats inside Review or Learn ("last left on …" while you play it).
- Opponent exits per variation (the "punish" side).
- Unlearned variations in the list, or how often they'd come up (explorer frequencies).
- Charts over time per variation.

## Left to the builder

- Exact wording and the CSS of the rows (reuse `.opening-list` / `.colour-home-note`).
- Whether the Variations button shows a count.
