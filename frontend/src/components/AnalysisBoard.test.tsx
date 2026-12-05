import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as engine from '../utils/engine';
import type { EngineLine } from '../utils/engine';
import AnalysisBoard, { formatScore } from './AnalysisBoard';

// The board's props of the last render, to play moves through its drop handler
let board: any = null;
vi.mock('react-chessboard', () => ({
  Chessboard: (props: any) => { board = props; return null; },
}));
vi.mock('../utils/engine', async () => {
  const actual = await vi.importActual<typeof import('../utils/engine')>('../utils/engine');
  return {
    ...actual,
    analyse: vi.fn(),
    stopAnalysis: vi.fn(),
    engineAvailable: vi.fn(),
  };
});

afterEach(cleanup);

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const AFTER_E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1';
const AFTER_D4 = 'rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1';

const LINES: EngineLine[] = [
  { multipv: 1, depth: 16, cp: 35, mate: null, pv: ['e2e4', 'e7e5', 'g1f3'] },
  { multipv: 2, depth: 16, cp: 20, mate: null, pv: ['d2d4', 'd7d5'] },
];

/** Sends `lines` to the last `analyse` call's callback. */
function engineSays(lines: EngineLine[], depth = 16) {
  const calls = vi.mocked(engine.analyse).mock.calls;
  act(() => calls[calls.length - 1][1](lines, depth));
}

function drop(from: string, to: string, piece: string) {
  let played = false;
  act(() => { played = board.onPieceDrop(from, to, piece); });
  return played;
}

const lastFen = () => {
  const calls = vi.mocked(engine.analyse).mock.calls;
  return calls[calls.length - 1][0];
};

beforeEach(() => {
  board = null;
  vi.mocked(engine.analyse).mockReset();
  vi.mocked(engine.stopAnalysis).mockReset();
  vi.mocked(engine.engineAvailable).mockReset().mockResolvedValue(true);
});

async function open(onClose = () => {}) {
  render(<AnalysisBoard fen={START} orientation="white" onClose={onClose} />);
  await waitFor(() => expect(engine.analyse).toHaveBeenCalled());
}

describe('AnalysisBoard', () => {
  it('shows the start position and the engine\'s lines with the best move as an arrow', async () => {
    await open();
    expect(board.position).toBe(START);
    expect(lastFen()).toBe(START);
    engineSays(LINES);
    expect(screen.getByText('+0.3')).toBeTruthy();
    expect(screen.getByText('e4 e5 Nf3')).toBeTruthy();
    expect(screen.getByText('d4 d5')).toBeTruthy();
    expect(board.customArrows).toEqual([['e2', 'e4', expect.any(String)]]);
  });

  it('plays a move for either side and analyses the new position', async () => {
    await open();
    expect(drop('e2', 'e4', 'wP')).toBe(true);
    expect(lastFen()).toBe(AFTER_E4);
    expect(screen.getByRole('button', { name: 'e4' })).toBeTruthy();
    expect(drop('e7', 'e5', 'bP')).toBe(true);
    expect(screen.getByRole('button', { name: 'e5' })).toBeTruthy();
  });

  it('steps back, and a move played there drops the later ones', async () => {
    await open();
    drop('e2', 'e4', 'wP');
    drop('e7', 'e5', 'bP');
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(board.position).toBe(AFTER_E4);
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(board.position).toBe(START);
    fireEvent.click(screen.getByRole('button', { name: 'Forward' }));
    expect(board.position).toBe(AFTER_E4);

    drop('c7', 'c5', 'bP');
    expect(screen.queryByRole('button', { name: 'e5' })).toBeNull();
    expect(screen.getByRole('button', { name: 'c5' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Forward' })).toHaveProperty('disabled', true);
  });

  it('steps with the arrow keys', async () => {
    await open();
    drop('e2', 'e4', 'wP');
    fireEvent.keyDown(document, { key: 'ArrowLeft' });
    expect(board.position).toBe(START);
    fireEvent.keyDown(document, { key: 'End' });
    expect(board.position).toBe(AFTER_E4);
  });

  it('plays the first move of a line when it is clicked', async () => {
    await open();
    engineSays(LINES);
    fireEvent.click(screen.getByText('d4 d5'));
    expect(screen.getByRole('button', { name: 'd4' })).toBeTruthy();
    expect(lastFen()).toBe(AFTER_D4);
  });

  it('closes on Esc', async () => {
    const onClose = vi.fn();
    await open(onClose);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('stops and hides the engine when it is turned off', async () => {
    await open();
    engineSays(LINES);
    fireEvent.click(screen.getByRole('button', { name: 'Engine on' }));
    expect(engine.stopAnalysis).toHaveBeenCalled();
    expect(screen.queryByText('e4 e5 Nf3')).toBeNull();
    expect(board.customArrows).toEqual([]);
    expect(screen.getByRole('button', { name: 'Engine off' }).getAttribute('aria-pressed')).toBe('false');
  });

  it('says when the engine is unavailable, and the board still works', async () => {
    vi.mocked(engine.engineAvailable).mockResolvedValue(false);
    render(<AnalysisBoard fen={START} orientation="black" onClose={() => {}} />);
    expect(await screen.findByText('Engine unavailable')).toBeTruthy();
    expect(board.boardOrientation).toBe('black');
    expect(drop('e2', 'e4', 'wP')).toBe(true);
    expect(board.position).toBe(AFTER_E4);
  });

  it('links to the engine\'s licence and source', async () => {
    await open();
    expect(screen.getByRole('link', { name: 'GPL-3' }).getAttribute('href')).toBe('/engine/COPYING.txt');
    expect(screen.getByRole('link', { name: 'source' }).getAttribute('href'))
      .toBe(`https://github.com/nmrugg/stockfish.js/tree/v${engine.ENGINE_VERSION}`);
  });
});

describe('formatScore', () => {
  it('formats pawns and mates', () => {
    expect(formatScore({ cp: 130, mate: null })).toBe('+1.3');
    expect(formatScore({ cp: -42, mate: null })).toBe('-0.4');
    expect(formatScore({ cp: 3, mate: null })).toBe('0.0');
    expect(formatScore({ cp: null, mate: 3 })).toBe('#3');
    expect(formatScore({ cp: null, mate: -2 })).toBe('#-2');
  });
});
