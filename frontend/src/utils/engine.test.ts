import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { _resetEngine, analyse, engineAvailable, parseInfo, stopAnalysis } from './engine';
import type { EngineLine } from './engine';

describe('parseInfo', () => {
  it('reads a centipawn line', () => {
    expect(parseInfo('info depth 12 seldepth 18 multipv 2 score cp 34 nodes 9000 nps 1 pv e2e4 e7e5 g1f3'))
      .toEqual({ multipv: 2, depth: 12, cp: 34, mate: null, pv: ['e2e4', 'e7e5', 'g1f3'] });
  });

  it('reads mates for and against the side to move', () => {
    expect(parseInfo('info depth 5 multipv 1 score mate 3 pv d1h5')).toMatchObject({ cp: null, mate: 3 });
    expect(parseInfo('info depth 5 multipv 1 score mate -2 pv e1e2')).toMatchObject({ cp: null, mate: -2 });
  });

  it('turns scores into White\'s view when Black is to move', () => {
    expect(parseInfo('info depth 8 multipv 1 score cp 50 pv e7e5', true)).toMatchObject({ cp: -50 });
    expect(parseInfo('info depth 8 multipv 1 score mate 2 pv d8h4', true)).toMatchObject({ mate: -2 });
    expect(parseInfo('info depth 8 multipv 1 score mate -1 pv g7g5', true)).toMatchObject({ mate: 1 });
  });

  it('ignores bound lines', () => {
    expect(parseInfo('info depth 10 multipv 1 score cp 20 lowerbound pv e2e4')).toBeNull();
    expect(parseInfo('info depth 10 multipv 1 score cp 20 upperbound pv e2e4')).toBeNull();
  });

  it('ignores lines without a pv or a score', () => {
    expect(parseInfo('info depth 10 multipv 1 score cp 20 nodes 5')).toBeNull();
    expect(parseInfo('info string NNUE evaluation enabled')).toBeNull();
    expect(parseInfo('info depth 0 score mate 0')).toBeNull();
    expect(parseInfo('bestmove e2e4 ponder e7e5')).toBeNull();
  });

  it('takes multipv 1 when the line has none', () => {
    expect(parseInfo('info depth 3 score cp 10 pv e2e4')).toMatchObject({ multipv: 1 });
  });
});

/** A worker that answers the handshake and records every command. */
class FakeWorker {
  static last: FakeWorker | null = null;
  sent: string[] = [];
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) { FakeWorker.last = this; }
  postMessage(command: string) {
    this.sent.push(command);
    if (command === 'uci') queueMicrotask(() => this.emit('uciok'));
    if (command === 'isready') queueMicrotask(() => this.emit('readyok'));
  }
  emit(line: string) { this.onmessage?.({ data: line }); }
  terminate() {}
}

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const AFTER_E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1';

describe('analyse', () => {
  beforeEach(() => {
    _resetEngine();
    vi.stubGlobal('Worker', FakeWorker);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    _resetEngine();
  });

  it('handshakes, then searches with three lines', async () => {
    expect(await engineAvailable()).toBe(true);
    const w = FakeWorker.last!;
    expect(w.url).toMatch(/^\/engine\/stockfish-\d+-lite-single\.js$/);
    analyse(START, () => {});
    expect(w.sent).toEqual([
      'uci', 'setoption name MultiPV value 3', 'isready',
      `position fen ${START}`, 'go depth 16',
    ]);
  });

  it('starts a search asked for before the engine was ready', async () => {
    const updates: EngineLine[][] = [];
    analyse(START, (lines) => updates.push(lines));
    expect(await engineAvailable()).toBe(true);
    const w = FakeWorker.last!;
    expect(w.sent.slice(-2)).toEqual([`position fen ${START}`, 'go depth 16']);
    w.emit('info depth 1 multipv 1 score cp 20 pv e2e4');
    expect(updates).toHaveLength(1);
  });

  it("drops the first search's lines once a second one starts", async () => {
    await engineAvailable();
    const w = FakeWorker.last!;
    const first: EngineLine[][] = [];
    const second: { lines: EngineLine[]; depth: number }[] = [];
    analyse(START, (lines) => first.push(lines));
    w.emit('info depth 5 multipv 1 score cp 30 pv e2e4 e7e5');
    expect(first).toHaveLength(1);

    analyse(AFTER_E4, (lines, depth) => second.push({ lines, depth }));
    expect(w.sent.slice(-3)).toEqual(['stop', `position fen ${AFTER_E4}`, 'go depth 16']);
    // The stopped search still talks until its bestmove
    w.emit('info depth 6 multipv 1 score cp 31 pv e2e4 e7e5');
    w.emit('bestmove e2e4');
    w.emit('info depth 4 multipv 2 score cp 40 pv c7c5');
    w.emit('info depth 4 multipv 1 score cp 25 pv e7e5');

    expect(first).toHaveLength(1);
    expect(second).toHaveLength(2);
    const last = second[1];
    expect(last.depth).toBe(4);
    // Black to move: White's view
    expect(last.lines.map((l) => [l.multipv, l.cp])).toEqual([[1, -25], [2, -40]]);
  });

  it('drops lines after stopAnalysis', async () => {
    await engineAvailable();
    const w = FakeWorker.last!;
    const updates: EngineLine[][] = [];
    analyse(START, (lines) => updates.push(lines));
    stopAnalysis();
    expect(w.sent[w.sent.length - 1]).toBe('stop');
    w.emit('info depth 5 multipv 1 score cp 30 pv e2e4');
    expect(updates).toHaveLength(0);
  });

  it('is unavailable when the worker fails to load', async () => {
    const pending = engineAvailable();
    FakeWorker.last!.onerror!();
    expect(await pending).toBe(false);
  });

  it('is unavailable without Worker support', async () => {
    vi.stubGlobal('Worker', undefined);
    expect(await engineAvailable()).toBe(false);
  });
});
