import { useCallback, useEffect, useRef, useState } from 'react';
import { Chessboard } from 'react-chessboard';
import { Chess } from 'chess.js';
import { answerCard, getLine, postTrainingRun, REVIEW_MORE_STEP } from '../services/api';
import type { LinePractice } from '../types';
import BoardWithPanel from './BoardWithPanel';
import LineReview, { ExplanationBox, OwnerEdit } from './LineReview';
import { TheirMove } from './ExplanationPanel';
import { useClickToMove } from '../utils/clickToMove';
import { promotionFor } from '../utils/promotion';
import AnalyseButton from './AnalyseButton';
import MoveList, { ALSO_GOOD_SQUARE, numbered, OutOfTheoryTag } from './MoveList';
import { BOARD_DARK, BOARD_LIGHT, RIGHT_ARROW } from '../utils/boardColors';

/**
 * Practising whole lines (specs/features/02-openings/repertoire-builder.md,
 * "Revisions"): from the start to the end of a branch, you play every one of
 * your moves and the opponent's replies play themselves. A new move is shown
 * with its explanation first; after that the explanation only appears when
 * you play a wrong move. Only due moves are graded. Punish cards follow, in
 * their own one-position flow.
 */

const OPPONENT_MS = 450;

type Phase = 'opponent' | 'learn' | 'ask' | 'wrong' | 'done';

/** "3...Nf6": the move at `ply` (0 = White's first) numbered on its own. */
function numberedAt(ply: number, san: string): string {
  return `${Math.floor(ply / 2) + 1}${ply % 2 === 0 ? '.' : '...'}${san}`;
}

/** What a finished line is recorded against: its last move's card. */
function lineRef(line: LinePractice): string {
  const card = [...line.moves].reverse().find((m) => m.card_id !== null)?.card_id;
  return card != null ? `card:${card}` : line.color;
}

const ALSO_GOOD_MS = 600; // an also-good move stays on the board this long

/** A sound move that isn't the course's, just played (course-review-learn C2). */
interface AlsoGood { san: string; from: string; to: string }

interface Props {
  isOwner: boolean;
  /** A course's Review: only its variations, one after another, then `onEmpty`. */
  courseId?: number;
  /** Called (with how many lines were done) when a course has nothing more to review. */
  onEmpty?: (linesDone: number) => void;
  /** A course's Review: how many of its lines were due when it opened, for the progress bar. */
  linesDue?: number;
  /** Called when the user moves on from a finished line (the training session). */
  onRunDone?: () => void;
}

export default function OpeningPractice({ isOwner, courseId, onEmpty, linesDue, onRunDone }: Props) {
  const [line, setLine] = useState<LinePractice | null>(null);
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState<Phase>('opponent');
  const [fen, setFen] = useState(new Chess().fen());
  const [played, setPlayed] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [noLines, setNoLines] = useState(false);
  const [extraNew, setExtraNew] = useState(0);
  const [linesDone, setLinesDone] = useState(0);
  const [alsoGood, setAlsoGood] = useState<AlsoGood | null>(null);
  const resetTimer = useRef<number | undefined>(undefined);
  const clickToMove = useClickToMove();
  const graded = useRef<Set<number>>(new Set()); // once per session
  const timer = useRef<number | undefined>(undefined);

  const load = useCallback(async (extra: number) => {
    setLoading(true);
    setError(null);
    try {
      const next = await getLine(extra, courseId);
      setLine(next);
      setNoLines(next === null);
      setIndex(0);
      setPlayed(null);
      setFen(next ? next.moves[0].fen_before : new Chess().fen());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load a line.");
    } finally {
      setLoading(false);
    }
  }, [courseId]);

  useEffect(() => {
    load(0);
    return () => { window.clearTimeout(timer.current); window.clearTimeout(resetTimer.current); };
  }, [load]);

  // A course's review ends when nothing of it is left to review
  useEffect(() => {
    if (courseId !== undefined && noLines && !loading) onEmpty?.(linesDone);
  }, [courseId, noLines, loading, linesDone, onEmpty]);

  // Each move: the opponent's plays itself; yours is taught (if new) or asked
  useEffect(() => {
    if (!line) return;
    window.clearTimeout(timer.current);
    window.clearTimeout(resetTimer.current);
    setAlsoGood(null);
    if (index >= line.moves.length) {
      setPhase('done');
      // The daily ring (daily-rings.md): a course's review counts against the course
      postTrainingRun('openings', courseId ?? lineRef(line));
      return;
    }
    const move = line.moves[index];
    setFen(move.fen_before);
    if (move.by === 'opponent') {
      setPhase('opponent');
      timer.current = window.setTimeout(() => setIndex((i) => i + 1), OPPONENT_MS);
      return;
    }
    const firstTime = move.new && move.card_id !== null && !graded.current.has(move.card_id);
    setPhase(firstTime ? 'learn' : 'ask');
  }, [line, index, courseId]);

  const grade = (cardId: number | null, correct: boolean) => {
    if (cardId === null || graded.current.has(cardId)) return;
    graded.current.add(cardId);
    answerCard(cardId, correct).catch(() => setError("Couldn't save that result. Check your connection."));
  };

  const advance = () => {
    setPlayed(null);
    setIndex((i) => i + 1);
  };

  const onPieceDrop = (from: string, to: string, piece: string): boolean => {
    if (!line || (phase !== 'ask' && phase !== 'learn' && phase !== 'wrong')) return false;
    const move = line.moves[index];
    const game = new Chess(move.fen_before);
    let tried;
    try {
      const promotion = promotionFor(game, from, to, piece, [move.uci]);
      tried = game.move({ from, to, promotion });
    } catch {
      return false;
    }
    const uci = tried.from + tried.to + (tried.promotion ?? '');
    window.clearTimeout(resetTimer.current);
    setAlsoGood(null);
    if (uci === move.uci) {
      // Right: counts as right if due (a move missed earlier this line was already sent as wrong)
      if (move.graded && phase !== 'wrong') grade(move.card_id, true);
      setFen(game.fen());
      window.setTimeout(advance, 250);
      return true;
    }
    if (phase === 'learn') return false; // learning: just play the move shown
    if (move.also_good.includes(uci)) {
      // Sound, but not the course's: shown, then taken back; not graded, the move not revealed
      setAlsoGood({ san: tried.san, from: tried.from, to: tried.to });
      setFen(game.fen());
      resetTimer.current = window.setTimeout(() => setFen(move.fen_before), ALSO_GOOD_MS);
      return true;
    }
    if (move.graded) grade(move.card_id, false);
    setPlayed(tried.san);
    setPhase('wrong');
    return false;
  };

  const reviewMore = () => {
    const extra = extraNew + REVIEW_MORE_STEP;
    setExtraNew(extra);
    load(extra);
  };

  if (loading) return <div className="status-message"><p>Loading a line…</p></div>;
  if (error && !line) return <div className="error-message">{error}</div>;

  if ((noLines || !line) && courseId !== undefined) {
    return <div className="status-message"><p>Nothing left to review in this course.</p></div>;
  }

  if (noLines || !line) {
    // No opening line due: punish cards from your games, then Review more
    return (
      <div>
        {linesDone > 0 && <p className="detail-message" role="status">{linesDone} line{linesDone === 1 ? '' : 's'} done.</p>}
        <LineReview isOwner={isOwner} kinds={['deviation']} />
        <div className="review-grades">
          <button type="button" className="btn btn-secondary" onClick={reviewMore}>Review more lines</button>
        </div>
      </div>
    );
  }

  const move = line.moves[Math.min(index, line.moves.length - 1)];
  const sansSoFar = line.moves.slice(0, index).map((m) => m.san);
  const ownColor = line.color === 'white' ? 'w' : 'b';
  const showAnswer = phase === 'learn' || phase === 'wrong';
  const arrows: Array<[any, any, string]> =
    showAnswer ? [[move.uci.slice(0, 2), move.uci.slice(2, 4), RIGHT_ARROW]] : [];
  const yours = line.moves.filter((m) => m.by === 'user');
  const yoursDone = line.moves.slice(0, index).filter((m) => m.by === 'user').length;
  // Why the opponent played their move, from the explanation of your reply:
  // only with a move shown to learn or after a wrong one, never as a hint
  // while you recall (course-review-learn C4)
  const theirPly = showAnswer ? index - 1 : -1;
  const theirs = theirPly >= 0 ? line.moves[theirPly] : undefined;
  const reply = line.moves[theirPly + 1];
  const theirMove = theirs?.by === 'opponent' && reply?.by === 'user' && reply.explanation?.their_move
    ? { label: numberedAt(theirPly, theirs.san), text: reply.explanation.their_move } : null;
  const leftTheory = line.out_of_theory_at !== null && index > line.out_of_theory_at;
  // Lines in this review: those due when it opened, never fewer than reached so far
  const linesTotal = Math.max(linesDue ?? 0, linesDone + 1);
  const squareStyles = alsoGood ? { [alsoGood.from]: ALSO_GOOD_SQUARE, [alsoGood.to]: ALSO_GOOD_SQUARE } : {};

  return (
    <BoardWithPanel
      board={(
        <>
          <div className="review-board">
            <Chessboard
              promotionDialogVariant="modal"
              position={fen}
              onPieceDrop={onPieceDrop}
              {...clickToMove({
                fen: move.fen_before,
                side: line.color,
                enabled: phase === 'ask' || phase === 'learn' || phase === 'wrong',
                tryMove: onPieceDrop,
                squareStyles,
              })}
              boardOrientation={line.color}
              arePiecesDraggable={phase === 'ask' || phase === 'learn' || phase === 'wrong'}
              isDraggablePiece={({ piece }) => piece[0] === ownColor}
              animationDuration={250}
              customBoardStyle={{ borderRadius: '6px' }}
              customLightSquareStyle={{ backgroundColor: BOARD_LIGHT }}
              customDarkSquareStyle={{ backgroundColor: BOARD_DARK }}
              customArrows={arrows}
            />
          </div>

          <MoveList sans={sansSoFar} outOfTheoryAt={line.out_of_theory_at} />
        </>
      )}
      panel={(
        <div className="practice-panel">
          {courseId !== undefined && (
            <div className="course-progress review-lines-progress">
              <span className="progress-label">
                Line {linesDone + 1} of {linesTotal}
              </span>
              <div className="progress-bar" role="progressbar" aria-label="Lines reviewed"
                aria-valuemin={0} aria-valuemax={linesTotal} aria-valuenow={linesDone}>
                <div className="progress-fill" style={{ width: `${Math.round((linesDone / linesTotal) * 100)}%` }} />
              </div>
            </div>
          )}
          <div className="review-meta">
            <span className="line-meta">
              <span className="card-type-badge card-type-avoid">LINE</span>
              <span className="progress-bar line-moves-progress" role="progressbar"
                title={`${yoursDone} of ${yours.length} moves`} aria-label="Moves played in this line"
                aria-valuemin={0} aria-valuemax={yours.length} aria-valuenow={yoursDone}>
                <span className="progress-fill"
                  style={{ display: 'block', width: `${yours.length ? Math.round((yoursDone / yours.length) * 100) : 0}%` }} />
              </span>
              {leftTheory && <OutOfTheoryTag />}
            </span>
            <span title={line.title ?? undefined}>{line.title ?? 'Your repertoire'}</span>
          </div>

          <div className="review-prompt">
            {error && <div className="error-message">{error}</div>}

            {phase === 'opponent' && !theirMove && <p className="muted">Your opponent plays {move.san}…</p>}

            {theirMove && <TheirMove moveLabel={theirMove.label} text={theirMove.text} />}

            {phase === 'learn' && (
              <>
                <p>New move. Here you play <span className="sym move-good">{move.san}</span>: play it on the board.</p>
                {move.explanation
                  ? <ExplanationBox explanation={move.explanation} moveSan={move.san} hideTheirMove={!!theirMove} />
                  : <p className="intro-note">The explanation for this move is still being written.</p>}
              </>
            )}

            {alsoGood && (
              <p className="attempt-alt" role="status">
                {alsoGood.san} is a good move, but not this course's. Find the course move.
              </p>
            )}

            {phase === 'ask' && !alsoGood && (
              <p>{move.graded ? 'Your move.' : 'Your move (already learned, not graded).'}</p>
            )}

            {phase === 'wrong' && (
              <>
                <p className="attempt-wrong">
                  {played ? `${played} isn't it. ` : ''}The move here is <span className="sym move-good">{move.san}</span>.
                  Play it to go on.
                </p>
                {move.explanation && <ExplanationBox explanation={move.explanation} moveSan={move.san} hideTheirMove={!!theirMove} />}
              </>
            )}

            {(phase === 'learn' || phase === 'wrong') && isOwner && (
              <OwnerEdit key={`${move.fen_before}|${move.uci}`} fen={move.fen_before} moveUci={move.uci} moveSan={move.san} />
            )}

            {phase === 'done' && (
              <>
                <p className="attempt-correct">Line done: {numbered(line.moves.map((m) => m.san))}</p>
                <div className="review-grades">
                  <button type="button" className="btn btn-primary"
                    onClick={() => { setLinesDone((n) => n + 1); load(extraNew); onRunDone?.(); }}>
                    Next line
                  </button>
                  <AnalyseButton fen={fen} orientation={line.color} />
                </div>
              </>
            )}
          </div>
        </div>
      )}
    />
  );
}
