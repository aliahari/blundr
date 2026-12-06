import { Link } from 'react-router-dom';
import type { RatePhase, TacticRatePoint } from '../types';
import ComboChart from './ComboChart';
import { useChartColors } from '../utils/themeColors';

// Tactical-mistake rate chart (Phase 1 R4.4, app-structure W2). A rate from a handful of games is
// noise, so the line only appears once there are RATE_MIN_WEEKS weeks with
// at least RATE_MIN_GAMES games each.
export const RATE_WEEKS = 12;
const RATE_MIN_WEEKS = 4;
const RATE_MIN_GAMES = 5;
const RATE_PHASES: { id: RatePhase; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'opening', label: 'Opening' },
  { id: 'middlegame', label: 'Middlegame' },
  { id: 'endgame', label: 'Endgame' },
];
const TITLE = 'Tactical mistakes per 100 moves';

interface TacticRateChartProps {
  points: TacticRatePoint[];
  phase: RatePhase;
  onPhaseChange: (phase: RatePhase) => void;
  /** Links the title (and a "Themes →" link) to this path, as on Home */
  titleLink?: string;
}

/**
 * "Tactical mistakes per 100 moves", on Home and on the tactics stats page
 * (specs/features/03-tactics/progress-stats.md D1): one component so they can't drift.
 * Data fetching stays with the page.
 */
export default function TacticRateChart({ points, phase, onPhaseChange, titleLink }: TacticRateChartProps) {
  const chart = useChartColors();
  // The game count per week is the same whatever the phase filter, so
  // "enough data" doesn't flicker when switching phases.
  const solidWeeks = points.filter(p => p.games >= RATE_MIN_GAMES).length;
  const themesLink = titleLink && (
    <Link className="chart-link" to={titleLink}>Themes →</Link>
  );

  if (solidWeeks < RATE_MIN_WEEKS) {
    return (
      <div className="chart-card">
        <div className="chart-header">
          <h4 className="chart-title">
            {titleLink ? <Link className="chart-title-link" to={titleLink}>{TITLE}</Link> : TITLE}
          </h4>
          {themesLink}
        </div>
        <p className="chart-note">
          Not enough games yet. This chart appears once you have {RATE_MIN_WEEKS} weeks
          with at least {RATE_MIN_GAMES} analyzed games each
          ({solidWeeks} so far).
        </p>
      </div>
    );
  }

  return (
    <ComboChart
      title={TITLE}
      titleLink={titleLink}
      points={points.map(p => ({ date: p.week, bar: p.games, line: p.rate }))}
      barLabel="Games"
      lineLabel="Tactics missed or allowed per 100 of your moves"
      barColor={chart.muted}
      lineColor={chart.red}
      labelEvery={3}
      actions={
        <div className="chart-actions">
          <div className="chart-filter" role="group" aria-label="Game phase">
            {RATE_PHASES.map(ph => (
              <button
                key={ph.id}
                type="button"
                className={`btn btn-secondary ${phase === ph.id ? 'btn-active' : ''}`}
                aria-pressed={phase === ph.id}
                onClick={() => onPhaseChange(ph.id)}
              >
                {ph.label}
              </button>
            ))}
          </div>
          {themesLink}
        </div>
      }
    />
  );
}
