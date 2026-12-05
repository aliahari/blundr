import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { getToday } from '../services/api';
import { Ring, RingArea } from '../types';

/**
 * Today's rings (specs/features/app-structure/daily-rings.md): one per part of
 * the game that has training, filling with items finished since the user's
 * midnight against their daily goal. Outermost ring first, in the server's
 * order (RING_AREAS); each ring and its label open the section.
 */
const AREAS: Record<RingArea, { label: string; unit: string; to: string }> = {
  openings: { label: 'Openings', unit: 'variations', to: '/openings' },
  tactics: { label: 'Tactics', unit: 'tactics', to: '/tactics' },
  endgames: { label: 'Endgames', unit: 'endgames', to: '/endgames' },
};

const SIZE = 132;
const STROKE = 15;
const GAP = 3;

function Check({ x, y, size }: { x: number; y: number; size: number }) {
  const s = size / 2;
  return (
    <path
      className="ring-check"
      d={`M ${x - s * 0.55} ${y} L ${x - s * 0.1} ${y + s * 0.45} L ${x + s * 0.6} ${y - s * 0.45}`}
    />
  );
}

export default function Rings() {
  const [rings, setRings] = useState<Ring[] | null>(null);
  const [failed, setFailed] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    getToday().then(setRings).catch(() => setFailed(true));
  }, []);

  if (failed) return null; // the rest of Home still works
  if (!rings) return <div className="rings rings-loading" aria-busy="true" />;

  const centre = SIZE / 2;
  const known = rings.filter((r) => r.area in AREAS);

  return (
    <section className="rings" aria-label="Today's training">
      <svg className="rings-svg" viewBox={`0 0 ${SIZE} ${SIZE}`} width={SIZE} height={SIZE} aria-hidden="true">
        {known.map((ring, i) => {
          const r = centre - STROKE / 2 - i * (STROKE + GAP);
          const c = 2 * Math.PI * r;
          const fill = Math.min(ring.done / ring.goal, 1);
          const closed = ring.done >= ring.goal;
          return (
            <g
              key={ring.area}
              className={`ring ring-${ring.area}`}
              onClick={() => navigate(AREAS[ring.area].to)}
            >
              <circle className="ring-track" cx={centre} cy={centre} r={r} strokeWidth={STROKE} />
              {fill > 0 && (
                <circle
                  className="ring-fill"
                  cx={centre} cy={centre} r={r} strokeWidth={STROKE}
                  strokeDasharray={c}
                  strokeDashoffset={c * (1 - fill)}
                  transform={`rotate(-90 ${centre} ${centre})`}
                />
              )}
              {closed && <Check x={centre} y={centre - r} size={STROKE * 0.8} />}
            </g>
          );
        })}
      </svg>

      <ul className="rings-legend">
        {known.map((ring) => {
          const area = AREAS[ring.area];
          const closed = ring.done >= ring.goal;
          return (
            <li key={ring.area}>
              <Link to={area.to} className={`rings-item ring-${ring.area}`}>
                <span className="rings-swatch" aria-hidden="true" />
                <span className="rings-label">{area.label}</span>
                <span className="rings-count">
                  {ring.done} / {ring.goal}
                  {closed && <span className="rings-done" aria-label="goal reached"> ✓</span>}
                </span>
                <span className="rings-unit">{area.unit} today</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
