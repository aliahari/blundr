import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TacticPractice } from '../types';
import { markTaught, postTrainingRun, answerCard } from '../services/api';
import TacticTeachCard from './TacticTeachCard';

vi.mock('react-chessboard', () => ({ Chessboard: () => null }));
vi.mock('../services/api', () => ({
  markTaught: vi.fn(), postTrainingRun: vi.fn(), answerCard: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(markTaught).mockResolvedValue({ due_at: '2026-12-07T00:00:00' });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

const practice = (outcome: 'missed' | 'allowed', ai = true): TacticPractice => ({
  tactic_id: 4, card_type: outcome === 'missed' ? 'find' : 'spot', trainee_color: 'white',
  start_fen: START, moves: [], themes: ['fork'], explanation: 'e4 forks king and rook',
  played_san: 'd4', played_uci: 'd2d4', lichess_game_id: 'abc', move_number: 1, opponent: 'alice',
  played_at: '2026-11-12T10:00:00',
  ai_explanation: ai ? { best_move: 'BEST TEXT', your_move: 'YOUR TEXT' } : null,
  teach: {
    outcome, fen: START, played_uci: 'd2d4', played_san: 'd4', better_uci: 'e2e4', better_san: 'e4',
    line: outcome === 'missed'
      ? [{ uci: 'e2e4', san: 'e4' }, { uci: 'e7e5', san: 'e5' }]
      : [{ uci: 'd2d4', san: 'd4' }, { uci: 'e7e5', san: 'e5' }],
  },
});

describe('TacticTeachCard', () => {
  it('has the knight pointing at the lesson', () => {
    const { container } = render(<TacticTeachCard practice={practice('missed')} onNext={() => {}} />);
    expect(container.querySelector('svg.coach-knight')).not.toBeNull();
  });

  it('missed: heading, labels, the mistake first, plain theme chip', () => {
    render(<TacticTeachCard practice={practice('missed')} onNext={() => {}} />);
    expect(screen.getByText('You missed a tactic')).toBeTruthy();
    expect(screen.getByText('Fork')).toBeTruthy();
    const labels = screen.getAllByRole('term').map((e) => e.textContent);
    expect(labels).toEqual(['Your move in the game', 'The better move']);
  });

  it('allowed: heading, "Their tactic" label and chip prefix', () => {
    render(<TacticTeachCard practice={practice('allowed')} onNext={() => {}} />);
    expect(screen.getByText('Your move allowed a tactic')).toBeTruthy();
    expect(screen.getByText('Their tactic: Fork')).toBeTruthy();
    expect(screen.getAllByRole('term').map((e) => e.textContent)).toEqual(['Your move in the game', 'Their tactic']);
  });

  it('falls back to the rule-built text without a Claude explanation', () => {
    render(<TacticTeachCard practice={practice('missed', false)} onNext={() => {}} />);
    expect(screen.getByText('In the game you played d4 instead. e4 forks king and rook.')).toBeTruthy();
    expect(screen.queryByRole('term')).toBeNull();
  });

  it('steps through the line with the buttons and back to the start', () => {
    const shown = () => document.querySelector('.teach-stepper .line-moves')!.textContent;
    render(<TacticTeachCard practice={practice('missed')} onNext={() => {}} />);
    expect(shown()).toBe('Position from your game');
    fireEvent.click(screen.getByLabelText('Next move'));
    fireEvent.click(screen.getByLabelText('Next move'));
    expect(shown()).toBe('e4 e5');
    fireEvent.click(screen.getByLabelText('Previous move'));
    expect(shown()).toBe('e4');
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(shown()).toBe('Position from your game');
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(shown()).toBe('e4');
  });

  it('"Got it" marks it taught once, then loads the next; no run or grade is posted', async () => {
    const onNext = vi.fn();
    render(<TacticTeachCard practice={practice('missed')} onNext={onNext} />);
    fireEvent.click(screen.getByText('Got it'));
    await waitFor(() => expect(onNext).toHaveBeenCalledTimes(1));
    expect(markTaught).toHaveBeenCalledTimes(1);
    expect(markTaught).toHaveBeenCalledWith(4);
    expect(postTrainingRun).not.toHaveBeenCalled();
    expect(answerCard).not.toHaveBeenCalled();
  });

  it('a failed post shows an error and keeps the card', async () => {
    vi.mocked(markTaught).mockRejectedValue(new Error('offline'));
    const onNext = vi.fn();
    render(<TacticTeachCard practice={practice('missed')} onNext={onNext} />);
    fireEvent.click(screen.getByText('Got it'));
    await screen.findByText(/Couldn't save that/);
    expect(onNext).not.toHaveBeenCalled();
    expect(screen.getByText('Got it')).toBeTruthy();
  });
});
