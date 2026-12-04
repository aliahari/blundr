import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import TacticLinePlayer, { type DrillResult } from '../components/TacticLinePlayer';
import {
  getWoodpeckerNext, getWoodpeckerSet, postTrainingRun, postWoodpeckerAttempt,
  startWoodpeckerCycle, stopWoodpeckerSet,
} from '../services/api';
import type { WoodpeckerCycle, WoodpeckerPosition, WoodpeckerSetDetail } from '../types';
import { formatDuration } from '../utils/duration';
import { NO_CLEAR_THEME, themeLabel } from '../utils/tacticThemes';

/**
 * Drilling a Woodpecker set (specs/features/03-tactics/woodpecker.md, W2, W3, W5):
 * the cycle's positions one at a time, timed, then the cycle's summary against the
 * previous cycle and "Start cycle N+1" (or "Set done."). Leaving and coming back
 * continues where you left off: the server serves the next position without an attempt.
 */

const pct = (x: number) => `${Math.round(x * 100)}%`;

function CycleSummary({ set, onNextCycle, busy }: {
  set: WoodpeckerSetDetail; onNextCycle: () => void; busy: boolean;
}) {
  const cycles = set.cycles;
  const current: WoodpeckerCycle | undefined = cycles[cycles.length - 1];
  const previous: WoodpeckerCycle | undefined = cycles[cycles.length - 2];
  if (!current) return <p className="muted">No complete cycle yet.</p>;
  const done = set.status === 'done';
  return (
    <section className="woodpecker-summary">
      <h3>Cycle {current.cycle} {done ? 'done: set complete' : 'done'}</h3>
      <table className="position-table">
        <thead>
          <tr>
            <th />
            <th>Cycle {current.cycle}</th>
            {previous && <th>Cycle {previous.cycle}</th>}
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Time</td>
            <td>{formatDuration(current.total_seconds)}</td>
            {previous && <td>{formatDuration(previous.total_seconds)}</td>}
          </tr>
          <tr>
            <td>Right first time</td>
            <td>{pct(current.accuracy)} ({current.correct} / {current.positions})</td>
            {previous && <td>{pct(previous.accuracy)} ({previous.correct} / {previous.positions})</td>}
          </tr>
          <tr>
            <td>Per position</td>
            <td>{current.avg_seconds.toFixed(1)} s</td>
            {previous && <td>{previous.avg_seconds.toFixed(1)} s</td>}
          </tr>
        </tbody>
      </table>
      {current.slowest.length > 0 && (
        <>
          <h4>Slowest positions</h4>
          <ol className="woodpecker-slowest">
            {current.slowest.map((p) => (
              <li key={p.item_id}>
                <span className="sym">{p.san}</span>
                <span className="muted">
                  {(p.themes.length ? p.themes.map((t) => themeLabel(t)) : [NO_CLEAR_THEME]).join(', ')}
                </span>
                <span>{p.seconds.toFixed(1)} s</span>
              </li>
            ))}
          </ol>
        </>
      )}
      {done ? (
        <>
          <p className="attempt-correct">
            Set done: {pct(current.accuracy)} right first time at {current.avg_seconds.toFixed(1)} s a position.
          </p>
          <Link className="btn btn-primary" to="/tactics/woodpecker">Back to your sets</Link>
        </>
      ) : (
        <>
          <p>Aim for under {formatDuration(current.total_seconds / 2)} in cycle {current.cycle + 1}.</p>
          <button type="button" className="btn btn-primary" onClick={onNextCycle} disabled={busy}>
            Start cycle {current.cycle + 1}
          </button>
        </>
      )}
    </section>
  );
}

export default function WoodpeckerDrill() {
  const { setId } = useParams();
  const id = Number(setId);
  const navigate = useNavigate();
  const [set, setSet] = useState<WoodpeckerSetDetail | null>(null);
  const [position, setPosition] = useState<WoodpeckerPosition | null>(null);
  const [loading, setLoading] = useState(true);
  // Remounts the player on each load: an attempt that failed to save is served again
  const [loaded, setLoaded] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ringPosted = useRef(false); // one tactics run per visit (W5)
  const saving = useRef<Promise<unknown> | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [detail, next] = await Promise.all([getWoodpeckerSet(id), getWoodpeckerNext(id)]);
      // A position skipped while serving can finish the cycle: read the set again then
      setSet(next ? detail : await getWoodpeckerSet(id));
      setPosition(next);
      setLoaded((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load the set.");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const onFinished = (r: DrillResult) => {
    if (!position) return;
    const attempt = { item_id: position.item_id, cycle: position.cycle, ...r };
    const send = () => postWoodpeckerAttempt(id, attempt);
    saving.current = send()
      .catch(() => send())
      .then((out) => {
        setSet((s) => (s ? { ...s, ...out.set } : s));
        if (!ringPosted.current) {
          ringPosted.current = true;
          postTrainingRun('tactics', `woodpecker:${id}`);
        }
      })
      .catch(() => setError("Couldn't save that result. Check your connection and try again."));
  };

  const onNext = async () => {
    if (saving.current) await saving.current;
    saving.current = null;
    load();
  };

  const nextCycle = async () => {
    setBusy(true);
    try {
      await startWoodpeckerCycle(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't start the next cycle.");
    } finally {
      setBusy(false);
    }
  };

  const stop = async () => {
    if (!set || !window.confirm(`Stop "${set.name}"? Its history stays, but it can't be continued.`)) return;
    try {
      await stopWoodpeckerSet(id);
      navigate('/tactics/woodpecker');
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't stop the set.");
    }
  };

  if (loading && !set) return <div className="status-message"><p>Loading the set…</p></div>;
  if (!set) return <div className="error-message">{error ?? "Couldn't load the set."}</div>;

  const header = (
    <p className="woodpecker-header">
      Cycle {set.cycle} · {position ? position.index + 1 : set.done_in_cycle} / {set.positions}
      {set.target_seconds !== null && <> · target {formatDuration(set.target_seconds)}</>}
      {' '}· this cycle {formatDuration(set.cycle_seconds)}
    </p>
  );

  let body;
  if (set.status === 'stopped') {
    body = (
      <div className="status-message">
        <p>This set was stopped.</p>
        <Link className="btn btn-secondary" to="/tactics/woodpecker">Back to your sets</Link>
      </div>
    );
  } else if (position && set.status === 'active') {
    body = (
      <TacticLinePlayer
        key={`${position.item_id}:${position.cycle}:${loaded}`}
        practice={position.practice}
        mode="drill"
        onFinished={onFinished}
        onNext={onNext}
        header={header}
      />
    );
  } else {
    body = <CycleSummary set={set} onNextCycle={nextCycle} busy={busy} />;
  }

  return (
    <div className="woodpecker-drill">
      <div className="woodpecker-drill-head">
        <Link className="link-button" to="/tactics/woodpecker">← Sets</Link>
        <h2>{set.name}</h2>
        {set.status === 'active' && (
          <button type="button" className="link-button" onClick={stop}>Stop set</button>
        )}
      </div>
      {error && <div className="error-message">{error}</div>}
      {body}
    </div>
  );
}
