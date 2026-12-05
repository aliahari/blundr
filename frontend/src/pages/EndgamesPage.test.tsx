import { cleanup, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EndgameItem, EndgameMonth, EndgamePractice } from '../types';
import * as api from '../services/api';
import EndgamesPage from './EndgamesPage';

vi.mock('../services/api', () => ({
  getEndgameStats: vi.fn(),
  getEndgames: vi.fn(),
  getEndgamePractice: vi.fn(),
}));

// The board itself is tested in EndgamePlayer.test.tsx
vi.mock('../components/EndgamePlayer', () => ({
  default: ({ practice, onNext }: { practice: EndgamePractice; onNext: () => void }) => (
    <div data-testid="endgame-player">
      card {practice.card_id}
      <button type="button" onClick={onNext}>Next</button>
    </div>
  ),
}));

const PRACTICE: EndgamePractice = {
  card_id: 7, endgame_id: 3, fen_start: '4k3/8/8/8/8/8/8/R3K3 w - - 0 1', target: 'win',
  player_color: 'white', played_at: '2026-11-12T10:00:00', opponent: 'alice', due_count: 2,
};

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
  vi.mocked(api.getEndgamePractice).mockReset().mockResolvedValue(null);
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

  it('trains the most urgent due endgame above the stats, then loads the next', async () => {
    vi.mocked(api.getEndgamePractice)
      .mockResolvedValueOnce(PRACTICE)
      .mockResolvedValueOnce({ ...PRACTICE, card_id: 8, due_count: 1 });
    renderPage();
    const train = await screen.findByRole('region', { name: 'Train' });
    expect(within(train).getByText('2 due')).toBeTruthy();
    expect(within(train).getByTestId('endgame-player').textContent).toContain('card 7');
    // Above the stats
    const chart = await screen.findByText('Endgames converted');
    expect(train.compareDocumentPosition(chart) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    within(train).getByRole('button', { name: 'Next' }).click();
    expect(await within(train).findByText('1 due')).toBeTruthy();
    expect(within(train).getByTestId('endgame-player').textContent).toContain('card 8');
    expect(api.getEndgamePractice).toHaveBeenCalledTimes(2);
  });

  it('says when nothing is due', async () => {
    renderPage();
    const train = await screen.findByRole('region', { name: 'Train' });
    expect(await within(train).findByText('Nothing due. Missed endgames come back here when due.')).toBeTruthy();
    expect(screen.queryByTestId('endgame-player')).toBeNull();
  });
});
