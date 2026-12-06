import { useState } from 'react';
import type { CSSProperties } from 'react';
import { Chess } from 'chess.js';
import { SELECTED_SQUARE, TARGET_MARK } from './boardColors';

/**
 * Click-to-move for every board: the first click selects one of your pieces
 * (its legal targets get a dot, captures a ring), the second plays the move
 * through the same handler a drag uses. Dragging still works; starting a
 * drag selects the piece so its targets show while it's held.
 *
 * Call the hook at the top of the component, then spread what the returned
 * function gives into <Chessboard>, with this render's position and handler:
 *   const clickToMove = useClickToMove();
 *   <Chessboard {...clickToMove({ fen, side, enabled, tryMove: onPieceDrop })} />
 *
 * The spread sets the board's `customSquareStyles`. A board with square
 * highlights of its own passes them as `squareStyles` here and never sets
 * `customSquareStyles` itself: a second prop after the spread replaces the
 * selection and its dots (clickToMove.test.ts checks every board).
 */

export interface ClickToMoveOptions {
  /** The position moves are checked against. */
  fen: string;
  /** The side the user plays. */
  side: 'white' | 'black';
  /** False while it isn't the user's turn: clicks do nothing, nothing shows. */
  enabled: boolean;
  /** The board's drop handler; true when the move was played. */
  tryMove: (from: string, to: string, piece: string) => boolean;
  /** The board's own square highlights, shown under the selection and its targets. */
  squareStyles?: Record<string, CSSProperties>;
}

const SELECTED: CSSProperties = { background: SELECTED_SQUARE };
const TARGET: CSSProperties = { background: `radial-gradient(circle, ${TARGET_MARK} 23%, transparent 25%)` };
const CAPTURE: CSSProperties = { background: `radial-gradient(circle, transparent 58%, ${TARGET_MARK} 60%)` };

/** "wP"-style code of the user's own piece on `square`, else null. */
function ownPiece(fen: string, square: string, side: 'white' | 'black'): string | null {
  let piece;
  try {
    piece = new Chess(fen).get(square as any);
  } catch {
    return null;
  }
  if (!piece || piece.color !== (side === 'white' ? 'w' : 'b')) return null;
  return piece.color + piece.type.toUpperCase();
}

export function useClickToMove() {
  // The selected square, with the position it was selected in
  const [selected, setSelected] = useState<{ square: string; fen: string } | null>(null);

  return ({ fen, side, enabled, tryMove, squareStyles }: ClickToMoveOptions) => {
    // A selection belongs to the position it was made in: a new position
    // (the next move, the next card) starts with none.
    const active = enabled && selected?.fen === fen && ownPiece(fen, selected.square, side)
      ? selected.square : null;
    const select = (square: string | null) => setSelected(square === null ? null : { square, fen });

    const onSquareClick = (square: string) => {
      if (!enabled) return;
      if (active === null || active === square) {
        select(active === square ? null : ownPiece(fen, square, side) && square);
        return;
      }
      const piece = ownPiece(fen, active, side)!;
      if (tryMove(active, square, piece)) {
        select(null);
        return;
      }
      // Not played: another of your pieces becomes the selection
      select(ownPiece(fen, square, side) ? square : null);
    };

    const customSquareStyles: Record<string, CSSProperties> = { ...squareStyles };
    if (active) {
      customSquareStyles[active] = SELECTED;
      try {
        for (const m of new Chess(fen).moves({ square: active as any, verbose: true })) {
          customSquareStyles[m.to] = m.captured ? CAPTURE : TARGET;
        }
      } catch {
        // an unreadable position shows no hints
      }
    }

    return {
      onSquareClick,
      onPieceDragBegin: (_piece: string, square: string) => { if (enabled) select(square); },
      onPieceDragEnd: () => select(null),
      customSquareStyles,
    };
  };
}
