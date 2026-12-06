import { useEffect, useState } from 'react';
import { getExplanation, writeExplanation } from '../services/api';
import { ExplanationInfo } from '../types';
import Knight from './mascot/Knight';

/** The explanation for a repertoire move; the owner can write or edit it for every player. */
export default function ExplanationPanel({
  positionKey, moveUci, moveSan, isOwner,
}: { positionKey: string; moveUci: string; moveSan: string; isOwner: boolean }) {
  const [explanation, setExplanation] = useState<ExplanationInfo | null | undefined>(undefined);
  const [editing, setEditing] = useState(false);
  const [theirs, setTheirs] = useState('');
  const [why, setWhy] = useState('');
  const [plan, setPlan] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setExplanation(undefined);
    setEditing(false);
    getExplanation(positionKey, moveUci)
      .then(e => { if (!cancelled) setExplanation(e); })
      .catch(() => { if (!cancelled) setExplanation(null); });
    return () => { cancelled = true; };
  }, [positionKey, moveUci]);

  const startEdit = () => {
    setTheirs(explanation?.their_move ?? '');
    setWhy(explanation?.why_this_move ?? '');
    setPlan(explanation?.plan ?? '');
    setError(null);
    setEditing(true);
  };

  const save = async () => {
    try {
      const saved = await writeExplanation({
        position_key: positionKey, move_uci: moveUci, their_move: theirs, why_this_move: why, plan,
      });
      setExplanation(saved);
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Couldn\'t save the explanation.');
    }
  };

  if (editing) {
    return (
      <div className="explanation explanation-edit">
        <label htmlFor="exp-theirs">Their move (empty when there is none yet)</label>
        <textarea id="exp-theirs" rows={2} value={theirs} onChange={e => setTheirs(e.target.value)} />
        <label htmlFor="exp-why">Why {moveSan}</label>
        <textarea id="exp-why" rows={2} value={why} onChange={e => setWhy(e.target.value)} />
        <label htmlFor="exp-plan">The plan</label>
        <textarea id="exp-plan" rows={2} value={plan} onChange={e => setPlan(e.target.value)} />
        {error && <p className="attempt-wrong">{error}</p>}
        <div className="row-actions">
          <button type="button" className="btn btn-primary btn-sm" disabled={!plan.trim() || !why.trim()} onClick={save}>
            Save for every player
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditing(false)}>Cancel</button>
        </div>
      </div>
    );
  }

  return (
    <div className="explanation">
      {explanation === undefined && <p className="intro-note">Loading the explanation…</p>}
      {explanation === null && (
        <p className="intro-note">
          No explanation yet. It's written in the background shortly after you pick the move.
        </p>
      )}
      {explanation && (
        <>
          <CoachKnight />
          <ExplanationParts explanation={explanation} moveSan={moveSan} />
          <div className="explanation-foot">
            <span>{explanation.source === 'owner' ? 'Written by the coach' : 'Explained by Claude'}</span>
          </div>
        </>
      )}
      {isOwner && explanation !== undefined && (
        <button type="button" className="link-button" onClick={startEdit}>
          {explanation ? 'Edit this explanation' : 'Write an explanation'}
        </button>
      )}
    </div>
  );
}

/** The knight pointing at the text beside it (hidden on narrow screens). */
export function CoachKnight() {
  return <Knight pose="pointing" size={56} className="coach-knight" />;
}

/** An explanation's parts, in order: their move, why yours, the plan; an old body's pawn note last. */
/** Why the opponent played their move, shown on their turn and while you find your reply. */
export function TheirMove({ moveLabel, text, note }: {
  moveLabel: string; text: string | null; note?: string | null; // note: e.g. "45% at your level"
}) {
  return (
    <div className="explanation their-move">
      <p>
        <span className="explanation-label">
          {text ? `Why they played ${moveLabel}` : `They played ${moveLabel}`}
          {note && <span className="their-move-note"> · {note}</span>}
        </span>
        {text}
      </p>
    </div>
  );
}

export function ExplanationParts({ explanation, moveSan, hideTheirMove = false }: {
  explanation: ExplanationInfo; moveSan: string; hideTheirMove?: boolean;
}) {
  return (
    <>
      {explanation.their_move && !hideTheirMove && (
        <p><span className="explanation-label">Their move</span>{explanation.their_move}</p>
      )}
      <p><span className="explanation-label">Why {moveSan}</span>{explanation.why_this_move}</p>
      <p><span className="explanation-label">The plan</span>{explanation.plan}</p>
      {explanation.pawn_structure && (
        <p><span className="explanation-label">Pawns</span>{explanation.pawn_structure}</p>
      )}
    </>
  );
}
