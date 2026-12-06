/** The onboarding's "daily time" choice as ring goals (specs/features/redesign/design.md).
 *  The minutes aren't stored: they only write these three values, once. */
export type DailyMinutes = 5 | 10 | 20;

export const goalsForMinutes = (m: DailyMinutes) => ({
  5: { goal_openings: 3, goal_tactics: 5, goal_endgames: 1 },
  10: { goal_openings: 5, goal_tactics: 10, goal_endgames: 3 },
  20: { goal_openings: 10, goal_tactics: 20, goal_endgames: 5 },
})[m];
