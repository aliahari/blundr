# Course Review and Learn: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Courses pick the engine's top move (theory allowed up to 100 cp), accept sound
alternatives without revealing the course move, split Review and Learn into two screens, hide
"Why they played" until a mistake, and mark where a line leaves theory.

**Architecture:** Pure rules in `course_service.py` (`allowed_moves`, `recommend`,
`also_good`) and a new pure `theory_line.py` (`out_of_theory_at`). The line review route and the
course step put `also_good` and `out_of_theory_at` in their payloads. The frontend's two boards
(`OpeningPractice`, `CourseView`) handle also-good moves and the marker; two new routes split
the course page.

**Tech Stack:** FastAPI, pydantic, python-chess, pytest; React 18 + TypeScript, react-router 6,
react-chessboard, chess.js.

**Spec:** `specs/features/app-structure/course-review-learn.md` (C1–C5 below refer to it).

## Global Constraints

- Settings (app/config.py and docker-compose.yml `environment:`, both): `COURSE_WINDOW_CP: int = 50`,
  `COURSE_THEORY_WINDOW_CP: int = 100`, `COURSE_LEVEL_MIN_GAMES: int = 200`,
  `COURSE_LEVEL_GAP: float = 0.05`.
- Also-good moves come from stored engine lines only (`engine_lines.cached_engine_lines`);
  never run the engine for them.
- Copy, exact: also-good message `"{san} is a good move, but not this course's. Find the course move."`;
  marker label `"Out of theory"`.
- No schema change, no migration.
- `make lint` stays at 0 errors; `cd frontend && npm run build` passes; full `uv run pytest`
  before each commit.

## Review Focus

1. A course whose stored engine lines are missing for a position: no also-good moves, the
   course move alone is right (test in Task 3: line without `engine_lines` rows → `also_good == []`).
2. A spine move worse than the 50/100 cp window: `also_good` still lists the better allowed
   moves and the course move stays the one asked (test in Task 1:
   `test_also_good_when_course_move_is_outside_the_window`).
3. Mate scores (±`MATE_SCORE`) in engine lines: a mating move is best, everything else is far
   outside the window (test in Task 1: `test_mate_score_leaves_one_allowed_move`).
4. A promotion move given as an also-good UCI: the client compares full UCIs including the
   promotion letter (Task 4 uses the `uci` it already builds with `promotionFor`).
5. Opening `…/review` by deep link with nothing due: shows the "Nothing left to review" home,
   not an empty board (Task 6, `onEmpty` with 0 navigates home).

---

### Task 1: The move rules (C1, C2's rule)

**Files:**
- Modify: `app/config.py` (four settings above), `docker-compose.yml` (backend `environment:`, same
  four, pattern of `TACTICS_ACCEPT_CP`)
- Modify: `app/services/course_service.py` — replace `recommend()` and the constants
  `RECOMMEND_WINDOW_CP`, `MIN_LEVEL_GAMES`; add `allowed_moves()`, `also_good()`
- Test: `tests/test_course_service.py`

**Interfaces:**
- Produces (all pure, over any objects with `uci`, `engine_rank`, `eval_cp`, `theory`,
  `level_score`, `level_games` attributes, i.e. `CandidateRow` or `MoveOption` below):
  - `@dataclass(frozen=True) class MoveOption: uci: str; engine_rank: int | None; eval_cp: int | None; theory: bool; level_score: float | None = None; level_games: int = 0`
  - `allowed_moves(candidates) -> list` — C1 step 1, sorted by `engine_rank`; `[]` without rated
    engine moves.
  - `recommend(candidates) -> str | None` — C1 steps 2–4. Engine moves with no eval at all:
    the rank-1 move (as today).
  - `also_good(candidates, course_uci: str) -> list[str]` — UCIs of `allowed_moves` minus `course_uci`.
- Read the four values from `settings` at call time (tests monkeypatch `settings`).

- [ ] **Step 1: Update `cand()` in the test file** to take `theory=False` and pass it through.
  Replace `test_recommend_best_level_score_within_50cp` and `test_recommend_ignores_thin_level_data`
  (the old rule) with:

```python
def test_recommend_engine_top_move_by_default():
    # The Vienna case: d4 +78, Qe2 +55, Qe2 a little better at the user's level
    rows = [cand("d2d4", 1, 78, 0.52, 400), cand("d1e2", 2, 55, 0.55, 400), cand("f1c4", 3, 3)]
    assert recommend(rows) == "d2d4"

def test_recommend_switches_on_a_clear_level_gap():
    rows = [cand("d2d4", 1, 78, 0.50, 400), cand("d1e2", 2, 55, 0.55, 400)]
    assert recommend(rows) == "d1e2"

def test_recommend_needs_200_games_on_both_sides_to_switch():
    rows = [cand("d2d4", 1, 78, 0.40, 400), cand("d1e2", 2, 55, 0.60, 199)]
    assert recommend(rows) == "d2d4"
    rows = [cand("d2d4", 1, 78, 0.40, 150), cand("d1e2", 2, 55, 0.60, 400)]
    assert recommend(rows) == "d2d4"

def test_recommend_prefers_theory_within_its_wider_window():
    rows = [cand("a", 1, 100), cand("b", 2, 20, theory=True)]   # 80 cp behind, theory
    assert recommend(rows) == "b"
    rows = [cand("a", 1, 100), cand("b", 2, -10, theory=True)]  # 110 cp behind
    assert recommend(rows) == "a"

def test_allowed_moves_windows():
    rows = [cand("a", 1, 100), cand("b", 2, 51), cand("c", 3, 49), cand("d", 4, 20, theory=True)]
    assert [c.uci for c in allowed_moves(rows)] == ["a", "b", "d"]

def test_also_good_excludes_the_course_move():
    rows = [cand("d2d4", 1, 78), cand("d1e2", 2, 55), cand("f1c4", 3, 3)]
    assert also_good(rows, "d1e2") == ["d2d4"]

def test_also_good_when_course_move_is_outside_the_window():
    rows = [cand("g1f3", 1, 60), cand("f2f4", 2, -80)]   # f4: the spine's gambit move
    assert also_good(rows, "f2f4") == ["g1f3"]

def test_mate_score_leaves_one_allowed_move():
    rows = [cand("a", 1, MATE_SCORE), cand("b", 2, 300, theory=True)]
    assert [c.uci for c in allowed_moves(rows)] == ["a"]

def test_no_engine_lines_no_alternatives():
    assert also_good([cand("a", None, None, theory=True)], "a") == []
```

  Keep `test_recommend_engine_best_fallback` (`recommend([]) is None`). `MATE_SCORE` is 10000, from `app.services.analysis_service`.

- [ ] **Step 2:** `uv run pytest tests/test_course_service.py -v` — the new tests FAIL (import of
  `allowed_moves` / `also_good`, wrong picks).
- [ ] **Step 3:** Implement the settings and the three functions plus `MoveOption`.
- [ ] **Step 4:** `uv run pytest tests/test_course_service.py tests/test_course_steps.py tests/test_courses_api.py -v`
  — PASS (fix course-step tests that relied on the old level-first pick by changing their
  fixture data, not the rule).
- [ ] **Step 5:** Commit `feat(courses): engine-first move choice, theory up to 100 cp, also-good moves`.

### Task 2: Where a line leaves theory (C5's rule)

**Files:**
- Create: `app/services/theory_line.py`
- Test: `tests/test_theory_line.py`

**Interfaces:**
- Consumes: `masters_service.is_theory(key, uci, masters, dataset, masters_available)`.
- Produces: `out_of_theory_at(line: list[str], dataset: Mapping[tuple[str, str], str], masters: Mapping[str, list[MasterMove]], masters_available: bool) -> int | None`
  — replays `line` (UCIs from the start) and returns the index of the first move that isn't
  theory at its position (`board.epd()` before the move), else `None`.
- Produces: `async def load_out_of_theory_at(db: AsyncSession, book: MastersBook | None, line: list[str]) -> int | None`
  — loads the dataset with `routes.repertoire._load_book(db)` (theory dict) and the masters with
  `routes.repertoire._master_moves(book, keys)`, then calls the pure function. Import those two
  inside the function, as `builder_prefetch` does, to avoid an import loop.

- [ ] **Step 1: Tests** (pure function, dataset dicts built in the test, no masters):

```python
def test_all_theory_is_none():          # every (key, uci) in dataset → None
def test_first_non_theory_ply_index():  # 1.e4 e5 2.Nc3 Nf6 3.f4 in dataset, 3...exf4 not → 5
def test_empty_line_is_none():
def test_masters_count_when_available(): # move with ≥ THEORY_MIN_MASTER_GAMES master games is theory
```

- [ ] **Step 2:** run, FAIL. **Step 3:** implement. **Step 4:** run, PASS.
- [ ] **Step 5:** Commit `feat(openings): out_of_theory_at`.

### Task 3: Payloads: line review and course step (C2, C5 server side)

**Files:**
- Modify: `app/models/schemas.py` — `LineMove.also_good: list[str] = []`,
  `LinePractice.out_of_theory_at: int | None = None`, `CourseStep.also_good: list[str] = []`,
  `CourseStep.out_of_theory_at: int | None = None`
- Modify: `app/routes/reviews.py` — `next_line` takes `request: Request`; `_line_practice` gets
  `book` and fills both fields
- Modify: `app/services/course_service.py` — `course_step` sets `also_good=also_good(candidates, uci)`
  on the "yours" step
- Modify: `app/routes/courses.py` — `_step` sets `step.out_of_theory_at = await load_out_of_theory_at(db, _masters_book(request), line)`
- Test: `tests/test_line_practice.py`, `tests/test_course_steps.py` (or `test_courses_api.py`,
  wherever course steps are exercised through the API)

**Interfaces:**
- Consumes: Task 1 `MoveOption`, `also_good`; Task 2 `load_out_of_theory_at`.
- In `_line_practice`, per user move: `engine = await cached_engine_lines(db, key)`; options =
  `[MoveOption(m.uci, i + 1, m.eval_cp, is_theory(key, m.uci, masters.get(key), dataset, book is not None)) for i, m in enumerate(engine or [])]`;
  `also_good = also_good(options, move.uci())`. Load masters for all user-turn keys in one
  `_master_moves(book, keys)` call. `out_of_theory_at` over the whole line's UCIs.

- [ ] **Step 1: Tests.** In `test_line_practice.py`, insert `engine_lines` rows with `_sql`
  (`body` = JSON `[[uci, san, eval_cp], ...]`, best first, `depth` 20) and `theory_moves` rows:
  - `test_also_good_moves_come_from_stored_engine_lines`: at a user move, the stored lines put
    another move within 50 cp → it's in `also_good`; one 60 cp behind and not theory → not.
  - `test_no_stored_engine_lines_no_alternatives`: `also_good == []`.
  - `test_line_marks_where_it_leaves_theory`: theory rows for the first 3 plies only →
    `out_of_theory_at == 3`; all plies in theory → `None`.
  - Course step: a "yours" step returns `also_good` from candidates and
    `out_of_theory_at` computed over `line`.
- [ ] **Step 2:** run, FAIL. **Step 3:** implement. **Step 4:** run the touched test files, PASS.
- [ ] **Step 5:** Commit `feat(openings): also_good and out_of_theory_at in line and course payloads`.

### Task 4: Line review board (C2, C4, C5 in `OpeningPractice`)

**Files:**
- Modify: `frontend/src/types/index.ts` (`LineMove.also_good: string[]`,
  `LinePractice.out_of_theory_at: number | null`, `CourseStep.also_good: string[]`,
  `CourseStep.out_of_theory_at: number | null`)
- Create: `frontend/src/components/MoveList.tsx`
- Modify: `frontend/src/components/OpeningPractice.tsx`, `frontend/src/styles/index.css`

**Interfaces:**
- Produces: `MoveList({ sans, outOfTheoryAt }: { sans: string[]; outOfTheoryAt: number | null })`
  — renders `<p className="line-moves">` with numbered moves (move the `numbered()` helper here
  and export it), `'Starting position'` when empty, and a `<span className="book-end">Out of theory</span>`
  divider before index `outOfTheoryAt` when `outOfTheoryAt < sans.length`.
- Produces: `OutOfTheoryTag()` — `<span className="out-of-theory-tag">Out of theory</span>`, in
  the same file.

- [ ] **Step 1: also-good in `onPieceDrop`** (phases `ask` and `wrong`, not `learn`): when
  `move.also_good.includes(uci)`: set `alsoGood = tried.san`, show the played position, add a
  blue `customSquareStyles` highlight on its from/to squares, and after 600 ms reset `fen` to
  `move.fen_before`; don't grade, don't change phase, return `true` so the piece moves. Clear
  `alsoGood` on the next drop. Render the message from Global Constraints with
  `className="attempt-alt"` (blue, add to index.css next to `.attempt-wrong`). No arrow (the
  arrow only shows in `learn`/`wrong`, unchanged).
- [ ] **Step 2: C4.** Compute `theirMove` only when `phase === 'learn' || phase === 'wrong'`.
  `ExplanationBox` is only rendered in those phases already; keep `hideTheirMove={!!theirMove}`.
- [ ] **Step 3: C5.** Replace the `line-moves` paragraph with `<MoveList sans={sansSoFar} outOfTheoryAt={line.out_of_theory_at} />`
  and add `<OutOfTheoryTag />` in the header after "N of M moves" when
  `line.out_of_theory_at !== null && index > line.out_of_theory_at`.
- [ ] **Step 4:** `cd frontend && npm run build` — PASS. In the browser (`make dev`, a course
  with a due line): an also-good move shows the blue message and the board resets with no
  arrow; a wrong move then shows "Why they played" and the explanation; the divider appears
  once the first non-theory move is played.
- [ ] **Step 5:** Commit `feat(openings): also-good moves, hidden their-move and theory marker in line review`.

### Task 5: Course board (C2, C4, C5 in `CourseView`)

**Files:**
- Modify: `frontend/src/components/repertoire/CourseView.tsx`

**Interfaces:**
- Consumes: Task 4 `MoveList`, `OutOfTheoryTag`, the `CourseStep` fields.

- [ ] **Step 1: also-good** in `onPieceDrop` when `step.known` (asked from memory) and
  `step.also_good.includes(uci)`: same behaviour and copy as Task 4 Step 1; `setRunClean` is not
  touched; `wrong` stays false. A step not known (shown with "Play X") keeps today's handling.
- [ ] **Step 2: C4.** Render `theirMove` (the `{(step.kind === 'theirs' || step.kind === 'yours') && theirMove}`
  line) only when `!drilling || wrong`. Outside a drill it stays as today.
- [ ] **Step 3: C5.** `<MoveList sans={…the sans lineSans builds…} outOfTheoryAt={step?.out_of_theory_at ?? null} />`
  in place of the `line-moves` paragraph, `<OutOfTheoryTag />` near the drill/progress line when
  `step && step.out_of_theory_at !== null && line.length > step.out_of_theory_at`.
- [ ] **Step 4:** `npm run build` PASS; browser: in a drill run an also-good move keeps the run
  clean ("Clean run" after the variation), and "Why they played" is hidden until a wrong move.
- [ ] **Step 5:** Commit `feat(courses): also-good moves, their-move after mistakes, theory marker on the course board`.

### Task 6: Course home, Review and Learn screens (C3) and docs

**Files:**
- Modify: `frontend/src/App.tsx` — under `/openings/:color`: `courses/:courseId` (home),
  `courses/:courseId/review`, `courses/:courseId/learn`
- Modify: `frontend/src/pages/OpeningsPage.tsx` — `CoursePage` becomes the home;
  new `CourseReviewPage`, `CourseLearnPage`; `OpeningsLayout` hides `OpeningsTabs` when
  `useMatch('/openings/:color/courses/:courseId/:screen')` matches
- Modify: `frontend/src/styles/index.css` (badge on the Review button)
- Modify: `CLAUDE.md` (Architecture: the also-good rule and `theory_line.py` in a line each;
  Project log entry), `specs/features/app-structure/navigation-home.md` (route table)

**Interfaces:**
- Home: `getCourseSummary(id)` as today; buttons
  `<button className="btn btn-primary">Review <span className="count-badge">{due}</span></button>`
  (disabled when `due === 0`) → `navigate('review')`, and Learn → `navigate('learn')`. Reads
  `location.state?.reviewed: number` to show "N variations reviewed. Nothing left to review in
  this course." (today's copy).
- Review: `<OpeningPractice isOwner courseId onEmpty={(n) => navigate('..', { relative: 'path', state: { reviewed: n } })} />`
  with the "Review · {course.name}" head and "Stop reviewing" (→ home, `reviewed: 0`).
- Learn: `<CourseView course onExit={() => navigate('..', { relative: 'path' })} />` under a
  "Learn · {course.name}" head.

- [ ] **Step 1:** Implement routes and pages; remove the old Review block + embedded Learn
  section from the home.
- [ ] **Step 2:** `npm run build` PASS. Browser: home shows two buttons with the due badge; the
  tabs are gone on `/review` and `/learn` and back on the home; a deep link to `/review` with
  nothing due lands on the home with the "Nothing left" note; browser Back works.
- [ ] **Step 3:** `uv run pytest` (full) and `make lint` — PASS, 0 errors.
- [ ] **Step 4:** Commit `feat(courses): separate Review and Learn screens` and the docs commit.
