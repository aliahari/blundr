# Tactics: teach first, then quiz

Owner request (2026-12-06). Today a new tactic is served straight away as a plain puzzle, and the
explanation only shows after solving. The owner wants a missed or allowed tactic to be *taught*
the first time it appears: a card that explains why the game move was wrong and what was better.
After that it's a plain puzzle, and if the player repeats the move they played in the game, the
teaching card shows again. Decisions marked *(call)* are the planner's.

## Why

- The player already got this position wrong once, in their game. That game move was their
  attempt; what they need first is the explanation, not a second blind try.
- It's how openings already work: a new course move is shown with its explanation first, and
  explanations only come back after a wrong move.
- Repeating the exact game move is the clearest sign the lesson didn't stick, so that's when the
  full explanation comes back. Any other wrong move gets a shorter answer.
- The theme chip under "Solved. 27. Bc6" reads as if it describes the solution, but on avoid and
  spot cards it names the opponent's tactic (owner question, 2026-12-06).

## Goals

1. **T1, teaching card.** The first time a tactic item (a `missed` or `allowed` tactic, all its
   cards together) comes up in review, it is served as a teaching card, not a puzzle. Nothing is
   graded. "Got it" introduces the item's cards, so the first quiz is tomorrow.
2. **T2, quiz.** From then on, the cards are the plain puzzles they are now. On a `find` or
   `avoid` card's first move, playing the game move (`played_uci`) shows the teaching panel. Any
   other wrong move keeps today's flow, plus a "Why?" link that opens the panel.
3. **T3, theme chip.** On `spot` and `avoid` cards the chip says it's the opponent's tactic.

## Non-goals

- No change to detection, card types, grading or FSRS. Taught items get no `ReviewLog` row.
- Woodpecker is unchanged: no teaching card, no panel on a repeated game move (it's a speed drill
  with nothing graded).
- No direct Claude calls: a tactic whose explanation isn't written yet is taught with today's
  rule-built text.

## Anti-goals

- A quiz card must still be a plain puzzle: no explanation, card type, opponent or game move
  before the first move is answered (R3.5). This was the tactics-polish anti-goal; it now covers
  quiz cards only. A teaching card shows everything.
- A teaching card must not use up more than one new-item slot, and its item's first quiz must not
  use a second one.
- An item that has already been answered (any card has a `ReviewLog`) is never taught: it goes on as
  a quiz.

## T1: teaching card

**When.** `GET /reviews/tactic` picks a card as today. When that card's item is *fresh* (every
card of the tactic has `last_reviewed_at` NULL, which is what puts it in the new-item part of the
queue), the payload has `teach` set. Fresh items come after due seen cards, and only within
`max_new_per_day`, as today. Existing never-answered tactics are taught too; the daily new-item
limit keeps that to a normal day's intake *(call)*.

**One teaching card per tactic**, whatever card the queue picked (an `allowed` tactic's `spot` and
`avoid` cards are taught together).

**Payload.** `TacticPractice.teach: TacticTeach | None`:

| field | meaning |
|---|---|
| `outcome` | `"missed"` or `"allowed"` |
| `fen` | the position before the user's game move (`fen_before`), user to move |
| `played_uci`, `played_san` | the game move |
| `better_uci`, `better_san` | `missed`: the winning move (`best_uci`); `allowed`: the safer move (`best_uci`/`best_san`) |
| `line` | `[{uci, san}]` to step through from `fen`: `missed`: the winning line; `allowed`: the game move, then the opponent's winning line |

`TacticPractice` also gains `played_uci` (for T2). `ai_explanation`, `themes`, `explanation`,
game and opponent fields are as today.

**Display** (`TacticLinePlayer`, review mode, when `t.teach` is set; replaces the puzzle):

- Board at `teach.fen`, oriented to the user's colour, not movable. Two arrows: the game move in
  red, the better move in green.
- Heading: `missed` → "You missed a tactic"; `allowed` → "Your move allowed a tactic".
- ◀ ▶ buttons (and the arrow keys) step through `teach.line`, drawing each move; the start
  position shows the two arrows again.
- Text: with `ai_explanation`, the two parts, *Your move in the game* first, then *The better
  move* (`missed`) or *Their tactic* (`allowed`: `best_move` explains the opponent's win;
  `your_move` already names the safer move) *(call: the mistake first, it's what the card is
  about)*. Without it: today's `gameNote` + `explanation` sentence.
- Theme chips per T3 (`allowed`: "Their tactic: Fork").
- Game link (as today). No history strip: nothing has been answered yet.
- One button, **Got it**: posts `POST /reviews/tactic/{tactic_id}/taught`, then loads the next card
  (with `after` = this tactic, as today). If the post fails, show the error and keep the card.
- No training ring run is posted *(call: the ring counts items played, and nothing was played)*.

**`POST /reviews/tactic/{tactic_id}/taught`** (user's tactic only, else 404). Idempotent:
- sets `Tactic.taught_at = now` if NULL (new nullable DateTime column);
- for each of the tactic's served cards with `last_reviewed_at` NULL: `last_reviewed_at = now`,
  `due_at` = tomorrow's start (UTC midnight, like `course_service.introduce`). No `ReviewLog`, no
  FSRS fields (the first answer schedules the card from scratch).
- returns `{"due_at": ...}`.

**Quota.** `_items_started_today` counts a tactic as started today when its `taught_at` is today
(UTC date, as the function does now), and leaves out the `ReviewLog`-based count for cards of a
tactic with `taught_at` set, so the first quiz tomorrow isn't counted as a second new item (the
way course-introduced cards are left out today).

## T2: quiz

Today's puzzle flow, with these changes in review mode only (Woodpecker: none):

- **Repeated game move.** On the first asked move of a `find` or `avoid` card, if the move played
  is `t.played_uci`: graded wrong as now, and the panel shows "That's the move you played in the
  game." followed by the teaching panel (the two explanation parts, or the fallback text), above
  today's "The move here is X. Play it to go on." The board flow doesn't change.
- **Other wrong move.** Today's text, no explanation.
- **After solving.** No explanation, unless it was shown during this run (the game move
  replayed) *(call, 2026-12-11: the explanation is written about the game — the move played
  there and the reply to it — so in the puzzle it often didn't fit; the teaching card shows it,
  and the Analyse board covers why another move fails. The "Why?" link is gone; Woodpecker
  doesn't show it either)*. Theme chips, game link, history strip, Next and Analyse as today.
- `spot` cards have no game move of the player's to repeat, so they never show it.

## T3: theme chip

In the theme chips of a `spot` or `avoid` card (quiz, after solving) and of an `allowed` teaching
card, every label is prefixed "Their tactic: " ("Their tactic: No clear theme", "Their tactic:
Fork"). `find` cards and `missed` teaching cards keep the plain label.

## Left to the builder

CSS of the teaching card (follow the practice panel); exact wording of the headings within the
above; whether the stepper reuses `TacticLinePlayer`'s board or a small component of its own.
