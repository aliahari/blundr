/**
 * Strategy and Endgames before their phases ship: one sentence on what the
 * area will train, from the mission's table (specs/mission.md).
 */
const AREAS = {
  strategy: {
    title: 'Strategy',
    text: "The slow mistakes from your games that the engine sees: bad trades, pawn-structure errors, misplaced pieces, with the plan you missed explained in plain language.",
  },
  endgames: {
    title: 'Endgames',
    text: 'The won or drawn endgames from your games that slipped away, replayed against the engine until you can win or hold them.',
  },
} as const;

export default function ComingSoonPage({ area }: { area: keyof typeof AREAS }) {
  const { title, text } = AREAS[area];
  return (
    <div className="status-message coming-soon">
      <h2>{title}</h2>
      <p className="coming-soon-tag">Coming soon</p>
      <p>{text}</p>
    </div>
  );
}
