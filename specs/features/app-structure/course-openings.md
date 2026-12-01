# W3 — Course-only openings, course page Review / Learn

Part of [app-structure](requirements.md) (decisions 4–6). Start after W2 is merged (routes
`/openings/:color`, `/openings/:color/courses/:courseId`, `/openings/:color/repertoire` exist).

## Design

**Today:** `RepertoireMove` (`repertoire_moves`) holds every repertoire move with
`source` = `"games"` (accepted suggestion), `"manual"` (builder / navigator pick) or `"course"`,
and no link to a course. Opening cards (`kind="opening"`) are practised as whole lines picked
across the whole colour (`GET /reviews/line`, `OpeningPractice.tsx`). `deviation_service` checks
each game against the whole repertoire and makes the card due when the user left it. The
builder (`/repertoire/{color}/next`, `/explore`, `PUT`/`DELETE /position`, `PUT /depth`,
`BuilderView.tsx`, `builder_prefetch`'s gap work) and the overview graph
(`/repertoire/{color}/graph`, `OverviewView.tsx`, which also lists builder gaps) read all of it.

**After:**

1. **Moves know their course.** `RepertoireMove.course_id` (nullable FK to `opening_courses`,
   ADD COLUMN migration). Set when a course teaches the move (`routes/courses.py`, where it builds
   `RepertoireMove(source="course")`). Backfill once in `create_tables()` for existing
   `source="course"` rows: a move belongs to the course whose entry position (the position after
   `spine_uci[:entry_ply]`) lies on the move's line from the start (`repertoire_service.line_to`),
   or whose spine up to the entry contains the move; ties → the oldest course. A pure function
   `course_of(line_keys: list[str], courses: list[CourseRef]) -> int | None` decides it.
2. **Only course moves count.** One query helper, `trained_moves(user_id, color)` /
   `TRAINED = RepertoireMove.course_id.is_not(None)`, used by: the review queue for
   `kind="opening"`, `GET /reviews/line`, `/repertoire/{color}/summary`, `/graph`,
   `deviation_service`, `progress_service.left_repertoire` (the "% of games you left your
   repertoire" chart) and the explanation worker's choice of moves to explain. Other rows and
   their cards stay in the database, unserved.
3. **The builder goes.** Delete `/repertoire/{color}/next`, `/explore`, `PUT` and `DELETE
   /position`, `PUT /depth`, the builder's prefetch of gaps (keep what courses use:
   `schedule_course_prefetch`, `schedule_course_explanations`), `BuilderView.tsx` and its tests.
   Delete only what nothing else imports; `explorer_service`, `builder_service`'s explorer and
   master lookups and `repertoire_builder.walk()` stay (courses use them).
4. **Overview shows course lines only:** `/graph` builds from trained moves; its builder-gap list
   is removed. The page stays at `/openings/:color/repertoire`, linked from the colour page as
   "See your repertoire".
5. **Course page** (`/openings/:color/courses/:courseId`):
   - **Review** (first when anything is due): "N variations to review" and a button that plays
     them one after another. `GET /reviews/line?course_id=X` → the variation of that course
     holding its most urgent due card (same payload as today, restricted to the course's moves).
     `null` when nothing is due.
   - **Learn a new variation:** today's course step / drill flow, unchanged.
   - Counts from `GET /courses/{id}/summary` → `{due_variations, new_variations, learned_moves,
     mastered_moves}`. A "variation" = a leaf line of the course's learned moves; due = it holds
     a due card.
   - The colour page lists courses with their due count; `/openings/practice` (W2's interim
     route) is removed.
6. **A course line forgotten in a game:** when `deviation_service` finds the user left a trained
   move (their own deviation, not the opponent's), it answers that move's card wrong:
   `srs_service.apply_answer(card, correct=False)` (W1), logging `ReviewLog(grade="again")`.
   Applied once per game (the check already runs once per game). Opponent deviations keep making
   punish cards as today.

## Tasks

### Task 1: `course_id` and backfill

**Files:** `app/models/db_models.py`, `app/db.py`, `app/services/repertoire_service.py`
(`course_of`), `app/routes/courses.py`, tests `tests/test_course_membership.py` (new),
`tests/test_migrations.py`.

- [ ] Failing tests: `test_course_of_entry_on_line`, `test_course_of_spine_prefix`,
  `test_course_of_tie_oldest`, `test_course_of_none`; `test_new_course_move_has_course_id`
  (playing a course move sets it); `test_backfill_course_ids` (old-shape DB with two courses and
  `source="course"` rows → each row gets the right `course_id`; `games`/`manual` rows stay null;
  re-running changes nothing).
- [ ] Implement; `uv run pytest`, `make lint` pass. Commit `Repertoire moves know their course`.

### Task 2: Only course moves are trained; builder removed

**Files:** `app/routes/reviews.py`, `app/routes/repertoire.py`, `app/services/deviation_service.py`,
`app/services/progress_service.py`, `app/services/explanation_service.py`,
`app/services/builder_prefetch.py`, `app/services/repertoire_graph.py`, tests touching them.

- [ ] Failing tests: `test_non_course_cards_not_served` (a due card on a `manual` move → not in
  `/reviews/line` nor `/reviews/due`); `test_summary_course_only`; `test_graph_course_only`
  (no gap list, no `games` moves); `test_left_repertoire_course_only`;
  `test_deviation_course_only`; `test_builder_routes_gone` (404 for `/next`, `/explore`,
  `PUT /position`, `PUT /depth`).
- [ ] Implement the `TRAINED` filter everywhere listed; delete the builder routes, their prefetch
  and their tests (`test_repertoire_builder_api.py`, `test_builder_prefetch.py` parts for gaps).
- [ ] `uv run pytest`, `make lint` pass. Commit `Openings: only course lines are trained`.

### Task 3: Forgotten in a game = wrong answer

**Files:** `app/services/deviation_service.py`, `tests/test_deviations.py`.

- [ ] Failing tests: `test_user_left_course_line_resets_card` (card at reps 3, interval 15 →
  reps 0, ease 2.5, due in 10 min, one `ReviewLog(grade="again")`);
  `test_recheck_does_not_double_reset` (running the check on the same game again → still one
  log); `test_opponent_deviation_unchanged`.
- [ ] Implement with `apply_answer(card, False)`. Tests pass. Commit `A course line forgotten in
  a game starts its card over`.

### Task 4: Course page Review / Learn

**Files:** `app/routes/reviews.py` (`course_id` param), `app/routes/courses.py`
(`GET /courses/{id}/summary`), `app/models/schemas.py`, frontend: the course page and colour page
components, `OpeningPractice.tsx` (reused as the Review player, given `courseId`),
`frontend/src/services/api.ts`; delete `BuilderView.tsx` and the `/openings/practice` route.

- [ ] Failing tests: `test_line_restricted_to_course` (two courses, both with due cards →
  `?course_id=A` only returns A's variation); `test_course_summary_counts` (3 leaf variations, one
  with a due card → `due_variations == 1`); `test_line_unknown_course_404` (another user's course
  → 404).
- [ ] Implement backend; tests pass.
- [ ] Frontend: course page with Review (count + "Review N variations", plays them in a row until
  `null`) above Learn (existing flow); colour page lists due counts per course; remove builder UI.
  `npm run build` passes.
- [ ] Browser check: a course with due variations shows Review first; finishing them leaves only
  Learn; a second course's lines never appear in the first's review; the overview shows only
  course lines. Screenshots.
- [ ] Commit `Course page: review your variations, learn new ones`; CLAUDE.md (architecture
  bullets for the builder's removal and `course_id`, log line); PR with auto-merge.
