import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { getTrainingPlan } from '../services/api';
import type { PlanArea } from '../types';
import OpeningPractice from '../components/OpeningPractice';
import TacticsPractice from '../components/TacticsPractice';
import EndgameQueue from '../components/EndgameQueue';
import Rings from '../components/Rings';
import Knight from '../components/mascot/Knight';
import { countOf } from '../components/NextUpCard';
import { Area, leftOf, nextStage, STAGES } from '../utils/trainSession';

const LABELS: Record<Area, string> = { openings: 'Openings', tactics: 'Tactics', endgames: 'Endgames' };

type State =
  | { name: 'loading' }
  | { name: 'stage'; area: Area }
  | { name: 'between'; finished: Area; next: Area; plan: PlanArea[] }
  | { name: 'done'; plan: PlanArea[] };

/**
 * Today's training (specs/features/redesign/design.md): openings, then tactics, then endgames,
 * each until its goal is met or nothing more is due. The area players are the ones of the area
 * pages; they say when the user moves on from an item, and the plan is read again then. Nothing
 * is kept here: coming back starts at the first area with something left.
 */
export default function TrainPage({ isOwner }: { isOwner: boolean }) {
  const [state, setState] = useState<State>({ name: 'loading' });
  const [error, setError] = useState<string | null>(null);
  const [keepGoing, setKeepGoing] = useState(false);
  const retry = useRef<() => void>(() => {});
  const request = useRef(0); // only the latest plan read is used

  /** Read the plan and act on it; a failure keeps the screen and offers Retry. */
  const withPlan = useCallback((use: (plan: PlanArea[]) => void) => {
    const mine = ++request.current;
    retry.current = () => withPlan(use);
    setError(null);
    getTrainingPlan()
      .then((plan) => { if (mine === request.current) use(plan); })
      .catch((err: unknown) => {
        if (mine === request.current) setError(err instanceof Error ? err.message : "Couldn't load your training.");
      });
  }, []);

  useEffect(() => {
    withPlan((plan) => {
      const area = nextStage(plan, false);
      setState(area ? { name: 'stage', area } : { name: 'done', plan });
    });
    return () => { request.current++; };
  }, [withPlan]);

  /** Leave `area`'s stage for whatever comes after it. */
  const leave = (plan: PlanArea[], area: Area, between: boolean) => {
    const after = STAGES[STAGES.indexOf(area) + 1];
    const next = after ? nextStage(plan, keepGoing, after) : null;
    if (!next) setState({ name: 'done', plan });
    else setState(between ? { name: 'between', finished: area, next, plan } : { name: 'stage', area: next });
  };

  if (error) {
    return (
      <div className="status-message">
        <div className="error-message">{error}</div>
        <button type="button" className="btn btn-filled" onClick={() => retry.current()}>Retry</button>
        <Link className="btn btn-text" to="/">Stop for today</Link>
      </div>
    );
  }

  if (state.name === 'loading') return <div className="status-message"><p>Loading…</p></div>;

  if (state.name === 'stage') {
    const { area } = state;
    const onRunDone = () => withPlan((plan) => {
      if (leftOf(plan, area, keepGoing) === 0) leave(plan, area, true);
    });
    return (
      <div className="train">
        <div className="train-bar">
          <h2 className="type-title-l">Today's training: {LABELS[area]}</h2>
          <button type="button" className="btn btn-text" onClick={() => withPlan((p) => leave(p, area, false))}>
            Skip this area
          </button>
          <Link className="btn btn-text" to="/">Stop for today</Link>
        </div>
        {area === 'openings' && <OpeningPractice isOwner={isOwner} onRunDone={onRunDone} />}
        {area === 'tactics' && <TacticsPractice onRunDone={onRunDone} />}
        {area === 'endgames' && <EndgameQueue onRunDone={onRunDone} />}
      </div>
    );
  }

  if (state.name === 'between') {
    const { finished, next, plan } = state;
    const ring = plan.find((p) => p.area === finished);
    return (
      <div className="status-message train-end">
        {ring && ring.done >= ring.goal && <Knight pose="celebrating" size={120} />}
        <p className="type-title-l">
          {LABELS[finished]} done ✓ · next: {countOf(next, leftOf(plan, next, keepGoing))}
        </p>
        <button type="button" className="btn btn-filled" onClick={() => setState({ name: 'stage', area: next })}>
          Continue
        </button>
        <Link className="btn btn-text" to="/">Stop for today</Link>
      </div>
    );
  }

  const more = nextStage(state.plan, true);
  const trained = state.plan.some((p) => p.done > 0);
  return (
    <div className="status-message train-end">
      <Knight pose={trained ? 'celebrating' : 'asleep'} size={140} />
      <h2 className="type-headline-m">Done for today</h2>
      <Rings />
      {more && (
        <button type="button" className="btn btn-filled"
          onClick={() => { setKeepGoing(true); setState({ name: 'stage', area: more }); }}>
          Keep going
        </button>
      )}
      <Link className="btn btn-text" to="/">Back to Home</Link>
    </div>
  );
}
