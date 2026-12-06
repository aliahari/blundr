import { describe, expect, it } from 'vitest';
import type { PlanArea } from '../types';
import { nextStage } from './trainSession';

const area = (a: PlanArea['area'], todo: number, due = todo): PlanArea =>
  ({ area: a, done: 0, goal: 5, due, todo });
const plan = (o: number, t: number, e: number) =>
  [area('openings', o), area('tactics', t), area('endgames', e)];

describe('nextStage', () => {
  it('starts at the first area with todo', () => {
    expect(nextStage(plan(2, 3, 1), false)).toBe('openings');
  });
  it('skips an area with todo 0', () => {
    expect(nextStage(plan(0, 3, 1), false)).toBe('tactics');
  });
  it('is null when nothing is left', () => {
    expect(nextStage(plan(0, 0, 0), false)).toBeNull();
  });
  it('skips an area done past its goal unless keeping going', () => {
    const p = [area('openings', 0, 5), area('tactics', 1), area('endgames', 0)];
    expect(nextStage(p, false)).toBe('tactics');
    expect(nextStage(p, true)).toBe('openings');
  });
  it('uses due when keeping going', () => {
    const p = [area('openings', 0), area('tactics', 0), area('endgames', 0, 2)];
    expect(nextStage(p, true)).toBe('endgames');
  });
  it('starts looking at `from`', () => {
    expect(nextStage(plan(2, 3, 1), false, 'tactics')).toBe('tactics');
    expect(nextStage(plan(2, 0, 0), false, 'tactics')).toBeNull();
  });
});
