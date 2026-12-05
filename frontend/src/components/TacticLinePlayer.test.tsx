import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { TacticHistory, TacticPractice } from '../types';
import TacticLinePlayer, { formatGameDate, historyLine } from './TacticLinePlayer';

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

const HISTORY: TacticHistory = { times: 4, answers: 12, right: 9, last_wrong_at: '2026-12-02T09:00:00' };

describe('historyLine', () => {
  it('says first time when never answered', () => {
    expect(historyLine({ times: 0, answers: 0, right: 0, last_wrong_at: null }))
      .toBe("First time you've seen this one.");
  });

  it('includes the last wrong answer', () => {
    const day = new Date('2026-12-02T09:00:00Z').toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
    expect(historyLine(HISTORY))
      .toBe(`Before today: reviewed 4 times · 9 of 12 moves right · last wrong ${day}`);
  });

  it('leaves out "last wrong" when never wrong, singular for one', () => {
    expect(historyLine({ times: 1, answers: 1, right: 1, last_wrong_at: null }))
      .toBe('Before today: reviewed 1 time · 1 of 1 move right');
  });
});

describe('TacticLinePlayer done panel', () => {
  const date = formatGameDate('2026-11-12T10:00:00');

  it('shows the game date and history in review mode', async () => {
    render(<TacticLinePlayer practice={practice(HISTORY)} mode="review" onNext={() => {}} />);
    expect((await screen.findByRole('link')).textContent).toBe(`Your game vs alice · ${date} · move 23`);
    expect(screen.getByText(/Before today: reviewed 4 times/)).toBeTruthy();
  });

  it('shows no history when it is null', async () => {
    render(<TacticLinePlayer practice={practice(null)} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.queryByText(/Before today|First time/)).toBeNull();
  });

  it('shows the date but no history in drill mode', async () => {
    render(<TacticLinePlayer practice={practice(HISTORY)} mode="drill" onNext={() => {}} />);
    expect((await screen.findByRole('link')).textContent).toContain(date);
    expect(screen.queryByText(/Before today/)).toBeNull();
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
