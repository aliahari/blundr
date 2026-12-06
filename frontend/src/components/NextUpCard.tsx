import { Link } from 'react-router-dom';
import type { AnalysisStatus, PlanArea } from '../types';
import Knight from './mascot/Knight';
import { estimateMinutes } from '../utils/trainSession';

const UNITS: Record<PlanArea['area'], string> = { openings: 'opening', tactics: 'tactic', endgames: 'endgame' };

export const countOf = (area: PlanArea['area'], n: number) => `${n} ${UNITS[area]}${n === 1 ? '' : 's'}`;

interface Props {
  plan: PlanArea[];
  gamesAnalyzed: number;
  sync: AnalysisStatus | null;
}

/**
 * Home's "Next up" card (redesign/design.md, "Home"): today's training and its
 * Start button, "Done for today", or the first sync's progress.
 */
export default function NextUpCard({ plan, gamesAnalyzed, sync }: Props) {
  const todo = plan.filter((p) => p.todo > 0);

  if (todo.length > 0) {
    return (
      <section className="card next-up" aria-labelledby="next-up-title">
        <div className="next-up-text">
          <h3 id="next-up-title" className="type-title-l">Next up: today's training</h3>
          <p>
            {[...todo.map((p) => countOf(p.area, p.todo)), `about ${estimateMinutes(plan)} min`].join(' · ')}
          </p>
        </div>
        <Link className="btn btn-filled" to="/train">Start training</Link>
      </section>
    );
  }

  // Nothing to train yet because no game has been analysed
  if (gamesAnalyzed === 0) {
    const running = sync?.state === 'running';
    const total = sync?.games_total ?? 0;
    return (
      <section className="card next-up" aria-labelledby="next-up-title">
        <Knight pose="thinking" size={96} />
        <div className="next-up-text">
          <h3 id="next-up-title" className="type-title-l">
            {running ? 'Looking at your games' : 'No games analyzed yet'}
          </h3>
          {running && total > 0 && (
            <>
              <p>{sync!.games_done} / {total} games</p>
              <div className="progress-bar">
                <div className="progress-fill" style={{ width: `${Math.round((sync!.games_done / total) * 100)}%` }} />
              </div>
            </>
          )}
          {!running && <p>Your training appears here once your games are in.</p>}
        </div>
      </section>
    );
  }

  const closed = plan.every((p) => p.done >= p.goal);
  return (
    <section className="card next-up" aria-labelledby="next-up-title">
      <Knight pose={closed ? 'celebrating' : 'asleep'} size={96} />
      <div className="next-up-text">
        <h3 id="next-up-title" className="type-title-l">Done for today</h3>
        <p className="next-up-links">
          <Link to="/tactics/woodpecker">Woodpecker</Link>
          <Link to="/openings">Learn a new variation</Link>
        </p>
      </div>
    </section>
  );
}
