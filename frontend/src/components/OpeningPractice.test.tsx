import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LinePractice } from '../types';
import * as api from '../services/api';
import OpeningPractice from './OpeningPractice';

let board: any = null;
vi.mock('react-chessboard', () => ({
  Chessboard: (props: any) => { board = props; return null; },
}));
vi.mock('../services/api', async () => {
  const actual = await vi.importActual<typeof import('../services/api')>('../services/api');
  return { ...actual, getLine: vi.fn(), answerCard: vi.fn(), postTrainingRun: vi.fn() };
});

afterEach(cleanup);

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const LINE: LinePractice = {
  color: 'white', title: 'Italian', out_of_theory_at: null,
  moves: [{
    uci: 'e2e4', san: 'e4', by: 'user', fen_before: START, card_id: 1, graded: true,
    new: false, explanation: null, also_good: [],
  }],
};

beforeEach(() => {
  board = null;
  vi.mocked(api.getLine).mockReset().mockResolvedValue(LINE);
  vi.mocked(api.answerCard).mockReset().mockResolvedValue({} as any);
  vi.mocked(api.postTrainingRun).mockReset();
});

describe('OpeningPractice', () => {
  it('offers Analyse only once the line is done', async () => {
    render(<OpeningPractice isOwner={false} />);
    expect(await screen.findByText('Your move.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Analyse' })).toBeNull();

    act(() => { board.onPieceDrop('e2', 'e4', 'wP'); });
    expect(await screen.findByText(/Line done/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Analyse' })).toBeTruthy();
  });
});
