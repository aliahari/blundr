import { useEffect, useState } from 'react';
import { getEndgameStats, getEndgames } from '../services/api';
import type { EndgameItem, EndgameMonth } from '../types';
import ComboChart from '../components/ComboChart';
import EndgameQueue from '../components/EndgameQueue';
import { monthLabel } from './TacticsStatsPage';
import { useChartColors } from '../utils/themeColors';

const RESULT: Record<string, string> = { win: 'Win', draw: 'Draw', loss: 'Loss' };

const playedOn = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

/** Items grouped by ending label, the most frequent type first (ties by label). */
function byType(items: EndgameItem[]): [string, EndgameItem[]][] {
  const groups = new Map<string, EndgameItem[]>();
  for (const item of items) {
    const list = groups.get(item.ending_label) ?? [];
    list.push(item);
    groups.set(item.ending_label, list);
  }
  return [...groups.entries()].sort(
    ([a, x], [b, y]) => y.length - x.length || a.localeCompare(b),
  );
}

/**
 * Endgames (specs/features/04-endgames/design.md D8, D10, R5): the Train section plays the most
 * urgent due endgame card out on the board; below it, how often endgames expected to be won
 * were won and expected to be drawn were held, per month, then the missed ones by ending type.
 */
export default function EndgamesPage() {
  const chart = useChartColors();
  const [stats, setStats] = useState<EndgameMonth[] | null>(null);
  const [items, setItems] = useState<EndgameItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const fail = (err: unknown) => {
      if (live) setError(err instanceof Error ? err.message : 'Failed to load endgames');
    };
    getEndgameStats().then((s) => { if (live) setStats(s); }).catch(fail);
    getEndgames().then((i) => { if (live) setItems(i); }).catch(fail);
    return () => { live = false; };
  }, []);

  const clockLosses = stats?.reduce((sum, m) => sum + m.clock_losses, 0) ?? 0;

  return (
    <div className="dashboard endgames-page">
      <h2>Endgames</h2>
      {error && <div className="error-message">{error}</div>}

      <EndgameQueue />

      {stats && (
        <div>
          <ComboChart
            title="Endgames converted"
            points={stats.map((m) => ({
              date: m.month,
              bar: m.win_games + m.draw_games,
              line: m.win_rate,
              line2: m.held_rate,
            }))}
            barLabel="Endgames counted"
            lineLabel="Won from winning"
            line2Label="Held from drawn"
            barColor={chart.muted}
            lineColor={chart.green}
            line2Color={chart.purple}
            lineMax={100}
            lineSuffix="%"
            labelEvery={3}
            formatDate={monthLabel}
          />
          {clockLosses > 0 && (
            <p className="endgames-clock-note">{clockLosses} lost on time, not counted</p>
          )}
        </div>
      )}

      {items && (
        <section className="chart-card" aria-labelledby="missed-endgames-title">
          <div className="chart-header">
            <h4 className="chart-title" id="missed-endgames-title">Missed endgames</h4>
          </div>
          {items.length === 0 ? (
            <p className="chart-note">No missed endgames yet</p>
          ) : (
            byType(items).map(([label, group]) => (
              <section key={label} className="endgame-group" aria-label={label}>
                <h5>{label} <span className="muted">({group.length})</span></h5>
                <ul>
                  {group.map((item) => (
                    <li key={item.id}>
                      <span>{playedOn(item.played_at)}</span>
                      <span>{RESULT[item.target]} → {RESULT[item.actual]}</span>
                      {item.in_tactics && <span className="muted">Trained in Tactics</span>}
                    </li>
                  ))}
                </ul>
              </section>
            ))
          )}
        </section>
      )}
    </div>
  );
}
