import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { Chessboard } from 'react-chessboard';
import { Chess } from 'chess.js';
import BoardWithPanel from './BoardWithPanel';
import { useClickToMove } from '../utils/clickToMove';
import { promotionFor } from '../utils/promotion';
import { BOARD_DARK, BOARD_LIGHT } from '../utils/boardColors';
import {
  ANALYSIS_DEPTH, ENGINE_SOURCE_URL, ENGINE_VERSION, analyse, engineAvailable, stopAnalysis,
  type EngineLine,
} from '../utils/engine';

/**
 * A free analysis board in a modal (specs/features/analysis-board/design.md, "The board"):
 * both sides move from `fen`, ◀ ▶ step through the moves, and Stockfish in the browser
 * shows its best move as an arrow, its top lines and an evaluation bar. One flat line of
 * moves: a move played after stepping back drops the moves after it.
 */

interface Props {
  fen: string;
  orientation: 'white' | 'black';
  onClose: () => void;
}

interface Played {
  uci: string;
  san: string;
  /** The position after the move. */
  fen: string;
}

const ARROW = 'rgba(92, 184, 122, 0.85)';
const LAST_MOVE: CSSProperties = { background: 'rgba(212, 163, 74, 0.35)' };
const LINE_MOVES = 8;

/** "+1.3", "-0.4", "0.0", "#3", "#-2": a line's score from White's view. */
export function formatScore(line: Pick<EngineLine, 'cp' | 'mate'>): string {
  if (line.mate !== null) return `#${line.mate}`;
  const pawns = (line.cp ?? 0) / 100;
  if (Math.abs(pawns) < 0.05) return '0.0';
  return `${pawns > 0 ? '+' : ''}${pawns.toFixed(1)}`;
}

/** White's share of the evaluation bar, 0–100 (Lichess's win% curve). */
function whiteShare(line: EngineLine | undefined): number {
  if (!line) return 50;
  if (line.mate !== null) return line.mate > 0 ? 100 : 0;
  const cp = Math.max(-1000, Math.min(1000, line.cp ?? 0));
  return 50 + 50 * (2 / (1 + Math.exp(-0.00368208 * cp)) - 1);
}

/** The first moves of `pv` in SAN from `fen` (stops at an unplayable one). */
function sanLine(fen: string, pv: string[]): string[] {
  const game = new Chess(fen);
  const sans: string[] = [];
  for (const uci of pv.slice(0, LINE_MOVES)) {
    try {
      sans.push(game.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] }).san);
    } catch {
      break;
    }
  }
  return sans;
}

/** Each move with its number label ("12.", "12...", or none) from `fen`. */
function numbering(fen: string, count: number): string[] {
  const fields = fen.split(' ');
  let full = Number(fields[5] ?? '1') || 1;
  let white = fields[1] !== 'b';
  const labels: string[] = [];
  for (let i = 0; i < count; i++) {
    labels.push(white ? `${full}.` : i === 0 ? `${full}...` : '');
    if (!white) full += 1;
    white = !white;
  }
  return labels;
}

function gameOver(game: Chess): string | null {
  if (game.isCheckmate()) return 'Checkmate';
  if (game.isStalemate()) return 'Stalemate';
  if (game.isDraw()) return 'Draw';
  return null;
}

export default function AnalysisBoard({ fen: startFen, orientation, onClose }: Props) {
  const [moves, setMoves] = useState<Played[]>([]);
  const [index, setIndex] = useState(0); // moves shown: 0 is the start position
  const [engineOn, setEngineOn] = useState(true);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [lines, setLines] = useState<EngineLine[]>([]);
  const [depth, setDepth] = useState(0);
  const dialog = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const clickToMove = useClickToMove();

  const fen = index === 0 ? startFen : moves[index - 1].fen;
  const game = useMemo(() => new Chess(fen), [fen]);
  const turn = game.turn() === 'w' ? 'white' : 'black';
  const over = gameOver(game);

  // Loads the engine the first time a board opens
  useEffect(() => {
    let live = true;
    engineAvailable().then((ok) => { if (live) setAvailable(ok); });
    return () => { live = false; };
  }, []);

  useEffect(() => {
    setLines([]);
    setDepth(0);
    if (!engineOn || available === false || over) {
      stopAnalysis();
      return;
    }
    analyse(fen, (next, d) => { setLines(next); setDepth(d); });
  }, [fen, engineOn, available, over]);

  useEffect(() => () => stopAnalysis(), []);

  // Focus moves into the dialog and back to where it was when it closes
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    closeButton.current?.focus();
    return () => before?.focus?.();
  }, []);

  const play = (uci: string, piece = ''): boolean => {
    const next = new Chess(fen);
    let played;
    try {
      played = next.move({
        from: uci.slice(0, 2), to: uci.slice(2, 4),
        promotion: uci[4] ?? promotionFor(next, uci.slice(0, 2), uci.slice(2, 4), piece),
      });
    } catch {
      return false;
    }
    const move = { uci: played.from + played.to + (played.promotion ?? ''), san: played.san, fen: next.fen() };
    setMoves([...moves.slice(0, index), move]);
    setIndex(index + 1);
    return true;
  };

  const onPieceDrop = (from: string, to: string, piece: string) => play(from + to, piece);

  const step = (to: number) => setIndex(Math.max(0, Math.min(moves.length, to)));

  const onKeyDown = (e: KeyboardEvent) => {
    // The board behind has keys of its own (CourseView steps on ← →, on window)
    if (['Escape', 'ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) e.stopPropagation();
    if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      step(index - 1);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      step(index + 1);
    } else if (e.key === 'Home') {
      e.preventDefault();
      step(0);
    } else if (e.key === 'End') {
      e.preventDefault();
      step(moves.length);
    } else if (e.key === 'Tab' && dialog.current) {
      // Keep focus inside the dialog
      const focusable = [...dialog.current.querySelectorAll<HTMLElement>('button:not([disabled]), a[href]')];
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!dialog.current.contains(document.activeElement)) {
        e.preventDefault();
        first.focus();
      } else if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  };

  // On the document, so the keys work after a click on the board takes focus off a button
  const keyHandler = useRef(onKeyDown);
  keyHandler.current = onKeyDown;
  useEffect(() => {
    const listener = (e: KeyboardEvent) => keyHandler.current(e);
    document.addEventListener('keydown', listener);
    return () => document.removeEventListener('keydown', listener);
  }, []);

  const best = engineOn ? lines[0] : undefined;
  const arrows: Array<[any, any, string]> = best?.pv[0]
    ? [[best.pv[0].slice(0, 2), best.pv[0].slice(2, 4), ARROW]] : [];
  const squareStyles: Record<string, CSSProperties> = {};
  if (index > 0) {
    const last = moves[index - 1].uci;
    squareStyles[last.slice(0, 2)] = LAST_MOVE;
    squareStyles[last.slice(2, 4)] = LAST_MOVE;
  }
  const share = whiteShare(best);
  const labels = numbering(startFen, moves.length);

  let engineStatus: string;
  if (!engineOn) engineStatus = '';
  else if (available === false) engineStatus = 'Engine unavailable';
  else if (over) engineStatus = over;
  else if (lines.length === 0) engineStatus = 'Starting the engine…';
  else engineStatus = `depth ${depth}${depth >= ANALYSIS_DEPTH ? '' : '…'} · Stockfish`;

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div
        className="modal analysis-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Analysis board"
        ref={dialog}
      >
        <BoardWithPanel
          board={(
            <div className="analysis-board">
              <div
                className={`eval-bar${orientation === 'black' ? ' eval-bar-flipped' : ''}`}
                aria-hidden="true"
              >
                <div className="eval-bar-white" style={{ height: `${share}%` }} />
              </div>
              <div className="review-board">
                <Chessboard
                  id="analysis-board"
                  promotionDialogVariant="modal"
                  position={fen}
                  onPieceDrop={onPieceDrop}
                  {...clickToMove({ fen, side: turn, enabled: !over, tryMove: onPieceDrop, squareStyles })}
                  boardOrientation={orientation}
                  arePiecesDraggable={!over}
                  isDraggablePiece={({ piece }) => piece[0] === game.turn()}
                  animationDuration={150}
                  customBoardStyle={{ borderRadius: '6px' }}
                  customLightSquareStyle={{ backgroundColor: BOARD_LIGHT }}
                  customDarkSquareStyle={{ backgroundColor: BOARD_DARK }}
                  customArrows={arrows}
                />
              </div>
            </div>
          )}
          panel={(
            <div className="analysis-panel">
              <div className="analysis-head">
                <h4>Analysis</h4>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm btn-icon"
                  aria-label="Close analysis"
                  ref={closeButton}
                  onClick={onClose}
                >
                  ✕
                </button>
              </div>

              {engineOn && lines.length > 0 && (
                <ol className="analysis-lines" aria-label="Engine lines">
                  {lines.map((line) => (
                    <li key={line.multipv}>
                      <button
                        type="button"
                        className="analysis-line"
                        onClick={() => play(line.pv[0])}
                        title="Play the first move"
                      >
                        <span className="analysis-score">{formatScore(line)}</span>
                        <span className="analysis-pv">{sanLine(fen, line.pv).join(' ')}</span>
                      </button>
                    </li>
                  ))}
                </ol>
              )}
              {engineStatus && <p className="analysis-status muted">{engineStatus}</p>}

              <p className="analysis-moves" aria-label="Moves">
                {moves.length === 0 && <span className="muted">Move either side to try a line.</span>}
                {moves.map((m, i) => (
                  <span key={i}>
                    {labels[i] && <span className="analysis-move-number">{labels[i]}</span>}
                    <button
                      type="button"
                      className={`analysis-move${i + 1 === index ? ' analysis-move-current' : ''}`}
                      onClick={() => setIndex(i + 1)}
                    >
                      {m.san}
                    </button>{' '}
                  </span>
                ))}
              </p>

              <div className="analysis-controls">
                <button type="button" className="btn btn-secondary btn-sm" aria-label="Start"
                  disabled={index === 0} onClick={() => step(0)}>⏮</button>
                <button type="button" className="btn btn-secondary btn-sm" aria-label="Back"
                  disabled={index === 0} onClick={() => step(index - 1)}>◀</button>
                <button type="button" className="btn btn-secondary btn-sm" aria-label="Forward"
                  disabled={index === moves.length} onClick={() => step(index + 1)}>▶</button>
                <button type="button" className="btn btn-secondary btn-sm" aria-label="End"
                  disabled={index === moves.length} onClick={() => step(moves.length)}>⏭</button>
                <button
                  type="button"
                  className={`btn btn-secondary btn-sm analysis-engine-toggle${engineOn ? ' btn-active' : ''}`}
                  aria-pressed={engineOn}
                  onClick={() => setEngineOn((on) => !on)}
                >
                  Engine {engineOn ? 'on' : 'off'}
                </button>
              </div>

              <p className="analysis-licence muted">
                Engine: Stockfish {ENGINE_VERSION}, <a href="/engine/COPYING.txt" target="_blank" rel="noreferrer">GPL-3</a>,{' '}
                <a href={ENGINE_SOURCE_URL} target="_blank" rel="noreferrer">source</a>
              </p>
            </div>
          )}
        />
      </div>
    </div>
  );
}
