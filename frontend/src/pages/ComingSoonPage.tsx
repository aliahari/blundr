/**
 * Strategy before its phase ships: one sentence on what the
 * area will train, from the mission's table (specs/mission.md).
 */
const AREAS = {
  strategy: {
    title: 'Strategy',
    text: "The slow mistakes from your games that the engine sees: bad trades, pawn-structure errors, misplaced pieces, with the plan you missed explained in plain language.",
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
