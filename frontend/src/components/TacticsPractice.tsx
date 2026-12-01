import { useCallback, useEffect, useRef, useState } from 'react';
import { Chessboard } from 'react-chessboard';
import { Chess } from 'chess.js';
import { answerCard, getReviewStats, getTacticPractice, REVIEW_MORE_STEP } from '../services/api';
import type { ReviewGrade, ReviewStats, TacticCardType, TacticMove, TacticPractice } from '../types';
import BoardWithPanel from './BoardWithPanel';
import WeakThemes from './WeakThemes';
import { IconArrowRight, IconCheck, IconStar } from './icons';
import { useClickToMove } from '../utils/clickToMove';
import { promotionFor } from '../utils/promotion';
import { NO_CLEAR_THEME, themeLabel } from '../utils/tacticThemes';

/**
 * Practising tactics from your games (specs/features/03-tactics, D7, R3):
 * the line-practice flow of OpeningPractice, on a tactic. The other side's
 * moves, and your moves that aren't due, play themselves; on a due move any
 * accepted move is right, anything else is graded Again, the answer is shown
 * and the line goes on once you play it. The theme and the explanation only
 * show after the last move (showing the theme first is a hint, R3.5); then
 * the moves you found are graded with Again / Good / Easy.
 */

const BOARD_LIGHT = '#e9dcc3';
const BOARD_DARK = '#8b6b4a';
const AUTO_MS = 400;

// auto: a move plays itself (or the board is locked between moves)
type Phase = 'auto' | 'ask' | 'wrong' | 'done';

/** What to do on the first move; the theme stays hidden until the end (R3.5). */
function firstPrompt(t: TacticPractice): string {
  if (t.card_type === 'find') return 'Your move: find the tactic.';
  if (t.card_type === 'spot') return `After your ${t.played_san}, find your opponent's best move.`;
  return `In the game you played ${t.played_san}. Find a safe move instead.`;
}

const BADGE: Record<TacticCardType, { label: string; className: string }> = {
  find: { label: 'FIND', className: 'card-type-avoid' },
  spot: { label: 'SPOT', className: 'card-type-punish' },
  avoid: { label: 'AVOID', className: 'card-type-avoid' },
};

/** "23. Nf5 Qd7 24. Nxg7": moves numbered from their own positions. */
/** An explanation as its own sentence: every form (a theme's, "Your move allowed …",
 * "Best was …") starts with a capital or a move and has no final stop. */
function asSentence(text: string): string {
  const trimmed = text.trim();
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`;
}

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

export default function TacticsPractice() {
  const [tactic, setTactic] = useState<TacticPractice | null>(null);
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState<Phase>('auto');
  const [fen, setFen] = useState(new Chess().fen());
  const [played, setPlayed] = useState<string | null>(null); // the wrong move just tried
  const [note, setNote] = useState<string | null>(null); // another accepted move was played
  const [solved, setSolved] = useState<number[]>([]); // due cards found first time, graded at the end
  const [missed, setMissed] = useState<number[]>([]); // due cards graded Again
  const [grading, setGrading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [stats, setStats] = useState<ReviewStats | null>(null);
  const [extraNew, setExtraNew] = useState(0);
  const [tacticsDone, setTacticsDone] = useState(0);
  const clickToMove = useClickToMove();
  const timer = useRef<number | undefined>(undefined);
  const request = useRef(0); // only the latest load's response is used

  const load = useCallback(async (extra: number) => {
    window.clearTimeout(timer.current);
    const mine = ++request.current;
    setLoading(true);
    setError(null);
    try {
      const next = await getTacticPractice(extra);
      if (mine !== request.current) return;
      setTactic(next);
      setIndex(0);
      setPhase('auto');
      setPlayed(null);
      setNote(null);
      setSolved([]);
      setMissed([]);
      setFen(next ? next.start_fen : new Chess().fen());
      if (!next) {
        const s = await getReviewStats(['tactic']).catch(() => null);
        if (mine === request.current) setStats(s);
      }
    } catch (err) {
      if (mine === request.current) setError(err instanceof Error ? err.message : "Couldn't load a tactic.");
    } finally {
      if (mine === request.current) setLoading(false);
    }
  }, []);

  useEffect(() => { load(0); return () => window.clearTimeout(timer.current); }, [load]);

  // Each move: the other side's, and yours when not due, play themselves; a due one is asked
  useEffect(() => {
    if (!tactic) return;
    window.clearTimeout(timer.current);
    if (index >= tactic.moves.length) {
      setFen(finalFen(tactic));
      setPhase('done');
      return;
    }
    const move = tactic.moves[index];
    setFen(move.fen_before);
    setPlayed(null);
    if (move.by === 'other' || !move.graded || move.card_id === null) {
      setPhase('auto');
      timer.current = window.setTimeout(() => setIndex((i) => i + 1), AUTO_MS);
      return;
    }
    setPhase('ask');
  }, [tactic, index]);

  const onPieceDrop = (from: string, to: string, piece: string): boolean => {
    if (!tactic || (phase !== 'ask' && phase !== 'wrong')) return false;
    const move = tactic.moves[index];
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
      if (phase === 'ask' && move.card_id !== null) {
        const id = move.card_id;
        setSolved((s) => [...s, id]);
      }
      if (uci !== move.uci) {
        setNote(tactic.card_type === 'avoid'
          ? `${tried.san} is safe too. The engine's choice was ${move.san}.`
          : `${tried.san} works too. The line goes on with ${move.san}.`);
      }
      setFen(game.fen());
      setPhase('auto'); // locked until the next move
      timer.current = window.setTimeout(() => setIndex((i) => i + 1), uci === move.uci ? 250 : 900);
      return true;
    }
    if (phase === 'ask' && move.card_id !== null) {
      const id = move.card_id;
      setMissed((m) => [...m, id]);
      answerCard(id, 'again').catch(() => setError("Couldn't save that result. Check your connection."));
    }
    setPlayed(tried.san);
    setPhase('wrong');
    return false;
  };

  const finish = async (g: ReviewGrade | null) => {
    if (g && solved.length > 0) {
      // One at a time, each dropped once saved, so a retry never grades a card twice
      setGrading(true);
      setError(null);
      let left = solved;
      try {
        for (const id of solved) {
          await answerCard(id, g);
          left = left.filter((x) => x !== id);
          setSolved(left);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Couldn't save that result. Check your connection.");
        setGrading(false);
        return;
      }
      setGrading(false);
    }
    setTacticsDone((n) => n + 1);
    load(extraNew);
  };

  const reviewMore = () => {
    const extra = extraNew + REVIEW_MORE_STEP;
    setExtraNew(extra);
    load(extra);
  };

  let content;
  if (loading) {
    content = <div className="status-message"><p>Loading a tactic…</p></div>;
  } else if (error && !tactic) {
    content = <div className="error-message">{error}</div>;
  } else if (!tactic) {
    content = (
      <div className="status-message">
        {tacticsDone > 0 && (
          <p className="detail-message" role="status">{tacticsDone} tactic{tacticsDone === 1 ? '' : 's'} done.</p>
        )}
        <p>{extraNew > 0 ? 'Nothing more to review.' : 'No tactics due for review right now.'}</p>
        {stats && stats.total_cards > 0 && (
          <button type="button" className="btn btn-secondary" onClick={reviewMore}>Review more</button>
        )}
        {stats && stats.total_cards > 0 && stats.new_remaining_today === 0 && (
          <p>
            You've reached today's limit of new tactics. Ones you've started come back when
            they're due; you can raise the limit in Settings.
          </p>
        )}
        {stats && stats.total_cards > 0 && stats.new_remaining_today > 0 && (
          <p>{stats.total_cards} card{stats.total_cards === 1 ? '' : 's'} scheduled. Come back later.</p>
        )}
        {stats && stats.total_cards === 0 && (
          <p>Sync some games first: tactics are found in them.</p>
        )}
      </div>
    );
  } else {
    content = renderTactic(tactic);
  }

  function renderTactic(t: TacticPractice) {
    const move = t.moves[Math.min(index, t.moves.length - 1)];
    const traineeColor = t.trainee_color === 'white' ? 'w' : 'b';
    const canMove = phase === 'ask' || phase === 'wrong';
    const arrows: Array<[any, any, string]> =
      phase === 'wrong' ? [[move.uci.slice(0, 2), move.uci.slice(2, 4), '#5cb87a']] : [];
    const steps = t.moves.filter((m) => m.by === 'trainee');
    const stepsDone = t.moves.slice(0, index).filter((m) => m.by === 'trainee').length;
    const firstStep = stepsDone === 0;
    const gradedCount = t.moves.filter((m) => m.by === 'trainee' && m.graded && m.card_id !== null).length;
    const badge = BADGE[t.card_type];
    const themes = t.themes.length ? t.themes.map((th) => themeLabel(th)) : [NO_CLEAR_THEME];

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
            <div className="review-meta">
              <span>
                <span className={`card-type-badge ${badge.className}`}>{badge.label}</span>
                {steps.length > 1 ? `${stepsDone} of ${steps.length} moves` : ''}
              </span>
              <span title={t.opponent}>vs {t.opponent}</span>
            </div>

            <div className="review-prompt">
              {error && <div className="error-message">{error}</div>}

              {phase === 'auto' && move.by === 'other' && <p className="muted">Then {move.san}…</p>}
              {phase === 'auto' && move.by === 'trainee' && !move.graded && (
                <p className="muted">Played for you: {move.san}…</p>
              )}

              {phase === 'ask' && <p>{firstStep ? firstPrompt(t) : 'Keep going: your move.'}</p>}

              {phase === 'wrong' && (
                <p className="attempt-wrong">
                  {played ? `${played} isn't it. ` : ''}The move here is <span className="sym move-good">{move.san}</span>.
                  Play it to go on.
                </p>
              )}

              {note && phase !== 'done' && <p className="intro-note">{note}</p>}

              {phase === 'done' && (
                <>
                  <p className={missed.length ? 'attempt-wrong' : 'attempt-correct'}>
                    {gradedCount === 0
                      ? 'Line played.'
                      : missed.length === 0
                        ? 'Solved.'
                        : `Missed ${missed.length} of ${gradedCount} move${gradedCount === 1 ? '' : 's'}.`}
                    {' '}{numberedMoves(t.moves)}
                  </p>
                  {note && <p className="intro-note">{note}</p>}
                  <div className="theme-chips" aria-label="Themes">
                    {themes.map((label) => <span key={label} className="theme-chip">{label}</span>)}
                  </div>
                  {t.card_type === 'avoid'
                    ? <p className="tactic-explanation">In the game you played {t.played_san}.{t.explanation ? ` ${asSentence(t.explanation)}` : ''}</p>
                    : t.explanation && <p className="tactic-explanation">{t.explanation}</p>}
                  <p className="tactic-game">
                    <a href={`https://lichess.org/${t.lichess_game_id}`} target="_blank" rel="noopener noreferrer">
                      Your game vs {t.opponent}, move {t.move_number}
                    </a>
                  </p>
                  {solved.length > 0 ? (
                    <div className="review-grades">
                      <button type="button" className="btn btn-secondary" disabled={grading} onClick={() => finish('again')}>
                        Again
                      </button>
                      <button type="button" className="btn btn-primary" disabled={grading} onClick={() => finish('good')}>
                        <IconCheck size={16} /> Good
                      </button>
                      <button type="button" className="btn btn-secondary" disabled={grading} onClick={() => finish('easy')}>
                        <IconStar size={16} /> Easy
                      </button>
                    </div>
                  ) : (
                    <div className="review-grades">
                      <button type="button" className="btn btn-primary" onClick={() => finish(null)}>
                        <IconArrowRight size={16} /> Next
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      />
    );
  }

  return (
    <div>
      <WeakThemes />
      {content}
    </div>
  );
}
