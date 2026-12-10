import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TacticHistory, TacticPractice } from '../types';
import { answerCard } from '../services/api';
import TacticLinePlayer, { formatGameDate } from './TacticLinePlayer';

// The board's props are kept so a test can drop a piece
let board: { onPieceDrop: (from: string, to: string, piece: string) => boolean } | null = null;
vi.mock('react-chessboard', () => ({
  Chessboard: (props: any) => { board = props; return null; },
}));
const drop = (from: string, to: string, piece = 'wP') => act(() => { board!.onPieceDrop(from, to, piece); });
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
    fireEvent.click(screen.getByText('Why?'));
    expect(screen.getByText(/In the game you played e3, which allowed a tactic\./)).toBeTruthy();
  });
});

describe('TacticLinePlayer explanation by Claude', () => {
  const AI = { best_move: 'Nf7 forks king and queen.', your_move: 'Qe2 let the knight jump in.' };

  it('shows both labelled parts after the last move', async () => {
    render(<TacticLinePlayer practice={{ ...practice(null), ai_explanation: AI }} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.queryByText(AI.best_move)).toBeNull(); // behind "Why?" after a clean solve
    fireEvent.click(screen.getByText('Why?'));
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
    fireEvent.click(screen.getByText('Why?'));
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

describe('TacticLinePlayer repeated game move and Why? (teach-first.md, T2)', () => {
  const AI = { best_move: 'BEST TEXT', your_move: 'YOUR TEXT' };
  // One asked move, e4; the game move was e3
  const quiz = (card_type: TacticPractice['card_type'] = 'find'): TacticPractice => ({
    ...practice(null), card_type, ai_explanation: AI, played_uci: 'e2e3',
    moves: [{ uci: 'e2e4', san: 'e4', by: 'trainee', fen_before: START, card_id: 7, graded: true, accepted: ['e2e4'] }],
  });
  beforeEach(() => {
    vi.mocked(answerCard).mockResolvedValue({ due_at: '2026-12-08T00:00:00' } as any);
  });
  const GAME_MOVE = "That's the move you played in the game.";

  it('the game move on a find card shows the line and the explanation', async () => {
    render(<TacticLinePlayer practice={quiz()} mode="review" onNext={() => {}} />);
    await screen.findByText('White to move.');
    drop('e2', 'e3');
    expect(screen.getByText(GAME_MOVE)).toBeTruthy();
    expect(screen.getByText('YOUR TEXT')).toBeTruthy();
    expect(screen.getByText(/The move here is/)).toBeTruthy();
    expect(screen.queryByText('Why?')).toBeNull();
  });

  it('another wrong move shows only Why?, which opens the explanation', async () => {
    render(<TacticLinePlayer practice={quiz()} mode="review" onNext={() => {}} />);
    await screen.findByText('White to move.');
    drop('a2', 'a3');
    expect(screen.queryByText(GAME_MOVE)).toBeNull();
    expect(screen.queryByText('YOUR TEXT')).toBeNull();
    fireEvent.click(screen.getByText('Why?'));
    expect(screen.getByText('YOUR TEXT')).toBeTruthy();
  });

  it('a spot card has no game move text, only Why?', async () => {
    render(<TacticLinePlayer practice={quiz('spot')} mode="review" onNext={() => {}} />);
    await screen.findByText('White to move.');
    drop('e2', 'e3');
    expect(screen.queryByText(GAME_MOVE)).toBeNull();
    expect(screen.getByText('Why?')).toBeTruthy();
  });

  it('after a run where it was shown, the explanation stays open once solved', async () => {
    render(<TacticLinePlayer practice={quiz()} mode="review" onNext={() => {}} />);
    await screen.findByText('White to move.');
    drop('e2', 'e3');
    drop('e2', 'e4');
    await screen.findByRole('link');
    expect(screen.getByText('YOUR TEXT')).toBeTruthy();
    expect(screen.queryByText('Why?')).toBeNull();
  });

  it('drill mode shows neither', async () => {
    render(<TacticLinePlayer practice={quiz()} mode="drill" onNext={() => {}} />);
    await screen.findByText('White to move.');
    drop('e2', 'e3');
    expect(screen.queryByText(GAME_MOVE)).toBeNull();
    expect(screen.queryByText('Why?')).toBeNull();
    expect(screen.queryByText('YOUR TEXT')).toBeNull();
  });
});

describe('TacticLinePlayer theme chips (teach-first.md, T3)', () => {
  const chips = async (card_type: TacticPractice['card_type']) => {
    render(<TacticLinePlayer practice={{ ...practice(null), card_type }} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    return Array.from(document.querySelectorAll('.theme-chip')).map((e) => e.textContent);
  };
  it('prefixes spot and avoid chips, not find', async () => {
    expect(await chips('avoid')).toEqual(['Their tactic: Fork']);
    cleanup();
    expect(await chips('spot')).toEqual(['Their tactic: Fork']);
    cleanup();
    expect(await chips('find')).toEqual(['Fork']);
  });
});

describe('TacticLinePlayer other accepted moves', () => {
  // One trainee move, not asked (graded false): it plays itself and the line is done
  const withAccepted = (accepted: string[] | null, card_type: TacticPractice['card_type'] = 'find'): TacticPractice => ({
    ...practice(null), card_type,
    moves: [{ uci: 'e2e4', san: 'e4', by: 'trainee', fen_before: START, card_id: null, graded: false, accepted }],
  });

  it('lists the others in SAN after solving, not the solution', async () => {
    render(<TacticLinePlayer practice={withAccepted(['e2e4', 'd2d4', 'g1f3'])} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.getByText('Also good: d4, Nf3.')).toBeTruthy();
  });

  it('says "Also safe" on an avoid card and caps the list', async () => {
    const many = ['e2e4', 'a2a3', 'b2b3', 'c2c3', 'd2d3', 'f2f3', 'g2g3'];
    render(<TacticLinePlayer practice={withAccepted(many, 'avoid')} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.getByText('Also safe: a3, b3, c3, d3 and 2 more.')).toBeTruthy();
  });

  it('shows nothing when the solution is the only move', async () => {
    render(<TacticLinePlayer practice={withAccepted(['e2e4'])} mode="review" onNext={() => {}} />);
    await screen.findByRole('link');
    expect(screen.queryByText(/Also (good|safe)/)).toBeNull();
  });

  it('is hidden before solving', async () => {
    const asked: TacticPractice = {
      ...practice(null),
      moves: [{ uci: 'e2e4', san: 'e4', by: 'trainee', fen_before: START, card_id: 7, graded: true, accepted: ['e2e4', 'd2d4'] }],
    };
    render(<TacticLinePlayer practice={asked} mode="review" onNext={() => {}} />);
    await screen.findByText('White to move.');
    expect(screen.queryByText(/Also good/)).toBeNull();
  });
});
