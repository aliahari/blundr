import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getStatsOverview, getTimeline, getTacticRate, getRepertoireDepth, getReviewStats, startSync,
  getAnalysisStatus, ApiError,
} from '../services/api';
import {
  AnalysisStatus, RatePhase, RepertoireDepthPoint, StatsOverview, TacticRatePoint, TimelinePoint,
} from '../types';
import ComboChart from '../components/ComboChart';
import Rings from '../components/Rings';
import { IconRefresh } from '../components/icons';

interface HomePageProps {
  hasLichessAccount: boolean;
}

// Card kinds trained under each section, for "due now" per area.
const OPENING_KINDS = ['opening', 'deviation'];
const TACTIC_KINDS = ['tactic'];

const POLL_MS = 2500;

// Tactical-mistake rate chart (Phase 1 R4.4, app-structure W2). A rate from a handful of games is
// noise, so the line only appears once there are RATE_MIN_WEEKS weeks with
// at least RATE_MIN_GAMES games each.
const RATE_WEEKS = 12;
const RATE_MIN_WEEKS = 4;
const RATE_MIN_GAMES = 5;
const RATE_PHASES: { id: RatePhase; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'opening', label: 'Opening' },
  { id: 'middlegame', label: 'Middlegame' },
  { id: 'endgame', label: 'Endgame' },
];

/** "2h ago" / "5m ago" style formatting for the last-sync timestamp. */
const relativeTime = (iso: string | null | undefined): string => {
  if (!iso) return 'recently';
  // The backend stores naive UTC timestamps — parse them as UTC
  const then = new Date(iso.endsWith('Z') ? iso : iso + 'Z').getTime();
  const mins = Math.max(0, Math.round((Date.now() - then) / 60000));
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  return `${hours}h ago`;
};

/**
 * Home (specs/features/app-structure/navigation-home.md): the daily rings,
 * headline stats, progress charts, and the background
 * sync that keeps them fresh. Sync starts automatically on mount (using the
 * user's saved preferences) and stats refresh as it progresses.
 */
// Anything still working in the background: the analysis, the sync's move
// backfill after it (state is already "done" then), or the tactics backfill
// that starts once the sync is over. Polling goes on until all are done.
const busy = (s: AnalysisStatus) =>
  s.state === 'running' || !!s.sync_running || !!s.tactics_running;

function HomePage({ hasLichessAccount }: HomePageProps) {
  const [overview, setOverview] = useState<StatsOverview | null>(null);
  const [due, setDue] = useState<{ openings: number; tactics: number } | null>(null);
  const [timeline, setTimeline] = useState<TimelinePoint[]>([]);
  const [rate, setRate] = useState<TacticRatePoint[]>([]);
  const [depth, setDepth] = useState<RepertoireDepthPoint[]>([]);
  const [ratePhase, setRatePhase] = useState<RatePhase>('all');
  const ratePhaseRef = useRef<RatePhase>('all');
  const [sync, setSync] = useState<AnalysisStatus | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const refreshStats = useCallback(async () => {
    try {
      const [o, t, r, d, openingStats, tacticStats] = await Promise.all([
        getStatsOverview(),
        getTimeline(30),
        getTacticRate(RATE_WEEKS, ratePhaseRef.current),
        getRepertoireDepth(RATE_WEEKS),
        getReviewStats(OPENING_KINDS),
        getReviewStats(TACTIC_KINDS),
      ]);
      setOverview(o);
      setDue({ openings: openingStats.due_now, tactics: tacticStats.due_now });
      setTimeline(t);
      setRate(r);
      setDepth(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load stats');
    }
  }, []);

  const changeRatePhase = async (phase: RatePhase) => {
    setRatePhase(phase);
    ratePhaseRef.current = phase; // so a sync-time refresh keeps the chosen phase
    try {
      setRate(await getTacticRate(RATE_WEEKS, phase));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load the tactics chart');
    }
  };

  // The game count per week is the same whatever the phase filter, so
  // "enough data" doesn't flicker when switching phases.
  const solidWeeks = rate.filter(p => p.games >= RATE_MIN_GAMES).length;
  // How often you leave your repertoire (Phase 2, progress-measure.md) follows
  // the same "enough games" rule, counting only games that reached it.
  const depthSolidWeeks = depth.filter(p => p.games >= RATE_MIN_GAMES).length;
  const depthGames = depth.reduce((sum, p) => sum + p.games, 0);

  const stopPolling = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const beginPolling = useCallback(() => {
    stopPolling();
    let tacticsWasRunning = false;
    pollRef.current = setInterval(async () => {
      try {
        const s = await getAnalysisStatus();
        setSync(s);
        const tacticsEnded = tacticsWasRunning && !s.tactics_running;
        tacticsWasRunning = !!s.tactics_running;
        if (!busy(s)) {
          stopPolling();
          refreshStats();
        } else if (tacticsEnded || (s.state === 'running' && s.games_done > 0)) {
          refreshStats(); // stats grow while the sync runs; tactics cards just moved
        }
      } catch {
        stopPolling();
      }
    }, POLL_MS);
  }, [refreshStats]);

  const runSync = useCallback(async (force: boolean) => {
    setError(null);
    // Disable the button for the whole POST round trip — the sync endpoint
    // fetches games from Lichess before responding, which takes seconds,
    // and only then does state flip to "running"
    setStarting(true);
    try {
      const s = await startSync(force);
      setSync(s);
      // A skipped sync may still have started the tactics backfill
      if (busy(s)) beginPolling();
      if (s.state !== 'running' && s.state !== 'skipped') refreshStats();
    } catch (err) {
      if (err instanceof ApiError && err.status === 400) {
        setError(err.message); // no lichess account configured
      } else {
        setError(err instanceof Error ? err.message : 'Sync failed');
      }
    } finally {
      setStarting(false);
    }
  }, [beginPolling, refreshStats]);

  // Load stats immediately. The on-load sync is NOT forced: the server
  // skips it unless the last successful sync is older than 24h — only the
  // Sync now button forces one.
  useEffect(() => {
    refreshStats();
    if (hasLichessAccount) runSync(false);
    return stopPolling;
  }, [refreshStats, runSync, hasLichessAccount]);

  const syncing = sync?.state === 'running';
  const pct = sync && sync.games_total > 0
    ? Math.round((sync.games_done / sync.games_total) * 100)
    : 0;

  return (
    <div className="dashboard">
      {/* Daily rings (specs/features/app-structure/daily-rings.md) */}
      <div id="rings"><Rings /></div>

      {/* Sync status line */}
      <div className="sync-bar">
        {syncing ? (
          <>
            <div className="progress-bar sync-progress">
              <div className="progress-fill" style={{ width: `${pct}%` }} />
            </div>
            <span className="progress-label">
              Syncing… {sync!.games_done}/{sync!.games_total} games
            </span>
          </>
        ) : (
          <>
            <span className="sync-status-text">
              {sync?.state === 'done' && sync.games_total > 0
                ? `✓ Synced ${sync.games_total} new game${sync.games_total === 1 ? '' : 's'}`
                : sync?.state === 'done'
                  ? '✓ Up to date'
                  : sync?.state === 'skipped'
                    ? `Last synced ${relativeTime(sync.last_synced_at)}`
                    : sync?.state === 'error'
                      ? `Sync failed: ${sync.error}`
                      : ''}
            </span>
            {sync?.tactics_running && (
              <span className="sync-status-text">
                Finding tactics in your games: {sync.tactics_done ?? 0} / {sync.tactics_total ?? 0}
              </span>
            )}
            {hasLichessAccount && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => runSync(true)}
                disabled={starting}
              >
                <IconRefresh size={14} /> {starting ? 'Syncing…' : 'Sync now'}
              </button>
            )}
          </>
        )}
      </div>

      {!hasLichessAccount && (
        <div className="status-message">
          <div className="icon">♟️</div>
          <p>Connect your Lichess account to start syncing games.</p>
          <Link className="btn btn-primary" to="/settings">Open Settings</Link>
        </div>
      )}

      {error && <div className="error-message">{error}</div>}

      {/* KPI row */}
      {overview && (
        <div className="stat-tiles">
          <div className="stat-tile">
            <span className="stat-value">{overview.games_analyzed}</span>
            <span className="stat-label">Games analyzed</span>
          </div>
          <div className="stat-tile">
            <span className="stat-value">{overview.tactics_missed} / {overview.tactics_allowed}</span>
            <span className="stat-label">Tactics missed / allowed</span>
          </div>
          <div className="stat-tile">
            <span className="stat-value">{overview.tactics_mastered}</span>
            <span className="stat-label">Tactics mastered</span>
          </div>
          {due && (
            <>
              <Link className="stat-tile stat-tile-link" to="/openings">
                <span className="stat-value">{due.openings}</span>
                <span className="stat-label">Openings due</span>
              </Link>
              <Link className="stat-tile stat-tile-link" to="/tactics">
                <span className="stat-value">{due.tactics}</span>
                <span className="stat-label">Tactics due</span>
              </Link>
            </>
          )}
          <div className="stat-tile">
            <span className="stat-value">{overview.reviews_done}</span>
            <span className="stat-label">Reviews done</span>
          </div>
        </div>
      )}

      {/* Activity charts: counts as bars (left axis), derived rates as a
          line (right axis) — the line is the improvement signal */}
      <div className="chart-grid">
        <ComboChart
          title="Games & tactical mistakes"
          points={timeline.map(p => ({
            date: p.date,
            bar: p.games,
            // Rate is undefined on days without games — gap, not zero
            line: p.games > 0 ? Math.round((p.tactics / p.games) * 100) / 100 : null,
          }))}
          barLabel="Games analyzed"
          lineLabel="Tactical mistakes per game"
          barColor="#d4a34a"
          lineColor="#d96b52"
        />
        <ComboChart
          title="Reviews & mastery"
          points={timeline.map(p => ({
            date: p.date,
            bar: p.reviews,
            line: p.mastered_pct,
          }))}
          barLabel="Reviews"
          lineLabel="Mastered"
          barColor="#4aa893"
          lineColor="#6f9bd6"
          lineMax={100}
          lineSuffix="%"
        />
        {solidWeeks >= RATE_MIN_WEEKS ? (
          <ComboChart
            title="Tactical mistakes per 100 moves"
            points={rate.map(p => ({ date: p.week, bar: p.games, line: p.rate }))}
            barLabel="Games"
            lineLabel="Tactics missed or allowed per 100 of your moves"
            barColor="#8a7f6f"
            lineColor="#d96b52"
            labelEvery={3}
            actions={
              <div className="chart-filter" role="group" aria-label="Game phase">
                {RATE_PHASES.map(ph => (
                  <button
                    key={ph.id}
                    type="button"
                    className={`btn btn-secondary ${ratePhase === ph.id ? 'btn-active' : ''}`}
                    aria-pressed={ratePhase === ph.id}
                    onClick={() => changeRatePhase(ph.id)}
                  >
                    {ph.label}
                  </button>
                ))}
              </div>
            }
          />
        ) : (
          <div className="chart-card">
            <div className="chart-header">
              <h4 className="chart-title">Tactical mistakes per 100 moves</h4>
            </div>
            <p className="chart-note">
              Not enough games yet. This chart appears once you have {RATE_MIN_WEEKS} weeks
              with at least {RATE_MIN_GAMES} analyzed games each
              ({solidWeeks} so far).
            </p>
          </div>
        )}
        {depthSolidWeeks >= RATE_MIN_WEEKS ? (
          <ComboChart
            title="How often you leave your repertoire"
            points={depth.map(p => ({ date: p.week, bar: p.games, line: p.left_pct }))}
            barLabel="Games that reached your repertoire"
            lineLabel="% where you left it"
            lineMax={100}
            lineSuffix="%"
            barColor="#8a7f6f"
            lineColor="#c9a227"
            labelEvery={3}
          />
        ) : (
          <div className="chart-card">
            <div className="chart-header">
              <h4 className="chart-title">How often you leave your repertoire</h4>
            </div>
            <p className="chart-note">
              {depthGames === 0
                ? "Once your games reach positions you've prepared, this shows how often you leave your repertoire."
                : `Not enough games yet. This chart appears once you have ${RATE_MIN_WEEKS} weeks
                  with at least ${RATE_MIN_GAMES} games that reached your repertoire
                  (${depthSolidWeeks} so far).`}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

export default HomePage;
