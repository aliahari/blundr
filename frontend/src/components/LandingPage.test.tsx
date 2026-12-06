import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { LICHESS_SIGN_IN_URL } from '../services/api';
import LandingPage from './LandingPage';

afterEach(cleanup);

describe('LandingPage', () => {
  it('names the four areas, with Strategy still to come', () => {
    render(<LandingPage />);
    for (const name of ['Openings', 'Tactics', 'Endgames', 'Strategy']) {
      expect(screen.getByRole('heading', { name })).toBeTruthy();
    }
    expect(screen.getByRole('heading', { name: 'Strategy' }).closest('li')!.textContent)
      .toMatch(/coming soon/i);
  });

  it('says it trains from your own games and offers one sign-in', () => {
    const { container } = render(<LandingPage />);
    expect(container.textContent).toContain('your own games');
    expect(container.textContent).toContain('never posts or plays for you');
    expect(container.textContent).not.toMatch(/anki/i);
    const links = screen.getAllByRole('link', { name: 'Sign in with Lichess' });
    expect(links).toHaveLength(1);
    expect(links[0].getAttribute('href')).toBe(LICHESS_SIGN_IN_URL);
  });

  it('shows why a sign-in failed', () => {
    render(<LandingPage signInError="Lichess said no" />);
    expect(screen.getByRole('alert').textContent).toBe('Lichess said no');
  });
});
