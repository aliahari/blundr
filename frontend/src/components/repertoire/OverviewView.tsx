import { useCallback, useEffect, useMemo, useState } from 'react';
import { getDeviations, getRepertoireGraph, getRepertoirePosition } from '../../services/api';
import type {
  Color, DeviationInfo, PositionPanel as Panel, RepertoireGraph as Graph,
} from '../../types';
import PositionPanel from './PositionPanel';
import RepertoireGraph from './RepertoireGraph';
import { lineTo } from './layoutGraph';

/**
 * "See your repertoire": your games as a graph with the lines your courses
 * taught (course-openings.md: only those are trained), the selected position
 * beside it, and where your games left the repertoire. Read-only: moves are
 * learned in courses.
 */

interface Props {
  color: Color;
}

export default function OverviewView({ color }: Props) {
  const [graph, setGraph] = useState<Graph | null>(null);
  const [unfold, setUnfold] = useState<string[]>([]);
  const [line, setLine] = useState<string[]>([]);
  const [panel, setPanel] = useState<Panel | null>(null);
  const [deviations, setDeviations] = useState<DeviationInfo[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    Promise.all([getRepertoireGraph(color, unfold), getDeviations()])
      .then(([g, devs]) => {
        if (cancelled) return;
        setGraph(g);
        setDeviations(devs);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load your repertoire.");
      });
    return () => { cancelled = true; };
  }, [color, unfold]);

  useEffect(() => {
    let cancelled = false;
    getRepertoirePosition(color, line)
      .then((p) => { if (!cancelled) setPanel(p); })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load that position.");
      });
    return () => { cancelled = true; };
  }, [color, line]);

  const nodeKeys = useMemo(() => new Set(graph?.nodes.map((n) => n.key) ?? []), [graph]);
  const colourDeviations = deviations.filter((d) => nodeKeys.has(d.position_key));

  const selectKey = useCallback((key: string) => {
    if (graph) setLine(lineTo(graph, key));
  }, [graph]);

  return (
    <div className="overview">
      <div className="repertoire-summary">
        {graph?.empty_repertoire && <p>No course lines yet: learn an opening to start your repertoire.</p>}
        {graph?.avg_moves_in_repertoire != null && (
          <p>Your games stay in your repertoire for {graph.avg_moves_in_repertoire} moves on average.</p>
        )}
      </div>

      {error && <div className="error-message">{error}</div>}
      {!graph && !error && <div className="status-message"><p>Loading your repertoire…</p></div>}

      {graph && (
        <div className="repertoire-layout">
          <div className="repertoire-graph-col">
            <RepertoireGraph graph={graph} selectedKey={panel?.key ?? null}
              onSelect={selectKey} onUnfold={(key) => setUnfold((u) => (u.includes(key) ? u : [...u, key]))} />
            <p className="graph-legend">
              <span className="legend-repertoire">your repertoire</span>
              <span className="legend-theory">theory</span>
              <span className="legend-opponent">opponent left theory</span>
              <span className="legend-you">you left theory</span>
            </p>
          </div>
          <div className="repertoire-panel-col">
            {panel ? (
              <PositionPanel color={color} panel={panel} line={line} onSelectLine={setLine} />
            ) : (
              <div className="status-message"><p>Loading the position…</p></div>
            )}
          </div>
          <div className="repertoire-devs-col">
            <section className="deviations">
              <h3>Where your games left the repertoire</h3>
              {colourDeviations.length === 0 ? (
                <p className="intro-note">Nothing yet. New games are checked against your repertoire as they're analysed.</p>
              ) : (
                <ul>
                  {colourDeviations.slice(0, 15).map((d) => (
                    <li key={d.game_id}>
                      <span>{new Date(d.played_at).toLocaleDateString()}</span>
                      <button type="button" className="link-button" onClick={() => selectKey(d.position_key)}>
                        {d.side === 'user' ? 'You' : 'Your opponent'} left at move {Math.floor((d.ply - 1) / 2) + 1}
                        {d.played_was_theory ? ' (still theory)' : ' (off-book)'}
                        {d.punish_uci ? ': a mistake you can punish' : ''}
                      </button>
                      <a href={`https://lichess.org/${d.lichess_game_id}`} target="_blank" rel="noreferrer">Game</a>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
