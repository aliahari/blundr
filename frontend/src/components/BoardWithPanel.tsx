import type { ReactNode } from 'react';

/**
 * The board on the left, a panel on the right; below 768px wide the panel
 * stacks under the board (specs/features/02-openings/opening-course.md, "Layout").
 */
export default function BoardWithPanel({ board, panel }: { board: ReactNode; panel: ReactNode }) {
  return (
    <div className="board-with-panel">
      <div className="board-with-panel-board">{board}</div>
      <div className="board-with-panel-panel">{panel}</div>
    </div>
  );
}
