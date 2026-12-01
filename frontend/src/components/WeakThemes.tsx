import { useEffect, useState } from 'react';
import { getThemeStats } from '../services/api';
import type { ThemeStat } from '../types';
import { themeLabel } from '../utils/tacticThemes';

/**
 * Your weak themes (specs/features/03-tactics, R4): the themes that came up
 * 3+ times in your games, most missed + allowed first. Hidden while empty.
 */
export default function WeakThemes() {
  const [themes, setThemes] = useState<ThemeStat[]>([]);

  useEffect(() => {
    let live = true;
    getThemeStats().then((t) => { if (live) setThemes(t); }).catch(() => {});
    return () => { live = false; };
  }, []);

  if (themes.length === 0) return null;

  return (
    <section className="weak-themes" aria-labelledby="weak-themes-title">
      <h3 id="weak-themes-title">Your weak themes</h3>
      <table className="position-table">
        <thead>
          <tr>
            <th scope="col">Theme</th>
            <th scope="col" title="You had the tactic and didn't play it">Missed</th>
            <th scope="col" title="Your opponent had it after your move">Allowed</th>
            <th scope="col" title="Missed / (missed + found)">Miss rate</th>
          </tr>
        </thead>
        <tbody>
          {themes.map((t) => (
            <tr key={t.theme ?? 'none'}>
              <th scope="row">{themeLabel(t.theme)}</th>
              <td>{t.missed}</td>
              <td>{t.allowed}</td>
              <td>{t.miss_rate === null ? <span className="muted">–</span> : `${Math.round(t.miss_rate * 100)}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
