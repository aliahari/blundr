interface SparklineProps {
  values: (number | null)[];
  /** Top of the scale (default: the largest value) */
  max?: number;
  color?: string;
  width?: number;
  height?: number;
}

/**
 * A small trend line (specs/features/03-tactics/progress-stats.md D1). Null values are
 * gaps that break the line; a value with no neighbour is drawn as a dot. Decorative
 * (aria-hidden): the numbers are elsewhere. Renders nothing when every value is null.
 */
export default function Sparkline({
  values, max, color = 'var(--chart-2)', width = 80, height = 20,
}: SparklineProps) {
  const known = values.filter((v): v is number => v !== null);
  if (known.length === 0) return null;
  const top = max ?? Math.max(...known, 1);
  const pad = 2;
  const x = (i: number) =>
    values.length === 1 ? width / 2 : pad + ((width - 2 * pad) * i) / (values.length - 1);
  const y = (v: number) => pad + (height - 2 * pad) * (1 - Math.min(v, top) / top);

  // Runs of consecutive known values
  const runs: [number, number][][] = [];
  let run: [number, number][] = [];
  values.forEach((v, i) => {
    if (v === null) {
      if (run.length) runs.push(run);
      run = [];
    } else {
      run.push([x(i), y(v)]);
    }
  });
  if (run.length) runs.push(run);

  return (
    <svg
      className="sparkline" width={width} height={height} viewBox={`0 0 ${width} ${height}`}
      aria-hidden="true"
    >
      {runs.map((r, i) => r.length === 1 ? (
        <circle key={i} cx={r[0][0]} cy={r[0][1]} r="1.75" fill={color} />
      ) : (
        <polyline
          key={i} points={r.map(([px, py]) => `${px},${py}`).join(' ')} fill="none"
          stroke={color} strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round"
        />
      ))}
    </svg>
  );
}
