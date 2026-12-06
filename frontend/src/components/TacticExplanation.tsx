import type { TacticPractice } from '../types';
import { asSentence, gameNote } from '../utils/tacticText';

interface Props {
  practice: TacticPractice;
  /** Claude's two parts in this order: the mistake first (teaching card, wrong game move). */
  mistakeFirst?: boolean;
  /** The label of the best-move part (default: by card type). */
  bestLabel?: string;
  /** The fallback sentence's card type (default: the card's own). */
  noteType?: TacticPractice['card_type'];
}

/** A tactic's explanation: Claude's two parts, else the rule-built sentence
 * (specs/features/03-tactics/teach-first.md). */
export default function TacticExplanation({ practice: t, mistakeFirst, bestLabel, noteType }: Props) {
  const ai = t.ai_explanation;
  if (!ai) {
    return (
      <p className="tactic-explanation">
        {gameNote(t, noteType)}{t.explanation ? ` ${asSentence(t.explanation)}` : ''}
      </p>
    );
  }
  const best = (
    <>
      <dt>{bestLabel ?? (t.card_type === 'spot' ? 'Their winning move' : 'The best move')}</dt>
      <dd>{ai.best_move}</dd>
    </>
  );
  const yours = (
    <>
      <dt>Your move in the game</dt>
      <dd>{ai.your_move}</dd>
    </>
  );
  return (
    <dl className="tactic-explanation tactic-ai">
      {mistakeFirst ? <>{yours}{best}</> : <>{best}{yours}</>}
    </dl>
  );
}
