import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CourseOut, CourseStep } from '../../types';
import * as api from '../../services/api';
import CourseView from './CourseView';

vi.mock('react-chessboard', () => ({ Chessboard: () => null }));
vi.mock('../../services/api', async () => {
  const actual = await vi.importActual<typeof import('../../services/api')>('../../services/api');
  return { ...actual, getCourseStep: vi.fn(), postTrainingRun: vi.fn() };
});

afterEach(cleanup);

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const COURSE: CourseOut = {
  id: 9, color: 'white', name: 'Italian Game', eco: 'C50', depth: 6, done: 0, total: 3,
  finished: false, complete: true, drill: null, due: 0, entry_fen: '',
};
const step = (over: Partial<CourseStep> = {}): CourseStep => ({
  kind: 'yours', fen: START, move_uci: 'e2e4', move_san: 'e4', known: false, on_spine: true,
  share: null, explanation: null, their_move: null, why: '', options: [], done: 0, total: 3,
  finished: false, complete: true, drill: null, opening: null, also_good: [], out_of_theory_at: null, ...over,
});

beforeEach(() => {
  vi.mocked(api.getCourseStep).mockReset();
  vi.mocked(api.postTrainingRun).mockReset();
});

describe('CourseView', () => {
  it('offers Analyse while learning', async () => {
    vi.mocked(api.getCourseStep).mockResolvedValue(step());
    render(<CourseView course={COURSE} onExit={() => {}} />);
    expect(await screen.findByText('Play')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Analyse' })).toBeTruthy();
  });

  it('hides Analyse during a drill run', async () => {
    vi.mocked(api.getCourseStep).mockResolvedValue(step({
      known: true, drill: { line: ['e2e4'], clean_runs: 0, needed: 2 },
    }));
    render(<CourseView course={COURSE} onExit={() => {}} />);
    expect(await screen.findByText('Your move.')).toBeTruthy();
    expect(screen.getByText(/Replay 1 of 2/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Analyse' })).toBeNull();
  });
});
