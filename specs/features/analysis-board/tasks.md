# Analysis board: tasks

Spec: `specs/features/analysis-board/design.md` (read it first). Frontend only, no schema change.
Run the vitest files you touch while iterating (`cd frontend && npm test -- <file>`); before the
PR: `cd frontend && npm run build && npm test`, and check the board in a browser (`make dev`).

## A1: engine files

- `cd frontend && npm install --save-exact stockfish` (check its README for the current
  single-threaded lite build's file names).
- Get `stockfish-*-lite-single.js` and its `.wasm` into `frontend/public/engine/` plus the
  licence as `public/engine/COPYING.txt`: either a `scripts/copy-engine.mjs` run from
  `predev`/`prebuild` in `package.json` (and the target folder in `.gitignore`), or commit the
  files. Check `frontend/Dockerfile` still builds (`docker build frontend` if Docker is
  available, else read the Dockerfile: `npm ci` must run the script).
- Check nginx serves `.wasm` as `application/wasm` (`frontend/nginx.conf` uses the image's
  default `mime.types`; confirm the base image's version includes `wasm`, else add a `types`
  block). Vite dev serves it already.

## A2: `utils/engine.ts`

- Exports: `parseInfo(line: string): EngineLine | null` (pure), `analyse(fen: string,
  onUpdate: (lines: EngineLine[], depth: number) => void): void`, `stopAnalysis(): void`,
  `engineAvailable(): Promise<boolean>`. `EngineLine = {multipv: number, depth: number,
  cp: number | null, mate: number | null, pv: string[]}`, scores from White's view.
- One lazy `new Worker('/engine/<file>.js')` (a plain URL: the file lives in `public/`, not in the bundle), `uci` → `isready` handshake, `setoption
  name MultiPV value 3`; per call: generation counter, `stop`, `position fen`, `go depth 16`;
  drop `info` lines until the new search's first line (Stockfish prints `bestmove` for the stopped
  search first: wait for it before trusting new `info` lines).
- `engine.test.ts`: `parseInfo` on cp, mate, negative mate, lowerbound/upperbound lines (ignore
  bound lines), lines without `pv`; sign flip for Black to move; a fake Worker (stub
  `globalThis.Worker`) checks a second `analyse` call drops the first search's lines.

## A3: `components/AnalysisBoard.tsx`

- Per the spec's "The board". Uses `react-chessboard`, `chess.js`, `useClickToMove`,
  `promotionFor`, `BoardWithPanel`, existing board colours (see `TacticLinePlayer`'s
  `BOARD_LIGHT`/`BOARD_DARK`; move them to a shared constant if you touch both).
- `AnalysisBoard.test.tsx` with `utils/engine` mocked: renders the start position and lines from
  the fake engine; playing a move (call the drop handler) adds it to the move list and calls
  `analyse` with the new FEN; ◀ steps back; a move after stepping back drops later moves;
  clicking a line plays its first move; Esc calls `onClose`; engine toggle stops analysis;
  "Engine unavailable" when `engineAvailable` resolves false.
- The board-highlights test that checks every board (`grep -rln customSquareStyles
  frontend/src`) must still pass with the new board.

## A4: `components/AnalyseButton.tsx` and placement

- Button per the spec; place it on `EndgamePlayer`, `OpeningPractice`, `LineReview`,
  `repertoire/CourseView`, `repertoire/PositionPanel` per the spec's table ("Where the button
  shows"). Add a test per board that the button is absent while an answer is pending and present
  after (extend each board's existing test file where there is one).
- **Do not edit `TacticLinePlayer.tsx` in this task.** Another session (tactics polish,
  `specs/features/03-tactics/tactics-polish-tasks.md`) is changing it at the same time.

## A5: `TacticLinePlayer` (last)

- Only once the tactics polish PR has merged into `main` (`gh pr list --state merged --search
  "tactics polish"`, or ask the owner): rebase onto `main`, then add the button in the
  `phase === 'done'` block (position: `t.start_fen`, orientation: `t.trainee_color`), with a test
  in `TacticLinePlayer.test.tsx`. If it hasn't merged when everything else is done, open the PR
  without A5 and say in it that A5 follows.

## Wrap-up

- CLAUDE.md, Frontend paragraph: the analysis board, the engine in the browser (GPL-3 files under
  `/engine/`), the button rule. Project log entry (no schema change; follow-ups: variation tree,
  Lichess link).
- PR against `main` with auto-merge on.
