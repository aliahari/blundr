import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { PositionPanel as Panel } from '../../types';
import PositionPanel from './PositionPanel';

vi.mock('react-chessboard', () => ({ Chessboard: () => null }));

afterEach(cleanup);

const PANEL: Panel = {
  key: 'start', fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1', line_san: [],
  user_to_move: true, opening: null, games: 0, repertoire_move: null, candidates: [], replies: [],
  answered_pct: null, pick_blocked_at: null, theory_source: 'masters', engine_busy: false,
  usual_move_note: null,
};

describe('PositionPanel', () => {
  it('always offers Analyse (nothing is graded here)', () => {
    render(<PositionPanel color="white" panel={PANEL} line={[]} onSelectLine={() => {}} />);
    expect(screen.getByRole('button', { name: 'Analyse' })).toBeTruthy();
  });
});
