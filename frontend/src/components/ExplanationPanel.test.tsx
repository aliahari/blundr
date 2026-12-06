import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ExplanationPanel from './ExplanationPanel';

vi.mock('../services/api', () => ({
  getExplanation: vi.fn().mockResolvedValue({
    id: 1, their_move: null, why_this_move: 'WHY', plan: 'PLAN', pawn_structure: null, source: 'claude',
  }),
  writeExplanation: vi.fn(),
}));

afterEach(cleanup);

it('has the knight pointing at an explanation', async () => {
  const { container } = render(<ExplanationPanel positionKey="k" moveUci="e2e4" moveSan="e4" isOwner={false} />);
  await screen.findByText('WHY');
  expect(container.querySelector('svg.coach-knight')).not.toBeNull();
});
