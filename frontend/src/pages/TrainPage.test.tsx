import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { PlanArea } from '../types';
import * as api from '../services/api';
import TrainPage from './TrainPage';

vi.mock('../services/api', () => ({ getTrainingPlan: vi.fn() }));
vi.mock('../components/Rings', () => ({ default: () => <div>rings</div> }));
const { player } = vi.hoisted(() => ({
  player: (name: string) => ({
    default: ({ onRunDone }: { onRunDone?: () => void }) => (
      <button type="button" onClick={onRunDone}>finish {name}</button>
    ),
  }),
}));
vi.mock('../components/OpeningPractice', () => player('opening'));
vi.mock('../components/TacticsPractice', () => player('tactic'));
vi.mock('../components/EndgameQueue', () => player('endgame'));

const plan = (o: number, t: number, e: number, done = [0, 0, 0], due = [o, t, e]): PlanArea[] =>
  (['openings', 'tactics', 'endgames'] as const).map((area, i) =>
    ({ area, done: done[i], goal: 5, due: due[i], todo: [o, t, e][i] }));

const get = () => vi.mocked(api.getTrainingPlan);
const renderPage = () => render(<MemoryRouter><TrainPage isOwner={false} /></MemoryRouter>);

beforeEach(() => { get().mockReset(); });
afterEach(cleanup);

describe('TrainPage', () => {
  it('runs a stage, the between screen, the next stage and done', async () => {
    get().mockResolvedValueOnce(plan(1, 10, 0))
      .mockResolvedValueOnce(plan(0, 10, 0, [5, 0, 0]))
      .mockResolvedValueOnce(plan(0, 0, 0, [5, 5, 0]));
    renderPage();
    fireEvent.click(await screen.findByText('finish opening'));
    expect(await screen.findByText('Openings done ✓ · next: 10 tactics')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    fireEvent.click(await screen.findByText('finish tactic'));
    expect(await screen.findByText('Done for today')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Keep going' })).toBeNull();
  });

  it('stays in a stage while something is left of it', async () => {
    get().mockResolvedValueOnce(plan(2, 0, 0)).mockResolvedValueOnce(plan(1, 0, 0));
    renderPage();
    fireEvent.click(await screen.findByText('finish opening'));
    await vi.waitFor(() => expect(get()).toHaveBeenCalledTimes(2));
    expect(screen.getByText('finish opening')).toBeTruthy();
  });

  it('goes straight to done when nothing is due', async () => {
    get().mockResolvedValue(plan(0, 0, 0));
    renderPage();
    expect(await screen.findByText('Done for today')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Keep going' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Back to Home' })).toBeTruthy();
  });

  it('keeps going past the goals while anything is due', async () => {
    get().mockResolvedValueOnce(plan(0, 0, 0, [5, 5, 5], [0, 4, 0]))
      .mockResolvedValueOnce(plan(0, 0, 0, [5, 6, 5], [0, 3, 0]));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Keep going' }));
    fireEvent.click(await screen.findByText('finish tactic'));
    await vi.waitFor(() => expect(get()).toHaveBeenCalledTimes(2));
    expect(screen.getByText('finish tactic')).toBeTruthy();
  });

  it('can skip to the next area', async () => {
    get().mockResolvedValue(plan(1, 2, 0));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Skip this area' }));
    expect(await screen.findByText('finish tactic')).toBeTruthy();
  });

  it('offers Retry and Stop when the plan cannot be read', async () => {
    get().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(plan(1, 0, 0));
    renderPage();
    expect(await screen.findByText('offline')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Stop for today' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('finish opening')).toBeTruthy();
  });
});
