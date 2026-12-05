import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { TacticHistory } from '../types';
import TacticHistoryStrip, { backIn, dayLabel } from './TacticHistoryStrip';

afterEach(cleanup);

const HISTORY: TacticHistory = {
  times: 3, answers: 10, right: 8, last_wrong_at: '2026-12-02T09:00:00',
  days: [
    { date: '2026-11-28', right: 3, wrong: 0 },
    { date: '2026-12-02', right: 2, wrong: 1 },
    { date: '2026-12-04', right: 3, wrong: 1 },
  ],
};
const NONE = { right: 0, answers: 0 };
const NOW = new Date('2026-12-05T12:00:00Z');

const dots = (container: HTMLElement) => Array.from(container.querySelectorAll('.history-dot'));

describe('TacticHistoryStrip', () => {
  it('draws a dot per past day, coloured by that day', () => {
    const { container } = render(<TacticHistoryStrip history={HISTORY} today="right" graded={NONE} nextDue={null} />);
    const all = dots(container);
    expect(all).toHaveLength(4);
    expect(all.slice(0, 3).map((d) => d.classList.contains('wrong'))).toEqual([false, true, true]);
    expect(all[1].getAttribute('title')).toBe(`${dayLabel('2026-12-02')}: 2 right, 1 wrong`);
  });

  it("outlines today's dot and colours it by this run", () => {
    const { container, rerender } = render(<TacticHistoryStrip history={HISTORY} today="right" graded={NONE} nextDue={null} />);
    let today = dots(container).slice(-1)[0];
    expect(today.classList.contains('today')).toBe(true);
    expect(today.classList.contains('right')).toBe(true);
    rerender(<TacticHistoryStrip history={HISTORY} today="wrong" graded={NONE} nextDue={null} />);
    today = dots(container).slice(-1)[0];
    expect(today.classList.contains('wrong')).toBe(true);
  });

  it('counts past answers plus this run', () => {
    render(<TacticHistoryStrip history={HISTORY} today="wrong" graded={{ right: 1, answers: 2 }}
      nextDue="2026-12-11T12:00:00" now={NOW} />);
    expect(screen.getByText('9 of 12 right · back in 6 days')).toBeTruthy();
    expect(screen.getByRole('img').getAttribute('aria-label'))
      .toBe('3 earlier days, 2 with a wrong answer; today wrong; 9 of 12 right · back in 6 days');
  });

  it("says first time and shows only today's dot", () => {
    const first = { times: 0, answers: 0, right: 0, last_wrong_at: null, days: [] };
    const { container } = render(<TacticHistoryStrip history={first} today="right" graded={NONE} nextDue={null} />);
    expect(dots(container)).toHaveLength(1);
    expect(screen.getByText("First time you've seen this one.")).toBeTruthy();
  });

  it('leaves out "back in" when nothing was graded', () => {
    render(<TacticHistoryStrip history={HISTORY} today="right" graded={NONE} nextDue={null} />);
    expect(screen.getByText('8 of 10 right')).toBeTruthy();
    expect(screen.queryByText(/back/)).toBeNull();
  });
});

describe('backIn', () => {
  it.each([
    ['2026-12-05T12:10:00', 'back in 10 minutes'],
    ['2026-12-05T12:00:30', 'back in 1 minute'],
    ['2026-12-05T20:00:00', 'back later today'],
    ['2026-12-06T12:00:00', 'back tomorrow'],
    ['2026-12-11T12:00:00', 'back in 6 days'],
  ])('%s -> %s', (due, text) => {
    expect(backIn(due, NOW)).toBe(text);
  });
});
