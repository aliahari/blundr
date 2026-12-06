import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { TacticHistory, TacticPractice } from '../types';
import TacticLinePlayer, { formatGameDate } from './TacticLinePlayer';

vi.mock('react-chessboard', () => ({ Chessboard: () => null }));
vi.mock('../services/api', () => ({ answerCard: vi.fn(), postTrainingRun: vi.fn() }));

afterEach(cleanup);

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

// One move by the other side: it plays itself, then the board shows its "done" panel
const practice = (history: TacticHistory | null | undefined): TacticPractice => ({
  tactic_id: 1, card_type: 'find', trainee_color: 'white',
  start_fen: START,
  moves: [{ uci: 'e2e4', san: 'e4', by: 'other', fen_before: START, card_id: null, graded: false, accepted: null }],
  themes: ['fork'], explanation: '', played_san: 'e3', lichess_game_id: 'abc',
  move_number: 23, opponent: 'alice', played_at: '2026-11-12T10:00:00', history,
});

const HISTORY: TacticHistory = {
  times: 4, answers: 12, right: 9, last_wrong_at: '2026-12-02T09:00:00',
  days: [{ date: '2026-12-02', right: 2, wrong: 1 }],
};

describe('TacticLinePlayer done panel', () => {
  const date = formatGameDate('2026-11-12T10:00:00');

  it('shows the game date and history in review mode', async () => {
    render(<TacticLinePlayer practice={practice(HISTORY)} mode="review" onNext={() => {}} />);
    expect((await screen.findByRole('link')).textContent).toBe(`Your game vs alice · ${date} · move 23`);
    expect(screen.getByText('9 of 12 right')).toBeTruthy();
  });

  it('shows no history when it is null', async () => {
    render(<TacticLinePlayer practice={practice(null)} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.queryByText(/ right|First time/)).toBeNull();
  });

  it('shows the date but no history in drill mode', async () => {
    render(<TacticLinePlayer practice={practice(HISTORY)} mode="drill" onNext={() => {}} />);
    expect((await screen.findByRole('link')).textContent).toContain(date);
    expect(screen.queryByText(/9 of 12 right/)).toBeNull();
  });
});

describe('TacticLinePlayer before solving', () => {
  // One asked move: the board waits for it
  const asked = (card_type: TacticPractice['card_type']): TacticPractice => ({
    ...practice(null), card_type,
    moves: [{ uci: 'e2e4', san: 'e4', by: 'trainee', fen_before: START, card_id: 7, graded: true, accepted: ['e2e4'] }],
  });

  it.each(['find', 'spot', 'avoid'] as const)('shows only the side to move for %s', async (cardType) => {
    render(<TacticLinePlayer practice={asked(cardType)} mode="review" onNext={() => {}} />);
    expect(await screen.findByText('White to move.')).toBeTruthy();
    expect(screen.queryByText(/FIND|SPOT|AVOID/)).toBeNull();
    expect(screen.queryByText(/alice/)).toBeNull();
    expect(screen.queryByText(/e3/)).toBeNull();
  });
});

describe('TacticLinePlayer after solving', () => {
  it('shows the card type, opponent and the game move', async () => {
    render(<TacticLinePlayer practice={{ ...practice(null), card_type: 'avoid' }} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.getByText('AVOID')).toBeTruthy();
    expect(screen.getByText('vs alice')).toBeTruthy();
    expect(screen.getByText(/In the game you played e3, which allowed a tactic\./)).toBeTruthy();
  });
});

describe('TacticLinePlayer explanation by Claude', () => {
  const AI = { best_move: 'Nf7 forks king and queen.', your_move: 'Qe2 let the knight jump in.' };

  it('shows both labelled parts after the last move', async () => {
    render(<TacticLinePlayer practice={{ ...practice(null), ai_explanation: AI }} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.getByText('The best move')).toBeTruthy();
    expect(screen.getByText(AI.best_move)).toBeTruthy();
    expect(screen.getByText('Your move in the game')).toBeTruthy();
    expect(screen.getByText(AI.your_move)).toBeTruthy();
    expect(screen.queryByText(/In the game you played/)).toBeNull();
  });

  it('labels a spot card with their winning move, in drill mode too', async () => {
    render(<TacticLinePlayer practice={{ ...practice(null), card_type: 'spot', ai_explanation: AI }} mode="drill" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.getByText('Their winning move')).toBeTruthy();
  });

  it('keeps the old line without one', async () => {
    render(<TacticLinePlayer practice={{ ...practice(null), explanation: 'Nf7 forks', ai_explanation: null }} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.getByText('In the game you played e3 instead. Nf7 forks.')).toBeTruthy();
    expect(screen.queryByText('The best move')).toBeNull();
  });

  it('never shows before the puzzle is solved', async () => {
    const asked: TacticPractice = {
      ...practice(null), ai_explanation: AI,
      moves: [{ uci: 'e2e4', san: 'e4', by: 'trainee', fen_before: START, card_id: 7, graded: true, accepted: ['e2e4'] }],
    };
    render(<TacticLinePlayer practice={asked} mode="review" onNext={() => {}} />);
    await screen.findByText('White to move.');
    expect(screen.queryByText(AI.best_move)).toBeNull();
    expect(screen.queryByText('The best move')).toBeNull();
  });
});

describe('TacticLinePlayer Analyse button', () => {
  it('shows only once the puzzle is solved, in review and drill mode', async () => {
    const asked: TacticPractice = {
      ...practice(null),
      moves: [{ uci: 'e2e4', san: 'e4', by: 'trainee', fen_before: START, card_id: 7, graded: true, accepted: ['e2e4'] }],
    };
    render(<TacticLinePlayer practice={asked} mode="review" onNext={() => {}} />);
    await screen.findByText('White to move.');
    expect(screen.queryByRole('button', { name: 'Analyse' })).toBeNull();
    cleanup();

    for (const mode of ['review', 'drill'] as const) {
      render(<TacticLinePlayer practice={practice(null)} mode={mode} onNext={() => {}} />);
      expect(await screen.findByRole('button', { name: 'Analyse' })).toBeTruthy();
      cleanup();
    }
  });
});
