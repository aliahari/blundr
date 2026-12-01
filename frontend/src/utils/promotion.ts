import type { Chess, Square } from 'chess.js';

type PromotionPiece = 'q' | 'r' | 'b' | 'n';

/**
 * The promotion letter for a move dropped on a board, or undefined when it
 * isn't a promotion. Decided from the piece on `from` in `game` (a pawn
 * reaching the last rank), not from `piece`: after the promotion dialog,
 * react-chessboard passes the piece picked there ("wQ"), which is then used.
 * Otherwise (a drag without the dialog, click-to-move) one of `wanted` (the
 * UCIs the position expects) that promotes on this square, a queen first,
 * else a queen.
 */
export function promotionFor(
  game: Chess, from: string, to: string, piece: string, wanted: string[] = [],
): PromotionPiece | undefined {
  const moving = game.get(from as Square);
  if (!moving || moving.type !== 'p' || (to[1] !== '8' && to[1] !== '1')) return undefined;
  const chosen = piece[1]?.toLowerCase();
  if (chosen === 'q' || chosen === 'r' || chosen === 'b' || chosen === 'n') return chosen;
  const promotions = wanted.filter((u) => u.length === 5 && u.startsWith(from + to));
  if (promotions.length === 0 || promotions.includes(from + to + 'q')) return 'q';
  return promotions[0][4] as PromotionPiece;
}
