import { useEffect, useState } from 'react';
import { getRepertoireSummary, getReviewStats } from '../../services/api';
import type { Color, CourseOut, RepertoireSummary } from '../../types';
import LineReview from '../LineReview';
import OpeningPicker, { type CourseScreen } from './OpeningPicker';

/**
 * A colour's page: how much of what you'll meet your courses cover, your
 * courses (each with its variations to review: you review them on the
 * course's page), how much you've mastered, and punish cards from your games.
 */

interface Props {
  color: Color;
  onStart: (course: CourseOut, screen: CourseScreen) => void;
  onOverview: () => void;
  isOwner: boolean;
}

function Progress({ value, tone }: { value: number | null; tone: 'built' | 'learned' }) {
  return (
    <div className={`progress-track progress-${tone}`} role="progressbar"
      aria-valuenow={value === null ? undefined : Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${Math.round((value ?? 0) * 100)}%` }} />
    </div>
  );
}

export default function ColourHome({ color, onStart, onOverview, isOwner }: Props) {
  const [summary, setSummary] = useState<RepertoireSummary | null>(null);
  const [punishDue, setPunishDue] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setSummary(null);
    getRepertoireSummary(color)
      .then((s) => { if (!cancelled) setSummary(s); })
      .catch((err) => { if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load your repertoire."); });
    getReviewStats(['deviation'])
      .then((s) => { if (!cancelled) setPunishDue(s.due_now); })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [color]);

  if (error) return <div className="error-message">{error}</div>;
  if (!summary) return <div className="status-message"><p>Loading your repertoire…</p></div>;

  const complete = summary.completion;
  return (
    <div className="colour-home">
      <section className="colour-home-block">
        <h3>
          {complete === null ? 'Nothing to prepare yet' : `${Math.round(complete * 100)}% complete`}
          <span className="colour-home-note"> up to move {summary.depth}</span>
        </h3>
        <Progress value={complete} tone="built" />
        <OpeningPicker color={color} onStart={onStart} />
        <button type="button" className="link-button" onClick={onOverview}>See your repertoire</button>
      </section>

      <section className="colour-home-block">
        <h3>
          {summary.mastered_pct === null ? 'Nothing to learn yet' : `${Math.round(summary.mastered_pct * 100)}% mastered`}
          {summary.cards > 0 && <span className="colour-home-note"> · {summary.mastered} of {summary.cards} moves</span>}
        </h3>
        <Progress value={summary.mastered_pct} tone="learned" />
        <p className="intro-note">
          A move counts as mastered once you've answered it right on two separate days (a review gap of
          six days or more).
        </p>
      </section>

      {punishDue > 0 && (
        <section className="colour-home-block">
          <h3>Punish their mistakes</h3>
          <p className="intro-note">Opponents left your repertoire with a mistake: find the move that punishes it.</p>
          <LineReview isOwner={isOwner} kinds={['deviation']} />
        </section>
      )}
    </div>
  );
}
