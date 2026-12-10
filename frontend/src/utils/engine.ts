/**
 * Stockfish in the browser for the analysis board
 * (specs/features/analysis-board/design.md, "Engine").
 *
 * One Web Worker for the whole app, created the first time it's needed,
 * running the single-threaded lite WebAssembly build served from
 * public/engine/ (GPL-3, see COPYING.txt there). UCI over postMessage.
 *
 * `analyse()` replaces whatever search is running. `stop` is answered
 * asynchronously: the stopped search still prints its `bestmove` (and maybe
 * a few more `info` lines) after the new `go` was sent. Every `go` ends in
 * exactly one `bestmove`, so lines count as the current search's only once
 * every older search has printed its own.
 */

/** The stockfish.js release in public/engine/ (scripts/copy-engine.mjs). */
export const ENGINE_VERSION = '19.0.1';
export const ENGINE_URL = `/engine/stockfish-${ENGINE_VERSION.split('.')[0]}-lite-single.js`;
export const ENGINE_SOURCE_URL = `https://github.com/nmrugg/stockfish.js/tree/v${ENGINE_VERSION}`;
/** 20, not 16: at 16 the lite net disagreed with the server's depth-18 puzzle lines more
 * often; 20 takes about a second on most positions (worst seen: ~9 s), and lines stream in
 * as it deepens. 22 took up to 30 s. */
export const ANALYSIS_DEPTH = 20;
export const MULTI_PV = 3;
/** How long the engine may take to load before it counts as unavailable. */
const LOAD_TIMEOUT_MS = 20000;

export interface EngineLine {
  multipv: number;
  depth: number;
  /** Centipawns from White's view; null when the score is a mate. */
  cp: number | null;
  /** Moves to mate from White's view (negative: Black mates); null otherwise. */
  mate: number | null;
  /** The line in UCI. */
  pv: string[];
}

/**
 * One `info` line of a search, or null when it isn't a scored line with a
 * principal variation (or is only a bound: `lowerbound` / `upperbound`).
 * Stockfish scores from the side to move; `blackToMove` turns that into
 * White's view.
 */
export function parseInfo(line: string, blackToMove = false): EngineLine | null {
  const tokens = line.trim().split(/\s+/);
  if (tokens[0] !== 'info') return null;
  let multipv = 1;
  let depth: number | null = null;
  let cp: number | null = null;
  let mate: number | null = null;
  let pv: string[] = [];
  for (let i = 1; i < tokens.length; i++) {
    const t = tokens[i];
    if (t === 'multipv') multipv = Number(tokens[++i]);
    else if (t === 'depth') depth = Number(tokens[++i]);
    else if (t === 'lowerbound' || t === 'upperbound') return null;
    else if (t === 'score') {
      const kind = tokens[++i];
      const value = Number(tokens[++i]);
      if (kind === 'cp') cp = value;
      else if (kind === 'mate') mate = value;
    } else if (t === 'pv') {
      pv = tokens.slice(i + 1);
      break;
    }
  }
  if (depth === null || pv.length === 0 || (cp === null && mate === null)) return null;
  const sign = blackToMove ? -1 : 1;
  return {
    multipv,
    depth,
    cp: cp === null ? null : sign * cp,
    mate: mate === null ? null : sign * mate,
    pv,
  };
}

type OnUpdate = (lines: EngineLine[], depth: number) => void;

interface Search {
  fen: string;
  onUpdate: OnUpdate;
  lines: Map<number, EngineLine>;
}

let worker: Worker | null = null;
let ready: Promise<boolean> | null = null;
let isReady = false;
/** Searches sent with `go` that haven't printed their `bestmove` yet. */
let unanswered = 0;
/** The search the caller wants lines for; null when stopped. */
let current: Search | null = null;
/** A search asked for before the engine was ready. */
let queued: Search | null = null;

function send(command: string) {
  worker?.postMessage(command);
}

function start(search: Search) {
  if (unanswered > 0) send('stop');
  send(`position fen ${search.fen}`);
  send(`go depth ${ANALYSIS_DEPTH}`);
  unanswered += 1;
}

function onLine(line: string) {
  if (line.startsWith('bestmove')) {
    unanswered = Math.max(0, unanswered - 1);
    return;
  }
  // Lines of a stopped search until it has printed its bestmove
  if (unanswered !== 1 || current === null) return;
  const info = parseInfo(line, current.fen.split(' ')[1] === 'b');
  if (!info) return;
  current.lines.set(info.multipv, info);
  const lines = [...current.lines.values()].sort((a, b) => a.multipv - b.multipv);
  current.onUpdate(lines, current.lines.get(1)?.depth ?? info.depth);
}

function fail() {
  worker?.terminate();
  worker = null;
  isReady = false;
  current = null;
  queued = null;
  unanswered = 0;
}

/** Creates the worker on first use; resolves false when it can't load. */
function load(): Promise<boolean> {
  if (ready) return ready;
  ready = new Promise<boolean>((resolve) => {
    if (typeof Worker === 'undefined') {
      resolve(false);
      return;
    }
    const timer = setTimeout(() => { fail(); resolve(false); }, LOAD_TIMEOUT_MS);
    try {
      worker = new Worker(ENGINE_URL);
    } catch {
      clearTimeout(timer);
      resolve(false);
      return;
    }
    worker.onerror = () => {
      clearTimeout(timer);
      fail();
      resolve(false);
    };
    worker.onmessage = (e: MessageEvent) => {
      const line = String(e.data);
      if (line === 'uciok') {
        send(`setoption name MultiPV value ${MULTI_PV}`);
        send('isready');
      } else if (line === 'readyok') {
        if (isReady) return;
        clearTimeout(timer);
        isReady = true;
        resolve(true);
        if (queued) {
          const search = queued;
          queued = null;
          if (current === search) start(search);
        }
      } else if (isReady) {
        onLine(line);
      }
    };
    send('uci');
  });
  return ready;
}

/** Whether the engine loads in this browser (loads it on first call). */
export function engineAvailable(): Promise<boolean> {
  return load();
}

/**
 * Analyses `fen` to `ANALYSIS_DEPTH`, replacing any running search.
 * `onUpdate` gets the current lines (by multipv) after every new one.
 */
export function analyse(fen: string, onUpdate: OnUpdate): void {
  const search: Search = { fen, onUpdate, lines: new Map() };
  current = search;
  if (isReady) {
    start(search);
  } else {
    queued = search;
    void load();
  }
}

/** Stops the running search; its remaining lines are dropped. */
export function stopAnalysis(): void {
  current = null;
  queued = null;
  if (unanswered > 0) send('stop');
}

/** Tests only: forget the worker so the next call creates a new one. */
export function _resetEngine(): void {
  worker = null;
  ready = null;
  isReady = false;
  unanswered = 0;
  current = null;
  queued = null;
}
