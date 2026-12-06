import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { TacticPractice } from '../types';
import { getTacticPractice } from '../services/api';
import TacticsPractice from './TacticsPractice';

vi.mock('../services/api', () => ({
  getTacticPractice: vi.fn(),
  getReviewStats: vi.fn(),
  REVIEW_MORE_STEP: 10,
}));
vi.mock('./TacticLinePlayer', () => ({
  default: ({ practice, onNext }: { practice: TacticPractice; onNext: () => void }) => (
    <button type="button" onClick={onNext}>Next after {practice.tactic_id}</button>
  ),
}));

afterEach(cleanup);

vi.mock('./TacticTeachCard', () => ({
  default: ({ practice, onNext }: { practice: TacticPractice; onNext: () => void }) => (
    <button type="button" onClick={onNext}>Teach {practice.tactic_id}</button>
  ),
}));

const tactic = (id: number) => ({ tactic_id: id } as TacticPractice);

describe('TacticsPractice spacing', () => {
  it('passes the tactic just shown on the next load', async () => {
    const get = vi.mocked(getTacticPractice);
    get.mockResolvedValueOnce(tactic(7)).mockResolvedValueOnce(tactic(9));
    render(<TacticsPractice />);
    fireEvent.click(await screen.findByText('Next after 7'));
    await screen.findByText('Next after 9');
    expect(get).toHaveBeenNthCalledWith(1, 0, undefined);
    expect(get).toHaveBeenNthCalledWith(2, 0, 7);
  });

  it('serves the teaching card for a tactic with teach, and loads the next after it', async () => {
    const get = vi.mocked(getTacticPractice);
    get.mockReset();
    get.mockResolvedValueOnce({ tactic_id: 3, teach: {} } as TacticPractice).mockResolvedValueOnce(tactic(5));
    render(<TacticsPractice />);
    fireEvent.click(await screen.findByText('Teach 3'));
    await screen.findByText('Next after 5');
    expect(get).toHaveBeenNthCalledWith(2, 0, 3);
  });
});

describe('TacticsPractice onRunDone', () => {
  it('is called when the player moves on from an item', async () => {
    vi.mocked(getTacticPractice).mockReset().mockResolvedValue(tactic(7));
    const done = vi.fn();
    render(<TacticsPractice onRunDone={done} />);
    fireEvent.click(await screen.findByText('Next after 7'));
    expect(done).toHaveBeenCalledTimes(1);
  });
});
