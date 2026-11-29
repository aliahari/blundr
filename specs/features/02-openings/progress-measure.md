# Phase 2 progress measure: how often you leave your repertoire

Status: design agreed with the owner 2026-11-30; plan in
[progress-measure-plan.md](progress-measure-plan.md). Replaces R7.2's chart
([requirements.md](requirements.md)).

## Why

The roadmap's test for Phase 2 is: "players' games stay in their repertoire for more moves, and
they leave it less often, over a month of use." The chart built for it (R7.2, "Moves in your
repertoire, by week") can't answer that:

- **It counts opponents' exits as yours.** In production on 2026-11-29, all 49 checked games
  "left" the repertoire; in 33 the opponent left first (mostly on their first or second move),
  only 16 were the user. An opponent's unprepared move is a gap in preparation, not forgetting.
- **It goes stale.** A game is checked once (`repertoire_checked_at`), so the 49 games played
  before the repertoire existed keep the result from whatever repertoire there was then.
- **The average depth grows with the repertoire,** not with memory: adding lines in a course
  raises it even if you remember nothing.

## The measure (owner, 2026-11-30)

**Left your repertoire, % of games, per week:** among the week's games where you reached a
position you'd prepared on your turn, the share where you then played a different move.

- A game **counts** when, replayed against the current repertoire of its colour, at least one
  of your moves was played from a prepared position (the repertoire had your move there).
- A counted game **left** when `follow_repertoire` returns a deviation with `side == "user"`.
- Games where the opponent left before you reached a prepared position, or that never met
  your repertoire, don't count at all. Opponent exits aren't shown (owner: "only when I leave").
- Weeks by the date the game was played (Monday-based), as the blunder rate.
- Lower is better. Games from before you learned a line count as "left": that's the starting
  point later weeks are compared against.

## Approach (owner picked 1)

1. **Computed on read (chosen).** `/stats/repertoire-depth` (or its replacement) replays each
   game's stored `positions` against the current repertoire with the existing pure
   `follow_repertoire`. Nothing is stored, so it never goes stale. Cost: a replay of a game's
   opening plies per game per request, well under a second for hundreds of games.
2. Stored per game and rechecked on every repertoire change: cheap reads, but a new column, a
   recheck job that must not re-create deviation cards, and the same staleness risk.
3. Judged against the repertoire as it was when the game was played: strictest, but the weeks
   before the repertoire existed are empty and replaced moves drop out.

## Decisions and constraints

- The stored fields (`repertoire_exit_ply`, `repertoire_plies`, `repertoire_checked_at`) and the
  deviation check stay as they are; deviation cards depend on them. The measure doesn't read them.
- Only games with `positions` count (as the blunder rate).
- The average-depth line and `left_pct` go from the chart and the API. *(Builder's call: change
  the existing endpoint's response rather than add a second one; nothing else reads it.)*
- Same "enough data" rule as today: the chart shows once there are `RATE_MIN_WEEKS` weeks with at
  least `RATE_MIN_GAMES` **counted** games.

## Non-goals

- Coverage ("lines you haven't prepared yet"); maybe later, separately.
- Per-opening or per-colour breakdowns.

## Left to the builder

- Chart wording, e.g. title "How often you leave your repertoire" with bars = counted games,
  line = % left.
