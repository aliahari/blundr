import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AnalysisStatus, PlanArea, StatsOverview } from '../types';
import * as api from '../services/api';
import { estimateMinutes } from '../utils/trainSession';
import HomePage from './HomePage';

vi.mock('../services/api', () => ({
  getStatsOverview: vi.fn(), getTimeline: vi.fn(), getTacticRate: vi.fn(),
  getRepertoireDepth: vi.fn(), getTrainingPlan: vi.fn(), getToday: vi.fn(),
  startSync: vi.fn(), getAnalysisStatus: vi.fn(), ApiError: class extends Error {},
}));

const plan = (o: number, t: number, e: number, done = 0): PlanArea[] => [
  { area: 'openings', done, goal: 5, due: o, todo: o },
  { area: 'tactics', done, goal: 10, due: t, todo: t },
  { area: 'endgames', done, goal: 3, due: e, todo: e },
];

const overview = (games: number): StatsOverview => ({
  games_analyzed: games, tactics_missed: 0, tactics_allowed: 0, tactics_mastered: 0,
  due_now: 0, reviews_done: 0,
});

const status = (over: Partial<AnalysisStatus>) =>
  ({ state: 'skipped', games_total: 0, games_done: 0, ...over }) as AnalysisStatus;

const renderHome = () =>
  render(<MemoryRouter><HomePage hasLichessAccount name="Ali" /></MemoryRouter>);

beforeEach(() => {
  vi.mocked(api.getStatsOverview).mockResolvedValue(overview(20));
  vi.mocked(api.getTimeline).mockResolvedValue([]);
  vi.mocked(api.getTacticRate).mockResolvedValue([]);
  vi.mocked(api.getRepertoireDepth).mockResolvedValue([]);
  vi.mocked(api.getToday).mockResolvedValue([]);
  vi.mocked(api.getTrainingPlan).mockResolvedValue(plan(4, 12, 2));
  vi.mocked(api.startSync).mockResolvedValue(status({}));
});
afterEach(cleanup);

describe('HomePage', () => {
  it('shows Start training with the plan', async () => {
    renderHome();
    const start = await screen.findByRole('link', { name: 'Start training' });
    expect(start.getAttribute('href')).toBe('/train');
    expect(screen.getByText(/4 openings · 12 tactics · 2 endgames · about 12 min/)).toBeTruthy();
    expect(screen.getByText(/Ali/)).toBeTruthy();
    expect(screen.getByRole('link', { name: /Tactics.*12 due/ }).getAttribute('href')).toBe('/tactics');
  });

  it('leaves out areas with nothing to do', async () => {
    vi.mocked(api.getTrainingPlan).mockResolvedValue(plan(0, 1, 0));
    renderHome();
    expect(await screen.findByText('1 tactic · about 1 min')).toBeTruthy();
  });

  it('is done for today when nothing is left', async () => {
    vi.mocked(api.getTrainingPlan).mockResolvedValue(plan(0, 0, 0));
    renderHome();
    expect(await screen.findByText('Done for today')).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Start training' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Woodpecker' }).getAttribute('href')).toBe('/tactics/woodpecker');
    expect(screen.getByRole('link', { name: 'Learn a new variation' }).getAttribute('href')).toBe('/openings');
  });

  it('shows the sync progress on a first sync', async () => {
    vi.mocked(api.getStatsOverview).mockResolvedValue(overview(0));
    vi.mocked(api.getTrainingPlan).mockResolvedValue(plan(0, 0, 0));
    vi.mocked(api.startSync).mockResolvedValue(status({ state: 'running', games_total: 40, games_done: 3 }));
    renderHome();
    expect(await screen.findByText(/3 \/ 40 games/)).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Start training' })).toBeNull();
    expect(screen.queryByText('Done for today')).toBeNull();
  });
});

describe('estimateMinutes', () => {
  it('adds up a guess per item, rounded up', () => {
    expect(estimateMinutes(plan(4, 12, 2))).toBe(12);
    expect(estimateMinutes(plan(0, 0, 0))).toBe(0);
    expect(estimateMinutes(plan(0, 1, 0))).toBe(1);
  });
});
