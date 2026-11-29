# Opening courses

Status: design approved in conversation 2026-11-28; plan in
[opening-course-plan.md](opening-course-plan.md). Added by the owner 2026-11-29: shorter
three-part explanations (The explanation) and two clean runs of each new variation (Two clean runs
before the next variation).

## Why

The point of opening preparation is to know what players at your level actually play, and be ready
for it. Today that takes two separate chores: the builder asks you to pick a move in one position at
a time, and only later, behind a button, do you practise the result. The owner wants to learn an
opening the way a course teaches it (the reference was a Chessbook-style course): pick an opening by
name, and on your turn be told what to play and why, play it, see the opponent's reply, carry on.

## What it is

You pick an opening by name, say the Vienna Gambit (1.e4 e5 2.Nc3 Nf6 3.f4). Blundr turns it into
a course: a set of **variations** built from the replies players at your rating make, likeliest
first, down to a depth you choose. You play through each variation on the board:

- **Your turn:** the panel to the right of the board says which move to play and why, with an arrow
  on the board. You play it. If you'd rather play something else, "Other options" lists the
  alternatives and you can swap; the course then continues from your move.
- **Opponent's turn:** their reply plays itself; the panel says how often it comes up at your level.
- **End of a variation:** if you learned a new move in it, you play it again from the start, twice
  without a mistake (below). Then "Variation 2 of 5", on to the next.

Every move you learn in a course becomes part of your repertoire, with its review card. Reviewing
later is the existing line practice (Learn → Openings), which gets the same side-panel layout.

## Goals

- Learn a named opening start to finish without picking positions one by one.
- Cover what players at your level actually play, including replies that leave the named line
  (2...Nc6 and 2...Bc5 in a Vienna course, not only 2...Nf6).
- Know why each of your moves is played, at the moment you play it.
- Go deeper later: a finished course can be extended to a greater depth (move 8, 10, 12) and picks up
  where it stopped.

## Non-goals

- Courses written by hand or curated lines; the moves come from data (explorer, engine, masters).
- Sharing courses between users.
- A new review system: courses feed the existing cards and line practice.

## Anti-goals (a failure even if it works)

- The course silently overwriting moves you already chose in your repertoire.
- Waiting on a spinner at every move.
- A course that only follows the named line and leaves you unprepared for the common alternatives.

## Choosing an opening

On a colour's page (White / Black), a **Learn an opening** section:

1. **Suggested for you** (up to 5 cards): the opening families you reach most often in your own games
   as that colour. A family is the part of the Lichess name before the colon ("Vienna Game" for
   "Vienna Game: Vienna Gambit"). Each card shows how many of your games reach it and how much of it
   is already prepared ("Vienna Game · 34 games · 20% prepared"). Clicking a card opens the family's
   named lines (the family's own position first), as in search.
2. **Search** over all ~3,400 named lines of the Lichess chess-openings dataset (already in
   `app/data/chess-openings/`, columns `eco`, `name`, `pgn`). Typing "vienna" lists Vienna Game,
   Vienna Gambit, Vienna: Frankenstein-Dracula, …

Any named line can be learned from either colour: a Sicilian course on the White page prepares you
to face the Sicilian. *(Builder's call:)* the opponent's spine moves aren't forced, but the first
variation follows the whole spine, and at each opponent position the spine's reply comes first
among the variations, so the named line is what you learn first and the rest follows by likelihood.

### Conflicts with your repertoire

If a move on the named line differs from a move already in your repertoire (you answer 1...e5 with
2.Nf3, the course plays 2.Nc3), the course asks before it starts: "This course plays 2.Nc3 instead
of your 2.Nf3. Replace it? 23 of your moves below 2.Nf3 would be removed." The count is what the
builder's `_prune` would delete (every repertoire move the new tree no longer reaches, with its cards
and history), worked out before asking. Yes replaces it; No cancels the course. Nothing changes
without a yes. *(Builder's call: show the count rather than keep orphaned moves, because orphaned
moves can't be practised as lines anyway.)*

## What a course covers

- **The spine:** the moves of the named line. Your moves on it are fixed for this course (no swap
  offered on spine moves; picking a different line is picking a different course).
- **The entry point:** the first position on the spine whose name belongs to the chosen opening's
  family. For the Vienna Gambit that's after 1.e4 e5 2.Nc3 ("Vienna Game"); for the Najdorf
  (as Black) it's after 1.e4 c5 ("Sicilian Defense").
  - Before the entry point the course follows the spine only (1...c5 is not part of a Vienna course).
  - From the entry point on, every opponent reply players at your level make is in scope, not just
    the spine's (2...Nc6, 2...Bc5, and 3...exf4 / 3...d5 after 3.f4).
- **Your moves off the spine:** your repertoire move if you have one; otherwise Blundr's
  recommendation (below), which you can swap.
- **Depth:** "up to move N". A course starts at the colour's depth setting
  (`users.depth_white/black`), raised to at least the spine's last move number. Each course keeps
  its own depth, any even number from 4 up to 20 (or the spine's length if longer). *(Builder's
  call: the 4–12 choices stay for the colour setting; courses go further because "go deeper" asks
  for it, and the rarity floor keeps it finite.)*
- **Rarity floor:** a position is in scope when you'd reach it in at least 1 in 100 games that reach
  the entry point, at your level. *(Builder's call, flagged: relative to the entry point, not to all
  your games as the builder's floor is, so a course on a rarer opening still has variations.)*
- **Going deeper:** when every variation is done, the course offers "Go deeper: up to move N+2".
  That raises the course's depth and the course continues with the new variations; nothing already
  learned repeats except as the route to new moves.

## Variations, and the order they come in

A variation is one path from the start to the end of the course's scope (depth N, or where the
rarity floor ends it). The server hands them out one at a time:

- **Next variation:** the path to the shallowest, then likeliest, position in scope that isn't
  learned yet (the builder's gap order, restricted to the course), then extended along the
  likeliest opponent replies to the course's depth.
- **"Variation k of n":** n is the number of leaf paths the course has at its depth; k counts those
  fully learned. Both can grow while the course is played (more explorer data arrives, or you swap a
  move), so the count is "so far" and the UI doesn't promise it's final.
- **Moves you already know** on the way to new ones are still played by you, quickly: no explanation
  unless you get one wrong (same as line practice). The opponent's moves play themselves.

## Two clean runs before the next variation

A variation in which you learned at least one new move (a "yours" step that wasn't `known`) isn't
finished when you reach its end. You play it again from the start, as a drill:

- Your moves: no arrow, no explanation, no "Other options" (as for moves you already know).
- Opponent moves play themselves, as in the course.
- A wrong move snaps back and shows the right one with its explanation ("Not this one — play …");
  you then play it and the run continues to the end, but that run doesn't count.
- You need **two clean runs in a row** (no wrong move). A run with a mistake resets the count to 0.
  *(Builder's call, flagged: "in a row" read from "at least two times without the mistake".)*
  The panel shows "Replay 1 of 2".
- Only then does the course hand out the next variation. "Variation k of n" doesn't change during
  the drill (the moves already count as learned).
- The drill is kept on the server, so leaving and resuming the course resumes the drill.
- Drill runs don't grade cards or write `ReviewLog`; scheduling stays with line practice.
- A variation made only of moves you already knew (one you'd learned in the builder, say) is not
  drilled.

## Your move: the recommendation and the swap

**Recommendation** at a user-turn position (off the spine, not yet in your repertoire):

1. Candidates: Stockfish's top moves (`engine_lines`, up to 4) within 50 centipawns of the best.
2. Among those, the move that scores best at your level (`level_score`, explorer), counting only
   moves with at least 50 games at your level.
3. Without enough explorer data: the most-played master move among the candidates.
4. Otherwise: the engine's best move.

**Swap:** "Other options" lists the candidates the builder already computes (`_candidates`, with
level share and score, master games, engine rank). Choosing one makes it your repertoire move for
that position (same effect as a pick in the builder) and the course continues from it. A swap away
from a move already in your repertoire is asked first, as in Conflicts.

## The explanation

Each of your moves shows, in the side panel:

- **Claude's explanation** (`opening_explanations`, owner text first, as today) when there is one.
  **Shorter, in three parts (owner, 2026-11-29),** each one or two sentences, about 60 words in all:
  1. **Their move:** what the opponent's last move does: its idea, threat or what it gives up.
     Empty when there is no opponent move yet (1st move as White).
  2. **Why <your move>:** why your move answers it.
  3. **The plan:** what you are aiming for over the next few moves.

  **Their move on their turn (owner, 2026-11-29, `PROMPT_VERSION` 3):** "Their move" says why
  the opponent played it and what they aim for next, without giving away your answer. It's shown
  as "Why they played 3...Nf6" when the reply plays itself, and stays while you find your move
  (moves you know and drills included), in courses and in line practice. It comes from an
  explanation of the position the reply reaches (your own reply's first), so it needs no
  explanation of its own.

  **Why this move among the alternatives (owner, 2026-11-29, `PROMPT_VERSION` 4):** Claude is
  given the other moves worth considering (Stockfish's cached top moves with their evals, then
  the named lines' other moves) and "Why <your move>" says why it's chosen over one or two of them.

**Explanations for the whole course (owner, 2026-11-29):** starting or resuming a course, and "go
deeper", queue an explanation for every move the course will teach that has none yet
(`explanation_requests`), walking all its variations with the moves the step would choose. The
batch worker writes them at half price, usually within minutes; after "go deeper" only the new
moves are queued, as the others are explained already. The direct calls for your next 4 moves
stay, so the moves you are about to play don't wait for the batch.

  This replaces today's plan / why / pawn structure for every explanation, not only in courses:
  it's one prompt (`PROMPT_VERSION` 2). The old explanations Claude wrote are rewritten by the
  batch worker (half price) and keep showing until their replacement arrives. Owner-written text is
  never rewritten; it keeps its old parts until the owner edits it in the new form.
  *(Builder's call, flagged: explanations are shared per (position, move), so a position reached
  by transposition gets the "their move" text of whichever line it was written for. The prompt
  asks Claude to describe the opponent's move by what it does in the position, which mostly holds
  either way.)*
- **Until it exists:** a short line built from the numbers, e.g. "Engine's top move. Scores 58% at
  your level, played in 41% of games." It is replaced by Claude's text when that arrives (the panel
  re-checks when you return to that move; no live push needed).

Each opponent reply shows how often it comes up at your level ("3...exf4 — 41% at your level").

**Getting explanations in time** *(builder's call, flagged for cost)*: today explanations are
written in batches (half price, minutes to hours). A course needs them sooner, so the course's
prefetch requests explanations for the next few recommended moves with direct API calls
(`create_with_fallback`, full price). They are stored as ordinary shared `opening_explanations`
rows, so each (position, move) is paid for once across all users. The batch worker continues to
handle everything else. **Budget (owner, 2026-11-28):** only moves within the user's next ~4 turns
in the course are requested, and at most 200 direct calls a day across the app
(`COURSE_EXPLANATIONS_PER_DAY`, a new setting, also added to `docker-compose.yml`); past the cap the
move gets the number-based line and goes to the normal batch. With `ANTHROPIC_API_KEY` empty there are only the number-based lines.

## Speed: preparing ahead

Built step by step (approach 1 below): the board asks the server for one step at a time. A per-user
background job (an extension of `builder_prefetch`) works a few moves ahead of the user within the
course: explorer data for upcoming opponent positions, engine lines and the recommendation for
upcoming user positions, and the explanations above. Explorer requests stay one at a time per user
with the existing 60 s back-off on a 429; the engine stays `wait=0` so game analysis keeps
priority. If the user outruns the job, a step waits on the explorer up to the builder's 3 s budget,
then falls back to master games, as the builder does.

## Layout

The board on the left, a panel on the right (stacked under the board on narrow screens):

```
┌──────────────┐  ┌──────────────────────────────┐
│              │  │ Vienna Gambit                │
│    board     │  │ Variation 2 of 5   ▓▓▓░░░░   │
│              │  │ 3...exf4 — 41% at your level │
│              │  │ Play 4.e5: the knight on f6  │
│              │  │ has to move …                │
│              │  │ [Other options]              │
└──────────────┘  └──────────────────────────────┘
```

The same panel layout is used by line practice (`OpeningPractice.tsx`), replacing its explanation
under the board.

## Data

- **New table `opening_courses`:** `id`, `user_id`, `color`, `name`, `eco`, `spine_uci` (the named
  line's moves, space separated), `entry_ply`, `depth`, `created_at`, `finished_at` (null until all
  variations at the current depth are learned; cleared on "go deeper"), `drill_uci` (nullable:
  null = no drill; `""` = the current variation has a new move, its line not reached yet; else the
  variation being drilled, space separated) and `drill_clean` (clean runs in a row so far). Unique on
  (`user_id`, `color`, `spine_uci`): picking the same opening again resumes it.
- **Repertoire moves:** a move learned in a course is a `RepertoireMove` with `source = "course"`
  and a card made with the existing `_add_card`. "Learned" = the move is in the repertoire and the
  course has shown it once; that first showing counts as the card's introduction, so line practice
  doesn't treat it as brand new again. *(How exactly: builder's call; e.g. a first `ReviewLog`
  entry graded "good".)*
- **Daily load (owner, 2026-11-28):** course cards don't count against `max_new_per_day`. Their
  first reviews are spread over the following days, about 15 a day per user (first-due dates
  assigned when the cards are made: tomorrow until 15 are due that day, then the day after, …).
- **No progress table:** what's learned is read from the repertoire, so a move picked in the old
  builder counts as learned in a course too.
- The opening names with their move sequences are read from the dataset files into memory at
  startup (the `opening_names` table keys names by position only and has no moves).

## Approaches considered

1. **Step by step, prepared ahead (chosen).** One server step at a time; a background job prepares
   the next few. Starts immediately, a swap just sends the course down a new path, reuses the
   builder's prefetch. Cost: a step can take 1–3 s if the user outruns the job; explanations may lag,
   covered by the number-based line.
2. **Build the whole course first.** Nothing loads mid-course, but the explorer's one-request-at-a-
   time limit means minutes of waiting per course, and every swap makes part of it stale.
3. **Course logic in the browser over `/explore`.** Little backend work, but the recommendation rule
   would live in TypeScript apart from the Python that schedules cards, and `/explore` returns more
   than a step needs, so steps are slower.

## What happens to the existing builder

The course replaces the position-by-position builder as the way to build a repertoire from the
colour page: the colour page's "Build" entry and the "Next unprepared position" button go. The
builder's code (walk, explorer, prefetch, candidates, and the `/next` endpoint, which other code and
tests use) stays; the course runs on it. The navigator and the overview graph stay reachable ("See
your repertoire") for looking around and editing single moves. The colour page's % complete keeps
using the colour's depth setting, not any course's.

## Left to the builder

- Exact copy, the progress bar's look, animation timings.
- How "Other options" is shown (dropdown, list, modal).
- How many moves ahead the prefetch works (start around 4 user moves and 6 opponent replies, as the
  builder's prefetch does).
- How suggestions count "games that reach" a family when a game passes through several named
  positions (deepest named position of the family within the first 20 plies is a fine rule).
