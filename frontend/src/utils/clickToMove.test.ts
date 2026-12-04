import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useClickToMove } from './clickToMove';

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const BLUE = { backgroundColor: 'blue' };

/** The board props after selecting `square` (or nothing) on the start position. */
function propsAfterClick(square: string | null, squareStyles?: Record<string, object>) {
  const options = { fen: START, side: 'white' as const, enabled: true, tryMove: () => false, squareStyles };
  const { result, rerender } = renderHook(() => useClickToMove()(options));
  if (square) act(() => result.current.onSquareClick(square));
  rerender();
  return result.current;
}

describe('useClickToMove', () => {
  it('shows the selected piece and its targets', () => {
    const styles = propsAfterClick('e2').customSquareStyles;
    expect(Object.keys(styles).sort()).toEqual(['e2', 'e3', 'e4']);
  });

  it("keeps the board's own highlights alongside the selection", () => {
    const styles = propsAfterClick('e2', { a1: BLUE, e4: BLUE }).customSquareStyles;
    expect(styles.a1).toEqual(BLUE);
    expect(Object.keys(styles).sort()).toEqual(['a1', 'e2', 'e3', 'e4']);
    expect(styles.e4).not.toEqual(BLUE); // the target dot shows over the highlight
  });

  it("shows the board's highlights with nothing selected", () => {
    expect(propsAfterClick(null, { a1: BLUE }).customSquareStyles).toEqual({ a1: BLUE });
  });
});

// The regression of PR #68: a board spread clickToMove's props, then set its
// own `customSquareStyles` after them, which replaced the selection and dots.
// Boards pass their highlights to clickToMove as `squareStyles` instead.
const sources = import.meta.glob('../**/*.tsx', { query: '?raw', import: 'default', eager: true }) as
  Record<string, string>;

describe('boards with click-to-move', () => {
  const boards = Object.entries(sources).filter(([, src]) => src.includes('clickToMove('));

  it('are found', () => {
    expect(boards.length).toBeGreaterThanOrEqual(4);
  });

  it.each(boards.map(([path]) => path))('%s never sets customSquareStyles itself', (path) => {
    expect(sources[path]).not.toMatch(/customSquareStyles\s*=/);
  });
});
