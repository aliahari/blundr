# Phase 3 — Tactics: Requirements

Roadmap: [Phase 3](../../roadmap.md#phase-3--tactics) · Design: [design.md](design.md) ·
Tasks: [tasks.md](tasks.md)

## Why

Blundr trains "blunders" today: any move that cost 25+ points of win chance. That mixes three
different things (a tactic you walked into, a tactic you didn't play, and slow non-tactical
collapses), names none of them, and misses tactics you skip while already winning. The owner wants
a **tactical trainer built from the tactics in their own games**, in both directions:

- **Allowed:** your move let the opponent play a tactic you didn't see coming (whether or not they
  played it).
- **Missed:** you had a tactic against your opponent and played something else.

Each is filed under a named theme, so patterns show (mission belief #2) and practice can target the
weakest ones.

## Decisions already made (owner, 2026-11-30)

- **Tactics replace Blunders.** There is no separate blunder trainer any more. The Learn tab
  "Blunders" becomes "Tactics", and every flagged mistake is filed under a theme.
- **Hanging piece is a theme**, next to fork, pin, skewer and the rest. It covers both leaving a
  piece en prise and not taking one.
- **Missed tactics count even when you're already winning.** +3, a fork for +8 on the board, you
  play a quiet move and win anyway: that is a "missed" card.
- **Detection: stored data → deeper check → our own rules** (design D2–D4). Not a full multi-line
  scan of every position, and Claude doesn't name themes.
- **Licence stays MIT and the code stays private.** Theme detection is written from scratch.
  Lichess's tagger (`lichess-puzzler`, AGPL) may be read for what each theme means, never copied
  or ported. The Lichess puzzle database is CC0 and can be used freely (test oracle).

## Scope, in order

Two features, shipped in this order (a third, practice by theme, was dropped). Only the first is designed in detail now; the others get
their design when they're next (as Phase 2's sub-features did).

### F1 — Tactics trainer *(designed in [design.md](design.md))*

**R1 — Find tactical moments.** For each of the user's moves, Blundr finds:
- **R1.1 Missed:** a tactic was available to the user and they didn't play it.
- **R1.2 Allowed:** the user's move gave the opponent a tactic.
- **R1.3 Found:** a tactic was available and the user played it. Not trained, but counted, so a
  miss *rate* per theme exists (the phase's "done when").
- **R1.4** "A tactic" means the best move is worth at least **2 pawns** more than the alternative
  (the played move for missed/allowed; for found, the position before the opponent's mistake),
  with evals clamped to ±10 pawns, or a forced mate. Nothing is flagged when the position is still
  clearly lost after best play (≤ −3 for the user).
- **R1.5** Works on every analysed game, including those analysed before Phase 1 (which lack
  stored evals) and new games as they are analysed.

**R2 — Name the theme.**
- **R2.1** Each moment gets zero or more themes from the v1 list: hanging piece, fork, pin,
  skewer, discovered attack (incl. discovered check), double check, back-rank mate, mate (other
  short mates), promotion, trapped piece, removing the defender; and, added by the owner on
  2026-11-30, the remaining Lichess motifs: deflection, attraction, clearance, interference,
  intermezzo (zwischenzug), x-ray attack, quiet move. Every theme on the list is held to R2.2;
  the ones that miss it are disabled, not shipped.
- **R2.2** A theme ships only if its rule reaches **≥ 90% precision** on a labelled sample of the
  Lichess puzzle database. Better untagged than mislabelled ("honest analysis").
- **R2.3** Moments with no theme are kept as **"No clear theme"** and train as today.
- **R2.4** Each moment gets a one-line explanation in words from the rule that tagged it
  ("Nf7 forks the king and the queen"). Untagged ones say what the engine line wins.

**R3 — Train it, move by move.**
- **R3.1 Missed → "find"**: play your side, find the tactic. Every one of your moves in the line is
  its own step (card), as in openings; opponent replies play automatically.
- **R3.2 Allowed → "spot"** (play the opponent's side and find their tactic, every step) **and
  "avoid"** (find a safe move instead of the one you played; one step). No avoid card when the
  same move was also a missed tactic: the find card already drills that position; older ones
  are deleted with their history (2026-12-05).
- **R3.3** Any move the engine rates as good as the solution is accepted (design D5), not only the
  engine's first choice.
- **R3.4** A review plays the line from the start and grades only the due steps (same as line
  practice); a wrong move shows the right one and the line continues. *From 2026-12-01, grading is
  right/wrong with no buttons ([app structure](../app-structure/pass-fail-grading.md)).*
- **R3.5** The theme is shown **after** the position is solved (showing it first is a hint).
  So are the card type (find / spot / avoid), the opponent and the move played in the game:
  before solving, the board says only which side is to move (2026-12-05).

**R4 — Your weak themes.**
- **R4.1** The Tactics tab shows themes ranked by how often you miss or allow them: missed,
  allowed, found, and miss rate (missed / (missed + found)).
- **R4.2** A theme only appears once it has come up **3+ times** (patterns, not single mistakes).

**R5 — Carry over what exists.**
- **R5.1** Existing blunder cards keep their SM-2 state and review history, re-filed as tactic
  cards. No card is reset.
- **R5.2** The blunder "punish" cards of what turns out to be a *missed* tactic (playing the
  opponent's refutation of your quiet move) no longer make sense; they stop being served, and
  their history stays.
- **R5.3** The Dashboard's blunder-rate chart keeps working, unchanged, so Phase 1's history stays
  comparable.
  *Superseded 2026-12-01 ([app structure](../app-structure/requirements.md)): Home shows tactical
  mistakes per 100 moves instead, and "blunder" leaves the UI.*

**Acceptance (F1)**
- On a fixture game with a missed fork while at +3, a "missed / fork" moment exists with a find
  card; the old rule flags nothing there.
- On a fixture game where the user hangs a knight, an "allowed / hanging piece" moment exists with
  spot and avoid cards.
- After the migration, every blunder card with reviews is either a tactic card with the same
  ease/interval/due date and ReviewLog rows, or (R5.2) unserved with its rows intact.
- Each shipped theme has a precision test against the puzzle sample.

### F2 — Practice by theme, fill-in puzzles *(dropped, owner, 2026-12-04)*

Not built. In a real game nothing says "look for a fork", and themes come mixed. A session of
one theme hands the player the clue they must find on their own, so it trains recognition the
game never asks for. Tactics are trained mixed, the theme is named only after solving (as F1
already does), and every position comes from the player's own games, so no Lichess puzzles fill
in. Weak themes stays a view of where you miss, not a way to pick what to train. F3 keeps its
name so earlier references still match.

### F3 — Woodpecker drills *(designed in [woodpecker.md](woodpecker.md))*

- Pick a fixed set (a month, your most recent misses, your openings), solve it all, repeat it
  faster; track time and accuracy per position and cycle.
- **Sets are never chosen by theme** (owner, 2026-12-04), for the reason F2 was dropped: a real
  game gives no clue, so a set mixes themes and a position's theme is shown only after solving.
- Settled 2026-12-04 and designed in [woodpecker.md](woodpecker.md): sets of 25 / 50 / 100
  (default 50), a soft target of half the previous cycle's solving time, done at ≥ 90% right
  and under 10 s a position, attempts logged apart from SM-2, tactics only (openings later).

## Out of scope

- An endless puzzle feed, a puzzle rating, or generic puzzles of any kind (F2 dropped).
- Themes beyond the v1 list (overload, sacrifice, zugzwang, named mate patterns…) — added later,
  each only once its rule passes R2.2.
- Tactics in opponents' moves that had nothing to do with the user's play.
- Claude-written tactic explanations (R2.4's rule text covers v1).

## Done when

A player's miss rate goes down for the themes they miss most (R4's numbers, over about a month).
