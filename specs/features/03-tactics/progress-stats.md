# Tactics progress stats (Phase 3)

Owner conversation, 2026-12-04. Implementation plan: [progress-stats-tasks.md](progress-stats-tasks.md).

## Why

The Tactics tab mixes training with a stats table ("Your weak themes": missed / allowed / miss
rate per theme, all time, no trend). The owner wants the Tactics tab to be training only, and
the stats to **track progress over time**: per theme, is the miss rate falling? And while
training a position, to see when it came up in a game and how they've done on it before.

**Only progress tracking.** Nothing here changes what is trained or how (no practice-by-theme:
dropped 2026-12-04 because a theme label gives the answer away).

## Goals

- G1. Home's **"Tactical mistakes per 100 moves"** chart leads to a tactics detail page,
  `/stats/tactics`: the same chart larger, plus every theme's miss rate over time.
- G2. The Tactics tab drops the weak-themes table; it's Review | Woodpecker, training only.
- G3. After solving a tactic in **review**, the board shows the game's date and the position's
  review history before this review.

## Non-goals

- No Woodpecker stats on the board, and no history in Woodpecker drills (owner: dropped).
  Woodpecker is untouched.
- No new way to train by theme; no links from a theme to training.
- No schema change, no new table, no migration.

## Anti-goals

- A chart that shows noise as a trend (a month with one moment drawn as 0 % or 100 %).
- Anything shown before the tactic is solved that hints at the answer.

## Decisions

### D1. Detail page `/stats/tactics` (TacticsStatsPage)

A routed page, not a modal (deep-linkable, survives a refresh). Reached from Home: the rate
chart's title becomes a link, and its header gets a "Themes →" link next to the phase filter.
The "not enough games yet" placeholder card links too (themes may have data before the rate
chart does). Not in the top navigation.

Content, top to bottom:

1. **Tactical mistakes per 100 moves**: the same chart as Home (`/stats/tactic-rate`, phase
   filter, same "enough data" rule), extracted into one component `TacticRateChart` used by
   both pages so they can't drift.
2. **Themes table**: one row per theme that came up 3+ times (the existing `MIN_MOMENTS` rule
   and order: most missed + allowed first, "No clear theme" last). Columns: Theme, Missed,
   Allowed, Miss rate (all time, as today), and **Trend**: a sparkline of the monthly miss rate
   over the last 12 months.
3. **One theme's chart**: clicking a row selects it (`?theme=<key>` in the URL;
   `?theme=none` = no clear theme) and shows a `ComboChart` under the table: bars = moments
   (missed + found) per month, line = miss rate %, 0–100. Clicking the selected row again
   clears it. Row is a button-like control (keyboard reachable).

Empty state (no theme with 3+ moments): "Themes show up here once a theme has come up 3 times in
your games."

### D2. Months and noise

- Buckets are calendar months in the user's timezone (`User.timezone`, like Woodpecker),
  by the game's `played_at`. Last 12 months including the current one, oldest first, every
  month present (zeros included) so charts share an x axis.
- A month's miss rate is `missed / (missed + found)`, **null when missed + found < 2** (my call,
  anti-goal above). Null = a gap in the sparkline and chart line, never 0.
- Totals in the table stay all-time (unchanged meaning); only the trend is windowed.

### D3. API: `GET /stats/tactic-themes?months=12` replaces `GET /tactics/themes`

In `routes/stats.py` (`months`: 1–36, default 12). Response:

```json
{
  "months": ["2026-01", "…", "2026-12"],
  "themes": [
    {
      "theme": "fork", "missed": 9, "allowed": 4, "found": 6, "miss_rate": 0.6,
      "by_month": [{"month": "2026-01", "missed": 0, "allowed": 1, "found": 0, "miss_rate": null}, "…"]
    }
  ]
}
```

`by_month` has exactly one entry per item of `months`, in order. A tactic with several themes
counts toward each; no themes = the `theme: null` row (as today). `/tactics/themes`, its
`WeakThemes` component and `getThemeStats()` are removed; their tests move to the new endpoint.
The month helper `woodpecker_service._month_of` moves to `progress_service.month_of` (public)
and Woodpecker imports it from there.

### D4. Review history on the board

`TacticPractice` gains `history: TacticHistory | None`. `/reviews/tactic` fills it; Woodpecker
(`tactic_payload` without cards) leaves it `None` and shows nothing.

`TacticHistory`, from `ReviewLog` rows of **all** cards of the tactic (any card type, any step;
`kind="tactic"`, `tactic_id` = this tactic), all before this review (the payload is built before
any answer is posted):

| field | meaning |
|---|---|
| `times` | distinct days (user's timezone) with at least one answer |
| `answers` | number of answers |
| `right` | answers graded `good` or the legacy `easy` |
| `last_wrong_at` | ISO time of the latest `again`, or null |

Shown only in the `done` phase (after the verdict, with the themes; my call: same place as the
game link, nothing before the answer). Replaces the game line:

```
Your game vs alice · 12 Nov 2026 · move 23 ↗
Before today: reviewed 4 times · 9 of 12 moves right · last wrong 2 Dec
```

- The whole first line stays the Lichess link; the date is `played_at` (naive UTC, parse with a
  `Z`) formatted `toLocaleDateString(undefined, {day: 'numeric', month: 'short', year: 'numeric'})`.
  The date shows in Woodpecker too (it's the same component and was already in the payload).
- Second line in review mode only, and only when `history` is set. `answers == 0` → "First time
  you've seen this one." No "last wrong" part when `last_wrong_at` is null. "time"/"times" and
  "move"/"moves" singular for 1. Wording "Before today" is my call: answers posted earlier today
  are included, it's just the shortest true label; change freely.

No "next due" (it changes the moment this review is answered, so it would be wrong when shown).

## Approaches considered

- **A (chosen): extend what's already loaded.** One theme-timeline endpoint feeds the whole
  detail page; history rides on the existing `/reviews/tactic` payload. A few small queries per
  tactic, no flicker, no extra request.
- **B: separate `GET /tactics/{id}/history` fetched by the board.** Payload untouched, but a
  second request and a blank-then-filled line, for an endpoint nothing else uses. Rejected.

## Left to the builder

Sparkline styling (inline SVG, ~80×20, the line colour of the rate chart), table/row CSS,
exact link text on Home, and query style (one select of `(themes, outcome, played_at)` joined
on `analyzed_games` is enough; grouping in Python is fine at this data size).
