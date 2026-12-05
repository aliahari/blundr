import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Ring } from '../types';
import * as api from '../services/api';
import Rings from './Rings';

vi.mock('../services/api', () => ({ getToday: vi.fn() }));

afterEach(cleanup);

const RINGS: Ring[] = [
  { area: 'openings', done: 2, goal: 5 },
  { area: 'tactics', done: 10, goal: 10 },
  { area: 'endgames', done: 1, goal: 3 },
];

describe('Rings', () => {
  it('draws three rings when three areas come back', async () => {
    vi.mocked(api.getToday).mockResolvedValue(RINGS);
    const { container } = render(<MemoryRouter><Rings /></MemoryRouter>);
    const endgames = await screen.findByRole('link', { name: /Endgames/ });
    expect(endgames.getAttribute('href')).toBe('/endgames');
    expect(endgames.textContent).toContain('1 / 3');
    expect(endgames.textContent).toContain('endgames today');
    expect(container.querySelectorAll('g.ring')).toHaveLength(3);
    expect(container.querySelector('g.ring-endgames')).not.toBeNull();
    expect(screen.getAllByRole('listitem')).toHaveLength(3);
  });
});
