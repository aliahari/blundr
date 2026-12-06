import { useEffect, useState } from 'react';
import { Chess } from 'chess.js';
import { conflictsOf, deleteCourse, getCourses, getSuggestedOpenings, searchOpenings, startCourse } from '../../services/api';
import ConflictDialog from './ConflictDialog';
import MiniBoard from '../MiniBoard';
import Knight from '../mascot/Knight';
import type { Color, CourseConflict, CourseOut, NamedLine, SuggestedFamily } from '../../types';

/**
 * Choosing an opening (specs/features/02-openings/opening-course.md): suggested
 * families from your games, a search over named lines, and your courses so far.
 * Picking a named line starts its course; a clash with your repertoire asks first.
 */

export type CourseScreen = 'review' | 'learn' | 'variations';

interface Props {
  color: Color;
  /** Open a course's Review, Learn or Variations screen; a course just started opens in Learn. */
  onStart: (course: CourseOut, screen: CourseScreen) => void;
}

/** The named line's SAN moves as UCI, for the course's spine. */
export function toUci(sans: string[]): string[] {
  const chess = new Chess();
  return sans.map((san) => {
    const m = chess.move(san);
    return `${m.from}${m.to}${m.promotion ?? ''}`;
  });
}

/** "1.e4 e5 2.Nc3 Nf6 3.f4" */
function moveText(sans: string[]): string {
  return sans.map((san, i) => (i % 2 === 0 ? `${i / 2 + 1}.${san}` : san)).join(' ');
}

export default function OpeningPicker({ color, onStart }: Props) {
  const [suggested, setSuggested] = useState<SuggestedFamily[]>([]);
  const [courses, setCourses] = useState<CourseOut[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<NamedLine[]>([]);
  const [familyLine, setFamilyLine] = useState<NamedLine | null>(null);
  const [searched, setSearched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<{ line: NamedLine; conflicts: CourseConflict[] } | null>(null);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    Promise.all([getSuggestedOpenings(color), getCourses(color)])
      .then(([s, c]) => { if (!cancelled) { setSuggested(s); setCourses(c); } })
      .catch((err) => { if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load openings."); });
    return () => { cancelled = true; };
  }, [color]);

  const remove = async (c: CourseOut) => {
    if (!window.confirm(`Delete "${c.name}"? The moves it taught and their review history go; you can start it again from scratch.`)) return;
    setError(null);
    try {
      await deleteCourse(c.id);
      setCourses((cs) => cs.filter((x) => x.id !== c.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't delete the course.");
    }
  };

  useEffect(() => {
    const q = query.trim();
    if (!q) { setResults([]); setSearched(false); return; }
    let cancelled = false;
    const timer = setTimeout(() => {
      searchOpenings(q)
        .then((r) => { if (!cancelled) { setResults(r); setSearched(true); setError(null); } })
        .catch((err) => { if (!cancelled) setError(err instanceof Error ? err.message : 'Search failed.'); });
    }, 300);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [query]);

  const start = async (line: NamedLine, replace = false) => {
    setBusy(true);
    setError(null);
    try {
      const course = await startCourse(color, toUci(line.sans), replace);
      setPending(null);
      onStart(course, 'learn');
    } catch (err) {
      const conflicts = conflictsOf(err);
      if (conflicts) setPending({ line, conflicts });
      else setError(err instanceof Error ? err.message : "Couldn't start that course.");
    } finally {
      setBusy(false);
    }
  };

  const shown = familyLine
    ? [familyLine, ...results.filter((r) => !(r.eco === familyLine.eco && r.name === familyLine.name))]
    : results;

  return (
    <div className="opening-picker">
      <div className="opening-picker-head">
        <h3>Learn an opening</h3>
      </div>
      {error && <div className="error-message">{error}</div>}

      {courses.length > 0 && (
        <div className="opening-picker-section">
          <h4>Your courses</h4>
          <ul className="course-cards">
            {courses.map((c) => (
              <li key={c.id} className="card-outlined course-card">
                <MiniBoard fen={c.entry_fen} orientation={c.color} />
                <div className="course-card-body">
                  <strong>{c.name}</strong>
                  <span className="colour-home-note">
                    {c.done} of {c.total}{c.complete ? '' : ' so far'}
                    {c.due > 0 && <span className="colour-home-count course-due"> · {c.due} to review</span>}
                  </span>
                  <span className="course-list-actions">
                    <button type="button" className="btn btn-sm btn-primary" disabled={c.due === 0}
                      onClick={() => onStart(c, 'review')}>
                      Review <span className="count-badge">{c.due}</span>
                    </button>
                    <button type="button" className="btn btn-sm btn-secondary" onClick={() => onStart(c, 'learn')}>
                      Learn
                    </button>
                    <button type="button" className="btn btn-sm btn-secondary" onClick={() => onStart(c, 'variations')}>
                      Variations
                    </button>
                    <button type="button" className="btn btn-sm btn-secondary" title={`Delete ${c.name}`}
                      onClick={() => remove(c)}>
                      Delete
                    </button>
                  </span>
                </div>
                <Knight pose="waving" size={48} className="course-card-knight" />
              </li>
            ))}
          </ul>
        </div>
      )}

      {suggested.length > 0 && (
        <div className="opening-picker-section">
          <h4>Suggested for you</h4>
          <div className="opening-cards">
            {suggested.map((s) => (
              <button key={s.family} type="button" className="opening-card" onClick={() => { setFamilyLine(s.line); setQuery(s.family); }}>
                <strong>{s.family}</strong>
                <span className="colour-home-note">
                  {s.games} games{s.prepared !== null ? ` · ${Math.round(s.prepared * 100)}% prepared` : ''}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="opening-picker-section">
        <input className="input" type="search" placeholder="Search openings (e.g. Vienna, B12)"
          value={query} onChange={(e) => { setFamilyLine(null); setQuery(e.target.value); }} />
        {shown.length > 0 && (
          <ul className="opening-list">
            {shown.map((r) => (
              <li key={`${r.eco}-${r.name}`}>
                <span>
                  <strong>{r.name}</strong> <span className="colour-home-note opening-moves" title={moveText(r.sans)}>{r.eco} · {moveText(r.sans)}</span>
                </span>
                <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => start(r)}>
                  Start
                </button>
              </li>
            ))}
          </ul>
        )}
        {searched && shown.length === 0 && <p className="intro-note">No openings match.</p>}
      </div>

      {pending && (
        <ConflictDialog conflicts={pending.conflicts} busy={busy}
          onNo={() => setPending(null)} onYes={() => start(pending.line, true)} />
      )}
    </div>
  );
}
