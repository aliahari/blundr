# Analysis board

Owner request (2026-12-05): on every board (tactics, openings, endgames, …) an option to open an
analysis board with a depth-limited Stockfish that highlights the best move on each turn, "helpful
when the player wants to play out some alternatives". The owner asked to skip the design questions,
so the calls below marked *(call)* are the planner's.

## Goals

- An **Analyse** button on every board opens an analysis board at the position shown.
- On it the player moves either side freely, steps back and forward, and plays out alternatives.
- A depth-limited Stockfish runs on each position and shows the best move as an arrow, the top 3
  lines with their evaluations, and an evaluation bar.

## Non-goals

- No saved analyses, no variation tree (a move played after stepping back replaces the moves after
  it), no PGN import/export, no opening explorer.
- No server engine work.

## Anti-goals

- The button must never give away a graded answer: it shows only when the board isn't waiting
  for a graded move (see "Where the button shows").
- It must not slow the server: the engine runs in the player's browser.

## Approaches

1. **Stockfish in the browser (WebAssembly, in a Web Worker)** *(picked)*. No server load, no
   queueing, instant on every move, works for any number of users. Costs: a ~7 MB download the
   first time the board opens (cached afterwards), and Stockfish is GPL-3 (see Licence).
2. Server engine through `services/engine_lines.py`: already exists, but runs one search at a time
   across the whole app and answers "engine busy" after 5 s; playing out lines means a search per
   move, so it would stall as soon as two people analyse. Rejected.
3. Lichess's analysis board in a new tab (`https://lichess.org/analysis/<fen>`): no work at all,
   but leaves Blundr and its look. Rejected as the main path *(call)*; could be a link later.

## Engine

- npm package `stockfish` (nmrugg/stockfish.js), pinned exact version, the **single-threaded lite**
  build (`stockfish-*-lite-single.js` + `.wasm`): no `SharedArrayBuffer`, so no COOP/COEP headers
  are needed. The two files are copied to `frontend/public/engine/` by a small script run before
  `vite build`/`dev` (or committed; builder's choice, say which in the PR), served at
  `/engine/...`.
- `frontend/src/utils/engine.ts`: one lazily created `Worker` for the app, UCI over
  `postMessage`. `analyse(fen, onUpdate)` sends `stop`, `position fen …`, `go depth 16` with
  `setoption name MultiPV value 3`; parses `info … multipv N score cp|mate … pv …` lines into
  `{multipv, depth, scoreCp | mate, pv: uci[]}` (score from the side to move, converted to White's
  view for the bar); ignores lines of an older position (track a generation counter, since `stop`
  answers asynchronously). `ANALYSIS_DEPTH = 20` *(was 16; raised 2026-12-09 because the board
  disagreed with tactic solutions (server: Stockfish 18 at depth 18); 20 is about a second on
  most puzzle positions, ~9 s at worst, 22 up to 30 s)*. A pure `parseInfo(line)` is exported for tests.
- If the worker fails to load (old browser, file missing): the board still works, the engine panel
  says "Engine unavailable".

## Licence

Stockfish is GPL-3; Blundr is MIT. The engine is a separate program loaded by the page, so
Blundr's code stays MIT, but serving the engine files means offering its source: put the
package's `Copying.txt` next to the files (`/engine/COPYING.txt`) and a line on the analysis
board ("Engine: Stockfish, GPL-3, source") linking to the exact upstream release.

## The board (`components/AnalysisBoard.tsx`)

A modal dialog over the page (focus trapped, Esc and a close button close it), using
`BoardWithPanel`:

```
┌───────────────────────────────┬──────────────────────────────┐
│▌                              │ Analysis              ✕      │
│▌ eval   board (orientation    │ +1.3  Nxf7 Kxf7 Qh5+ g6 …    │
│▌ bar    from the caller;      │ +0.4  Bc4 Nf6 d3 …           │
│▌        arrow = engine's      │  0.0  O-O Be7 …              │
│▌        best move)            │ depth 16 · Stockfish         │
│                               │ 1. e4 e5 2. Nf3 … (moves)    │
│                               │ ⏮  ◀  ▶  ⏭   Engine [on]     │
└───────────────────────────────┴──────────────────────────────┘
```

- Props: `fen` (start), `orientation`, `onClose`. Starts at `fen`; history is a flat list of
  moves from it (playing a move after stepping back drops the later ones).
- Both sides can move: drag or click-to-move through `utils/clickToMove.ts` with `side` = side to
  move; promotions through `utils/promotion.ts`. Square highlights go in as `squareStyles`
  (CLAUDE.md, Frontend).
- Best-move arrow: green for line 1 *(call: only the best one, to keep the board readable)*.
- Lines: each shows the evaluation (`+1.3`, `#3`, from White's view) and the first 8 moves in
  SAN; clicking a line plays its first move.
- Keyboard: ← → step, Home/End jump. Engine toggle (on by default) stops and hides the engine.
- The engine is loaded only when the board first opens.

## The button (`components/AnalyseButton.tsx`)

A small secondary button, "Analyse", that renders `AnalysisBoard` when clicked; props `fen`,
`orientation`. Placed in each board's panel near its existing actions.

## Where the button shows

| Board | Shows when | Position |
|---|---|---|
| `TacticLinePlayer` (tactics review, Woodpecker) | `phase === 'done'` | the start position of the puzzle *(call: that's where alternatives are tried)* |
| `EndgamePlayer` (endgames) | after the run ends (graded or "Play again" run) | `fen_start` |
| `OpeningPractice` (course review, line practice) | after the line ends | the position shown |
| `LineReview` (punish cards) | after the answer is shown | the position shown |
| `CourseView` (course learn) | always except during a drill run | the position shown |
| `repertoire/PositionPanel` (repertoire overview) | always | the position shown |

The builder checks each component's own state names; the rule is "not while a graded or drilled
answer is pending".

## Left to the builder

Styling within the existing dark theme; whether the engine files are copied by a script or
committed; exact layout below 768 px (panel stacks, as `BoardWithPanel` already does).
