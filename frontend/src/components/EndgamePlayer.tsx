import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { Chessboard } from 'react-chessboard';
import { Chess } from 'chess.js';
import {
  ApiError, answerCard, getEndgameReveal, postEndgameMove, postTrainingRun,
} from '../services/api';
import type { EndgameMoveResult, EndgamePractice, EndgameReveal } from '../types';
import BoardWithPanel from './BoardWithPanel';
import AnalyseButton from './AnalyseButton';
import { IconArrowRight } from './icons';
import { formatGameDate } from './TacticLinePlayer';
import { useClickToMove } from '../utils/clickToMove';
import { promotionFor } from '../utils/promotion';

/**
 * A missed endgame played out against the server (specs/features/04-endgames D9, D10).
 * The server keeps no run state: each move posts every move since `fen_start`, and the
 * reply comes back with it. The first finished run grades the card (once, even if the
 * post fails) and counts toward the Endgames ring, then the ending type and the
 * explanation show. "Play again" replays without grading and without the explanation.
 * Next waits for the grade's post to settle, so the next card fetched isn't this one again.
 */

interface Props {
  practice: EndgamePractice;
  onNext: () => void;
}

const BOARD_LIGHT = '#e9dcc3';
const BOARD_DARK = '#8b6b4a';
const RED = 'rgba(214, 79, 79, 0.55)';
const GREEN = 'rgba(92, 184, 122, 0.6)';

// play: your move; wait: a move is being judged (board locked); done: the run is over
type Phase = 'play' | 'wait' | 'done';

const BUSY = 'Engine busy — try again';

/** The position after `moves` from `fen`, with each move's SAN. */
function replay(fen: string, moves: string[]): { fen: string; sans: string[] } {
  const game = new Chess(fen);
  const sans: string[] = [];
  for (const uci of moves) {
    try {
      sans.push(game.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] }).san);
    } catch {
      break;
    }
  }
  return { fen: game.fen(), sans };
}

/** SAN of `uci` in `fen`, or the UCI when it can't be played there. */
function sanOf(fen: string, uci: string): string {
  try {
    return new Chess(fen).move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] }).san;
  } catch {
    return uci;
  }
}

/** "41. Rd7 Kf8 42. Ke2": the run's moves, numbered from the start position. */
function numbered(fen: string, sans: string[]): string {
  const fields = fen.split(' ');
  let full = Number(fields[5] ?? '1') || 1;
  let white = fields[1] === 'w';
  return sans.map((san, i) => {
    const text = white ? `${full}. ${san}` : i === 0 ? `${full}... ${san}` : san;
    if (!white) full += 1;
    white = !white;
    return text;
  }).join(' ');
}

export default function EndgamePlayer({ practice: p, onNext }: Props) {
  const [moves, setMoves] = useState<string[]>([]);
  const [phase, setPhase] = useState<Phase>('play');
  const [result, setResult] = useState<EndgameMoveResult | null>(null);
  const [notice, setNotice] = useState<string | null>(null); // engine busy, move not judged
  const [saveError, setSaveError] = useState<string | null>(null);
  const [reveal, setReveal] = useState<EndgameReveal | null>(null);
  const [run, setRun] = useState(0); // 0: the graded run, then replays
  const graded = useRef(false); // the grade was posted (or tried): never again
  const gradeRef = useRef<Promise<unknown> | null>(null); // the grade's post, settled or not
  const [leaving, setLeaving] = useState(false); // Next pressed, waiting for the grade
  const token = useRef(0); // the current run; answers for an older one are dropped
  const clickToMove = useClickToMove();

  useEffect(() => () => { token.current += 1; }, []);

  const { fen, sans } = useMemo(() => replay(p.fen_start, moves), [p.fen_start, moves]);
  const side = p.player_color === 'white' ? 'w' : 'b';
  const canMove = phase === 'play' && fen.split(' ')[1] === side;

  const finish = (r: EndgameMoveResult) => {
    setResult(r);
    setPhase('done');
    if (graded.current) return; // a replay: nothing posted
    graded.current = true;
    gradeRef.current = answerCard(p.card_id, r.status === 'secured')
      .catch(() => setSaveError("Couldn't save that result. Check your connection."));
    postTrainingRun('endgames', `endgame:${p.endgame_id}`); // the daily ring
    getEndgameReveal(p.endgame_id).then(setReveal).catch(() => {});
  };

  const send = (next: string[]) => {
    const mine = token.current;
    postEndgameMove(p.endgame_id, next).then((r) => {
      if (mine !== token.current) return;
      setMoves(r.reply_uci ? [...next, r.reply_uci] : next);
      if (r.status === 'playing') setPhase('play');
      else finish(r);
    }).catch((err) => {
      if (mine !== token.current) return;
      // Take the move back so it can be played (and sent) again
      setMoves(next.slice(0, -1));
      setPhase('play');
      setNotice(err instanceof ApiError && err.status === 503
        ? BUSY : "Couldn't judge that move — try again");
    });
  };

  const onPieceDrop = (from: string, to: string, piece: string): boolean => {
    if (!canMove) return false;
    const game = new Chess(fen);
    let played;
    try {
      played = game.move({ from, to, promotion: promotionFor(game, from, to, piece) });
    } catch {
      return false;
    }
    const next = [...moves, played.from + played.to + (played.promotion ?? '')];
    setMoves(next);
    setNotice(null);
    setPhase('wait');
    send(next);
    return true;
  };

  const next = async () => {
    setLeaving(true);
    await gradeRef.current?.catch(() => {});
    onNext();
  };

  const playAgain = () => {
    token.current += 1;
    setMoves([]);
    setResult(null);
    setNotice(null);
    setPhase('play');
    setRun((n) => n + 1);
  };

  // A failed run shows where it slipped: the played move in red, the better one in green
  const slip = phase === 'done' && result?.status === 'failed' ? result.slipped : null;
  const slipFen = slip ? replay(p.fen_start, moves.slice(0, slip.ply - 1)).fen : null;
  const squareStyles: Record<string, CSSProperties> = {};
  const arrows: Array<[any, any, string]> = [];
  if (slip && slipFen) {
    for (const [uci, colour] of [[slip.played_uci, RED], [slip.better_uci, GREEN]] as const) {
      if (!uci) continue;
      squareStyles[uci.slice(0, 2)] = { background: colour };
      squareStyles[uci.slice(2, 4)] = { background: colour };
      arrows.push([uci.slice(0, 2), uci.slice(2, 4), colour]);
    }
  }
  const boardFen = slipFen ?? fen;

  const win = p.target === 'win';
  let verdict = '';
  // A failed run without a slip: the position was already worse (the played moves were the
  // engine's best) or a convert run ran out of moves still not clearly winning: no move to blame
  if (result) {
    verdict = result.status === 'failed'
      ? (result.slipped ? 'Slipped' : win ? 'Not kept winning' : 'Not held')
      : win ? 'Converted' : 'Held';
  }
  const firstRun = run === 0;

  return (
    <BoardWithPanel
      board={(
        <>
          <div className="review-board">
            <Chessboard
              promotionDialogVariant="modal"
              position={boardFen}
              onPieceDrop={onPieceDrop}
              {...clickToMove({ fen, side: p.player_color, enabled: canMove, tryMove: onPieceDrop, squareStyles })}
              boardOrientation={p.player_color}
              arePiecesDraggable={canMove}
              isDraggablePiece={({ piece }) => piece[0] === side}
              animationDuration={250}
              customBoardStyle={{ borderRadius: '6px' }}
              customLightSquareStyle={{ backgroundColor: BOARD_LIGHT }}
              customDarkSquareStyle={{ backgroundColor: BOARD_DARK }}
              customArrows={arrows}
            />
          </div>
          <p className="line-moves">
            {sans.length ? numbered(p.fen_start, sans) : 'Position from your game'}
          </p>
        </>
      )}
      panel={(
        <div className="practice-panel">
          <div className="review-meta">
            <span>
              <span className={`card-type-badge ${win ? 'card-type-avoid' : 'card-type-punish'}`}>
                {win ? 'CONVERT' : 'HOLD'}
              </span>
              {!firstRun && 'Replay'}
            </span>
            <span title={p.opponent}>vs {p.opponent} · {formatGameDate(p.played_at)}</span>
          </div>

          <div className="review-prompt">
            <h4 className="endgame-goal">{win ? 'Win this' : 'Hold the draw'}</h4>
            {saveError && <div className="error-message">{saveError}</div>}
            {notice && <p className="attempt-wrong">{notice}</p>}
            {phase === 'play' && <p>{moves.length ? 'Your move.' : 'Your move, from your game.'}</p>}
            {phase === 'wait' && <p className="muted">Thinking…</p>}

            {phase === 'done' && (
              <>
                <p className={result?.status === 'failed' ? 'attempt-wrong' : 'attempt-correct'}>{verdict}</p>
                {result?.status === 'failed' && !result.slipped && (
                  <p className="muted">No single move lost it: the position was already slipping.</p>
                )}
                {slip && slipFen && (
                  <p>
                    You played <span className="sym attempt-wrong">{sanOf(slipFen, slip.played_uci)}</span>
                    {slip.better_uci && (
                      <>; better was <span className="sym move-good">{sanOf(slipFen, slip.better_uci)}</span></>
                    )}.
                  </p>
                )}
                {firstRun && reveal && (
                  <>
                    <div className="theme-chips" aria-label="Ending">
                      <span className="theme-chip">{reveal.ending_label}</span>
                    </div>
                    <p className="tactic-explanation">
                      In the game you played {reveal.played_san}; best was {reveal.best_san}
                      {reveal.line_san.length > 1 ? ` (${reveal.line_san.join(' ')})` : ''}.
                    </p>
                    {reveal.explanation && (
                      <div className="endgame-explanation">
                        <h5>What went wrong</h5>
                        <p>{reveal.explanation.what_went_wrong}</p>
                        <h5>The idea</h5>
                        <p>{reveal.explanation.the_idea}</p>
                      </div>
                    )}
                  </>
                )}
                <div className="review-grades">
                  <button type="button" className="btn btn-secondary" onClick={playAgain}>Play again</button>
                  <AnalyseButton fen={p.fen_start} orientation={p.player_color} />
                  <button type="button" className="btn btn-primary" onClick={next} disabled={leaving}>
                    <IconArrowRight size={16} /> Next
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    />
  );
}
