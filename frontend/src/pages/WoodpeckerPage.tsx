import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  createWoodpeckerSet, getWoodpeckerSet, getWoodpeckerSets, getWoodpeckerSources, stopWoodpeckerSet,
} from '../services/api';
import type {
  WoodpeckerCycle, WoodpeckerSet, WoodpeckerSize, WoodpeckerSources,
} from '../types';
import { formatDuration, monthLabel } from '../utils/duration';

/**
 * Woodpecker sets (specs/features/03-tactics/woodpecker.md, W1 and W4): the
 * active set, the finished ones with each cycle's time and accuracy, and the
 * New set form when no set is active.
 */

const SIZES: WoodpeckerSize[] = [25, 50, 100];
const MIN_POSITIONS = 10;

const pct = (x: number) => `${Math.round(x * 100)}%`;

function CycleTable({ cycles }: { cycles: WoodpeckerCycle[] }) {
  if (cycles.length === 0) return <p className="muted">No complete cycle.</p>;
  return (
    <table className="position-table woodpecker-cycles">
      <thead>
        <tr><th>Cycle</th><th>Time</th><th>Right first time</th><th>Per position</th></tr>
      </thead>
      <tbody>
        {cycles.map((c) => (
          <tr key={c.cycle}>
            <td>{c.cycle}</td>
            <td>{formatDuration(c.total_seconds)}</td>
            <td>{pct(c.accuracy)}</td>
            <td>{c.avg_seconds.toFixed(1)} s</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function FinishedSet({ set }: { set: WoodpeckerSet }) {
  const [cycles, setCycles] = useState<WoodpeckerCycle[] | null>(null);
  const onToggle = (e: React.SyntheticEvent<HTMLDetailsElement>) => {
    if (e.currentTarget.open && cycles === null) {
      getWoodpeckerSet(set.id).then((d) => setCycles(d.cycles)).catch(() => setCycles([]));
    }
  };
  return (
    <details className="woodpecker-finished" onToggle={onToggle}>
      <summary>
        <span>{set.name}</span>
        <span className={`woodpecker-status woodpecker-${set.status}`}>
          {set.status === 'done' ? 'Done' : 'Stopped'}
        </span>
      </summary>
      {cycles === null ? <p className="muted">Loading…</p> : <CycleTable cycles={cycles} />}
    </details>
  );
}

function NewSetForm({ sources, onMade }: { sources: WoodpeckerSources; onMade: (s: WoodpeckerSet) => void }) {
  const usable = sources.months.filter((m) => m.count >= MIN_POSITIONS);
  const [source, setSource] = useState<'month' | 'recent'>(usable.length ? 'month' : 'recent');
  const [month, setMonth] = useState(usable[0]?.month ?? '');
  const [size, setSize] = useState<WoodpeckerSize>(50);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (sources.recent < MIN_POSITIONS) {
    return (
      <p className="muted">
        A set needs at least {MIN_POSITIONS} tactics from your games; you have {sources.recent}.
        Sync more games first.
      </p>
    );
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onMade(await createWoodpeckerSet(source, source === 'month' ? month : null, size));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't make the set.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="woodpecker-form" onSubmit={submit}>
      <h3>New set</h3>
      <fieldset>
        <legend>Positions from</legend>
        {usable.length > 0 && (
          <label className="woodpecker-option">
            <input type="radio" name="source" checked={source === 'month'} onChange={() => setSource('month')} />
            <span>A month</span>
            <select
              value={month}
              onChange={(e) => { setMonth(e.target.value); setSource('month'); }}
              aria-label="Month"
            >
              {sources.months.map((m) => (
                <option key={m.month} value={m.month} disabled={m.count < MIN_POSITIONS}>
                  {monthLabel(m.month)} ({m.count})
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="woodpecker-option">
          <input type="radio" name="source" checked={source === 'recent'} onChange={() => setSource('recent')} />
          <span>My most recent ({sources.recent})</span>
        </label>
      </fieldset>
      <fieldset>
        <legend>Size</legend>
        <div className="woodpecker-sizes">
          {SIZES.map((n) => (
            <label key={n} className="woodpecker-option">
              <input type="radio" name="size" checked={size === n} onChange={() => setSize(n)} />
              <span>{n}</span>
            </label>
          ))}
        </div>
      </fieldset>
      {error && <div className="error-message">{error}</div>}
      <button type="submit" className="btn btn-primary" disabled={busy}>
        {busy ? 'Making the set…' : 'Make set'}
      </button>
    </form>
  );
}

export default function WoodpeckerPage() {
  const navigate = useNavigate();
  const [sets, setSets] = useState<WoodpeckerSet[] | null>(null);
  const [sources, setSources] = useState<WoodpeckerSources | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [s, src] = await Promise.all([getWoodpeckerSets(), getWoodpeckerSources()]);
      setSets(s);
      setSources(src);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load your sets.");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const active = sets?.find((s) => s.status === 'active') ?? null;
  const finished = sets?.filter((s) => s.status !== 'active') ?? [];

  const stop = async (set: WoodpeckerSet) => {
    if (!window.confirm(`Stop "${set.name}"? Its history stays, but it can't be continued.`)) return;
    try {
      await stopWoodpeckerSet(set.id);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't stop the set.");
    }
  };

  return (
    <div className="woodpecker-page">
      <h2>Woodpecker</h2>
      <p className="muted woodpecker-intro">
        Solve the same set again and again, faster each time. Done when a cycle is 90% right at
        under 10 s a position.
      </p>
      {error && <div className="error-message">{error}</div>}
      {sets === null || sources === null ? (
        !error && <p className="muted">Loading…</p>
      ) : (
        <>
          {active ? (
            <section className="woodpecker-active">
              <div className="woodpecker-active-head">
                <h3>{active.name}</h3>
                <span className="muted">
                  Cycle {active.cycle} · {active.done_in_cycle} / {active.positions}
                </span>
              </div>
              {active.last_cycle && (
                <p className="muted">
                  Last cycle: {formatDuration(active.last_cycle.total_seconds)},
                  {' '}{pct(active.last_cycle.accuracy)} right first time.
                </p>
              )}
              <div className="woodpecker-actions">
                <Link className="btn btn-primary" to={`/tactics/woodpecker/${active.id}`}>Continue</Link>
                <button type="button" className="btn btn-secondary" onClick={() => stop(active)}>Stop set</button>
              </div>
            </section>
          ) : (
            <NewSetForm sources={sources} onMade={(s) => navigate(`/tactics/woodpecker/${s.id}`)} />
          )}
          {finished.length > 0 && (
            <section className="woodpecker-history">
              <h3>Finished sets</h3>
              {finished.map((s) => <FinishedSet key={s.id} set={s} />)}
            </section>
          )}
        </>
      )}
    </div>
  );
}
