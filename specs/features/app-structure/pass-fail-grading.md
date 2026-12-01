# W1 — Right/wrong answers, no grade buttons

Part of [app-structure](requirements.md) (decision 7). Start after tactics PR #57 is merged.

## Design

**Today:** `srs_service.apply_grade(card, grade)` takes `"again" | "good" | "easy"` (SM-2
quality 2/4/5). A fail resets the streak, comes back in 10 minutes, and lowers the ease; "easy"
raises it. `POST /reviews/{card_id}` takes `{grade}` (`AnswerRequest`, pattern
`^(again|good|easy)$`) and writes a `ReviewLog(grade=…)`. The frontend shows grade buttons in
`OpeningPractice.tsx`, `LineReview.tsx`, `ReviewPanel.tsx` (whatever remains after #57) and the
tactics trainer (`TacticsPractice.tsx`, from #57).

**After:**
- `apply_answer(card, correct: bool, now=None) -> ReviewCard` replaces `apply_grade`.
  - correct → SM-2 quality 4 (1 day, then 6, then `interval × ease`), `repetitions += 1`; ease
    unchanged.
  - wrong → `repetitions = 0`, `interval_days = 0.0`, `ease = DEFAULT_EASE` (2.5),
    `lapses += 1`, `due_at = now + AGAIN_DELAY` (10 minutes).
- `POST /reviews/{card_id}` body `{"correct": bool}`. `ReviewLog.grade` keeps its column and
  stores `"good"` / `"again"`, so history and analytics stay readable.
- Course "introduced" cards (`last_reviewed_at` set, no `ReviewLog`) are unaffected.
- UI: the answer is sent as soon as the move is played. Right: brief confirmation, the line goes
  on. Wrong: the right move is shown (as today) and the line goes on; no buttons in either case.

## Tasks

### Task 1: Backend

**Files:** `app/services/srs_service.py`, `app/models/schemas.py` (`AnswerRequest`),
`app/routes/reviews.py`, any other caller of `apply_grade` (grep), tests:
`tests/test_srs_answers.py` (new) and existing tests that post grades (grep `"grade"` in `tests/`).

**Interfaces:** `apply_answer(card: ReviewCard, correct: bool, now: datetime | None = None) ->
ReviewCard`; `DEFAULT_EASE = 2.5`; `AnswerRequest(correct: bool)`.

- [ ] Write failing tests in `tests/test_srs_answers.py`:
  - `test_correct_ladder`: a new card answered right 4 times → intervals 1, 6, 15.0, 37.5; ease 2.5.
  - `test_wrong_resets`: a card at reps 3, interval 15, ease 2.18, lapses 1 → after wrong: reps 0,
    interval 0, ease 2.5, lapses 2, `due_at == now + 10 min`.
  - `test_answer_endpoint_logs`: `POST /reviews/{id}` with `{"correct": false}` → 200, one
    `ReviewLog` with `grade == "again"`; `{"correct": true}` → `"good"`.
  - `test_old_grade_body_rejected`: `{"grade": "easy"}` → 422.
- [ ] Run `uv run pytest tests/test_srs_answers.py -v` → FAIL.
- [ ] Implement; delete `apply_grade` and `GRADE_QUALITY` once nothing uses them; update the tests
  that posted grades.
- [ ] `uv run pytest` and `make lint` → pass, 0 errors.
- [ ] Commit `Reviews: right or wrong, no grades (wrong starts the card over)`.

### Task 2: Frontend

**Files:** `frontend/src/services/api.ts` (`answerCard(cardId, correct: boolean)`),
`frontend/src/types/index.ts` (drop `ReviewGrade`), every component that calls `answerCard`
(grep).

- [ ] Change `answerCard`; remove the grade buttons and their state; send the answer when the move
  is played (right or wrong).
- [ ] `cd frontend && npm run build` passes.
- [ ] Check in the browser (`make dev`): a tactic line with one right and one wrong move, and an
  opening line; no grade buttons appear, a wrong move shows the right one and the line continues.
- [ ] Commit `Frontend: no grade buttons`; PR against `main` with auto-merge on.

### Task 3: Notes

- [ ] CLAUDE.md: the `srs_service` bullet (right/wrong, wrong starts over) and a project-log line.
