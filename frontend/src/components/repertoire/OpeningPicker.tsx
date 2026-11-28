import { useEffect, useState } from 'react';
import { Chess } from 'chess.js';
import { conflictsOf, getCourses, getSuggestedOpenings, searchOpenings, startCourse } from '../../services/api';
import type { Color, CourseConflict, CourseOut, NamedLine, SuggestedFamily } from '../../types';

/**
 * Choosing an opening (specs/features/02-openings/opening-course.md): suggested
 * families from your games, a search over named lines, and your courses so far.
 * Picking a named line starts its course; a clash with your repertoire asks first.
 */

interface Props {
  color: Color;
  onStart: (course: CourseOut) => void;
}

/** The named line's SAN moves as UCI, for the course's spine. */
function toUci(sans: string[]): string[] {
  const chess = new Chess();
  return sans.map((san) => {
    const m = chess.move(san);
    return `${m.from}${m.to}${m.promotion ?? ''}`;
  });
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
      onStart(course);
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
          <ul className="opening-list">
            {courses.map((c) => (
              <li key={c.id}>
                <span>{c.name} <span className="colour-home-note">· {c.done} of {c.total}</span></span>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => onStart(c)}>Resume</button>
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
                  <strong>{r.name}</strong> <span className="colour-home-note">{r.eco} · {r.sans.length} moves</span>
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
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal">
            <h4>Replace part of your repertoire?</h4>
            {pending.conflicts.map((c) => (
              <p key={c.position_key}>
                This course plays {c.course_san} instead of your {c.yours_san}. Replace it?{' '}
                {c.removed_below} of your moves below {c.yours_san} would be removed.
              </p>
            ))}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                onClick={() => setPending(null)}>No</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={busy}
                onClick={() => start(pending.line, true)}>Yes, replace</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
