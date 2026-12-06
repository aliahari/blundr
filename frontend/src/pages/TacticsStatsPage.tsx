import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { getTacticRate, getTacticThemes } from '../services/api';
import type { RatePhase, TacticRatePoint, TacticThemes, ThemeTrend } from '../types';
import ComboChart from '../components/ComboChart';
import Sparkline from '../components/Sparkline';
import TacticRateChart, { RATE_WEEKS } from '../components/TacticRateChart';
import { themeLabel } from '../utils/tacticThemes';
import { useChartColors } from '../utils/themeColors';

const MONTHS = 12;

/** The `?theme=` value of a theme row: its key, or "none" for no clear theme. */
const themeParam = (theme: string | null) => theme ?? 'none';

/** "Jan ’26" from "2026-01" (the theme chart's dates are YYYY-MM-01). */
export const monthLabel = (month: string): string => {
  const [year, mon] = month.split('-').map(Number);
  const name = new Date(year, mon - 1, 1).toLocaleDateString('en-US', { month: 'short' });
  return `${name} ’${String(year).slice(2)}`;
};

const pct = (rate: number | null) =>
  rate === null ? <span className="muted">–</span> : `${Math.round(rate * 100)}%`;

/**
 * Tactics progress (specs/features/03-tactics/progress-stats.md D1): the mistake-rate chart,
 * every theme's miss rate with its monthly trend, and one theme's chart when a row is picked
 * (`?theme=`, "none" = no clear theme). Reached from Home's tactics chart.
 */
export default function TacticsStatsPage() {
  const chart = useChartColors();
  const [rate, setRate] = useState<TacticRatePoint[]>([]);
  const [phase, setPhase] = useState<RatePhase>('all');
  const [data, setData] = useState<TacticThemes | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [params, setParams] = useSearchParams();
  const selected = params.get('theme');

  const loadRate = useCallback(async (p: RatePhase) => {
    try {
      setRate(await getTacticRate(RATE_WEEKS, p));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load the tactics chart');
    }
  }, []);

  useEffect(() => {
    let live = true;
    loadRate('all');
    getTacticThemes(MONTHS)
      .then((d) => { if (live) setData(d); })
      .catch((err) => { if (live) setError(err instanceof Error ? err.message : 'Failed to load themes'); });
    return () => { live = false; };
  }, [loadRate]);

  const changePhase = (p: RatePhase) => {
    setPhase(p);
    loadRate(p);
  };

  const toggle = (t: ThemeTrend) => {
    const key = themeParam(t.theme);
    setParams(selected === key ? {} : { theme: key }, { replace: true });
  };

  const current = data?.themes.find((t) => themeParam(t.theme) === selected) ?? null;

  return (
    <div className="dashboard tactics-stats">
      <Link className="link-button" to="/">← Home</Link>
      {error && <div className="error-message">{error}</div>}

      <TacticRateChart points={rate} phase={phase} onPhaseChange={changePhase} />

      <section className="chart-card" aria-labelledby="themes-title">
        <div className="chart-header">
          <h4 className="chart-title" id="themes-title">Themes</h4>
          <span className="chart-note">Miss rate by month, last {MONTHS} months</span>
        </div>
        {data && data.themes.length === 0 && (
          <p className="chart-note">
            Themes show up here once a theme has come up 3 times in your games.
          </p>
        )}
        {data && data.themes.length > 0 && (
          <div className="table-scroll">
            <table className="position-table theme-trends">
              <thead>
                <tr>
                  <th scope="col">Theme</th>
                  <th scope="col" title="You had the tactic and didn't play it">Missed</th>
                  <th scope="col" title="Your opponent had it after your move">Allowed</th>
                  <th scope="col" title="Missed / (missed + found), all time">Miss rate</th>
                  <th scope="col">Trend</th>
                </tr>
              </thead>
              <tbody>
                {data.themes.map((t) => {
                  const key = themeParam(t.theme);
                  const on = key === selected;
                  return (
                    <tr
                      key={key}
                      className={`clickable${on ? ' is-selected' : ''}`}
                      onClick={() => toggle(t)}
                    >
                      <th scope="row">
                        <button type="button" className="theme-row-button" aria-pressed={on}>
                          {themeLabel(t.theme)}
                        </button>
                      </th>
                      <td>{t.missed}</td>
                      <td>{t.allowed}</td>
                      <td>{pct(t.miss_rate)}</td>
                      <td>
                        <Sparkline
                          values={t.by_month.map((m) => m.miss_rate)} max={1} color={chart.red}
                        />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {current && (
        <ComboChart
          title={`${themeLabel(current.theme)}: miss rate by month`}
          points={current.by_month.map((m) => ({
            date: m.month,
            bar: m.missed + m.found,
            line: m.miss_rate === null ? null : Math.round(m.miss_rate * 100),
          }))}
          barLabel="Moments (missed + found)"
          lineLabel="Miss rate"
          barColor={chart.muted}
          lineColor={chart.red}
          lineMax={100}
          lineSuffix="%"
          labelEvery={3}
          formatDate={monthLabel}
        />
      )}
    </div>
  );
}
