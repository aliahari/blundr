import { describe, expect, it } from 'vitest';
import { goalsForMinutes } from './goals';

describe('goalsForMinutes', () => {
  it('scales the three ring goals with the daily time', () => {
    expect(goalsForMinutes(5)).toEqual({ goal_openings: 3, goal_tactics: 5, goal_endgames: 1 });
    expect(goalsForMinutes(10)).toEqual({ goal_openings: 5, goal_tactics: 10, goal_endgames: 3 });
    expect(goalsForMinutes(20)).toEqual({ goal_openings: 10, goal_tactics: 20, goal_endgames: 5 });
  });
});
