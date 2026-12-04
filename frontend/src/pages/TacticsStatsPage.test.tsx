import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TacticThemes } from '../types';
import * as api from '../services/api';
import TacticsStatsPage from './TacticsStatsPage';

vi.mock('../services/api', () => ({
  getTacticRate: vi.fn(),
  getTacticThemes: vi.fn(),
}));

const MONTHS = ['2026-11', '2026-12'];
const month = (m: string, missed: number, found: number) => ({
  month: m, missed, allowed: 0, found, miss_rate: missed + found >= 2 ? missed / (missed + found) : null,
});
const THEMES: TacticThemes = {
  months: MONTHS,
  themes: [
    { theme: 'fork', missed: 3, allowed: 1, found: 1, miss_rate: 0.75,
      by_month: [month('2026-11', 2, 0), month('2026-12', 1, 1)] },
    { theme: null, missed: 3, allowed: 0, found: 0, miss_rate: 1,
      by_month: [month('2026-11', 0, 0), month('2026-12', 3, 0)] },
  ],
};

let search = '';
function Spy() {
  search = useLocation().search;
  return null;
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/stats/tactics']}>
      <Routes>
        <Route path="/stats/tactics" element={<><TacticsStatsPage /><Spy /></>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.mocked(api.getTacticRate).mockResolvedValue([]);
  vi.mocked(api.getTacticThemes).mockResolvedValue(THEMES);
});
afterEach(cleanup);

describe('TacticsStatsPage', () => {
  it('selects a theme on row click and clears it on a second click', async () => {
    renderPage();
    const fork = await screen.findByRole('button', { name: 'Fork' });
    expect(screen.queryByText('Fork: miss rate by month')).toBeNull();

    fireEvent.click(fork);
    await waitFor(() => expect(search).toBe('?theme=fork'));
    expect(screen.getByText('Fork: miss rate by month')).toBeTruthy();
    expect(fork.getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(screen.getByRole('button', { name: 'Fork' }));
    await waitFor(() => expect(search).toBe(''));
    expect(screen.queryByText('Fork: miss rate by month')).toBeNull();
  });

  it('selects "no clear theme" as theme=none', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'No clear theme' }));
    await waitFor(() => expect(search).toBe('?theme=none'));
    expect(screen.getByText('No clear theme: miss rate by month')).toBeTruthy();
  });

  it('shows the empty state without themes', async () => {
    vi.mocked(api.getTacticThemes).mockResolvedValue({ months: MONTHS, themes: [] });
    renderPage();
    expect(await screen.findByText(/once a theme has come up 3 times/)).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
  });
});
