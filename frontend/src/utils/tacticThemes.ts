/** Human labels for the tactic themes the backend detects (specs/features/03-tactics). */
const THEME_LABELS: Record<string, string> = {
  hanging_piece: 'Hanging piece',
  fork: 'Fork',
  pin: 'Pin',
  skewer: 'Skewer',
  discovered_attack: 'Discovered attack',
  double_check: 'Double check',
  back_rank_mate: 'Back-rank mate',
  mate: 'Mate',
  promotion: 'Promotion',
  trapped_piece: 'Trapped piece',
  removing_defender: 'Removing the defender',
  deflection: 'Deflection',
  attraction: 'Attraction',
  clearance: 'Clearance',
  interference: 'Interference',
  intermezzo: 'Intermezzo',
  x_ray_attack: 'X-ray attack',
  quiet_move: 'Quiet move',
};

export const NO_CLEAR_THEME = 'No clear theme';

/** A theme's label; null (no theme) is "No clear theme", an unknown key is shown readably. */
export function themeLabel(theme: string | null): string {
  if (theme === null) return NO_CLEAR_THEME;
  return THEME_LABELS[theme] ?? theme.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
}
