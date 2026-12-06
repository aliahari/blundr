import { useCallback, useEffect, useRef, useState } from 'react';
import { getEndgamePractice } from '../services/api';
import type { EndgamePractice } from '../types';
import EndgamePlayer from './EndgamePlayer';

/** The most urgent due endgame card played out on the board, then the next one. */
export default function EndgameQueue({ onRunDone }: { onRunDone?: () => void } = {}) {
  // undefined while loading, null when nothing is due
  const [practice, setPractice] = useState<EndgamePractice | null | undefined>(undefined);
  const [loads, setLoads] = useState(0); // remounts the board for each card, even a repeat
  const [error, setError] = useState<string | null>(null);
  const live = useRef(true);

  const load = useCallback(() => {
    getEndgamePractice()
      .then((next) => {
        if (!live.current) return;
        setPractice(next);
        setLoads((n) => n + 1);
      })
      .catch((err: unknown) => {
        if (live.current) setError(err instanceof Error ? err.message : 'Failed to load endgames');
      });
  }, []);

  useEffect(() => {
    live.current = true;
    load();
    return () => { live.current = false; };
  }, [load]);

  const next = () => {
    load();
    onRunDone?.();
  };

  return (
    <section className="chart-card endgame-train" aria-labelledby="endgame-train-title">
      <div className="chart-header">
        <h4 className="chart-title" id="endgame-train-title">Train</h4>
        {practice && <span className="chart-note">{practice.due_count} due</span>}
      </div>
      {error && <div className="error-message">{error}</div>}
      {practice === null && (
        <p className="chart-note">Nothing due. Missed endgames come back here when due.</p>
      )}
      {practice && <EndgamePlayer key={loads} practice={practice} onNext={next} />}
    </section>
  );
}
