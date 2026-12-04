# Course Review and Learn, sound alternatives, theory

Five changes to opening courses (owner, 2026-12-04). Plan: `course-review-learn-plan.md`.

## Why

- Review marked d4 wrong in the Vienna Gambit (1.e4 e5 2.Nc3 Nf6 3.f4 exf4 4.e5 Ng8 5.Nf3 d6),
  while the course's own explanation called d4 "a touch stronger" than the course's 6.Qe2.
  Stockfish (depth 20): d4 +78, Qe2 +55, Bc4 +3. Both were within the 50 cp window of
  `recommend()`, and Qe2 won on score at the user's level. A sound move that isn't the course's
  shouldn't count as a mistake, and the course should prefer the engine's top move.
- The user wants to learn real theory, gambits included, as long as they aren't badly worse.
- Review and Learn share one page today (Review block above an always-open Learn board).
  Chessable-style: two buttons, two separate screens.
- Hints that aren't needed get in the way of recall: "Why they played …" shows on every
  opponent move in review today (#47).

## The changes

### C1. How a course picks the user's move (off the named line)

On the course's named line (the spine) nothing changes: the dataset's move, whatever the engine
says. Elsewhere, where the repertoire has no move yet, `recommend(candidates)` becomes:

1. **Allowed:** engine moves (from the stored top 4) within `COURSE_WINDOW_CP` (50) of the
   engine's best, or within `COURSE_THEORY_WINDOW_CP` (100) when the move is theory
   (`CandidateRow.theory`, i.e. `masters_service.is_theory()`).
2. **Default:** the engine's highest-ranked theory move within `COURSE_WINDOW_CP` (50) of the
   best; with none, the engine's top move. A theory move 50–100 cp behind is allowed (also good)
   but never picked over a clearly better move (owner, 2026-12-04, after the audit of the Vienna
   course: 4.g3 −55 would have replaced 4.d4 +21).
3. **Switch:** another allowed move replaces the default only when both have at least
   `COURSE_LEVEL_MIN_GAMES` (200) games at the user's level and it scores at least
   `COURSE_LEVEL_GAP` (0.05, i.e. 5 points) more there. Among several, the highest level score.
4. No engine moves: `None` (the caller's existing most-played fallback stays).

The masters fallback of the old rule is gone. Moves already in the repertoire stay; only new
picks change. The four values are settings (config + docker-compose).

### C2. Sound alternatives ("also good")

At every user move that is asked from memory, the moves allowed by C1 step 1 other than the
course move are "also good" (from stored engine lines only: never a new engine run; no stored
lines, no alternatives). A theory move ranked 5th or lower by the engine has no eval and isn't
one (accepted limit).

Playing one, on any board that asks a move from memory (line review, course drill runs, a
course step marked known):

- the move shows briefly with a neutral (blue, not red) square highlight and the text
  "{san} is a good move, but not this course's. Find the course move.";
- the board goes back to the position before it; the course move is **not** revealed (no
  arrow, no name, no explanation);
- the card stays ungraded. Then the course move: right. Another also-good move: the same
  message again. Any other move: wrong as today (graded wrong, course move and explanation
  shown);
- a drill run with only also-good detours is still clean.

A move shown to learn (arrow, "Play X") keeps today's behaviour.

### C3. Review and Learn as two screens

- Each course in the colour page's "Your courses" list has two buttons: **Review** with the due
  count as a badge (disabled at 0) and **Learn** (owner, 2026-12-04: the course home in between
  was one click too many). `/openings/:color/courses/:courseId` only redirects to the colour page.
- `…/courses/:courseId/review`: line review of this course (`OpeningPractice` with
  `courseId`); "Stop reviewing", or nothing left, goes back to the colour page.
- `…/courses/:courseId/learn`: the course board (`CourseView`), its exit back to the colour page.
  A newly started course opens here.
- On both, the "With White / With Black" tabs are hidden.

### C4. "Why they played …" only after a mistake

In line review and in course drill runs, the opponent move's explanation (`their_move`) is not
shown, neither in its own box nor inside the explanation box, until the user plays a wrong move
(not an also-good one) at the reply. A move shown for the first time (Learn, or a new move in
review) keeps showing it, as today.

### C5. "Out of theory" marker

The first move of a line, either side's, that isn't theory (`is_theory()` at its position) is
where the line leaves the book: `out_of_theory_at`, its 0-based ply index, null when every move
is theory. The server sends it with a line (`LinePractice`) and with a course step (computed
over the moves played so far, `line`).

- Move list under the board: a divider with "Out of theory" before that move, once it has
  been played.
- Panel header: an "Out of theory" tag while the moves played reach past it.

Marked once, not per move: a line that drifts back into a known position stays marked.

## Not in scope

Adding the user's own moves to a course from review; re-picking moves already learned; running
the engine for more than 4 lines; the Tactics side.

## Approaches considered

- Theory first, inside 50 cp only (A) vs. a wider window for theory (B): owner chose B, gambits
  that aren't badly worse are worth learning.
- Level score first (old rule) vs. engine first with a switch on a clear level gap: owner chose
  engine first, playing the best move prepares for stronger opponents.
- Also-good moves: reveal the course move vs. reset and ask again: owner chose reset, without
  revealing it.
- Review/Learn as view state on one page vs. routes: routes, as the rest of the app navigates.
