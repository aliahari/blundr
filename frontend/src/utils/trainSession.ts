import type { PlanArea } from '../types';

/** A fixed guess of how long one item takes, in seconds (redesign/design.md). */
const SECONDS: Record<PlanArea['area'], number> = { openings: 40, tactics: 30, endgames: 90 };

export function estimateMinutes(plan: PlanArea[]): number {
  return Math.ceil(plan.reduce((sum, p) => sum + p.todo * SECONDS[p.area], 0) / 60);
}
