import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CourseOut, CourseVariations as Data, VariationRow } from '../../types';
import * as api from '../../services/api';
import CourseVariations from './CourseVariations';
import OpeningPicker from './OpeningPicker';

vi.mock('../../services/api', async () => {
  const actual = await vi.importActual<typeof import('../../services/api')>('../../services/api');
  return {
    ...actual, getCourseVariations: vi.fn(), getCourses: vi.fn(), getSuggestedOpenings: vi.fn(),
  };
});

afterEach(cleanup);
beforeEach(() => {
  vi.mocked(api.getCourseVariations).mockReset();
});

const COURSE: CourseOut = {
  id: 4, color: 'white', name: 'Vienna Game', eco: 'C25', depth: 6, done: 2, total: 5,
  finished: false, complete: true, drill: null, due: 0, entry_fen: '',
};
const row = (over: Partial<VariationRow> = {}): VariationRow => ({
  moves: ['e4', 'e5', 'Nc3', 'Nf6', 'f4'], branch_ply: 3, opening: null, due: false,
  met: 0, completed: 0, exits: 0, last_exit: null, ...over,
});
const data = (over: Partial<Data> = {}): Data => ({
  games: 0, early_exits: 0, last_early_exit: null, to_learn: 0, variations: [row()], ...over,
});
const EXIT = {
  played_at: '2026-11-12T10:00:00', lichess_url: 'https://lichess.org/abc12345#5', ply: 5,
  played_san: 'c3', expected_san: 'Be2', before_learned: false,
};

describe('CourseVariations', () => {
  it('folds the moves before the branch point', async () => {
    vi.mocked(api.getCourseVariations).mockResolvedValue(data());
    render(<CourseVariations course={COURSE} />);
    expect(await screen.findByText('… 2.Nc3 Nf6 3.f4')).toBeTruthy();
  });

  it('says so when a variation never came up', async () => {
    vi.mocked(api.getCourseVariations).mockResolvedValue(data());
    render(<CourseVariations course={COURSE} />);
    expect(await screen.findByText('Not met in your games yet')).toBeTruthy();
  });

  it('links the last exit to the game and flags a game from before it was learned', async () => {
    vi.mocked(api.getCourseVariations).mockResolvedValue(data({
      variations: [row({ met: 3, completed: 1, exits: 2, last_exit: { ...EXIT, before_learned: true } })],
    }));
    render(<CourseVariations course={COURSE} />);
    const link = await screen.findByRole('link');
    expect(link.getAttribute('href')).toBe('https://lichess.org/abc12345#5');
    expect(screen.getByText(/you played 3\.c3, the course plays 3\.Be2/)).toBeTruthy();
    expect(screen.getByText(/before you learned it/)).toBeTruthy();
    expect(screen.getByText(/left 2 times/)).toBeTruthy();
    expect(screen.getByText('Met in 3 games · played to the end in 1')).toBeTruthy();
  });

  it('does not flag a game played after it was learned', async () => {
    vi.mocked(api.getCourseVariations).mockResolvedValue(data({
      variations: [row({ met: 1, exits: 1, last_exit: EXIT })],
    }));
    render(<CourseVariations course={COURSE} />);
    await screen.findByRole('link');
    expect(screen.queryByText(/before you learned it/)).toBeNull();
  });

  it('shows early exits only when there are some', async () => {
    vi.mocked(api.getCourseVariations).mockResolvedValue(data({ games: 7 }));
    const { unmount } = render(<CourseVariations course={COURSE} />);
    expect(await screen.findByText(/came up in 7 of your games/)).toBeTruthy();
    expect(screen.queryByText(/before the variations split/)).toBeNull();
    unmount();
    vi.mocked(api.getCourseVariations).mockResolvedValue(data({
      games: 7, early_exits: 4, last_early_exit: EXIT,
    }));
    render(<CourseVariations course={COURSE} />);
    expect(await screen.findByText(/before the variations split 4 times/)).toBeTruthy();
  });
});

describe('course list total', () => {
  it('says "so far" only while the course is not fully mapped', async () => {
    vi.mocked(api.getSuggestedOpenings).mockResolvedValue([]);
    vi.mocked(api.getCourses).mockResolvedValue([
      { ...COURSE, id: 1, name: 'Mapped', complete: true },
      { ...COURSE, id: 2, name: 'Mapping', complete: false },
    ]);
    render(<OpeningPicker color="white" onStart={() => {}} />);
    expect(await screen.findByText('2 of 5')).toBeTruthy();
    expect(screen.getByText('2 of 5 so far')).toBeTruthy();
  });
});
