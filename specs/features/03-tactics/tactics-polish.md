# Tactics polish: Claude explanations, spacing, review history

Owner request (2026-12-05), three changes to tactic training. The owner asked to skip the
design questions ("just dive in"), so the calls below marked *(call)* are the planner's.

## Why

- The text after a puzzle is a rule-built one-liner ("Best was Nf7, winning a rook" plus "In the
  game you played X instead."). It names the move but doesn't say why it works or what was wrong
  with the game move. That "why" is what the player wants to take away from each puzzle.
- Two puzzles from the same game moment come back to back: a game move that both missed the
  user's tactic and allowed the opponent's makes two tactics (a `missed` one, a `find` card from
  the position before the move; an `allowed` one, a `spot` card from the position after it). They
  are created together, so the queue serves them together as new items, and once answered
  together they fall due together again. Seeing the same position twice in a row gives the second
  one away.
- The review history under the board is a text line ("Before today: reviewed 4 times · 9 of 12
  moves right · last wrong 2 Dec"). It should be readable at a glance.

## Goals

1. **E: explanations.** Every `missed` and `allowed` tactic gets a short explanation by Claude in
   two parts: *the best move* (why the puzzle's solution works) and *your move* (what was wrong
   with the move played in the game). It is shown after solving, in review and in Woodpecker,
   in place of today's line. Until a tactic has one, today's line shows as before.
2. **S: spacing.** The review queue never serves a puzzle right after one from the same game
   moment (the same tactic under another card type, or a tactic of the same game within 2 plies),
   unless nothing else is due. Woodpecker's cycle order follows the same rule (added by the
   owner, 2026-12-05): no two neighbours from the same game moment where the set allows it.
3. **H: history.** The review history after solving becomes a small visual strip.

## Non-goals

- No change to tactic detection, themes, cards or scheduling.
- No direct (non-batch) Claude calls for tactics: waiting up to a day for a new tactic's
  explanation is fine.

## Anti-goals

- An explanation must never show before the puzzle is solved (R3.5: the board is a plain puzzle).
- Engine numbers must not appear in the text.

## E: Claude explanations

Built like the endgame explanations (`app/services/endgame_explanations.py`, read it first): a
third batch kind in the explanation worker, same `ClaudeClient` adapter, same model setting,
Message Batches API, one direct retry when an answer is refused or unusable, then a refusal
marker.

**Data** (`tactics` table, five nullable columns added through `db.create_tables()`'s
`ADD COLUMN` checks):

| column | type | meaning |
|---|---|---|
| `ai_best_move` | Text | the *best move* part |
| `ai_your_move` | Text | the *your move* part |
| `ai_model` | String(50) | model that wrote it, or `"refused"` (texts NULL) |
| `ai_version` | Integer | `TACTIC_PROMPT_VERSION` it was written with |
| `ai_detector_version` | Integer | the tactic's `detector_version` when written |

**Which rows are pending:** `outcome in ("missed", "allowed")`, and `ai_version` is NULL or below
`TACTIC_PROMPT_VERSION`, or `ai_detector_version != detector_version` (the detector rewrote the
row in place since). A refused row is pending again only when one of those versions moves.
Oldest first, at most `MAX_PER_BATCH = 500` per batch *(call: bounds the first deploy's cost;
the rest go in later cycles)*. An explanation written for an older detector version is not shown
(the move or line may have changed); one from an older prompt version is shown until rewritten.

**Custom id:** `tc-<id>-<detector_version>`: a result for a row the detector has since changed
isn't stored.

**Prompt input** (from the row and its game; everything from the user's side):
- side the user played, FEN before the user's move (`fen_before`), the game move (`played_san`);
- `missed`: "The player could have won with" the line (`line` JSON plies in numbered SAN from
  `fen_before`), themes (labels, if any), eval best vs played (`eval_best_cp`,
  `eval_played_cp` via `explanation_service._eval`);
- `allowed`: "After the player's move the opponent can win with" the line (from the position after
  `played_uci`), themes, and the player's safer move `best_san`.

**Output schema:** `{best_move: string, your_move: string}`, each at most 40 words, plain words for
a 1200–1800 player, no engine numbers, no named games or players; say less rather than guess.
- `missed`: best_move = why the winning move works (the tactical idea, what it wins);
  your_move = what the game move did instead and what it let go.
- `allowed`: best_move = why the opponent's winning move works (the puzzle the player solves on
  the `spot` card); your_move = what the game move overlooked, and that `best_san` was safe.

`TACTIC_PROMPT_VERSION = 1`, `KIND = "tactic"`, worker loop gets a third
`("Tactic explanation", run_tactic_cycle)` entry.

**Payload:** `TacticPractice` gains `ai_explanation: TacticAiExplanation | None`
(`{best_move, your_move}`), set in `tactic_payload()` when both texts exist and
`ai_detector_version == detector_version`.

**Display** (`TacticLinePlayer`, `phase === 'done'`, both modes): with `ai_explanation`, the
`tactic-explanation` paragraph is replaced by two short labelled parts:

```
The best move   Nxf7 forks king and queen; after Kxf7 the queen on d8 falls.
Your move       Qe2 defended nothing and let the knight jump in for free.
```

Labels *(call)*: "The best move" / "Your move in the game" for `find` and `avoid`; for `spot`,
"Their winning move" / "Your move in the game". Without it: today's `gameNote + explanation`.

## S: spacing

`GET /reviews/tactic` gets an optional `after: int` (the tactic id the client just finished).
With it, the route reads up to 20 due cards (`_due_card_list(..., limit=20, ...)`) instead of 1,
and serves the first whose tactic is *not close* to `after`'s: close = same tactic id, or same
`game_id` and `abs(ply - after.ply) <= 2`. If every candidate is close, the first one is served
(the queue never stalls). The replay-failure skipping (`bad`) keeps working as now. A tactic
that is close but due stays where it is; it simply comes later.

`TacticsPractice.tsx` remembers the last tactic id it showed and passes it on every load after
the first (`getTacticPractice(extraNew, after)`).

**Woodpecker (S3):** `cycle_order()` still shuffles by (set, cycle); `respace()` then walks
the shuffled list and, where an item is close to the one before it (same rule), swaps in the
nearest later item that fits between its new neighbours. When no later item fits (a close
pair at the end), the item moves back to the first earlier gap it fits, if taking it out
leaves no new close pair; else the order stays. No new randomness, so a resumed cycle keeps
its order. A set made only of close items keeps every item once.

## H: review history strip

**Data:** `TacticHistory` gains `days: list[TacticHistoryDay]`, `{date: "YYYY-MM-DD", right: int,
wrong: int}`, one per local day (`User.timezone`, via `progress_service.local_date`) with at
least one answer on any card of the tactic, oldest first, at most the last 20. The other fields
stay (Woodpecker and tests use them).

**Display** (review mode, after solving), replacing the `historyLine` text *(call)*:

```
●  ●  ●  ●  ◉            9 of 12 right · back in 6 days
```

- one dot per past day: green (`--ring-*`/success colour already in CSS) when that day had no
  wrong answer, red when it had any; `title` = "2 Dec: 2 right, 1 wrong";
- the last dot, outlined, is today's run: green when solved without a miss, red otherwise;
- text: "N of M right" counts past answers plus this run's graded answers; "back in X days" (or
  "back tomorrow", "back in 10 minutes" under a day) from the latest `due_at` returned by this
  run's `answerCard` calls; omitted when nothing was graded;
- first time: just today's dot and "First time you've seen this one.";
- the strip has an `aria-label` with the same summary in words.

Component: `components/TacticHistoryStrip.tsx`; `historyLine` is removed if nothing else uses it.

## Left to the builder

CSS details of the strip and the two-part explanation (follow existing panel styles); exact
prompt wording within the rules above.
