# Phase 4 — Endgames: Requirements

Roadmap: [Phase 4](../../roadmap.md#phase-4--endgames) · Design: [design.md](design.md) ·
Tasks: [f1-tasks.md](f1-tasks.md), [f2-tasks.md](f2-tasks.md)

## Why

Club players lose a lot of points after the hard part is done: the endgame was won and became a
draw, or it was drawn and became a loss. In the owner's games (local backup, 2026-12-02), 46 of 61
analysed games reached an endgame, and in 13 of them the result was worse than the position:
6 draws lost, 5 wins lost, 2 wins drawn (10 of the 13 in blitz). The goal is to **convert winning
endgames and hold drawn ones that the player used to lose**, trained from those exact positions.

## Decisions already made (owner, 2026-12-05)

- **A run starts at the mistake, not at the start of the endgame.** The player plays from the
  position just before the move that cost the result, and the run stops once the result is
  secure, not at mate. Keeps a run inside the 10-minute session (mission).
- **One graded try per review.** The first run of a review grades the card right or wrong
  (FSRS through `srs_service.apply_answer`, like every other card). After a failed run the board shows where it slipped and the
  better move, and the player may replay as often as they like; replays never grade.
- **Explanation of the game's mistake, not of every replay.** Claude writes a short explanation
  of the wrong decision in the game, shown once per review after the graded try. Replays show no
  explanation.
- **The opponent runs on the server:** Stockfish, plus the Lichess tablebase at 7 pieces or
  fewer. No engine in the browser (Stockfish is GPL; Blundr stays MIT).
- **Two features, in order:** F1 *Missed endgames* (detection, types, explanations, conversion
  stats; nothing playable yet), then F2 *Play it out* (the play-out board, grading, replays, the
  Endgames ring).

## Scope

### F1 — Missed endgames

**R1 — How the game ended.** Blundr stores how each game ended (Lichess `status`: mate, resign,
outoftime, draw, stalemate, …), for new games and, once, for games already imported.

**R2 — Find missed endgames.** For each analysed game where the user reached an endgame
(`game_phase()` = "endgame"), Blundr finds the user's move that turned the expected result into a
worse one (win → draw or loss, draw → loss), when the game's actual result is also worse than the
expected result before that move.
- **R2.1** The expected result of a position comes from the engine evaluation, or from the
  tablebase when 7 or fewer pieces are on the board (exact, and wins over the engine).
- **R2.2** The search window starts at the user's last move before the endgame began, so a trade
  into a lost endgame counts.
- **R2.3** Games lost or drawn on time (`outoftime`) are left out: no item. They are counted
  separately in the stats (R5).
- **R2.4** At most one item per game: the first such move.
- **R2.5** Works on every analysed game, including those analysed before Phase 1 and new games as
  they are analysed.

**R3 — Ending type.** Each item gets one type from the material in its start position: pawn
(kings and pawns only), rook, minor piece, queen, rook and minor, other. Shown after solving,
never before (as with tactic themes).

**R4 — Explain the game's mistake.** Claude writes a short explanation of each item: what the
played move gave away and the idea behind the better move, grounded in the engine line and the
tablebase. Written once per item, in the background, through the Batches API.

**R5 — Conversion stats.** On the Endgames page (no longer "coming soon"): per month (in the
user's timezone), of the games that reached an endgame expected to be won, the % won; of those
expected to be drawn, the % drawn or won ("held"). Clock losses are counted and shown separately,
not in the rate. Below the chart, the list of missed endgames by type with the date and the
result.

### F2 — Play it out

**R6 — Endgame cards.** Each item gets one `endgame` card (type "convert" when the target is a
win, "hold" when it's a draw), scheduled by FSRS (`srs_service.apply_answer(card, correct)`: right = Good, wrong = Again) like every other card, counted against
`max_new_per_day` like tactics.
- **R6.1 No duplicates with Tactics** (owner, 2026-12-05): an item whose mistake is the same move
  as a missed or allowed tactic **with a named theme** (same game, same ply) gets no endgame card;
  the tactics trainer already drills it. It still counts in the stats and shows in the list,
  marked "Trained in Tactics". A tactic with no theme (the trainer's fallback: the opponent's
  best move after a big drop) doesn't count: the endgame card is the better lesson there. On
  production's first run, 4 of 7 items matched a themed tactic (dropped rooks, a pin, a
  back-rank mate) and 2 more only a no-theme one (among them a won rook ending let slip into
  stalemate), so 3 items get endgame cards.

**R7 — The run.** The player plays from the item's start position against the server.
- **R7.1** The opponent replies with the tablebase's best move (≤ 7 pieces) or Stockfish's.
- **R7.2** The run **fails** as soon as the player's move lands clearly in a worse result than the
  target (draw or loss when converting, loss when holding).
- **R7.3** The run **succeeds** when the game ends with the target or better (mate, stalemate,
  insufficient material, repetition), or when, after `ENDGAME_SECURE_MOVES` (10) of their own
  moves, the position is still clearly in the target result. Still winning but no longer
  clearly (the band between the win and draw thresholds) after 10 moves is a **fail** (owner,
  2026-12-05): keeping a won ending clearly won is the skill. A **hold** run fails after 10
  moves only if the position is clearly lost; the band never fails it (owner, 2026-12-05: a
  drawn position reading -95 one search and -105 the next must not fail correct play).
- **R7.4** After a failed run, the board shows the move where it slipped and the better move. A
  run that fails with no move to blame has no slip and blames none: the player's move was the
  engine's best at its position (the position was already worse: a slow slide through the band
  that no earlier move tripped, owner, 2026-12-06), or a convert run ended its 10 moves in the
  band. A move that is the best one never fails a run (as in detection); the run plays on.

**R8 — Grading and replays.** The first run of an item in a review session grades its card. After
it, the item's explanation (R4) and type (R3) are shown, and "Play again" starts an ungraded
replay with no explanation.

**R9 — Endgames ring.** A graded run counts toward a new Endgames ring on Home, with its own goal
in Settings (default 3).

## Out of scope

A full endgame course, composed studies, endgames from other people's games, Woodpecker sets of
endgames, explanations during replays, opponent endgame mistakes ("punish" side: the opponent
failing to convert against you needs no training).

## Done when

A player converts more of their winning endgames (R5's monthly rate rises), measured over about a
month of games after F2 ships.
