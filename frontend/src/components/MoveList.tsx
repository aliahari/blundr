import { Fragment } from 'react';
import { ALSO_GOOD_SQUARE_COLOR } from '../utils/boardColors';

/**
 * The moves played so far under a board, numbered, with an "Out of theory"
 * divider before the first move that left the book
 * (specs/features/app-structure/course-review-learn.md, C5).
 */

/** "1. e4 e5 2. Nf3": a line from the start, numbered. */
export function numbered(sans: string[]): string {
  return sans.map((san, i) => (i % 2 === 0 ? `${i / 2 + 1}. ${san}` : san)).join(' ');
}

export function OutOfTheoryTag() {
  return <span className="out-of-theory-tag">Out of theory</span>;
}

/** The blue square highlight of an also-good move (C2): neutral, not wrong. */
export const ALSO_GOOD_SQUARE = { backgroundColor: ALSO_GOOD_SQUARE_COLOR };

export default function MoveList({ sans, outOfTheoryAt }: { sans: string[]; outOfTheoryAt: number | null }) {
  if (!sans.length) return <p className="line-moves">Starting position</p>;
  const cut = outOfTheoryAt !== null && outOfTheoryAt < sans.length ? outOfTheoryAt : -1;
  return (
    <p className="line-moves">
      {sans.map((san, i) => {
        const n = Math.floor(i / 2) + 1;
        // Black's move straight after the divider gets its own number ("3... exf4")
        const label = i % 2 === 0 ? `${n}. ${san}` : i === cut ? `${n}... ${san}` : san;
        return (
          <Fragment key={i}>
            {i > 0 && ' '}
            {i === cut && <><span className="book-end">Out of theory</span>{' '}</>}
            {label}
          </Fragment>
        );
      })}
    </p>
  );
}
