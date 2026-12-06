import type { PlanArea } from '../types';

/** A fixed guess of how long one item takes, in seconds (redesign/design.md). */
const SECONDS: Record<PlanArea['area'], number> = { openings: 40, tactics: 30, endgames: 90 };

export function estimateMinutes(plan: PlanArea[]): number {
  return Math.ceil(plan.reduce((sum, p) => sum + p.todo * SECONDS[p.area], 0) / 60);
}

export type Area = PlanArea['area'];

export const STAGES: Area[] = ['openings', 'tactics', 'endgames'];

/** What is left of an area's stage: of today's goal, or of everything due when keeping going. */
export const leftOf = (plan: PlanArea[], area: Area, keepGoing: boolean): number => {
  const p = plan.find((x) => x.area === area);
  return (keepGoing ? p?.due : p?.todo) ?? 0;
};

/** The first area at or after `from` with something left; null = the session is done. */
export function nextStage(plan: PlanArea[], keepGoing: boolean, from: Area = STAGES[0]): Area | null {
  return STAGES.slice(STAGES.indexOf(from)).find((a) => leftOf(plan, a, keepGoing) > 0) ?? null;
}
