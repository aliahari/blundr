import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Chessboard } from 'react-chessboard';
import { Chess } from 'chess.js';
import { answerCard, postTrainingRun } from '../services/api';
import type { TacticCardType, TacticMove, TacticPractice } from '../types';
import AnalyseButton from './AnalyseButton';
import BoardWithPanel from './BoardWithPanel';
import TacticHistoryStrip from './TacticHistoryStrip';
import { IconArrowRight } from './icons';
import { useClickToMove } from '../utils/clickToMove';
import { promotionFor } from '../utils/promotion';
import { themeChips } from '../utils/tacticText';
import TacticExplanation from './TacticExplanation';
import { BOARD_DARK, BOARD_LIGHT, RIGHT_ARROW } from '../utils/boardColors';

/**
 * One tactic played as a line (specs/features/03-tactics, D7, R3), shared by the
 * review queue and Woodpecker drills (woodpecker.md). The other side's moves play
 * themselves; on an asked move any accepted move is right, anything else is wrong,
 * and after a wrong move the answer is shown and the line goes on once you play it.
 * The theme and the explanation only show after the last move (R3.5).
 *
 * review: asks only the due (graded) moves, sends each answer as soon as it is
 * played and posts the tactics ring run at the end.
 * drill: asks every trainee move, grades nothing, and times the solve from the
 * first asked move to the last trainee move (capped at 600 s).
 */

export type DrillResult = { correct: boolean; seconds: number };

interface Props {
  practice: TacticPractice;
  mode: 'review' | 'drill';
  onFinished?: (r: DrillResult) => void; // called once, when the line ends
  onNext: () => void; // the "Next" button
  header?: ReactNode; // drill: cycle / clock line above the prompt
  nextLabel?: string;
}

const MAX_SECONDS = 600;

const AUTO_MS = 400;

// auto: a move plays itself (or the board is locked between moves)
type Phase = 'auto' | 'ask' | 'wrong' | 'done';

/** What to do on the first move. Only the side to move: the card type, the theme and what
 * was played in the game stay hidden until the end (R3.5), so the position is a plain puzzle. */
function firstPrompt(t: TacticPractice): string {
  return `${t.trainee_color === 'white' ? 'White' : 'Black'} to move.`;
}

const BADGE: Record<TacticCardType, { label: string; className: string }> = {
  find: { label: 'FIND', className: 'card-type-avoid' },
  spot: { label: 'SPOT', className: 'card-type-punish' },
  avoid: { label: 'AVOID', className: 'card-type-avoid' },
};

/** "23. Nf5 Qd7 24. Nxg7": moves numbered from their own positions. */
function numberedMoves(moves: TacticMove[]): string {
  return moves.map((m, i) => {
    const fields = m.fen_before.split(' ');
    const full = fields[5] ?? '1';
    if (fields[1] === 'w') return `${full}. ${m.san}`;
    return i === 0 ? `${full}... ${m.san}` : m.san;
  }).join(' ');
}

/** The position after the line's last move. */
function finalFen(tactic: TacticPractice): string {
  const last = tactic.moves[tactic.moves.length - 1];
  if (!last) return tactic.start_fen;
  try {
    const game = new Chess(last.fen_before);
    game.move({ from: last.uci.slice(0, 2), to: last.uci.slice(2, 4), promotion: last.uci[4] });
    return game.fen();
  } catch {
    return last.fen_before;
  }
}

/** A naive-UTC time from the backend as a Date. */
const utc = (iso: string) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);

/** "12 Nov 2026" (in the browser's locale): when the game was played. */
export function formatGameDate(playedAt: string): string {
  return utc(playedAt).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
}

const MAX_ALTERNATIVES = 4;

/** The other moves accepted on the line's first trainee move, in SAN ("Rf7+, Rf5"), so a
 * different top move on the analysis board (which opens there) doesn't read as a
 * contradiction. Empty when the solution was the only move. */
export function alternatives(moves: TacticMove[]): string[] {
  const first = moves.find((m) => m.by === 'trainee');
  if (!first?.accepted) return [];
  const sans: string[] = [];
  for (const uci of first.accepted) {
    if (uci === first.uci) continue;
    try {
      const game = new Chess(first.fen_before);
      sans.push(game.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] }).san);
    } catch {
      // not legal here: leave it out
    }
  }
  return sans;
}

function isAsked(move: TacticMove, mode: Props['mode']): boolean {
  if (move.by !== 'trainee') return false;
  return mode === 'drill' || (move.graded && move.card_id !== null);
}

export default function TacticLinePlayer({ practice: t, mode, onFinished, onNext, header, nextLabel }: Props) {
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState<Phase>('auto');
  const [fen, setFen] = useState(t.start_fen);
  const [played, setPlayed] = useState<string | null>(null); // the wrong move just tried
  const [repeated, setRepeated] = useState(false); // ...and it was the game move (review, teach-first.md)
  const [why, setWhy] = useState(false); // the explanation is open (review)
  const [note, setNote] = useState<string | null>(null); // another accepted move was played
  const [missed, setMissed] = useState(0); // asked moves answered wrong
  const [result, setResult] = useState<DrillResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [graded, setGraded] = useState({ right: 0, answers: 0 }); // this run's graded answers
  const [nextDue, setNextDue] = useState<string | null>(null); // latest due_at they returned
  const clickToMove = useClickToMove();
  const timer = useRef<number | undefined>(undefined);
  const clockStart = useRef<number | null>(null);
  const clockStop = useRef<number | null>(null);
  const wrongTry = useRef(false);
  const finished = useRef(false);
  const lastTrainee = t.moves.reduce((last, m, i) => (m.by === 'trainee' ? i : last), -1);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  // Each move: the other side's, and yours when not asked, play themselves
  useEffect(() => {
    window.clearTimeout(timer.current);
    if (index >= t.moves.length) {
      setFen(finalFen(t));
      setPhase('done');
      if (finished.current) return;
      finished.current = true;
      const start = clockStart.current ?? performance.now();
      const stop = clockStop.current ?? performance.now();
      const r = {
        correct: !wrongTry.current,
        seconds: Math.min(MAX_SECONDS, Math.max(0.1, (stop - start) / 1000)),
      };
      setResult(r);
      if (mode === 'review') postTrainingRun('tactics', t.tactic_id); // the daily ring (daily-rings.md)
      onFinished?.(r);
      return;
    }
    const move = t.moves[index];
    setFen(move.fen_before);
    setPlayed(null);
    if (!isAsked(move, mode)) {
      setPhase('auto');
      timer.current = window.setTimeout(() => setIndex((i) => i + 1), AUTO_MS);
      return;
    }
    if (clockStart.current === null) clockStart.current = performance.now();
    setPhase('ask');
  }, [t, index, mode]);

  /** Sends a due move's answer as soon as it is played (review only). */
  const save = (cardId: number, correct: boolean) => {
    setGraded((g) => ({ right: g.right + (correct ? 1 : 0), answers: g.answers + 1 }));
    answerCard(cardId, correct)
      .then((card) => {
        if (card?.due_at) setNextDue((d) => (d && d > card.due_at ? d : card.due_at));
      })
      .catch(() => setError("Couldn't save that result. Check your connection."));
  };

  const onPieceDrop = (from: string, to: string, piece: string): boolean => {
    if (phase !== 'ask' && phase !== 'wrong') return false;
    const move = t.moves[index];
    const right = [move.uci, ...(move.accepted ?? [])];
    const game = new Chess(move.fen_before);
    let tried;
    try {
      tried = game.move({ from, to, promotion: promotionFor(game, from, to, piece, right) });
    } catch {
      return false;
    }
    const uci = tried.from + tried.to + (tried.promotion ?? '');
    if (right.includes(uci)) {
      if (mode === 'review' && phase === 'ask' && move.card_id !== null) save(move.card_id, true);
      if (index === lastTrainee) clockStop.current = performance.now();
      if (uci !== move.uci) {
        setNote(t.card_type === 'avoid'
          ? `${tried.san} is safe too. The engine's choice was ${move.san}.`
          : `${tried.san} works too. The line goes on with ${move.san}.`);
      }
      setFen(game.fen());
      setPhase('auto'); // locked until the next move
      timer.current = window.setTimeout(() => setIndex((i) => i + 1), uci === move.uci ? 250 : 900);
      return true;
    }
    if (phase === 'ask') {
      wrongTry.current = true;
      setMissed((n) => n + 1);
      if (mode === 'review' && move.card_id !== null) save(move.card_id, false);
    }
    // Review: the move played in the game (find / avoid, first asked move) brings the
    // explanation back; any other wrong move offers "Why?" (teach-first.md, T2)
    const again = mode === 'review' && t.card_type !== 'spot' && uci === t.played_uci
      && t.moves.findIndex((m) => isAsked(m, mode)) === index;
    setRepeated(again);
    if (again) setWhy(true);
    setPlayed(tried.san);
    setPhase('wrong');
    return false;
  };

  const move = t.moves[Math.min(index, t.moves.length - 1)];
  const traineeColor = t.trainee_color === 'white' ? 'w' : 'b';
  const canMove = phase === 'ask' || phase === 'wrong';
  const arrows: Array<[any, any, string]> =
    phase === 'wrong' ? [[move.uci.slice(0, 2), move.uci.slice(2, 4), RIGHT_ARROW]] : [];
  const steps = t.moves.filter((m) => m.by === 'trainee');
  const stepsDone = t.moves.slice(0, index).filter((m) => m.by === 'trainee').length;
  const firstStep = stepsDone === 0;
  const askedCount = t.moves.filter((m) => isAsked(m, mode)).length;
  const badge = BADGE[t.card_type];
  const themes = themeChips(t, t.card_type !== 'find' && mode === 'review');
  const others = alternatives(t.moves);

  let verdict: string;
  if (mode === 'drill') {
    const secs = result ? `${result.seconds.toFixed(1)} s` : '';
    verdict = missed === 0 ? `Solved in ${secs}.` : `Missed · ${secs}.`;
  } else if (askedCount === 0) {
    verdict = 'Line played.';
  } else if (missed === 0) {
    verdict = 'Solved.';
  } else {
    verdict = `Missed ${missed} of ${askedCount} move${askedCount === 1 ? '' : 's'}.`;
  }

  return (
    <BoardWithPanel
      board={(
        <>
          <div className="review-board">
            <Chessboard
              promotionDialogVariant="modal"
              position={fen}
              onPieceDrop={onPieceDrop}
              {...clickToMove({ fen: move.fen_before, side: t.trainee_color, enabled: canMove, tryMove: onPieceDrop })}
              boardOrientation={t.trainee_color}
              arePiecesDraggable={canMove}
              isDraggablePiece={({ piece }) => piece[0] === traineeColor}
              animationDuration={250}
              customBoardStyle={{ borderRadius: '6px' }}
              customLightSquareStyle={{ backgroundColor: BOARD_LIGHT }}
              customDarkSquareStyle={{ backgroundColor: BOARD_DARK }}
              customArrows={arrows}
            />
          </div>
          <p className="line-moves">
            {index > 0 ? numberedMoves(t.moves.slice(0, index)) : 'Position from your game'}
          </p>
        </>
      )}
      panel={(
        <div className="practice-panel">
          {header}
          <div className="review-meta">
            <span>
              {phase === 'done' && <span className={`card-type-badge ${badge.className}`}>{badge.label}</span>}
              {steps.length > 1 ? `${stepsDone} of ${steps.length} moves` : ''}
            </span>
            {phase === 'done' && <span title={t.opponent}>vs {t.opponent}</span>}
          </div>

          <div className="review-prompt">
            {error && <div className="error-message">{error}</div>}

            {phase === 'auto' && move.by === 'other' && <p className="muted">Then {move.san}…</p>}
            {phase === 'auto' && move.by === 'trainee' && !isAsked(move, mode) && (
              <p className="muted">Played for you: {move.san}…</p>
            )}

            {phase === 'ask' && <p>{firstStep ? firstPrompt(t) : 'Keep going: your move.'}</p>}

            {phase === 'wrong' && repeated && (
              <>
                <p className="attempt-wrong">That's the move you played in the game.</p>
                <TacticExplanation practice={t} mistakeFirst />
              </>
            )}
            {phase === 'wrong' && (
              <p className="attempt-wrong">
                {repeated ? '' : played ? `${played} isn't it. ` : ''}The move here is{' '}
                <span className="sym move-good">{move.san}</span>. Play it to go on.
              </p>
            )}
            {phase === 'wrong' && mode === 'review' && !repeated && (
              <>
                <p className="tactic-why">
                  <button type="button" className="tactic-why-link" onClick={() => setWhy((w) => !w)}>Why?</button>
                </p>
                {why && <TacticExplanation practice={t} />}
              </>
            )}

            {note && phase !== 'done' && <p className="intro-note">{note}</p>}

            {phase === 'done' && (
              <>
                <p className={missed ? 'attempt-wrong' : 'attempt-correct'}>
                  {verdict}{' '}{numberedMoves(t.moves)}
                </p>
                {note && <p className="intro-note">{note}</p>}
                {others.length > 0 && (
                  <p className="muted tactic-alternatives">
                    {t.card_type === 'avoid' ? 'Also safe' : 'Also good'}:{' '}
                    {others.slice(0, MAX_ALTERNATIVES).join(', ')}
                    {others.length > MAX_ALTERNATIVES ? ` and ${others.length - MAX_ALTERNATIVES} more` : ''}.
                  </p>
                )}
                <div className="theme-chips" aria-label="Themes">
                  {themes.map((label) => <span key={label} className="theme-chip">{label}</span>)}
                </div>
                {mode === 'review' ? (
                  <>
                    {!why && (
                      <p className="tactic-why">
                        <button type="button" className="tactic-why-link" onClick={() => setWhy(true)}>Why?</button>
                      </p>
                    )}
                    {why && <TacticExplanation practice={t} />}
                  </>
                ) : <TacticExplanation practice={t} />}
                <p className="tactic-game">
                  <a href={`https://lichess.org/${t.lichess_game_id}`} target="_blank" rel="noopener noreferrer">
                    Your game vs {t.opponent} · {formatGameDate(t.played_at)} · move {t.move_number}
                  </a>
                </p>
                {mode === 'review' && t.history && (
                  <TacticHistoryStrip
                    history={t.history}
                    today={missed === 0 ? 'right' : 'wrong'}
                    graded={graded}
                    nextDue={nextDue}
                  />
                )}
                <div className="review-grades">
                  <button type="button" className="btn btn-primary" onClick={onNext}>
                    <IconArrowRight size={16} /> {nextLabel ?? 'Next'}
                  </button>
                  <AnalyseButton fen={t.start_fen} orientation={t.trainee_color} />
                </div>
              </>
            )}
          </div>
        </div>
      )}
    />
  );
}
