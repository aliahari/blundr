import { useEffect, useMemo, useState } from 'react';
import { Chessboard } from 'react-chessboard';
import { Chess } from 'chess.js';
import { markTaught } from '../services/api';
import type { TacticPractice } from '../types';
import { CoachKnight } from './ExplanationPanel';
import BoardWithPanel from './BoardWithPanel';
import TacticExplanation from './TacticExplanation';
import { IconArrowRight } from './icons';
import { formatGameDate } from './TacticLinePlayer';
import { themeChips } from '../utils/tacticText';
import { BOARD_DARK, BOARD_LIGHT, NEUTRAL_ARROW, RIGHT_ARROW, WRONG_ARROW } from '../utils/boardColors';

/**
 * The teaching card (specs/features/03-tactics/teach-first.md, T1): a tactic nobody has
 * answered yet is explained before it is quizzed. The game move is red, the better one
 * green; ◀ ▶ step through the line. Nothing is graded and no ring run is posted.
 * "Got it" introduces the cards (first quiz tomorrow) and loads the next one.
 */


/** The position after the first `n` moves of the line. */
function fenAfter(fen: string, line: { uci: string }[], n: number): string {
  const game = new Chess(fen);
  for (const m of line.slice(0, n)) {
    try {
      game.move({ from: m.uci.slice(0, 2), to: m.uci.slice(2, 4), promotion: m.uci[4] });
    } catch {
      break;
    }
  }
  return game.fen();
}

interface Props {
  practice: TacticPractice;
  onNext: () => void;
}

export default function TacticTeachCard({ practice: t, onNext }: Props) {
  const teach = t.teach!;
  const [step, setStep] = useState(0); // moves of teach.line shown
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const missed = teach.outcome === 'missed';
  const userColor = teach.fen.split(' ')[1] === 'b' ? 'black' : 'white'; // the side to move
  const last = teach.line.length;

  const fen = useMemo(() => fenAfter(teach.fen, teach.line, step), [teach, step]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowRight') setStep((s) => Math.min(last, s + 1));
      else if (e.key === 'ArrowLeft') setStep((s) => Math.max(0, s - 1));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [last]);

  const arrows: Array<[any, any, string]> = step === 0
    ? [
      [teach.played_uci.slice(0, 2), teach.played_uci.slice(2, 4), WRONG_ARROW],
      [teach.better_uci.slice(0, 2), teach.better_uci.slice(2, 4), RIGHT_ARROW],
    ]
    : [[teach.line[step - 1].uci.slice(0, 2), teach.line[step - 1].uci.slice(2, 4), NEUTRAL_ARROW]];

  const gotIt = async () => {
    setSaving(true);
    setError(null);
    try {
      await markTaught(t.tactic_id);
      onNext();
    } catch {
      setError("Couldn't save that. Check your connection and try again.");
      setSaving(false);
    }
  };

  const shown = teach.line.slice(0, step).map((m) => m.san).join(' ');

  return (
    <BoardWithPanel
      board={(
        <>
          <div className="review-board">
            <Chessboard
              promotionDialogVariant="modal"
              position={fen}
              boardOrientation={userColor}
              arePiecesDraggable={false}
              animationDuration={250}
              customBoardStyle={{ borderRadius: '6px' }}
              customLightSquareStyle={{ backgroundColor: BOARD_LIGHT }}
              customDarkSquareStyle={{ backgroundColor: BOARD_DARK }}
              customArrows={arrows}
            />
          </div>
          <div className="teach-stepper">
            <button type="button" className="btn btn-secondary" aria-label="Previous move"
              disabled={step === 0} onClick={() => setStep((s) => Math.max(0, s - 1))}>◀</button>
            <span className="line-moves">{shown || 'Position from your game'}</span>
            <button type="button" className="btn btn-secondary" aria-label="Next move"
              disabled={step === last} onClick={() => setStep((s) => Math.min(last, s + 1))}>▶</button>
          </div>
        </>
      )}
      panel={(
        <div className="practice-panel">
          <div className="review-meta">
            <span>New</span>
            <span title={t.opponent}>vs {t.opponent}</span>
          </div>
          <div className="review-prompt">
            {error && <div className="error-message">{error}</div>}
            <CoachKnight />
            <h3 className="teach-heading">
              {missed ? 'You missed a tactic' : 'Your move allowed a tactic'}
            </h3>
            <p className="teach-moves">
              You played <span className="sym teach-played">{teach.played_san}</span>.{' '}
              {missed ? 'Better was' : 'Safer was'} <span className="sym move-good">{teach.better_san}</span>.
            </p>
            <div className="theme-chips" aria-label="Themes">
              {themeChips(t, !missed).map((label) => <span key={label} className="theme-chip">{label}</span>)}
            </div>
            <TacticExplanation
              practice={t}
              mistakeFirst
              bestLabel={missed ? 'The better move' : 'Their tactic'}
              noteType={missed ? 'find' : 'avoid'}
            />
            <p className="tactic-game">
              <a href={`https://lichess.org/${t.lichess_game_id}`} target="_blank" rel="noopener noreferrer">
                Your game vs {t.opponent} · {formatGameDate(t.played_at)} · move {t.move_number}
              </a>
            </p>
            <div className="review-grades">
              <button type="button" className="btn btn-primary" onClick={gotIt} disabled={saving}>
                <IconArrowRight size={16} /> Got it
              </button>
            </div>
          </div>
        </div>
      )}
    />
  );
}
