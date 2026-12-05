import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LineReviewCard } from '../types';
import * as api from '../services/api';
import LineReview from './LineReview';

let board: any = null;
vi.mock('react-chessboard', () => ({
  Chessboard: (props: any) => { board = props; return null; },
}));
vi.mock('../services/api', async () => {
  const actual = await vi.importActual<typeof import('../services/api')>('../services/api');
  return { ...actual, getDueCards: vi.fn(), answerCard: vi.fn() };
});

afterEach(cleanup);

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
// A punish card with no line to replay: asked straight away
const CARD: LineReviewCard = {
  card_id: 5, kind: 'deviation', card_type: 'punish', step: 0, due_at: '2026-12-01T00:00:00',
  repetitions: 1, lapses: 0,
  deviation: {
    color: 'white', line: [], fen: START, opponent_move_san: 'e5', answer_uci: 'e2e4', answer_san: 'e4',
    opening: null, lichess_game_id: 'abc', played_at: '2026-11-30T10:00:00',
  },
};

beforeEach(() => {
  board = null;
  vi.mocked(api.getDueCards).mockReset().mockResolvedValue([CARD] as any);
  vi.mocked(api.answerCard).mockReset().mockResolvedValue({} as any);
});

describe('LineReview', () => {
  it('offers Analyse only after the answer is shown (wrong)', async () => {
    render(<LineReview kinds={['deviation']} />);
    expect(await screen.findByText('Your move. How do you punish it?')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Analyse' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Show answer' }));
    expect(screen.getByRole('button', { name: 'Analyse' })).toBeTruthy();
  });

  it('offers Analyse after a right move', async () => {
    render(<LineReview kinds={['deviation']} />);
    await screen.findByText('Your move. How do you punish it?');
    act(() => { board.onPieceDrop('e2', 'e4', 'wP'); });
    expect(screen.getByText('Right: e4.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Analyse' })).toBeTruthy();
  });
});
