/**
 * The mascot (specs/features/redesign/design.md): a friendly knight facing left, in five
 * poses. Decoration only, so always aria-hidden. A professional drawing may replace these
 * paths later; keep the props. Its greens are the --mascot-* tokens; lines and letters
 * around it follow the theme.
 */
export type KnightPose = 'waving' | 'thinking' | 'pointing' | 'celebrating' | 'asleep';

const BODY = 'var(--mascot-body)';
const MANE = 'var(--mascot-mane)';
const LIGHT = 'var(--mascot-light)';
const INK = 'var(--mascot-ink)';
const AROUND = 'var(--md-sys-color-on-surface-variant)';

const line = { fill: 'none', strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };

/** The leg from the chest to the hoof; `at` is where the hoof ends up. */
const LEGS: Record<KnightPose, { d: string; at: [number, number] }> = {
  waving: { d: 'M52 94 Q18 92 15 56', at: [15, 54] },
  thinking: { d: 'M56 98 Q32 100 37 84', at: [38, 82] },
  pointing: { d: 'M66 92 Q86 96 106 82', at: [108, 80] },
  celebrating: { d: 'M52 94 Q16 90 14 44', at: [14, 42] },
  asleep: { d: 'M56 96 Q46 104 36 102', at: [35, 102] },
};

function Face({ pose }: { pose: KnightPose }) {
  const closed = pose === 'celebrating' || pose === 'asleep';
  return (
    <>
      {!closed && (
        <>
          <circle cx="56" cy="46" r="9.5" fill="var(--mascot-eye)" />
          <circle cx="54" cy="47" r="6" fill={INK} />
          <circle cx="56.5" cy="44.5" r="2.2" fill="var(--mascot-eye)" />
        </>
      )}
      {pose === 'celebrating' && <path d="M48 49 Q56 39 64 49" stroke={INK} strokeWidth="3.5" {...line} />}
      {pose === 'asleep' && <path d="M48 45 Q56 53 64 45" stroke={INK} strokeWidth="3.5" {...line} />}
      <ellipse cx="64" cy="62" rx="6.5" ry="4.5" fill="var(--mascot-cheek)" />
      <circle cx="29" cy="60" r="2.2" fill={INK} />
      {pose === 'celebrating' && <path d="M30 70 Q40 72 49 69 Q42 85 30 70 Z" fill={INK} />}
      {pose === 'asleep' && <path d="M32 72 H46" stroke={INK} strokeWidth="3" {...line} />}
      {!closed && <path d="M30 70 Q38 76 47 71" stroke={INK} strokeWidth="3" {...line} />}
    </>
  );
}

function Extras({ pose }: { pose: KnightPose }) {
  const letter = { fill: AROUND, fontWeight: 800, fontFamily: 'var(--font-ui)' };
  switch (pose) {
    case 'waving':
      return <path d="M6 44 Q3 52 5 60 M13 36 Q17 34 22 36 M26 44 Q30 49 30 55" stroke={AROUND} strokeWidth="2.5" {...line} />;
    case 'thinking':
      return (
        <>
          <g fill="var(--md-sys-color-surface-container-highest)" stroke={AROUND} strokeWidth="1.5">
            <circle cx="27" cy="38" r="2.5" />
            <circle cx="22" cy="30" r="3.5" />
            <ellipse cx="23" cy="14" rx="21" ry="12.5" />
          </g>
          {/* U+FE0E keeps the pawn a glyph, not an emoji */}
          <text x="23" y="19.5" fontSize="15" textAnchor="middle" {...letter}>{'♟︎?'}</text>
        </>
      );
    case 'celebrating':
      return (
        <g strokeWidth="4" {...line}>
          <path d="M22 18 l4 6" stroke="var(--ring-tactics)" />
          <path d="M44 8 l-1 7" stroke="var(--ring-openings)" />
          <path d="M94 14 l-5 5" stroke="var(--ring-endgames)" />
          <path d="M108 40 l-7 1" stroke="var(--ring-tactics)" />
          <path d="M6 22 l6 3" stroke="var(--ring-endgames)" />
          <path d="M107 66 l-6 -4" stroke="var(--ring-openings)" />
        </g>
      );
    case 'asleep':
      return (
        <g textAnchor="middle" {...letter}>
          <text x="38" y="30" fontSize="10">z</text>
          <text x="27" y="21" fontSize="13">z</text>
          <text x="14" y="12" fontSize="17">Z</text>
        </g>
      );
    default:
      return null;
  }
}

export default function Knight({ pose, size = 120, className }: {
  pose: KnightPose; size?: number; className?: string;
}) {
  const leg = LEGS[pose];
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" aria-hidden="true" focusable="false"
      className={className}>
      {/* mane, behind the neck */}
      <path d="M68 20 Q96 24 98 48 Q108 58 99 68 Q106 82 94 88 Q98 98 88 102 H70 Z" fill={MANE} />
      {/* base */}
      <rect x="36" y="102" width="60" height="14" rx="7" fill={MANE} />
      {/* ear */}
      <path d="M60 28 Q62 6 71 5 Q82 14 82 32 Z" fill={BODY} />
      <path d="M67 20 Q68 10 71.5 9 Q76 13 77 22 Z" fill={LIGHT} />
      {/* neck, head, muzzle */}
      <path d="M46 70 Q54 90 42 104 H88 Q96 78 86 52 Z" fill={BODY} />
      <circle cx="62" cy="50" r="30" fill={BODY} />
      <ellipse cx="38" cy="63" rx="19" ry="16" fill={BODY} />
      <Face pose={pose} />
      {/* leg and hoof, edged so they stand out from the neck */}
      <path d={leg.d} stroke={MANE} strokeWidth="13" {...line} />
      <path d={leg.d} stroke={BODY} strokeWidth="9" {...line} />
      <circle cx={leg.at[0]} cy={leg.at[1]} r="8" fill={LIGHT} stroke={MANE} strokeWidth="2" />
      <Extras pose={pose} />
    </svg>
  );
}
