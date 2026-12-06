import { useId } from 'react';
import { Chessboard } from 'react-chessboard';
import { BOARD_DARK, BOARD_LIGHT } from '../utils/boardColors';

/** A small picture of a position: no moves, no clicks. Decorative; the name beside it says which. */
export default function MiniBoard({ fen, orientation, size = 96 }: {
  fen: string; orientation: 'white' | 'black'; size?: number;
}) {
  const id = useId(); // react-chessboard needs one id per board on a page
  return (
    <div className="mini-board" style={{ width: size, height: size }} aria-hidden="true">
      <Chessboard
        id={id}
        position={fen}
        boardOrientation={orientation}
        boardWidth={size}
        arePiecesDraggable={false}
        showBoardNotation={false}
        animationDuration={0}
        customBoardStyle={{ borderRadius: '6px' }}
        customLightSquareStyle={{ backgroundColor: BOARD_LIGHT }}
        customDarkSquareStyle={{ backgroundColor: BOARD_DARK }}
      />
    </div>
  );
}
