import { cleanup, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EndgameItem, EndgameMonth } from '../types';
import * as api from '../services/api';
import EndgamesPage from './EndgamesPage';

vi.mock('../services/api', () => ({
  getEndgameStats: vi.fn(),
  getEndgames: vi.fn(),
}));

const month = (m: string, over: Partial<EndgameMonth> = {}): EndgameMonth => ({
  month: m, win_games: 0, won: 0, win_rate: null, draw_games: 0, held: 0, held_rate: null,
  clock_losses: 0, ...over,
});
const STATS: EndgameMonth[] = [
  month('2026-11', { win_games: 4, won: 3, win_rate: 75, draw_games: 2, held: 1, held_rate: 50, clock_losses: 1 }),
  month('2026-12', { win_games: 2, won: 2, win_rate: 100, clock_losses: 2 }),
];
const ITEMS: EndgameItem[] = [
  { id: 2, played_at: '2026-12-03T18:00:00', ending_type: 'rook', ending_label: 'Rook',
    target: 'win', actual: 'loss', explained: true, in_tactics: true },
  { id: 1, played_at: '2026-11-20T10:00:00', ending_type: 'pawn', ending_label: 'King and pawn',
    target: 'draw', actual: 'loss', explained: false, in_tactics: false },
  { id: 0, played_at: '2026-11-02T10:00:00', ending_type: 'rook', ending_label: 'Rook',
    target: 'win', actual: 'draw', explained: false, in_tactics: false },
];

function renderPage() {
  return render(<MemoryRouter><EndgamesPage /></MemoryRouter>);
}

beforeEach(() => {
  vi.mocked(api.getEndgameStats).mockResolvedValue(STATS);
  vi.mocked(api.getEndgames).mockResolvedValue(ITEMS);
});
afterEach(cleanup);

describe('EndgamesPage', () => {
  it('charts both rates and notes clock losses', async () => {
    renderPage();
    expect(await screen.findByText('Endgames converted')).toBeTruthy();
    expect(screen.getByText('Won from winning')).toBeTruthy();
    expect(screen.getByText('Held from drawn')).toBeTruthy();
    expect(screen.getByText('3 lost on time, not counted')).toBeTruthy();
  });

  it('groups missed endgames by ending type with date and result', async () => {
    renderPage();
    const rook = await screen.findByRole('region', { name: 'Rook' });
    expect(within(rook).getAllByRole('listitem')).toHaveLength(2);
    expect(within(rook).getByText('Win → Loss')).toBeTruthy();
    expect(within(rook).getByText('Win → Draw')).toBeTruthy();
    expect(within(rook).getByText('Dec 3, 2026')).toBeTruthy();
    const pawn = screen.getByRole('region', { name: 'King and pawn' });
    expect(within(pawn).getByText('Draw → Loss')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/blunder/i);
  });

  it('marks items the tactics trainer already drills', async () => {
    renderPage();
    const rook = await screen.findByRole('region', { name: 'Rook' });
    const [dup, plain] = within(rook).getAllByRole('listitem');
    expect(within(dup).getByText('Trained in Tactics')).toBeTruthy();
    expect(within(plain).queryByText('Trained in Tactics')).toBeNull();
    expect(screen.getAllByText('Trained in Tactics')).toHaveLength(1);
  });

  it('shows the empty state and no clock note without items or clock losses', async () => {
    vi.mocked(api.getEndgames).mockResolvedValue([]);
    vi.mocked(api.getEndgameStats).mockResolvedValue([month('2026-12')]);
    renderPage();
    expect(await screen.findByText('No missed endgames yet')).toBeTruthy();
    expect(screen.queryByText(/lost on time/)).toBeNull();
    expect(screen.queryByRole('listitem')).toBeNull();
  });
});
