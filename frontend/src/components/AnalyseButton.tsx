import { useState } from 'react';
import AnalysisBoard from './AnalysisBoard';

/**
 * "Analyse": opens the analysis board at `fen` (specs/features/analysis-board/design.md).
 * Boards render it only while no graded or drilled answer is pending ("Where the button
 * shows"), so it never gives an answer away.
 */
export default function AnalyseButton({
  fen, orientation, className = '',
}: { fen: string; orientation: 'white' | 'black'; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        className={`btn btn-secondary btn-sm analyse-button ${className}`.trim()}
        onClick={() => setOpen(true)}
      >
        Analyse
      </button>
      {open && <AnalysisBoard fen={fen} orientation={orientation} onClose={() => setOpen(false)} />}
    </>
  );
}
