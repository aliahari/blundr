import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AnalysisStatus, CourseOut, NamedLine, PlanArea, SettingsInfo, StatsOverview } from '../types';
import * as api from '../services/api';
import WelcomePage from './WelcomePage';

vi.mock('../services/api', () => ({
  finishOnboarding: vi.fn(), getSettings: vi.fn(), updateSettings: vi.fn(), startSync: vi.fn(),
  getAnalysisStatus: vi.fn(), getStatsOverview: vi.fn(), getSuggestedOpenings: vi.fn(),
  searchOpenings: vi.fn(), getCourses: vi.fn(), startCourse: vi.fn(), getTrainingPlan: vi.fn(),
}));

const status = (over: Partial<AnalysisStatus>) =>
  ({ state: 'done', games_total: 0, games_done: 0, error: null, ...over }) as AnalysisStatus;

const plan = (tacticsDue: number): PlanArea[] => [
  { area: 'openings', done: 0, goal: 5, due: 0, todo: 0 },
  { area: 'tactics', done: 0, goal: 10, due: tacticsDue, todo: tacticsDue },
  { area: 'endgames', done: 0, goal: 3, due: 0, todo: 0 },
];

const vienna: NamedLine = { eco: 'C25', name: 'Vienna Game', family: 'Vienna Game', sans: ['e4', 'e5', 'Nc3'] };

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>;
}

const onFinished = vi.fn();
const renderWelcome = () =>
  render(
    <MemoryRouter initialEntries={['/welcome']}>
      <Routes>
        <Route path="/welcome" element={<WelcomePage onFinished={onFinished} />} />
      </Routes>
      <Where />
    </MemoryRouter>,
  );

const click = async (name: string | RegExp) =>
  fireEvent.click(await screen.findByRole('button', { name }));
const where = () => screen.getByTestId('where').textContent;

/** Click through to step `n` (2 to 5), waiting for each step to show. */
const goTo = async (n: number) => {
  await click('Get started');
  for (let step = 2; step < n; step++) {
    const button = await screen.findByRole('button', { name: 'Continue' });
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(button);
    await screen.findByText(`Step ${step + 1} of 5`);
  }
};

beforeEach(() => {
  vi.mocked(api.finishOnboarding).mockResolvedValue(undefined);
  vi.mocked(api.getSettings).mockResolvedValue({ sync_game_types: ['rapid', 'blitz'] } as SettingsInfo);
  vi.mocked(api.updateSettings).mockResolvedValue({} as SettingsInfo);
  vi.mocked(api.startSync).mockResolvedValue(status({ state: 'running' }));
  vi.mocked(api.getAnalysisStatus).mockResolvedValue(status({}));
  vi.mocked(api.getStatsOverview).mockResolvedValue({ games_analyzed: 0 } as StatsOverview);
  vi.mocked(api.getSuggestedOpenings).mockResolvedValue([]);
  vi.mocked(api.searchOpenings).mockResolvedValue([]);
  vi.mocked(api.getCourses).mockResolvedValue([]);
  vi.mocked(api.getTrainingPlan).mockResolvedValue(plan(0));
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe('WelcomePage', () => {
  it('skip on step 1 finishes and leaves', async () => {
    renderWelcome();
    await click('Skip');
    await waitFor(() => expect(where()).toBe('/'));
    expect(api.finishOnboarding).toHaveBeenCalledTimes(1);
    expect(onFinished).toHaveBeenCalled();
    expect(api.startSync).not.toHaveBeenCalled();
  });

  it('still leaves when saving the skip fails', async () => {
    vi.mocked(api.finishOnboarding).mockRejectedValue(new Error('offline'));
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    renderWelcome();
    await click('Skip');
    await waitFor(() => expect(where()).toBe('/'));
    expect(onFinished).toHaveBeenCalled();
  });

  it('continue on step 2 saves game types then starts the sync', async () => {
    renderWelcome();
    await goTo(2);
    const bullet = await screen.findByRole('button', { name: 'Bullet' });
    await waitFor(() => expect(
      screen.getByRole('button', { name: 'Rapid' }).getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(bullet);
    await click('Continue');
    await waitFor(() => expect(api.startSync).toHaveBeenCalledWith(false));
    expect(api.updateSettings).toHaveBeenCalledWith({ sync_game_types: ['rapid', 'blitz', 'bullet'] });
    expect(vi.mocked(api.updateSettings).mock.invocationCallOrder[0])
      .toBeLessThan(vi.mocked(api.startSync).mock.invocationCallOrder[0]);
  });

  it('step 3 writes the goals', async () => {
    renderWelcome();
    await goTo(3);
    await click(/20 minutes/);
    await click('Continue');
    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith(
      { goal_openings: 10, goal_tactics: 20, goal_endgames: 5 }));
  });

  it('step 4 with no games offers search only', async () => {
    renderWelcome();
    await goTo(4);
    expect(await screen.findByText(/No games found/)).toBeTruthy();
    expect(screen.getByRole('searchbox', { name: /White/ })).toBeTruthy();
    expect(screen.getByRole('searchbox', { name: /Black/ })).toBeTruthy();
    expect(screen.queryByText('Suggested from your games')).toBeNull();
  });

  it('step 4 picks a course, and step 5 offers it when no tactic is due', async () => {
    vi.mocked(api.getSuggestedOpenings).mockImplementation(async (color) =>
      color === 'white' ? [{ family: 'Vienna Game', games: 4, prepared: null, line: vienna }] : []);
    vi.mocked(api.startCourse).mockResolvedValue({ id: 7, color: 'white', name: 'Vienna Game' } as CourseOut);
    renderWelcome();
    await goTo(4);
    await click(/Vienna Game/);
    await screen.findByText(/✓ Vienna Game/);
    expect(api.startCourse).toHaveBeenCalledWith('white', ['e2e4', 'e7e5', 'b1c3']);
    await click('Continue');
    await click('Start your opening course');
    await waitFor(() => expect(where()).toBe('/openings/white/courses/7/learn'));
    expect(api.finishOnboarding).toHaveBeenCalledTimes(1);
  });

  it('step 5 offers the first lesson when a tactic is due', async () => {
    vi.mocked(api.getTrainingPlan).mockResolvedValue(plan(3));
    renderWelcome();
    await goTo(5);
    await click('Your first lesson');
    await waitFor(() => expect(where()).toBe('/tactics'));
    expect(api.finishOnboarding).toHaveBeenCalledTimes(1);
  });

  it('step 4 stops waiting when the server has lost the sync (a restart)', async () => {
    vi.mocked(api.getAnalysisStatus).mockResolvedValue(status({ state: 'idle' }));
    vi.mocked(api.getStatsOverview).mockResolvedValue(
      { games_analyzed: 12, tactics_missed: 2, tactics_allowed: 1 } as StatsOverview);
    renderWelcome();
    await goTo(4);
    expect(await screen.findByText('12 games · 3 tactics found')).toBeTruthy();
  });
});
