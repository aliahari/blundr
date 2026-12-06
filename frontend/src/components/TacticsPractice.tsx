import { useCallback, useEffect, useRef, useState } from 'react';
import { getReviewStats, getTacticPractice, REVIEW_MORE_STEP } from '../services/api';
import type { ReviewStats, TacticPractice } from '../types';
import TacticLinePlayer from './TacticLinePlayer';
import TacticTeachCard from './TacticTeachCard';

/**
 * Practising tactics from your games (specs/features/03-tactics, D7, R3): the
 * review queue. The board itself is TacticLinePlayer in review mode; this keeps
 * loading, the empty states and "Review more". Stats are on /stats/tactics.
 */
interface Props {
  /** Called when the user moves on from a finished item (the training session). */
  onRunDone?: () => void;
}

export default function TacticsPractice({ onRunDone }: Props = {}) {
  const [tactic, setTactic] = useState<TacticPractice | null>(null);
  const [loaded, setLoaded] = useState(0); // remounts the player on each load
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [stats, setStats] = useState<ReviewStats | null>(null);
  const [extraNew, setExtraNew] = useState(0);
  const [tacticsDone, setTacticsDone] = useState(0);
  const request = useRef(0); // only the latest load's response is used
  const lastShown = useRef<number | undefined>(undefined); // spacing: the tactic just shown

  const load = useCallback(async (extra: number) => {
    const mine = ++request.current;
    setLoading(true);
    setError(null);
    try {
      const next = await getTacticPractice(extra, lastShown.current);
      if (mine !== request.current) return;
      if (next) lastShown.current = next.tactic_id;
      setTactic(next);
      setLoaded((n) => n + 1);
      if (!next) {
        const s = await getReviewStats(['tactic']).catch(() => null);
        if (mine === request.current) setStats(s);
      }
    } catch (err) {
      if (mine === request.current) setError(err instanceof Error ? err.message : "Couldn't load a tactic.");
    } finally {
      if (mine === request.current) setLoading(false);
    }
  }, []);

  useEffect(() => { load(0); }, [load]);

  const next = () => {
    setTacticsDone((n) => n + 1);
    load(extraNew);
    onRunDone?.();
  };

  const reviewMore = () => {
    const extra = extraNew + REVIEW_MORE_STEP;
    setExtraNew(extra);
    load(extra);
  };

  let content;
  if (loading) {
    content = <div className="status-message"><p>Loading a tactic…</p></div>;
  } else if (error && !tactic) {
    content = <div className="error-message">{error}</div>;
  } else if (!tactic) {
    content = (
      <div className="status-message">
        {tacticsDone > 0 && (
          <p className="detail-message" role="status">{tacticsDone} tactic{tacticsDone === 1 ? '' : 's'} done.</p>
        )}
        <p>{extraNew > 0 ? 'Nothing more to review.' : 'No tactics due for review right now.'}</p>
        {stats && stats.total_cards > 0 && (
          <button type="button" className="btn btn-secondary" onClick={reviewMore}>Review more</button>
        )}
        {stats && stats.total_cards > 0 && stats.new_remaining_today === 0 && (
          <p>
            You've reached today's limit of new tactics. Ones you've started come back when
            they're due; you can raise the limit in Settings.
          </p>
        )}
        {stats && stats.total_cards > 0 && stats.new_remaining_today > 0 && (
          <p>{stats.total_cards} card{stats.total_cards === 1 ? '' : 's'} scheduled. Come back later.</p>
        )}
        {stats && stats.total_cards === 0 && (
          <p>Sync some games first: tactics are found in them.</p>
        )}
      </div>
    );
  } else {
    // A never-answered tactic is taught first (teach-first.md); "Got it" loads the next
    content = tactic.teach
      ? <TacticTeachCard key={loaded} practice={tactic} onNext={next} />
      : <TacticLinePlayer key={loaded} practice={tactic} mode="review" onNext={next} />;
  }

  return (
    <div>
      {content}
    </div>
  );
}
