import { useEffect, useState } from 'react';
import { getCourseVariations } from '../../services/api';
import type { CourseOut, CourseVariations as Data, VariationExit } from '../../types';

/** "5.Be2" for a white ply, "5...Be7" for a black one (1-based ply). */
function moveLabel(ply: number, san: string): string {
  return ply % 2 === 1 ? `${(ply + 1) / 2}.${san}` : `${ply / 2}...${san}`;
}

/** The moves from `from` on, numbered; the part before it is folded into "…".
 *  The list starts one ply before the branch point: the reply that sets the variation apart. */
function foldedMoves(moves: string[], from: number): string {
  const shown = moves.slice(from).map((san, i) => {
    const ply = from + i + 1;
    if (ply % 2 === 1) return `${(ply + 1) / 2}.${san}`;
    return i === 0 ? `${ply / 2}...${san}` : san;
  });
  return `${from > 0 ? '… ' : ''}${shown.join(' ')}`;
}

function shortDate(iso: string): string {
  const d = new Date(iso);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString('en-GB', {
    day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }),
  });
}

function ExitLine({ exit, lead, times }: { exit: VariationExit; lead: string; times?: number }) {
  return (
    <p className="colour-home-note variation-exit">
      {lead} on{' '}
      <a href={exit.lichess_url} target="_blank" rel="noreferrer">{shortDate(exit.played_at)}</a>
      : you played {moveLabel(exit.ply, exit.played_san)}, the course plays{' '}
      {moveLabel(exit.ply, exit.expected_san)}
      {exit.before_learned && ' (before you learned it)'}
      {times !== undefined && times > 1 && ` · left ${times} times`}
    </p>
  );
}

/**
 * Each learned variation of a course with how often it came up in the user's
 * games and the last time they left it (course-variations.md D8, D9).
 */
export default function CourseVariations({ course }: { course: CourseOut }) {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError(null);
    getCourseVariations(course.id)
      .then((d) => { if (!cancelled) setData(d); })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load the variations.");
      });
    return () => { cancelled = true; };
  }, [course.id]);

  if (error) return <div className="error-message">{error}</div>;
  if (!data) return <div className="status-message"><p>Loading the variations…</p></div>;

  return (
    <div className="course-variations-body">
      <p className="colour-home-note">
        This course came up in {data.games} of your games
        {data.early_exits > 0 && ` · you left it before the variations split ${data.early_exits} time${data.early_exits === 1 ? '' : 's'}`}
      </p>
      {data.last_early_exit && data.early_exits > 0 && (
        <ExitLine exit={data.last_early_exit} lead="Last time" />
      )}
      {data.variations.length === 0 && (
        <p className="colour-home-note">No variations learned yet.</p>
      )}
      <ul className="opening-list">
        {data.variations.map((v, i) => (
          <li key={i} className="variation-row">
            <div>
              <div className="variation-moves">
                {foldedMoves(v.moves, Math.max(0, v.branch_ply - 1))}
                {v.due && <span className="colour-home-count course-due"> · due</span>}
              </div>
              {v.opening && (
                <p className="colour-home-note">
                  <span className="muted">{v.opening.eco}</span> {v.opening.name}
                </p>
              )}
              <p className="colour-home-note">
                {v.met === 0
                  ? 'Not met in your games yet'
                  : `Met in ${v.met} game${v.met === 1 ? '' : 's'} · played to the end in ${v.completed}`}
              </p>
              {v.last_exit && (
                <ExitLine exit={v.last_exit} lead="You last left it" times={v.exits} />
              )}
            </div>
          </li>
        ))}
      </ul>
      {data.to_learn > 0 && (
        <p className="colour-home-note">
          {data.to_learn} variation{data.to_learn === 1 ? '' : 's'} still to learn
        </p>
      )}
    </div>
  );
}
